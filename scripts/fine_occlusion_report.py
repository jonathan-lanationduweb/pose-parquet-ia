"""Fine Occlusion V1 — ROI metrics, error taxonomy, review folders and comparator data.

    python -m scripts.fine_occlusion_report [--scaling]

Inputs: review/fine-occlusion-v1/captures/<set>/<scene>/ (tools/fine-occlusion-v1.capture.mjs) and
references/<scene>/<roi>.png (scripts.fine_occlusion_rois; a <roi>.human.png overrides it).
Metrics are computed in SOURCE pixels (desktop captures render at source resolution; checked).
  overpaint     : reference-FOREGROUND pixels with visible parquet (> 50 %): OBJECT OVERPAINT
  oldFloorHalo  : reference-FLOOR pixels still showing the photo (> 50 %): OLD FLOOR HALO
  haloFar       : the same, 3 px or more from the reference object (wide halo)
  boundaryF     : contour F-score, 1 px tolerance: BOUNDARY ERROR
  seed status      : reference foreground reachable from the seed (<= 4 px):
                     PRESENT / PARTIAL / MISSING
  error class      : overpainted pixel > 4 px from any seed pixel = MISSING_SEED, else EDGE
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from scripts.fine_occlusion_rois import ROIS

ROOT = Path(__file__).resolve().parents[1]
FO = ROOT / "review/fine-occlusion-v1"
CAP = FO / "captures"
REF = FO / "references"
SETS = ["demo", "user-import"]
VARIANTS = ["current", "fine"]
SEED_REACH = 4  # source px: growMax (3) + 1


def color(path: Path) -> Any:
    """cv2.imread with a typed result (None when the file is missing)."""
    return cv2.imread(str(path))


def gray(path: Path) -> np.ndarray:
    img = cv2.imread(str(path), 0)
    if img is None:
        raise FileNotFoundError(path)
    return img


def reference(scene: str, roi: str) -> tuple[np.ndarray, str]:
    human = REF / scene / f"{roi}.human.png"
    if human.exists():
        return gray(human), "HUMAN"
    meta = json.loads((REF / scene / f"{roi}.json").read_text(encoding="utf-8"))
    return gray(REF / scene / f"{roi}.png"), meta["provenance"]


def boundary_f(pred: np.ndarray, ref: np.ndarray, valid: np.ndarray) -> float | None:
    k = np.ones((3, 3), np.uint8)
    pb: Any = np.bitwise_xor(pred, cv2.erode(pred, k)) & valid
    rb: Any = np.bitwise_xor(ref, cv2.erode(ref, k)) & valid
    pb[0, :] = pb[-1, :] = pb[:, 0] = pb[:, -1] = 0
    rb[0, :] = rb[-1, :] = rb[:, 0] = rb[:, -1] = 0
    if rb.sum() == 0 or pb.sum() == 0:
        return None
    p = (pb & cv2.dilate(rb, k)).sum() / pb.sum()
    r = (rb & cv2.dilate(pb, k)).sum() / rb.sum()
    return float(2 * p * r / (p + r)) if p + r else 0.0


def roi_metrics(
    d: Path, variant: str, roi: dict[str, Any], ref: np.ndarray, tol: int = 1
) -> dict[str, Any]:
    x0, y0, x1, y1 = roi["box"]
    if tol > 1:  # wider UNCERTAIN band: assistant references are only ~2 px accurate
        f = (ref == 255).astype(np.uint8)
        k = np.ones((2 * tol - 1, 2 * tol - 1), np.uint8)
        ref = ref.copy()
        ref[np.bitwise_xor(cv2.dilate(f, k), cv2.erode(f, k)) > 0] = 128
    alpha = gray(d / f"{variant}-occlusion.png")[y0:y1, x0:x1] / 255.0
    cov = gray(d / "current-coverage.png")[y0:y1, x0:x1] / 255.0
    seed = gray(d / "current-confirmed.png")[y0:y1, x0:x1] >= 128
    vis = cov * (1 - alpha)  # visible new parquet weight
    fg, floor = ref == 255, (ref == 0) & (cov > 0)
    shown = alpha > 0.5
    over = fg & (vis > 0.5)
    halo = floor & shown
    dist_fg = cv2.distanceTransform((~fg).astype(np.uint8), cv2.DIST_L2, 3)
    dist_seed = cv2.distanceTransform((~seed).astype(np.uint8), cv2.DIST_L2, 3)
    pred = ((1 - vis) > 0.5).astype(np.uint8)
    valid = ((cov > 0) | fg).astype(np.uint8)
    f_preserved = float((1 - vis)[fg].sum()) if fg.any() else 0.0
    fp = float((1 - vis)[floor].sum())
    reach = fg & (dist_seed <= SEED_REACH)
    seed_cov = float(reach.sum() / fg.sum()) if fg.any() else None
    status = (
        None
        if seed_cov is None
        else "PRESENT"
        if seed_cov >= 0.9
        else "PARTIAL"
        if seed_cov >= 0.3
        else "MISSING"
    )
    return {
        "foregroundPixels": int(fg.sum()),
        "floorPixels": int(floor.sum()),
        "foregroundRecall": round(f_preserved / fg.sum(), 4) if fg.any() else None,
        "foregroundPrecision": round(f_preserved / (f_preserved + fp), 4)
        if f_preserved + fp
        else None,
        "boundaryF": None
        if (bf := boundary_f(pred, fg.astype(np.uint8), valid)) is None
        else round(bf, 4),
        "parquetOverObjectPixels": int(over.sum()),
        "oldFloorLeakPixels": int(halo.sum()),
        "oldFloorHaloFar3pxPixels": int((halo & (dist_fg >= 3)).sum()),
        "oldFloorHaloMaxDistPx": round(float(dist_fg[halo].max()), 1) if halo.any() else 0.0,
        "overpaintMissingSeedPixels": int((over & (dist_seed > SEED_REACH)).sum()),
        "overpaintEdgePixels": int((over & (dist_seed <= SEED_REACH)).sum()),
        "seedCoverage": None if seed_cov is None else round(seed_cov, 4),
        "seedStatus": status,
    }


def debug_images(d: Path, out: Path, roi: dict[str, Any], ref: np.ndarray) -> dict[str, str]:
    x0, y0, x1, y1 = roi["box"]
    files: dict[str, str] = {}
    out.mkdir(parents=True, exist_ok=True)
    rid = roi["id"]
    for name in (
        "current-photo",
        "current-final",
        "fine-final",
        "current-occlusion",
        "fine-trimap",
        "fine-seed",
        "fine-plate",
    ):
        img = cv2.imread(str(d / f"{name}.png"))
        if img is None:
            continue
        p = out / f"{rid}-{name}.png"
        cv2.imwrite(str(p), img[y0:y1, x0:x1])
        files[name] = p.name
    cov = gray(d / "current-coverage.png")[y0:y1, x0:x1] / 255.0
    fg, floor = ref == 255, (ref == 0) & (cov > 0)
    for v in VARIANTS:
        alpha = gray(d / f"{v}-occlusion.png")[y0:y1, x0:x1] / 255.0
        vis = cov * (1 - alpha)
        final = color(d / f"{v}-final.png")[y0:y1, x0:x1].copy()
        final[fg & (vis > 0.5)] = (0, 0, 255)  # OBJECT OVERPAINT: red
        final[floor & (alpha > 0.5)] = (0, 230, 255)  # OLD FLOOR HALO: yellow
        p = out / f"{rid}-{v}-errors.png"
        cv2.imwrite(str(p), final)
        files[f"{v}-errors"] = p.name
    a = color(d / "current-final.png")[y0:y1, x0:x1].astype(np.int16)
    b = color(d / "fine-final.png")[y0:y1, x0:x1].astype(np.int16)
    diff = np.clip(np.abs(a - b).sum(2) * 3, 0, 255).astype(np.uint8)
    cv2.imwrite(str(out / f"{rid}-difference.png"), diff)
    files["difference"] = f"{rid}-difference.png"
    lab = np.zeros((*ref.shape, 3), np.uint8)
    lab[ref == 255] = (255, 255, 255)
    lab[ref == 128] = (128, 128, 128)
    cv2.imwrite(str(out / f"{rid}-reference.png"), lab)
    files["reference"] = f"{rid}-reference.png"
    return files


def scene_images(d: Path, out: Path) -> dict[str, str]:
    out.mkdir(parents=True, exist_ok=True)
    names = {
        "01-source": "current-photo",
        "02-current": "current-final",
        "03-new": "fine-final",
        "04-current-mask": "current-occlusion",
        "05-new-trimap": "fine-trimap",
        "06-new-seed": "fine-seed",
        "07-fg-affinity": "fine-fgAffinity",
        "08-floor-affinity": "fine-floorAffinity",
        "09-thickness": "fine-thickness",
    }
    files = {}
    for key, name in names.items():
        src = d / f"{name}.png"
        if src.exists():
            ext = ".jpg" if key in ("01-source", "02-current", "03-new") else ".png"
            img = color(src)
            cv2.imwrite(str(out / f"{key}{ext}"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
            files[key] = f"{key}{ext}"
    a = color(d / "current-final.png").astype(np.int16)
    b = color(d / "fine-final.png").astype(np.int16)
    diff = np.clip(np.abs(a - b).sum(2) * 3, 0, 255).astype(np.uint8)
    cv2.imwrite(str(out / "10-difference.png"), diff)
    files["10-difference"] = "10-difference.png"
    comps = d / "fine-components.json"
    if comps.exists():
        img = color(d / "current-photo.png")
        for c in json.loads(comps.read_text(encoding="utf-8")):
            col = {
                "THIN": (0, 0, 255),
                "FLOATING_FRAGMENT": (255, 0, 255),
                "RUG": (0, 200, 0),
                "MEDIUM": (0, 200, 255),
            }.get(c["kind"], (255, 160, 0))
            x0, y0, x1, y1 = c["bbox"]
            cv2.rectangle(img, (x0, y0), (x1, y1), col, 1)
            if c["kind"] != "LARGE" or c["areaSrcPx"] > 2000:
                cv2.putText(
                    img,
                    f"{c['id']} {c['kind'][:5]} t{c['thicknessSrcPx']:.0f}",
                    (x0, max(10, y0 - 2)),
                    0,
                    0.33,
                    col,
                    1,
                )
        cv2.imwrite(str(out / "11-components.png"), img)
        files["11-components"] = "11-components.png"
    return files


def scaling(scene: str) -> dict[str, Any]:
    """Fine module only, on the same inputs resized to 100 / 75 / 50 % (radii in SOURCE px)."""
    d = CAP / "user-import" / scene
    photo = color(d / "current-photo.png")[:, :, ::-1]
    seed, cov = gray(d / "fine-seed.png"), gray(d / "current-coverage.png")
    h, w = seed.shape
    out: dict[str, Any] = {}
    tmp = FO / "scaling-tmp" / scene
    for pct in (100, 75, 50):
        s = pct / 100
        sw, sh = max(1, round(w * s)), max(1, round(h * s))
        interp = cv2.INTER_AREA if pct < 100 else cv2.INTER_NEAREST
        rgb = cv2.resize(photo, (sw, sh), interpolation=interp)
        tmp.mkdir(parents=True, exist_ok=True)
        np.dstack([rgb, np.full((sh, sw), 255, np.uint8)]).astype(np.uint8).tofile(tmp / "rgba.bin")
        cv2.resize(seed, (sw, sh), interpolation=interp).tofile(tmp / "seed.bin")
        cv2.resize(cov, (sw, sh), interpolation=interp).tofile(tmp / "cov.bin")
        (tmp / "size.txt").write_text(f"{sw} {sh} {w} {h}")
        subprocess.run(
            ["node", "tools/fine-occlusion-v1.scaling.mjs", str(tmp)], check=True, cwd=ROOT
        )
        merged = np.fromfile(tmp / "merged.bin", np.uint8).reshape(sh, sw)
        up = cv2.resize(merged, (w, h), interpolation=cv2.INTER_LINEAR)
        stats = json.loads((tmp / "stats.json").read_text(encoding="utf-8"))
        rois = {}
        for roi in ROIS.get(scene, []):
            ref, _ = reference(scene, roi["id"])
            x0, y0, x1, y1 = roi["box"]
            a = up[y0:y1, x0:x1] / 255.0
            c = cov[y0:y1, x0:x1] / 255.0
            vis = c * (1 - a)
            fg, floor = ref == 255, (ref == 0) & (c > 0)
            rois[roi["id"]] = {
                "overpaint": int((fg & (vis > 0.5)).sum()),
                "halo": int((floor & (a > 0.5)).sum()),
            }
        out[f"{pct}%"] = {
            "raster": [sw, sh],
            "ms": stats["ms"],
            "thinThicknessSrcPx": stats["thin"][:12],
            "rois": rois,
        }
    shutil.rmtree(FO / "scaling-tmp", ignore_errors=True)
    return out


def main() -> None:
    caps = json.loads((CAP / "captures.json").read_text(encoding="utf-8"))
    data: dict[str, Any] = {"sets": {}, "rois": {}, "summary": {}}
    totals: dict[str, dict[str, dict[str, int]]] = {}  # '<set>/tol1|tol2'
    for set_ in SETS:
        for scene in sorted({c["scene"] for c in caps if c["set"] == set_}):
            d = CAP / set_ / scene
            out = FO / set_ / scene
            files = scene_images(d, out)
            rows = {c["variant"]: c for c in caps if c["set"] == set_ and c["scene"] == scene}
            entry: dict[str, Any] = {
                "files": files,
                "rois": {},
                "capture": {
                    v: {
                        k: rows[v].get(k)
                        for k in (
                            "geometryHash",
                            "before",
                            "after",
                            "switches",
                            "firstMs",
                            "mode",
                            "size",
                            "sceneSha",
                            "analyzeRequests",
                            "errors",
                        )
                    }
                    for v in rows
                },
            }
            entry["capture"]["fineStats"] = {
                k: (rows.get("fine", {}).get("stats") or {}).get(k)
                for k in (
                    "ms",
                    "phases",
                    "edgePixels",
                    "insideReduced",
                    "grownObjectPixels",
                    "decontaminatedPixels",
                    "ambiguousEdgePixels",
                    "shadowEdgePixels",
                    "contactPixels",
                    "floatingFragmentBandSkipped",
                    "componentCounts",
                    "additionalPreservedRatio",
                    "conservativeReference",
                    "preparationMs",
                )
            }
            entry["capture"]["currentStats"] = {
                k: (rows.get("current", {}).get("stats") or {}).get(k)
                for k in ("ms", "additionalPreservedRatio", "preparationMs")
            }
            for roi in ROIS.get(scene, []):
                ref, prov = reference(scene, roi["id"])
                m = {v: roi_metrics(d, v, roi, ref) for v in VARIANTS}
                m2 = {v: roi_metrics(d, v, roi, ref, tol=2) for v in VARIANTS}
                entry["rois"][roi["id"]] = {
                    "kind": roi["kind"],
                    "box": roi["box"],
                    "provenance": prov,
                    "metrics": m,
                    "metricsTol2": m2,
                    "files": debug_images(d, out / "roi", roi, ref),
                }
                if roi["kind"] == "TRANSPARENT":
                    continue  # classified apart, not a main criterion
                for label, mm in (("tol1", m), ("tol2", m2)):
                    t = totals.setdefault(f"{set_}/{label}", {v: {} for v in VARIANTS})
                    for v in VARIANTS:
                        for key in (
                            "parquetOverObjectPixels",
                            "oldFloorLeakPixels",
                            "oldFloorHaloFar3pxPixels",
                            "overpaintMissingSeedPixels",
                            "overpaintEdgePixels",
                            "foregroundPixels",
                        ):
                            t[v][key] = t[v].get(key, 0) + mm[v][key]
            data["sets"].setdefault(set_, {})[scene] = entry
            print(
                set_,
                scene,
                {
                    r: {
                        v: (
                            x["metrics"][v]["parquetOverObjectPixels"],
                            x["metrics"][v]["oldFloorLeakPixels"],
                            x["metrics"][v]["boundaryF"],
                            x["metrics"][v]["seedStatus"],
                        )
                        for v in VARIANTS
                    }
                    for r, x in entry["rois"].items()
                },
            )
    data["summary"] = totals
    if "--scaling" in sys.argv:
        data["scaling"] = {
            s: scaling(s) for s in ("petite-piece", "salle-a-manger-meublee", "premibel-chambre")
        }
    (FO / "metrics.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    (FO / "data.js").write_text("window.FINE = " + json.dumps(data) + ";\n", encoding="utf-8")
    print(json.dumps(totals, indent=1))


if __name__ == "__main__":
    main()

"""Foreground Seed Recovery V1 — seed metrics, A/B/C/D render metrics, review data.

    python -m scripts.seed_recovery_report

Variants (tools/seed-recovery-v1.capture.mjs): A s0f0 current seed + Conservative, B s1f0 recovered
seed + Conservative, C s0f1 current seed + Fine Occlusion V1, D s1f1 recovered seed + Fine.
References: review/fine-occlusion-v1/references (approxGT: assistant, ~2 px) or <roi>.human.png
(humanGT). ROIs are used for evaluation only; the solver never reads them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from scripts.fine_occlusion_report import boundary_f, color, gray
from scripts.fine_occlusion_rois import ROIS

ROOT = Path(__file__).resolve().parents[1]
SR = ROOT / "review/foreground-seed-recovery-v1"
CAP = SR / "captures"
REF = ROOT / "review/fine-occlusion-v1/references"
VARIANTS = ["s0f0", "s1f0", "s0f1", "s1f1"]
LABEL = {
    "s0f0": "A seed CURRENT",
    "s1f0": "B seed RECOVERED",
    "s0f1": "C CURRENT + Fine",
    "s1f1": "D RECOVERED + Fine",
}
SEED_REACH = 4
THIN = 8  # source px


def reference(scene: str, roi: str, tol: int) -> tuple[np.ndarray, str]:
    human = REF / scene / f"{roi}.human.png"
    if human.exists():
        ref, kind = gray(human), "humanGT"
    else:
        ref, kind = gray(REF / scene / f"{roi}.png"), "approxGT"
    if tol > 1:
        f = (ref == 255).astype(np.uint8)
        k = np.ones((2 * tol - 1, 2 * tol - 1), np.uint8)
        ref = ref.copy()
        ref[np.bitwise_xor(cv2.dilate(f, k), cv2.erode(f, k)) > 0] = 128
    return ref, kind


def thin_mask(fg: np.ndarray) -> np.ndarray:
    """Reference foreground pixels whose local thickness is <= THIN source px."""
    dt = cv2.distanceTransform(fg.astype(np.uint8), cv2.DIST_L2, 3)
    r = THIN // 2 + 2
    loc = cv2.dilate(dt, np.ones((2 * r + 1, 2 * r + 1), np.uint8))
    return fg & (2 * loc <= THIN + 0.5)


def seed_maps(d: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    # Effective seed = Conservative "confirmed" map (automatic seed + authored
    # source-traced mattes): identical in A and C. Recovery adds only s1f0-added pixels.
    if not (d / "s1f0-added.png").exists():
        return None
    a = gray(d / "s0f0-confirmed.png") >= 128
    added = gray(d / "s1f0-added.png")
    return a, a | (added >= 250), (added > 100) & (added < 200)


def seed_metrics(
    seed: np.ndarray, ref: np.ndarray, cov: np.ndarray, fg_seed_a: np.ndarray
) -> dict[str, Any]:
    fg, floor = ref == 255, (ref == 0) & (cov > 0)
    tp = int((seed & fg).sum())
    fp = int((seed & floor).sum())
    thin = thin_mask(fg)
    missing = fg & ~seed
    # PARTIAL vs ZERO: a missing reference region touching the CURRENT seed (<= 2 px) is partial.
    n, lab = cv2.connectedComponents(missing.astype(np.uint8), connectivity=8)
    near = cv2.dilate(fg_seed_a.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    partial = zero = 0
    for c in range(1, n):
        comp = lab == c
        if (comp & near).any():
            partial += int(comp.sum())
        else:
            zero += int(comp.sum())
    return {
        "foregroundPixels": int(fg.sum()),
        "seedRecall": round(tp / fg.sum(), 4) if fg.any() else None,
        "seedPrecision": round(tp / (tp + fp), 4) if tp + fp else None,
        "thinPixels": int(thin.sum()),
        "thinRecall": round(int((seed & thin).sum()) / thin.sum(), 4) if thin.any() else None,
        "falsePositivePixels": fp,
        "missingPartialSeedPixels": partial,
        "missingZeroSeedPixels": zero,
    }


def render_metrics(d: Path, variant: str, box: list[int], ref: np.ndarray) -> dict[str, Any]:
    x0, y0, x1, y1 = box
    alpha = gray(d / f"{variant}-occlusion.png")[y0:y1, x0:x1] / 255.0
    cov = gray(d / "s0f0-coverage.png")[y0:y1, x0:x1] / 255.0
    vis = cov * (1 - alpha)
    fg, floor = ref == 255, (ref == 0) & (cov > 0)
    dist_fg = cv2.distanceTransform((~fg).astype(np.uint8), cv2.DIST_L2, 3)
    halo = floor & (alpha > 0.5)
    thin = thin_mask(fg)
    pred = ((1 - vis) > 0.5).astype(np.uint8)
    bf = boundary_f(pred, fg.astype(np.uint8), ((cov > 0) | fg).astype(np.uint8))
    return {
        "parquetOverObjectPixels": int((fg & (vis > 0.5)).sum()),
        "parquetOverThinPixels": int((thin & (vis > 0.5)).sum()),
        "oldFloorHaloPixels": int(halo.sum()),
        "oldFloorHaloFar3pxPixels": int((halo & (dist_fg >= 3)).sum()),
        "boundaryF": None if bf is None else round(bf, 4),
    }


def draw_recovery(d: Path, out: Path, box: list[int] | None = None) -> Path | None:
    maps = seed_maps(d)
    photo = color(d / "s0f0-photo.png")
    if maps is None or photo is None:
        return None
    base, rec, medium = maps
    added = gray(d / "s1f0-added.png")
    rejected = gray(d / "s1f0-rejected.png") > 0
    img = photo.copy()
    over = img.copy()
    over[base] = (255, 255, 255)
    over[added >= 250] = (0, 200, 0)
    over[medium] = (0, 150, 255)
    over[rejected] = (0, 0, 255)
    img = (img * 0.45 + over * 0.55).astype(np.uint8)
    rj = d / "s1f0-recovery.json"
    if rj.exists():
        for e in json.loads(rj.read_text(encoding="utf-8"))["endpoints"]:
            col = {"HIGH": (0, 200, 0), "MEDIUM": (0, 150, 255)}.get(
                e.get("confidence"), (0, 0, 255)
            )
            if "corridor" in e:
                (ax, ay), (bx, by) = e["corridor"]
                cv2.line(img, (ax, ay), (bx, by), (255, 200, 0), 1)  # search corridor axis
                cv2.line(
                    img, (ax, ay), (int(ax + 8 * e["tx"]), int(ay + 8 * e["ty"])), col, 2
                )  # tangent
            cv2.circle(img, (e["x"], e["y"]), 3, col, 1)  # endpoint
    if box:
        x0, y0, x1, y1 = box
        img = img[y0:y1, x0:x1]
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), img)
    return out


def main() -> None:
    caps = json.loads((CAP / "captures.json").read_text(encoding="utf-8"))
    data: dict[str, Any] = {"sets": {}, "summary": {}, "allDemo": {}}
    totals: dict[str, Any] = {}
    for set_ in ("demo", "user-import"):
        for scene in sorted({c["scene"] for c in caps if c["set"] == set_}):
            d = CAP / set_ / scene
            rows = {c["variant"]: c for c in caps if c["set"] == set_ and c["scene"] == scene}
            if set(rows) != set(VARIANTS):
                # all-demo scenes (A and D only): recovery statistics, no ROI
                rs = (rows.get("s1f1") or {}).get("recoveryStats")
                data["allDemo"][f"{set_}/{scene}"] = {
                    "recovery": rs,
                    "geomEqual": len({r["geometryHash"] for r in rows.values()}) == 1,
                }
                out = SR / set_ / scene
                p = d / "s1f1-baseSeed.png"
                if p.exists() and (d / "s1f1-recovery.json").exists():
                    for v in ("baseSeed", "added", "rejected", "photo", "recovery"):
                        src = d / f"s1f1-{v}.{'json' if v == 'recovery' else 'png'}"
                        dst = d / f"s1f0-{v}.{'json' if v == 'recovery' else 'png'}"
                        if src.exists() and not dst.exists():
                            dst.write_bytes(src.read_bytes())
                    if not (d / "s0f0-photo.png").exists() and (d / "s1f1-photo.png").exists():
                        (d / "s0f0-photo.png").write_bytes((d / "s1f1-photo.png").read_bytes())
                    draw_recovery(d, out / "recovery-overlay.png")
                    data["allDemo"][f"{set_}/{scene}"]["overlay"] = f"{set_}/{scene}/recovery-overlay.png"
                continue
            out = SR / set_ / scene
            out.mkdir(parents=True, exist_ok=True)
            files: dict[str, str] = {}
            for key, name in (
                ("01-source", "s0f0-photo"),
                ("02-current-seed", "s1f0-baseSeed"),
                ("04-current-render", "s0f0-final"),
                ("05-recovered-render", "s1f0-final"),
                ("06-current-fine-render", "s0f1-final"),
                ("07-recovered-fine-render", "s1f1-final"),
            ):
                img = color(d / f"{name}.png")
                if img is not None:
                    ext = ".jpg" if "render" in key or key == "01-source" else ".png"
                    cv2.imwrite(str(out / f"{key}{ext}"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
                    files[key] = f"{key}{ext}"
            if draw_recovery(d, out / "03-recovered-seed.png"):
                files["03-recovered-seed"] = "03-recovered-seed.png"
            entry: dict[str, Any] = {
                "files": files,
                "rois": {},
                "capture": {
                    v: {
                        k: rows[v].get(k)
                        for k in (
                            "geometryHash",
                            "seedHash",
                            "before",
                            "after",
                            "switches",
                            "firstMs",
                            "mode",
                            "recoveryStats",
                            "analyzeRequests",
                            "errors",
                        )
                    }
                    for v in VARIANTS
                },
            }
            rec = d / "s1f0-recovery.json"
            entry["endpoints"] = (
                json.loads(rec.read_text(encoding="utf-8"))["endpoints"] if rec.exists() else []
            )
            maps = seed_maps(d)
            cov_full = gray(d / "s0f0-coverage.png")
            for roi in ROIS.get(scene, []):
                x0, y0, x1, y1 = roi["box"]
                r_entry: dict[str, Any] = {"kind": roi["kind"], "box": roi["box"], "files": {}}
                for tol in (1, 2):
                    ref, gt = reference(scene, roi["id"], tol)
                    r_entry["gt"] = gt
                    sm: dict[str, Any] = {}
                    if maps:
                        base, recov, medium = (m[y0:y1, x0:x1] for m in maps)
                        cov = cov_full[y0:y1, x0:x1]
                        sm = {
                            "A": seed_metrics(base, ref, cov, base),
                            "B": seed_metrics(recov, ref, cov, base),
                            "mediumPixels": int(medium.sum()),
                            "mediumOnForeground": int((medium & (ref == 255)).sum()),
                            "mediumOnFloor": int((medium & (ref == 0)).sum()),
                        }
                    rm = {v: render_metrics(d, v, roi["box"], ref) for v in VARIANTS}
                    r_entry[f"tol{tol}"] = {"seed": sm, "render": rm}
                    if roi["kind"] != "TRANSPARENT":
                        t = totals.setdefault(
                            f"{set_}/tol{tol}",
                            {"seed": {"A": {}, "B": {}}, "render": {v: {} for v in VARIANTS}},
                        )
                        for ab in ("A", "B"):
                            for key in (
                                "foregroundPixels",
                                "falsePositivePixels",
                                "missingPartialSeedPixels",
                                "missingZeroSeedPixels",
                                "thinPixels",
                            ):
                                if sm:
                                    t["seed"][ab][key] = t["seed"][ab].get(key, 0) + sm[ab][key]
                            if sm:
                                tp = round((sm[ab]["seedRecall"] or 0) * sm[ab]["foregroundPixels"])
                                t["seed"][ab]["tp"] = t["seed"][ab].get("tp", 0) + tp
                                t["seed"][ab]["thinTp"] = t["seed"][ab].get("thinTp", 0) + round(
                                    (sm[ab]["thinRecall"] or 0) * sm[ab]["thinPixels"]
                                )
                        for v in VARIANTS:
                            for key, val in rm[v].items():
                                if key != "boundaryF":
                                    t["render"][v][key] = t["render"][v].get(key, 0) + val
                # ROI crops
                rdir = out / "roi"
                rdir.mkdir(parents=True, exist_ok=True)
                for v in VARIANTS:
                    img = color(d / f"{v}-final.png")
                    if img is None:
                        continue
                    ref, _ = reference(scene, roi["id"], 2)
                    crop = img[y0:y1, x0:x1].copy()
                    alpha = gray(d / f"{v}-occlusion.png")[y0:y1, x0:x1] / 255.0
                    cov = cov_full[y0:y1, x0:x1] / 255.0
                    err = crop.copy()
                    err[(ref == 255) & (cov * (1 - alpha) > 0.5)] = (0, 0, 255)
                    err[(ref == 0) & (cov > 0) & (alpha > 0.5)] = (0, 230, 255)
                    cv2.imwrite(str(rdir / f"{roi['id']}-{v}.png"), crop)
                    cv2.imwrite(str(rdir / f"{roi['id']}-{v}-errors.png"), err)
                    r_entry["files"][v] = f"{roi['id']}-{v}.png"
                    r_entry["files"][f"{v}-errors"] = f"{roi['id']}-{v}-errors.png"
                src = color(d / "s0f0-photo.png")
                cv2.imwrite(str(rdir / f"{roi['id']}-source.png"), src[y0:y1, x0:x1])
                r_entry["files"]["source"] = f"{roi['id']}-source.png"
                if draw_recovery(d, rdir / f"{roi['id']}-seed.png", roi["box"]):
                    r_entry["files"]["seed"] = f"{roi['id']}-seed.png"
                entry["rois"][roi["id"]] = r_entry
            data["sets"].setdefault(set_, {})[scene] = entry
    for t in totals.values():
        for ab in ("A", "B"):
            s = t["seed"][ab]
            if s.get("foregroundPixels"):
                s["seedRecall"] = round(s["tp"] / s["foregroundPixels"], 4)
                s["seedPrecision"] = round(s["tp"] / (s["tp"] + s["falsePositivePixels"]), 4)
                s["thinRecall"] = round(s["thinTp"] / max(1, s["thinPixels"]), 4)
    data["summary"] = totals
    (SR / "metrics.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    (SR / "data.js").write_text("window.SEEDREC = " + json.dumps(data) + ";\n", encoding="utf-8")
    print(json.dumps(totals, indent=1))


if __name__ == "__main__":
    main()

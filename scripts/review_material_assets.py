"""Review + checks for Material Assets V1 (CURRENT asset vs MATERIAL_ASSET_V1).

    python -m scripts.review_material_assets

Inputs: review/material-assets-v1/captures/<label>/<scene>/ (renderer-realism.capture.mjs) and,
for products whose CURRENT capture already exists with identical flags, review/material-finish-v1/.
Only the material asset may change: geometry, masks, lighting, D2, finish, roughness are checked.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path("review/material-assets-v1")
CAP = ROOT / "captures"
FIN = Path("review/material-finish-v1")
SCENES = ["test-salon", "bureau-vide", "salle-a-manger", "premibel-chambre"]
#: product -> (CURRENT capture dir, NEW capture dir)
PAIRS = {
    "CHENF36014": (CAP / "CURRENT-CHENF36014", CAP / "NEW-CHENF36014"),
    "CHENF36015": (CAP / "CURRENT-CHENF36015", CAP / "NEW-CHENF36015"),
    "CHEN38163": (CAP / "CURRENT-CHEN38163", CAP / "NEW-CHEN38163"),
    "CHENF39031": (FIN / "finish-SATIN-CHENF39031", CAP / "NEW-CHENF39031"),
    "CHEN39225": (FIN / "finish-GLOSS-CHEN39225", CAP / "NEW-CHEN39225"),
    "BTRPF39009": (FIN / "finish-UNKNOWN-BTRPF39009", CAP / "NEW-BTRPF39009"),
    "VLAME16012": (CAP / "CURRENT-VLAME16012", CAP / "NEW-VLAME16012"),
}
#: relative crop boxes (x0, y0, x1, y1) chosen on the frames (floor zones)
BOXES = {
    "test-salon": {
        "foreground": (0.28, 0.74, 0.62, 0.99),
        "middle": (0.30, 0.55, 0.64, 0.72),
        "background": (0.20, 0.44, 0.65, 0.52),
        "near-window": (0.08, 0.44, 0.42, 0.60),
        "ten-boards": (0.00, 0.50, 0.40, 0.90),
    },
    "bureau-vide": {
        "foreground": (0.30, 0.78, 0.65, 0.99),
        "middle": (0.30, 0.66, 0.65, 0.78),
        "background": (0.30, 0.60, 0.70, 0.66),
        "near-window": (0.55, 0.60, 0.95, 0.72),
        "ten-boards": (0.00, 0.68, 0.45, 0.99),
    },
    "salle-a-manger": {
        "foreground": (0.25, 0.85, 0.60, 0.99),
        "middle": (0.00, 0.62, 0.30, 0.80),
        "background": (0.70, 0.55, 0.95, 0.65),
        "near-window": (0.00, 0.55, 0.30, 0.68),
        "ten-boards": (0.55, 0.75, 1.00, 0.99),
    },
    "premibel-chambre": {
        "foreground": (0.50, 0.80, 0.95, 0.99),
        "middle": (0.55, 0.55, 0.95, 0.68),
        "background": (0.05, 0.30, 0.40, 0.42),
        "near-window": (0.00, 0.29, 0.30, 0.40),
        "ten-boards": (0.00, 0.42, 0.30, 0.70),
    },
}


def read(path: Path, flags: int = cv2.IMREAD_COLOR) -> Any:
    img = cv2.imread(str(path), flags)
    if img is None:
        raise FileNotFoundError(path)
    return img


def info(d: Path, sid: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((d / sid / "info.json").read_text(encoding="utf-8"))
    return data


def frame(d: Path, sid: str) -> Any:
    return read(d / sid / "frame.png")


def same(a: Path, b: Path, sid: str) -> bool:
    return bool(np.array_equal(frame(a, sid), frame(b, sid)))


def label(img: Any, text: str) -> Any:
    out = img.copy()
    cv2.rectangle(out, (0, 0), (min(out.shape[1], 10 + 9 * len(text)), 22), (20, 20, 20), -1)
    cv2.putText(out, text, (5, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (240, 240, 240), 1, cv2.LINE_AA)
    return out


def lab(img: Any) -> Any:
    x = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    x[..., 0] *= 100 / 255
    x[..., 1:] -= 128
    return x


def sharpness(img: Any) -> float:
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    return float(cv2.Laplacian(g, cv2.CV_32F).var())


def crop(img: Any, box: tuple[float, float, float, float]) -> Any:
    h, w = img.shape[:2]
    x0, y0, x1, y1 = box
    return img[int(y0 * h) : int(y1 * h), int(x0 * w) : int(x1 * w)]


def light_signature(i: dict[str, Any]) -> Any:
    r = (i.get("presentation") or {}).get("realism") or {}
    mr = r.get("materialResponse") or {}
    return {
        "exposure": r.get("exposure"),
        "materialSeed": r.get("materialSeed"),
        "coringK": r.get("chosenCoringK"),
        "light": mr.get("light"),
        "finish": mr.get("finish"),
        "roughness": mr.get("roughness"),
        "specF0": mr.get("specF0"),
        "lightShare": mr.get("lightShare"),
        "separation": mr.get("separation"),
    }


def compare(pid: str, sid: str, out: Path) -> dict[str, Any]:
    cur_d, new_d = PAIRS[pid]
    ci, ni = info(cur_d, sid), info(new_d, sid)
    cur, new = frame(cur_d, sid), frame(new_d, sid)
    cov = read(CAP / "CURRENT-CHENF36014" / sid / "coverage.png", 0)
    occ = read(CAP / "CURRENT-CHENF36014" / sid / "occlusion.png", 0)
    floor = (cov > 127) & (occ < 20)
    d = np.abs(cur.astype(int) - new.astype(int)).max(2)
    mr = ((ni.get("presentation") or {}).get("realism") or {}).get("materialResponse") or {}
    res: dict[str, Any] = {
        "identical": bool(d.max() == 0),
        "geometryHashesEqual": all(
            ci["hashes"][k] == ni["hashes"][k] for k in ("coverage", "occlusion", "projection")
        ),
        "lightingEqual": light_signature(ci) == light_signature(ni),
        "floorMeanAbs": round(float(d[floor].mean()), 3),
        "floorP99Abs": int(np.percentile(d[floor], 99)),
        "floorChangedPct": round(100 * float((d[floor] > 2).mean()), 2),
        "colorDeltaE76Mean": round(
            float(np.linalg.norm(lab(new)[floor].mean(0) - lab(cur)[floor].mean(0))), 3
        ),
        "microAmp": [
            ((ci["presentation"].get("realism") or {}).get("materialResponse") or {}).get("micro"),
            mr.get("micro"),
        ],
        "materialAsset": mr.get("materialAsset"),
        "fallbackReason": ni["presentation"].get("fallbackReason"),
        "gpuDrawMs": [
            ci["gpuDrawMs"] and round(ci["gpuDrawMs"], 1),
            ni["gpuDrawMs"] and round(ni["gpuDrawMs"], 1),
        ],
        "errors": len(ni["pageErrors"]) + len(ni["consoleErrors"]),
    }
    cv2.imwrite(str(out / f"{pid}-CURRENT.png"), cur)
    cv2.imwrite(str(out / f"{pid}-NEW.png"), new)
    amp = np.clip(128 + (new.astype(int) - cur.astype(int)) * 8, 0, 255).astype(np.uint8)
    cv2.imwrite(str(out / f"{pid}-diff-x8.png"), amp)
    sh = {}
    for zone, box in BOXES[sid].items():
        a, b = crop(cur, box), crop(new, box)
        sh[zone] = [round(sharpness(a), 1), round(sharpness(b), 1)]
        cv2.imwrite(
            str(out / f"crop-{pid}-{zone}.jpg"),
            np.hstack([label(a, "CURRENT"), label(b, "NEW")]),
            [cv2.IMWRITE_JPEG_QUALITY, 93],
        )
    # 200 % nearest neighbour of the foreground centre (inspection only, no sharpening)
    fg = BOXES[sid]["foreground"]
    a, b = crop(cur, fg), crop(new, fg)
    h, w = a.shape[:2]
    c = (slice(h // 4, h // 4 + h // 2), slice(w // 4, w // 4 + w // 2))
    z = [cv2.resize(x[c], None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST) for x in (a, b)]
    cv2.imwrite(
        str(out / f"crop-{pid}-foreground-200nn.png"),
        np.hstack([label(z[0], "CURRENT 200% NN"), label(z[1], "NEW 200% NN")]),
    )
    res["laplacianVarByZone"] = sh
    return res


def write_gallery_data() -> None:
    """Metadata for the comparator: manifest entries, audit summary, atlas audit (ASCII JS)."""
    manifest = json.loads(
        Path("web/data/material-assets-v1/manifest.json").read_text(encoding="utf-8")
    )
    audit = Path("review/material-assets-v1/audit")
    rows = json.loads((audit / "products.json").read_text(encoding="utf-8"))
    products = {r["productId"]: r for r in rows}
    keys = ("name", "finish", "aspect", "pattern", "widthMm", "lengthMm", "family")
    data = {
        "assets": {pid: manifest["assets"][pid] for pid in PAIRS},
        "catalog": {pid: {k: products[pid].get(k) for k in keys} for pid in PAIRS},
        "summary": json.loads((audit / "summary.json").read_text(encoding="utf-8")),
        "atlases": json.loads((audit / "atlases.json").read_text(encoding="utf-8")),
    }
    js = "window.GALLERY = " + json.dumps(data) + ";\n"
    (ROOT / "gallery-data.js").write_text(js, encoding="ascii")


def main() -> None:
    checks: dict[str, Any] = {}
    for sid in SCENES:
        out = ROOT / "review" / sid
        out.mkdir(parents=True, exist_ok=True)
        r: dict[str, Any] = {"products": {pid: compare(pid, sid, out) for pid in PAIRS}}
        # flag OFF = previous lot, pixel for pixel (CHENF36014, same scenes and flags)
        r["flagOffPixelIdenticalToMaterialFinishV1"] = same(
            CAP / "CURRENT-CHENF36014", FIN / "finish-MAT-CHENF36014", sid
        )
        new = info(CAP / "NEW-CHENF36014", sid)
        r["productChange"] = {
            "lightPreparations": [
                new["presentation"]["preparations"],
                new["presentationAfter"]["preparations"],
            ],
            "mapUploads": (new["presentationAfter"].get("realism") or {}).get("uploads"),
            "lightDirectionComputations": (
                (new["presentationAfter"].get("realism") or {}).get("materialResponse") or {}
            ).get("geometryComputations"),
            "switchMs": [round(x["ms"]) for x in new["switches"]],
            "switchAssets": [
                (
                    x["id"],
                    (
                        ((x.get("realism") or {}).get("materialResponse") or {}).get(
                            "materialAsset"
                        )
                        or {}
                    ).get("albedo"),
                    (
                        ((x.get("realism") or {}).get("materialResponse") or {}).get(
                            "materialAsset"
                        )
                        or {}
                    ).get("microNormalScale"),
                )
                for x in new["switches"]
            ],
        }
        if sid == "test-salon":
            r["markerEqualsDevQuery"] = same(
                CAP / "marker-NEW-CHENF36014", CAP / "NEW-CHENF36014", sid
            )
            r["killSwitchEqualsCurrent"] = same(
                CAP / "killswitch-CHENF36014", CAP / "CURRENT-CHENF36014", sid
            )
            r["deterministicRepeat"] = same(
                CAP / "repeat-NEW-CHENF36014", CAP / "NEW-CHENF36014", sid
            )
            mob = info(CAP / "mobile-NEW-CHENF36014", sid)
            r["mobile"] = {
                "identicalToDesktop": same(
                    CAP / "mobile-NEW-CHENF36014", CAP / "NEW-CHENF36014", sid
                ),
                "errors": len(mob["pageErrors"]) + len(mob["consoleErrors"]),
                "gpuDrawMs": round(mob["gpuDrawMs"], 1),
            }
            dn = {
                k: read(CAP / f"debug-normal-{k}-CHENF36014" / sid / "frame.png")
                for k in ("CURRENT", "NEW")
            }
            cov = read(CAP / "CURRENT-CHENF36014" / sid / "coverage.png", 0) > 127
            # debug normal = micro-perturbed normal; deviation from the floor median = relief
            dev = {
                k: np.abs(v.astype(int) - np.median(v[cov], 0).astype(int)).max(2)[cov]
                for k, v in dn.items()
            }
            r["microNormalDeviation"] = {
                k: {"mean": round(float(v.mean()), 3), "p99": int(np.percentile(v, 99))}
                for k, v in dev.items()
            }
            cv2.imwrite(str(out / "debug-normal-CURRENT.png"), dn["CURRENT"])
            cv2.imwrite(str(out / "debug-normal-NEW.png"), dn["NEW"])
        checks[sid] = r
    (ROOT / "checks.json").write_text(
        json.dumps(checks, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    (ROOT / "checks.js").write_text(
        "window.CHECKS = " + json.dumps(checks) + ";\n", encoding="ascii"
    )
    write_gallery_data()
    for sid, r in checks.items():
        print(
            sid,
            json.dumps({k: v for k, v in r.items() if k != "products"}, ensure_ascii=False)[:900],
        )
        for pid, p in r["products"].items():
            print(
                "  ",
                pid,
                {
                    k: p[k]
                    for k in (
                        "identical",
                        "geometryHashesEqual",
                        "lightingEqual",
                        "floorMeanAbs",
                        "floorChangedPct",
                        "colorDeltaE76Mean",
                        "microAmp",
                        "fallbackReason",
                        "errors",
                    )
                },
            )


if __name__ == "__main__":
    main()

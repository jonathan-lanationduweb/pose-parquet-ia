"""Occlusion Halo V1 — metrics on the edge-policy outputs (DEV ONLY).

    python -m scripts.occlusion_halo_report [offline|browser]

offline : review/occlusion-halo-v1/offline/<scene>/<V>-alpha.u8 (occlusion-halo-v1.offline.mjs)
browser : review/occlusion-halo-v1/captures/user-import/<scene>/<V>-occlusion.png (real renders)
Per ROI (approxGT, +-1 px band ignored as in the previous lots): parquetOverObject, oldFloorHalo
1 px / >=2 px / >=3 px (distance to the reference object), boundary F, foreground recall/precision;
per scene: preserved source pixels by distance to the REAL seed (0, 0-1, 1-2, 2-3, 3-5, >5 px).
Writes review/occlusion-halo-v1/metrics-<mode>.json and crops/<scene>/<roi>.png.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from scripts.fine_occlusion_report import boundary_f
from scripts.fine_occlusion_rois import ROIS
from scripts.seed_recovery_report import reference

ROOT = Path(__file__).resolve().parents[1]
OH = ROOT / "review/occlusion-halo-v1"
SCENES = ["petite-piece", "premibel-chambre", "salle-a-manger-meublee"]
VARIANTS = ["A", "B", "C", "D"]
BROWSER = {"A": "s0f0", "B": "s0f1", "C": "s0f0h1", "D": "s0f1h1"}
BUCKETS = [
    (0.0, 0.0, "0"),
    (0.0, 1.0, "0-1"),
    (1.0, 2.0, "1-2"),
    (2.0, 3.0, "2-3"),
    (3.0, 5.0, "3-5"),
    (5.0, 1e9, ">5"),
]


def load(scene: str, mode: str, v: str) -> dict[str, np.ndarray]:
    meta = json.loads((OH / "inputs" / scene / "meta.json").read_text(encoding="utf-8"))
    w, h = meta["width"], meta["height"]

    def u8(p: Path) -> np.ndarray:
        return np.fromfile(p, np.uint8).reshape(h, w)

    inp = OH / "inputs" / scene
    out: dict[str, np.ndarray] = {
        "coverage": u8(inp / "coverage.u8"),
        "rgb": np.fromfile(inp / "rgba.u8", np.uint8).reshape(h, w, 4)[..., :3],
        "seed": u8(OH / "offline" / scene / "B-seed.u8") >= 128,
    }
    if mode == "offline":
        out["alpha"] = u8(OH / "offline" / scene / f"{v}-alpha.u8")
        tri = OH / "offline" / scene / f"{v}-trimap.u8"
        out["trimap"] = u8(tri) if tri.exists() else None
    else:
        d = OH / "captures/user-import" / scene
        out["alpha"] = cv2.imread(str(d / f"{BROWSER[v]}-occlusion.png"), 0)
        tri = d / f"{BROWSER[v]}-trimap.png"
        out["trimap"] = cv2.imread(str(tri), 0) if tri.exists() else None
        fin = d / f"{BROWSER[v]}-final.png"
        out["final"] = cv2.imread(str(fin)) if fin.exists() else None
    return out


def roi_metrics(m: dict[str, np.ndarray], box: list[int], ref: np.ndarray) -> dict[str, Any]:
    """ref = approxGT with the +-1 px tolerance of the previous lots (floor starts ~3.8 px from the
    object), so a 1-2 px ring is not measurable against it: the 1 px / >=2 / >=3 halo buckets are
    measured against the REAL seed (source pixels kept OUTSIDE the seed, on the floor domain)."""
    x0, y0, x1, y1 = box
    alpha = m["alpha"][y0:y1, x0:x1] / 255.0
    cov = m["coverage"][y0:y1, x0:x1] / 255.0
    seed = m["seed"][y0:y1, x0:x1]
    vis = cov * (1 - alpha)
    fg, floor = ref == 255, (ref == 0) & (cov > 0)
    dist = cv2.distanceTransform((~fg).astype(np.uint8), cv2.DIST_L2, 3)
    dseed = cv2.distanceTransform((~m["seed"]).astype(np.uint8), cv2.DIST_L2, 5)[y0:y1, x0:x1]
    keep = alpha > 0.5
    out_seed = keep & ~seed & (cov > 0)
    pred = ((1 - vis) > 0.5).astype(np.uint8)
    bf = boundary_f(pred, fg.astype(np.uint8), ((cov > 0) | fg).astype(np.uint8))
    tp = int((fg & keep).sum())
    fp = int((floor & keep).sum())
    return {
        "parquetOverObject": int((fg & (vis > 0.5)).sum()),
        "oldFloorHalo1px": int((out_seed & (dseed <= 1.01)).sum()),
        "oldFloorHaloGe2px": int((out_seed & (dseed > 1.01)).sum()),
        "oldFloorHaloGe3px": int((out_seed & (dseed > 2.01)).sum()),
        "oldFloorHaloRefGe3px": int((floor & keep & (dist >= 3)).sum()),
        "oldFloorInSeedRef": int((floor & keep & seed).sum()),
        "boundaryF": None if bf is None else round(bf, 4),
        "foregroundRecall": round(tp / max(1, int(fg.sum())), 4),
        "foregroundPrecision": round(tp / max(1, tp + fp), 4),
    }


def seed_buckets(m: dict[str, np.ndarray], box: list[int] | None = None) -> dict[str, int]:
    d = cv2.distanceTransform((~m["seed"]).astype(np.uint8), cv2.DIST_L2, 5)
    kept = (m["alpha"] > 127) & (m["coverage"] > 0)
    if box:
        x0, y0, x1, y1 = box
        sl = np.zeros_like(kept)
        sl[y0:y1, x0:x1] = True
        kept &= sl
    out = {}
    for lo, hi, name in BUCKETS:
        sel = (d == 0) if hi == 0 else (d > lo) & (d <= hi)
        out[name] = int((kept & sel).sum())
    return out


def crop_panel(m: dict[str, np.ndarray], box: list[int], label: str) -> np.ndarray:
    x0, y0, x1, y1 = box
    rgb = m["rgb"][y0:y1, x0:x1, ::-1].copy()
    seed = m["seed"][y0:y1, x0:x1]
    alpha = m["alpha"][y0:y1, x0:x1]
    cov = m["coverage"][y0:y1, x0:x1] > 0
    d = cv2.distanceTransform((~m["seed"]).astype(np.uint8), cv2.DIST_L2, 5)[y0:y1, x0:x1]
    tri = m["trimap"][y0:y1, x0:x1] if m.get("trimap") is not None else None
    panels = [rgb]
    s = rgb.copy()
    s[seed] = (s[seed] * 0.4 + np.array([255, 80, 0]) * 0.6).astype(np.uint8)
    panels.append(s)
    t = np.zeros_like(rgb)
    if tri is not None:
        t[tri == 255] = (255, 255, 255)
        t[tri == 128] = (0, 200, 255)
    else:
        t[seed] = (255, 255, 255)
    panels.append(t)
    panels.append(cv2.cvtColor(alpha, cv2.COLOR_GRAY2BGR))
    dn = np.clip(d * 40, 0, 255).astype(np.uint8)
    panels.append(cv2.applyColorMap(dn, cv2.COLORMAP_VIRIDIS))
    kept = (alpha > 127) & cov
    p = rgb.copy()
    p[kept & ~seed] = (0, 200, 0)
    p[kept & (d >= 3)] = (0, 0, 255)  # RED: source kept >= 3 px from the seed
    panels.append(p)
    if m.get("final") is not None:
        panels.append(m["final"][y0:y1, x0:x1])
    row = np.hstack([np.pad(q, ((0, 0), (0, 2), (0, 0))) for q in panels])
    cv2.putText(row, label, (2, 10), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 255, 255), 1)
    return row


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "offline"
    res: dict[str, Any] = {"mode": mode, "rois": {}, "seedBuckets": {}}
    for scene in SCENES:
        data = {v: load(scene, mode, v) for v in VARIANTS}
        res["seedBuckets"][scene] = {v: seed_buckets(data[v]) for v in VARIANTS}
        for r in ROIS[scene]:
            rid, box = r["id"], r["box"]
            ref, kind = reference(scene, rid, 2)
            row: dict[str, Any] = {"scene": scene, "refKind": kind}
            for v in VARIANTS:
                buckets = seed_buckets(data[v], box)
                row[v] = roi_metrics(data[v], box, ref) | {"seedBuckets": buckets}
            res["rois"][rid] = row
            rows = [crop_panel(data[v], box, v) for v in VARIANTS]
            img = np.vstack(rows)
            out = OH / f"crops-{mode}" / scene
            out.mkdir(parents=True, exist_ok=True)
            for z in (1, 2, 4):
                cv2.imwrite(
                    str(out / f"{rid}-x{z}.png"),
                    cv2.resize(img, None, fx=z, fy=z, interpolation=cv2.INTER_NEAREST),
                )
    (OH / f"metrics-{mode}.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    keys = [
        "parquetOverObject",
        "oldFloorHalo1px",
        "oldFloorHaloGe2px",
        "oldFloorHaloGe3px",
        "oldFloorHaloRefGe3px",
        "boundaryF",
        "foregroundRecall",
        "foregroundPrecision",
    ]
    short = ["pOO", "h1", "h2+", "h3+", "ref3", "bF", "rec", "prec"]
    for rid, row in res["rois"].items():
        print(
            rid[:24].ljust(24),
            "  ".join(
                f"{v}["
                + " ".join(f"{s}={row[v][k]}" for k, s in zip(keys, short, strict=True))
                + "]"
                for v in VARIANTS
            ),
        )
    for scene, b in res["seedBuckets"].items():
        print(scene, json.dumps(b))


if __name__ == "__main__":
    main()

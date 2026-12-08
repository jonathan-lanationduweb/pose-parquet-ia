"""Foreground Seed Decontamination V1 — metrics + overlays (DEV ONLY).

    python -m scripts.seed_decontamination_report [offline|browser] [variants]

offline : review/seed-decontamination-v1/offline/<scene>/<V>-{alpha,seed,classes}.u8
browser : review/seed-decontamination-v1/captures/user-import/<scene>/<v>-*.png
Per ROI (approxGT, previous-lot tolerance): seed pixels, estimated contamination (UNKNOWN + FLOOR),
removed, -> UNKNOWN, foreground recall / precision, parquetOverObject, old-floor halo (seed-based
>=2 / >=3 px and approxGT >=3 px), boundary F, oldFloorInsideSeed (seed pixels on the reference
floor that still keep the photo). Overlays 4:1 nearest: GREEN kept, ORANGE unknown, RED removed
to floor, BLUE protected medial axis / core.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from scripts.fine_occlusion_rois import ROIS
from scripts.occlusion_halo_report import roi_metrics
from scripts.seed_recovery_report import reference

ROOT = Path(__file__).resolve().parents[1]
SD = ROOT / "review/seed-decontamination-v1"
SCENES = ["petite-piece", "premibel-chambre", "salle-a-manger-meublee"]
BROWSER = {"A": "a", "E": "e"}


def load(scene: str, mode: str, v: str) -> dict[str, np.ndarray]:
    meta = json.loads((SD / "inputs" / scene / "meta.json").read_text(encoding="utf-8"))
    w, h = meta["width"], meta["height"]

    def u8(p: Path) -> np.ndarray:
        return np.fromfile(p, np.uint8).reshape(h, w)

    inp = SD / "inputs" / scene
    out: dict[str, np.ndarray] = {
        "coverage": u8(inp / "coverage.u8"),
        "rgb": np.fromfile(inp / "rgba.u8", np.uint8).reshape(h, w, 4)[..., :3],
    }
    if mode == "offline":
        d = SD / "offline" / scene
        out["alpha"] = u8(d / f"{v}-alpha.u8")
        out["seed"] = u8(d / "A-seed.u8") >= 128
        cls = d / f"{v}-classes.u8"
        out["classes"] = u8(cls) if cls.exists() else np.zeros((h, w), np.uint8)
    else:
        d = SD / "captures/user-import" / scene
        out["alpha"] = cv2.imread(str(d / f"{BROWSER[v]}-occlusion.png"), 0)
        out["seed"] = cv2.imread(str(d / f"{BROWSER[v]}-seed.png"), 0) >= 128
        cls = d / f"{BROWSER[v]}-deconClasses.png"
        out["classes"] = cv2.imread(str(cls), 0) if cls.exists() else np.zeros((h, w), np.uint8)
        fin = d / f"{BROWSER[v]}-final.png"
        if fin.exists():
            out["final"] = cv2.imread(str(fin))
    return out


def decon_metrics(m: dict[str, np.ndarray], box: list[int], ref: np.ndarray) -> dict[str, Any]:
    x0, y0, x1, y1 = box
    seed = m["seed"][y0:y1, x0:x1]
    cls = m["classes"][y0:y1, x0:x1]
    keep = m["alpha"][y0:y1, x0:x1] > 127
    cov = m["coverage"][y0:y1, x0:x1] > 0
    floor = (ref == 0) & cov
    return {
        "seedPixels": int(seed.sum()),
        "estimatedContamination": int(((cls == 192) | (cls == 255)).sum()),
        "removedToFloor": int((cls == 255).sum()),
        "movedToUnknown": int((cls == 192).sum()),
        "protected": int((cls == 64).sum()),
        "oldFloorInsideSeed": int((seed & floor & keep).sum()),
        "oldFloorInsideSeedParquetOnly": int((seed & floor & keep & ~plinth_mask(box)).sum()),
    }


#: approxGT ROIs annotate only the leg: other surfaces inside the floor domain count as "floor". For
#: P2 the wall skirting (plinth) crosses the ROI: its lower edge, measured on the photo, is the line
#: (440, 882) -> (600, 844) in source px. Pixels above it are plinth, not old parquet.
PLINTH_LINES = {(480, 840, 560, 985): ((440, 882), (600, 844))}


def plinth_mask(box: list[int]) -> np.ndarray:
    x0, y0, x1, y1 = box
    out = np.zeros((y1 - y0, x1 - x0), bool)
    line = PLINTH_LINES.get(tuple(box))
    if line:
        (ax, ay), (bx, by) = line
        xs = np.arange(x0, x1)
        yl = ay + (xs - ax) * (by - ay) / (bx - ax)
        out = np.arange(y0, y1)[:, None] < yl[None, :]
    return out


def overlay(m: dict[str, np.ndarray], box: list[int], label: str) -> np.ndarray:
    x0, y0, x1, y1 = box
    rgb = m["rgb"][y0:y1, x0:x1, ::-1].copy()
    cls = m["classes"][y0:y1, x0:x1]
    o = rgb.copy()
    for v, col in (
        (128, (0, 200, 0)),
        (192, (0, 140, 255)),
        (255, (0, 0, 255)),
        (64, (255, 80, 0)),
    ):
        o[cls == v] = (o[cls == v] * 0.35 + np.array(col) * 0.65).astype(np.uint8)
    panels = [rgb, o, cv2.cvtColor(m["alpha"][y0:y1, x0:x1], cv2.COLOR_GRAY2BGR)]
    if "final" in m:
        panels.append(m["final"][y0:y1, x0:x1])
    row = np.hstack([np.pad(p, ((0, 0), (0, 2), (0, 0))) for p in panels])
    cv2.putText(row, label, (2, 10), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 255, 255), 1)
    return row


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "offline"
    variants = (
        list(sys.argv[2])
        if len(sys.argv) > 2
        else (["A", "B", "C", "D", "E"] if mode == "offline" else ["A", "E"])
    )
    res: dict[str, Any] = {"mode": mode, "rois": {}}
    for scene in SCENES:
        data = {v: load(scene, mode, v) for v in variants}
        for r in ROIS[scene]:
            rid, box = r["id"], r["box"]
            ref, kind = reference(scene, rid, 2)
            row: dict[str, Any] = {"scene": scene, "refKind": kind}
            for v in variants:
                row[v] = roi_metrics(data[v], box, ref) | decon_metrics(data[v], box, ref)
            res["rois"][rid] = row
            img = np.vstack([overlay(data[v], box, v) for v in variants])
            out = SD / f"crops-{mode}" / scene
            out.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(
                str(out / f"{rid}-x4.png"),
                cv2.resize(img, None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST),
            )
    (SD / f"metrics-{mode}.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    keys = [
        ("parquetOverObject", "pOO"),
        ("oldFloorInsideSeed", "inSeed"),
        ("oldFloorInsideSeedParquetOnly", "inSeedPq"),
        ("oldFloorHaloGe2px", "h2"),
        ("oldFloorHaloRefGe3px", "ref3"),
        ("removedToFloor", "rm"),
        ("movedToUnknown", "unk"),
        ("foregroundRecall", "rec"),
        ("foregroundPrecision", "prec"),
        ("boundaryF", "bF"),
    ]
    for rid, row in res["rois"].items():
        print(
            rid[:20].ljust(20),
            " | ".join(v + " " + " ".join(f"{s}={row[v][k]}" for k, s in keys) for v in variants),
        )


if __name__ == "__main__":
    main()

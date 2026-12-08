"""Offline native-source edge evaluation, reusing the existing dependency-audit env."""

# Direct invocation adds the repo before importing the experimental service.
# ruff: noqa: E402
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from time import perf_counter
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cv2
import numpy as np
from PIL import Image

from app.services.edge_compositing import decontaminate, prepare_edges
from scripts.edge_pymatting_experiment import local_pymatting

OUT = ROOT / "review/edge-compositing-v1"
SCENES = ["thin-legs", "sofa", "plant", "petite-piece"]


def run(scene: str, use_matting: bool = False) -> None:
    cv2.setNumThreads(2)
    p = OUT / scene
    rgb = np.array(Image.open(p / "original.png").convert("RGB"))

    def read(name: str) -> np.ndarray[Any, Any]:
        return np.array(Image.open(p / f"{name}.png").convert("L"))

    logical, alpha, floor = read("logical") > 127, read("alpha"), read("floor") > 127
    rug, objects = read("rug") > 127, read("objects") > 127
    clock = perf_counter()
    edge = prepare_edges(rgb, logical, alpha, floor, rug, objects)
    method = "pymatting" if use_matting else "analytic"
    matting = {"importMs": 0, "mattingMs": 0, "rois": [], "fullPhotoMatting": False}
    candidate = None
    if use_matting:
        candidate, matting = local_pymatting(edge)
    result = decontaminate(edge, candidate)
    elapsed = (perf_counter() - clock) * 1000
    path = p / method
    path.mkdir(exist_ok=True)
    clean, new_alpha = result["foreground"], result["alpha"]
    rgba = np.dstack([clean, np.rint(new_alpha * 255).astype("uint8")])
    Image.fromarray(clean).save(path / "foreground.png")
    Image.fromarray((result["active"] * 255).astype("uint8")).save(path / "active.png")
    Image.fromarray(np.rint(new_alpha * 255).astype("uint8")).save(path / "alpha.png")
    Image.fromarray(edge["trimap"]).save(path / "trimap.png")
    Image.fromarray((edge["thinLock"] * 255).astype("uint8")).save(path / "thin-lock.png")
    # Heuristic pixel classifications. They are not human alpha annotations.
    classes = np.zeros(alpha.shape, np.uint8)
    band = edge["band"]
    classes[band] = 1  # uncertain/good edge, no supported change
    classes[result["active"] & (new_alpha < 0.04) & (alpha > 127)] = 2  # old floor / too large
    classes[result["active"] & (new_alpha > 0.98) & (alpha < 128)] = 5  # too small
    classes[result["active"] & (new_alpha > 0.04) & (new_alpha < 0.98)] = 3  # halo/transition
    colors = np.array(
        [[0, 0, 0], [40, 200, 60], [255, 80, 20], [255, 210, 0], [220, 40, 220], [0, 180, 240]],
        np.uint8,
    )
    overlay = rgb.copy()
    mask = classes > 0
    overlay[mask] = (overlay[mask] * 0.25 + colors[classes[mask]] * 0.75).astype("uint8")
    Image.fromarray(overlay).save(path / "classification.png")
    b, f, c = edge["background"], edge["foreground"], edge["sourceLinear"]
    from app.services.edge_compositing import linear_rgb

    def dist(v: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
        return np.sum((v - b) ** 2, axis=2) < np.sum((v - f) ** 2, axis=2)

    contour = (
        cv2.morphologyEx(logical.astype("uint8"), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0
    )
    length = max(1, np.count_nonzero(contour & floor) / 2)
    metrics = {
        "scene": scene,
        "method": method,
        "source": [rgb.shape[1], rgb.shape[0]],
        "sourceHash": hashlib.sha256(rgb.tobytes()).hexdigest(),
        "foregroundHash": hashlib.sha256(rgba.tobytes()).hexdigest(),
        "humanAlphaGT": False,
        "radiusSourcePx": edge["radius"],
        "unknownBandPixels": int(band.sum()),
        "reliablePixels": int(edge["reliable"].sum()),
        "activePixels": int(result["active"].sum()),
        "fallbackColorPixels": result["fallbackPixels"],
        "thinLockPixels": int(edge["thinLock"].sum()),
        "thinLockLostPixels": int(
            np.count_nonzero(new_alpha[edge["thinLock"]] < edge["current"][edge["thinLock"]])
        ),
        "coreAlphaChangedPixels": int(
            np.count_nonzero(
                np.abs(new_alpha[edge["core"]] - edge["current"][edge["core"]]) > 0.003
            )
        ),
        "oldFloorLikeForegroundBefore": int(np.count_nonzero(band & (alpha > 12) & dist(c))),
        "oldFloorLikeForegroundAfter": int(
            np.count_nonzero(band & (new_alpha > 0.05) & dist(linear_rgb(clean)))
        ),
        "transitionWidthProxyBefore": float(
            np.count_nonzero(band & (alpha > 10) & (alpha < 250)) / length
        ),
        "transitionWidthProxyAfter": float(
            np.count_nonzero(band & (new_alpha > 0.04) & (new_alpha < 0.98)) / length
        ),
        "timing": {
            **edge["timing"],
            **{k: v for k, v in matting.items() if k != "rois"},
            "decontaminationMs": result["decontaminationMs"],
            "totalPhotoMs": elapsed,
        },
        "mattingROIs": matting["rois"],
        "productDependentInputs": False,
        "photoBuilds": 1,
        "classificationLegend": {
            "1": "UNRESOLVED_OR_GOOD",
            "2": "OLD_FLOOR_FRINGE/MASK_TOO_LARGE",
            "3": "EDGE_HALO/SOFT_EDGE",
            "5": "MASK_TOO_SMALL",
        },
    }
    (path / "result.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(scene, method, metrics["activePixels"], round(elapsed, 1), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", choices=SCENES)
    parser.add_argument("--pymatting", action="store_true")
    args = parser.parse_args()
    for scene in [args.scene] if args.scene else SCENES:
        run(scene, args.pymatting)

"""Reproduce private placement pairs using cached masks, without model inference."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from app.services.floor_scene import estimate_perspective

ROOT = Path("review/parquet-placement")


def prepare() -> None:
    timings = []
    for name in ["thin-legs", "sofa", "plant", "dark"]:
        source = Path("review/foreground-mask-v5") / name
        raw = json.loads((source / "after.json").read_text(encoding="utf8"))
        image = cv2.imread(str(source / "01-original.png"))
        if image is None:
            raise FileNotFoundError(source)
        image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        h, w = image.shape[:2]
        mask = np.load(source / "floor.npy", allow_pickle=False)
        if mask.shape != (h, w):
            mask = cv2.resize(mask.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0
        started = perf_counter()
        estimate = estimate_perspective(mask, image_rgb=image)
        if estimate is None:
            raise ValueError(f"No floor geometry for {name}")
        elapsed = (perf_counter() - started) * 1000
        camera = estimate.camera
        pair = camera.get("selectedPair")
        dest = ROOT / name
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "previous.json").write_text(json.dumps(raw), encoding="utf8")
        raw["camera"].update(horizon=estimate.horizon, focalPx=estimate.focal_px)
        if pair:
            raw["camera"]["vanishingPoints"] = [
                {k: p[k] for k in ["x", "y"]} for p in [camera["vanishingPoints"][i] for i in pair]
            ]
        elif estimate.vanishing:
            raw["camera"]["vanishingPoints"] = [
                dict(zip(["x", "y"], estimate.vanishing, strict=True))
            ]
        (dest / "new.json").write_text(json.dumps(raw), encoding="utf8")
        timings.append(
            {
                "scene": name,
                "cameraSolvingMs": elapsed,
                "segments": camera.get("segments"),
                "hypotheses": len(camera.get("hypotheses", [])),
                "horizon": estimate.horizon,
                "method": estimate.method,
                "newInference": False,
            }
        )
    (ROOT / "python-camera-performance.json").write_text(
        json.dumps(timings, indent=2), encoding="utf8"
    )


def performance() -> None:
    rows = []
    for name in ["thin-legs", "sofa", "plant", "dark"]:
        source = Path("review/foreground-mask-v5") / name
        image = cv2.imread(str(source / "01-original.png"))
        if image is None:
            raise FileNotFoundError(source)
        image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        h, w = image.shape[:2]
        mask = np.load(source / "floor.npy", allow_pickle=False)
        if mask.shape != (h, w):
            mask = cv2.resize(mask.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0
        start = perf_counter()
        p = estimate_perspective(mask, image_rgb=image)
        if p is None:
            raise ValueError(f"No floor geometry for {name}")
        rows.append(
            {
                "scene": name,
                "cameraSolvingMs": (perf_counter() - start) * 1000,
                "segments": p.camera.get("segments"),
                "hypotheses": len(p.camera.get("hypotheses", [])),
                "newInference": False,
            }
        )
    (ROOT / "python-camera-performance.json").write_text(
        json.dumps(rows, indent=2), encoding="utf8"
    )
    print(json.dumps(rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--performance", action="store_true")
    args = parser.parse_args()
    cv2.setNumThreads(2)
    ROOT.mkdir(parents=True, exist_ok=True)
    if args.prepare:
        prepare()
    if args.performance:
        performance()

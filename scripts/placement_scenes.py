"""Placement Engine V1 — full SceneData per scene, flag OFF (CURRENT) vs flag ON (NEW).

    python -m scripts.placement_scenes [sceneId ...]

Same `build_experimental_scene` as /v1/analyze-room (quality pass), from the one-time segmentation
cache. Writes review/placement-engine-v1/scenes/{current,new}/<scene>.json (+ timings). The two runs
differ ONLY by `placement_v1`.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

from app.services.floor_scene import build_experimental_scene
from app.services.image_loader import load_image

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "review/automatic-placement-v1/cache"
OUT = ROOT / "review/placement-engine-v1/scenes"


def main() -> None:
    rooms = json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    wanted = set(sys.argv[1:])
    timings = {}
    for s in rooms:
        sid = s["id"]
        if wanted and sid not in wanted:
            continue
        img = load_image((ROOT / "web/assets/images" / s["image"]).read_bytes())
        c = np.load(CACHE / f"{sid}.npz")
        mask, labels = c["mask"], c["labels"].astype(np.int32)
        meta = json.loads((CACHE / f"{sid}.json").read_text(encoding="utf-8"))
        h, w = mask.shape
        row = {}
        for name, flag in (("current", False), ("new", True)):
            t = time.perf_counter()
            exp = build_experimental_scene(
                mask,
                w,
                h,
                labels=labels,
                candidate="oneformer-ade20k",
                image_rgb=img.rgb,
                floor_confidence=meta.get("floorConfidence"),
                exif_focal_35mm=img.focal_35mm,
                quality_pass=True,
                placement_v1=flag,
            )
            ms = (time.perf_counter() - t) * 1000
            out = OUT / name
            out.mkdir(parents=True, exist_ok=True)
            scene = (
                exp.scene.model_dump(mode="json", by_alias=True, exclude_none=True)
                if exp.scene
                else None
            )
            (out / f"{sid}.json").write_text(json.dumps(scene), encoding="utf-8")
            row[name] = {
                "ms": round(ms),
                "status": exp.status,
                "stageMs": {
                    k: v
                    for k, v in exp.provenance.get("timingsMs", {}).items()
                    if k
                    in (
                        "camera_geometry",
                        "placementEngineV1",
                        "FloorMaskRefiner",
                        "RoomLayoutEstimator",
                    )
                },
            }
        timings[sid] = row
        print(sid, json.dumps(row), flush=True)
    (OUT / "timings.json").write_text(json.dumps(timings, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()

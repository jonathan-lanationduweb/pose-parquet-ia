"""Placement Engine V1 — one-time segmentation cache for the review corpus (evaluation only).

    python -m scripts.placement_cache [sceneId ...]

Runs the EXISTING segmenter once per photo (same model/candidate as /v1/analyze-room) and stores the
raw floor mask + ADE20K labels in review/automatic-placement-v1/cache/<scene>.npz, so geometry
experiments never re-run segmentation. Nothing here is used by the product.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "review/automatic-placement-v1/cache"


def corpus() -> list[dict[str, str]]:
    rooms = json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    return [{"id": s["id"], "image": f"web/assets/images/{s['image']}"} for s in rooms]


def main() -> None:
    from app.core.config import get_settings
    from app.services import model_warmup
    from app.services.image_loader import load_image

    wanted = set(sys.argv[1:])
    CACHE.mkdir(parents=True, exist_ok=True)
    model_warmup.wait_ready(timeout=600)
    segmenter = model_warmup.segmenter_pour(get_settings().experimental_floor_candidate)
    for scene in corpus():
        if wanted and scene["id"] not in wanted:
            continue
        out = CACHE / f"{scene['id']}.npz"
        if out.exists():
            continue
        data = (ROOT / scene["image"]).read_bytes()
        image = load_image(data)
        t = time.perf_counter()
        result = segmenter.segment(image.rgb)
        ms = (time.perf_counter() - t) * 1000
        np.savez_compressed(
            out, mask=result.mask.astype(bool), labels=result.labels.astype(np.int16)
        )
        meta = {
            "image": scene["image"],
            "segmentMs": round(ms),
            "candidate": result.candidate,
            "floorConfidence": result.metadata.get("floor_confidence"),
            "exifFocal35mm": getattr(image, "focal_35mm", None),
        }
        (CACHE / f"{scene['id']}.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        print(scene["id"], meta, flush=True)


if __name__ == "__main__":
    main()

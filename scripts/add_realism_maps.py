"""Attach renderer-realism-v1 maps to an existing SceneData, geometry untouched.

python -m scripts.add_realism_maps <scene.json> <photo> <out.json>

Same computation as the analysis service (app/services/realism_maps.py). Masks are
rasterized from the SceneData polygons (floor zone + every occluder) at the photo's
own resolution. Every other field of the scene is copied byte-for-byte in meaning.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import cv2

from app.services.realism_maps import (
    compute_realism_maps,
    encode_realism_maps,
    material_response_marker,
    rasterize_scene_masks,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene")
    parser.add_argument("photo")
    parser.add_argument("out")
    parser.add_argument(
        "--material-response",
        action="store_true",
        help="also add the Material Response V1 marker (SATIN)",
    )
    parser.add_argument(
        "--material-finish",
        action="store_true",
        help="marker asks for each product's catalogue finish (Material Finish V1)",
    )
    parser.add_argument(
        "--material-assets",
        action="store_true",
        help="marker asks for each product's real material asset (Material Assets V1)",
    )
    parser.add_argument(
        "--specular-separation",
        action="store_true",
        help="also add diffuse / directional maps (Specular Separation V1)",
    )
    args = parser.parse_args()
    scene = json.loads(Path(args.scene).read_text(encoding="utf-8"))
    image: Any = cv2.imread(args.photo, cv2.IMREAD_COLOR)
    if image is None:
        raise SystemExit(f"cannot read {args.photo}")
    h, w = image.shape[:2]
    floor, occ = rasterize_scene_masks(scene, w, h)
    maps = compute_realism_maps(image, floor, occ, separation=args.specular_separation)
    scene.setdefault("light", {})["realismV1"] = encode_realism_maps(maps)
    if args.material_response:
        scene["light"]["materialResponseV1"] = material_response_marker(
            product_finish=args.material_finish, material_assets=args.material_assets
        )
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(scene), encoding="utf-8")
    print(
        json.dumps(
            {
                "out": args.out,
                "size": [w, h],
                "chosenCoringK": maps.stats["chosenCoringK"],
                "leakage": maps.stats["leakageSlope"],
                "timingsMs": maps.stats["timingsMs"],
            }
        )
    )


if __name__ == "__main__":
    main()

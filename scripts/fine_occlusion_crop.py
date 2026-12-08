"""Fine Occlusion V1 — quick nearest-neighbour inspection strip for one ROI.

    python -m scripts.fine_occlusion_crop <set> <scene> x0 y0 x1 y1 [zoom] [out.png]

Columns: source | CURRENT final | NEW final | CURRENT alpha | NEW trimap (white core, grey edge).
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def strip(set_: str, scene: str, box: tuple[int, int, int, int], zoom: int = 4) -> np.ndarray:
    d = ROOT / "review/fine-occlusion-v1/captures" / set_ / scene
    x0, y0, x1, y1 = box
    names = ["current-photo", "current-final", "fine-final", "current-occlusion", "fine-trimap"]
    tiles = []
    for name in names:
        img = cv2.imread(str(d / f"{name}.png"))
        if img is None:
            img = np.zeros((y1, x1, 3), np.uint8)
        crop = img[y0:y1, x0:x1]
        crop = cv2.resize(crop, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_NEAREST)
        cv2.putText(crop, name, (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1)
        tiles.append(crop)
        tiles.append(np.full((crop.shape[0], 4, 3), 255, np.uint8))
    return np.hstack(tiles[:-1])


def main() -> None:
    set_, scene, *nums = sys.argv[1:]
    box = tuple(int(v) for v in nums[:4])
    zoom = int(nums[4]) if len(nums) > 4 else 4
    out = Path(nums[5]) if len(nums) > 5 else ROOT / "review/fine-occlusion-v1/_inspect.png"
    cv2.imwrite(str(out), strip(set_, scene, box, zoom))  # type: ignore[arg-type]
    print(out)


if __name__ == "__main__":
    main()

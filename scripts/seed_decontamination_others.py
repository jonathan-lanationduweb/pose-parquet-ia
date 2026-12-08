"""Seed Decontamination V1 — review of the other photos (DEV ONLY).

    python -m scripts.seed_decontamination_others

Input: review/seed-decontamination-v1/captures/others/<photo>/{a,e}-*.png
(tools/seed-decontamination-v1.capture.mjs --others). Per photo: alpha decreased (source ->
parquet), alpha increased, distance of every changed pixel to the seed, and a montage of the largest
changed regions (photo | current | + decontamination | change map: red = now parquet, green = now
photo). Writes review/seed-decontamination-v1/others/{<photo>.png, others.json}.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CAP = ROOT / "review/seed-decontamination-v1/captures/others"
OUT = ROOT / "review/seed-decontamination-v1/others"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {}
    for d in sorted(CAP.iterdir()):
        b = cv2.imread(str(d / "a-occlusion.png"), 0)
        h = cv2.imread(str(d / "e-occlusion.png"), 0)
        if b is None or h is None:
            continue
        seed = cv2.imread(str(d / "a-seed.png"), 0) >= 128
        photo = cv2.imread(str(d / "a-photo.png"))
        fb, fh = cv2.imread(str(d / "a-final.png")), cv2.imread(str(d / "e-final.png"))
        dec, inc = (b > 127) & (h <= 127), (b <= 127) & (h > 127)
        ds = cv2.distanceTransform((~seed).astype(np.uint8), cv2.DIST_L2, 5)
        report[d.name] = {
            "nowParquet": int(dec.sum()),
            "nowParquetInsideSeed": int((dec & seed).sum()),
            "nowParquetOutsideSeed": int((dec & ~seed).sum()),
            "nowPhoto": int(inc.sum()),
            "nowPhotoFarFromSeedGt2px": int((inc & (ds > 2)).sum()),
        }
        changed = (dec | inc).astype(np.uint8)
        n, lab, st, _ = cv2.connectedComponentsWithStats(
            cv2.dilate(changed, np.ones((5, 5), np.uint8)), connectivity=8
        )
        tiles = []
        for c in sorted(range(1, n), key=lambda i: -st[i, 4])[:6]:
            x, y, w, hh = st[c, :4]
            p = 6
            x0, y0 = max(0, x - p), max(0, y - p)
            x1, y1 = min(b.shape[1], x + w + p), min(b.shape[0], y + hh + p)
            m = photo[y0:y1, x0:x1].copy()
            m[dec[y0:y1, x0:x1]] = (0, 0, 255)
            m[inc[y0:y1, x0:x1]] = (0, 220, 0)
            row = np.hstack([photo[y0:y1, x0:x1], fb[y0:y1, x0:x1], fh[y0:y1, x0:x1], m])
            k = min(4.0, 200 / max(row.shape[0], 1), 800 / max(row.shape[1], 1))
            row = cv2.resize(row, None, fx=k, fy=k, interpolation=cv2.INTER_NEAREST)
            tile = np.zeros((200, 800, 3), np.uint8)
            tile[: row.shape[0], : row.shape[1]] = row[:200, :800]
            tiles.append(tile)
        if tiles:
            cv2.imwrite(str(OUT / f"{d.name}.png"), np.vstack(tiles))
    (OUT / "others.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    tot = {k: sum(r[k] for r in report.values()) for k in next(iter(report.values()))}
    print(len(report), "photos", tot)
    for k, r in sorted(report.items(), key=lambda kv: -kv[1]["nowParquet"])[:12]:
        print(k, r)


if __name__ == "__main__":
    main()

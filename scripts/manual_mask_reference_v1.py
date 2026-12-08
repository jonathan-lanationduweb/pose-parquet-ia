"""Single-photo causal experiment: visually traced candidate, NOT human ground truth."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "review/manual-mask-reference-v1"
SOURCE = ROOT / "review/edge-compositing-v1/petite-piece"
# Coordinates traced against the master source, not against the parquet render.
POLYGON = [
    [665.2, 796],
    [662.3, 810],
    [659.8, 828],
    [656.8, 847],
    [653.3, 868],
    [650.7, 888],
    [647.3, 909],
    [644.3, 931],
    [641.2, 953],
    [638.2, 975],
    [635.1, 997],
    [632.2, 1017],
    [630.5, 1023.5],
    [630, 1026],
    [631.7, 1028],
    [634.9, 1028.4],
    [636.5, 1026.3],
    [636.5, 1022],
    [638, 1011],
    [640.3, 992],
    [643, 971],
    [645.8, 951],
    [648.8, 931],
    [651.8, 910],
    [655, 889],
    [658, 869],
    [661.3, 849],
    [664.1, 829],
    [667, 810],
    [670, 794.5],
]
REGION = [[641, 812], [687, 812], [656, 1043], [607, 1043]]


def polygon_alpha(size: tuple[int, int], points: list[list[float]]) -> Image.Image:
    # Supersample a tiny ROI only. BOX is pixel-area AA, no ringing or global blur.
    x0, y0 = int(min(p[0] for p in points)) - 2, int(min(p[1] for p in points)) - 2
    x1, y1 = int(max(p[0] for p in points)) + 3, int(max(p[1] for p in points)) + 3
    scale = 8
    roi = Image.new("L", ((x1 - x0) * scale, (y1 - y0) * scale))
    ImageDraw.Draw(roi).polygon([((x - x0) * scale, (y - y0) * scale) for x, y in points], fill=255)
    out = Image.new("L", size)
    out.paste(roi.resize((x1 - x0, y1 - y0), Image.Resampling.BOX), (x0, y0))
    return out


def prepare() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    source = Image.open(SOURCE / "original.png").convert("RGB")
    current = np.array(Image.open(SOURCE / "alpha.png").convert("L"))
    floor = np.array(Image.open(SOURCE / "floor.png").convert("L"))
    leg = np.array(polygon_alpha(source.size, POLYGON))
    region_im = Image.new("L", source.size)
    ImageDraw.Draw(region_im).polygon([tuple(p) for p in REGION], fill=255)
    region = (np.array(region_im) > 0) & (floor > 127)
    reference = current.copy()
    reference[region] = leg[region]
    source.save(OUT / "01-original.png")
    Image.fromarray(current).save(OUT / "02-current-alpha.png")
    Image.fromarray(reference).save(OUT / "03-reference-alpha.png")
    Image.fromarray(leg).save(OUT / "reference-leg.png")
    Image.fromarray(region.astype("uint8") * 255).save(OUT / "edit-region.png")
    overlay = source.copy()
    d = ImageDraw.Draw(overlay)
    d.line([tuple(p) for p in POLYGON] + [tuple(POLYGON[0])], fill=(0, 255, 255), width=1)
    overlay.crop((600, 790, 705, 1045)).resize((420, 1020), Image.Resampling.NEAREST).save(
        OUT / "04-source-contour-400.png"
    )
    metadata = {
        "scene": "petite-piece",
        "target": "front visible metal chair leg",
        "status": "REFERENCE_CANDIDATE_AGENT_TRACED",
        "humanValidated": False,
        "humanGT": False,
        "provenance": (
            "Vector traced by the assistant from the source at 800 percent; "
            "requires user validation."
        ),
        "sourceSize": list(source.size),
        "sourcePixelSHA256": hashlib.sha256(source.tobytes()).hexdigest(),
        "polygonSourcePx": POLYGON,
        "replacementRegionSourcePx": REGION,
        "onlyMaskChanges": True,
        "regionPixels": int(region.sum()),
        "changedAlphaPixels": int(np.count_nonzero(reference != current)),
        "removedProtectionPixels": int(
            np.count_nonzero(region & (current >= 128) & (reference < 128))
        ),
        "restoredLegPixels": int(np.count_nonzero(region & (current < 128) & (reference >= 128))),
        "outsideRegionChangedPixels": int(np.count_nonzero((reference != current) & ~region)),
        "cropSourcePx": [610, 850, 690, 1042],
    }
    (OUT / "reference.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                k: v
                for k, v in metadata.items()
                if k not in ["polygonSourcePx", "replacementRegionSourcePx"]
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    prepare()

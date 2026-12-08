"""Prepare private RTMDet review without modifying production scenes."""

import copy
import json
import shutil
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from app.services.mask_contours import cell_polygons

R = Path("review/rtmdet-obstacle-eval")
SCENES = ["sofa", "thin-legs", "plant", "chambre", "petite-piece", "empty-control"]
for name in SCENES:
    dst = R / name
    src = (
        dst / "source"
        if name == "empty-control"
        else Path("review/conservative-occlusion-v1") / name
    )
    rgb = Image.open(src / "01-original.png").convert("RGB")
    fg = np.array(Image.open(src / "current-confirmed.png").convert("L")) > 127
    shutil.copyfile(src / "01-original.png", dst / "01-original.png")
    shutil.copyfile(src / "current-confirmed.png", dst / "02-current-mask.png")
    rawpath = (
        src / "raw.json"
        if name == "empty-control"
        else Path("review/parquet-placement") / name / "new.json"
        if name in ["sofa", "thin-legs", "plant"]
        else Path("web/data/scenes") / (name + ".json")
    )
    raw = json.loads(rawpath.read_text(encoding="utf-8"))
    (dst / "baseline-scene.json").write_text(json.dumps(raw), encoding="utf-8")
    if name != "empty-control":
        shutil.copyfile(src / "02-current-final.png", dst / "07-current-final.png")
        shutil.copyfile(src / "03-conservative-final.png", dst / "conservative-final.png")
    for variant, index, color in [("tiny", 3, (190, 60, 255)), ("small", 4, (0, 220, 240))]:
        folder = dst / variant / "640"
        result = json.loads((folder / "result.json").read_text())
        accepted = np.array(Image.open(folder / "accepted.png")) > 127
        d = copy.deepcopy(raw)
        for i, (polygon, holes, _area) in enumerate(cell_polygons(accepted)):
            d["occluders"].append(
                {
                    "id": f"rtmdet-{variant}-{i}",
                    "label": f"RTMDet {variant} accepted",
                    "kind": "instance-recovery",
                    "polygon": [p.model_dump() for p in polygon],
                    "holes": [[p.model_dump() for p in hole] for hole in holes],
                    "confidence": None,
                    "castsShadow": False,
                }
            )
        (dst / f"{variant}-scene.json").write_text(json.dumps(d), encoding="utf-8")
        overlay = np.array(rgb)
        overlay[fg] = (overlay[fg] * 0.55 + np.array([255, 30, 30]) * 0.45).astype("uint8")
        conservative_path = dst / "baseline-mask.png"
        conservative = (
            np.array(Image.open(conservative_path).convert("L")) > 127
            if conservative_path.exists()
            else fg
        )
        extra = conservative & ~fg
        overlay[extra] = (overlay[extra] * 0.4 + np.array([255, 140, 0]) * 0.6).astype("uint8")
        with np.load(folder / "instances.npz") as masks:
            for row in result["instances"]:
                m = masks[str(row["id"])]
                c = color if row["decision"] == "ACCEPT" else (30, 80, 255)
                overlay[m] = (overlay[m] * 0.65 + np.array(c) * 0.35).astype("uint8")
        image = Image.fromarray(overlay)
        draw = ImageDraw.Draw(image)
        for row in result["instances"]:
            box = row["bbox"]
            draw.rectangle(
                box, outline=color if row["decision"] == "ACCEPT" else (30, 80, 255), width=2
            )
            draw.text(
                (box[0], box[1]),
                f"{row['className']} {row['score']:.2f} {row['decision']}",
                fill="white",
                stroke_width=1,
                stroke_fill="black",
            )
        image.save(dst / f"{index:02}-{variant}-instances.png")
        Image.fromarray(accepted.astype("uint8") * 255).save(
            dst / f"{index + 2:02}-{variant}-accepted.png"
        )
print("Prepared six scene comparisons")

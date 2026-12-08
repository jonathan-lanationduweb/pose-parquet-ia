import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from app.services.mask_contours import cell_polygons

R = Path("review/automatic-obstacle-recovery-v2")
for name in ["sofa", "thin-legs", "plant", "chambre", "petite-piece"]:
    root = R / name
    strategy = "floor"
    r = json.loads((root / strategy / "result.json").read_text())
    src = Path("review/conservative-occlusion-v1") / name
    fg = np.array(Image.open(src / "current-confirmed.png").convert("L")) > 127
    accepted = np.array(Image.open(root / strategy / "accepted.png").convert("L")) > 127
    rawpath = (
        Path("review/parquet-placement") / name / "new.json"
        if name in ["sofa", "thin-legs", "plant"]
        else Path("web/data/scenes") / (name + ".json")
    )
    raw = json.loads(rawpath.read_text(encoding="utf-8"))
    h, w = fg.shape
    if r["gate"] != "RUN_RECOVERY" or r["status"] != "EXPERIMENTAL_COMPLETE":
        accepted[:] = False

    def make_scene(mask: np.ndarray[Any, Any], base: dict[str, Any]) -> dict[str, Any]:
        import copy

        d = copy.deepcopy(base)
        for i, (polygon, holes, _area) in enumerate(cell_polygons(mask)):
            d["occluders"].append(
                {
                    "id": "sam-recovery-" + str(i),
                    "label": "SAM2 recovery / class unknown",
                    "kind": "sam-recovery",
                    "polygon": [p.model_dump() for p in polygon],
                    "holes": [[p.model_dump() for p in hole] for hole in holes],
                    "confidence": None,
                    "castsShadow": False,
                }
            )
        return d

    (root / "runtime-scene.json").write_text(
        json.dumps(make_scene(accepted, raw)), encoding="utf-8"
    )
    Image.fromarray(accepted.astype("uint8") * 255).save(root / "runtime-accepted.png")
    with np.load(root / strategy / "proposals.npz") as masks:
        proposal = np.zeros_like(fg)
        gate = np.zeros_like(fg)
        rejected = np.zeros_like(fg)
        for row in r["proposals"]:
            m = masks[str(row["id"])]
            proposal |= m
            if row["decision"] == "ACCEPT":
                gate |= m
            else:
                rejected |= m
    Image.fromarray(proposal.astype("uint8") * 255).save(root / "03-sam-proposals.png")
    Image.fromarray(gate.astype("uint8") * 255).save(root / "04-accepted-proposals.png")
    Image.fromarray(rejected.astype("uint8") * 255).save(root / "05-rejected-proposals.png")
    Image.fromarray((fg | accepted).astype("uint8") * 255).save(
        root / "06-recovered-foreground.png"
    )
    (root / "offline-scene.json").write_text(json.dumps(make_scene(gate, raw)), encoding="utf-8")
    rgb = np.array(Image.open(src / "01-original.png").convert("RGB"))
    overlay = rgb.copy()
    overlay[rejected] = (overlay[rejected] * 0.7 + np.array([30, 80, 255]) * 0.3).astype("uint8")
    overlay[fg] = (overlay[fg] * 0.5 + np.array([255, 30, 30]) * 0.5).astype("uint8")
    overlay[gate] = (overlay[gate] * 0.5 + np.array([190, 60, 255]) * 0.5).astype("uint8")
    Image.fromarray(overlay).save(root / "proposal-overlay.png")
print("prepared source-coordinate fusion for 5 scenes; floor strategy globally selected")

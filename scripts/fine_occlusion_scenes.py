"""Fine Occlusion V1 — freeze ONE user-import scene per photo (geometry + foreground seed).

    python -m scripts.fine_occlusion_scenes [sceneId ...]

USER_IMPORT = the real `analyse_room` pipeline (OneFormer + foreground V5 + Placement Engine V1),
run once, written to review/fine-occlusion-v1/scenes/user-import/<scene>.json. CURRENT and NEW
occlusion both read this same file, so the placement hash is identical by construction.
DEMO_PRECALIBRATED scenes are read from web/data/scenes/<scene>.json (never rewritten).
Photos stay local; nothing is sent to an external service.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "review/fine-occlusion-v1/scenes/user-import"
SCENES = [
    "petite-piece",
    "premibel-chambre",
    "salle-a-manger-meublee",
    "bureau-vide",
    "premibel-entree",
]
#: Older review aliases (foreground-mask-v5) that may be the same photo as a catalogue scene.
ALIASES = {"thin-legs": "salle-a-manger-meublee", "plant": "premibel-chambre"}


def placement_hash(scene: dict[str, Any]) -> str:
    keep = {
        "camera": scene.get("camera"),
        "planes": scene.get("planes"),
        "floorZones": [
            {k: z.get(k) for k in ("id", "plane", "mask")} for z in scene.get("floorZones", [])
        ],
        "floorPlacement": scene.get("floorPlacement"),
    }
    return hashlib.sha256(json.dumps(keep, sort_keys=True).encode()).hexdigest()[:16]


def main() -> None:
    os.environ.setdefault("PPAI_PLACEMENT_ENGINE_V1", "1")
    os.environ.setdefault("PPAI_EXPERIMENTAL_FLOOR", "1")
    from PIL import Image

    from app.services.pipeline import analyse_room

    rooms = {
        s["id"]: s["image"]
        for s in json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    }
    wanted = sys.argv[1:] or SCENES
    OUT.mkdir(parents=True, exist_ok=True)
    meta: dict[str, Any] = {}
    for sid in wanted:
        photo = ROOT / "web/assets/images" / rooms[sid]
        t = time.perf_counter()
        result = json.loads(analyse_room(photo.read_bytes()).result.model_dump_json(by_alias=True))
        floor = (result.get("experimental") or {}).get("floor") or {}
        scene = floor.get("sceneData")
        ms = round((time.perf_counter() - t) * 1000)
        if scene is None:
            meta[sid] = {"status": floor.get("sceneStatus"), "ms": ms}
            continue
        scene["id"] = f"user-import-{sid}"
        (OUT / f"{sid}.json").write_text(json.dumps(scene), encoding="utf-8")
        meta[sid] = {
            "status": floor.get("sceneStatus"),
            "ms": ms,
            "photo": str(photo.relative_to(ROOT)).replace("\\", "/"),
            "photoSha256": hashlib.sha256(photo.read_bytes()).hexdigest()[:16],
            "placementHash": placement_hash(scene),
            "occluders": len(scene.get("occluders", [])),
            "timingsMs": {
                k: round(v) for k, v in (floor.get("timingsMs") or {}).items() if "oreground" in k
            },
        }
        print(sid, json.dumps(meta[sid]), flush=True)
    aliases = {}
    for alias, sid in ALIASES.items():
        old = ROOT / f"review/foreground-mask-v5/{alias}/01-original.png"
        if not old.exists():
            continue
        a = Image.open(old).convert("RGB")
        b = Image.open(ROOT / "web/assets/images" / rooms[sid]).convert("RGB")
        same_size = a.size == b.size
        diff = None
        if same_size:
            import numpy as np

            diff = float(np.abs(np.asarray(a, float) - np.asarray(b, float)).mean())
        aliases[alias] = {"scene": sid, "sameSize": same_size, "meanAbsDiff": diff}
    prev = OUT / "meta.json"
    old_meta = json.loads(prev.read_text(encoding="utf-8")) if prev.exists() else {}
    old_meta.get("scenes", {}).update(meta)
    prev.write_text(
        json.dumps({"scenes": old_meta.get("scenes", meta), "aliases": aliases}, indent=1),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()

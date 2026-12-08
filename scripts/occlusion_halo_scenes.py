"""Occlusion Halo V1 — freeze the Foreground Evidence V1 scenes of the other photos (DEV ONLY).

    python -m scripts.occlusion_halo_scenes

Flag ON (PPAI_FOREGROUND_EVIDENCE_V1) `analyse_room` on the 22 other full-resolution room photos
and the 25 640 px versions (the 47 runs of the previous lot). Writes
review/occlusion-halo-v1/scenes/<photo stem>.json (sceneData only), replayed by the capture tool.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "review/occlusion-halo-v1/scenes"
DEV = {"petite-piece", "premibel-chambre", "salle-a-manger-meublee"}


def main() -> None:
    os.environ.setdefault("PPAI_PLACEMENT_ENGINE_V1", "1")
    os.environ.setdefault("PPAI_EXPERIMENTAL_FLOOR", "1")
    os.environ["PPAI_FOREGROUND_EVIDENCE_V1"] = "1"
    from app.services.pipeline import analyse_room

    images = sorted((ROOT / "web/assets/images").glob("room-*.jpg"))
    jobs = [p for p in images if not p.stem.endswith("-640") and p.stem[5:] not in DEV]
    jobs += [p for p in images if p.stem.endswith("-640")]
    OUT.mkdir(parents=True, exist_ok=True)
    for p in jobs:
        res = json.loads(analyse_room(p.read_bytes()).result.model_dump_json(by_alias=True))
        floor = ((res.get("experimental") or {}).get("floor") or {}).get("sceneData")
        if not floor:
            print(p.stem, "no floor", flush=True)
            continue
        (OUT / f"{p.stem}.json").write_text(json.dumps(floor), encoding="utf-8")
        print(p.stem, len(floor.get("occluders") or []), flush=True)


if __name__ == "__main__":
    main()

"""Prepare explicit TEST-ONLY WebGL data from current source/config fingerprints."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from app.services import skirting as sk
from app.services import skirting_review as sr
from app.services.skirting_demo import ROOT, scene_baseline


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    known = json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    if args.scene not in {s["id"] for s in known}:
        raise ValueError("unknown catalogue scene")
    raw = json.loads((ROOT / "web/data/scenes" / f"{args.scene}.json").read_text(encoding="utf-8"))
    source = (ROOT / "web/assets/images" / raw["image"]["file"]).read_bytes()
    base = scene_baseline(raw)
    rgb = cv2.cvtColor(
        cv2.imdecode(np.frombuffer(source, np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB
    )
    result = sk.separer_plinthe_sure(base, rgb, raw.get("camera", {}).get("horizon"))
    candidate = result.candidat if result.candidat is not None else result.masque
    h, w = base.shape
    geo = [
        [
            [round(w * 0.64), round(h * 0.92)],
            [round(w * 0.74), round(h * 0.92)],
            [round(w * 0.74), round(h * 0.94)],
            [round(w * 0.64), round(h * 0.94)],
        ]
    ]
    decision = sr.DecisionRevue(
        args.scene,
        sr.CORRECTED,
        "2026-11-04",
        "automated-test-only",
        (w, h),
        result.etat,
        result.risque,
        0,
        sr.geometrie_retiree(base, candidate),
        geo,
        extra={
            **sr.review_context(source, base, candidate),
            "scope": "test-only",
            "manualGeometryHash": sr.geometry_hash(geo),
        },
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(sr.exporter_revues({args.scene: decision}), encoding="utf-8")


if __name__ == "__main__":
    main()

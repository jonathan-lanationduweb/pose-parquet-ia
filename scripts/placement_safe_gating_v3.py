"""Placement-only replay of frozen segmentation. No inference or foreground regeneration."""

import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

from app.services.camera_geometry import focal_from_exif_35mm
from app.services.floor_scene import (
    FOCAL_RATIO,
    estimate_perspective,
    refine_mask,
)
from app.services.image_loader import load_image
from app.services.placement_engine import apply_to_perspective
from app.services.room_layout import estimate_room_layout

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "review/placement-safe-gating-v3"


def main() -> None:
    before = json.loads(
        (ROOT / "review/placement-e2e-consistency-v1/matrix.json").read_text(encoding="utf8")
    )["scenes"]
    rooms = json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf8"))["scenes"]
    rows: dict[str, Any] = {}
    (OUT / "scenes/new").mkdir(parents=True, exist_ok=True)
    for room in rooms:
        sid = room["id"]
        p = ROOT / f"review/placement-engine-v1/scenes/current/{sid}.json"
        raw = json.loads(p.read_text(encoding="utf8")) if p.exists() else None
        if not raw:
            rows[sid] = {"before": before[sid].get("selectedPath"), "selectedPath": "NO_FLOOR"}
            continue
        image = load_image((ROOT / "web/assets/images" / room["image"]).read_bytes())
        z = np.load(ROOT / f"review/automatic-placement-v1/cache/{sid}.npz")
        labels = z["labels"].astype(np.int32)
        h, w = labels.shape
        support = estimate_room_layout(refine_mask(z["mask"], image_rgb=image.rgb), labels).support
        exif = focal_from_exif_35mm(image.focal_35mm, w, h)
        persp = estimate_perspective(support, image_rgb=image.rgb, exif_focal_px=exif)
        if persp is None:
            rows[sid] = {"before": before[sid].get("selectedPath"), "selectedPath": "NO_FLOOR"}
            continue
        t = time.perf_counter()
        new = apply_to_perspective(
            persp,
            image.rgb,
            support,
            labels,
            focal_prior=exif or FOCAL_RATIO * w,
            focal_prior_source="exif" if exif else "prior",
        )
        fp = new.camera["floorPlacement"]
        gate = fp["diagnostics"]["safeGate"]
        raw["floorPlacement"] = fp
        plan = {
            "quad": [{"x": float(x), "y": float(y)} for x, y in new.quad],
            "meters": {"width": float(new.meters[0]), "depth": float(new.meters[1])},
        }
        raw["floorZones"][0]["plane"].update(plan)
        for value in raw.get("planes", {}).values():
            value.update(plan)
        vps = new.camera.get("vanishingPoints") or []
        pair = new.camera.get("selectedPair")
        chosen = [vps[i] for i in pair] if pair is not None else []
        raw["camera"].update(
            horizon=new.horizon,
            focalPx=new.focal_px,
            vanishingPoints=[{"x": v["x"], "y": v["y"], "w": 1} for v in chosen],
        )
        (OUT / f"scenes/new/{sid}.json").write_text(json.dumps(raw), encoding="utf8")
        row = {
            "before": before[sid].get("selectedPath"),
            "selectedPath": gate["selectedPath"],
            "selectedPlacementSource": gate["selectedPlacementSource"],
            "confidence": gate["selectedPlacementConfidence"],
            "alternativeConfidence": gate["alternativePlacementConfidence"],
            "reason": gate["fallbackReason"],
            "sceneDomain": gate["sceneDomain"],
            "axisFamilyDiffBefore": before[sid]
            .get("evidence", {})
            .get("axisFamilyDiffVsCurrentDeg"),
            "axisFamilyDiffAfter": gate.get("axisFamilyDiffVsCurrentDeg"),
            "contradiction": gate.get("evidenceContradiction"),
            "currentCredible": gate["currentCredible"],
            "currentScore": gate["currentScore"],
            "solveMs": round((time.perf_counter() - t) * 1000, 2),
        }
        c = row["confidence"]
        row["recommendation"] = (
            (
                "PROJECTIVE_WITH_ORIENTATION_CHOICE"
                if c["orientationSuggestionConfidence"] == "LOW"
                else "PROJECTIVE_WITH_SCALE_CHOICE"
                if c["scaleConfidence"] == "LOW"
                else "PROJECTIVE_SAFE"
            )
            if gate["selectedPlacementSource"] == "PROJECTIVE"
            else gate["selectedPath"]
        )
        rows[sid] = row
        print(sid, json.dumps(row), flush=True)
    result = {
        "lot": "PLACEMENT_SAFE_GATING_V3",
        "method": (
            "placement-only replay; cached segmentation, previous CURRENT foreground/light frozen"
        ),
        "thresholds": {"axisDeg": 8, "contradiction": 0.3, "currentScore": 0.8},
        "paths": dict(Counter(v["selectedPath"] for v in rows.values())),
        "scenes": rows,
    }
    (OUT / "matrix.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    print("PATHS", result["paths"])


if __name__ == "__main__":
    main()

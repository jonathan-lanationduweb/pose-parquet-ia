"""Timing only, cached photo inputs; no inference and no correctness claims."""

import json
import pickle
import statistics
import time
from pathlib import Path

import cv2
import numpy as np

from app.services import skirting as sk
from app.services import skirting_resolution as rn
from app.services import skirting_review as sr
from scripts.review_skirting_separation_v2 import _photo

cv2.setNumThreads(1)
root = Path("review/skirting-resolution-v1")
data = pickle.loads(Path("review/skirting-integration-v1/analyses.pkl").read_bytes())
rows = []
for sid, d in list(data.items())[:3]:
    image = _photo(d["image"])
    base = d["mask"]
    h, w = base.shape
    labels = d["labels"]
    fixture = {
        "source": "human-measured",
        "confidence": 1.0,
        "rollDeg": 0.0,
        "cameraHorizon": d["horizon"],
        "testOnly": True,
    }
    times = []
    for _ in range(5):
        t = time.perf_counter()
        rn.horizon_gate(d["horizon"], base, fixture)
        times.append((time.perf_counter() - t) * 1000)
    bm = cv2.resize(base.astype("uint8"), rn.REFERENCE_SIZE, interpolation=cv2.INTER_NEAREST) > 0
    labs = cv2.resize(labels, rn.REFERENCE_SIZE, interpolation=cv2.INTER_NEAREST)
    semantic = []
    for _ in range(3):
        t = time.perf_counter()
        rn.wall_floor_gate(bm, labs, d["horizon"])
        semantic.append((time.perf_counter() - t) * 1000)
    t = time.perf_counter()
    result = rn.normalize_only(base, image, d["horizon"], labels)
    total = (time.perf_counter() - t) * 1000
    rows.append(
        {
            "scene": sid,
            "horizonGateMedianMs": statistics.median(times),
            "semanticGateMedianMs": statistics.median(semantic),
            "resamplingMs": result.details["normalizationMs"],
            "normalizedIncludingFrozenAndSensitivityMs": total,
            "inferenceCalls": 0,
            "metadataFixture": "TEST_ONLY for timing the valid horizon branch, not a measured camera",
        }
    )
# Refresh only the mixed-axis native entry affected by the separable sampler.
impact = json.loads((root / "native-impact.json").read_text())
for row in impact:
    d = data[row["scene"]]
    h, w = d["mask"].shape
    if (w - 1600) * (h - 1067) >= 0:
        continue
    old = sk.separer_plinthe_sure(d["mask"], _photo(d["image"]), d["horizon"], d["labels"])
    new = rn.normalize_only(d["mask"], _photo(d["image"]), d["horizon"], d["labels"])
    row.update(
        oldState=old.etat,
        newState=new.etat,
        oldApplied=old.applique,
        newApplied=new.applique,
        oldMaskHash=sr.mask_hash(old.masque),
        newMaskHash=sr.mask_hash(new.masque),
        pixelEqual=bool(np.array_equal(old.masque, new.masque)),
        mixedAxisSamplerAudited=True,
    )
(root / "native-impact.json").write_text(json.dumps(impact, indent=2), encoding="utf-8")
(root / "performance.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
print(json.dumps(rows))

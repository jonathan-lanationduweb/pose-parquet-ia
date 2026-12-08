"""Known-photo mechanics only; never independent validation or human truth."""

import hashlib
import json
import pickle
import time
from pathlib import Path

import cv2
import numpy as np
from scipy.spatial import cKDTree

from app.services import skirting as sk
from app.services import skirting_resolution as rn
from app.services import skirting_review as sr
from app.services.floor_scene import build_experimental_scene
from scripts.review_skirting_separation_v2 import _photo

ROOT = Path("review/skirting-resolution-v1")
ROOT.mkdir(parents=True, exist_ok=True)
cv2.setNumThreads(1)
data = pickle.loads(Path("review/skirting-integration-v1/analyses.pkl").read_bytes())
rows = []
impact = []
selected = [
    "chambre",
    "petite-piece",
    "salon",
    "piece-claire",
    "sejour",
    "bureau-vide",
    "cuisine-blanche",
]
for sid, d in data.items():
    im = _photo(d["image"])
    m = d["mask"]
    labels = d["labels"]
    hy = d["horizon"]
    h, w = m.shape
    old = sk.separer_plinthe_sure(m, im, hy, labels)
    new = rn.normalize_only(m, im, hy, labels)
    impact.append(
        {
            "scene": sid,
            "oldState": old.etat,
            "newState": new.etat,
            "oldApplied": old.applique,
            "newApplied": new.applique,
            "oldMaskHash": sr.mask_hash(old.masque),
            "newMaskHash": sr.mask_hash(new.masque),
            "pixelEqual": bool(np.array_equal(old.masque, new.masque)),
        }
    )
    print("native", sid, old.etat, new.etat, flush=True)
    if sid not in selected:
        continue
    existing_analysis = build_experimental_scene(m, w, h, image_rgb=im, quality_pass=False)
    existing_evidence = rn.geometry_evidence(existing_analysis.geometry)
    source_new = new.result.candidat if new.candidat is not None else new.masque
    source_removed = m & ~source_new

    def boundary(mask: np.ndarray) -> np.ndarray:
        return np.argwhere(
            mask & ~cv2.erode(mask.astype("uint8"), np.ones((3, 3), np.uint8)).astype(bool)
        )

    reference = boundary(source_removed)
    for sx, sy in [(1, 1), (0.75, 0.75), (0.5, 0.5), (0.75, 0.5)]:
        size = (round(w * sx), round(h * sy))
        rgb = cv2.resize(im, size, interpolation=cv2.INTER_AREA)
        base = cv2.resize(m.astype("uint8"), size, interpolation=cv2.INTER_NEAREST) > 0
        lab = (
            cv2.resize(labels, size, interpolation=cv2.INTER_NEAREST)
            if labels is not None
            else None
        )
        before = sk.separer_plinthe_sure(base, rgb, hy, lab)
        timed = time.perf_counter()
        after = rn.normalize_only(base, rgb, hy, lab)
        normalized_total = (time.perf_counter() - timed) * 1000
        # Reuse the existing estimator, without changing its camera or scores.
        # Resize its diagnostic quantities to the tested source coordinates.
        gate_evidence = dict(existing_evidence)
        if gate_evidence.get("rollDeg") is not None:
            import math

            gate_evidence["rollDeg"] = math.degrees(
                math.atan(math.tan(math.radians(gate_evidence["rollDeg"])) * sy / sx)
            )
        if gate_evidence.get("cameraFocalPx") is not None:
            gate_evidence["cameraFocalPx"] *= sx
        gate_evidence["semanticConfidence"] = None
        guarded = rn.guarded_skirting(base, rgb, hy, lab, evidence=gate_evidence, normalized=True)
        candidate = after.candidat if after.candidat is not None else after.masque
        cut = base & ~candidate
        back = cv2.resize(cut.astype("uint8"), (w, h), interpolation=cv2.INTER_NEAREST) > 0
        bp = boundary(back)
        delta = None
        if len(reference) and len(bp):
            delta = float(
                max(
                    np.percentile(cKDTree(reference).query(bp)[0], 95),
                    np.percentile(cKDTree(bp).query(reference)[0], 95),
                )
            )
        elif not len(reference) and not len(bp):
            delta = 0.0
        image_ref = cv2.resize(rgb, rn.REFERENCE_SIZE, interpolation=cv2.INTER_LINEAR)
        native_ref = cv2.resize(im, rn.REFERENCE_SIZE, interpolation=cv2.INTER_LINEAR)
        signal = float(np.mean(np.abs(image_ref.astype(float) - native_ref.astype(float))))
        rows.append(
            {
                "scene": sid,
                "sourceSize": [w, h],
                "resolution": list(size),
                "scale": [sx, sy],
                "oldState": before.etat,
                "newState": after.etat,
                "canonicalRawState": after.details["rawDecision"],
                "boundarySensitivity": after.details.get("boundarySensitivity"),
                "oldApplication": before.applique,
                "newApplication": after.applique,
                "gatedState": guarded.etat,
                "gatedApplication": guarded.applique,
                "fallbackReason": guarded.details.get("fallbackReason"),
                "sourceBandHeights": [round(s.hauteur_px, 2) for s in after.result.segments],
                "selectedSegments": [
                    [s.x0 / size[0], s.x1 / size[0], s.etat] for s in after.result.segments
                ],
                "normalizedGeometryDeltaSourcePxP95": delta,
                "sourcePixelTolerance": sk.PARAMETRES.tolerance_bord_px,
                "candidateCutHash": sr.mask_hash(cut),
                "reconstructionMeanAbsoluteRgbDifference": signal,
                "normalizationMs": after.details["normalizationMs"],
                "normalizedTotalMs": normalized_total,
                "eligibilityTotalMs": guarded.details.get("totalMs"),
                "normalizedStateMatchesNative": after.etat == new.etat,
                "oldStateMatchesNative": before.etat == old.etat,
                "gateEvidence": gate_evidence,
                "remainingDifferenceClassification": "UNRESOLVED_SIGNAL_OR_QUANTIZATION_SENSITIVITY"
                if after.etat != new.etat
                else None,
            }
        )
        print(
            "scale",
            sid,
            sx,
            sy,
            before.etat,
            "->",
            after.etat,
            guarded.details.get("fallbackReason"),
            flush=True,
        )
ROOT.joinpath("scale-before-after.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
ROOT.joinpath("native-impact.json").write_text(json.dumps(impact, indent=2), encoding="utf-8")
assert (
    hashlib.sha256(Path("app/services/skirting.py").read_bytes()).hexdigest()
    == Path("review/skirting-integration-v1/frozen-v3.sha256").read_text()
)
print("DONE", len(impact), len(rows), flush=True)

"""Frozen V2/V3 pixel matrix and source-resolution sensitivity, no tuning."""

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

from app.services import skirting as sk
from app.services import skirting_review as sr
from scripts.review_skirting_separation_v2 import _photo, charger

out = Path("review/skirting-integration-v1")
out.mkdir(exist_ok=True, parents=True)
original = (out / "frozen-v3.sha256").read_text()
assert hashlib.sha256(Path("app/services/skirting.py").read_bytes()).hexdigest() == original
rows = []
scales = []
data = charger(out / "analyses.pkl")
for sid, d in data.items():
    image = _photo(d["image"])
    base = d["mask"]
    horizon = d["horizon"]
    v2 = sk.separer_plinthe_sure(
        base, image, horizon, d["labels"], sk.ParametresPlinthe(modele_bande=False)
    )
    v3 = sk.separer_plinthe_sure(base, image, horizon, d["labels"])
    rows.append(
        {
            "id": sid,
            "baselineHash": sr.mask_hash(base),
            "v2Hash": sr.mask_hash(v2.masque),
            "v3Hash": sr.mask_hash(v3.masque),
            "pixelIdentical": bool(np.array_equal(v2.masque, v3.masque)),
            "v2State": v2.etat,
            "v3State": v3.etat,
            "candidateHash": sr.mask_hash(v3.candidat if v3.candidat is not None else v3.masque),
        }
    )
    print("matrix", sid, rows[-1]["pixelIdentical"], flush=True)
    if sid in ("petite-piece", "chambre", "salon", "piece-claire"):
        for scale in (0.5, 0.75):
            size = (round(base.shape[1] * scale), round(base.shape[0] * scale))
            im = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
            m = cv2.resize(base.astype("uint8"), size, interpolation=cv2.INTER_NEAREST) > 0
            labels = (
                cv2.resize(d["labels"], size, interpolation=cv2.INTER_NEAREST)
                if d["labels"] is not None
                else None
            )
            r = sk.separer_plinthe_sure(m, im, horizon, labels)
            cand = r.candidat if r.candidat is not None else r.masque
            native = v3.candidat if v3.candidat is not None else v3.masque
            back = (
                cv2.resize(
                    cand.astype("uint8"),
                    (base.shape[1], base.shape[0]),
                    interpolation=cv2.INTER_NEAREST,
                )
                > 0
            )
            scales.append(
                {
                    "id": sid,
                    "scale": scale,
                    "nativeSize": list(base.shape[::-1]),
                    "size": size,
                    "nativeState": v3.etat,
                    "reducedState": r.etat,
                    "nativeApplied": v3.applique,
                    "reducedApplied": r.applique,
                    "candidateNormalizedIoU": float(
                        (native & back).sum() / max(1, (native | back).sum())
                    ),
                    "candidateGeometryNormalized": [
                        [[x / size[0], y / size[1]] for x, y in poly]
                        for poly in sr.geometrie_retiree(m, cand)
                    ],
                }
            )
(out / "pixel-matrix.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
(out / "resolution.json").write_text(json.dumps(scales, indent=2), encoding="utf-8")
assert hashlib.sha256(Path("app/services/skirting.py").read_bytes()).hexdigest() == original
print("DONE", len(rows), "matrix", sum(x["pixelIdentical"] for x in rows), "identical", flush=True)

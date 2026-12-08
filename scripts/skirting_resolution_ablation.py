"""Ablate resize RGB and binary-boundary quantization separately, same detector."""

import json
import pickle
from pathlib import Path

import cv2
import numpy as np

from app.services import skirting as sk
from app.services.skirting_resolution import REFERENCE_SIZE
from scripts.review_skirting_separation_v2 import _photo

cv2.setNumThreads(1)
data = pickle.loads(Path("review/skirting-integration-v1/analyses.pkl").read_bytes())
out = []
for sid in ["chambre", "petite-piece", "salon", "piece-claire"]:
    d = data[sid]
    im = _photo(d["image"])
    m = d["mask"]
    lab = d["labels"]
    h, w = m.shape
    rgb = cv2.resize(im, REFERENCE_SIZE, interpolation=cv2.INTER_LINEAR)
    base = cv2.resize(m.astype("uint8"), REFERENCE_SIZE, interpolation=cv2.INTER_NEAREST) > 0
    labels = cv2.resize(lab, REFERENCE_SIZE, interpolation=cv2.INTER_NEAREST)
    native = sk.separer_plinthe_sure(base, rgb, d["horizon"], labels)
    for factor in [0.75, 0.5]:
        size = (round(w * factor), round(h * factor))
        reduced_rgb = cv2.resize(
            cv2.resize(im, size, interpolation=cv2.INTER_AREA),
            REFERENCE_SIZE,
            interpolation=cv2.INTER_LINEAR,
        )
        reduced_mask = (
            cv2.resize(
                cv2.resize(m.astype("uint8"), size, interpolation=cv2.INTER_NEAREST),
                REFERENCE_SIZE,
                interpolation=cv2.INTER_NEAREST,
            )
            > 0
        )
        for kind, image, mask in [
            ("rgb_only", reduced_rgb, base),
            ("mask_only", rgb, reduced_mask),
            ("both", reduced_rgb, reduced_mask),
        ]:
            result = sk.separer_plinthe_sure(mask, image, d["horizon"], labels)
            out.append(
                {
                    "scene": sid,
                    "scale": factor,
                    "ablation": kind,
                    "nativeState": native.etat,
                    "state": result.etat,
                    "applied": result.applique,
                    "maskChangedPixels": int((mask != base).sum()),
                    "rgbMeanDifference": float(
                        np.abs(image.astype(float) - rgb.astype(float)).mean()
                    ),
                    "ratio": result.ratio,
                    "segments": [
                        {
                            "state": s.etat,
                            "margin": s.marge,
                            "confidence": s.confiance,
                            "heightReferencePx": s.hauteur_px,
                            "columns": s.x1 - s.x0,
                            "reasons": s.raisons,
                            "band": s.bande,
                        }
                        for s in result.segments
                    ],
                }
            )
    print("ablation", sid, flush=True)
Path("review/skirting-resolution-v1/root-cause-ablation.json").write_text(
    json.dumps(out, indent=2), encoding="utf-8"
)

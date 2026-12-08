"""Foreground Evidence Preservation V1 — keep the object evidence OneFormer already produces.

Measured on the same run (review/foreground-evidence-v1): the existing tiled pass sees thin chair
legs as OBJECT top1 (P1 petite-piece: 105/136 missing pixels at scale 2, 185/188 at scale 1),
but only its floor probability is used, and the floor post-processing (edge snapping +
compact-hole filling) then refills those pixels as floor. Global 512-px labels see nothing there.

This module keeps that evidence WITHOUT touching the floor mask (the placement is frozen):
  1. object votes from tiles of the floor domain at a finer scale (top1 labels of the SAME compiled
     model, no logits, no new model);
  2. vote blobs are only a LOCALISATION, kept when connected to existing object evidence;
  3. the photo decides the shape: inside a blob, only pixels unlike the local floor ring (and not a
     shadow: same chroma, darker) are added. A coarse blob never becomes a halo of old floor.
Output: a boolean mask of added foreground pixels (no score leaves the backend).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import cv2
import numpy as np

from app.services.floor_highres import ENTREE_MODELE, _fenetre, _positions, bande_de_bord
from app.services.foreground import _CLASS_LOOKUP, RUG

#: object classes for the votes: the foreground classes of the pipeline, rugs excluded (own policy)
_VOTE_LOOKUP = _CLASS_LOOKUP.copy()
_VOTE_LOOKUP[RUG] = False


def tiled_object_votes(
    image_rgb: np.ndarray,
    floor_mask: np.ndarray,
    classes_tile: Callable[[np.ndarray], np.ndarray],
    *,
    scale: float = 1.0,
    band_radius: int = 26,
    overlap: float = 0.25,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Window-blended share of tiles whose top1 label is an object class, over the floor domain."""
    t0 = time.perf_counter()
    h, w = floor_mask.shape
    zone = bande_de_bord(floor_mask, band_radius) | floor_mask.astype(bool)
    votes = np.zeros((h, w), np.float32)
    weights = np.zeros((h, w), np.float32)
    if not zone.any():
        return votes, {"tiles": 0, "ms": 0.0, "scale": scale}
    th, tw = int(round(ENTREE_MODELE[0] * scale)), int(round(ENTREE_MODELE[1] * scale))
    ys, xs = np.nonzero(zone)
    step_y, step_x = max(1, int(th * (1 - overlap))), max(1, int(tw * (1 - overlap)))
    window = _fenetre(min(th, h), min(tw, w))
    tiles = 0
    for y0 in _positions(int(ys.min()), int(ys.max()) + 1, th, h, step_y):
        for x0 in _positions(int(xs.min()), int(xs.max()) + 1, tw, w, step_x):
            y1, x1 = min(h, y0 + th), min(w, x0 + tw)
            if not zone[y0:y1, x0:x1].any():
                continue
            tile = cv2.resize(
                image_rgb[y0:y1, x0:x1],
                (ENTREE_MODELE[1], ENTREE_MODELE[0]),
                interpolation=cv2.INTER_AREA,
            )
            labels = np.asarray(classes_tile(tile), dtype=np.int32)
            obj_in = np.take(_VOTE_LOOKUP, labels, mode="clip").astype(np.float32)
            obj = np.asarray(
                cv2.resize(obj_in, (x1 - x0, y1 - y0), interpolation=cv2.INTER_LINEAR), np.float32
            )
            f = window[: y1 - y0, : x1 - x0]
            votes[y0:y1, x0:x1] += obj * f
            weights[y0:y1, x0:x1] += f
            tiles += 1
    out = np.where(weights > 0, votes / np.maximum(weights, 1e-8), 0).astype(np.float32)
    return out, {"tiles": tiles, "scale": scale, "ms": round((time.perf_counter() - t0) * 1000, 1)}


def evidence_blobs(
    votes: np.ndarray, support: np.ndarray, evidence: np.ndarray, threshold: float = 0.5
) -> np.ndarray:
    """Object-vote regions in the floor support, kept only when connected to existing evidence."""
    blob = (votes >= threshold) & support
    n, lab = cv2.connectedComponents(blob.astype(np.uint8), connectivity=8)
    near = cv2.dilate(evidence.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    keep = np.zeros(n, bool)
    keep[np.unique(lab[near & blob])] = True
    keep[0] = False
    return np.asarray(keep[lab])


def carve(
    rgb: np.ndarray, blob: np.ndarray, support: np.ndarray, evidence: np.ndarray
) -> np.ndarray:
    """Inside the blobs only: pixels unlike the local floor ring, not shadows, connected."""
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    lab[..., 0] *= 100 / 255
    lab[..., 1:] -= 128
    b8 = blob.astype(np.uint8)
    ring = (
        (cv2.dilate(b8, np.ones((17, 17), np.uint8)) > 0)
        & ~(cv2.dilate(b8, np.ones((7, 7), np.uint8)) > 0)
        & support
        & ~evidence
    )
    wgt = ring.astype(np.float32)
    k = (41, 41)
    cnt = cv2.blur(wgt, k)
    mu = (
        np.stack([cv2.blur(lab[..., c] * wgt, k) for c in range(3)], -1)
        / np.maximum(cnt, 1e-6)[..., None]
    )
    d = np.sqrt(((lab - mu) ** 2).sum(-1))
    spread = np.sqrt(cv2.blur(d**2 * wgt, k) / np.maximum(cnt, 1e-6))
    ab = np.sqrt(((lab[..., 1:] - mu[..., 1:]) ** 2).sum(-1))
    # Shadow / contact darkening keeps the floor hue and scales its chroma: same hue (< 6 deg)
    # and chroma ratio 0.6-1.15 (salle-a-manger S5: the darkened floor under the ferrule).
    dhue = np.arctan2(lab[..., 2], lab[..., 1]) - np.arctan2(mu[..., 2], mu[..., 1])
    hue = np.degrees(np.abs(np.angle(np.exp(1j * dhue))))
    chroma = np.hypot(lab[..., 1], lab[..., 2]) / np.maximum(np.hypot(mu[..., 1], mu[..., 2]), 1e-3)
    same_hue = (hue < 6) & (chroma > 0.6) & (chroma < 1.15)
    shadow = (lab[..., 0] < mu[..., 0]) & ((ab < 6) | same_hue)
    cand = blob & (cnt > 1e-3) & (d > np.maximum(12.0, 2.5 * spread)) & ~shadow
    n, lc = cv2.connectedComponents(cand.astype(np.uint8), connectivity=8)
    near = cv2.dilate(evidence.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    keep = np.zeros(n, bool)
    keep[np.unique(lc[near & cand])] = True
    keep[0] = False
    return np.asarray(keep[lc])


def recover_foreground(
    image_rgb: np.ndarray,
    support: np.ndarray,
    semantic: np.ndarray,
    foreground: np.ndarray,
    votes: np.ndarray,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Added foreground pixels (inside the floor support) and compact statistics."""
    t0 = time.perf_counter()
    evidence = semantic | foreground
    blobs = evidence_blobs(votes, support, evidence)
    added = carve(image_rgb, blobs, support, evidence) & support & ~foreground
    return added, {
        "blobPixels": int(blobs.sum()),
        "addedPixels": int(added.sum()),
        "ms": round((time.perf_counter() - t0) * 1000, 1),
    }

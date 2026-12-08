"""Foreground Evidence Preservation V1 — offline ablation on SAME-RUN maps (DEV ONLY).

    python -m scripts.foreground_evidence_ablation

Replays the production photo refinement + V5 on the exact inputs captured by
scripts.foreground_evidence_trace, with variants:
  A  CURRENT                      (must reproduce the run's V5 mask exactly)
  C  SEMANTIC_CORE_PROTECTION     (core of the global object evidence immutable in photo refinement)
  E1 TILED_OBJECT_PRIOR           (+ tiled top1-object blob connected to existing evidence, as a
                                   PROBABLE prior that the photo refinement still carves)
  E1C E1 + core protection
Metrics on approxGT ROIs (±2 px band ignored): object recall, floor pixels turned foreground,
the same at >= 3 px from the object (halo), per ROI and in total.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.services.foreground_understanding import understand_foreground
from app.services.photo_mask_refiner import refine_photo_mask
from scripts.fine_occlusion_rois import ROIS

ROOT = Path(__file__).resolve().parents[1]
TR = ROOT / "review/foreground-evidence-v1/trace"
ROI_IDS = {
    "petite-piece": ["P1-chaise-pied-avant-droit", "P2-chaise-pied-avant-gauche", "P4-chaise-pied-droit", "P5-chaise-pied-arriere-centre"],
    "premibel-chambre": ["C2-socle-lit", "C5-pouf-contact", "C6-chaussures"],
    "salle-a-manger-meublee": ["S2-pied-chaise-centre", "S4-pied-chaise-droit"],
}


def semantic_core(semantic: np.ndarray) -> np.ndarray:
    """Core of the global object evidence: interior (>= 2 px deep) or the medial ridge of thin parts."""
    din = cv2.distanceTransform(semantic.astype(np.uint8), cv2.DIST_L2, 5)
    ridge = (din > 0) & (din >= cv2.dilate(din, np.ones((3, 3), np.uint8)) - 0.01)
    return (din >= 2) | ridge


def tiled_blob(vote: np.ndarray, support: np.ndarray, evidence: np.ndarray, threshold: float = 0.5) -> np.ndarray:
    """Tiled top1-object region, kept only where connected to existing object evidence."""
    blob = (vote >= threshold) & support
    n, lab = cv2.connectedComponents(blob.astype(np.uint8), connectivity=8)
    near = cv2.dilate(evidence.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    keep = np.zeros(n, bool)
    keep[np.unique(lab[near & blob])] = True
    keep[0] = False
    return keep[lab]


def deep_core(semantic: np.ndarray, depth: float = 3.0) -> np.ndarray:
    return cv2.distanceTransform(semantic.astype(np.uint8), cv2.DIST_L2, 5) >= depth


def carve(rgb: np.ndarray, blob: np.ndarray, support: np.ndarray, evidence: np.ndarray) -> np.ndarray:
    """Inside the tiled blob only: pixels that are NOT like the local floor ring (and not a shadow),
    connected to existing object evidence. The blob localises; the photo decides the shape."""
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    lab[..., 0] *= 100 / 255
    lab[..., 1:] -= 128
    ring = (cv2.dilate(blob.astype(np.uint8), np.ones((17, 17), np.uint8)) > 0) & ~(
        cv2.dilate(blob.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0) & support & ~evidence
    w = ring.astype(np.float32)
    k = (41, 41)
    cnt = cv2.blur(w, k)
    mu = np.stack([cv2.blur(lab[..., c] * w, k) for c in range(3)], -1) / np.maximum(cnt, 1e-6)[..., None]
    d = np.sqrt(((lab - mu) ** 2).sum(-1))
    spread = np.sqrt(cv2.blur(d ** 2 * w, k) / np.maximum(cnt, 1e-6))
    ab = np.sqrt(((lab[..., 1:] - mu[..., 1:]) ** 2).sum(-1))
    shadow = (ab < 6) & (lab[..., 0] < mu[..., 0])
    cand = blob & (cnt > 1e-3) & (d > np.maximum(12.0, 2.5 * spread)) & ~shadow
    n, labc = cv2.connectedComponents(cand.astype(np.uint8), connectivity=8)
    near = cv2.dilate(evidence.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    keep = np.zeros(n, bool)
    keep[np.unique(labc[near & cand])] = True
    keep[0] = False
    return keep[labc]


def pipeline(rgb: np.ndarray, support: np.ndarray, prior: np.ndarray, immutable: np.ndarray | None) -> np.ndarray:
    """Same order as floor_scene: photo refinement then V5 (within the floor support)."""
    r = refine_photo_mask(rgb, support, prior, immutable)
    source = prior.copy()
    source[support] = ~r.visible_floor[support]
    if immutable is not None:
        source |= immutable & support
    u = understand_foreground(rgb, support, source)
    out = u.mask.copy()
    if immutable is not None:
        out |= immutable & support
    return out


def ref(scene: str, rid: str) -> np.ndarray:
    r = cv2.imread(str(ROOT / f"review/fine-occlusion-v1/references/{scene}/{rid}.png"), 0)
    f = (r == 255).astype(np.uint8)
    k = np.ones((3, 3), np.uint8)
    r = r.copy()
    r[np.bitwise_xor(cv2.dilate(f, k), cv2.erode(f, k)) > 0] = 128
    return r


def metrics(fgmask: np.ndarray, scene: str, rid: str) -> dict[str, int]:
    box = next(r["box"] for r in ROIS[scene] if r["id"] == rid)
    x0, y0, x1, y1 = box
    R = ref(scene, rid)
    m = fgmask[y0:y1, x0:x1]
    fg, floor = R == 255, R == 0
    dist = cv2.distanceTransform((~fg).astype(np.uint8), cv2.DIST_L2, 3)
    return {"fg": int(fg.sum()), "recall": int((m & fg).sum()), "fp": int((m & floor).sum()),
            "fpFar3": int((m & floor & (dist >= 3)).sum())}


def main() -> None:
    rooms = {s["id"]: s["image"] for s in json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]}
    report: dict[str, Any] = {}
    for scene, rids in ROI_IDS.items():
        d = np.load(TR / scene / "full.npz")
        rgb = cv2.imread(str(ROOT / "web/assets/images" / rooms[scene]))[:, :, ::-1].copy()
        support, semantic, vote = d["support"], d["semantic"], d["tiledVote"].astype(np.float32)
        core = semantic_core(semantic) & support
        blob = tiled_blob(vote, support, semantic | d["v5"])
        variants = {
            "A": pipeline(rgb, support, semantic, None),
            "C": pipeline(rgb, support, semantic, core),
            "E1": pipeline(rgb, support, semantic | blob, None),
            "E1C": pipeline(rgb, support, semantic | blob, core),
            "C3": pipeline(rgb, support, semantic, deep_core(semantic) & support),
        }
        carved = carve(rgb, blob, support, semantic | d["v5"])
        variants["E2"] = variants["A"] | (carved & support)
        variants["E2C3"] = variants["C3"] | (carved & support)
        sanity = int((variants["A"] != d["v5"]).sum())
        report[scene] = {"sanityA_vs_run_pixels": sanity, "blobPixels": int(blob.sum()), "corePixels": int(core.sum())}
        for rid in rids:
            report[scene][rid] = {v: metrics(m, scene, rid) for v, m in variants.items()}
        np.savez_compressed(TR / scene / "ablation.npz", **{k: v for k, v in variants.items()}, blob=blob, core=core)
    (TR.parent / "ablation.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    for scene, r in report.items():
        print(scene, "sanity", r["sanityA_vs_run_pixels"], "blob", r["blobPixels"])
        for rid, m in r.items():
            if isinstance(m, dict) and "A" in m:
                print("  ", rid[:24].ljust(24), " ".join(f"{v}:{x['recall']}/{x['fg']} fp{x['fp']} far{x['fpFar3']}" for v, x in m.items()))


if __name__ == "__main__":
    main()

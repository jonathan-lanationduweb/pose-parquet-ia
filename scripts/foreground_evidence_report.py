"""Foreground Evidence V1 — assemble metrics (DEV ONLY).

    python -m scripts.foreground_evidence_report

MODEL EVIDENCE: A–G classification of the missing approxGT pixels from the same-run trace.
FINAL COMPOSITE: browser renders of the flag OFF / ON scenes (captures-off / captures-on),
variants s0f0 (current renderer) and s1f1 (seed recovery + fine occlusion).
Writes review/foreground-evidence-v1/metrics.json and crops/<scene>/<roi>.png.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from scripts.fine_occlusion_rois import ROIS
from scripts.seed_recovery_report import reference, render_metrics, seed_metrics

ROOT = Path(__file__).resolve().parents[1]
FE = ROOT / "review/foreground-evidence-v1"
SCENES = ["petite-piece", "premibel-chambre", "salle-a-manger-meublee"]
FOCUS = {
    "P1-chaise-pied-avant-droit",
    "P2-chaise-pied-avant-gauche",
    "P4-chaise-pied-droit",
    "P5-chaise-pied-arriere-centre",
    "C2-socle-lit",
    "C5-pouf-contact",
    "C6-chaussures",
    "S2-pied-chaise-centre",
    "S4-pied-chaise-droit",
}
FLOOR, WALL = 3, 0
STRUCT = {0, 1, 3, 5, 8, 14, 28}  # wall building floor ceiling window door rug(own policy)


def classify(scene: str, rid: str) -> dict[str, Any] | None:
    p = FE / "trace" / scene / f"{rid}.npz"
    if not p.exists():
        return None
    d = np.load(p)
    ref, kind = reference(scene, rid, 2)
    fg = (ref == 255) & d["support"]
    miss = fg & ~d["v5"]
    g1, g2, g2s, g1s = d["g_top1"], d["g_top2"], d["g_top2s"], d["g_top1s"]
    gobj = ~np.isin(g1, list(STRUCT))
    tcov = d["t_covered"]
    t1 = d["t_top1"]
    tobj = tcov & ~np.isin(t1, list(STRUCT))
    best = np.maximum(d["g_bestObjS"], np.where(tcov, d["t_bestObjS"], 0))
    close2 = (g1 == FLOOR) & ~np.isin(g2, list(STRUCT)) & ((g1s - g2s) < 0.15)
    cat = np.full(miss.shape, "G", dtype="<U1")
    cat[gobj] = "A"
    cat[~gobj & close2] = "B"
    cat[~gobj & ~close2 & tobj] = "C"
    cat[~gobj & ~close2 & ~tobj & (best >= 0.1)] = "D"
    cat[np.isin(g1, [WALL, 1, 5, 8, 14]) & ~tobj] = "E"
    cat[~gobj & ~close2 & ~tobj & (best < 0.1) & (g1 == FLOOR)] = "F"
    counts = {c: int((miss & (cat == c)).sum()) for c in "ABCDEFG"}
    return {"kind": kind, "fg": int(fg.sum()), "missing": int(miss.sum()), "categories": counts}


def crop(scene: str, rid: str, box: list[int]) -> str:
    x0, y0, x1, y1 = box
    tiles = []
    for tag in ("off", "on"):
        d = FE / f"captures-{tag}/user-import/{scene}"
        for v in ("s0f0", "s1f1"):
            im = cv2.imread(str(d / f"{v}-final.png"))
            if im is None:
                continue
            c = im[y0:y1, x0:x1]
            k = max(1, 240 // max(1, y1 - y0))
            c = cv2.resize(c, None, fx=k, fy=k, interpolation=cv2.INTER_NEAREST)
            cv2.putText(c, f"{tag} {v}", (3, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1)
            tiles.append(c)
    ph = cv2.imread(str(FE / f"captures-off/user-import/{scene}/s0f0-photo.png"))
    if ph is not None and tiles:
        c = cv2.resize(ph[y0:y1, x0:x1], tiles[0].shape[1::-1], interpolation=cv2.INTER_NEAREST)
        tiles.insert(0, c)
    out = FE / "crops" / scene / f"{rid}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), np.hstack(tiles))
    return str(out.relative_to(FE)).replace("\\", "/")


def main() -> None:
    res: dict[str, Any] = {}
    for scene in SCENES:
        for r in ROIS[scene]:
            rid, box = r["id"], r["box"]
            ref, kind = reference(scene, rid, 2)
            x0, y0, x1, y1 = box
            row: dict[str, Any] = {
                "scene": scene,
                "focus": rid in FOCUS,
                "refKind": kind,
                "evidence": classify(scene, rid),
                "composite": {},
            }
            for tag in ("off", "on"):
                d = FE / f"captures-{tag}/user-import/{scene}"
                cov = cv2.imread(str(d / "s0f0-coverage.png"), 0)[y0:y1, x0:x1]
                seed_a = cv2.imread(str(d / "s0f0-confirmed.png"), 0)[y0:y1, x0:x1] >= 128
                added = cv2.imread(str(d / "s1f1-added.png"), 0)
                seed_d = seed_a | ((added[y0:y1, x0:x1] >= 250) if added is not None else False)
                for v, seed in (("s0f0", seed_a), ("s1f1", seed_d)):
                    row["composite"][f"{tag}-{v}"] = seed_metrics(
                        seed, ref, cov, seed_a
                    ) | render_metrics(d, v, box, ref)
            row["crop"] = crop(scene, rid, box)
            res[rid] = row
    (FE / "metrics.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    keys = [
        "seedRecall",
        "falsePositivePixels",
        "parquetOverObjectPixels",
        "oldFloorHaloFar3pxPixels",
        "boundaryF",
    ]
    for rid, r in res.items():
        e = r["evidence"]
        print(
            ("*" if r["focus"] else " "),
            rid[:26].ljust(26),
            r["refKind"],
            (e or {}).get("missing"),
            (e or {}).get("categories"),
        )
        for k, m in r["composite"].items():
            print("      ", k.ljust(9), " ".join(f"{x}={m[x]}" for x in keys))


if __name__ == "__main__":
    main()

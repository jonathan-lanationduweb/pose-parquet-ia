"""Foreground Evidence Preservation V1 — SAME-RUN instrumentation (DEV ONLY).

    python -m scripts.foreground_evidence_trace [scene ...]

One `analyse_room` execution per photo (full quality path, Placement V1 ON as in the frozen scenes).
During that very run, stage functions are wrapped (no production code changed) and the OneFormer
input tensors are captured. The RAW OneFormer graph (same checkpoint, same compiled device) is then
re-run on exactly those tensors to recover the 150 class scores before argmax, for the global pass
and for the existing tiled pass (same tile layout, same blending window). Only ROI crops and compact
statistics are written: review/foreground-evidence-v1/trace/<scene>/{roi}.npz + trace.json + scene.json.

Scores are RELATIVE shares (class score / sum of class scores), never calibrated probabilities.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "review/foreground-evidence-v1/trace"
SCENES = ["petite-piece", "premibel-chambre", "salle-a-manger-meublee"]
ROI_IDS = {
    "petite-piece": ["P1-chaise-pied-avant-droit", "P2-chaise-pied-avant-gauche", "P4-chaise-pied-droit", "P5-chaise-pied-arriere-centre"],
    "premibel-chambre": ["C2-socle-lit", "C5-pouf-contact", "C6-chaussures"],
    "salle-a-manger-meublee": ["S2-pied-chaise-centre", "S4-pied-chaise-droit"],
}
# ADE20K classes that are structure / outdoor stuff, never a movable occluder.
STRUCTURAL = {0, 1, 2, 3, 4, 5, 6, 8, 9, 11, 13, 14, 16, 21, 25, 26, 29, 32, 34, 38, 42, 46, 48,
              52, 53, 54, 59, 60, 61, 68, 91, 94, 96, 101, 113, 121, 128, 140}
FLOOR, WALL, RUG = 3, 0, 28


class Recorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.stages: dict[str, Any] = {}
        self.tiled: dict[str, Any] = {}


REC = Recorder()


def install_wrappers() -> None:
    """Wrap stage functions of THIS run (process-local, DEV only)."""
    from app.services import floor_highres, floor_scene, openvino_floor

    orig_call = openvino_floor.OpenVinoOneFormer.__call__

    def call(self: Any, **inputs: Any) -> Any:
        REC.calls.append({"pixel_values": inputs["pixel_values"].cpu().numpy().copy(),
                          "task_inputs": inputs["task_inputs"].cpu().numpy().copy(),
                          "shape": self.active_shape, "model": self})
        return orig_call(self, **inputs)

    openvino_floor.OpenVinoOneFormer.__call__ = call  # type: ignore[method-assign]

    orig_tiles = floor_highres.raffiner_bord

    def tiles(image_rgb: np.ndarray, masque: np.ndarray, sol_tuile: Any, **kw: Any) -> Any:
        before = len(REC.calls)
        r = orig_tiles(image_rgb, masque, sol_tuile, **kw)
        REC.tiled.setdefault("runs", []).append({"globalMask": masque.copy(), "result": r.masque.copy(),
                                                  "calls": (before, len(REC.calls)), "kw": kw, "tiles": r.tuiles})
        return r

    floor_highres.raffiner_bord = tiles  # type: ignore[assignment]

    def wrap(name: str, fn: Any) -> Any:
        def w(*a: Any, **k: Any) -> Any:
            out = fn(*a, **k)
            REC.stages.setdefault(name, []).append((a, k, out))
            return out
        return w

    for name in ("build_foreground", "refine_photo_mask", "understand_foreground", "estimate_room_layout"):
        setattr(floor_scene, name, wrap(name, getattr(floor_scene, name)))


def raw_scores(model: Any, pixel_values: np.ndarray, task_inputs: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    """150 x H x W class scores at model-input resolution (same maths as the fused graph)."""
    raw_path = ROOT / ("models/oneformer-openvino-512x352.xml" if shape == (352, 512) else "models/oneformer-openvino-512-square.xml")
    key = ("raw", shape)
    if key not in model.compiled_profiles:
        model.compiled_profiles[key] = model.core.compile_model(str(raw_path), model.target, model.options)
    compiled = model.compiled_profiles[key]
    res = compiled([pixel_values, task_inputs])
    cls, msk = res[compiled.output(0)][0], res[compiled.output(1)][0]
    e = np.exp(cls - cls.max(axis=1, keepdims=True))
    probs = (e / e.sum(axis=1, keepdims=True))[:, :150]
    masks = 1 / (1 + np.exp(-msk))
    scores = np.einsum("qc,qhw->chw", probs, masks).astype(np.float32)
    h, w = shape
    return np.stack([cv2.resize(s, (w, h), interpolation=cv2.INTER_LINEAR) for s in scores])


def summarize(vecs: np.ndarray) -> dict[str, np.ndarray]:
    """Per-pixel top1/top2 and aggregates from (..., 150) relative scores."""
    total = np.maximum(vecs.sum(axis=-1, keepdims=True), 1e-8)
    share = vecs / total
    order = np.argsort(-share, axis=-1)
    top1, top2 = order[..., 0], order[..., 1]
    s1 = np.take_along_axis(share, top1[..., None], -1)[..., 0]
    s2 = np.take_along_axis(share, top2[..., None], -1)[..., 0]
    fg_mask = np.ones(150, bool)
    fg_mask[list(STRUCTURAL)] = False
    fg = share[..., fg_mask].sum(-1)
    obj = share.copy()
    obj[..., ~fg_mask] = -1
    best_obj = obj.argmax(-1)
    best_obj_s = np.take_along_axis(share, best_obj[..., None], -1)[..., 0]
    return {"top1": top1.astype(np.int16), "top1s": s1.astype(np.float32), "top2": top2.astype(np.int16),
            "top2s": s2.astype(np.float32), "fg": fg.astype(np.float32), "floor": share[..., FLOOR].astype(np.float32),
            "wall": share[..., WALL].astype(np.float32), "bestObj": best_obj.astype(np.int16), "bestObjS": best_obj_s.astype(np.float32)}


def sample(scores_in: np.ndarray, xs: np.ndarray, ys: np.ndarray, sx: float, sy: float, nearest: bool) -> np.ndarray:
    """Sample (N,150) class vectors at source pixels from an input-resolution score volume."""
    c, h, w = scores_in.shape
    # sx, sy = model-input pixels per source pixel
    u = (xs + 0.5) * sx - 0.5
    v = (ys + 0.5) * sy - 0.5
    if nearest:
        ui = np.clip(np.floor((xs + 0.5) * sx).astype(int), 0, w - 1)
        vi = np.clip(np.floor((ys + 0.5) * sy).astype(int), 0, h - 1)
        return scores_in[:, vi, ui].T
    u0 = np.clip(np.floor(u).astype(int), 0, w - 1)
    v0 = np.clip(np.floor(v).astype(int), 0, h - 1)
    u1, v1 = np.clip(u0 + 1, 0, w - 1), np.clip(v0 + 1, 0, h - 1)
    fu, fv = np.clip(u - u0, 0, 1), np.clip(v - v0, 0, 1)
    a = scores_in[:, v0, u0] * (1 - fu) + scores_in[:, v0, u1] * fu
    b = scores_in[:, v1, u0] * (1 - fu) + scores_in[:, v1, u1] * fu
    return (a * (1 - fv) + b * fv).T


def run(scene: str) -> dict[str, Any]:
    os.environ.setdefault("PPAI_PLACEMENT_ENGINE_V1", "1")
    os.environ.setdefault("PPAI_EXPERIMENTAL_FLOOR", "1")
    from scripts.fine_occlusion_rois import ROIS
    from app.services import floor_highres
    from app.services.foreground import _CLASS_LOOKUP
    from app.services.image_loader import load_image
    from app.services.pipeline import analyse_room

    rooms = {s["id"]: s["image"] for s in json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]}
    data = (ROOT / "web/assets/images" / rooms[scene]).read_bytes()
    rgb = load_image(data).rgb
    H, W = rgb.shape[:2]
    REC.calls.clear(); REC.stages.clear(); REC.tiled.clear()
    t0 = time.perf_counter()
    result = json.loads(analyse_room(data).result.model_dump_json(by_alias=True))
    run_ms = (time.perf_counter() - t0) * 1000
    floor = result["experimental"]["floor"]
    scene_json = floor["sceneData"]
    out = OUT / scene
    out.mkdir(parents=True, exist_ok=True)
    (out / "scene.json").write_text(json.dumps(scene_json), encoding="utf-8")
    # ---- global pass: the first OneFormer call of the run ----
    t1 = time.perf_counter()
    g = REC.calls[0]
    model, shape = g["model"], g["shape"]
    scores_g = raw_scores(model, g["pixel_values"], g["task_inputs"], shape)
    ratio = min(1.0, shape[0] / H, shape[1] / W)
    small = (max(1, round(H * ratio)), max(1, round(W * ratio)))
    sx, sy = small[1] / W, small[0] / H
    # production labels of the same run vs recomputed argmax (sanity)
    labels_prod = REC.stages["build_foreground"][0][0][0]
    lab_in = scores_g[:, : small[0], : small[1]].argmax(0).astype(np.int32)
    lab_src = cv2.resize(lab_in, (W, H), interpolation=cv2.INTER_NEAREST)
    agreement = float((lab_src == labels_prod).mean()) if labels_prod is not None and labels_prod.shape == lab_src.shape else None
    score_ms = (time.perf_counter() - t1) * 1000
    # ---- stage masks of the same run (source resolution) ----
    bf = REC.stages["build_foreground"][0]
    raffine = bf[0][1]
    semantic_fg = bf[2].refined.copy()  # labels in OBJECT_CLASSES (+rug), before photo refinement
    layout = REC.stages["estimate_room_layout"][-1][2]
    support = layout.support
    refined_vis = REC.stages["refine_photo_mask"][-1][2].visible_floor if "refine_photo_mask" in REC.stages else None
    refined_fg = support & ~refined_vis if refined_vis is not None else semantic_fg
    v5 = REC.stages["understand_foreground"][-1][2].mask if "understand_foreground" in REC.stages else refined_fg
    poly = np.zeros((H, W), np.uint8)
    for o in scene_json["occluders"]:
        pts = np.array([[p["x"] * W * 16, p["y"] * H * 16] for p in o["polygon"]], np.int32)
        cv2.fillPoly(poly, [pts], 1, lineType=cv2.LINE_8, shift=4)
        for hole in o.get("holes") or []:
            hp = np.array([[p["x"] * W * 16, p["y"] * H * 16] for p in hole], np.int32)
            cv2.fillPoly(poly, [hp], 0, lineType=cv2.LINE_8, shift=4)
    tiled_runs = REC.tiled.get("runs", [])
    floor_global = tiled_runs[0]["globalMask"] if tiled_runs else raffine
    floor_tiled = tiled_runs[0]["result"] if tiled_runs else raffine
    # ---- tiled pass: same tile layout, raw class scores blended with the same window ----
    t2 = time.perf_counter()
    rois = {r["id"]: r for r in ROIS[scene] if r["id"] in ROI_IDS[scene]}
    roi_pix = {rid: np.mgrid[r["box"][1]:r["box"][3], r["box"][0]:r["box"][2]] for rid, r in rois.items()}
    tiled_acc = {rid: np.zeros((*pix[0].shape, 150), np.float32) for rid, pix in roi_pix.items()}
    tiled_w = {rid: np.zeros(pix[0].shape, np.float32) for rid, pix in roi_pix.items()}
    tile_count = 0
    vote_sum = np.zeros((H, W), np.float32)  # tiled top1-object vote (same window as raffiner_bord)
    vote_w = np.zeros((H, W), np.float32)
    if tiled_runs:
        tr = tiled_runs[0]
        kw = tr["kw"]
        echelle = kw.get("echelle", 1.0)
        masque = tr["globalMask"]
        bande = floor_highres.bande_de_bord(masque, kw.get("rayon_bande", 26)) | masque.astype(bool)
        th, tw = int(round(352 * echelle)), int(round(512 * echelle))
        ys, xs = np.nonzero(bande)
        rec = kw.get("recouvrement", 0.25)
        pas_y, pas_x = max(1, int(th * (1 - rec))), max(1, int(tw * (1 - rec)))
        calls = REC.calls[tr["calls"][0]: tr["calls"][1]]
        k = 0
        for y0 in floor_highres._positions(int(ys.min()), int(ys.max()) + 1, th, H, pas_y):
            for x0 in floor_highres._positions(int(xs.min()), int(xs.max()) + 1, tw, W, pas_x):
                y1, x1 = min(H, y0 + th), min(W, x0 + tw)
                if not bande[y0:y1, x0:x1].any():
                    continue
                c = calls[k]; k += 1
                sc = raw_scores(c["model"], c["pixel_values"], c["task_inputs"], c["shape"])
                fen = floor_highres._fenetre(min(th, H), min(tw, W))[: y1 - y0, : x1 - x0]
                top_in = sc.argmax(0).astype(np.int32)
                obj_in = np.take(_CLASS_LOOKUP, top_in, mode="clip").astype(np.float32)
                obj_src = cv2.resize(obj_in, (x1 - x0, y1 - y0), interpolation=cv2.INTER_LINEAR)
                vote_sum[y0:y1, x0:x1] += obj_src * fen
                vote_w[y0:y1, x0:x1] += fen
                tsx, tsy = 512 / (x1 - x0), 352 / (y1 - y0)
                for rid, (py, px) in roi_pix.items():
                    inside = (py >= y0) & (py < y1) & (px >= x0) & (px < x1)
                    if not inside.any():
                        continue
                    v = sample(sc, (px[inside] - x0).astype(float), (py[inside] - y0).astype(float), tsx, tsy, nearest=False)
                    wgt = fen[py[inside] - y0, px[inside] - x0]
                    tiled_acc[rid][inside] += v * wgt[:, None]
                    tiled_w[rid][inside] += wgt
                tile_count += 1
    tiled_ms = (time.perf_counter() - t2) * 1000
    # ---- per ROI npz ----
    stats: dict[str, Any] = {"scene": scene, "size": [W, H], "inputShape": list(shape), "small": list(small),
                             "sourcePxPerInputPx": round(1 / sx, 3), "labelAgreement": agreement,
                             "runMs": round(run_ms), "scoreMs": round(score_ms), "tiledScoreMs": round(tiled_ms),
                             "tiles": tile_count, "tiledEchelle": tiled_runs[0]["kw"].get("echelle") if tiled_runs else None,
                             "provenance": {k: floor["sceneProvenance"].get(k) for k in ("highResBoundary", "foregroundRefinement")}}
    for rid, (py, px) in roi_pix.items():
        gx, gy = px.ravel().astype(float), py.ravel().astype(float)
        near = summarize(sample(scores_g, gx, gy, sx, sy, nearest=True).reshape(*py.shape, 150))
        soft = summarize(sample(scores_g, gx, gy, sx, sy, nearest=False).reshape(*py.shape, 150))
        tw_ = np.maximum(tiled_w[rid][..., None], 1e-8)
        til = summarize(tiled_acc[rid] / tw_) if tile_count else None
        y0, y1, x0, x1 = py.min(), py.max() + 1, px.min(), px.max() + 1
        crop = lambda m: np.asarray(m)[y0:y1, x0:x1]  # noqa: E731
        arrays = {f"g_{k}": v for k, v in near.items()} | {f"s_{k}": v for k, v in soft.items()}
        if til:
            arrays |= {f"t_{k}": v for k, v in til.items()} | {"t_covered": tiled_w[rid] > 0}
        arrays |= {"labels": crop(labels_prod).astype(np.int16), "floorGlobal": crop(floor_global), "floorTiled": crop(floor_tiled),
                   "floorFinal": crop(raffine), "support": crop(support), "semanticFg": crop(semantic_fg),
                   "refinedFg": crop(refined_fg), "v5": crop(v5), "polygons": crop(poly).astype(bool),
                   "objectLookup": crop(np.take(_CLASS_LOOKUP, labels_prod.astype(np.int32), mode="clip"))}
        np.savez_compressed(out / f"{rid}.npz", **arrays)
    tiled_vote = np.where(vote_w > 0, vote_sum / np.maximum(vote_w, 1e-8), 0).astype(np.float16)
    np.savez_compressed(out / "full.npz", support=support, semantic=np.take(_CLASS_LOOKUP, labels_prod.astype(np.int32), mode="clip"),
                        labels=labels_prod.astype(np.int16), floorFinal=raffine, tiledVote=tiled_vote, v5=v5, refinedFg=refined_fg)
    (out / "trace.json").write_text(json.dumps(stats, indent=1), encoding="utf-8")
    print(scene, json.dumps(stats))
    return stats


def main() -> None:
    install_wrappers()
    for s in sys.argv[1:] or SCENES:
        run(s)


if __name__ == "__main__":
    main()

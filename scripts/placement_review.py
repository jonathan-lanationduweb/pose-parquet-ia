"""Placement Engine V1 — geometry review on real scenes (GRID first, before any parquet).

    python -m scripts.placement_review [sceneId ...] [--layouts DIR] [--out DIR]

Per scene: CURRENT placement (current pipeline) vs the new solver variants, drawn as a neutral
projective grid (0.5 m cells in floor UV) clipped by the floor support. Oracle quads (human
projective references, review/oracle-roomvo-benchmark-v1-claude) are used ONLY to score, never as
input. Uses the one-time segmentation cache (scripts/placement_cache.py).
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.services import placement_engine as pe
from app.services import placement_quality as pq
from app.services.floor_scene import FOCAL_RATIO, estimate_perspective, refine_mask
from app.services.image_loader import load_image
from app.services.room_layout import estimate_room_layout
from app.services.room_layout_evidence import RoomLayoutEvidence, parse_ulayout

ROOT = Path(__file__).resolve().parents[1]


def bgr(a: Any) -> Any:
    return cv2.cvtColor(a, cv2.COLOR_RGB2BGR)


CACHE = ROOT / "review/automatic-placement-v1/cache"
ORACLE = ROOT / "review/oracle-roomvo-benchmark-v1-claude"
#: Oracle folder name for a scene id (evaluation only).
ORACLE_OF = {
    "bureau-vide": "bureau-vide",
    "salle-a-manger-meublee": "salle-a-manger",
    "premibel-chambre": "premibel-chambre",
    "premibel-entree": "premibel-entree",
    "petite-piece": "petite-piece",
}
DEV = ("premibel-chambre", "premibel-entree", "petite-piece")
CONTROL = ("bureau-vide", "salle-a-manger-meublee")


def corpus() -> list[dict[str, str]]:
    rooms = json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    return [{"id": s["id"], "image": f"web/assets/images/{s['image']}"} for s in rooms]


def grid_overlay(
    rgb: np.ndarray,
    hm: np.ndarray | None,
    support: np.ndarray,
    *,
    step: float = 0.5,
    color_u: tuple[int, int, int] = (0, 220, 255),
    color_v: tuple[int, int, int] = (255, 60, 200),
    horizon: np.ndarray | None = None,
) -> np.ndarray:
    """Neutral projective grid: floor UV lines every `step` metres, only on the floor support."""
    out = rgb.copy()
    h, w = support.shape
    if hm is None:
        cv2.putText(out, "NO PLACEMENT", (20, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (255, 40, 40), 4)
        return out
    hi = np.linalg.inv(hm)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float64)
    den = hi[2, 0] * xs + hi[2, 1] * ys + hi[2, 2]
    u = (hi[0, 0] * xs + hi[0, 1] * ys + hi[0, 2]) / den
    v = (hi[1, 0] * xs + hi[1, 1] * ys + hi[1, 2]) / den
    sign = np.sign(np.median(den[support])) if support.any() else 1.0
    valid = support & (np.sign(den) == sign) & np.isfinite(u) & np.isfinite(v)
    for comp, col in ((u, color_u), (v, color_v)):
        gy, gx = np.gradient(comp)
        g = np.hypot(gx, gy) + 1e-12
        d = np.abs(comp / step - np.round(comp / step)) * step / g
        line = valid & (d < 1.1)
        out[line] = (0.25 * out[line] + 0.75 * np.array(col)).astype(np.uint8)
    edge = support & ~(cv2.erode(support.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
    out[edge] = (255, 255, 255)
    if horizon is not None and abs(horizon[1]) > 1e-9:
        y0, y1 = -(horizon[2]) / horizon[1], -(horizon[0] * w + horizon[2]) / horizon[1]
        if -5 * h < y0 < 5 * h:
            cv2.line(out, (0, int(y0)), (w, int(y1)), (255, 230, 0), 2, cv2.LINE_AA)
    return out


def label(img: np.ndarray, text: str) -> np.ndarray:
    out = img.copy()
    cv2.rectangle(out, (0, 0), (min(out.shape[1], 14 + 13 * len(text)), 34), (15, 15, 15), -1)
    cv2.putText(out, text, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (240, 240, 240), 2, cv2.LINE_AA)
    return out


def oracle_h(scene_id: str, w: int, h: int) -> np.ndarray | None:
    name = ORACLE_OF.get(scene_id)
    if not name:
        return None
    d = json.loads((ORACLE / name / "stages/full-oracle.json").read_text(encoding="utf-8"))
    pl = d["floorZones"][0]["plane"]
    quad = [(p["x"], p["y"]) for p in pl["quad"]]
    return pe.homography_from_quad(quad, (pl["meters"]["width"], pl["meters"]["depth"]), w, h)


def compare_to_oracle(hm: np.ndarray, ho: np.ndarray, support: np.ndarray) -> dict[str, Any]:
    """EVALUATION ONLY. Horizon, floor directions and depth compression vs the human reference."""
    h, w = support.shape
    pts = pq.floor_samples(support, 300)
    hz, ho_z = pq.horizon_of(hm), pq.horizon_of(ho)
    dirs = []
    for x, y in pts:
        a = sorted(
            math.degrees(
                math.atan2(
                    *((v[1], v[0]) if abs(v[2]) < 1e-9 else (v[1] / v[2] - y, v[0] / v[2] - x))
                )
            )
            % 180
            for v in (hm[:, 0], hm[:, 1])
        )
        b = sorted(
            math.degrees(
                math.atan2(
                    *((v[1], v[0]) if abs(v[2]) < 1e-9 else (v[1] / v[2] - y, v[0] / v[2] - x))
                )
            )
            % 180
            for v in (ho[:, 0], ho[:, 1])
        )
        dirs.append(max(min(abs(p - q), 180 - abs(p - q)) for p, q in zip(a, b, strict=True)))

    def ratio(hh: np.ndarray) -> float:
        ys = np.percentile(pts[:, 1], [95, 5])
        x = float(np.median(pts[:, 0]))
        hi = np.linalg.inv(hh)
        c = pq.cell_size(hh, pq.apply(hi, np.array([[x, ys[0]], [x, ys[1]]])))
        return float(c[0] / max(c[1], 1e-9))

    r_new, r_or = ratio(hm), ratio(ho)
    return {
        "horizonErrorFrac": round(abs(pe.horizon_y(hz, w / 2) - pe.horizon_y(ho_z, w / 2)) / h, 4),
        "rollErrorDeg": round(abs(pe.roll_deg(hz) - pe.roll_deg(ho_z)), 2),
        "directionErrorDegMean": round(float(np.mean(dirs)), 2),
        "directionErrorDegP90": round(float(np.percentile(dirs, 90)), 2),
        "depthCompressionLogError": round(abs(math.log(max(r_new, 1e-9) / max(r_or, 1e-9))), 3),
        "nearFarRatio": [round(r_new, 2), round(r_or, 2)],
    }


def debug_overlay(rgb: np.ndarray, ev: pe.Evidence, chosen: dict[str, Any] | None) -> np.ndarray:
    out = (rgb * 0.55).astype(np.uint8)
    for s in ev.segments:
        cv2.line(out, (int(s.x0), int(s.y0)), (int(s.x1), int(s.y1)), (120, 120, 120), 1)
    colors = {"SEMANTICS": (60, 255, 60), "ROOM_LAYOUT": (255, 160, 0)}
    for lay in ev.layouts:
        for s in lay.floor_wall_boundary:
            cv2.line(
                out,
                (int(s.x0), int(s.y0)),
                (int(s.x1), int(s.y1)),
                colors.get(lay.group, (255, 255, 255)),
                3,
            )
        for s in lay.ceiling_wall_boundary:
            cv2.line(
                out,
                (int(s.x0), int(s.y0)),
                (int(s.x1), int(s.y1)),
                colors.get(lay.group, (255, 255, 255)),
                2,
            )
    if chosen is not None:
        for v, col in zip(chosen["directions"], ((0, 220, 255), (255, 60, 200)), strict=True):
            if abs(v[2]) < 1e-9:
                continue
            vx, vy = v[0] / v[2], v[1] / v[2]
            for s in ev.segments[::3]:
                if s.angle_from_vertical_deg > 12 and pq.direction_error_deg(s, v) < 1.5:
                    mx, my = s.midpoint
                    cv2.line(
                        out,
                        (int(mx), int(my)),
                        (int(np.clip(vx, -1e5, 1e5)), int(np.clip(vy, -1e5, 1e5))),
                        col,
                        1,
                    )
    return out


def layouts_for(scene_id: str, w: int, h: int, layout_dir: Path | None) -> list[RoomLayoutEvidence]:
    if layout_dir is None:
        return []
    p = layout_dir / f"{scene_id}.json"
    if not p.exists():
        return []
    return [parse_ulayout(json.loads(p.read_text(encoding="utf-8")), w, h)]


def review_scene(scene: dict[str, str], out_root: Path, layout_dir: Path | None) -> dict[str, Any]:
    sid = scene["id"]
    data = (ROOT / scene["image"]).read_bytes()
    img = load_image(data)
    rgb = img.rgb
    h, w = rgb.shape[:2]
    cache = np.load(CACHE / f"{sid}.npz")
    mask, labels = cache["mask"], cache["labels"].astype(np.int32)
    t = time.perf_counter()
    raffine = refine_mask(mask, image_rgb=rgb)
    layout = estimate_room_layout(raffine, labels)
    persp = estimate_perspective(layout.support, image_rgb=rgb, exif_focal_px=None)
    current_ms = (time.perf_counter() - t) * 1000
    res: dict[str, Any] = {"scene": sid, "size": [w, h], "currentMs": round(current_ms)}
    if persp is None:
        res["current"] = {"available": False}
        return res
    layouts = layouts_for(sid, w, h, layout_dir)
    t = time.perf_counter()
    ev, timings = pe.gather_evidence(
        rgb,
        layout.support,
        labels,
        persp.camera,
        layouts=layouts,
        focal_prior=FOCAL_RATIO * w,
        focal_prior_source="prior",
    )
    variants = ("FUSION",) + (("ROOM_LAYOUT", "LINES+LAYOUT") if layouts else ())
    placement, reports = pe.solve_floor_placement(
        ev, list(persp.quad), (float(persp.meters[0]), float(persp.meters[1])), variants=variants
    )
    res["engineMs"] = round((time.perf_counter() - t) * 1000)
    res["timings"] = timings
    res["currentMethod"] = persp.method
    res["placement"] = placement.to_dict(w, h)
    res["variants"] = reports
    cur_h = pe.homography_from_quad(
        list(persp.quad), (float(persp.meters[0]), float(persp.meters[1])), w, h
    )
    new_h = placement.h_floor_to_image
    ho = oracle_h(sid, w, h)
    if ho is not None:
        res["oracle"] = {
            "CURRENT": compare_to_oracle(cur_h, ho, layout.support),
            "NEW": compare_to_oracle(new_h if new_h is not None else cur_h, ho, layout.support),
        }
        for name in variants:
            r = pe.best_candidate(ev, pe.VARIANT_GROUPS[name])
            if r is not None:
                res["oracle"][name] = compare_to_oracle(r["H"], ho, layout.support)
    out = out_root / sid
    out.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out / "01-source.jpg"), bgr(rgb), [cv2.IMWRITE_JPEG_QUALITY, 90])
    cur_grid = grid_overlay(rgb, cur_h, layout.support, horizon=pq.horizon_of(cur_h))
    new_grid = grid_overlay(rgb, new_h, layout.support, horizon=placement.horizon_line)
    cv2.imwrite(
        str(out / "02-current-grid.jpg"),
        bgr(label(cur_grid, f"CURRENT {persp.method}")),
        [cv2.IMWRITE_JPEG_QUALITY, 90],
    )
    cv2.imwrite(
        str(out / "03-new-grid.jpg"),
        bgr(label(new_grid, f"NEW {placement.status} ({placement.source})")),
        [cv2.IMWRITE_JPEG_QUALITY, 90],
    )
    if ho is not None:
        cv2.imwrite(
            str(out / "oracle-grid.jpg"),
            bgr(
                label(
                    grid_overlay(rgb, ho, layout.support, horizon=pq.horizon_of(ho)),
                    "ORACLE (evaluation only)",
                )
            ),
            [cv2.IMWRITE_JPEG_QUALITY, 90],
        )
    lay_img = (rgb * 0.6).astype(np.uint8)
    for lay in ev.layouts:
        col = (60, 255, 60) if lay.group == "SEMANTICS" else (255, 160, 0)
        for s in lay.floor_wall_boundary:
            cv2.line(lay_img, (int(s.x0), int(s.y0)), (int(s.x1), int(s.y1)), col, 3)
        for s in lay.ceiling_wall_boundary:
            cv2.line(lay_img, (int(s.x0), int(s.y0)), (int(s.x1), int(s.y1)), col, 2)
        for s in lay.wall_wall_corners:
            cv2.line(lay_img, (int(s.x0), int(s.y0)), (int(s.x1), int(s.y1)), (255, 255, 255), 1)
    cv2.imwrite(
        str(out / "06-room-layout-overlay.jpg"),
        bgr(label(lay_img, "layout evidence: green=semantic, orange=room-layout")),
        [cv2.IMWRITE_JPEG_QUALITY, 90],
    )
    bound = rgb.copy()
    edge = layout.support & ~(
        cv2.erode(layout.support.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    )
    bound[edge] = (255, 40, 40)
    cv2.imwrite(
        str(out / "07-floor-boundary-overlay.jpg"), bgr(bound), [cv2.IMWRITE_JPEG_QUALITY, 90]
    )
    diff = cv2.addWeighted(
        grid_overlay(rgb, cur_h, layout.support, color_u=(255, 80, 80), color_v=(255, 80, 80)),
        0.5,
        grid_overlay(rgb, new_h, layout.support, color_u=(80, 255, 80), color_v=(80, 255, 80)),
        0.5,
        0,
    )
    cv2.imwrite(
        str(out / "08-difference.jpg"),
        bgr(label(diff, "red=CURRENT green=NEW")),
        [cv2.IMWRITE_JPEG_QUALITY, 90],
    )
    cur_eval = pe.evaluate_current(
        ev,
        list(persp.quad),
        (float(persp.meters[0]), float(persp.meters[1])),
        {"LINE_GEOMETRY", "SEMANTICS"},
    )
    best = pe.best_candidate(ev, pe.VARIANT_GROUPS["FUSION"])
    cv2.imwrite(
        str(out / "09-current-debug.jpg"),
        bgr(debug_overlay(rgb, ev, cur_eval)),
        [cv2.IMWRITE_JPEG_QUALITY, 88],
    )
    cv2.imwrite(
        str(out / "10-new-debug.jpg"),
        bgr(debug_overlay(rgb, ev, best)),
        [cv2.IMWRITE_JPEG_QUALITY, 88],
    )
    (out / "placement.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("scenes", nargs="*")
    ap.add_argument("--layouts", default=None)
    ap.add_argument("--out", default="review/placement-engine-v1/geometry")
    a = ap.parse_args()
    out = ROOT / a.out
    rows = []
    for s in corpus():
        if a.scenes and s["id"] not in a.scenes:
            continue
        r = review_scene(s, out, Path(a.layouts) if a.layouts else None)
        p = r.get("placement", {})
        print(
            s["id"],
            "|",
            r.get("currentMethod"),
            "->",
            p.get("status"),
            p.get("source"),
            p.get("diagnostics", {}).get("decision"),
            "| oracle:",
            json.dumps(r.get("oracle", {}).get("CURRENT")),
            "=>",
            json.dumps(r.get("oracle", {}).get("NEW")),
            flush=True,
        )
        rows.append(r)
    (out / "summary.json").write_text(json.dumps(rows, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    main()

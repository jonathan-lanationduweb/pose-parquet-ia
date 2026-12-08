"""Projective placement quality — is this floor homography VISUALLY plausible on this photo?

Independent from the physical camera gate (geometry-validation.js): a placement can be
projectively right while the pinhole reconstruction is uncertain. Criteria:
  * H finite and invertible, the floor domain entirely in front of the camera (below the horizon);
  * no flip: the floor->image Jacobian keeps one orientation over the visible floor;
  * projectiveScaleGradient: apparent size of a floor cell near / mid / far — no explosion;
  * alignment: structural floor lines (floor/wall junctions) point to one of the two directions;
  * coverage: share of the visible floor where the placement is defined.
Coordinates: pixels. H maps floor metres (u, v, 1) -> image pixels.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from app.services.camera_geometry import Segment

#: V1 thresholds (tuned on the DEV cases only, see docs/placement-engine-v1.md).
MAX_NEAR_FAR_RATIO = 40.0  # linear cell size ratio, nearest vs farthest visible floor
MAX_LOCAL_JUMP = 2.2  # cell size ratio between two samples 5 % of image height apart
MAX_NEAR_CELL_FRACTION = 0.35  # a 10 cm cell wider than 35 % of the image = explosion
MIN_FRONT_COVERAGE = 0.97


def apply(h: np.ndarray, pts: np.ndarray) -> Any:
    p = np.c_[pts, np.ones(len(pts))] @ h.T
    return p[:, :2] / p[:, 2:3]


def floor_samples(floor: np.ndarray, n: int = 600, seed: int = 3) -> Any:
    ys, xs = np.nonzero(floor)
    if len(xs) == 0:
        return np.zeros((0, 2))
    rng = np.random.default_rng(seed)
    idx = rng.choice(len(xs), size=min(n, len(xs)), replace=False)
    return np.c_[xs[idx], ys[idx]].astype(float)


def horizon_of(h: np.ndarray) -> Any:
    """Vanishing line of the floor plane = image of the line at infinity: H^-T (0,0,1)."""
    line = np.linalg.inv(h).T @ np.array([0.0, 0.0, 1.0])
    return line / (math.hypot(line[0], line[1]) or 1.0)


def cell_size(h: np.ndarray, uv: np.ndarray, step: float = 0.1) -> Any:
    """Apparent linear size (px) of a step x step floor cell at floor points uv.

    sqrt(|det J|) x step."""
    out = []
    for u, v in uv:
        p = np.array([[u, v], [u + step, v], [u, v + step]])
        q = apply(h, p)
        a, b = q[1] - q[0], q[2] - q[0]
        out.append(math.sqrt(abs(a[0] * b[1] - a[1] * b[0])))
    return np.array(out)


def direction_error_deg(seg: Segment, vp: np.ndarray) -> float:
    """Angle between a segment and the direction from its midpoint to a (possibly infinite) VP."""
    mx, my = seg.midpoint
    if abs(vp[2]) < 1e-9:
        dx, dy = vp[0], vp[1]
    else:
        dx, dy = vp[0] / vp[2] - mx, vp[1] / vp[2] - my
    sx, sy = seg.x1 - seg.x0, seg.y1 - seg.y0
    n = math.hypot(dx, dy) * math.hypot(sx, sy)
    if n < 1e-9:
        return 90.0
    c = abs(dx * sx + dy * sy) / n
    return math.degrees(math.acos(min(1.0, c)))


def alignment(segments: list[Segment], vps: list[np.ndarray]) -> dict[str, Any]:
    """Length-weighted median angular error of structural floor lines to the nearest direction."""
    if not segments:
        return {"errorDeg": None, "pieces": 0}
    errs = np.array([min(direction_error_deg(s, v) for v in vps) for s in segments])
    w = np.array([s.length for s in segments])
    order = np.argsort(errs)
    cum = np.cumsum(w[order]) / w.sum()
    median = float(errs[order][np.searchsorted(cum, 0.5)])
    share = float(w[errs <= 3.0].sum() / w.sum())
    return {
        "errorDeg": round(median, 2),
        "pieces": len(segments),
        "lengthShareWithin3Deg": round(share, 3),
    }


def check_placement(
    h: np.ndarray,
    floor: np.ndarray,
    *,
    structural: list[Segment] | None = None,
    vps: list[np.ndarray] | None = None,
) -> dict[str, Any]:
    """All projective criteria for one candidate. `floor` = visible floor support (HxW bool)."""
    height, width = floor.shape
    res: dict[str, Any] = {"valid": False, "reasons": []}
    if not np.all(np.isfinite(h)) or abs(np.linalg.det(h)) < 1e-12 or np.linalg.cond(h) > 1e14:
        res["reasons"].append("homography_degenerate")
        return res
    hi = np.linalg.inv(h)
    pts = floor_samples(floor)
    if len(pts) < 20:
        res["reasons"].append("floor_not_visible")
        return res
    hz = horizon_of(h)
    side = pts @ hz[:2] + hz[2]
    # Floor points must be on the camera side of the horizon: the side where the floor ORIGIN
    # projects (in front of the camera by construction), not the side of the majority.
    ref = float(np.sign((h @ np.array([0.0, 0.0, 1.0]))[2]) or 1.0)
    ww = (np.c_[pts, np.ones(len(pts))] @ hi.T)[:, 2]
    front = float(np.mean(np.sign(ww) == ref))
    origin_img = h @ np.array([0.0, 0.0, 1.0])
    floor_side = float(np.sign(hz @ (origin_img / origin_img[2])) or 1.0)
    res["frontCoverage"] = round(front, 4)
    res["floorAboveHorizon"] = round(float(np.mean(np.sign(side) != floor_side)), 4)
    if front < MIN_FRONT_COVERAGE:
        res["reasons"].append("floor_crosses_horizon")
    uv = apply(hi, pts)
    # Orientation: det of the floor->image Jacobian must keep one sign (no flip / fold).
    dets = []
    for u, v in uv[::6]:
        q = apply(h, np.array([[u, v], [u + 0.05, v], [u, v + 0.05]]))
        a, b = q[1] - q[0], q[2] - q[0]
        dets.append(a[0] * b[1] - a[1] * b[0])
    dets_a = np.array(dets)
    res["noFlip"] = bool(np.all(dets_a > 0) or np.all(dets_a < 0))
    if not res["noFlip"]:
        res["reasons"].append("orientation_flip")
    # Projective scale gradient along the image vertical through the floor.
    ys = np.percentile(pts[:, 1], [97, 50, 5])
    rows = {}
    for name, y in zip(("near", "mid", "far"), ys, strict=True):
        band = pts[np.abs(pts[:, 1] - y) < max(4, 0.03 * height)]
        x = float(np.median(band[:, 0])) if len(band) else float(np.median(pts[:, 0]))
        rows[name] = float(cell_size(h, apply(hi, np.array([[x, y]])))[0])
    profile_y = np.linspace(ys[2], ys[0], 21)
    xs = np.full_like(profile_y, float(np.median(pts[:, 0])))
    prof = cell_size(h, apply(hi, np.c_[xs, profile_y]))
    jumps = prof[1:] / np.maximum(prof[:-1], 1e-9)
    local = float(np.max(np.maximum(jumps, 1 / np.maximum(jumps, 1e-9)))) if len(jumps) else 1.0
    step_frac = float((profile_y[1] - profile_y[0]) / height) if len(profile_y) > 1 else 0.05
    local_per5 = local ** (0.05 / max(step_frac, 1e-6))
    near_far = rows["near"] / max(rows["far"], 1e-9)
    monotonic = bool(rows["near"] >= rows["mid"] >= rows["far"])
    res["projectiveScaleGradient"] = {
        "cell10cmPx": {k: round(v, 2) for k, v in rows.items()},
        "nearOverFar": round(near_far, 2),
        "maxJumpPer5PctHeight": round(local_per5, 3),
        "monotonic": monotonic,
        "nearCellImageFraction": round(rows["near"] / width, 4),
    }
    if not monotonic:
        res["reasons"].append("scale_non_monotonic")
    if near_far > MAX_NEAR_FAR_RATIO or local_per5 > MAX_LOCAL_JUMP:
        res["reasons"].append("scale_explosion")
    if rows["near"] > MAX_NEAR_CELL_FRACTION * width:
        res["reasons"].append("foreground_scale_explosion")
    res["horizonLine"] = [round(float(v), 6) for v in hz]
    if structural is not None and vps is not None:
        res["alignment"] = alignment(structural, vps)
    res["valid"] = not res["reasons"]
    return res

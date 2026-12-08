"""Placement Engine V1 — automatic PROJECTIVE floor placement from several evidence sources.

Flag ``PPAI_PLACEMENT_ENGINE_V1`` (OFF by default: the current pipeline is reproduced exactly).

Main artefact: ``FloorPlacement`` (H floor->image, horizon LINE, two floor directions, separate
confidences). A full physical camera is NOT required to render a plane: two reliable floor
directions + a floor anchor + a reference scale give a projectively correct homography. The
physical camera gate keeps existing (front), but its failure becomes PHYSICAL_CAMERA_UNCERTAIN, not
NO_RENDER, when this projective placement is reliable.

Evidence source families (not statistically independent validations):
LINE_GEOMETRY (existing line VPs + segments), SEMANTICS
(floor/wall junctions in the ADE20K labels), ROOM_LAYOUT (optional room-layout model, converted in
room_layout_evidence), CAMERA_PRIOR (focal prior), IMAGE_BOUNDARIES (segments for alignment).
The engine never reads a scene id; oracle references are evaluation only.

Coordinates: pixels. H maps floor metres (u, v, 1) -> image pixels; material scale and pattern
orientation are NOT encoded in H (they stay in the renderer: materialScale, rotation in floor UV).
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from typing import Any, cast

import cv2
import numpy as np

from app.services import placement_quality as pq
from app.services.camera_geometry import Segment, detect_segments, find_vanishing_points
from app.services.room_layout_evidence import RoomLayoutEvidence, normalised_line, semantic_evidence

log = logging.getLogger(__name__)

VERSION = "placement-engine-v1"
CAMERA_HEIGHT_M = 1.5  # assumed, never measured (scale prior only)
CLASSES = (
    "AUTO_HIGH",
    "AUTO_MEDIUM",
    "PROJECTIVE_ONLY",
    "MANUAL_RECOMMENDED",
    "NO_RELIABLE_PLACEMENT",
)
#: Group tolerances for "a segment points to this VP" (degrees).
TOL = {"LINE_GEOMETRY": 1.5, "SEMANTICS": 3.0, "ROOM_LAYOUT": 3.0}
#: A new placement replaces CURRENT only with this score margin (or when CURRENT is invalid).
REPLACE_MARGIN = 0.25
#: Same geometry as CURRENT (keeps the control scenes byte-identical).
SAME_DIRECTION_DEG = 1.0
SAME_HORIZON_FRAC = 0.01
#: Roll policy (tuned on DEV cases only).
MAX_ROLL_VS_VERTICAL_DEG = 1.5
MAX_ROLL_NO_VERTICAL_DEG = 2.0


@dataclass
class FloorPlacement:
    status: str  # one of CLASSES
    source: str  # CURRENT | ROOM_LAYOUT | LINES+LAYOUT | FUSION
    h_floor_to_image: np.ndarray | None
    quad: list[tuple[float, float]] | None  # legacy contract (normalised), reference square
    meters: tuple[float, float] | None
    directions: list[np.ndarray] = field(default_factory=list)  # homogeneous pixel VPs (u, v)
    horizon_line: np.ndarray | None = None  # pixels, a x + b y + c = 0
    focal_px: float | None = None
    focal_source: str = "prior"
    confidences: dict[str, str] = field(default_factory=dict)
    material_scale_prior: dict[str, Any] = field(default_factory=dict)
    floor_polygon: list[tuple[float, float]] = field(default_factory=list)
    diagnostics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, width: int, height: int) -> dict[str, Any]:
        def mat(m: np.ndarray | None) -> list[float] | None:
            return None if m is None else [round(float(v), 9) for v in m.ravel()]

        s = np.diag([1 / width, 1 / height, 1.0])
        h_norm = s @ self.h_floor_to_image if self.h_floor_to_image is not None else None
        hz = self.horizon_line
        return {
            "version": VERSION,
            "status": self.status,
            "source": self.source,
            "coordinates": "H maps floor metres (u,v,1) to NORMALISED image coordinates (x/W, y/H)",
            "H_floor_to_image": mat(h_norm),
            "H_image_to_floor": mat(np.linalg.inv(h_norm)) if h_norm is not None else None,
            "dominantDirectionU": normalised_vp(self.directions[0], width, height)
            if self.directions
            else None,
            "dominantDirectionV": normalised_vp(self.directions[1], width, height)
            if len(self.directions) > 1
            else None,
            "horizonLine": normalised_line(hz, width, height),
            "horizon": horizon_y(hz, width / 2) / height if hz is not None else None,
            "rollDeg": round(roll_deg(hz), 3) if hz is not None else None,
            "focalPx": self.focal_px,
            "focalSource": self.focal_source,
            "orientationConfidence": self.confidences.get("orientation"),
            "perspectiveConfidence": self.confidences.get("perspective"),
            "floorBoundaryConfidence": self.confidences.get("floorBoundary"),
            "scaleConfidence": self.confidences.get("scale"),
            "cameraPhysicalConfidence": self.confidences.get("cameraPhysical"),
            **gate_fields(self.diagnostics.get("safeGate")),
            "materialScalePrior": self.material_scale_prior,
            "floorPolygonImage": [[round(x, 4), round(y, 4)] for x, y in self.floor_polygon],
            "diagnostics": self.diagnostics,
        }


def gate_fields(g: dict[str, Any] | None) -> dict[str, Any]:
    """Safe-gating contract (Placement E2E V1): separated confidences and the selected path."""
    if not g:
        return {}
    keys = (
        "selectedPath",
        "selectedPlacementSource",
        "selectedPlacementConfidence",
        "evidenceFamilyCount",
        "fallbackReason",
        "sceneDomain",
        "projectiveConfidence",
        "architecturalAxisConfidence",
        "orientationSuggestionConfidence",
        "boundaryConfidence",
        "independentEvidenceCount",
        "evidenceContradiction",
        "replacementConfidence",
        "autoDemotedFrom",
        "autoPresentationGate",
    )
    out = {k: g.get(k) for k in keys if k in g}
    if "scaleConfidence" in g:
        out["gateScaleConfidence"] = g["scaleConfidence"]
    return out


# ------------------------------------------------------------------------ geometry


def normalised_vp(v: np.ndarray, w: int, h: int) -> dict[str, float]:
    if abs(v[2]) < 1e-9:
        return {"x": float(v[0] / w), "y": float(v[1] / h), "w": 0.0}
    return {"x": float(v[0] / v[2] / w), "y": float(v[1] / v[2] / h), "w": 1.0}


def horizon_y(line: np.ndarray, x: float) -> float:
    a, b, c = line
    return float(-(a * x + c) / b) if abs(b) > 1e-12 else float("nan")


def roll_deg(line: np.ndarray) -> float:
    a, b, _ = line
    ang = math.degrees(math.atan2(-a, b))
    return (ang + 90) % 180 - 90


def k_matrix(f: float, w: int, h: int) -> np.ndarray:
    return np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1.0]])


def focal_from_pair(v1: np.ndarray, v2: np.ndarray, w: int, h: int) -> float | None:
    if abs(v1[2]) < 1e-9 or abs(v2[2]) < 1e-9:
        return None
    a = v1[:2] / v1[2] - (w / 2, h / 2)
    b = v2[:2] / v2[2] - (w / 2, h / 2)
    prod = -float(a @ b)
    return math.sqrt(prod) if prod > 0 else None


def homography_from_directions(
    v1: np.ndarray,
    v2: np.ndarray,
    f: float,
    w: int,
    h: int,
    anchor: tuple[float, float],
    camera_height: float = CAMERA_HEIGHT_M,
) -> tuple[np.ndarray, dict[str, Any]] | None:
    """H = K [r1 r2 t]: floor metres -> pixels. r1, r2 from the two VPs (symmetrically
    orthogonalised); t puts the floor origin under `anchor` at the assumed camera height."""
    k = k_matrix(f, w, h)
    ki = np.linalg.inv(k)
    r1 = ki @ v1
    r2 = ki @ v2
    r1, r2 = r1 / np.linalg.norm(r1), r2 / np.linalg.norm(r2)
    if r1[2] < 0:  # choose the direction going AWAY from the camera when finite
        r1 = -r1
    if r2[2] < 0:
        r2 = -r2
    shear = float(r1 @ r2)
    if abs(shear) > 0.35:
        return None
    d = (r1 + r2) / np.linalg.norm(r1 + r2)
    a = (r1 - r2) / np.linalg.norm(r1 - r2)
    r1, r2 = (d + a) / math.sqrt(2), (d - a) / math.sqrt(2)
    n = np.cross(r1, r2)
    if n[1] < 0:  # floor normal points down (camera y axis)
        n = -n
        r2 = -r2
    ray = ki @ np.array([anchor[0], anchor[1], 1.0])
    nd = float(n @ ray)
    if nd <= 1e-6:
        return None
    t = ray * camera_height / nd
    hm = k @ np.column_stack([r1, r2, t])
    return hm, {"shear": round(shear, 4), "normal": n.tolist(), "r1": r1, "r2": r2, "t": t}


def reference_quad(
    hm: np.ndarray, info: dict[str, Any], w: int, h: int
) -> tuple[list[tuple[float, float]], float] | None:
    """Largest reference square (4 m .. 0.4 m) around the anchor, fully in front of the camera.
    Same corner order convention as floor_scene.camera_floor_reference (shared by the renderers)."""
    r1, r2, t = info["r1"], info["r2"], info["t"]
    for size in (4.0, 3.0, 2.0, 1.5, 1.0, 0.6, 0.4):
        half = size / 2
        quad, ok = [], True
        for a, b in ((1, 1), (-1, 1), (-1, -1), (1, -1)):
            p_cam = t + half * a * r1 + half * b * r2
            if p_cam[2] <= 0.25:
                ok = False
                break
            px = hm @ np.array([half * a, half * b, 1.0])
            quad.append((float(px[0] / px[2] / w), float(px[1] / px[2] / h)))
        if not ok:
            continue
        poly = np.asarray(quad, np.float32)
        if not cv2.isContourConvex(poly) or abs(cv2.contourArea(poly)) < 1e-4:
            continue
        ordered = conventional_order(quad)
        if ordered is None:
            continue
        return ordered, size
    return None


def conventional_order(quad: list[tuple[float, float]]) -> list[tuple[float, float]] | None:
    """Same square, re-indexed (rotation / mirror of floor UV, same plane) to the shared convention:
    far-left, far-right, near-right, near-left (far corners higher in the image)."""
    for start in range(4):
        for step in (1, -1):
            q = [quad[(start + step * k) % 4] for k in range(4)]
            if q[0][1] < q[3][1] and q[1][1] < q[2][1] and q[0][0] <= q[1][0]:
                return q
    return None


def homography_from_quad(
    quad: list[tuple[float, float]], meters: tuple[float, float], w: int, h: int
) -> np.ndarray:
    """Exact 4-point homography in float64 (unit-square-in-metres -> pixels), like the renderers."""
    src = [(0.0, 0.0), (meters[0], 0.0), (meters[0], meters[1]), (0.0, meters[1])]
    dst = [(x * w, y * h) for x, y in quad]
    a, b = [], []
    for (u, v), (x, y) in zip(src, dst, strict=True):
        a.append([u, v, 1, 0, 0, 0, -u * x, -v * x])
        b.append(x)
        a.append([0, 0, 0, u, v, 1, -u * y, -v * y])
        b.append(y)
    sol = np.linalg.solve(np.array(a, float), np.array(b, float))
    return np.append(sol, 1.0).reshape(3, 3)


def vertical_vp(segments: list[Segment]) -> Any:
    """Least-squares intersection of near-vertical segments (vertical vanishing direction)."""
    vert = [s for s in segments if s.angle_from_vertical_deg < 8 and s.length > 20]
    if len(vert) < 3:
        return None
    lines = np.array([s.line * math.sqrt(s.length) for s in vert])
    _, _, vt = np.linalg.svd(lines)
    v = vt[-1]
    return v / (np.linalg.norm(v) or 1)


def horizon_through(vp: np.ndarray, vz: np.ndarray | None, w: int, h: int) -> np.ndarray:
    """Horizon through a horizontal VP, perpendicular to the vertical direction (roll allowed)."""
    if vz is not None and abs(vz[2]) > 1e-9:
        dx, dy = vz[0] / vz[2] - w / 2, vz[1] / vz[2] - h / 2
    elif vz is not None:
        dx, dy = vz[0], vz[1]
    else:
        dx, dy = 0.0, 1.0
    p = vp if abs(vp[2]) < 1e-9 else vp / vp[2]
    direction = np.array([-dy, dx, 0.0])  # perpendicular to vertical, at infinity
    line = np.cross(p if abs(p[2]) > 1e-9 else np.array([w / 2, h / 2, 1.0]), direction)
    return cast(np.ndarray, line / (math.hypot(line[0], line[1]) or 1.0))


# ------------------------------------------------------------------------ evidence


@dataclass
class Evidence:
    width: int
    height: int
    floor: np.ndarray
    line_vps: list[dict[str, Any]]  # {"vp": homog px, "support": float}
    segments: list[Segment]  # LINE_GEOMETRY / IMAGE_BOUNDARIES
    vertical: np.ndarray | None
    layouts: list[RoomLayoutEvidence]  # SEMANTICS and/or ROOM_LAYOUT
    focal_prior: float
    focal_prior_source: str
    #: VPs of straight lines INSIDE the floor (old boards, tiles, rug edges): lines on the plane.
    floor_vps: list[dict[str, Any]] = field(default_factory=list)


def support(vp: np.ndarray, segs: list[Segment], tol: float, diag: float) -> float:
    total = sum(
        s.length
        for s in segs
        if s.angle_from_vertical_deg > 12 and pq.direction_error_deg(s, vp) <= tol
    )
    return min(1.0, total / (0.5 * diag))


def vp_pool(ev: Evidence, groups: set[str]) -> list[dict[str, Any]]:
    """Horizontal VPs measured by each allowed group (with their own support)."""
    w, h = ev.width, ev.height
    pool: list[dict[str, Any]] = []
    if "LINE_GEOMETRY" in groups:
        pool += [
            {"vp": c["vp"], "support": c["support"], "group": "LINE_GEOMETRY"} for c in ev.line_vps
        ]
        pool += [
            {
                "vp": c["vp"],
                "support": c["support"],
                "group": "LINE_GEOMETRY",
                "kind": "floor-texture",
            }
            for c in ev.floor_vps
        ]
    for lay in ev.layouts:
        if lay.group not in groups:
            continue
        segs = lay.structural_segments()
        if len(segs) >= 3:
            for v in find_vanishing_points(segs, w, h, max_points=3, tol_deg=2.5):
                pool.append(
                    {"vp": np.array([v.x, v.y, 1.0]), "support": v.support, "group": lay.group}
                )
        pool += [
            {"vp": np.asarray(c["vp"], float), "support": float(c["support"]), "group": lay.group}
            for c in lay.horizontal_direction_candidates
        ]
    return [p for p in pool if np.isfinite(p["vp"]).all() and abs(p["vp"][2]) > 1e-12]


def on_horizon(vp: np.ndarray, hz: np.ndarray, w: int, h: int) -> bool:
    p = vp / vp[2]
    d = abs(float(hz @ p))
    r = math.hypot(p[0] - w / 2, p[1] - h / 2)
    return d <= max(0.012 * h, 0.02 * r)


def horizon_support(hz: np.ndarray, pool: list[dict[str, Any]], w: int, h: int) -> dict[str, float]:
    """Per evidence group: measured horizontal VPs lying on this horizon (capped, counted once)."""
    out: dict[str, float] = {}
    for p in pool:
        if on_horizon(p["vp"], hz, w, h):
            q = p["vp"] / p["vp"][2]
            r = math.hypot(q[0] - w / 2, q[1] - h / 2)
            # A distant VP is a precise DIRECTION but an imprecise HEIGHT:
            # it votes less for the horizon.
            out[p["group"]] = out.get(p["group"], 0.0) + p["support"] * min(1.0, w / max(r, 1.0))
    return {g: round(min(1.0, v / 2.0), 3) for g, v in out.items()}


def candidate_vps(ev: Evidence, groups: set[str]) -> list[dict[str, Any]]:
    """Pair seeds: measured VPs + completions (junction x horizon, prior orthogonal)."""
    w, h = ev.width, ev.height
    out = [{"vp": p["vp"], "from": p["group"]} for p in vp_pool(ev, groups)]
    layouts = [lay for lay in ev.layouts if lay.group in groups]
    seeds = list(out)
    for s in seeds:
        hz = horizon_through(s["vp"], ev.vertical, w, h)
        for lay in layouts:
            for seg in lay.floor_wall_boundary:
                if seg.length < 0.06 * w or pq.direction_error_deg(seg, s["vp"]) < 6:
                    continue
                v2 = np.cross(seg.line, hz)
                if abs(v2[2]) > 1e-9 and np.isfinite(v2).all():
                    out.append(
                        {
                            "vp": v2 / v2[2],
                            "from": f"{s['from']}+{lay.group}",
                            "completion": "boundary",
                        }
                    )
        if "CAMERA_PRIOR" in groups and abs(s["vp"][2]) > 1e-9:
            v2 = orthogonal_on(hz, s["vp"], ev.focal_prior, w, h)
            if v2 is not None:
                out.append({"vp": v2, "from": f"{s['from']}+CAMERA_PRIOR", "completion": "prior"})
    for lay in layouts:  # layout-provided horizon x junctions
        if lay.horizon is not None:
            for seg in lay.floor_wall_boundary:
                v = np.cross(seg.line, np.asarray(lay.horizon, float))
                if abs(v[2]) > 1e-9:
                    out.append({"vp": v / v[2], "from": lay.group, "completion": "layout-horizon"})
    return dedupe(out, w, h)


def orthogonal_on(hz: np.ndarray, vp: np.ndarray, f: float, w: int, h: int) -> Any:
    """The direction orthogonal to `vp` (for focal f) on the horizon: v2 with v^T w v2 = 0."""
    k = k_matrix(f, w, h)
    omega = np.linalg.inv(k).T @ np.linalg.inv(k)
    v2 = np.cross(hz, omega @ vp)
    if not np.isfinite(v2).all() or abs(v2[2]) < 1e-12:
        return None
    return v2 / v2[2]


def wall_axes(
    ev: Evidence, hz: np.ndarray, f: float, groups: set[str]
) -> tuple[np.ndarray, np.ndarray] | None:
    """ORIENTATION (not perspective): rotate the floor frame so one axis follows the longest
    floor/wall junctions. Same horizon and focal, so the plane itself does not change."""
    w, h = ev.width, ev.height
    pieces = sorted(
        (s for lay in ev.layouts if lay.group in groups for s in lay.floor_wall_boundary),
        key=lambda s: -s.length,
    )
    for seg in pieces[:3]:
        if seg.length < 0.08 * w:
            continue
        v = np.cross(seg.line, hz)
        if not np.isfinite(v).all() or abs(v[2]) < 1e-12:
            continue
        v = v / v[2]
        v2 = orthogonal_on(hz, v, f, w, h)
        if v2 is not None:
            return v, v2
    return None


def score_geometry(
    ev: Evidence, hm: np.ndarray, groups: set[str], pool: list[dict[str, Any]], physical: bool
) -> dict[str, Any]:
    w, h = ev.width, ev.height
    eff = [hm[:, 0], hm[:, 1]]
    hz = pq.horizon_of(hm)
    structural = [s for lay in ev.layouts if lay.group in groups for s in lay.floor_wall_boundary]
    quality = pq.check_placement(
        hm, ev.floor, structural=structural or None, vps=eff if structural else None
    )
    per_group = horizon_support(hz, pool, w, h)
    align: dict[str, Any] = {}
    for lay in ev.layouts:
        if lay.group in groups and lay.floor_wall_boundary:
            align[lay.group] = pq.alignment(lay.floor_wall_boundary, eff)
    score = sum(per_group.values())
    for a in align.values():
        if a["errorDeg"] is not None:
            score -= 0.1 * max(0.0, min(a["errorDeg"], 20.0) - 2.0)
    if physical and "CAMERA_PRIOR" in groups:
        score += 0.3
    if not quality["valid"]:
        score -= 5
    return {
        "H": hm,
        "quality": quality,
        "perGroup": per_group,
        "alignment": align,
        "score": round(score, 4),
        "directions": eff,
        "horizon": hz,
    }


def score_pair(
    ev: Evidence,
    v1: np.ndarray,
    v2: np.ndarray,
    groups: set[str],
    pool: list[dict[str, Any]] | None = None,
    prior_completion: bool = False,
) -> dict[str, Any] | None:
    w, h = ev.width, ev.height
    hz = np.cross(v1, v2)
    if not np.isfinite(hz).all() or math.hypot(hz[0], hz[1]) < 1e-12:
        return None
    hz = hz / math.hypot(hz[0], hz[1])
    if ev.vertical is not None:  # horizon perpendicular to the measured vertical direction
        vz = ev.vertical
        dx, dy = (
            (vz[0] / vz[2] - w / 2, vz[1] / vz[2] - h / 2) if abs(vz[2]) > 1e-9 else (vz[0], vz[1])
        )
        ang = abs(math.degrees(math.atan2(dx, dy)) + roll_deg(hz))
        if min(ang % 180, 180 - ang % 180) > MAX_ROLL_VS_VERTICAL_DEG:
            return None
    elif (
        abs(roll_deg(hz)) > MAX_ROLL_NO_VERTICAL_DEG
    ):  # no vertical evidence: interior photos are level
        return None
    f_orth = focal_from_pair(v1, v2, w, h)
    # A pair completed WITH the prior focal is orthogonal by construction:
    # not a physical measurement.
    physical = (
        not prior_completion
        and f_orth is not None
        and 0.45 * max(w, h) <= f_orth <= 2.6 * max(w, h)
    )
    f = f_orth if physical and f_orth is not None else ev.focal_prior
    pieces = [s for lay in ev.layouts if lay.group in groups for s in lay.floor_wall_boundary]
    measured = pq.alignment(pieces, [v1, v2]) if pieces else {"errorDeg": None}
    # Orientation from walls only when the measured directions do not already follow them.
    walls = (
        wall_axes(ev, hz, f, groups)
        if measured["errorDeg"] is not None and measured["errorDeg"] > 3
        else None
    )
    axes = walls or (v1, v2)
    built = homography_from_directions(axes[0], axes[1], f, w, h, anchor_point(ev.floor))
    if built is None:
        return None
    hm, info = built
    r = score_geometry(ev, hm, groups, pool if pool is not None else vp_pool(ev, groups), physical)
    r.update(
        {
            "info": info,
            "focal": f,
            "focalOrthogonal": f_orth,
            "physical": physical,
            "orientation": "walls" if walls else "lines",
        }
    )
    return r


def evaluate_current(
    ev: Evidence, quad: list[tuple[float, float]], meters: tuple[float, float], groups: set[str]
) -> dict[str, Any]:
    w, h = ev.width, ev.height
    hm = homography_from_quad(quad, meters, w, h)
    f_orth = focal_from_pair(hm[:, 0], hm[:, 1], w, h)
    physical = f_orth is not None and 0.45 * max(w, h) <= f_orth <= 2.6 * max(w, h)
    r = score_geometry(ev, hm, groups, vp_pool(ev, groups), physical)
    r.update({"focal": f_orth, "physical": physical})
    return r


def dedupe(cands: list[dict[str, Any]], w: int, h: int) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for c in cands:
        v = c["vp"]
        if not np.isfinite(v).all() or abs(v[2]) < 1e-12:
            continue
        x, y = v[0] / v[2], v[1] / v[2]
        if abs(x) > 30 * w or not (-2.5 * h < y < 1.5 * h):
            continue
        if any(
            math.hypot(x - k["vp"][0] / k["vp"][2], y - k["vp"][1] / k["vp"][2]) < 0.01 * w
            for k in kept
        ):
            continue
        kept.append(c)
    return kept[:24]


def anchor_point(floor: np.ndarray) -> tuple[float, float]:
    ys, xs = np.nonzero(floor)
    y = float(np.percentile(ys, 70))
    row = xs[np.abs(ys - y) < max(2, 0.01 * floor.shape[0])]
    return (float(np.median(row)) if len(row) else float(np.median(xs)), y)


def same_geometry(a: dict[str, Any], b: dict[str, Any], floor: np.ndarray) -> bool:
    pts = pq.floor_samples(floor, 80)
    if len(pts) == 0:
        return False
    h = floor.shape[0]
    ya = horizon_y(a["horizon"], floor.shape[1] / 2)
    yb = horizon_y(b["horizon"], floor.shape[1] / 2)
    if not (math.isfinite(ya) and math.isfinite(yb)) or abs(ya - yb) > SAME_HORIZON_FRAC * h:
        return False
    # Same unoriented/permutation-safe metric as the gate; retain the 1 degree threshold.
    from app.services.placement_gate import axis_family_diff

    worst = axis_family_diff(a["directions"], b["directions"], floor)
    return worst <= SAME_DIRECTION_DEG


# --------------------------------------------------------------------------- solver


def gather_evidence(
    image_rgb: np.ndarray,
    floor: np.ndarray,
    labels: np.ndarray | None,
    camera_report: dict[str, Any],
    *,
    layouts: list[RoomLayoutEvidence] | None = None,
    focal_prior: float,
    focal_prior_source: str,
) -> tuple[Evidence, dict[str, float]]:
    h, w = floor.shape
    timings: dict[str, float] = {}
    t = time.perf_counter()
    gray = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)
    segments = detect_segments(gray)
    timings["segments"] = round((time.perf_counter() - t) * 1000, 1)
    line_vps = [
        {"vp": np.array([p["x"] * w, p["y"] * h, 1.0]), "support": float(p.get("support", 0))}
        for p in camera_report.get("vanishingPoints", [])
    ]
    t = time.perf_counter()
    all_layouts = list(layouts or [])
    if labels is not None and not any(lay.group == "SEMANTICS" for lay in all_layouts):
        all_layouts.append(semantic_evidence(labels, floor))
    timings["semanticEvidence"] = round((time.perf_counter() - t) * 1000, 1)
    inner = cv2.erode(floor.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0

    def inside(x: float, y: float) -> bool:
        return bool(inner[int(min(h - 1, max(0, y))), int(min(w - 1, max(0, x)))])

    on_floor = [s for s in segments if inside(s.x0, s.y0) and inside(s.x1, s.y1)]
    floor_vps = [
        {"vp": np.array([v.x, v.y, 1.0]), "support": v.support}
        for v in find_vanishing_points(on_floor, w, h, max_points=4)
    ]
    ev = Evidence(
        w,
        h,
        floor.astype(bool),
        line_vps,
        segments,
        vertical_vp(segments),
        all_layouts,
        focal_prior,
        focal_prior_source,
        floor_vps,
    )
    return ev, timings


VARIANT_GROUPS = {
    "ROOM_LAYOUT": {"ROOM_LAYOUT", "CAMERA_PRIOR"},
    "LINES+LAYOUT": {"LINE_GEOMETRY", "ROOM_LAYOUT", "CAMERA_PRIOR"},
    "FUSION": {"LINE_GEOMETRY", "SEMANTICS", "ROOM_LAYOUT", "CAMERA_PRIOR"},
}


def best_candidate(ev: Evidence, groups: set[str]) -> dict[str, Any] | None:
    cands = candidate_vps(ev, groups)
    pool = vp_pool(ev, groups)
    best = None
    for i in range(len(cands)):
        for j in range(i + 1, len(cands)):
            prior = "prior" in (cands[i].get("completion"), cands[j].get("completion"))
            r = score_pair(ev, cands[i]["vp"], cands[j]["vp"], groups, pool, prior)
            if r is None:
                continue
            r["from"] = [cands[i]["from"], cands[j]["from"]]
            if best is None or r["score"] > best["score"]:
                best = r
    if best is not None:
        best["candidates"] = len(cands)
    return best


def classify(
    r: dict[str, Any],
    groups: set[str],  # noqa: ARG001 - kept for the variant contract
    focal_source: str,
    sem_conf: float,
    conflict: float | None,
) -> dict[str, str]:
    q = r["quality"]
    strong = [g for g, v in r["perGroup"].items() if v >= 0.12]
    align_ok = [a["errorDeg"] for a in r["alignment"].values() if a["errorDeg"] is not None]
    align = min(align_ok) if align_ok else None
    if not q["valid"]:
        persp = "LOW"
    elif len(strong) >= 2 and align is not None and align <= 2.5:
        persp = "HIGH"
    elif strong and (align is None or align <= 5):
        persp = "MEDIUM"
    else:
        persp = "LOW"
    weakest = min((v for v in r["perGroup"].values()), default=0.0)
    orient = (
        "HIGH"
        if weakest >= 0.2
        else "MEDIUM"
        if max(r["perGroup"].values(), default=0) >= 0.12
        else "LOW"
    )
    phys = (
        "HIGH"
        if r.get("physical") and abs(roll_deg(r["horizon"])) < 4
        else "MEDIUM"
        if r.get("physical")
        else "LOW"
    )
    scale = "MEDIUM" if (r.get("physical") or focal_source == "exif") else "LOW"
    boundary = "HIGH" if sem_conf >= 0.5 else "MEDIUM" if sem_conf >= 0.2 else "LOW"
    if conflict is not None and conflict > 0.15:
        boundary = "LOW" if boundary != "HIGH" else "MEDIUM"
    return {
        "perspective": persp,
        "orientation": orient,
        "cameraPhysical": phys,
        "scale": scale,
        "floorBoundary": boundary,
    }


def placement_class(conf: dict[str, str], valid: bool) -> str:
    if not valid:
        return "NO_RELIABLE_PLACEMENT"
    p, c = conf["perspective"], conf["cameraPhysical"]
    if p == "HIGH" and c != "LOW":
        return "AUTO_HIGH"
    if p in ("HIGH", "MEDIUM") and c != "LOW":
        return "AUTO_MEDIUM"
    if p in ("HIGH", "MEDIUM"):
        return "PROJECTIVE_ONLY"
    return "MANUAL_RECOMMENDED"


def boundary_conflict(ev: Evidence) -> float | None:
    """Disagreement between the semantic floor and a room-layout floor (share of pixels)."""
    sem = next(
        (
            lay.floor_mask
            for lay in ev.layouts
            if lay.group == "SEMANTICS" and lay.floor_mask is not None
        ),
        None,
    )
    lay = next(
        (
            lay.floor_mask
            for lay in ev.layouts
            if lay.group == "ROOM_LAYOUT" and lay.floor_mask is not None
        ),
        None,
    )
    if sem is None or lay is None or sem.shape != lay.shape:
        return None
    union = np.logical_or(sem, lay).sum()
    return float(np.logical_xor(sem, lay).sum() / max(1, union))


def solve_floor_placement(
    ev: Evidence,
    current_quad: list[tuple[float, float]],
    current_meters: tuple[float, float],
    *,
    variants: tuple[str, ...] = ("FUSION",),
    force: str | None = None,
    domain: dict[str, Any] | None = None,
    declared_vps: list[np.ndarray] | None = None,
) -> tuple[FloorPlacement, dict[str, Any]]:
    """Choose CURRENT or a new projective placement.

    Returns the placement and all variant reports."""
    w, h = ev.width, ev.height
    t0 = time.perf_counter()
    all_groups = {"LINE_GEOMETRY", "SEMANTICS", "ROOM_LAYOUT", "CAMERA_PRIOR"}
    current = evaluate_current(ev, current_quad, current_meters, all_groups)
    reports: dict[str, Any] = {"CURRENT": summary(current, w, h)}
    results: dict[str, dict[str, Any] | None] = {}
    for name in variants:
        r = best_candidate(ev, VARIANT_GROUPS[name])
        results[name] = r
        reports[name] = summary(r, w, h) if r else {"available": False}
    sem_conf = max((lay.confidence for lay in ev.layouts if lay.group == "SEMANTICS"), default=0.0)
    conflict = boundary_conflict(ev)
    chosen_name, chosen = "CURRENT", current
    scored = {n: r for n, r in results.items() if r is not None}
    best_name: str | None = force or max(scored, key=lambda n: scored[n]["score"], default=None)
    new = scored.get(best_name) if best_name else None
    decision = "keep-current"
    new_class = None
    if new is not None and best_name is not None:
        new_class = placement_class(
            classify(new, VARIANT_GROUPS[best_name], ev.focal_prior_source, sem_conf, conflict),
            new["quality"]["valid"],
        )
    if (
        new is not None
        and new["quality"]["valid"]
        and new_class in ("AUTO_HIGH", "AUTO_MEDIUM", "PROJECTIVE_ONLY")
    ):
        if same_geometry(new, current, ev.floor) and current["quality"]["valid"]:
            decision = "new-confirms-current"
        elif (
            not current["quality"]["valid"]
            or new["score"] >= current["score"] + REPLACE_MARGIN
            or force
        ):
            chosen_name, chosen, decision = str(best_name), new, "replace-current"
    elif new is not None:
        decision = f"keep-current (new hypothesis {new_class or 'invalid'})"
    # Placement E2E V1: safe gating (decision layer). The search above is unchanged; the path
    # decides between CURRENT and NEW from separated confidences and evidence independence.
    safe: dict[str, Any] | None = None
    if domain is not None and not force:
        from app.services.placement_gate import auto_presentation_gate, gate

        new_conf = (
            classify(new, VARIANT_GROUPS[str(best_name)], ev.focal_prior_source, sem_conf, conflict)
            if new is not None
            else None
        )
        same = bool(new is not None and same_geometry(new, current, ev.floor))
        safe = gate(
            new,
            current,
            new_conf=new_conf,
            same=same,
            floor=ev.floor,
            domain=domain,
            declared=declared_vps,
            current_conf=classify(
                current,
                all_groups,
                "vanishing-points" if current.get("physical") else ev.focal_prior_source,
                sem_conf,
                conflict,
            ),
        )
        if safe["selectedPath"] in ("NEW_AUTO", "PROJECTIVE_ONLY") and new is not None:
            chosen_name, chosen, decision = str(best_name), new, "replace-current"
        else:
            chosen_name, chosen = "CURRENT", current
            decision = f"keep-current ({safe['selectedPath']}: {safe['fallbackReason']})"
        # Presentation only (after H selection): may demote an automatic path to a draft.
        # The mode is a declared setting (PPAI_PLACEMENT_MASK_QUALITY_GATE_V1, read from .env too).
        from app.core.config import get_settings

        safe = auto_presentation_gate(safe, get_settings().placement_mask_quality_gate_v1.value)
    groups = VARIANT_GROUPS.get(chosen_name, all_groups)
    focal_src = "vanishing-points" if chosen.get("physical") else ev.focal_prior_source
    conf = classify(chosen, groups, focal_src, sem_conf, conflict)
    status = placement_class(conf, chosen["quality"]["valid"])
    if safe is not None:
        # Renderer class follows the path that chose H; a presentation demotion keeps it intact.
        path = safe.get("autoDemotedFrom") or safe["selectedPath"]
        status = (
            ("AUTO_HIGH" if status == "AUTO_HIGH" else "AUTO_MEDIUM")
            if path == "NEW_AUTO"
            else path
        )
    if chosen_name == "CURRENT":
        quad, meters = current_quad, current_meters
        hm = chosen["H"]
    else:
        ref = reference_quad(chosen["H"], chosen["info"], w, h)
        if ref is None:
            chosen_name, decision, status = "CURRENT", "new-unrepresentable", status
            quad, meters, hm = current_quad, current_meters, current["H"]
            chosen = current
        else:
            quad, size = ref
            meters = (size, size)
            hm = homography_from_quad(quad, meters, w, h)
    cells = chosen["quality"].get("projectiveScaleGradient", {}).get("cell10cmPx", {})
    placement = FloorPlacement(
        status=status,
        source=chosen_name,
        h_floor_to_image=hm,
        quad=quad,
        meters=meters,
        directions=[hm[:, 0], hm[:, 1]],
        horizon_line=pq.horizon_of(hm),
        focal_px=round(float(chosen.get("focal") or ev.focal_prior), 2),
        focal_source=focal_src,
        confidences=conf,
        material_scale_prior={
            "source": "catalogue board size + assumed camera height 1.5 m + focal ("
            + focal_src
            + ")",
            "cell10cmPx": cells,
            "confidence": conf["scale"],
            "userAdjustable": True,
            "note": "soft prior, not a measurement; the user can adjust the board width",
        },
        floor_polygon=floor_polygon(ev.floor),
        diagnostics={
            "decision": decision,
            "chosen": chosen_name,
            "boundaryConflict": conflict,
            "semanticBoundaryConfidence": round(sem_conf, 3),
            "safeGate": safe,
            "variants": reports,
            "solveMs": round((time.perf_counter() - t0) * 1000, 1),
        },
    )
    return placement, reports


def floor_polygon(floor: np.ndarray) -> list[tuple[float, float]]:
    h, w = floor.shape
    cs, _ = cv2.findContours(floor.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        return []
    c = max(cs, key=cv2.contourArea)
    c = cv2.approxPolyDP(c, 0.004 * (w + h), True).reshape(-1, 2)
    return [(float(x / w), float(y / h)) for x, y in c]


def summary(r: dict[str, Any] | None, w: int, h: int) -> dict[str, Any]:
    if r is None:
        return {"available": False}
    hz = r["horizon"]
    return {
        "available": True,
        "score": r["score"],
        "valid": r["quality"]["valid"],
        "reasons": r["quality"]["reasons"],
        "perGroup": r["perGroup"],
        "alignment": r["alignment"],
        "horizonY": round(horizon_y(hz, w / 2) / h, 4),
        "rollDeg": round(roll_deg(hz), 2),
        "directions": [normalised_vp(v, w, h) for v in r["directions"]],
        "focal": r.get("focal"),
        "physical": r.get("physical"),
        "from": r.get("from"),
        "scaleGradient": r["quality"].get("projectiveScaleGradient"),
        "frontCoverage": r["quality"].get("frontCoverage"),
    }


def apply_to_perspective(
    persp: Any,
    image_rgb: np.ndarray,
    support_mask: np.ndarray,
    labels: np.ndarray | None,
    *,
    layouts: list[RoomLayoutEvidence] | None = None,
    focal_prior: float,
    focal_prior_source: str,
) -> Any:
    """PerspectiveEstimate -> same estimate, with the chosen FloorPlacement applied
    (or CURRENT kept).

    The FloorPlacement report always travels in ``persp.camera["floorPlacement"]``; when CURRENT is
    kept, the geometry is byte-identical to the current pipeline."""
    from dataclasses import replace

    try:
        return _apply_to_perspective(
            persp,
            image_rgb,
            support_mask,
            labels,
            layouts=layouts,
            focal_prior=focal_prior,
            focal_prior_source=focal_prior_source,
        )
    except (np.linalg.LinAlgError, FloatingPointError, ZeroDivisionError, ValueError) as exc:
        # T4 guard: a degenerate homography must never surface as a 500 nor as an AUTO render.
        # CURRENT geometry is kept untouched; the decision is MANUAL_RECOMMENDED.
        # Numeric failures of the solver only: programming errors (TypeError, KeyError,
        # IndexError, AttributeError...) still propagate. ValueError is kept because math domain
        # errors (sqrt/acos of a degenerate geometry) raise it; it is ALWAYS logged with its trace
        # so that a real bug hidden behind it stays visible (handoff 03, C3).
        log.warning(
            "placement solver error, CURRENT kept and MANUAL_RECOMMENDED: %s: %s",
            type(exc).__name__,
            exc,
            exc_info=True,
        )
        reason = f"PLACEMENT_SOLVER_ERROR: {type(exc).__name__}: {exc}"[:200]
        # The rendered geometry is CURRENT, with no verified confidence: every level is LOW.
        current_levels = {
            k: "LOW"
            for k in (
                "projectiveConfidence",
                "architecturalAxisConfidence",
                "scaleConfidence",
                "boundaryConfidence",
                "cameraPhysicalConfidence",
                "orientationSuggestionConfidence",
            )
        }
        gate_out = {
            "selectedPath": "MANUAL_RECOMMENDED",
            "selectedPlacementSource": "CURRENT",
            "selectedPlacementConfidence": dict(current_levels),
            **current_levels,
            "fallbackReason": reason,
            "replacementConfidence": "LOW",
        }
        report = {
            "version": VERSION,
            "status": "MANUAL_RECOMMENDED",
            "source": "CURRENT",
            "H_floor_to_image": None,
            "H_image_to_floor": None,
            **gate_fields(gate_out),
            "diagnostics": {"decision": "solver-error", "safeGate": gate_out},
        }
        return replace(persp, camera={**persp.camera, "floorPlacement": report})


def _apply_to_perspective(
    persp: Any,
    image_rgb: np.ndarray,
    support_mask: np.ndarray,
    labels: np.ndarray | None,
    *,
    layouts: Any = None,
    focal_prior: float,
    focal_prior_source: str,
) -> Any:
    from dataclasses import replace

    h, w = support_mask.shape
    t = time.perf_counter()
    ev, timings = gather_evidence(
        image_rgb,
        support_mask,
        labels,
        persp.camera,
        layouts=layouts,
        focal_prior=focal_prior,
        focal_prior_source=focal_prior_source,
    )
    from app.services.placement_gate import scene_domain

    sem = next((lay for lay in ev.layouts if lay.group == "SEMANTICS"), None)
    junction = sum(s.length for s in sem.floor_wall_boundary) if sem else 0.0
    domain = scene_domain(labels, junction, w)
    # Renderer convention: SceneData declares vanishingPoints[selectedPair] (floor_scene.py), and
    # architecturalAlignment checks them only when exactly two are declared.
    vps = persp.camera.get("vanishingPoints") or []
    pair = persp.camera.get("selectedPair")
    chosen = [vps[i] for i in pair if i < len(vps)] if pair is not None else []
    declared = (
        [np.array([v["x"] * w, v["y"] * h, 1.0]) for v in chosen]
        if len(chosen) == 2
        and all(np.isfinite([v.get("x", np.nan), v.get("y", np.nan)]).all() for v in chosen)
        else None
    )
    placement, _ = solve_floor_placement(
        ev, list(persp.quad), tuple(persp.meters), domain=domain, declared_vps=declared
    )
    report = placement.to_dict(w, h)
    report["diagnostics"]["timingsMs"] = {
        **timings,
        "total": round((time.perf_counter() - t) * 1000, 1),
    }
    if placement.source == "CURRENT":
        return replace(persp, camera={**persp.camera, "floorPlacement": report})
    v1, v2 = placement.directions
    points = []
    for v in (v1, v2):
        z = v[2] if abs(v[2]) > 1e-9 else 1e-9
        points.append(
            {
                "x": round(float(v[0] / z / w), 4),
                "y": round(float(v[1] / z / h), 4),
                "support": 3.0,
                "count": 0,
            }
        )
    camera = {
        **persp.camera,
        "vanishingPoints": points,
        "selectedPair": (0, 1),
        "floorPlacement": report,
        "previousVanishingPoints": persp.camera.get("vanishingPoints", []),
    }
    horizon = report["horizon"]
    return replace(
        persp,
        quad=placement.quad,
        meters=placement.meters,
        horizon=float(horizon),
        vanishing=(points[1]["x"], points[1]["y"]),
        focal_px=float(placement.focal_px or persp.focal_px),
        method="placement-engine-v1",
        camera=camera,
        notes=[*persp.notes, f"placement engine v1: {placement.status} ({placement.source})"],
    )

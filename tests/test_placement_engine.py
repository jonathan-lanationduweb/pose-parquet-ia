"""Placement Engine V1 — homography, horizon, quality gates, evidence fusion, fallback, flag."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import numpy as np
import pytest

from app.services import placement_engine as pe
from app.services import placement_quality as pq
from app.services.camera_geometry import Segment
from app.services.room_layout_evidence import RoomLayoutEvidence, parse_ulayout, semantic_evidence

ROOT = Path(__file__).resolve().parents[1]
W, H = 1200, 800


def camera(pitch_deg: float = 18.0, yaw_deg: float = 35.0, roll_deg: float = 0.0, f: float = 900.0):
    """Synthetic pinhole looking at a floor (y down in camera, floor 1.5 m below)."""
    p, y, r = (math.radians(a) for a in (pitch_deg, yaw_deg, roll_deg))
    rx = np.array([[1, 0, 0], [0, math.cos(p), -math.sin(p)], [0, math.sin(p), math.cos(p)]])
    ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
    rz = np.array([[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]])
    rot = rz @ rx @ ry  # world -> camera
    k = pe.k_matrix(f, W, H)
    # world floor axes: x (u) and z (v), floor plane y = +1.5 (camera at origin, y down)
    vu = k @ rot @ np.array([1.0, 0, 0])
    vv = k @ rot @ np.array([0, 0, 1.0])
    return k, rot, vu, vv


def floor_mask_from(k, rot) -> np.ndarray:
    ys, xs = np.mgrid[0:H, 0:W]
    rays = np.linalg.inv(k) @ np.stack([xs.ravel(), ys.ravel(), np.ones(xs.size)])
    world = rot.T @ rays
    down = world[1] > 0.02  # rays going down hit the floor
    return down.reshape(H, W) & (ys > 0.3 * H)


def test_homography_from_directions_matches_true_camera() -> None:
    k, rot, vu, vv = camera()
    f = pe.focal_from_pair(vu, vv, W, H)
    assert f == pytest.approx(900.0, rel=1e-6)
    hm, info = pe.homography_from_directions(vu, vv, f, W, H, (W / 2, 0.85 * H))
    # any floor point maps to an image point on the same ray as the true camera
    hi = np.linalg.inv(hm)
    for x, y in [(300, 700), (900, 650), (600, 500)]:
        uv = hi @ np.array([x, y, 1.0])
        back = hm @ (uv / uv[2])
        assert back[0] / back[2] == pytest.approx(x, abs=1e-6) and back[1] / back[
            2
        ] == pytest.approx(y, abs=1e-6)
    # horizon of H = line through the two VPs = image of the world horizon
    hz = pq.horizon_of(hm)
    for v in (vu, vv):
        assert abs(hz @ (v / v[2])) < 1e-6 * max(abs(v[0] / v[2]), 1)
    assert abs(info["shear"]) < 1e-9


def test_horizon_line_roll_is_kept() -> None:
    k, rot, vu, vv = camera(roll_deg=4.0)
    hm, _ = pe.homography_from_directions(vu, vv, 900.0, W, H, (W / 2, 0.9 * H))
    assert abs(pe.roll_deg(pq.horizon_of(hm))) == pytest.approx(4.0, abs=0.05)


def test_quality_gates_valid_no_flip_and_scale_gradient() -> None:
    k, rot, vu, vv = camera()
    floor = floor_mask_from(k, rot)
    hm, _ = pe.homography_from_directions(vu, vv, 900.0, W, H, (W / 2, 0.85 * H))
    q = pq.check_placement(hm, floor)
    assert q["valid"], q["reasons"]
    assert q["noFlip"] and q["frontCoverage"] == 1.0
    g = q["projectiveScaleGradient"]
    assert g["monotonic"] and 1 < g["nearOverFar"] < pq.MAX_NEAR_FAR_RATIO


def test_projective_failure_floor_above_horizon() -> None:
    k, rot, vu, vv = camera(pitch_deg=12.0)
    hm, _ = pe.homography_from_directions(vu, vv, 900.0, W, H, (W / 2, 0.9 * H))
    floor = np.zeros((H, W), bool)
    floor[0 : int(0.2 * H), :] = True  # "floor" above the horizon: impossible for this H
    q = pq.check_placement(hm, floor)
    assert not q["valid"] and "floor_crosses_horizon" in q["reasons"]


def test_scale_explosion_detected() -> None:
    # horizon almost touching the top of the floor -> cells explode from far to near
    k, rot, vu, vv = camera(pitch_deg=3.0)
    hm, _ = pe.homography_from_directions(vu, vv, 900.0, W, H, (W / 2, 0.95 * H))
    hz = pq.horizon_of(hm)
    y_h = pe.horizon_y(hz, W / 2)
    floor = np.zeros((H, W), bool)
    floor[int(y_h + 2) :, :] = True
    q = pq.check_placement(hm, floor)
    assert "scale_explosion" in q["reasons"]


def test_ulayout_parser_and_invalid_payload() -> None:
    xs = np.arange(0, W, 4)
    payload = {
        "model": "ulayout-test",
        "floorBoundary": [[float(x), 400 + 0.2 * x] for x in xs],
        "ceilingBoundary": None,
        "corners": [600.0],
        "horizon": [0.0, 1.0, -300.0],
        "confidence": 0.8,
    }
    ev = parse_ulayout(payload, W, H)
    assert ev.group == "ROOM_LAYOUT" and ev.floor_wall_boundary and ev.horizon == (0.0, 1.0, -300.0)
    s = ev.floor_wall_boundary[0]
    assert math.degrees(math.atan2(s.y1 - s.y0, s.x1 - s.x0)) == pytest.approx(
        math.degrees(math.atan(0.2)), abs=1.0
    )
    rep = ev.to_report()
    assert rep["horizon"] is not None and "model" not in rep  # model format not propagated
    with pytest.raises(ValueError):
        parse_ulayout({"boundary": []}, W, H)


def test_semantic_evidence_reads_floor_wall_junction() -> None:
    labels = np.full((H, W), 0, np.int32)  # wall
    labels[500:, :] = 3  # floor below y=500
    ev = semantic_evidence(labels, labels == 3)
    assert ev.group == "SEMANTICS" and ev.floor_wall_boundary
    s = ev.floor_wall_boundary[0]
    assert abs(s.y0 - 500) < 3 and abs(s.y1 - 500) < 3 and s.length > 0.5 * W


def evidence_for(vu, vv, k, rot, *, only_one_vp: bool = False) -> pe.Evidence:
    floor = floor_mask_from(k, rot)
    pts = [vu] if only_one_vp else [vu, vv]
    line_vps = [{"vp": v / v[2], "support": 2.0} for v in pts]
    # floor/wall junctions: one line toward each direction, through floor points
    pieces = []
    for v, base in ((vu, (200.0, 700.0)), (vv, (1000.0, 650.0))):
        q = v / v[2]
        d = np.array([q[0] - base[0], q[1] - base[1]])
        d /= np.linalg.norm(d)
        pieces.append(Segment(base[0], base[1], base[0] + 300 * d[0], base[1] + 300 * d[1]))
    lay = RoomLayoutEvidence(
        source="test",
        group="SEMANTICS",
        width=W,
        height=H,
        floor_wall_boundary=pieces,
        confidence=0.6,
    )
    return pe.Evidence(W, H, floor, line_vps, [], None, [lay], 0.7 * W, "prior")


def test_fusion_recovers_true_horizon_and_directions() -> None:
    k, rot, vu, vv = camera()
    ev = evidence_for(vu, vv, k, rot)
    best = pe.best_candidate(ev, pe.VARIANT_GROUPS["FUSION"])
    assert best is not None and best["quality"]["valid"]
    true_hz = np.cross(vu, vv)
    true_hz /= math.hypot(true_hz[0], true_hz[1])
    assert abs(pe.horizon_y(best["horizon"], W / 2) - pe.horizon_y(true_hz, W / 2)) < 0.005 * H
    assert best["physical"] and best["focal"] == pytest.approx(900.0, rel=0.01)


def test_single_vp_completed_by_floor_wall_junction() -> None:
    k, rot, vu, vv = camera()
    ev = evidence_for(vu, vv, k, rot, only_one_vp=True)
    best = pe.best_candidate(ev, pe.VARIANT_GROUPS["FUSION"])
    assert best is not None
    true_hz = np.cross(vu, vv)
    true_hz /= math.hypot(true_hz[0], true_hz[1])
    assert abs(pe.horizon_y(best["horizon"], W / 2) - pe.horizon_y(true_hz, W / 2)) < 0.01 * H


def test_fallback_keeps_current_without_evidence() -> None:
    k, rot, vu, vv = camera()
    floor = floor_mask_from(k, rot)
    hm, info = pe.homography_from_directions(vu, vv, 900.0, W, H, (W / 2, 0.85 * H))
    quad, size = pe.reference_quad(hm, info, W, H)
    ev = pe.Evidence(W, H, floor, [], [], None, [], 0.7 * W, "prior")
    placement, reports = pe.solve_floor_placement(ev, quad, (size, size))
    assert placement.source == "CURRENT" and placement.quad == quad
    assert reports["FUSION"] == {"available": False}


def test_reference_quad_follows_shared_convention() -> None:
    for yaw in (-50.0, -10.0, 25.0, 70.0):
        k, rot, vu, vv = camera(yaw_deg=yaw)
        hm, info = pe.homography_from_directions(vu, vv, 900.0, W, H, (W / 2, 0.85 * H))
        quad, size = pe.reference_quad(hm, info, W, H)
        assert quad[0][1] < quad[3][1] and quad[1][1] < quad[2][1] and quad[0][0] <= quad[1][0]
        h2 = pe.homography_from_quad(quad, (size, size), W, H)
        assert np.allclose(pq.horizon_of(h2), pq.horizon_of(hm), atol=1e-6) or np.allclose(
            pq.horizon_of(h2), -pq.horizon_of(hm), atol=1e-6
        )


def test_floor_placement_contract_is_model_free() -> None:
    k, rot, vu, vv = camera()
    ev = evidence_for(vu, vv, k, rot)
    hm, info = pe.homography_from_directions(vu, vv, 900.0, W, H, (W / 2, 0.85 * H))
    quad, size = pe.reference_quad(hm, info, W, H)
    placement, _ = pe.solve_floor_placement(ev, quad, (size, size))
    d = placement.to_dict(W, H)
    for key in (
        "H_floor_to_image",
        "H_image_to_floor",
        "horizonLine",
        "dominantDirectionU",
        "dominantDirectionV",
        "perspectiveConfidence",
        "scaleConfidence",
        "floorBoundaryConfidence",
        "cameraPhysicalConfidence",
        "materialScalePrior",
        "status",
        "source",
    ):
        assert key in d
    hf = np.array(d["H_floor_to_image"]).reshape(3, 3)
    hi = np.array(d["H_image_to_floor"]).reshape(3, 3)
    assert np.allclose(hf @ hi / (hf @ hi)[2, 2], np.eye(3), atol=1e-6)
    assert "ulayout" not in json.dumps(d).lower()


def test_no_scene_id_in_algorithmic_code() -> None:
    ids = [
        s["id"]
        for s in json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    ]
    files = [
        "app/services/placement_engine.py",
        "app/services/placement_quality.py",
        "app/services/room_layout_evidence.py",
        "web/scene/floor-projection.js",
        "web/scene/geometry.js",
    ]
    for f in files:
        text = (ROOT / f).read_text(encoding="utf-8")
        for sid in ids:
            assert not re.search(rf"\b{re.escape(sid)}\b", text), f"{sid} found in {f}"


def test_flag_off_by_default() -> None:
    from app.core.config import Settings

    assert Settings().placement_engine_v1 is False

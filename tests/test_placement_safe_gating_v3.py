"""Regression cases written before the Placement Safe Gating V3 fixes."""

import math

import numpy as np
import pytest

from app.services.placement_gate import axis_family_diff, gate

FLOOR = np.zeros((20, 20), bool)
FLOOR[10:] = True


def candidate(score=1.0):
    return {
        "quality": {"valid": True},
        "score": score,
        "directions": [np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0])],
        "perGroup": {"LINE_GEOMETRY": 1.0},
        "physical": True,
        "from": ["LINE_GEOMETRY", "LINE_GEOMETRY"],
        "alignment": {},
    }


def call(new=None, current=None, same=False, domain="INTERIOR", **kw):
    return gate(
        new,
        current or candidate(-0.777),
        new_conf={"floorBoundary": "HIGH", "cameraPhysical": "HIGH"} if new else None,
        same=same,
        floor=FLOOR,
        domain={"domain": domain},
        **kw,
    )


def test_noncredible_current_without_new_is_not_auto():
    assert call()["selectedPath"] == "MANUAL_RECOMMENDED"


def test_same_new_does_not_make_noncredible_current_auto():
    assert call(candidate(), same=True)["selectedPath"] != "CURRENT_AUTO"


@pytest.mark.parametrize("score", [-0.777, 1.0])
def test_exterior_precedes_no_new_return(score):
    assert call(current=candidate(score), domain="EXTERIOR")["selectedPath"] == "UNSUPPORTED"


def test_unknown_can_still_use_projective():
    assert call(candidate(), domain="UNKNOWN")["selectedPath"] == "PROJECTIVE_ONLY"


def directions(angles):
    return [np.array([math.cos(math.radians(a)), math.sin(math.radians(a)), 0.0]) for a in angles]


@pytest.mark.parametrize(
    "a,b,expected",
    [
        ([1, 91], [179, 89], 2),
        ([0, 90], [179, 89], 1),
        ([2, 92], [178, 88], 4),
        ([89, 179], [91, 1], 2),
        ([1, 91], [181, 271], 0),
        ([1, 91], [91, 1], 0),
    ],
)
def test_unoriented_axis_family_matching(a, b, expected):
    assert axis_family_diff(directions(a), directions(b), FLOOR) == pytest.approx(expected)


def test_current_confidences_belong_to_current_not_new():
    conf = {
        "perspective": "MEDIUM",
        "orientation": "LOW",
        "scale": "LOW",
        "floorBoundary": "MEDIUM",
        "cameraPhysical": "LOW",
    }
    g = call(candidate(), current=candidate(1.0), same=True, current_conf=conf)
    assert g["selectedPlacementSource"] == "CURRENT"
    assert g["selectedPlacementConfidence"]["scaleConfidence"] == "LOW"
    assert g["scaleConfidence"] == "LOW"
    assert g["alternativePlacementConfidence"]["scaleConfidence"] == "MEDIUM"


def test_projective_confidences_belong_to_projective():
    g = call(candidate())
    assert g["selectedPlacementSource"] == "PROJECTIVE"
    assert g["selectedPlacementConfidence"]["scaleConfidence"] == g["scaleConfidence"] == "MEDIUM"


def test_missing_current_confidences_are_not_copied():
    g = call(candidate(), current=candidate(1.0), same=True)
    assert g["selectedPlacementConfidence"]["scaleConfidence"] in (
        "LOW",
        "UNKNOWN",
        "NOT_EVALUATED",
    )


def test_v3_review_current_auto_is_credible_and_exterior_unsupported():
    import json
    from pathlib import Path

    matrix_path = (
        Path(__file__).resolve().parents[1] / "review/placement-safe-gating-v3/matrix.json"
    )
    if not matrix_path.exists():
        pytest.skip("V3 review not generated")
    rows = json.loads(matrix_path.read_text(encoding="utf8"))["scenes"]
    assert len(rows) == 25
    for row in rows.values():
        if row["selectedPath"] == "CURRENT_AUTO":
            assert row["currentCredible"]
        if row.get("sceneDomain") == "EXTERIOR":
            assert row["selectedPath"] == "UNSUPPORTED"
    for sid in ("premibel-chambre", "salle-a-manger-meublee"):
        assert rows[sid]["selectedPlacementSource"] == "PROJECTIVE"
    assert rows["couloir"]["selectedPath"] == "MANUAL_RECOMMENDED"

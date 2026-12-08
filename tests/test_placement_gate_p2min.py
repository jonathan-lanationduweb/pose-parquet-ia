"""P2-min + T4 guards (agent A, wave 3). Written against DEV-derived rules only."""

import math

import numpy as np
import pytest

from app.services import placement_engine as pe
from app.services.placement_gate import axis_family_diff, gate

FLOOR = np.zeros((40, 40), bool)
FLOOR[20:] = True


def dirs(angles):
    return [np.array([math.cos(math.radians(a)), math.sin(math.radians(a)), 0.0]) for a in angles]


def cand(score=1.0, angles=(0, 90), share=None, pieces=0):
    return {
        "quality": {"valid": True},
        "score": score,
        "directions": dirs(angles),
        "perGroup": {"LINE_GEOMETRY": 1.0, "SEMANTICS": 0.5},
        "physical": True,
        "from": ["LINE_GEOMETRY", "LINE_GEOMETRY"],
        "alignment": {"SEMANTICS": {"lengthShareWithin3Deg": share, "pieces": pieces}},
    }


def run(new, current, declared=None, floor=FLOOR, same=False):
    return gate(
        new,
        current,
        new_conf={"floorBoundary": "HIGH", "cameraPhysical": "HIGH"} if new else None,
        same=same,
        floor=floor,
        domain={"domain": "INTERIOR"},
        declared=declared,
    )


def test_p2min_no_declared_pair_and_contradiction_is_manual():
    out = run(cand(1.0, (40, 130)), cand(1.0, (0, 90)), declared=None)
    assert out["evidenceContradiction"] >= 0.3
    assert out["selectedPath"] == "MANUAL_RECOMMENDED"
    assert out["selectedPlacementSource"] == "CURRENT"
    assert out["currentDeclaredVanishingPair"] is False


def test_declared_pair_no_longer_exempts_current():
    # Gate 03 V2 (premibel-piano / V3-08): a declared pair does not make CURRENT reliable; two
    # measured hypotheses that disagree, with no junction arbiter, are not presented as AUTO.
    out = run(cand(1.0, (40, 130)), cand(1.0, (0, 90)), declared=dirs((0, 90)))
    assert out["evidenceContradiction"] >= 0.3
    assert out["selectedPath"] == "MANUAL_RECOMMENDED"


def test_prior_derived_new_axis_does_not_contradict_current():
    # chambre-parisienne / bureau-meuble pattern: NEW second axis built from the focal PRIOR.
    new = cand(1.0, (40, 130))
    new["from"] = ["LINE_GEOMETRY", "LINE_GEOMETRY+CAMERA_PRIOR"]
    for declared in (None, dirs((0, 90))):
        out = run(new, cand(1.0, (0, 90)), declared=declared)
        assert out["evidenceContradiction"] >= 0.3
        assert out["newComparableToCurrent"] is False
        assert out["selectedPath"] == "CURRENT_AUTO"


def test_junction_confirming_current_arbitrates_measured_disagreement():
    # entree-cadree / V3-01 / V3-03 / salon pattern: junctions follow CURRENT.
    out = run(cand(1.0, (40, 130), share=0.95, pieces=3), cand(1.0, (0, 90), share=1.0, pieces=3))
    assert out["currentConfirmedByJunction"] is True
    assert out["selectedPath"] == "CURRENT_AUTO"


def test_p2min_small_contradiction_without_pair_stays_auto():
    # 5 deg < 8 deg axis threshold, no junction disagreement: contradiction 0
    out = run(cand(1.0, (5, 95)), cand(1.0, (0, 90)), declared=None)
    assert out["evidenceContradiction"] < 0.3
    assert out["selectedPath"] == "CURRENT_AUTO"


def test_junction_share_confirms_but_never_contradicts_alone():
    # A low junction share alone is not evidence against CURRENT (doorways, glazing, furniture
    # are caught too: chambre-parisienne / sejour / couloir-enfilade on the product path).
    out = run(cand(1.0, (2, 92), share=0.70, pieces=3), cand(1.0, (0, 90), share=0.30, pieces=6))
    assert out["contradictionAgainstCurrent"] == 0.0
    assert out["selectedPath"] == "CURRENT_AUTO"
    # ...but an unconfirmed CURRENT still yields to a comparable measured disagreement
    out = run(cand(1.0, (40, 130), share=0.95, pieces=3), cand(1.0, (0, 90), share=0.30, pieces=6))
    assert out["selectedPath"] == "MANUAL_RECOMMENDED"
    # same NEW disagreement, but the junction follows CURRENT: evidence against NEW only
    out = run(cand(1.0, (2, 92), share=0.70, pieces=3), cand(1.0, (0, 90), share=0.95, pieces=3))
    assert out["selectedPath"] == "CURRENT_AUTO"


@pytest.mark.parametrize("bad", [np.nan, np.inf])
@pytest.mark.parametrize("cur_score", [-0.5, 1.0])
def test_t4_nonfinite_new_vp_is_never_silent_nor_new_auto(bad, cur_score):
    new = cand(1.0)
    new["directions"] = [np.array([bad, 1.0, 1.0]), np.array([1.0, 0.0, 0.0])]
    out = run(new, cand(cur_score), declared=None)
    assert out["evidenceContradiction"] == 1.0
    assert out["selectedPath"] not in ("NEW_AUTO", "PROJECTIVE_ONLY")
    assert out["selectedPath"] != "CURRENT_AUTO" or out["currentDeclaredVanishingPair"]


@pytest.mark.parametrize("cur_score", [-0.5, 1.0])
def test_t4_empty_floor_is_max_contradiction_and_not_auto(cur_score):
    empty = np.zeros((40, 40), bool)
    out = run(cand(1.0), cand(cur_score), declared=dirs((0, 90)), floor=empty)
    assert out["evidenceContradiction"] == 1.0
    assert out["currentCredible"] is False
    assert out["selectedPath"] == "MANUAL_RECOMMENDED"


def test_t4_empty_floor_without_new_is_not_auto():
    empty = np.zeros((40, 40), bool)
    assert run(None, cand(1.0), floor=empty)["selectedPath"] == "MANUAL_RECOMMENDED"


def test_t4_axis_family_diff_nonfinite_and_empty():
    assert axis_family_diff(dirs((0, 90)), [np.array([np.nan, 0, 1.0])] * 2, FLOOR) == math.inf
    assert axis_family_diff(dirs((0, 90)), dirs((0, 90)), np.zeros((5, 5), bool)) == math.inf
    assert axis_family_diff(dirs((0, 90)), dirs((0, 90)), FLOOR) == pytest.approx(0.0)


def test_t4_degenerate_h_is_caught_and_manual(monkeypatch):
    def boom(*a, **k):
        raise np.linalg.LinAlgError("Singular matrix")

    monkeypatch.setattr(pe, "gather_evidence", boom)

    from dataclasses import dataclass, field

    @dataclass
    class Persp:
        camera: dict = field(default_factory=dict)

    out = pe.apply_to_perspective(
        Persp(camera={"x": 1}),
        np.zeros((8, 8, 3), np.uint8),
        np.ones((8, 8), bool),
        None,
        focal_prior=10.0,
        focal_prior_source="prior",
    )
    fp = out.camera["floorPlacement"]
    assert fp["selectedPath"] == "MANUAL_RECOMMENDED"
    assert fp["H_floor_to_image"] is None
    assert "LinAlgError" in fp["fallbackReason"]
    assert out.camera["x"] == 1

"""Gate 03 (handoff claude-code-03): C1 setting, C3 logging scope, C9 no mutation, confidence ownership.

P2-min, T4 and /health are covered by test_placement_gate_p2min.py / test_health_placement_engine.py.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

import numpy as np
import pytest
from pydantic import ValidationError

from app.core.config import AutoPresentationMode, Settings, get_settings
from app.services import placement_engine as pe
from app.services.placement_gate import auto_presentation_gate, gate

FLOOR = np.zeros((40, 40), bool)
FLOOR[20:] = True
LEVELS = (
    "projectiveConfidence",
    "architecturalAxisConfidence",
    "scaleConfidence",
    "boundaryConfidence",
    "cameraPhysicalConfidence",
    "orientationSuggestionConfidence",
)


def dirs(angles):
    return [np.array([math.cos(math.radians(a)), math.sin(math.radians(a)), 0.0]) for a in angles]


def cand(score=1.0, angles=(0, 90), share=None, pieces=0, physical=True):
    return {
        "quality": {"valid": True},
        "score": score,
        "directions": dirs(angles),
        "perGroup": {"LINE_GEOMETRY": 1.0, "SEMANTICS": 0.5},
        "physical": physical,
        "from": ["LINE_GEOMETRY", "LINE_GEOMETRY"],
        "alignment": {"SEMANTICS": {"lengthShareWithin3Deg": share, "pieces": pieces}},
    }


CUR_CONF = {"perspective": "MEDIUM", "scale": "LOW", "floorBoundary": "MEDIUM", "cameraPhysical": "LOW"}


def run(new, current, declared=None, domain="INTERIOR", same=False, floor=FLOOR):
    return gate(
        new,
        current,
        new_conf={"floorBoundary": "HIGH", "cameraPhysical": "HIGH"} if new else None,
        same=same,
        floor=floor,
        domain={"domain": domain},
        declared=declared,
        current_conf=CUR_CONF,
    )


# --------------------------------------------------------------------------- C1: declared setting


def test_c1_default_is_off():
    assert Settings().placement_mask_quality_gate_v1 is AutoPresentationMode.OFF


@pytest.mark.parametrize("value", ["0", "1", "strict"])
def test_c1_env_values_are_read(monkeypatch, value):
    monkeypatch.setenv("PPAI_PLACEMENT_MASK_QUALITY_GATE_V1", value)
    assert Settings().placement_mask_quality_gate_v1.value == value


@pytest.mark.parametrize("value", ["yes", "2", "on", "STRICTLY", ""])
def test_c1_invalid_value_is_a_configuration_error(monkeypatch, value):
    monkeypatch.setenv("PPAI_PLACEMENT_MASK_QUALITY_GATE_V1", value)
    with pytest.raises(ValidationError):
        Settings()


def test_c1_value_read_from_dotenv_file(tmp_path, monkeypatch):
    monkeypatch.delenv("PPAI_PLACEMENT_MASK_QUALITY_GATE_V1", raising=False)
    env = tmp_path / ".env"
    env.write_text("PPAI_PLACEMENT_MASK_QUALITY_GATE_V1=strict\n", encoding="utf-8")
    assert Settings(_env_file=env).placement_mask_quality_gate_v1 is AutoPresentationMode.STRICT


# --------------------------------------------------------------------------- C9: no mutation


@pytest.mark.parametrize("mode", ["1", "strict"])
@pytest.mark.parametrize("path", ["PROJECTIVE_ONLY", "CURRENT_AUTO", "NEW_AUTO"])
def test_c9_input_is_never_mutated(mode, path):
    safe = {"selectedPath": path, "boundaryConfidence": "LOW", "fallbackReason": "x", "selectedPlacementSource": "CURRENT"}
    before = dict(safe)
    out = auto_presentation_gate(safe, mode)
    assert safe == before
    assert out is not safe


def test_c9_demotion_keeps_rendered_source_and_confidence():
    conf = {k: "MEDIUM" for k in LEVELS}
    safe = {"selectedPath": "PROJECTIVE_ONLY", "selectedPlacementSource": "PROJECTIVE", "selectedPlacementConfidence": conf}
    out = auto_presentation_gate(safe, "1")
    assert out["selectedPath"] == "MANUAL_RECOMMENDED"
    assert out["autoDemotedFrom"] == "PROJECTIVE_ONLY"
    # The H rendered is still the projective one: source and confidences describe it.
    assert out["selectedPlacementSource"] == "PROJECTIVE"
    assert out["selectedPlacementConfidence"] == conf


# --------------------------------------------------------------------------- confidence ownership


CASES = {
    "current credible, NEW absent": dict(new=None, current=cand(1.0)),
    "current not credible, NEW absent": dict(new=None, current=cand(0.5)),
    "current credible, NEW contradicts, no pair (P2-min)": dict(new=cand(1.0, (40, 130)), current=cand(1.0)),
    "current credible, NEW contradicts, declared pair": dict(new=cand(1.0, (40, 130)), current=cand(1.0), declared=dirs((0, 90))),
    "NEW strong, current not credible": dict(new=cand(1.0, share=0.95, pieces=3), current=cand(0.5)),
    "NEW weak scale, current not credible": dict(new=cand(1.0, physical=False), current=cand(0.5)),
    "exterior": dict(new=cand(1.0, share=0.95, pieces=3), current=cand(1.0), domain="EXTERIOR"),
    "unknown domain": dict(new=cand(1.0, share=0.95, pieces=3), current=cand(0.5), domain="UNKNOWN"),
    "same geometry": dict(new=cand(1.0), current=cand(1.0), same=True),
}


@pytest.mark.parametrize("name", list(CASES))
def test_selected_confidence_belongs_to_the_rendered_source(name):
    out = run(**CASES[name])
    path, source = out["selectedPath"], out["selectedPlacementSource"]
    projective = path in ("NEW_AUTO", "PROJECTIVE_ONLY")
    assert source == ("PROJECTIVE" if projective else "CURRENT")
    sel = out["selectedPlacementConfidence"]
    # Top-level product levels == selected levels (never the alternative's).
    assert {k: out[k] for k in LEVELS} == sel
    if not projective:
        # Legacy CURRENT never inherits NEW's architectural evidence.
        assert sel["architecturalAxisConfidence"] == "LOW"
        assert sel["boundaryConfidence"] == CUR_CONF["floorBoundary"]


def test_exterior_never_automatic_even_with_strong_new():
    out = run(**CASES["exterior"])
    assert out["selectedPath"] == "UNSUPPORTED"
    assert out["selectedPlacementSource"] == "CURRENT"


def test_expected_paths_table():
    expected = {
        "current credible, NEW absent": "CURRENT_AUTO",
        "current not credible, NEW absent": "MANUAL_RECOMMENDED",
        "current credible, NEW contradicts, no pair (P2-min)": "MANUAL_RECOMMENDED",
        # Gate 03 V2: a declared pair no longer exempts CURRENT from measured contradiction.
        "current credible, NEW contradicts, declared pair": "MANUAL_RECOMMENDED",
        "NEW strong, current not credible": "NEW_AUTO",
        "NEW weak scale, current not credible": "PROJECTIVE_ONLY",
        "exterior": "UNSUPPORTED",
        "same geometry": "CURRENT_AUTO",
    }
    got = {k: run(**CASES[k])["selectedPath"] for k in expected}
    assert got == expected
    assert run(**CASES["unknown domain"])["selectedPath"] != "NEW_AUTO"


def test_rejected_new_plane_is_noise_not_a_contradiction():
    # couloir-enfilade (live DEV capture): NEW without any measured family (projective LOW) whose
    # axes differ 42 deg from CURRENT. The gate already refuses that plane; it cannot demote CURRENT.
    weak = cand(0.02, (40, 130))
    weak["perGroup"] = {"LINE_GEOMETRY": 0.05}
    out = run(weak, cand(1.0))
    assert out["evidenceContradiction"] >= 0.3
    assert out["projectiveConfidence"] == "MEDIUM"  # selected = CURRENT levels, not NEW's LOW
    assert out["selectedPath"] == "CURRENT_AUTO"
    # same rejected NEW but unmeasurable (non-finite) still blocks AUTO (T4)
    weak["directions"] = [np.array([np.nan, 1.0, 0.0]), np.array([1.0, 0.0, 0.0])]
    assert run(weak, cand(1.0))["selectedPath"] == "MANUAL_RECOMMENDED"


def test_gate_is_deterministic():
    a = run(**CASES["current credible, NEW contradicts, no pair (P2-min)"])
    b = run(**CASES["current credible, NEW contradicts, no pair (P2-min)"])
    assert repr(a) == repr(b)


# --------------------------------------------------------------------------- C3: T4 scope + logging


@dataclass
class Persp:
    camera: dict = field(default_factory=dict)


def apply(monkeypatch, exc):
    def boom(*a, **k):
        raise exc

    monkeypatch.setattr(pe, "gather_evidence", boom)
    return pe.apply_to_perspective(
        Persp(camera={"x": 1}),
        np.zeros((8, 8, 3), np.uint8),
        np.ones((8, 8), bool),
        None,
        focal_prior=10.0,
        focal_prior_source="prior",
    )


@pytest.mark.parametrize(
    "exc",
    [np.linalg.LinAlgError("Singular matrix"), ValueError("math domain error"), ZeroDivisionError("x"), FloatingPointError("x")],
)
def test_c3_numeric_solver_errors_are_logged_and_manual_with_low_confidence(monkeypatch, caplog, exc):
    with caplog.at_level(logging.WARNING, logger=pe.__name__):
        out = apply(monkeypatch, exc)
    fp = out.camera["floorPlacement"]
    assert fp["selectedPath"] == "MANUAL_RECOMMENDED"
    assert fp["selectedPlacementSource"] == "CURRENT"
    assert fp["selectedPlacementConfidence"] == {k: "LOW" for k in LEVELS}
    assert all(fp[k] == "LOW" for k in ("projectiveConfidence", "architecturalAxisConfidence", "boundaryConfidence"))
    records = [r for r in caplog.records if "placement solver error" in r.getMessage()]
    assert records and records[0].exc_info is not None  # the trace is kept (C3)


@pytest.mark.parametrize("exc", [TypeError("bug"), KeyError("bug"), IndexError("bug"), AttributeError("bug")])
def test_c3_programming_errors_are_not_swallowed(monkeypatch, exc):
    with pytest.raises(type(exc)):
        apply(monkeypatch, exc)


def test_engine_reads_presentation_mode_from_settings_not_environ(monkeypatch):
    import inspect

    src = inspect.getsource(pe)
    assert "os.environ" not in src and "getenv" not in src  # C1: no raw environment read in the engine
    assert "get_settings().placement_mask_quality_gate_v1" in src
    monkeypatch.setenv("PPAI_PLACEMENT_MASK_QUALITY_GATE_V1", "strict")
    get_settings.cache_clear()
    try:
        assert get_settings().placement_mask_quality_gate_v1 is AutoPresentationMode.STRICT
    finally:
        get_settings.cache_clear()

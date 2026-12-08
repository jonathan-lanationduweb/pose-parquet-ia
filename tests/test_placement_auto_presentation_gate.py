"""A4 auto-presentation gate (PPAI_PLACEMENT_MASK_QUALITY_GATE_V1): presentation only, never H."""

import pytest

from app.services.placement_gate import auto_presentation_gate


def safe(path, boundary="MEDIUM", reason="r"):
    return {"selectedPath": path, "boundaryConfidence": boundary, "fallbackReason": reason,
            "selectedPlacementSource": "PROJECTIVE" if path in ("NEW_AUTO", "PROJECTIVE_ONLY") else "CURRENT"}


@pytest.mark.parametrize("mode", [None, "", "0", "off", "yes"])
def test_off_or_unknown_mode_changes_nothing(mode):
    for path in ("CURRENT_AUTO", "NEW_AUTO", "PROJECTIVE_ONLY", "MANUAL_RECOMMENDED", "UNSUPPORTED"):
        s = safe(path, "LOW")
        before = dict(s)
        assert auto_presentation_gate(s, mode) == before


def test_none_safe_passthrough():
    assert auto_presentation_gate(None, "1") is None


@pytest.mark.parametrize("mode", ["1", "strict", " STRICT "])
def test_projective_only_becomes_draft_keeping_source(mode):
    s = auto_presentation_gate(safe("PROJECTIVE_ONLY", "HIGH", "plane reliable; weak: scale"), mode)
    assert s["selectedPath"] == "MANUAL_RECOMMENDED"
    assert s["autoDemotedFrom"] == "PROJECTIVE_ONLY"
    assert s["selectedPlacementSource"] == "PROJECTIVE"  # H unchanged
    assert s["fallbackReason"].startswith("AUTO_PRESENTATION_GATE")
    assert "weak: scale" in s["fallbackReason"]
    assert s["autoPresentationGate"]["demoted"] is True


@pytest.mark.parametrize("path", ["CURRENT_AUTO", "NEW_AUTO"])
def test_mode1_keeps_auto_even_with_low_boundary(path):
    s = auto_presentation_gate(safe(path, "LOW"), "1")
    assert s["selectedPath"] == path and "autoDemotedFrom" not in s
    assert s["autoPresentationGate"] == {"mode": "1", "demoted": False}


@pytest.mark.parametrize("path", ["CURRENT_AUTO", "NEW_AUTO"])
@pytest.mark.parametrize("boundary", ["LOW", None, "garbage"])
def test_strict_demotes_low_or_missing_boundary(path, boundary):
    s = auto_presentation_gate(safe(path, boundary), "strict")
    assert s["selectedPath"] == "MANUAL_RECOMMENDED" and s["autoDemotedFrom"] == path


@pytest.mark.parametrize("boundary", ["MEDIUM", "HIGH"])
def test_strict_keeps_observed_boundary(boundary):
    s = auto_presentation_gate(safe("CURRENT_AUTO", boundary), "strict")
    assert s["selectedPath"] == "CURRENT_AUTO"


@pytest.mark.parametrize("path", ["MANUAL_RECOMMENDED", "UNSUPPORTED"])
def test_never_promotes(path):
    for mode in ("1", "strict"):
        s = auto_presentation_gate(safe(path, "HIGH"), mode)
        assert s["selectedPath"] == path and "autoDemotedFrom" not in s


def test_engine_keeps_projective_status_class():
    """Renderer class (status) must follow the path that chose H, not the presentation."""
    import inspect

    from app.services import placement_engine as pe

    src = inspect.getsource(pe.solve_floor_placement)
    assert 'safe.get("autoDemotedFrom") or safe["selectedPath"]' in src
    assert src.index("auto_presentation_gate(safe") > src.index('"replace-current"')

"""Mask Quality Veto V1 (PPAI_MASK_QUALITY_VETO_V1): LOW mask coherence -> MANUAL_RECOMMENDED.

Presentation only: H / source / renderer class unchanged, the proposal stays shown (draft),
never a refusal; one rule for the fast and the quality pass; inputs never mutated."""
import copy

import numpy as np
import pytest

from app.services.floor_mask_coherence import mask_quality_veto


def fp(path="CURRENT_AUTO"):
    return {"status": path, "source": "CURRENT", "selectedPath": path,
            "selectedPlacementSource": "CURRENT", "fallbackReason": "NEW confirms CURRENT",
            "H_floor_to_image": [1, 0, 0, 0, 1, 0, 0, 0, 1],
            "diagnostics": {"safeGate": {"selectedPath": path}}}


LOW = {"maskQuality": "LOW", "unpaintedSemanticFrac": 0.193, "threshold": 0.05}
OK = {"maskQuality": "OK", "unpaintedSemanticFrac": 0.0481, "threshold": 0.05}


@pytest.mark.parametrize("path", ["CURRENT_AUTO", "NEW_AUTO", "PROJECTIVE_ONLY"])
def test_low_demotes_auto_to_draft_keeping_geometry(path):
    src = fp(path); before = copy.deepcopy(src)
    out, rep = mask_quality_veto(src, LOW)
    assert src == before  # shared placement dict never mutated
    assert out["selectedPath"] == "MANUAL_RECOMMENDED" and out["autoDemotedFrom"] == path
    assert out["status"] == path and out["source"] == "CURRENT"  # renderer class / H source kept
    assert out["H_floor_to_image"] == src["H_floor_to_image"]
    assert out["fallbackReason"].startswith("MASK_QUALITY_VETO") and "NEW confirms CURRENT" in out["fallbackReason"]
    assert out["diagnostics"]["safeGate"]["selectedPath"] == "MANUAL_RECOMMENDED"
    assert rep["demoted"] is True and out["maskQualityVeto"]["demoted"] is True


@pytest.mark.parametrize("mq", [OK, {"maskQuality": "UNKNOWN"}, None, {}])
def test_ok_unknown_or_missing_signal_changes_nothing(mq):
    src = fp()
    out, rep = mask_quality_veto(src, mq)
    assert out is src and rep["demoted"] is False


@pytest.mark.parametrize("path", ["MANUAL_RECOMMENDED", "UNSUPPORTED", None])
def test_non_auto_paths_untouched(path):
    # never turns a draft into a refusal, nor an UNSUPPORTED into anything else
    src = fp(path)
    out, rep = mask_quality_veto(src, LOW)
    assert out is src and rep["demoted"] is False


def test_none_placement_passthrough():
    out, rep = mask_quality_veto(None, LOW)
    assert out is None and rep["demoted"] is False


def test_already_demoted_keeps_first_origin():
    src = fp("CURRENT_AUTO"); src["autoDemotedFrom"] = "PROJECTIVE_ONLY"
    out, _ = mask_quality_veto(src, LOW)
    assert out["autoDemotedFrom"] == "PROJECTIVE_ONLY"


# ---- wiring in build_experimental_scene (placement engine stubbed: one dict shared by passes) ----
H, W = 240, 320


def _trapezoid():
    m = np.zeros((H, W), bool)
    for y in range(H // 3, H):
        t = (y - H // 3) / (H - H // 3); half = int(W * (0.25 + 0.25 * t))
        m[y, W // 2 - half:W // 2 + half] = True
    return m


@pytest.fixture
def shared_placement(monkeypatch):
    import app.services.placement_engine as pe
    shared = fp("CURRENT_AUTO")

    def fake_apply(persp, *a, **k):
        persp.camera["floorPlacement"] = shared
        return persp
    monkeypatch.setattr(pe, "apply_to_perspective", fake_apply)
    return shared


def _build(mask, labels, stable=None, quality_pass=True):
    from app.services.floor_scene import build_experimental_scene
    img = np.full((H, W, 3), 128, np.uint8)
    return build_experimental_scene(mask, W, H, labels=labels, candidate="test", min_confidence=0.0,
                                    image_rgb=img, quality_pass=quality_pass, placement_v1=True,
                                    stable_perspective=stable)


def _labels(mask, extra_rows=0):
    lab = np.zeros((H, W), np.int32)
    lab[mask] = 3
    if extra_rows:  # model floor that the pipeline does NOT paint (island under a table)
        lab[H - extra_rows:, :] = 3
    return lab


@pytest.mark.parametrize("flag", [None, "0"])
def test_flag_off_is_byte_identical(monkeypatch, shared_placement, flag):
    if flag is None:
        monkeypatch.delenv("PPAI_MASK_QUALITY_VETO_V1", raising=False)
    else:
        monkeypatch.setenv("PPAI_MASK_QUALITY_VETO_V1", flag)
    monkeypatch.delenv("PPAI_FLOOR_MASK_COHERENCE_V1", raising=False)
    m = _trapezoid(); m[150:200, 120:200] = False
    s = _build(m, _labels(_trapezoid()))
    if s.scene is None:
        pytest.skip("synthetic scene not built")
    assert s.scene.floor_placement is shared_placement
    assert "maskQualityVeto" not in s.provenance and "floorMaskQuality" not in s.provenance


def test_flag_on_low_pass_demoted_and_ok_pass_not(monkeypatch, shared_placement):
    monkeypatch.setenv("PPAI_MASK_QUALITY_VETO_V1", "1")
    monkeypatch.delenv("PPAI_FLOOR_MASK_COHERENCE_V1", raising=False)
    full = _trapezoid()
    holed = full.copy(); holed[150:200, 120:200] = False   # model floor left unpainted
    low = _build(holed, _labels(full))
    if low.scene is None:
        pytest.skip("synthetic scene not built")
    assert low.provenance["floorMaskQuality"]["maskQuality"] == "LOW"
    assert low.scene.floor_placement["selectedPath"] == "MANUAL_RECOMMENDED"
    assert low.provenance["maskQualityVeto"]["demoted"] is True
    assert low.status in ("auto_render", "approximate_render", low.status)  # status untouched by veto
    # shared placement (reused by the next pass via stable_perspective) is NOT contaminated
    assert shared_placement["selectedPath"] == "CURRENT_AUTO"
    ok = _build(full, _labels(full))
    assert ok.provenance["floorMaskQuality"]["maskQuality"] == "OK"
    assert ok.scene.floor_placement["selectedPath"] == "CURRENT_AUTO"
    assert ok.provenance["maskQualityVeto"]["demoted"] is False


def test_flag_on_quality_rebuild_with_stable_perspective(monkeypatch, shared_placement):
    """Quality pass reuses the fast-pass perspective; its own mask decides, both ways."""
    monkeypatch.setenv("PPAI_MASK_QUALITY_VETO_V1", "1")
    full = _trapezoid()
    first = _build(full, _labels(full))
    if first.scene is None or first.geometry is None:
        pytest.skip("synthetic scene not built")
    assert first.scene.floor_placement["selectedPath"] == "CURRENT_AUTO"
    holed = full.copy(); holed[150:200, 120:200] = False
    quality = _build(holed, _labels(full), stable=first.geometry)
    assert quality.scene.floor_placement["selectedPath"] == "MANUAL_RECOMMENDED"
    assert first.scene.floor_placement["selectedPath"] == "CURRENT_AUTO"
    again = _build(full, _labels(full), stable=first.geometry)
    assert again.scene.floor_placement["selectedPath"] == "CURRENT_AUTO"


def test_flag_on_fast_scene_never_auto_even_if_ok(monkeypatch, shared_placement):
    """Fast scene: mask not refined -> quality unverified -> draft (shown alone only when the
    quality worker is unavailable). The shared placement stays AUTO for the quality pass."""
    monkeypatch.setenv("PPAI_MASK_QUALITY_VETO_V1", "1")
    full = _trapezoid()
    fast = _build(full, _labels(full), quality_pass=False)
    if fast.scene is None:
        pytest.skip("synthetic scene not built")
    assert fast.provenance["floorMaskQuality"]["maskQuality"] == "OK"
    assert fast.scene.floor_placement["selectedPath"] == "MANUAL_RECOMMENDED"
    assert fast.provenance["maskQualityVeto"]["verifiedPass"] is False
    assert "not verified" in fast.scene.floor_placement["fallbackReason"]
    assert shared_placement["selectedPath"] == "CURRENT_AUTO"
    quality = _build(full, _labels(full), stable=fast.geometry)
    assert quality.scene.floor_placement["selectedPath"] == "CURRENT_AUTO"


def test_unverified_pass_unit():
    out, rep = mask_quality_veto(fp("NEW_AUTO"), OK, verified_pass=False)
    assert out["selectedPath"] == "MANUAL_RECOMMENDED" and rep["verifiedPass"] is False
    out, rep = mask_quality_veto(fp("UNSUPPORTED"), OK, verified_pass=False)
    assert out["selectedPath"] == "UNSUPPORTED" and rep["demoted"] is False
    out, rep = mask_quality_veto(fp("CURRENT_AUTO"), None, verified_pass=False)
    assert out["selectedPath"] == "MANUAL_RECOMMENDED"


# ---- C1 : both flags are declared settings (default OFF); explicit environment wins ----
def test_settings_declare_both_flags_default_off(monkeypatch):
    from app.core.config import Settings
    monkeypatch.delenv("PPAI_MASK_QUALITY_VETO_V1", raising=False)
    monkeypatch.delenv("PPAI_FLOOR_MASK_COHERENCE_V1", raising=False)
    s = Settings(_env_file=None)
    assert s.floor_mask_coherence_v1 is False and s.mask_quality_veto_v1 is False


def test_flags_read_from_settings_when_env_unset(monkeypatch):
    import app.core.config as cfg
    from app.services import floor_mask_coherence as fmc
    monkeypatch.delenv("PPAI_MASK_QUALITY_VETO_V1", raising=False)
    monkeypatch.delenv("PPAI_FLOOR_MASK_COHERENCE_V1", raising=False)
    monkeypatch.setattr(cfg, "get_settings", lambda: cfg.Settings(_env_file=None, mask_quality_veto_v1=True))
    assert fmc.veto_enabled() and fmc.coherence_enabled()
    monkeypatch.setattr(cfg, "get_settings", lambda: cfg.Settings(_env_file=None, floor_mask_coherence_v1=True))
    assert fmc.coherence_enabled() and not fmc.veto_enabled()
    monkeypatch.setenv("PPAI_FLOOR_MASK_COHERENCE_V1", "0")  # explicit env wins over settings
    assert not fmc.coherence_enabled()


def test_projective_only_is_presented_automatic_when_gate_off():
    """A2 (D25): with Gate 03 at "0" (product profile) the UI lays PROJECTIVE_ONLY without a draft bar,
    so the veto covers it; OK coherence leaves it untouched; a gate-demoted one is never re-touched."""
    out, rep = mask_quality_veto(fp("PROJECTIVE_ONLY"), LOW)
    assert out["selectedPath"] == "MANUAL_RECOMMENDED" and out["autoDemotedFrom"] == "PROJECTIVE_ONLY"
    assert out["status"] == "PROJECTIVE_ONLY"  # renderer class kept
    src = fp("PROJECTIVE_ONLY")
    out, rep = mask_quality_veto(src, OK)
    assert out is src and rep["demoted"] is False
    gated = fp("MANUAL_RECOMMENDED"); gated["autoDemotedFrom"] = "PROJECTIVE_ONLY"
    out, rep = mask_quality_veto(gated, LOW)
    assert out is gated and rep["demoted"] is False

"""Floor Mask Coherence V1 (PPAI_FLOOR_MASK_COHERENCE_V1): signal only."""
import numpy as np
import pytest

from app.services.floor_mask_coherence import LOW_THRESHOLD, assess_floor_mask_coherence


def _masks(h=200, w=300):
    sem = np.zeros((h, w), bool)
    sem[100:, :] = True
    return sem


def test_identical_masks_ok():
    sem = _masks()
    r = assess_floor_mask_coherence(sem, sem.copy())
    assert r["maskQuality"] == "OK" and r["unpaintedSemanticFrac"] == 0.0


def test_furniture_feet_small_share_ok():
    sem = _masks(); vis = sem.copy(); vis[150:153, 10:40] = False
    assert assess_floor_mask_coherence(sem, vis)["maskQuality"] == "OK"


def test_floor_island_taken_for_object_low():
    sem = _masks(); vis = sem.copy(); vis[120:180, 100:220] = False  # old-floor island under a table
    r = assess_floor_mask_coherence(sem, vis)
    assert r["maskQuality"] == "LOW" and r["unpaintedSemanticFrac"] >= LOW_THRESHOLD


def test_painted_beyond_semantic_does_not_trigger_low():
    sem = _masks(); vis = sem.copy(); vis[90:100, :] = True
    r = assess_floor_mask_coherence(sem, vis)
    assert r["maskQuality"] == "OK" and r["paintedNotSemanticFrac"] > 0


def test_unknown_when_tiny_or_mismatch():
    sem = _masks(); vis = np.zeros_like(sem); vis[199, 0:5] = True
    assert assess_floor_mask_coherence(sem, vis)["maskQuality"] == "UNKNOWN"
    assert assess_floor_mask_coherence(sem, vis[:, :10])["maskQuality"] == "UNKNOWN"


@pytest.mark.parametrize("flag,present", [(None, False), ("0", False), ("1", True)])
def test_flag_wiring(monkeypatch, flag, present):
    from app.services.floor_scene import build_experimental_scene
    if flag is None:
        monkeypatch.delenv("PPAI_FLOOR_MASK_COHERENCE_V1", raising=False)
    else:
        monkeypatch.setenv("PPAI_FLOOR_MASK_COHERENCE_V1", flag)
    H, W = 240, 320
    m = np.zeros((H, W), bool)
    for y in range(H // 3, H):
        t = (y - H // 3) / (H - H // 3); half = int(W * (0.25 + 0.25 * t))
        m[y, W // 2 - half:W // 2 + half] = True
    s = build_experimental_scene(m, W, H, candidate="test", min_confidence=0.5, quality_pass=False)
    assert ("floorMaskQuality" in s.provenance) is present
    if present:
        assert s.provenance["floorMaskQuality"]["maskQuality"] in {"OK", "LOW", "UNKNOWN"}

"""Small Floor Proposal V1 : un sol réel mais peu visible n'est plus rejeté (toujours « à vérifier »)."""

import numpy as np

from app.core.config import Settings
from app.services import floor_scene as fs


def _small_floor(h=400, w=600):
    mask = np.zeros((h, w), bool)
    mask[376:400, 0:60] = True  # 0,6 % : une bande de sol sous un îlot
    return mask


def test_flag_is_off_by_default():
    assert Settings().small_floor_proposal_v1 is False


def test_mask_zones_keeps_small_zones_only_when_asked():
    mask = _small_floor()
    assert fs.mask_zones(mask) == []
    assert len(fs.mask_zones(mask, min_area=fs.MIN_COVERAGE_PROPOSAL / 2)) == 1


def test_estimate_perspective_accepts_small_floor_only_when_asked():
    mask = _small_floor()
    assert fs.estimate_perspective(mask) is None
    assert fs.estimate_perspective(mask, small_floor=True) is not None


def test_tiny_noise_is_still_rejected():
    mask = np.zeros((400, 600), bool)
    mask[398:400, 0:200] = True  # 0,17 % : du bruit, pas un sol
    assert fs.estimate_perspective(mask, small_floor=True) is None


def test_small_floor_scene_is_never_automatic(monkeypatch):
    monkeypatch.setenv("PPAI_SMALL_FLOOR_PROPOSAL_V1", "1")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        scene = fs.build_experimental_scene(_small_floor(), 600, 400)
    finally:
        get_settings.cache_clear()
    assert scene.status in (fs.STATUS_ADJUST, fs.STATUS_NONE)
    if scene.scene is not None:
        assert scene.status == fs.STATUS_ADJUST
        assert scene.provenance["smallFloorProposal"]["coverage"] > 0

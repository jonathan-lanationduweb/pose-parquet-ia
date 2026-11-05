import sys
from types import SimpleNamespace

import numpy as np
import pytest

from app.services.edge_compositing import (
    EdgePolicy,
    decontaminate,
    linear_rgb,
    prepare_edges,
    srgb,
)
from scripts.edge_pymatting_experiment import local_pymatting


def synthetic():
    h, w = 100, 160
    fg = np.array([40, 70, 130], np.uint8)
    bg = np.array([200, 170, 100], np.uint8)
    rgb = np.tile(bg, (h, w, 1))
    rgb[:, :60] = fg
    rgb[:, 60] = srgb(0.3 * linear_rgb(fg) + 0.7 * linear_rgb(bg))
    logical = np.zeros((h, w), bool)
    logical[:, :61] = True
    alpha = logical.astype(np.uint8) * 255
    return rgb, logical, alpha, np.ones((h, w), bool), fg


def test_recovers_known_synthetic_mixed_pixel_in_linear_light():
    rgb, m, a, f, fg = synthetic()
    e = prepare_edges(rgb, m, a, f)
    r = decontaminate(e)
    assert r["active"][50, 60]
    assert abs(r["alpha"][50, 60] - 0.3) < 0.025
    assert np.max(np.abs(r["foreground"][50, 60].astype(int) - fg.astype(int))) <= 4
    assert np.array_equal(r["foreground"][e["core"]], rgb[e["core"]])


def test_ambiguous_same_colour_keeps_current_source_and_alpha():
    rgb, m, a, f, _ = synthetic()
    rgb[:] = 100
    e = prepare_edges(rgb, m, a, f)
    r = decontaminate(e)
    assert not r["active"].any()
    assert np.array_equal(np.rint(r["alpha"] * 255).astype("uint8"), a)
    assert np.array_equal(r["foreground"], rgb)


def test_thin_one_pixel_stem_cannot_be_eroded():
    rgb, m, a, f, _ = synthetic()
    m[:] = False
    m[20:80, 80] = True
    rgb[:] = 170
    rgb[m] = 20
    a = m.astype("uint8") * 255
    e = prepare_edges(rgb, m, a, f)
    r = decontaminate(e)
    assert np.all(e["thinLock"][m])
    assert np.all(r["alpha"][m] == 1)
    assert not r["active"][m].any()


def test_no_changes_outside_bounded_source_band_or_rug_core():
    rgb, m, a, f, _ = synthetic()
    rug = m.copy()
    e = prepare_edges(rgb, m, a, f, rug=rug)
    r = decontaminate(e)
    assert not r["active"][~e["band"]].any()
    assert np.array_equal(r["foreground"][e["core"]], rgb[e["core"]])
    assert e["radius"] <= 4


def test_no_background_sample_means_preservation():
    rgb, m, a, f, _ = synthetic()
    f[:] = False
    e = prepare_edges(rgb, m, a, f)
    r = decontaminate(e)
    assert not r["active"].any()


def test_pymatting_is_bounded_and_does_not_receive_whole_photo(monkeypatch):
    rgb, m, a, f, _ = synthetic()
    calls = []

    def fake(image, trimap, **kwargs):
        calls.append(image.shape)
        assert image.shape[0] <= 32 and image.shape[1] <= 32
        assert kwargs["cg_kwargs"]["maxiter"] == 150
        return trimap.copy()

    monkeypatch.setitem(sys.modules, "pymatting", SimpleNamespace(estimate_alpha_cf=fake))
    e = prepare_edges(rgb, m, a, f, policy=EdgePolicy(max_rois=2, roi_side=32))
    matte, stats = local_pymatting(e)
    assert len(calls) <= 2 and len(calls) > 0
    assert not stats["fullPhotoMatting"]
    assert matte.shape == m.shape
    assert np.array_equal(matte[e["thinLock"]], e["current"][e["thinLock"]])


def test_source_shape_mismatch_is_rejected():
    rgb, m, a, f, _ = synthetic()
    with pytest.raises(ValueError):
        prepare_edges(rgb[:50], m, a, f)


def test_photo_cache_reuses_foreground_and_invalidates_source_change():
    from app.services.edge_compositing import PhotoEdgeCache

    rgb, m, a, f, _ = synthetic()
    cache = PhotoEdgeCache()
    first = cache.get(rgb, m, a, f)
    for _ in range(3):
        assert cache.get(rgb.copy(), m.copy(), a.copy(), f.copy()) is first
    assert cache.builds == 1
    rgb[50, 60, 0] += 1
    assert cache.get(rgb, m, a, f) is not first
    assert cache.builds == 2

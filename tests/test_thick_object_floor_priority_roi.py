"""Thick Object Floor Priority V1, windowed second pass: same local result, bounded output."""

import numpy as np

from app.services import floor_scene
from app.services.foreground_understanding import understand_foreground
from app.services.photo_mask_refiner import refine_photo_mask


def _scene(h=360, w=480, seed=3):
    rng = np.random.default_rng(seed)
    image = np.full((h, w, 3), (150, 110, 70), np.uint8)  # wood floor
    image = np.clip(image.astype(int) + rng.integers(-6, 7, image.shape), 0, 255).astype(np.uint8)
    obj = np.zeros((h, w), bool)
    obj[120:230, 180:330] = True  # sofa
    image[obj] = (60, 70, 90)
    support = np.zeros((h, w), bool)
    support[60:, :] = True
    seeds = obj.copy()
    seeds[230:240, 200:300] = True  # label overflow onto the floor (shadow band)
    return image, support, obj, seeds


def test_reference_shape_absent_is_identical():
    image, support, _obj, seeds = _scene()
    a = refine_photo_mask(image, support, seeds)
    b = refine_photo_mask(image, support, seeds, reference_shape=None)
    assert np.array_equal(a.visible_floor, b.visible_floor) and a.radius_px == b.radius_px
    u = understand_foreground(image, support, seeds)
    v = understand_foreground(image, support, seeds, reference_shape=None)
    assert np.array_equal(u.mask, v.mask)


def test_crop_with_reference_shape_matches_full_photo_locally():
    image, support, _obj, seeds = _scene()
    full = refine_photo_mask(image, support, seeds).visible_floor
    window = (slice(40, 320), slice(100, 420))
    crop = refine_photo_mask(np.ascontiguousarray(image[window]), support[window],
                             seeds[window], reference_shape=image.shape[:2])
    assert crop.radius_px == refine_photo_mask(image, support, seeds).radius_px
    inner = (slice(80, 200), slice(80, 240))  # far from the crop border
    assert np.array_equal(crop.visible_floor[inner], full[window][inner])


def test_released_floor_is_bounded_by_floor_mask_and_reach():
    image, support, obj, seeds = _scene()
    released = seeds & ~obj
    raffine = support & ~obj
    uncovered, windows = floor_scene._released_floor(image, support, obj, released, raffine, True, seeds)
    assert windows >= 1
    assert not (uncovered & ~raffine).any()
    assert not (uncovered & obj).any()
    assert uncovered[230:240, 200:300].mean() > 0.5  # the overflow band becomes floor again


def test_no_release_no_window():
    image, support, obj, _seeds = _scene()
    uncovered, windows = floor_scene._released_floor(
        image, support, obj, np.zeros_like(obj), support & ~obj, True, obj)
    assert windows == 0 and not uncovered.any()

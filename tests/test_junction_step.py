"""Photo Refiner Junction Step V1: a junction blocks a release only if the two sides differ."""

import numpy as np

from app.services import photo_mask_refiner as pmr


def _scene(pocket_colour):
    h, w = 240, 320
    rng = np.random.default_rng(1)
    image = np.full((h, w, 3), (150, 95, 60), np.int16) + rng.integers(-3, 4, (h, w, 1))
    floor = np.zeros((h, w), bool)
    floor[:, :160] = True
    proposal = np.zeros((h, w), bool)
    proposal[60:180, 160:220] = True
    image[60:180, 160:220] = np.array(pocket_colour, np.int16) + rng.integers(-3, 4, (120, 60, 1))
    image[:, 157:159] = (70, 45, 28)  # one plank seam exactly on the junction: gradient ratio > 8
    occluders = np.zeros((h, w), bool)
    return image.clip(0, 255).astype(np.uint8), floor, proposal, occluders


def test_seam_on_junction_blocks_without_step_and_releases_with_step():
    image, floor, proposal, occ = _scene((150, 95, 60))  # pocket = same floor
    off = pmr._continuous_release(image, floor, proposal, occ, 16)
    on = pmr._continuous_release(image, floor, proposal, occ, 16, junction_step=True)
    assert not off.any()
    assert on[proposal].all()


def test_different_surface_stays_a_contour():
    image, floor, proposal, occ = _scene((205, 150, 90))  # pocket = another material (shelf top)
    on = pmr._continuous_release(image, floor, proposal, occ, 16, junction_step=True)
    off = pmr._continuous_release(image, floor, proposal, occ, 16)
    assert np.array_equal(on, off)
    assert not on[proposal].any()


def test_flag_off_is_identical():
    image, floor, proposal, occ = _scene((150, 95, 60))
    a = pmr._continuous_release(image, floor, proposal, occ, 16)
    b = pmr._continuous_release(image, floor, proposal, occ, 16, junction_step=False)
    assert np.array_equal(a, b)

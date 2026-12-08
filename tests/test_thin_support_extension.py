"""Shape-based checks for the disabled thin-support experiment."""

import cv2
import numpy as np
import pytest

from app.services.thin_support_extension import extend_thin_supports


def scene(contrast=True):
    image = np.full((240, 320, 3), 180, np.uint8)
    source = np.zeros((240, 320), np.uint8)
    cv2.line(source, (100, 60), (110, 190), 1, 3)
    image[source.astype(bool)] = [30, 50, 70] if contrast else [180, 180, 180]
    prior = source.astype(bool)
    prior[140:] = False
    return image, prior, source.astype(bool)


def test_truncated_line_recovers_supported_source_without_erasing_prior():
    image, prior, source = scene()
    result, report = extend_thin_supports(image, prior, np.ones_like(prior))
    assert np.all(result[prior])
    assert (result & ~prior).any()
    assert np.all(source[result & ~prior])
    assert report["productionEnabled"] is False


def test_empty_seed_does_not_invent_object():
    image, prior, _ = scene()
    result, _ = extend_thin_supports(image, np.zeros_like(prior), np.ones_like(prior))
    assert not result.any()


def test_ambiguous_colour_is_not_extended():
    image, prior, _ = scene(False)
    result, _ = extend_thin_supports(image, prior, np.ones_like(prior))
    np.testing.assert_array_equal(result, prior)


def test_never_extends_outside_floor_domain():
    image, prior, _ = scene()
    domain = np.zeros_like(prior)
    domain[:150] = True
    result, _ = extend_thin_supports(image, prior, domain)
    assert not ((result & ~prior) & ~domain).any()


def test_invalid_dimensions_rejected():
    image, prior, _ = scene()
    with pytest.raises(ValueError):
        extend_thin_supports(image, prior, np.ones((2, 2), bool))

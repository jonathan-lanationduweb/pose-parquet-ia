"""Small, previously unseen uploads must reach the visualizer detector."""

from io import BytesIO

import pytest
from PIL import Image

from app.core.config import get_settings
from app.core.warnings import Warn
from app.services import pipeline


@pytest.mark.parametrize("size", [(600, 450), (450, 600), (320, 240)])
def test_small_visualizer_upload_is_analysed_without_a_catalogue_lookup(monkeypatch, size):
    monkeypatch.setenv("PPAI_EXPERIMENTAL_FLOOR", "1")
    get_settings.cache_clear()
    called = []

    def detector(rgb, *_args, **_kwargs):
        called.append(rgb.shape)
        return

    monkeypatch.setattr(pipeline, "_segmentation_experimentale", detector)
    data = BytesIO()
    Image.new("RGB", size, (142, 131, 117)).save(data, "PNG")
    try:
        result = pipeline.analyse_room(data.getvalue(), fast_preview=True, progressive=True).result
        assert called == [(size[1], size[0], 3)]
        assert Warn.IMAGE_TOO_SMALL in result.warnings
        assert result.status.value != "rejected"
        assert result.status.value != "success"  # no detection fabricated by this test
    finally:
        get_settings.cache_clear()


def test_regular_api_retains_its_resolution_rejection(monkeypatch):
    monkeypatch.setenv("PPAI_EXPERIMENTAL_FLOOR", "1")
    get_settings.cache_clear()

    def forbidden(*_args, **_kwargs):
        raise AssertionError("regular API must not run the detector on a rejected image")

    monkeypatch.setattr(pipeline, "_segmentation_experimentale", forbidden)
    data = BytesIO()
    Image.new("RGB", (320, 240)).save(data, "PNG")
    try:
        assert pipeline.analyse_room(data.getvalue()).result.status.value == "rejected"
    finally:
        get_settings.cache_clear()

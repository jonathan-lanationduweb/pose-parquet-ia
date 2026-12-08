"""Renderer realism V1 — per-photo photometric maps (app/services/realism_maps.py).

Protects: the flag is OFF by default and leaves SceneData untouched; the maps come
from the photo only (never from a product texture), are deterministic, bounded,
aligned on the source frame; contact shadows stay on the floor near objects; a
synthetic old-floor pattern does not leak into the illumination map.
"""

from __future__ import annotations

import base64

import cv2
import numpy as np
import pytest

from app.core.config import Settings
from app.schemas.scene_data import SceneData
from app.services.floor_scene import build_experimental_scene
from app.services.realism_maps import (
    CONTACT_MIN,
    GAIN_MAX,
    GAIN_MIN,
    TINT_MAX,
    TINT_MIN,
    compute_realism_maps,
    encode_realism_maps,
    rasterize_scene_masks,
)

W, H = 640, 420


def _room(pattern_amp: float = 0.35, window: bool = True):
    """Floor with a strong old plank pattern, a bright window gradient and a dark contact
    under a box (the occluder)."""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    floor = (yy > 140).astype(np.uint8) * 255
    occ = np.zeros((H, W), np.uint8)
    occ[230:300, 380:520] = 255  # furniture
    occ[:140] = 255  # wall (fixture)
    light = 0.35 + (0.45 * np.exp(-((xx - 120) ** 2) / (2 * 140**2)) if window else 0)
    planks = 1 + pattern_amp * np.sign(np.sin(yy / 6.0)) * np.sign(np.sin(xx / 37.0 + (yy // 12)))
    dist = cv2.distanceTransform((occ[140:] < 128).astype(np.uint8), cv2.DIST_L2, 5)
    contact = np.ones((H, W), np.float32)
    contact[140:] = 1 - 0.55 * np.exp(-dist / 6.0)
    lum = np.clip(light * planks * contact, 0, 1)
    base = np.stack([lum * 0.62, lum * 0.80, lum * 1.0], -1)  # orange old floor (BGR)
    srgb = np.where(base <= 0.0031308, base * 12.92, 1.055 * base ** (1 / 2.4) - 0.055)
    img = np.clip(srgb * 255, 0, 255).astype(np.uint8)
    img[occ > 0] = (90, 120, 140)
    return img, floor, occ


@pytest.fixture(scope="module")
def maps():
    img, floor, occ = _room()
    return img, floor, occ, compute_realism_maps(img, floor, occ)


def test_flag_off_by_default_and_scene_unchanged():
    assert Settings().renderer_realism_v1 is False
    m = np.zeros((480, 640), bool)
    m[230:, :] = True
    img = np.full((480, 640, 3), 128, np.uint8)
    s = build_experimental_scene(m, 640, 480, image_rgb=img, min_confidence=0.5)
    assert s.scene is not None and s.scene.light.realism_v1 is None
    assert "realismV1" not in s.scene.model_dump(by_alias=True, exclude_none=True)["light"]


def test_flag_on_attaches_maps_once_and_roundtrips():
    m = np.zeros((480, 640), bool)
    m[230:, :] = True
    img = np.full((480, 640, 3), 128, np.uint8)
    img[230:, :, 0] = np.linspace(80, 200, 640).astype(np.uint8)
    s = build_experimental_scene(m, 640, 480, image_rgb=img, min_confidence=0.5, realism_v1=True)
    rz = s.scene.light.realism_v1
    assert rz is not None and rz["version"] == "renderer-realism-v1"
    assert s.provenance["rendererRealismV1"]["status"] == "computed"
    relue = SceneData.model_validate(s.scene.model_dump(by_alias=True))
    assert relue.light.realism_v1["illumination"]["encoding"] == "png-rg-u16"
    # fast pass: no maps (computed only in the quality pass, once per photo)
    fast = build_experimental_scene(
        m, 640, 480, image_rgb=img, min_confidence=0.5, realism_v1=True, quality_pass=False
    )
    assert fast.scene.light.realism_v1 is None


def test_bounds_and_alignment(maps):
    img, floor, occ, m = maps
    assert m.contact.shape == (H, W)
    gh, gw = m.illumination.shape
    assert abs(gw / gh - W / H) < 0.01, "grid keeps the source aspect: same uv frame"
    assert m.illumination.min() >= GAIN_MIN - 1e-6 and m.illumination.max() <= GAIN_MAX + 1e-6
    assert m.contact.min() >= CONTACT_MIN - 1e-3 and m.contact.max() <= 1.0
    # local tint is bounded and luminance-neutral
    assert m.tint.min() >= TINT_MIN - 0.01 and m.tint.max() <= TINT_MAX + 0.01
    lum = m.tint @ np.array([0.2126, 0.7152, 0.0722])
    assert np.allclose(lum, 1, atol=1e-4)


def test_contact_only_on_floor_near_objects(maps):
    img, floor, occ, m = maps
    dark = m.contact < 0.97
    assert dark.any(), "the dark contact under the box is found"
    assert not (dark & (floor < 128)).any(), "never outside the floor"
    dist = cv2.distanceTransform((occ < 128).astype(np.uint8), cv2.DIST_L2, 5)
    assert dist[dark].max() <= 2.6 * 0.02 * max(H, W), "only within the contact reach"


def test_window_light_kept_and_old_pattern_not_transferred(maps):
    img, floor, occ, m = maps
    up = cv2.resize(m.illumination, (W, H), interpolation=cv2.INTER_LINEAR)
    assert up[300, 120] > 1.2 * up[300, 600], "bright zone near the window survives"
    # old plank pattern: rows alternate every ~19 px; the map must stay smooth there
    band = up[160:400, 560:620]
    assert float(np.std(band - cv2.GaussianBlur(band, (0, 0), 8))) < 0.01
    assert m.stats["leakageSlope"] <= 0.05


def test_old_floor_colour_removed_from_tint(maps):
    img, floor, occ, m = maps
    # the synthetic old floor is strongly orange; the tint must stay near neutral
    sup = cv2.resize(
        (floor > 127) & (occ < 1), m.tint.shape[1::-1], interpolation=cv2.INTER_NEAREST
    ).astype(bool)
    assert np.abs(np.median(m.tint[sup], axis=0) - 1).max() < 0.01


def test_deterministic_and_product_independent(maps):
    img, floor, occ, m = maps
    again = compute_realism_maps(img.copy(), floor.copy(), occ.copy())
    assert np.array_equal(again.illumination, m.illumination) and np.array_equal(
        again.contact, m.contact
    )
    a, b = encode_realism_maps(m), encode_realism_maps(again)
    assert a["illumination"]["data"] == b["illumination"]["data"]
    assert "specular" not in a, "local highlights were not validated: no specular layer"


def test_encoding_decodes_back(maps):
    img, floor, occ, m = maps
    p = encode_realism_maps(m)
    raw = cv2.imdecode(
        np.frombuffer(base64.b64decode(p["illumination"]["data"].split(",")[1]), np.uint8),
        cv2.IMREAD_COLOR,
    )
    gain = (raw[:, :, 2].astype(np.float32) + raw[:, :, 1].astype(np.float32) * 256) / p[
        "illumination"
    ]["scale"]
    assert np.abs(gain - m.illumination).max() < 1 / p["illumination"]["scale"] + 1e-6


def test_rasterized_masks_from_scenedata():
    scene = {
        "floorZones": [
            {
                "mask": {
                    "polygon": [
                        {"x": 0, "y": 0.5},
                        {"x": 1, "y": 0.5},
                        {"x": 1, "y": 1},
                        {"x": 0, "y": 1},
                    ],
                    "holes": [],
                }
            }
        ],
        "occluders": [
            {
                "polygon": [
                    {"x": 0.4, "y": 0.6},
                    {"x": 0.6, "y": 0.6},
                    {"x": 0.6, "y": 0.8},
                    {"x": 0.4, "y": 0.8},
                ],
                "holes": [],
            }
        ],
    }
    floor, occ = rasterize_scene_masks(scene, 200, 100)
    assert floor[75, 100] == 255 and floor[25, 100] == 0
    assert occ[70, 100] == 255 and occ[70, 10] == 0


def test_too_little_floor_is_refused():
    img = np.full((50, 50, 3), 100, np.uint8)
    with pytest.raises(ValueError):
        compute_realism_maps(img, np.zeros((50, 50), np.uint8), np.zeros((50, 50), np.uint8))


def test_material_response_flag_off_by_default_and_marker_only_with_maps(monkeypatch):
    from app.core import config as cfg
    from app.services.realism_maps import material_response_marker

    assert Settings().material_response_v1 is False
    marker = material_response_marker()
    assert marker["finish"] == "satin" and marker["version"] == "material-response-v1"
    m = np.zeros((480, 640), bool)
    m[230:, :] = True
    img = np.full((480, 640, 3), 128, np.uint8)
    img[230:, :, 0] = np.linspace(80, 200, 640).astype(np.uint8)
    on = Settings(material_response_v1=True)
    monkeypatch.setattr(cfg, "get_settings", lambda: on)
    with_maps = build_experimental_scene(
        m, 640, 480, image_rgb=img, min_confidence=0.5, realism_v1=True
    )
    assert with_maps.scene.light.material_response_v1 == marker
    no_maps = build_experimental_scene(
        m, 640, 480, image_rgb=img, min_confidence=0.5, realism_v1=False
    )
    assert no_maps.scene.light.material_response_v1 is None, "never without Realism maps"


def test_specular_separation_splits_diffuse_and_directional():
    from app.services.realism_maps import separate_directional

    yy, xx = np.mgrid[0:200, 0:300].astype(np.float32)
    support = np.ones((200, 300), np.float32)
    broad = 0.7 + 0.6 * xx / 300  # diffuse gradient: must stay diffuse
    blob = 1.2 * np.exp(-((xx - 80) ** 2 + (yy - 60) ** 2) / (2 * 12**2))  # localized highlight
    diffuse, evidence, stats = separate_directional(
        (broad + blob).astype(np.float32), support, 30.0
    )
    assert (diffuse <= broad + blob + 1e-5).all(), "diffuse never above the total light"
    assert evidence[60, 80] > 0.5 and evidence[150, 250] < 0.02, (
        "evidence sits on the highlight only"
    )
    flat_d, flat_e, _ = separate_directional(broad.astype(np.float32), support, 30.0)
    assert flat_e.max() < 0.02 and np.allclose(flat_d, broad, atol=0.02), "no light, no evidence"


def test_specular_separation_absent_without_flag(maps):
    img, floor, occ, m = maps
    assert m.diffuse is None and m.directional is None
    assert "diffuse" not in encode_realism_maps(m)
    sep = compute_realism_maps(img, floor, occ, separation=True)
    p = encode_realism_maps(sep)
    assert p["diffuse"]["encoding"] == "png-rg-u16" and "specularSeparation" in p["stats"]
    assert np.array_equal(sep.illumination, m.illumination), "Realism maps unchanged by separation"


def test_material_finish_marker_flag_off_by_default() -> None:
    from app.core.config import Settings
    from app.services.realism_maps import material_response_marker

    assert Settings().material_finish_v1 is False
    assert "productFinish" not in material_response_marker()
    marker = material_response_marker(product_finish=True)
    # Product finish is opt-in; SATIN stays the declared fallback.
    assert marker["productFinish"] is True and marker["finish"] == "satin"

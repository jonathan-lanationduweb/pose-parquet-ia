"""Synthetic code mechanics, never photographic generalization evidence."""

import copy
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from app.services import skirting as sk
from app.services import skirting_resolution as rn
from app.services import skirting_review as sr
from app.services.floor_segmentation import ADE20K_FLOOR, ADE20K_WALL


def evidence(h=0.2):
    return {
        "source": "human-measured",
        "confidence": 1.0,
        "rollDeg": 0.0,
        "cameraHorizon": h,
        "architecturalSupport": 4,
        "testOnly": True,
    }


def inputs():
    base = np.zeros((100, 200), bool)
    base[50:] = True
    image = np.full((100, 200, 3), 180, np.uint8)
    labels = np.where(base, ADE20K_FLOOR, ADE20K_WALL).astype("uint8")
    return base, image, labels


@pytest.mark.parametrize(
    "horizon,reason",
    [
        (None, "NO_HORIZON"),
        (float("nan"), "HORIZON_UNUSABLE"),
        (float("inf"), "HORIZON_UNUSABLE"),
        (2.0, "HORIZON_UNUSABLE"),
    ],
)
def test_unusable_horizon_keeps_exact_baseline(horizon, reason):
    base, image, labels = inputs()
    r = rn.guarded_skirting(base, image, horizon, labels, evidence=evidence())
    assert r.details["fallbackReason"] == reason
    np.testing.assert_array_equal(r.masque, base)


def test_negative_horizon_allowed_if_consistent():
    base, _, _ = inputs()
    assert rn.horizon_gate(-0.2, base, evidence(-0.2))[0]


@pytest.mark.parametrize(
    "field,value",
    [
        ("source", "far-edge-fallback"),
        ("confidence", 0.1),
        ("rollDeg", None),
        ("cameraHorizon", 0.8),
        ("architecturalSupport", 1),
        ("stable", False),
    ],
)
def test_existing_diagnostics_reject_uncertain_camera(field, value):
    base, _, _ = inputs()
    e = evidence()
    e[field] = value
    assert not rn.horizon_gate(0.2, base, e)[0]


def test_tilt_tolerance_derived_from_existing_geometry_budget():
    base, image, labels = inputs()
    e = evidence()
    e["rollDeg"] = 3
    r = rn.guarded_skirting(base, image, 0.2, labels, evidence=e)
    assert r.details["fallbackReason"] == "IMAGE_TILT_UNSUPPORTED"
    np.testing.assert_array_equal(r.masque, base)


def test_semantic_quality_is_one_family():
    base, image, labels = inputs()
    labels[:] = ADE20K_FLOOR
    r = rn.guarded_skirting(base, image, 0.2, labels, evidence=evidence())
    assert r.details["fallbackReason"] == "WALL_FLOOR_UNUSABLE"
    np.testing.assert_array_equal(r.masque, base)


def fake_result(base, dual=1.0, height=8.0):
    m = base.copy()
    m[50:51] = False
    segment = sk.SegmentPlinthe(
        0,
        200,
        sk.SKIRTING_CONFIDENT,
        0.9,
        0.9,
        {"HORIZONTAL_CONTINUITY": 1.0},
        [],
        height,
        bande={"DUAL_EDGE": dual},
    )
    return rn.GuardedResult(
        sk.SeparationPlinthe(m, sk.SKIRTING_CONFIDENT, segments=[segment], candidat=m), {}
    )


def test_correlated_semantic_scores_cannot_replace_image_edges(monkeypatch):
    base, image, labels = inputs()
    monkeypatch.setattr(rn, "normalize_only", lambda *_a, **_kw: fake_result(base, dual=0))
    r = rn.guarded_skirting(base, image, 0.2, labels, evidence=evidence(), normalized=True)
    assert r.details["fallbackReason"] == "EVIDENCE_DEPENDENT"
    np.testing.assert_array_equal(r.masque, base)


def test_minimum_source_band_width_uses_detector_requirement(monkeypatch):
    base, image, labels = inputs()
    monkeypatch.setattr(
        rn,
        "normalize_only",
        lambda *_a, **_kw: fake_result(base, height=sk.PARAMETRES.hauteur_min_px / 2),
    )
    r = rn.guarded_skirting(base, image, 0.2, labels, evidence=evidence(), normalized=True)
    assert r.details["fallbackReason"] == "INSUFFICIENT_RESOLUTION"
    np.testing.assert_array_equal(r.masque, base)


def test_anisotropic_normalization_maps_cut_without_adding_floor(monkeypatch):
    def detector(mask, image, _horizon, _labels):
        assert image.shape[:2] == (1067, 1600)
        result = mask.copy()
        result[700:710, 400:800] = False
        return sk.SeparationPlinthe(result, sk.SKIRTING_CONFIDENT, candidat=result)

    monkeypatch.setattr(sk, "separer_plinthe_sure", detector)
    base = np.ones((534, 1200), bool)
    image = np.full((534, 1200, 3), 180, np.uint8)
    r = rn.normalize_only(base, image, 0.2, stability_check=False)
    assert r.details["scaleX"] != r.details["scaleY"]
    assert not r.masque[352, 400] and r.masque[352, 900]
    assert not (r.masque & ~base).any()


def test_config_hash_changes_with_parameters_and_variant():
    assert sr.config_hash() != sr.config_hash(replace(sk.PARAMETRES, tolerance_bord_px=4))
    assert sr.config_hash() != sr.config_hash(normalized=True)


def test_review_candidate_version_and_config_mismatch():
    base, _, _ = inputs()
    candidate = base.copy()
    candidate[50, 20:30] = False
    ctx = sr.review_context(b"photo", base, candidate)
    geo = sr.geometrie_retiree(base, candidate)
    d = sr.DecisionRevue(
        "demo",
        sr.ACCEPTED,
        "2026-11-04",
        "test-only",
        (200, 100),
        "TEST",
        None,
        0,
        geo,
        extra={**ctx, "scope": "test-only"},
    )
    d.candidate_version = "other"
    assert (
        sr.masque_produit(
            "demo", base, base, False, {"demo": d}, context=ctx, allow_test=True
        ).raison
        == "review_ignored:candidate_version"
    )
    d.candidate_version = sr.CANDIDATE_VERSION
    d.extra["skirtingConfigHash"] = "0" * 64
    assert (
        sr.masque_produit(
            "demo", base, base, False, {"demo": d}, context=ctx, allow_test=True
        ).raison
        == "review_ignored:skirtingConfigHash"
    )


def test_multi_hole_edge_single_pixel_and_diagonal_roundtrip():
    base = np.ones((30, 40), bool)
    cand = base.copy()
    cand[:20, :30] = False
    cand[3:7, 3:7] = True
    cand[10:15, 12:18] = True
    cand[25, 35] = False
    cand[26, 36] = False
    np.testing.assert_array_equal(
        sr.appliquer_geometrie(base, sr.geometrie_retiree(base, cand)), cand
    )


def test_no_scene_specific_algorithm_branch():
    text = Path(rn.__file__).read_text(encoding="utf-8-sig")
    for sid in ("petite-piece", "chambre", "salon", "sejour"):
        assert sid not in text


def test_tiny_source_has_explicit_resolution_fallback():
    base = np.ones((6, 8), bool)
    image = np.full((6, 8, 3), 180, np.uint8)
    r = rn.guarded_skirting(
        base, image, 0.2, np.full((6, 8), ADE20K_FLOOR, np.uint8), evidence=evidence()
    )
    assert r.details["fallbackReason"] == "INSUFFICIENT_RESOLUTION"
    np.testing.assert_array_equal(r.masque, base)


def test_candidate_version_is_part_of_config_hash(monkeypatch):
    before = sr.config_hash()
    monkeypatch.setattr(sr, "CANDIDATE_VERSION", "different")
    assert sr.config_hash() != before


def test_human_refusal_overrides_confident_automatic_repeatedly():
    base, _, _ = inputs()
    auto = base.copy()
    auto[50:52] = False
    geo = sr.geometrie_retiree(base, auto)
    ctx = sr.review_context(b"photo", base, auto)
    d = sr.DecisionRevue(
        "demo",
        sr.REJECTED,
        "2026-11-04",
        "test-only",
        (200, 100),
        "SKIRTING_CONFIDENT",
        None,
        0,
        geo,
        extra={**ctx, "scope": "test-only"},
    )
    serialized = sr.exporter_revues({"demo": d})
    for _ in range(3):
        result = sr.masque_produit(
            "demo", base, auto, True, sr.charger_revues(serialized), context=ctx, allow_test=True
        )
        assert result.source == "human" and result.raison == "human-reviewed-rejected"
        np.testing.assert_array_equal(result.masque, base)


def test_demo_cache_invalidates_all_review_inputs(tmp_path, monkeypatch):
    import json

    import cv2

    from app.services.skirting_demo import resolve_demo, scene_baseline

    for folder in ["web/data/scenes", "web/assets/images"]:
        (tmp_path / folder).mkdir(parents=True)
    raw = {
        "id": "demo",
        "image": {"width": 40, "height": 32, "file": "test.png"},
        "camera": {"horizon": 0.2},
        "floorZones": [
            {
                "id": "floor",
                "planeRef": "floor",
                "mask": {
                    "polygon": [
                        {"x": 0, "y": 0},
                        {"x": 1, "y": 0},
                        {"x": 1, "y": 1},
                        {"x": 0, "y": 1},
                    ]
                },
            }
        ],
    }
    scene_file = tmp_path / "web/data/scenes/demo.json"
    scene_file.write_text(json.dumps(raw))
    (tmp_path / "web/data/rooms.json").write_text(
        json.dumps({"scenes": [{"id": "demo", "image": "test.png"}]})
    )
    photo = tmp_path / "web/assets/images/test.png"
    cv2.imwrite(str(photo), np.full((32, 40, 3), 180, np.uint8))
    base = scene_baseline(raw)
    geo = [[[3, 3], [10, 3], [10, 7], [3, 7]]]
    d = sr.DecisionRevue(
        "demo",
        sr.CORRECTED,
        "2026-11-04",
        "test-only",
        (40, 32),
        "TEST_ONLY",
        None,
        0,
        [],
        geo,
        extra={
            **sr.review_context(photo.read_bytes(), base, base),
            "scope": "test-only",
            "manualGeometryHash": sr.geometry_hash(geo),
        },
    )
    file = tmp_path / "review.json"

    def write():
        file.write_text(sr.exporter_revues({"demo": d}))

    def load():
        return resolve_demo("demo", reviews_path=file, root=tmp_path, allow_test=True)

    write()
    assert load()["skirtingReview"]["source"] == "human"
    # Review content changes must invalidate the cached human mask.
    d.extra["manualGeometryHash"] = "0" * 64
    write()
    assert load()["skirtingReview"]["reason"] == "review_ignored:manualGeometryHash"
    d.extra["manualGeometryHash"] = sr.geometry_hash(geo)
    write()
    # A baseline change at equal resolution invalidates review and cache.
    changed = copy.deepcopy(raw)
    changed["floorZones"][0]["mask"]["polygon"][0]["x"] = 0.1
    scene_file.write_text(json.dumps(changed))
    assert load()["skirtingReview"]["reason"] == "review_ignored:baselineMaskHash"
    scene_file.write_text(json.dumps(raw))
    assert load()["skirtingReview"]["source"] == "human"
    # A configuration change invalidates a cached result, not just fresh calls.
    original = sr.config_hash
    with monkeypatch.context() as mp:
        mp.setattr(sr, "config_hash", lambda *_a, **_kw: "a" * 64)
        assert load()["skirtingReview"]["reason"] == "review_ignored:skirtingConfigHash"
    assert sr.config_hash() == original()
    # A candidate-version update cannot reuse the previous entry.
    with monkeypatch.context() as mp:
        mp.setattr(sr, "CANDIDATE_VERSION", "changed-candidate")
        assert load()["skirtingReview"]["reason"] == "review_ignored:candidate_version"
    assert load()["skirtingReview"]["source"] == "human"


def test_explicit_small_valid_polygon_and_out_of_bounds():
    base = np.ones((8, 8), bool)
    tiny = [[[0, 0], [1, 0], [1, 1], [0, 1]]]
    result = sr.appliquer_geometrie(base, tiny)
    assert not result[0, 0]
    assert np.count_nonzero(base != result) == 1
    with pytest.raises(ValueError):
        sr.appliquer_geometrie(base, [[[0, 0], [9, 0], [9, 1], [0, 1]]])


def test_roll_gate_is_consistent_under_anisotropic_resize():
    import math

    a = np.ones((1067, 1600), bool)
    b = np.ones((534, 1200), bool)
    e = evidence()
    e["rollDeg"] = 0.7
    ok, _, diag = rn.horizon_gate(0.2, a, e)
    transformed = dict(e)
    transformed["rollDeg"] = math.degrees(
        math.atan(math.tan(math.radians(0.7)) * (534 / 1067) / (1200 / 1600))
    )
    ok2, _, diag2 = rn.horizon_gate(0.2, b, transformed)
    assert ok == ok2
    assert diag2["rollReferenceDeg"] == pytest.approx(diag["rollReferenceDeg"])


@pytest.mark.parametrize("shape", [(500, 2000), (1400, 1000)])
def test_mixed_axis_resize_antialiases_shrinking_axis(shape):
    import cv2

    h, w = shape
    image = np.random.default_rng(4).integers(0, 256, (h, w, 3), dtype=np.uint8)
    if w > 1600:
        step = cv2.resize(image, (1600, h), interpolation=cv2.INTER_AREA)
    else:
        step = cv2.resize(image, (w, 1067), interpolation=cv2.INTER_AREA)
    expected = cv2.resize(step, (1600, 1067), interpolation=cv2.INTER_LINEAR)
    np.testing.assert_array_equal(rn.reference_rgb(image), expected)


def test_normalized_review_cannot_claim_frozen_algorithm_identity():
    base, _, _ = inputs()
    candidate = base.copy()
    candidate[50, 20:30] = False
    ctx = sr.review_context(b"photo", base, candidate, normalized=True)
    assert ctx["algorithmVersion"] == rn.ALGORITHM_VERSION
    assert ctx["candidateVersion"] == rn.CANDIDATE_VERSION
    d = sr.DecisionRevue(
        "demo",
        sr.ACCEPTED,
        "2026-11-04",
        "test-only",
        (200, 100),
        "TEST",
        None,
        0,
        sr.geometrie_retiree(base, candidate),
        extra={**ctx, "scope": "test-only"},
    )
    assert (
        sr.masque_produit(
            "demo", base, base, False, {"demo": d}, context=ctx, allow_test=True
        ).raison
        == "review_ignored:algorithm"
    )
    d.algorithm_version = rn.ALGORITHM_VERSION
    d.candidate_version = rn.CANDIDATE_VERSION
    assert (
        sr.masque_produit(
            "demo", base, base, False, {"demo": d}, context=ctx, allow_test=True
        ).source
        == "human"
    )


def test_extreme_negative_horizon_is_bounded_without_clamping_valid_negative():
    base, _, _ = inputs()
    assert rn.horizon_gate(-0.2, base, evidence(-0.2))[0]
    ok, reason, details = rn.horizon_gate(-1e6, base, evidence(-1e6))
    assert not ok and reason == "HORIZON_UNUSABLE"
    assert details["reason"] == "all_plausible_bands_exceed_frame"

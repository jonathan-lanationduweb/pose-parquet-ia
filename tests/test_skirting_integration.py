"""Source identity, stale decision rejection and exact topology round trips."""

import numpy as np
import pytest

from app.services import skirting_review as sr


def fixture():
    base = np.ones((32, 40), bool)
    candidate = base.copy()
    candidate[4:8, 5:30] = False
    geo = sr.geometrie_retiree(base, candidate)
    ctx = sr.review_context(b"photo", base, candidate)
    d = sr.DecisionRevue(
        "demo",
        sr.ACCEPTED,
        "2026-11-04",
        "test-only",
        (40, 32),
        "SKIRTING_REVIEW_RECOMMENDED",
        0.3,
        0.04,
        geo,
        extra={**ctx, "scope": "test-only"},
    )
    return base, candidate, ctx, d


def test_exact_donut_isolated_pixels_and_diagonal_contacts():
    base = np.ones((40, 50), bool)
    candidate = base.copy()
    candidate[4:30, 7:40] = False
    candidate[10:22, 15:30] = True
    candidate[34, 2] = False
    candidate[35, 3] = False
    geo = sr.geometrie_retiree(base, candidate)
    result = sr.appliquer_geometrie(base, geo)
    np.testing.assert_array_equal(result, candidate)
    assert sr.mask_hash(result) == sr.mask_hash(candidate)
    d = fixture()[3]
    d.source_resolution = (50, 40)
    d.candidate_geometry = geo
    restored = sr.charger_revues(sr.exporter_revues({"demo": d}))["demo"]
    np.testing.assert_array_equal(
        sr.appliquer_geometrie(base, restored.candidate_geometry), candidate
    )


@pytest.mark.parametrize("field", ["photoHash", "baselineMaskHash", "candidateHash"])
def test_stale_source_falls_back_with_explicit_reason(field):
    base, candidate, ctx, d = fixture()
    d.extra[field] = "0" * 64
    product = sr.masque_produit(
        "demo", base, base, False, {"demo": d}, context=ctx, allow_test=True
    )
    np.testing.assert_array_equal(product.masque, base)
    assert product.raison == "review_ignored:" + field


def test_same_resolution_different_photo_is_refused():
    base, candidate, ctx, d = fixture()
    ctx["photoHash"] = sr.photo_hash(b"other photo")
    assert (
        sr.masque_produit(
            "demo", base, base, False, {"demo": d}, context=ctx, allow_test=True
        ).source
        == "baseline"
    )


def test_import_and_production_refuse_test_decisions():
    base, candidate, ctx, d = fixture()
    assert (
        sr.masque_produit("demo", base, base, False, {"demo": d}, context=ctx).raison
        == "review_ignored:test_only"
    )
    p = sr.masque_produit(
        "demo", base, base, False, {"demo": d}, context=ctx, allow_test=True, user_import=True
    )
    assert p.raison == "user_import_no_review" and p.source == "baseline"


def test_geometry_tampering_and_manual_integrity():
    base, candidate, ctx, d = fixture()
    d.candidate_geometry = [[[0, 0], [4, 0], [4, 4], [0, 4]]]
    p = sr.masque_produit("demo", base, base, False, {"demo": d}, context=ctx, allow_test=True)
    assert p.raison == "review_ignored:candidate_geometry"
    d.decision = sr.CORRECTED
    d.correction_geometry = d.candidate_geometry
    d.extra["manualGeometryHash"] = sr.geometry_hash(d.correction_geometry)
    p = sr.masque_produit("demo", base, base, False, {"demo": d}, context=ctx, allow_test=True)
    assert p.source == "human"
    d.correction_geometry[0][0][0] = 1
    assert (
        sr.masque_produit(
            "demo", base, base, False, {"demo": d}, context=ctx, allow_test=True
        ).raison
        == "review_ignored:manualGeometryHash"
    )


@pytest.mark.parametrize(
    "poly",
    [
        [[0, 0], [float("nan"), 1], [2, 3]],
        [[0, 0], [1, float("inf")], [2, 3]],
        [[0, 0], [-1, 1], [2, 3]],
        [[0, 0], [41, 1], [2, 3]],
        [[0, 0], [1, 1]],
        [[0, 0], [1, 1], [2, 2]],
        [[0, 0], [3, 3], [0, 3], [3, 0]],
        [[0, 0], [3, 0], [3, 3], [0, 0]],
        [[0, 0], ["1", 1], [2, 3]],
    ],
)
def test_bad_polygon_rejected(poly):
    with pytest.raises(ValueError):
        sr.appliquer_geometrie(np.ones((32, 40), bool), [poly])


def test_explicit_hole_retains_floor():
    geo = [
        {
            "outer": [[2, 2], [30, 2], [30, 30], [2, 30]],
            "holes": [[[10, 10], [20, 10], [20, 20], [10, 20]]],
        }
    ]
    mask = sr.appliquer_geometrie(np.ones((32, 40), bool), geo)
    assert mask[10:20, 10:20].all() and not mask[2:10, 2:10].any()


def test_equal_count_is_not_pixel_identity():
    a = np.zeros((10, 10), bool)
    b = a.copy()
    a[1, 1] = True
    b[2, 2] = True
    assert a.sum() == b.sum() and sr.mask_hash(a) != sr.mask_hash(b)


def test_real_demo_resolver_binding_and_test_isolation(tmp_path):
    import json

    import cv2

    from app.services.skirting_demo import resolve_demo, scene_baseline

    for folder in ["web/data/scenes", "web/assets/images"]:
        (tmp_path / folder).mkdir(parents=True)
    raw = {
        "id": "demo",
        "image": {"width": 40, "height": 32, "file": "test.png"},
        "camera": {"horizon": 0.2},
        "light": {"keep": "unchanged"},
        "planes": {"floor": {"keep": "unchanged"}},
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
    (tmp_path / "web/data/rooms.json").write_text(
        json.dumps({"scenes": [{"id": "demo", "image": "test.png"}]})
    )
    (tmp_path / "web/data/scenes/demo.json").write_text(json.dumps(raw))
    image = tmp_path / "web/assets/images/test.png"
    cv2.imwrite(str(image), np.full((32, 40, 3), 180, np.uint8))
    base = scene_baseline(raw)
    geo = [[[4, 4], [10, 4], [10, 8], [4, 8]]]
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
            **sr.review_context(image.read_bytes(), base, base),
            "scope": "test-only",
            "manualGeometryHash": sr.geometry_hash(geo),
        },
    )
    file = tmp_path / "reviews.json"
    file.write_text(sr.exporter_revues({"demo": d}))
    blocked = resolve_demo("demo", reviews_path=file, root=tmp_path)
    assert blocked["skirtingReview"]["reason"] == "review_ignored:test_only"
    allowed = resolve_demo("demo", reviews_path=file, allow_test=True, root=tmp_path)
    assert allowed["skirtingReview"]["source"] == "human"
    assert allowed["skirtingReview"]["sourcePhotoHash"] == sr.photo_hash(image.read_bytes())
    expected = sr.appliquer_geometrie(base, geo)
    np.testing.assert_array_equal(scene_baseline(allowed), expected)
    for key in ["camera", "planes", "light"]:
        assert allowed[key] == raw[key]
    cv2.imwrite(str(image), np.full((32, 40, 3), 181, np.uint8))
    stale = resolve_demo("demo", reviews_path=file, allow_test=True, root=tmp_path)
    assert stale["skirtingReview"]["reason"] == "review_ignored:photoHash"
    assert stale["skirtingReview"]["sourcePhotoHash"] != allowed["skirtingReview"]["sourcePhotoHash"]
    np.testing.assert_array_equal(scene_baseline(stale), base)
    with pytest.raises(KeyError):
        resolve_demo("../demo", root=tmp_path)

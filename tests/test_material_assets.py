"""Material Assets V1 — contract, source priority, true resolution, duplicates, determinism."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from app.services import material_assets as ma

ROOT = Path(__file__).resolve().parents[1]


def wood(h: int = 120, w: int = 480, seed: int = 0) -> np.ndarray:
    """Synthetic board: fine noise + a grain whose frequency/phase/waviness depend on the seed."""
    rng = np.random.default_rng(seed)
    noise = cv2.GaussianBlur(rng.random((h, w)).astype(np.float32), (0, 0), 0.6)
    f, ph = rng.uniform(20, 60), rng.uniform(0, 6.28)
    grain = (
        np.sin(np.linspace(0, f, w)[None, :] + ph + rng.normal(0, 0.3, (h, 1)).cumsum(0) * 0.1)
        * 0.15
    )
    g = np.clip(0.5 + grain + (noise - 0.5) * 0.8, 0, 1)
    return (np.dstack([g * 200, g * 150, g * 90])).astype(np.uint8)


def test_source_priority_and_fallback() -> None:
    assert (
        ma.best_kind(["THUMBNAIL_ONLY", "DERIVED_COLOR_ATLAS", "REPRESENTATIVE_TEXTURE"])
        == "DERIVED_COLOR_ATLAS"
    )
    assert (
        ma.best_kind(["REPRESENTATIVE_TEXTURE", "MANUFACTURER_TEXTURE"]) == "MANUFACTURER_TEXTURE"
    )
    assert ma.best_kind([]) == "NO_USABLE_ASSET"
    with pytest.raises(ValueError):
        ma.kind_rank("HD_TEXTURE")


def test_true_resolution_is_not_file_resolution() -> None:
    img = wood(240, 480)
    assert ma.true_detail_factor(img) == 1.0
    up = cv2.resize(
        cv2.resize(img, (240, 120), interpolation=cv2.INTER_AREA),
        (480, 240),
        interpolation=cv2.INTER_CUBIC,
    )
    assert ma.true_detail_factor(up) <= 0.5  # a 2x upscale keeps half the true detail


def test_detail_and_asset_confidence() -> None:
    assert ma.detail_confidence("DERIVED_COLOR_ATLAS", 0.30) == "LOW"
    assert ma.detail_confidence("OFFICIAL_PRODUCT_TEXTURE", 0.7) == "MEDIUM"
    assert ma.detail_confidence("MANUFACTURER_TEXTURE", 1.5) == "HIGH"
    assert ma.detail_confidence("THUMBNAIL_ONLY", 2.0) == "LOW"
    assert ma.detail_confidence("REPRESENTATIVE_TEXTURE", None, procedural=True) == "MEDIUM"
    assert ma.MICRO_SCALE["LOW"] < ma.MICRO_SCALE["MEDIUM"] == 1.0
    assert ma.asset_confidence("MANUFACTURER_TEXTURE", 1.2, "orthographic", 8) == "HIGH"
    assert (
        ma.asset_confidence("DERIVED_COLOR_ATLAS", 0.3, "ambiance", 9) == "LOW"
    )  # room photo stays LOW


def test_duplicate_detection() -> None:
    a, b = wood(seed=1), wood(seed=2)
    hashes = {"A": ma.phash(a), "A2": ma.phash(a.copy()), "B": ma.phash(b[:, ::-1])}
    sha = {"A": "x", "A2": "x", "B": "y"}
    g = ma.duplicate_groups(hashes, sha)
    assert ["A", "A2"] in g["exact"] and ["A", "A2"] in g["near"]
    assert all("B" not in grp for grp in g["exact"])


def test_synthetic_variants_are_not_real_variants() -> None:
    s = wood(60, 400, seed=3)
    fake = [
        s,
        s[:, ::-1],
        s[::-1],
        np.clip(s.astype(int) + 12, 0, 255).astype(np.uint8),
    ]  # flip/flip/brightness
    assert ma.real_variants(fake)["realVariants"] == 1
    real = [wood(60, 400, seed=k) for k in range(4)]
    assert ma.real_variants(real)["realVariants"] == 4


def test_seam_scores() -> None:
    tileable = np.tile(np.linspace(0, 255, 64, dtype=np.uint8)[None, :, None], (32, 1, 3))
    wrap = np.concatenate([tileable, tileable[:, ::-1]], 1)
    assert (
        ma.seam_scores(wrap)["horizontalSeamScore"]
        < ma.seam_scores(tileable)["horizontalSeamScore"]
    )


def entry(**kw: object) -> dict[str, Any]:
    base: dict[str, Any] = {
        "kind": "DERIVED_COLOR_ATLAS",
        "asset_conf": "LOW",
        "detail_conf": "LOW",
        "width_mm": 150,
        "length_mm": 1900,
        "provenance": {},
        "variants": {"realSourceVariants": 7},
        "score": 57,
        "scores": {},
    }
    base.update(kw)
    alb = {
        "url": "a.webp",
        "sha256": "ab" * 32,
        "fileWidth": 818,
        "fileHeight": 630,
        "trueDetailWidth": 414,
        "trueDetailHeight": 319,
    }
    return ma.asset_entry("P1", albedo=alb if base.pop("with_albedo", True) else None, **base)


def test_contract_and_hash_invalidation() -> None:
    e = entry()
    assert ma.validate_entry(e) == []
    assert (
        e["maps"]["normal"] is None
        and e["maps"]["roughness"] is None
        and e["maps"]["height"] is None
    )
    assert e["microNormalScale"] == 0.5 and e["flags"] == [ma.LOW_QUALITY_FLAG]
    e2 = entry()
    assert e2["hash"] == e["hash"]  # deterministic
    alb = dict(e["maps"]["albedo"], sha256="cd" * 32)
    e3 = ma.asset_entry(
        "P1",
        kind="DERIVED_COLOR_ATLAS",
        asset_conf="LOW",
        detail_conf="LOW",
        albedo=alb,
        width_mm=150,
        length_mm=1900,
        provenance={},
        variants={},
        score=57,
        scores={},
    )
    assert e3["hash"] != e["hash"]  # new pixels -> cache invalidated
    fb = entry(with_albedo=False, kind="REPRESENTATIVE_TEXTURE", detail_conf="MEDIUM")
    assert fb["fallback"] and fb["microNormalScale"] == 1.0


def test_contract_rejects_fake_maps_and_fake_detail() -> None:
    e = entry()
    e["maps"]["normal"] = {"url": "normal.png"}
    assert any("normal" in x for x in ma.validate_entry(e))
    e = entry()
    e["maps"]["albedo"]["trueDetailWidth"] = 4096
    assert "true detail larger than file" in ma.validate_entry(e)


def test_built_manifest_is_valid_and_honest() -> None:
    path = ROOT / "web/data/material-assets-v1/manifest.json"
    if not path.exists():
        pytest.skip("manifest not built")
    m = json.loads(path.read_text(encoding="utf-8"))
    assert m["version"] == ma.VERSION
    for pid, e in m["assets"].items():
        assert ma.validate_entry(e) == [], pid
        alb = e["maps"]["albedo"]
        if alb:
            assert alb["trueDetailWidth"] <= alb["fileWidth"]
    # Facts of this lot: no manufacturer map, nothing above LOW asset confidence.
    assert not any(
        e["maps"][s] for e in m["assets"].values() for s in ("normal", "roughness", "height")
    )
    assert m["assets"]["CHENF39031"]["fallback"] is True
    assert m["assets"]["CHENF36014"]["maps"]["albedo"]["truePxPerMm"] == pytest.approx(0.304)


def test_marker_flag_off_by_default() -> None:
    from app.core.config import Settings
    from app.services.realism_maps import material_response_marker

    assert Settings().material_assets_v1 is False
    assert "materialAssets" not in material_response_marker()
    assert material_response_marker(material_assets=True)["materialAssets"] is True

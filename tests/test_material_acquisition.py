"""Material Data Acquisition V1 — intake, checks, extraction, atlas, manifest.

Synthetic fixtures only.

The fixtures below are generated TEST images (never written into product assets)."""

from __future__ import annotations

import io
import json
import os
import stat
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from PIL import Image

from app.services import material_acquisition as acq
from scripts import material_acquisition as m

PID = "CHENF39031"  # real catalogue id (190 x 1900 mm); everything is written under tmp_path


def boards_image(n: int = 6, board_px: int = 90, length_px: int = 900, seed: int = 0) -> np.ndarray:
    """n distinct synthetic boards side by side (vertical), 3-px dark joints between them."""
    rng = np.random.default_rng(seed)
    cols = []
    for _ in range(n):
        f, ph = rng.uniform(8, 30), rng.uniform(0, 6.28)
        y = np.linspace(0, f, length_px)[:, None]
        grain = np.sin(y + ph + rng.normal(0, 0.4, (1, board_px)).cumsum(1) * 0.05) * 0.12
        noise = cv2.GaussianBlur(rng.random((length_px, board_px)).astype(np.float32), (0, 0), 0.7)
        g = np.clip(0.55 + 0.08 * rng.normal() + grain + (noise - 0.5) * 0.5, 0, 1)
        board = np.dstack([g * 205, g * 150, g * 95]).astype(np.uint8)
        board[:, :2] = 35
        board[:, -1:] = 35
        cols.append(board)
    return np.hstack(cols)


def jpeg_bytes(rgb: np.ndarray, quality: int = 95, exif: bool = True) -> bytes:
    buf = io.BytesIO()
    img = Image.fromarray(rgb)
    if exif:
        ex = Image.Exif()
        ex[0x010F] = "TestCam"  # Make
        img.save(buf, "JPEG", quality=quality, exif=ex)
    else:
        img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


@pytest.fixture()
def paths(tmp_path: Path) -> m.Paths:
    return m.Paths(
        intake=tmp_path / "intake",
        web_assets=tmp_path / "web_assets",
        data=tmp_path / "data",
        manifest_out=tmp_path / "manifest",
    )


FULL = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]


def ingest_and_frame(
    paths: m.Paths, rgb: np.ndarray, boards: int, **kw: Any
) -> tuple[str, dict[str, Any]]:
    rec = m.ingest(
        paths,
        PID,
        "albedo-01.jpg",
        jpeg_bytes(rgb),
        capture_type="ALBEDO_REFERENCE",
        source_type=kw.pop("source", "CONTROLLED_PHOTO"),
    )
    r = m.frame(paths, PID, rec["sourceId"], FULL, boards=boards, **kw)
    return rec["sourceId"], r


def test_raw_source_immutable_and_hashed(paths: m.Paths) -> None:
    data = jpeg_bytes(boards_image())
    rec = m.ingest(
        paths,
        PID,
        "albedo-01.jpg",
        data,
        capture_type="ALBEDO_REFERENCE",
        source_type="CONTROLLED_PHOTO",
    )
    d = paths.intake / PID
    stored = d / rec["storedAs"]
    assert rec["originalHash"] == acq.sha256_bytes(data) == acq.sha256_bytes(stored.read_bytes())
    assert not os.access(stored, os.W_OK)  # read-only original
    assert acq.verify_raw(d, rec)
    with pytest.raises(FileExistsError, match="EXACT_DUPLICATE"):
        m.ingest(
            paths,
            PID,
            "copie.jpg",
            data,
            capture_type="ALBEDO_REFERENCE",
            source_type="CONTROLLED_PHOTO",
        )
    stored.chmod(stat.S_IWRITE | stat.S_IREAD)
    stored.write_bytes(data + b"x")
    assert not acq.verify_raw(d, rec)  # tampering is detected
    with pytest.raises(RuntimeError, match="hash"):
        m.working(paths, PID, rec["sourceId"])


def test_unsupported_and_metadata_validation(paths: m.Paths) -> None:
    with pytest.raises(ValueError):
        m.ingest(
            paths,
            PID,
            "x.gif",
            b"GIF89a\x01\x00",
            capture_type="ALBEDO_REFERENCE",
            source_type="CONTROLLED_PHOTO",
        )
    with pytest.raises(ValueError):
        m.ingest(
            paths,
            PID,
            "a.jpg",
            jpeg_bytes(boards_image()),
            capture_type="SELFIE",
            source_type="CONTROLLED_PHOTO",
        )
    meta = acq.empty_metadata(PID)
    assert any("boardWidthMm" in e for e in acq.validate_metadata(meta))
    meta.update(boardWidthMm=190, boardLengthMm=1900)
    assert acq.validate_metadata(meta) == []
    meta["sources"] = [
        {
            "sourceId": "x",
            "captureType": "ALBEDO_REFERENCE",
            "sourceType": "WHATSAPP",
            "originalHash": "0" * 64,
            "width": 1,
            "height": 1,
        }
    ]
    assert acq.validate_metadata(meta) == ["x: sourceType"]


def test_px_per_mm_and_classification() -> None:
    assert acq.px_per_mm(2850, 1140) == 2.5
    assert acq.px_per_mm(100, None) is None
    assert [acq.classify_ppm(v) for v in (0.3, 0.5, 0.99, 1.0, 1.99, 2.0, 3.1)] == [
        "VERY_LOW",
        "LOW",
        "LOW",
        "GOOD",
        "GOOD",
        "HIGH",
        "HIGH",
    ]


def test_rectification_deterministic_and_never_upscaled() -> None:
    img = boards_image(4, 80, 600)
    quad = [[0.1, 0.05], [0.9, 0.0], [1.0, 1.0], [0.0, 0.95]]
    a, ia = acq.rectify(img, quad)
    b, _ = acq.rectify(img, quad)
    assert np.array_equal(a, b)
    q = acq.quad_px(quad, img.shape[1], img.shape[0])
    assert a.shape[1] <= min(np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[2] - q[3])) + 1
    assert a.shape[0] <= min(np.linalg.norm(q[3] - q[0]), np.linalg.norm(q[2] - q[1])) + 1
    assert ia["perspectiveDeviationDeg"] > 3
    _, flat = acq.rectify(img, FULL)
    assert flat["perspectiveDeviationDeg"] == 0


def test_quality_checks_flag_problems() -> None:
    img = boards_image()
    facts = {"format": "JPEG", "jpegQuality": 70, "exif": {"hasExif": False}}
    burnt = img.copy()
    burnt[: img.shape[0] // 4] = 255
    c = acq.quality_checks(
        burnt, burnt, facts, visible_width_mm=1140, visible_length_mm=1900, quad_deviation=12.0
    )
    assert c["exposure"]["status"] == "FAIL"
    assert (
        c["perspective"]["status"] == "WARNING"
        and "SOURCE_NOT_ORTHOGRAPHIC" in c["perspective"]["message"]
    )
    assert c["compression"]["status"] == "WARNING"
    assert c["truePixelsPerMm"]["value"]["class"] == "VERY_LOW"
    blurred = cv2.GaussianBlur(img, (0, 0), 6)
    assert (
        acq.quality_checks(
            blurred, blurred, facts, visible_width_mm=None, visible_length_mm=None, quad_deviation=0
        )["blur"]["status"]
        == "WARNING"
    )


def test_board_candidates_find_real_joints() -> None:
    img = boards_image(6, 90, 900)
    cand = acq.board_candidates(img, 90)
    xs = [b["x"] for b in cand["boundaries"]]
    assert len(xs) == 7 and cand["status"] == "AUTO_CANDIDATE"
    for k, x in enumerate(xs[1:-1], start=1):
        assert abs(x - 90 * k) <= 3


def test_board_crop_and_duplicates() -> None:
    img = boards_image(4, 90, 600)
    xs = [0, 90, 180, 270, 360]
    a = acq.crop_boards(img, xs, ppm=1.0, product_id=PID, source_id="s1")
    b = acq.crop_boards(img, xs, ppm=1.0, product_id=PID, source_id="s1")
    assert [v["sha256"] for v in a] == [v["sha256"] for v in b]
    assert a[0]["physicalMm"] == [90.0, 600.0] and a[0]["truePixelResolution"] == [90, 600]
    assert acq.compare_variants(a) == []  # 4 different boards
    twin = acq.crop_boards(img, [0, 90], ppm=1.0, product_id=PID, source_id="s2")[0]
    flipped = dict(
        twin,
        variantId="flip",
        sha256="other",
        pixels=np.clip(twin["pixels"][::-1].astype(int) + 10, 0, 255).astype(np.uint8),
    )
    kinds = {f["kind"] for f in acq.compare_variants([a[0], twin, flipped])}
    assert kinds == {"EXACT_DUPLICATE", "NEAR_DUPLICATE"}


def test_atlas_deterministic_and_no_upscale() -> None:
    img = boards_image(5, 100, 800)
    v = acq.crop_boards(img, [0, 100, 200, 300, 400, 500], ppm=2.0, product_id=PID, source_id="s")
    a1, r1, p1 = acq.pack_atlas(v, None)
    a2, _, _ = acq.pack_atlas(v, None)
    assert np.array_equal(a1, a2) and acq.encode_webp(a1) == acq.encode_webp(a2)
    assert p1 == 2.0 and a1.shape[1] == 800 and len(r1) == 5  # true detail kept in the master
    a3, r3, p3 = acq.pack_atlas(v, 1.0)  # runtime cap: down-sampled only
    assert p3 == 1.0 and a3.shape[1] == 400
    a4, _, p4 = acq.pack_atlas(v, 8.0)  # a cap ABOVE the source never upscales
    assert p4 == 2.0 and a4.shape == a1.shape
    assert all(r["h"] <= 100 and r["w"] <= 800 for r in r1)


def test_thumbnail_324_never_exceeds_its_true_detail(paths: m.Paths) -> None:
    """Source 324x324 -> no step may claim more than 324x324 of true detail."""
    thumb = cv2.resize(boards_image(4, 90, 900), (324, 324), interpolation=cv2.INTER_AREA)
    sid, r = ingest_and_frame(paths, thumb, 4, source="LEGACY_PRODUCT_PHOTO", full_length=False)
    m.review_boards(paths, PID, sid, r["xs"])
    e = m.build(paths, PID)
    for k in ("master", "runtime", "mobile"):
        assert e[k]["width"] <= 324 and e[k]["height"] <= 324
        assert e[k]["width"] * e[k]["height"] <= 324 * 324
    entry = json.loads((paths.manifest_out / "manifest.json").read_text(encoding="utf-8"))[
        "assets"
    ][PID]
    alb = entry["maps"]["albedo"]
    assert alb["trueDetailWidth"] <= 324 and alb["trueDetailHeight"] <= 324
    assert (
        entry["assetConfidence"] == "LOW" and entry["sourceKind"] == "DERIVED_COLOR_ATLAS"
    )  # legacy != controlled


def test_controlled_build_updates_manifest_with_provenance(paths: m.Paths) -> None:
    sid, r = ingest_and_frame(paths, boards_image(6, 90, 900), 6)
    with pytest.raises(ValueError, match="HUMAN_REVIEWED"):
        m.build(paths, PID)  # candidates alone are never truth
    m.review_boards(paths, PID, sid, r["xs"])
    e1 = m.build(paths, PID)
    e2 = m.build(paths, PID)
    assert (
        e1["runtime"]["sha256"] == e2["runtime"]["sha256"]
    )  # same source + annotations -> same atlas
    assert e1["sourceKind"] == "CONTROLLED_PRODUCT_TEXTURE" and e1["realVariants"] == 6
    assert e1["boardWidthCheck"]["status"] == "PASS"
    man = json.loads((paths.manifest_out / "manifest.json").read_text(encoding="utf-8"))["assets"]
    entry = man[PID]
    assert entry["sourceKind"] == "CONTROLLED_PRODUCT_TEXTURE" and not entry["fallback"]
    assert entry["maps"]["normal"] is None and entry["maps"]["roughness"] is None  # never generated
    assert entry["microNormalScale"] == acq.MICRO_SCALE[entry["detailConfidence"]]
    # "Where do these pixels come from?" -> every atlas row maps to a variant of a hashed original
    definition = json.loads((paths.data / f"{PID}.json").read_text(encoding="utf-8"))
    origins = {s["sourceId"]: s["originalHash"] for s in definition["provenance"]["sources"]}
    variants = {v["variantId"]: v for v in definition["provenance"]["variants"]}
    rows = json.loads((paths.data / "index.json").read_text(encoding="utf-8"))["products"][PID][
        "runtime"
    ]
    assert rows["url"].endswith("atlas.webp")
    for v in variants.values():
        assert len(origins[v["sourceId"]]) == 64 and v["rect"] and v["sha256"]
    assert man["CHENF36014"]["sourceKind"] == "DERIVED_COLOR_ATLAS"  # other products untouched
    rt = json.loads((paths.manifest_out / "runtime.json").read_text(encoding="utf-8"))["assets"][
        PID
    ]
    assert rt["k"] == "CONTROLLED_PRODUCT_TEXTURE" and rt["u"] == entry["maps"]["albedo"]["url"]


def test_fail_checks_block_build_unless_accepted(paths: m.Paths) -> None:
    img = boards_image(4, 90, 900)
    img[:300] = 255  # burnt highlights
    sid, r = ingest_and_frame(paths, img, 4, full_length=False)
    assert r["checks"]["exposure"]["status"] == "FAIL"
    m.review_boards(paths, PID, sid, r["xs"])
    with pytest.raises(ValueError, match="FAIL"):
        m.build(paths, PID)
    assert m.build(paths, PID, accept_fail=True)["assetConfidence"] in ("LOW", "MEDIUM")


def test_confidence_policy() -> None:
    kw: dict[str, Any] = {
        "orthographic": True,
        "diffuse": True,
        "real_variants": 6,
        "reviewed": True,
    }
    assert acq.confidence("CONTROLLED_PHOTO", 2.4, **kw) == "HIGH"
    assert acq.confidence("CONTROLLED_PHOTO", 1.3, **kw) == "MEDIUM"
    assert acq.confidence("CONTROLLED_PHOTO", 0.8, **kw) == "LOW"
    assert acq.confidence("LEGACY_PRODUCT_PHOTO", 3.0, **kw) == "LOW"
    assert acq.confidence("CONTROLLED_PHOTO", 2.4, **dict(kw, reviewed=False)) == "LOW"
    assert acq.confidence("CONTROLLED_PHOTO", 2.4, **dict(kw, real_variants=2)) == "LOW"
    assert acq.MICRO_SCALE == {"HIGH": 1.0, "MEDIUM": 0.75, "LOW": 0.5}
    assert acq.KIND_OF_SOURCE["CONTROLLED_PHOTO"] != "MANUFACTURER_TEXTURE"


def test_board_width_mismatch_detected() -> None:
    img = boards_image(4, 90, 600)
    v = acq.crop_boards(
        img, [0, 180, 270, 360], ppm=1.0, product_id=PID, source_id="s"
    )  # first strip = 2 boards
    chk = acq.board_width_check(v, 90)
    assert chk["status"] == "WARNING" and "BOARD_WIDTH_MISMATCH" in chk["message"]


def test_master_keeps_true_detail_beyond_runtime_limit() -> None:
    """A long 2.5 px/mm board (4750 px) stays whole in the master; only runtime is capped."""
    strip = np.full((4750, 60, 3), 128, np.uint8)
    strip[::7] = 90
    v = [{"variantId": "v1", "truePxPerMm": 2.5, "pixels": strip, "sha256": "x"}]
    master, _, p_master = acq.pack_atlas(v, None, acq.MASTER_MAX_SIDE)
    runtime, _, p_rt = acq.pack_atlas(v, acq.RUNTIME_MAX_PPM)
    assert master.shape[1] == 4750 and p_master == 2.5
    assert runtime.shape[1] == 1900 and p_rt == 1.0


def test_illumination_check_separates_light_from_wood_variation() -> None:
    g = cv2.cvtColor(boards_image(6, 90, 900, seed=3), cv2.COLOR_RGB2GRAY)
    natural = acq.illumination_ratio(g)
    assert (
        natural["along"] <= 1.25 and natural["across"] <= 1.6
    )  # board-to-board colour is not light
    falloff = (g * np.linspace(0.65, 1, g.shape[0])[:, None]).astype(np.uint8)
    assert acq.illumination_ratio(falloff)["along"] > 1.25

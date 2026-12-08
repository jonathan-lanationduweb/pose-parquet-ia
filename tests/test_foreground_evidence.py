"""Foreground Evidence V1 — object evidence kept from the tiled pass, carved by the photo."""

from __future__ import annotations

import inspect
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.core.config import Settings
from app.services.foreground_evidence import (
    carve,
    evidence_blobs,
    recover_foreground,
    tiled_object_votes,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/foreground_evidence_petite_piece.npz"
H, W = 120, 120
FLOOR_RGB = (176, 104, 52)  # orange wood


def floor_scene(seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Textured orange floor with parquet joints (darker, same hue) every 30 px."""
    rng = np.random.default_rng(seed)
    img = np.empty((H, W, 3), np.float32)
    img[:] = FLOOR_RGB
    img += rng.normal(0, 4, (H, W, 1))
    support = np.ones((H, W), bool)
    return img, support


def joints(img: np.ndarray) -> np.ndarray:
    out = img.copy()
    for y in range(15, H, 30):
        out[y : y + 2] *= 0.72  # darker, same hue: a parquet joint
    return out


def u8(img: np.ndarray) -> np.ndarray:
    return np.clip(img, 0, 255).astype(np.uint8)


def leg_case() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Upper part of a dark leg is already foreground; its lower part is missing (floor)."""
    img, support = floor_scene()
    img = joints(img)
    img[10:100, 58:62] = (40, 32, 30)  # thin dark leg, 4 px
    semantic = np.zeros((H, W), bool)
    semantic[10:50, 58:62] = True
    foreground = semantic.copy()
    support[10:50, 58:62] = False  # semantic object not in the floor support
    votes = np.zeros((H, W), np.float32)
    votes[40:104, 52:68] = 0.9  # tiled top1 OBJECT region (coarse)
    return u8(img), support, semantic, foreground, votes


def test_flag_off_by_default() -> None:
    s = Settings()
    assert s.foreground_evidence_v1 is False
    assert s.foreground_evidence_scale == 1.0


def test_build_scene_default_has_no_votes() -> None:
    from app.services.floor_scene import build_experimental_scene

    p = inspect.signature(build_experimental_scene).parameters["object_votes"]
    assert p.default is None


def test_leg_recovered_inside_blob_only() -> None:
    img, support, semantic, fg, votes = leg_case()
    added, rep = recover_foreground(img, support, semantic, fg, votes)
    leg = np.zeros((H, W), bool)
    leg[50:100, 58:62] = True
    assert (added & leg).sum() >= 0.8 * leg.sum()
    # the coarse blob is NOT transferred: no halo of old floor around the leg
    halo = (votes > 0) & ~(cv2.dilate(leg.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
    assert int((added & halo).sum()) == 0
    assert rep["addedPixels"] == int(added.sum())


def test_semantic_core_retained_never_removed() -> None:
    img, support, semantic, fg, votes = leg_case()
    added, _ = recover_foreground(img, support, semantic, fg, votes)
    assert not (added & fg).any()  # only additions: the existing foreground is untouched
    assert not (added & ~support).any()


def test_shadow_stays_floor() -> None:
    img, support, semantic, fg, votes = leg_case()
    f = img.astype(np.float32)
    f[96:110, 62:80] *= 0.55  # contact shadow: darker, same hue and chroma ratio
    added, _ = recover_foreground(u8(f), support, semantic, fg, votes)
    assert int(added[96:110, 63:80].sum()) == 0


def test_joint_stays_floor() -> None:
    img, support, semantic, fg, votes = leg_case()
    added, _ = recover_foreground(img, support, semantic, fg, votes)
    joint = np.zeros((H, W), bool)
    for y in range(15, H, 30):
        joint[y : y + 2] = True
    joint[:, 56:64] = False  # the leg itself crosses the joints
    assert int((added & joint).sum()) == 0


def test_weak_or_uncertain_votes_not_promoted() -> None:
    img, support, semantic, fg, votes = leg_case()
    for v in (0.2, 0.45):  # weak top2-like share, strong but not majority: never a certain object
        added, _ = recover_foreground(img, support, semantic, fg, np.where(votes > 0, v, 0))
        assert not added.any()


def test_blob_not_connected_to_evidence_adds_nothing() -> None:
    img, support, semantic, fg, votes = leg_case()
    empty = np.zeros_like(semantic)
    added, _ = recover_foreground(img, support, empty, empty, votes)
    assert not added.any()
    assert not evidence_blobs(votes, support, empty).any()


def test_carve_requires_blob() -> None:
    img, support, semantic, fg, _ = leg_case()
    assert not carve(img, np.zeros((H, W), bool), support, semantic | fg).any()


def test_tiled_votes_use_top1_object_labels_only() -> None:
    img, support = floor_scene()
    floor = np.zeros((300, 400), bool)
    floor[100:, :] = True
    calls: list[tuple[int, ...]] = []

    def classes(tile: np.ndarray) -> np.ndarray:
        calls.append(tile.shape)
        lab = np.full(tile.shape[:2], 3, np.int32)  # floor
        lab[:, :20] = 19  # chair
        lab[:, 20:40] = 28  # rug: own policy, never a vote
        return lab

    rgb = np.zeros((300, 400, 3), np.uint8)
    votes, info = tiled_object_votes(rgb, floor, classes, scale=1.0)
    assert info["tiles"] == len(calls) > 0
    assert votes.dtype == np.float32 and votes.min() >= 0.0 and votes.max() <= 1.0
    assert all(s == (352, 512, 3) or s[:2] == (352, 512) for s in calls)
    assert float(votes.max()) > 0.5


def test_tiled_votes_empty_floor() -> None:
    votes, info = tiled_object_votes(
        np.zeros((50, 50, 3), np.uint8), np.zeros((50, 50), bool), lambda t: t[..., 0]
    )
    assert info["tiles"] == 0 and not votes.any()


def test_report_is_compact_scalars_no_scores() -> None:
    img, support, semantic, fg, votes = leg_case()
    _, rep = recover_foreground(img, support, semantic, fg, votes)
    assert set(rep) == {"blobPixels", "addedPixels", "ms"}
    assert all(isinstance(v, int | float) for v in rep.values())


@pytest.mark.skipif(not FIXTURE.exists(), reason="fixture missing")
def test_p4_p1_regression_fixture() -> None:
    """Same-run inputs (petite-piece demo photo): P1 recovered, P4/P5 unchanged, no floor halo."""
    d = np.load(FIXTURE)
    x0, y0 = (int(v) for v in d["origin"])
    added, _ = recover_foreground(
        d["img"], d["sup"], d["sem"], d["fg"], d["votes"].astype(np.float32)
    )

    def box(b: list[int]) -> np.ndarray:
        return np.asarray(added[b[1] - y0 : b[3] - y0, b[0] - x0 : b[2] - x0])

    p1 = box([610, 880, 690, 1040])
    assert p1.sum() >= 400  # the lower part of the front-right leg (missing in CURRENT)
    # P4: dark leg on dark floor: colour cannot separate it, nothing may be invented
    assert box([705, 820, 755, 935]).sum() <= 5
    # P5: only a 1-px line along the leg itself (approxGT: 0 floor pixel), no blob transfer
    assert box([605, 820, 640, 895]).sum() <= 30


def test_no_logits_in_scene_payload() -> None:
    from app.schemas.scene_data import SceneData

    names = " ".join(SceneData.model_fields).lower()
    for word in ("logit", "score", "vote", "evidence"):
        assert word not in names

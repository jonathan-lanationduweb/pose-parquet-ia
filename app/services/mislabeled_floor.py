"""Mislabeled Floor Release V1 (flag `PPAI_MISLABELED_FLOOR_RELEASE_V1`).

The segmentation model sometimes names a patch of bright floor at the bottom of the photo as a
piece of furniture (measured: sunlit planks under a nursery rug called "table"). Such a patch is
given back to the floor only if the PHOTO says it is the same surface as the visible floor:

* it carries any label but a rug or a vertical surface (a rug keeps its parquet-free area) — the label itself is not
  trusted: the same planks were called "table" on one encoding and "railing" on another;
* it lies below the top of the floor support and touches the bottom edge of the photo;
* its junction with the visible floor is not a photo contour (no gradient ridge, no luminance
  or chromaticity step) — a real object always ends on an edge where it occludes the floor;
* its colour and its texture match the visible floor's.

No new inference; costs nothing when no component qualifies.
"""

from __future__ import annotations

import cv2
import numpy as np

from app.services.room_layout_evidence import STRUCTURAL
from app.services.photo_mask_refiner import CONTOUR_RATIO, STEP_CHROMA, STEP_LUM

MIN_FRAC = 0.002          # of the photo
MIN_JUNCTION_FRAC = 0.10  # of the component outline touching the visible floor
COLOUR_CHROMA = 2.5       # median chromaticity distance to the visible floor (1/100 of rgb)
TEXTURE_RATIO = 2.0       # median gradient within [1/2, 2] x the visible floor's
RUG = 28
# Vertical surfaces are never floor, even when a light wooden door reaches the bottom edge with
# the floor's colour (measured: corridor sliding door). Wall, building, sky, ceiling, window,
# door, curtain, painting, mirror, column, screen door, blind.
VERTICAL = STRUCTURAL + (2, 5, 18, 22, 27, 58, 63)


def release_mislabeled_floor(
    image_rgb: np.ndarray, support: np.ndarray, visible: np.ndarray, labels: np.ndarray
) -> tuple[np.ndarray, list[dict]]:
    shape = support.shape
    released = np.zeros(shape, bool)
    report: list[dict] = []
    if labels is None or labels.shape != shape or image_rgb.shape[:2] != shape or not visible.any():
        return released, report
    # Any label but a rug: the same planks are called "table" on one encoding of a photo and
    # "railing" (outside the support) on a recompressed copy. The photo tests below decide.
    rows = np.flatnonzero(support.any(1) | visible.any(1))
    below = np.zeros(shape, bool)
    below[rows[0]:] = True
    candidates = below & ~visible & ~np.isin(labels, (RUG,) + VERTICAL)
    if not candidates.any():
        return released, report
    radius = max(8, min(24, round(max(shape) / 64)))
    gray = cv2.GaussianBlur(cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY).astype(np.float32), (0, 0), 1.5)
    gradient = np.hypot(cv2.Sobel(gray, cv2.CV_32F, 1, 0), cv2.Sobel(gray, cv2.CV_32F, 0, 1))
    pixels = image_rgb.astype(np.float32) + 1.0
    total = pixels.sum(2)
    chroma = pixels / total[..., None]
    floor_lum = float(np.median(total[visible]))
    floor_chroma = np.median(chroma[visible], 0)
    floor_texture = max(1.0, float(np.median(gradient[visible])))
    ring = np.ones((2 * radius + 1, 2 * radius + 1), np.uint8)
    for label in np.unique(labels[candidates]):
        count, comps, stats, _ = cv2.connectedComponentsWithStats(
            (candidates & (labels == label)).astype(np.uint8), connectivity=8
        )
        for index in range(1, count):
            if stats[index][4] < MIN_FRAC * support.size:
                continue
            comp = comps == index
            if not comp[-2:].any():
                continue  # floor seen from above reaches the bottom edge of the photo
            edge = cv2.dilate(comp.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) & ~comp
            junction = edge & visible
            if junction.sum() < 20 or junction.sum() < MIN_JUNCTION_FRAC * edge.sum():
                continue
            near = visible & cv2.dilate(comp.astype(np.uint8), ring).astype(bool)
            local_texture = max(1.0, float(np.median(gradient[near])))
            band = cv2.dilate(junction.astype(np.uint8), ring).astype(bool)
            inside, outside = band & comp, band & visible
            if inside.sum() < 20 or outside.sum() < 20:
                continue
            grad_ratio = float(np.median(gradient[junction])) / local_texture
            lum_step = float(np.median(total[inside]) / np.median(total[outside]))
            chroma_step = float(np.linalg.norm(np.median(chroma[inside], 0) - np.median(chroma[outside], 0))) * 100
            colour = float(np.linalg.norm(np.median(chroma[comp], 0) - floor_chroma)) * 100
            lum = float(np.median(total[comp])) / floor_lum
            texture = max(1.0, float(np.median(gradient[comp]))) / floor_texture
            ok = (
                grad_ratio <= CONTOUR_RATIO
                and 1 / STEP_LUM <= lum_step <= STEP_LUM
                and chroma_step <= STEP_CHROMA
                and colour <= COLOUR_CHROMA
                and 1 / STEP_LUM <= lum <= STEP_LUM
                and 1 / TEXTURE_RATIO <= texture <= TEXTURE_RATIO
            )
            report.append({
                "label": int(label), "pixels": int(stats[index][4]), "released": ok,
                "gradRatio": round(grad_ratio, 2), "lumStep": round(lum_step, 3),
                "chromaStep": round(chroma_step, 2), "colour": round(colour, 2),
                "lum": round(lum, 3), "texture": round(texture, 2),
            })
            if ok:
                released |= comp
    return released, report


# Edge Rug Release V1 (flag `PPAI_EDGE_RUG_RELEASE_V1`), product decision of 07/12: a rug cut by
# the bottom edge of the photo, reduced to a thin band, gets the parquet; a whole rug stays.
EDGE_RUG_MAX_HEIGHT = 0.07   # of the photo height (cut rugs measured 3.5-4.5 %, half a split rug 11 %)
EDGE_RUG_CLIPPED = 0.5       # bottom-row contact / component width: the frame cuts it


def release_edge_rug(support: np.ndarray, visible: np.ndarray, labels: np.ndarray) -> tuple[np.ndarray, list[dict]]:
    shape = support.shape
    released = np.zeros(shape, bool)
    report: list[dict] = []
    if labels is None or labels.shape != shape or not visible.any():
        return released, report
    rug = (labels == RUG) & ~visible
    if not rug[-2:].any():
        return released, report
    # Pieces of one rug split by a bed or legs are measured together: half a rug is not a sliver.
    k = max(5, round(max(shape) * 0.03)) | 1
    merged = cv2.dilate((labels == RUG).astype(np.uint8), np.ones((k, k), np.uint8))
    count, groups, _, _ = cv2.connectedComponentsWithStats(merged, connectivity=8)
    for index in range(1, count):
        comp = (groups == index) & rug
        ys, xs = np.nonzero((groups == index) & (labels == RUG))
        if comp.sum() < 50 or not comp[-2:].any():
            continue
        area = int(comp.sum())
        h, w = int(ys.max() - ys.min() + 1), int(xs.max() - xs.min() + 1)
        contact = int(comp[-2:].any(0).sum())
        edge = cv2.dilate(comp.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) & ~comp
        junction = int((edge & visible).sum())
        ok = h <= EDGE_RUG_MAX_HEIGHT * shape[0] and contact >= EDGE_RUG_CLIPPED * w and junction >= 20
        report.append({"pixels": area, "heightFrac": round(h / shape[0], 3),
                       "clipped": round(contact / max(1, w), 2), "junction": junction, "released": ok})
        if ok:
            released |= comp
    return released, report


# Floor Speck Release V1 (flag `PPAI_FLOOR_SPECK_RELEASE_V1`): small blobs left in the final
# foreground that the model itself calls floor and whose colour is the floor right next to them
# (measured: sunlit planks along a rug's edges, rendered as ragged photo patches around the rug).
SPECK_MAX_FRAC = 0.002       # of the photo: specks, never an object
SPECK_FLOOR_SHARE = 0.8      # of the speck labelled floor by the model
SPECK_CHROMA = 1.0           # local chromaticity distance (1/100)
FLOOR = 3


def release_floor_specks(
    image_rgb: np.ndarray, support: np.ndarray, foreground: np.ndarray, labels: np.ndarray
) -> tuple[np.ndarray, dict]:
    shape = support.shape
    released = np.zeros(shape, bool)
    if labels is None or labels.shape != shape or image_rgb.shape[:2] != shape:
        return released, {"specks": 0, "released": 0}
    rug = labels == RUG
    blobs = foreground & support & ~rug   # a speck stuck to a rug is not merged into the rug
    count, comps, stats, _ = cv2.connectedComponentsWithStats(blobs.astype(np.uint8), connectivity=8)
    pixels = image_rgb.astype(np.float32) + 1.0
    total = pixels.sum(2)
    chroma = pixels / total[..., None]
    floor = support & ~foreground
    ring = np.ones((15, 15), np.uint8)
    seen = 0
    for index in range(1, count):
        area = int(stats[index][4])
        if area < 4 or area > SPECK_MAX_FRAC * support.size:
            continue
        comp = comps == index
        if (labels[comp] == FLOOR).mean() < SPECK_FLOOR_SHARE:
            continue
        near = cv2.dilate(comp.astype(np.uint8), ring).astype(bool) & floor
        if near.sum() < 10:
            continue
        seen += 1
        colour = float(np.linalg.norm(np.median(chroma[comp], 0) - np.median(chroma[near], 0))) * 100
        lum = float(np.median(total[comp]) / np.median(total[near]))
        on_rug = cv2.dilate(comp.astype(np.uint8), ring).astype(bool) & rug & foreground
        if on_rug.sum() >= 10:
            # the ring around a rug may be its own fabric: it must look like the floor, not the rug
            to_rug = float(np.linalg.norm(np.median(chroma[comp], 0) - np.median(chroma[on_rug], 0))) * 100
            if to_rug <= colour:
                continue
        if colour <= SPECK_CHROMA and 1 / STEP_LUM <= lum <= STEP_LUM:
            released |= comp
    return released, {"specks": seen, "released": int(released.sum())}


# Shadowed Floor Release V1 (flag `PPAI_SHADOWED_FLOOR_RELEASE_V1`): floor the model calls floor,
# left out only because it lies in shadow (measured: floor under a wall-hung vanity at 9-30 % of
# the visible floor's luminance). It is reached from the visible floor through floor-labelled
# pixels only, and it must be darker than the visible floor: a shadow, never a bright object.
SHADOW_LINK = 5              # px: floor pieces split by a thin seam are one region
SHADOW_MAX_LUM = 1.0         # median luminance / visible floor's
SHADOW_MIN_FRAC = 0.001      # of the photo


def release_shadowed_floor(
    image_rgb: np.ndarray, support: np.ndarray, visible: np.ndarray, labels: np.ndarray
) -> tuple[np.ndarray, list[dict]]:
    shape = support.shape
    released = np.zeros(shape, bool)
    report: list[dict] = []
    if labels is None or labels.shape != shape or image_rgb.shape[:2] != shape or not visible.any():
        return released, report
    rows = np.flatnonzero(support.any(1) | visible.any(1))
    below = np.zeros(shape, bool)
    below[rows[0]:] = True
    floor = (labels == FLOOR) & ~visible & below
    if not floor.any():
        return released, report
    total = image_rgb.astype(np.float32).sum(2) + 3.0
    floor_lum = float(np.median(total[visible]))
    k = np.ones((2 * SHADOW_LINK + 1, 2 * SHADOW_LINK + 1), np.uint8)
    linked = cv2.dilate(floor.astype(np.uint8), k)
    count, groups, _, _ = cv2.connectedComponentsWithStats(linked, connectivity=8)
    ring = np.ones((3, 3), np.uint8)
    for index in range(1, count):
        comp = (groups == index) & floor
        area = int(comp.sum())
        if area < SHADOW_MIN_FRAC * support.size:
            continue
        edge = cv2.dilate(comp.astype(np.uint8), ring).astype(bool) & ~comp
        junction = int((edge & visible).sum())
        lum = float(np.median(total[comp])) / floor_lum
        ok = junction >= 20 and lum <= SHADOW_MAX_LUM
        report.append({"pixels": area, "junction": junction, "lum": round(lum, 3), "released": ok})
        if ok:
            released |= comp
    return released, report

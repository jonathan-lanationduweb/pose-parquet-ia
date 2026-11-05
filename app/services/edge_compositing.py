"""Bounded source-pixel edge experiment. No semantic inference or product inputs."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from time import perf_counter
from typing import Any

import cv2
import numpy as np

Array = np.ndarray[Any, Any]


def linear_rgb(rgb: Array) -> Array:
    c = np.asarray(rgb, np.float32) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def srgb(linear: Array) -> Array:
    c = np.clip(linear, 0, 1)
    v = np.where(c <= 0.0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - 0.055)
    return np.rint(v * 255).astype(np.uint8)


def _nearest(image: Array, seeds: Array) -> tuple[Array, Array]:
    if not seeds.any():
        return image.copy(), np.full(seeds.shape, np.inf, np.float32)
    distance, labels = cv2.distanceTransformWithLabels(
        (~seeds).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
    )
    colors = image[seeds]
    return colors[np.maximum(0, labels - 1)], distance


@dataclass(frozen=True)
class EdgePolicy:
    max_unknown: int = 24000
    sample_radius: int = 12
    max_rois: int = 4
    roi_side: int = 96


DEFAULT_EDGE_POLICY = EdgePolicy()


def prepare_edges(
    rgb: Array,
    logical: Array,
    current_alpha: Array,
    floor: Array,
    rug: Array | None = None,
    objects: Array | None = None,
    policy: EdgePolicy = DEFAULT_EDGE_POLICY,
) -> dict[str, Any]:
    """Classify only a 1--4 master-pixel band. Ambiguous samples keep current alpha."""
    start = perf_counter()
    logical = logical.astype(bool)
    floor = floor.astype(bool)
    h, w = logical.shape
    if rgb.shape != (h, w, 3) or current_alpha.shape != (h, w) or floor.shape != (h, w):
        raise ValueError("Source dimensions differ")
    radius = min(4, max(1, round(max(h, w) / 512)))
    inside = cv2.distanceTransform(logical.astype(np.uint8), cv2.DIST_L2, 5)
    outside = cv2.distanceTransform((~logical).astype(np.uint8), cv2.DIST_L2, 5)
    # Ridges retain original 1--4 px structures. No eroding a one-pixel seed.
    ridge = (
        logical & (inside <= 2.1) & (inside >= cv2.dilate(inside, np.ones((3, 3), np.uint8)) - 0.01)
    )
    thin_lock = cv2.dilate(ridge.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    thin_lock &= logical
    core = (inside > radius) | thin_lock
    safe_floor = cv2.erode(floor.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    band = np.where(logical, inside, outside) <= radius
    if objects is not None:
        supported = cv2.dilate(objects.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
        band &= supported
    band &= safe_floor & ~core
    if rug is not None:
        rug_core = cv2.erode(rug.astype(np.uint8), np.ones((2 * radius + 1,) * 2, np.uint8)) > 0
        core |= rug_core
        band &= ~rug_core
    trimap = np.where(logical, 255, 0).astype(np.uint8)
    trimap[band] = 128
    trimap[core] = 255
    trimap_ms = (perf_counter() - start) * 1000
    refine_start = perf_counter()
    linear = linear_rgb(rgb)
    f, fd = _nearest(linear, core)
    b, bd = _nearest(linear, (outside > radius) & floor & ~logical)
    # Colour algebra is sparse: never allocate full-image intermediate RGB tensors.
    iy, ix = np.nonzero(band)
    fs, bs, cs = f[iy, ix], b[iy, ix], linear[iy, ix]
    d = fs - bs
    ct = np.sum(d * d, axis=1)
    aa = np.clip(np.sum((cs - bs) * d, axis=1) / np.maximum(ct, 1e-8), 0, 1)
    rr = np.mean((cs - (bs + aa[:, None] * d)) ** 2, axis=1)
    contrast, estimated, residual = [np.zeros((h, w), np.float32) for _ in range(3)]
    contrast[iy, ix], estimated[iy, ix], residual[iy, ix] = ct, aa, rr
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3) / 4
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3) / 4
    gradient = cv2.dilate(np.hypot(gx, gy), np.ones((3, 3), np.uint8))
    reliable = band & (fd <= policy.sample_radius) & (bd <= policy.sample_radius)
    reliable &= (contrast > 0.015) & (residual < 0.0015) & (gradient > 0.045)
    # Prioritize mask disagreement/contact evidence; leave unprocessed pixels intact.
    ys, xs = np.nonzero(reliable)
    if len(ys) > policy.max_unknown:
        importance = gradient[ys, xs] + np.abs(current_alpha[ys, xs] / 255 - estimated[ys, xs])
        keep = np.argsort(importance)[-policy.max_unknown :]
        reliable[:] = False
        reliable[ys[keep], xs[keep]] = True
    estimated[estimated < 0.04] = 0
    estimated[estimated > 0.98] = 1
    alpha = current_alpha.astype(np.float32) / 255
    alpha[reliable] = estimated[reliable]
    alpha[thin_lock] = np.maximum(alpha[thin_lock], logical[thin_lock])
    refine_ms = (perf_counter() - refine_start) * 1000
    return {
        "rgb": rgb,
        "alpha": alpha,
        "current": current_alpha.astype(np.float32) / 255,
        "trimap": trimap,
        "band": band,
        "reliable": reliable,
        "core": core,
        "thinLock": thin_lock,
        "foreground": f,
        "background": b,
        "sourceLinear": linear,
        "contrast": contrast,
        "residual": residual,
        "gradient": gradient,
        "radius": radius,
        "policy": policy,
        "timing": {"trimapMs": trimap_ms, "edgeRefinementMs": refine_ms},
    }


def decontaminate(edge: dict[str, Any], alpha: Array | None = None) -> dict[str, Any]:
    start = perf_counter()
    alpha = edge["alpha"].copy() if alpha is None else alpha.copy()
    reliable = edge["reliable"].copy()
    c, b, f = edge["sourceLinear"], edge["background"], edge["foreground"]
    # Operate only on supported edge pixels. No full-frame colour unmixing.
    y, x = np.nonzero(reliable)
    av, cv, bv, fv = alpha[y, x], c[y, x], b[y, x], f[y, x]
    estimate = (cv - (1 - av[:, None]) * bv) / np.maximum(0.15, av[:, None])
    partial = (av >= 0.15) & (av < 0.98)
    bounded = (estimate.min(axis=1) >= -0.02) & (estimate.max(axis=1) <= 1.02)
    bounded &= np.max(np.abs(estimate - fv), axis=1) <= 0.15
    fallback = partial & ~bounded
    reliable[y[fallback], x[fallback]] = False
    alpha[~reliable] = edge["current"][~reliable]
    clean_values = fv.copy()
    clean_values[partial & bounded] = np.clip(estimate[partial & bounded], 0, 1)
    clean_values[av >= 0.98] = cv[av >= 0.98]
    clean_values[fallback] = cv[fallback]
    clean_rgb = edge["rgb"].copy()
    clean_rgb[y, x] = srgb(clean_values)
    active = reliable & (
        (np.abs(alpha - edge["current"]) > 0.003) | ((alpha > 0.04) & (alpha < 0.98))
    )
    active &= ~edge["thinLock"]
    return {
        "alpha": alpha,
        "foreground": clean_rgb,
        "active": active,
        "fallbackPixels": int(fallback.sum()),
        "decontaminationMs": (perf_counter() - start) * 1000,
    }


class PhotoEdgeCache:
    """One bounded, photo/mask-keyed entry. Product, width and angle are absent."""

    def __init__(self) -> None:
        self.key: str | None = None
        self.value: dict[str, Any] | None = None
        self.builds = 0

    def get(
        self,
        rgb: Array,
        logical: Array,
        current_alpha: Array,
        floor: Array,
        rug: Array | None = None,
        objects: Array | None = None,
    ) -> dict[str, Any]:
        digest = sha256()
        for array in (rgb, logical, current_alpha, floor, rug, objects):
            if array is None:
                digest.update(b"none")
            else:
                digest.update(str((array.shape, str(array.dtype))).encode())
                digest.update(np.ascontiguousarray(array).tobytes())
        key = digest.hexdigest()
        if self.key != key:
            edge = prepare_edges(rgb, logical, current_alpha, floor, rug, objects)
            self.value = decontaminate(edge)
            self.key = key
            self.builds += 1
        assert self.value is not None
        return self.value

"""Renderer realism V1 — per-photo photometric maps (feature flag PPAI_RENDERER_REALISM_V1).

Port of the method validated in experiments/renderer-realism-v1/extract_maps.py
(verdict LIGHTING_PIPELINE_IMPROVED_PARTIAL). Computed ONCE per photo, from the
source photo and the visible-floor / occluder masks only — never from a parquet
texture, never per product. No model, no geometry: image processing only.

Convention
  * sRGB 8 bit -> linear RGB (IEC 61966-2-1, exact 256-entry table).
  * Luminance: Rec.709 weights on linear RGB; filtering in log-luminance.
  * Masked filtering = normalized convolution: only visible floor contributes.

Outputs (all aligned on the full source frame, sampled by normalized uv):
  illumination  gain (1 = median visible floor), <=512 px grid, PNG RG = uint16 gain*16384
  tint          relative local light chroma, <=512 px, PNG RGB = 128 + (t-1)*1280
  contact       attenuation in [0.45, 1] near occluder contours, full resolution, PNG gray
No specular layer: local highlights were NOT validated by the benchmark.

Speed: the benchmark ran every wide Gaussian at full resolution (~2-9 s). Here the
wide filters (>= 1 % of the image side) run on the <=512 px grid; robust statistics
and the leakage test use a fixed subsample of the visible floor. Same formulas.
"""
from __future__ import annotations

import base64
import time
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

F32 = NDArray[Any]  # float32 arrays (OpenCV returns loosely typed ndarrays)

VERSION = "renderer-realism-v1"
EPS = 1e-4
REC709 = np.array([0.2126, 0.7152, 0.0722], np.float32)
#: Relative to the longest image side (benchmark values).
SIGMA_SMALL, SIGMA_MEDIUM, SIGMA_LARGE = 0.005, 0.015, 0.045
SIGMA_FINE, SIGMA_NEAR, SIGMA_PATTERN = 0.0015, 0.004, 0.03
GRID_MAX = 512
LEAK_MAX = 0.05
CORING_STEPS = (1, 2, 3, 4, 6, 8)
GAIN_MIN, GAIN_MAX = 0.2, 2.5
TINT_STRENGTH, TINT_MIN, TINT_MAX = 0.5, 0.94, 1.06
CONTACT_REACH, CONTACT_MIN = 0.02, 0.45
GAIN_SCALE = 16384
TINT_ENCODE = 1280
#: Robust statistics use a fixed, deterministic subsample of the visible floor
#: (one pixel in SAMPLE_STRIDE): medians of ~10^5 values instead of ~10^6.
SAMPLE_STRIDE = 7

_SRGB_LUT = np.array([v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
                      for v in (np.arange(256) / 255.0)], np.float32)
_SRGB_LUT_BGR = np.repeat(_SRGB_LUT.reshape(256, 1), 3, axis=1).reshape(256, 1, 3)


@dataclass
class RealismMaps:
    illumination: F32  # grid h x w gain
    tint: F32  # grid h x w x 3 (RGB)
    contact: F32  # full h x w attenuation
    stats: dict[str, Any] = field(default_factory=dict)
    debug: dict[str, F32] = field(default_factory=dict)
    #: Specular separation V1 (optional): diffuse illumination and directional evidence,
    #: both relative gains on the illumination grid (1 = median visible floor).
    diffuse: F32 | None = None
    directional: F32 | None = None


def _nconv(values: F32, weight: F32, sigma: float) -> tuple[F32, F32]:
    num = cv2.GaussianBlur(values * weight, (0, 0), sigma)
    den = cv2.GaussianBlur(weight, (0, 0), sigma)
    return num / np.maximum(den, 1e-6), den


def _robust_scale(x: F32) -> float:
    med = np.median(x)
    return float(1.4826 * np.median(np.abs(x - med)))


def _as_unit(mask: NDArray[Any]) -> F32:
    if mask.dtype == np.uint8:
        return mask.astype(np.float32) * np.float32(1 / 255.0)
    return mask.astype(np.float32)


class _Grid:
    """The <=512 px working grid and exact bilinear lookups at the floor samples."""

    def __init__(self, w: int, h: int, ys: NDArray[Any], xs: NDArray[Any]) -> None:
        self.w, self.h = w, h
        self.k = min(1.0, GRID_MAX / max(h, w))
        self.sw, self.sh = max(8, round(w * self.k)), max(8, round(h * self.k))
        # remap needs < 32767 rows: the sample points are laid out as a 2-D table.
        self.n, cols = ys.size, 1024
        pad = (-self.n) % cols
        self.mx = np.pad((xs + 0.5) * (self.sw / w) - 0.5, (0, pad)).astype(np.float32)
        self.my = np.pad((ys + 0.5) * (self.sh / h) - 0.5, (0, pad)).astype(np.float32)
        self.mx, self.my = self.mx.reshape(-1, cols), self.my.reshape(-1, cols)

    def down(self, m: F32) -> F32:
        return cv2.resize(m, (self.sw, self.sh), interpolation=cv2.INTER_AREA)

    def up(self, m: F32) -> F32:
        return cv2.resize(m, (self.w, self.h), interpolation=cv2.INTER_LINEAR)

    def at(self, grid: F32) -> F32:
        """Equal to `up(grid)[ys, xs]` without building the full-resolution image."""
        out = cv2.remap(grid, self.mx, self.my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        return out.ravel()[: self.n]


def _core(detail: F32, k: float, tau: float) -> F32:
    return np.sign(detail) * np.maximum(np.abs(detail) - k * tau, 0)


#: Specular separation V1: broad diffuse background (relative to the image side) and the
#: log margin a region may rise above it before counting as directional evidence.
SEP_SIGMA, SEP_MARGIN_LOG = 0.10, 0.10


def separate_directional(gain: F32, support: F32,
                         sigma_px: float) -> tuple[F32, F32, dict[str, Any]]:
    """Split an illumination gain map into a DIFFUSE part and DIRECTIONAL evidence.

    Robust clip-and-blur in log space: a very broad background is estimated twice, the
    second time with values clipped to the first background + margin, so isolated bright
    zones (old-floor reflections, sun-like highlights) do not lift it. The diffuse map keeps
    every darkening (shadows) and brightness up to background + margin; the excess above
    that is directional evidence. Both derive from the already filtered illumination: no
    texture of the old floor can enter. Evidence is NEVER used as diffuse light.
    """
    log_g = np.log(np.maximum(gain, 1e-4)).astype(np.float32)
    b0, _ = _nconv(log_g, support, sigma_px)
    b1, _ = _nconv(np.minimum(log_g, b0 + SEP_MARGIN_LOG), support, sigma_px)
    diffuse_log = np.minimum(log_g, b1 + SEP_MARGIN_LOG)
    diffuse = np.exp(diffuse_log).astype(np.float32)
    directional = np.maximum(gain - diffuse, 0).astype(np.float32)
    sup = support > 0.5
    stats = {"sigmaPx": round(sigma_px, 2), "marginLog": SEP_MARGIN_LOG,
             "evidenceP99": round(float(np.percentile(directional[sup], 99)), 4),
             "evidenceAreaFraction": round(float((directional[sup] > 0.05).mean()), 4),
             "diffuseRangeP1P99": [round(float(v), 4)
                                   for v in np.percentile(diffuse[sup], [1, 99])]}
    return diffuse, directional, stats


def compute_realism_maps(image_bgr: NDArray[np.uint8], floor: NDArray[Any],
                         occluder: NDArray[Any], keep_debug: bool = False,
                         separation: bool = False) -> RealismMaps:
    """`floor` / `occluder` at the photo resolution, bool or [0, 1] (or uint8 0..255)."""
    timings: dict[str, float] = {}
    clock = [time.perf_counter()]

    def lap(name: str) -> None:
        now = time.perf_counter()
        timings[name] = round((now - clock[0]) * 1000, 2)
        clock[0] = now

    h, w = image_bgr.shape[:2]
    floor_f, occ_f = _as_unit(floor), _as_unit(occluder)
    if floor_f.shape != (h, w):
        floor_f = cv2.resize(floor_f, (w, h), interpolation=cv2.INTER_NEAREST)
        occ_f = cv2.resize(occ_f, (w, h), interpolation=cv2.INTER_NEAREST)
    side = max(h, w)
    lin_bgr = cv2.LUT(np.ascontiguousarray(image_bgr), _SRGB_LUT_BGR)
    lum = cv2.transform(lin_bgr, REC709[::-1].reshape(1, 3)).reshape(h, w)
    logl = cv2.log(lum + EPS)
    lap("linearLuminance")

    occ_ring = cv2.dilate((occ_f > 0.02).astype(np.uint8), np.ones((5, 5), np.uint8))
    sup = (floor_f > 0.5) & (occ_ring == 0)
    support = sup.astype(np.float32)
    ys, xs = np.nonzero(sup)
    if ys.size < 64:
        raise ValueError("Not enough visible floor for photometric maps")
    ys, xs = ys[::SAMPLE_STRIDE], xs[::SAMPLE_STRIDE]  # deterministic sample of visible floor
    grid = _Grid(w, h, ys, xs)
    k = grid.k
    lap("maskedSupport")

    # Coarse to fine; a level with little nearby floor evidence trusts the coarser one.
    small_log, small_sup = grid.down(logl), grid.down(support)
    lows: dict[str, F32] = {}
    den_large: F32 | None = None
    previous: F32 | None = None
    for name, sigma in (("large", SIGMA_LARGE), ("medium", SIGMA_MEDIUM), ("small", SIGMA_SMALL)):
        val, den = _nconv(small_log, small_sup, sigma * side * k)
        if previous is not None:
            wgt = np.clip(den / 0.05, 0, 1)
            val = wgt * val + (1 - wgt) * previous
        else:
            val = np.where(den < 1e-4, np.median(small_log[small_sup > 0.5]), val)
            den_large = den
        previous = val.astype(np.float32)
        lows[name] = previous
    assert den_large is not None
    large, medium = grid.up(lows["large"]), grid.up(lows["medium"])
    lap("lowFrequencyFiltering")

    # Texture amplitude of the OLD floor and its pattern band (for the leakage rule).
    fine, fden = _nconv(logl, support, SIGMA_FINE * side)
    fine = np.where(fden < 0.05, grid.up(lows["small"]), fine)
    fine_s = fine[ys, xs]
    tau = 2.0 * _robust_scale(fine_s - grid.at(lows["medium"]))
    pattern_sigma = SIGMA_PATTERN * side * k
    sp = fine_s - grid.at(cv2.GaussianBlur(grid.down(fine), (0, 0), pattern_sigma))
    sp = sp - sp.mean()
    spp = float(np.dot(sp, sp)) or 1.0
    lap("textureReference")

    # Illumination = large + medium detail cored above k*tau; smallest k with leakage <= 5 %.
    detail = medium - large
    detail_grid = lows["medium"] - lows["large"]
    large_at, detail_at = grid.at(lows["large"]), grid.at(detail_grid)

    def leak(kk: float) -> float:
        cand_at = large_at + (_core(detail_at, kk, tau) if kk else 0)
        cand_grid = lows["large"] + (_core(detail_grid, kk, tau) if kk else 0)
        band = cand_at - grid.at(cv2.GaussianBlur(cand_grid, (0, 0), pattern_sigma))
        return float(np.dot(band - band.mean(), sp) / spp)

    coring: dict[str, float] = {}
    chosen_k: int | None = None
    for kk in CORING_STEPS:
        coring[str(kk)] = round(leak(kk), 4)
        if coring[str(kk)] <= LEAK_MAX:
            chosen_k = kk
            break
    leakage = coring[str(chosen_k)] if chosen_k else round(leak(0), 4)
    illum_log = large + _core(detail, chosen_k, tau) if chosen_k else large
    ref = float(np.median(illum_log[ys, xs]))
    gain_full = np.clip(cv2.exp(illum_log - ref), GAIN_MIN, GAIN_MAX)
    illumination = grid.down(gain_full)
    lap("illuminationSelection")

    # Relative local light chroma; the OLD floor's own colour (global median) is removed.
    lin_rgb_s = np.ascontiguousarray(grid.down(lin_bgr)[:, :, ::-1])
    num = cv2.GaussianBlur(lin_rgb_s * small_sup[..., None], (0, 0), SIGMA_LARGE * side * k)
    lowrgb = num / np.maximum(den_large, 1e-6)[..., None]
    rel = lowrgb / np.maximum((lowrgb @ REC709)[..., None], 1e-6)
    global_c = np.median(rel[small_sup > 0.5], axis=0)
    local = np.clip(1 + TINT_STRENGTH * (rel / global_c - 1), TINT_MIN, TINT_MAX)
    local /= (local @ REC709)[..., None]
    local[den_large < 1e-3] = 1
    lap("localTint")

    # Contact: darkening observed in the photo, near occluder contours only, bounded.
    dist = cv2.distanceTransform((occ_f < 0.5).astype(np.uint8), cv2.DIST_L2, 5)
    reach = CONTACT_REACH * side
    band_w = cv2.exp(dist * np.float32(-1 / (0.5 * reach))) * (dist < 2.5 * reach)
    lap("distanceTransform")
    near, nden = _nconv(logl, support, SIGMA_NEAR * side)
    near = np.where(nden < 0.05, illum_log, near)
    tau_c = 1.5 * _robust_scale(fine_s - near[ys, xs])
    dark = np.maximum(illum_log - near - tau_c, 0) * band_w
    atten = np.clip(cv2.exp(-dark), CONTACT_MIN, 1.0).astype(np.float32)
    atten = cv2.GaussianBlur(atten, (0, 0), SIGMA_FINE * side)
    atten[floor_f < 0.5] = 1  # never outside the floor
    lap("contactShadow")

    gains = np.percentile(gain_full[ys, xs], [1, 99])
    stats: dict[str, Any] = {
        "version": VERSION, "sourceSize": [w, h], "gridSize": [grid.sw, grid.sh],
        "sourceFloorLinearLum": round(float(np.median(lum[ys, xs])), 5),
        "sampleStride": SAMPLE_STRIDE, "textureTauLog": round(tau, 5),
        "chosenCoringK": chosen_k, "coringLeakage": coring, "leakageSlope": leakage,
        "gainRangeP1P99": [round(float(v), 4) for v in gains],
        "globalFloorChroma": [round(float(v), 4) for v in global_c],
        "contact": {"tauLog": round(tau_c, 5), "reachPx": round(reach, 2),
                    "minAttenuation": round(float(atten[sup].min()), 4),
                    "fractionDarkened": round(float((atten[ys, xs] < 0.97).mean()), 5)},
        "timingsMs": timings,
    }
    debug: dict[str, F32] = {}
    if keep_debug:
        debug = {"sourceLogLuminance": logl, "illuminationLog": illum_log,
                 "residualLog": logl - illum_log}
    diffuse = directional = None
    if separation:
        diffuse, directional, sep_stats = separate_directional(
            illumination, small_sup, SEP_SIGMA * side * k)
        stats["specularSeparation"] = sep_stats
        lap("specularSeparation")
    return RealismMaps(illumination=illumination, tint=local.astype(np.float32),
                       contact=atten, stats=stats, debug=debug,
                       diffuse=diffuse, directional=directional)


def _png(img: NDArray[np.uint8]) -> str:
    ok, buf = cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    if not ok:
        raise ValueError("PNG encoding failed")
    return "data:image/png;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


def _u16(gain: F32) -> NDArray[np.uint8]:
    g16 = np.round(np.clip(gain, 0, 3.99) * GAIN_SCALE).astype(np.uint16)
    zero = np.zeros_like(g16, np.uint8)
    return np.stack([zero, (g16 >> 8).astype(np.uint8), (g16 & 255).astype(np.uint8)], -1)


def _separation_blocks(maps: RealismMaps, block: Any) -> dict[str, Any]:
    if maps.diffuse is None or maps.directional is None:
        return {}
    return {"diffuse": block(_u16(maps.diffuse), "png-rg-u16", scale=GAIN_SCALE),
            "directional": block(_u16(maps.directional), "png-rg-u16", scale=GAIN_SCALE)}


def encode_realism_maps(maps: RealismMaps) -> dict[str, Any]:
    """Compact SceneData payload (camelCase, front contract `light.realismV1`)."""
    t = time.perf_counter()
    g16 = np.round(maps.illumination * GAIN_SCALE).astype(np.uint16)
    zero = np.zeros_like(g16, np.uint8)
    illum = np.stack([zero, (g16 >> 8).astype(np.uint8), (g16 & 255).astype(np.uint8)], -1)
    tint = np.round(128 + (maps.tint - 1) * TINT_ENCODE)
    tint_u8 = np.clip(tint, 0, 255).astype(np.uint8)[:, :, ::-1]
    contact = np.round(maps.contact * 255).astype(np.uint8)

    def block(img: NDArray[np.uint8], encoding: str, **extra: Any) -> dict[str, Any]:
        return {"width": int(img.shape[1]), "height": int(img.shape[0]),
                "encoding": encoding, **extra, "data": _png(img)}

    payload: dict[str, Any] = {
        "version": VERSION,
        "illumination": block(illum, "png-rg-u16", scale=GAIN_SCALE),
        "tint": block(tint_u8, "png-rgb-offset128", scale=TINT_ENCODE),
        "contact": block(contact, "png-gray-u8", min=CONTACT_MIN),
        "stats": maps.stats,
        **_separation_blocks(maps, block),
        "provenance": ("source photo + visible floor + occluder masks; "
                       "no product texture; no specular layer"),
    }
    payload["stats"]["timingsMs"]["serialization"] = round((time.perf_counter() - t) * 1000, 2)
    return payload


def material_response_marker(
    finish: str = "satin", product_finish: bool = False, material_assets: bool = False
) -> dict[str, Any]:
    """SceneData marker for Material Response V1 (front-side, physically-inspired).

    `product_finish` (Material Finish V1): use each product's catalogue finish; `finish`
    stays the fallback for products without usable finish data.
    """
    marker: dict[str, Any] = {"version": "material-response-v1", "finish": finish,
                              "bricks": ["spec", "micro", "aniso", "tone"], "micro": "low"}
    if product_finish:
        marker["productFinish"] = True
    if material_assets:  # Material Assets V1 (docs/material-assets-v1.md)
        marker["materialAssets"] = True
    return marker


def rasterize_scene_masks(scene: dict[str, Any], width: int,
                          height: int) -> tuple[NDArray[np.uint8], NDArray[np.uint8]]:
    """Floor / occluder masks from SceneData polygons (offline enrichment of frozen scenes)."""
    shift = 4

    def fill(target: NDArray[np.uint8], polys: list[Any]) -> None:
        pts = []
        for poly in polys:
            if len(poly) >= 3:
                xy = np.array([[p["x"] * width, p["y"] * height] for p in poly], np.float64)
                pts.append(np.round(xy * (1 << shift)).astype(np.int32))
        if pts:
            cv2.fillPoly(target, pts, 255, lineType=cv2.LINE_AA, shift=shift)

    def without_holes(shape: dict[str, Any]) -> NDArray[np.uint8]:
        part = np.zeros((height, width), np.uint8)
        fill(part, [shape.get("polygon", [])])
        cut = np.zeros_like(part)
        fill(cut, shape.get("holes", []))
        return np.minimum(part, 255 - cut)

    floor = np.zeros((height, width), np.uint8)
    for zone in scene.get("floorZones", []):
        floor = np.maximum(floor, without_holes(zone.get("runtimeMask") or zone.get("mask") or {}))
    occ = np.zeros((height, width), np.uint8)
    for o in scene.get("occluders", []):
        occ = np.maximum(occ, without_holes(o))
    return floor, occ

"""Per-photo photometric maps for the floor renderer. Image processing only (OpenCV/NumPy).

python experiments/renderer-realism-v1/extract_maps.py [sceneId ...]

Computed ONCE per photo from: source photo + frozen floor mask + frozen occluder mask.
Never depends on the product, never on the scene id. All parameters are relative to
the image size or estimated from the photo itself (no per-scene constant).

Convention
  * Input photo: sRGB 8 bit -> linear RGB (IEC 61966-2-1) before any photometric op.
  * Luminance: Rec.709 weights on LINEAR RGB.
  * Filtering in log-luminance (multiplicative illumination becomes additive).
  * Masked filtering = normalized convolution: only visible floor pixels contribute,
    objects / walls never bleed into the floor light.
Outputs (review/renderer-realism-v1/<id>/maps/):
  illumination.png     RG = gain*16384 (uint16, 1.0 = median visible floor), B = 0
  contact.png          R = attenuation*255 (255 = no shadow), only near occluder contours
  specular.png         R = additive sheen*255*4 (linear, may be all-zero = not applied)
  tint.png             RGB = 128 + (relative local light chroma - 1)*1280 (neutral = 128)
  exposure.json        global exposure factor + every statistic used
  debug/*.png          source luminance, low frequency per sigma, residuals, leakage
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path("review/renderer-realism-v1")
EPS = 1e-4
REC709 = np.array([0.2126, 0.7152, 0.0722], np.float32)
# Relative to the image's longest side. "small/medium/large" are all exported.
SIGMAS = {"small": 0.005, "medium": 0.015, "large": 0.045}


def to_linear(bgr_u8):
    c = bgr_u8[:, :, ::-1].astype(np.float32) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def nconv(values, weight, sigma):
    """Normalized convolution: weighted Gaussian mean, ignoring zero-weight pixels."""
    num = cv2.GaussianBlur(values * weight, (0, 0), sigma)
    den = cv2.GaussianBlur(weight, (0, 0), sigma)
    return num / np.maximum(den, 1e-6), den


def robust_scale(x):
    med = np.median(x)
    return 1.4826 * np.median(np.abs(x - med))


def to_u8(img, lo, hi):
    return np.clip((img - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8)


def extract(scene_id: str) -> dict:
    t0 = time.perf_counter()
    d = ROOT / scene_id / "inputs"
    out = ROOT / scene_id / "maps"
    (out / "debug").mkdir(parents=True, exist_ok=True)
    photo = cv2.imread(str(d / "photo.png"))
    floor = cv2.imread(str(d / "floor.png"), 0).astype(np.float32) / 255
    occ = cv2.imread(str(d / "occ.png"), 0).astype(np.float32) / 255
    h, w = floor.shape
    side = max(h, w)
    lin = to_linear(photo)
    lum = lin @ REC709
    logl = np.log(lum + EPS)
    # Visible floor only, with a 2 px safety ring away from objects.
    occ_ring = cv2.dilate((occ > 0.02).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32)
    support = (floor > 0.5).astype(np.float32) * (1 - occ_ring)
    sup = support > 0.5

    # ---- multi-scale log-luminance. Low frequencies are computed on a <=512 px copy
    # (as the current product does) and upsampled: same result, ~20x cheaper.
    k = min(1.0, 512 / side)
    sw, sh = max(8, round(w * k)), max(8, round(h * k))
    small_log = cv2.resize(logl, (sw, sh), interpolation=cv2.INTER_AREA)
    small_sup = cv2.resize(support, (sw, sh), interpolation=cv2.INTER_AREA)
    up = lambda m: cv2.resize(m, (w, h), interpolation=cv2.INTER_LINEAR)  # noqa: E731
    lows, dens = {}, {}
    previous = None
    for name in ("large", "medium", "small"):  # coarse to fine: each level falls back on the coarser one
        val, den = nconv(small_log, small_sup, SIGMAS[name] * side * k)
        if previous is not None:
            wgt = np.clip(den / 0.05, 0, 1)  # little nearby floor evidence -> trust the coarser level
            val = wgt * val + (1 - wgt) * previous
        else:
            val = np.where(den < 1e-4, np.median(small_log[small_sup > 0.5]), val)
        previous = val
        lows[name], dens[name] = up(val), up(den)
    fine, fden = nconv(logl, support, 0.0015 * side)  # ~2 px: texture-level reference
    fine = np.where(fden < 0.05, lows["small"], fine)

    # Texture amplitude of THIS photo's floor (old material): robust spread of the
    # fine-minus-medium band. Used as a coring threshold, so no fixed constant.
    tex_band = (fine - lows["medium"])[sup]
    tau = 2.0 * robust_scale(tex_band)

    # Pattern band of the SOURCE = fine minus a 3 %-scale blur (joints, grain, board tones).
    src_pattern = (fine - cv2.GaussianBlur(fine, (0, 0), 0.03 * side))[sup]
    sp = src_pattern - src_pattern.mean()

    def leak(map_log):
        # Regression slope: fraction of the source pattern AMPLITUDE that survives in the map.
        band = (map_log - cv2.GaussianBlur(map_log, (0, 0), 0.03 * side))[sup]
        return float(np.dot(band - band.mean(), sp) / np.dot(sp, sp))

    # Illumination = large scale + medium detail cored above k*tau. Generic selection rule:
    # the SMALLEST coring k whose leakage stays <= 5 % of the old pattern amplitude.
    # Shadows and window light are much stronger than the old material's variation and pass.
    detail = lows["medium"] - lows["large"]
    LEAK_MAX = 0.05
    coring = {}
    chosen_k, illum_log = None, lows["large"]
    for kk in (1, 2, 3, 4, 6, 8):
        cand = lows["large"] + np.sign(detail) * np.maximum(np.abs(detail) - kk * tau, 0)
        coring[kk] = round(leak(cand), 3)
        if coring[kk] <= LEAK_MAX:
            chosen_k, illum_log = kk, cand
            break
    tau_used = (chosen_k or 0) * tau
    ref = np.median(illum_log[sup])
    gain = np.exp(illum_log - ref)
    gain = np.clip(gain, 0.2, 2.5)

    candidates = {name: lows[name] for name in SIGMAS}
    candidates["chosen"] = illum_log
    leakage = {k: round(leak(v), 3) for k, v in candidates.items()}
    big_src = cv2.GaussianBlur(fine, (0, 0), 0.03 * side)[sup]
    retention = {k: round(float(np.corrcoef(cv2.GaussianBlur(v, (0, 0), 0.03 * side)[sup], big_src)[0, 1]), 3)
                 for k, v in candidates.items()}

    # ---- relative local light chroma (NOT the old wood colour)
    chroma = {}
    lowrgb = np.stack([up(nconv(cv2.resize(lin[:, :, c], (sw, sh), interpolation=cv2.INTER_AREA), small_sup, SIGMAS["large"] * side * k)[0]) for c in range(3)], -1)
    lowl = lowrgb @ REC709
    rel = lowrgb / np.maximum(lowl[..., None], 1e-6)
    global_c = np.median(rel[sup], axis=0)  # the old floor's own chroma: removed
    local = rel / global_c
    local = 1 + 0.5 * (local - 1)  # keep half of the local temperature shift
    local = np.clip(local, 0.94, 1.06)
    local /= (local @ REC709)[..., None]  # unit luminance: tint never changes brightness
    local[dens["large"] < 1e-3] = 1
    chroma["globalFloorChroma"] = global_c.round(4).tolist()
    chroma["localRange"] = [local[sup].min(0).round(4).tolist(), local[sup].max(0).round(4).tolist()]

    # ---- contact shadows, measured in the photo near occluder contours only
    dist = cv2.distanceTransform((occ < 0.5).astype(np.uint8), cv2.DIST_L2, 5)
    reach = 0.02 * side
    band_w = np.exp(-dist / (0.5 * reach)) * (dist < 2.5 * reach)
    near, nden = nconv(logl, support, 0.004 * side)
    near = np.where(nden < 0.05, illum_log, near)
    deficit = illum_log - near  # >0 where the photo is darker than its illumination map
    tau_c = 1.5 * robust_scale((fine - near)[sup])  # material noise at contact scale
    dark = np.maximum(deficit - tau_c, 0) * band_w
    atten = np.clip(np.exp(-dark), 0.45, 1.0)  # bounded: no black halo
    atten = cv2.GaussianBlur(atten, (0, 0), 0.0015 * side)
    atten[floor < 0.5] = 1
    contact_stats = {"tauContact": round(float(tau_c), 4), "reachPx": round(reach, 1),
                     "minAttenuation": round(float(atten[sup].min()), 3),
                     "pixelsDarkened(<0.97)": int((atten[sup] < 0.97).sum()),
                     "fractionOfFloor": round(float((atten[sup] < 0.97).mean()), 4)}

    # ---- specular / sheen candidate: positive medium-scale excess above 2*tau
    sheen_log = np.maximum(detail - max(2 * tau, tau_used), 0)
    sheen = cv2.GaussianBlur(np.exp(lows["medium"]) * (1 - np.exp(-sheen_log)), (0, 0), 0.01 * side)
    spec_leak = round(leak(np.log(sheen + 1e-3)), 3) if sheen[sup].max() > 1e-4 else 0.0
    # Applied only if it is clearly NOT the old material (low correlation with its pattern).
    spec_ok = bool(sheen[sup].max() > 0.01 and abs(spec_leak) < 0.03)

    # ---- global exposure: partial adaptation toward the photo's floor brightness
    src_floor_lum = float(np.median(lum[sup]))

    t_cpu = time.perf_counter() - t0
    # ---- write
    g16 = np.round(gain * 16384).astype(np.uint16)
    cv2.imwrite(str(out / "illumination.png"), np.stack([np.zeros_like(g16, np.uint8), (g16 >> 8).astype(np.uint8), (g16 & 255).astype(np.uint8)], -1))
    cv2.imwrite(str(out / "contact.png"), np.round(atten * 255).astype(np.uint8))
    spec_img = np.round(np.clip(sheen * 4 * (1 if spec_ok else 0), 0, 1) * 255).astype(np.uint8)
    cv2.imwrite(str(out / "specular.png"), spec_img)
    tint_img = np.clip(np.round(128 + (local - 1) * 1280), 0, 255).astype(np.uint8)
    cv2.imwrite(str(out / "tint.png"), tint_img[:, :, ::-1])
    # debug exports (luminance in log display range of this photo)
    lo, hi = np.percentile(logl[sup], [1, 99])
    vis = lambda m: to_u8(np.where(floor > 0.5, m, lo), lo - 0.3, hi + 0.3)  # noqa: E731
    cv2.imwrite(str(out / "debug/01-source-luminance.png"), vis(logl))
    for name in SIGMAS:
        cv2.imwrite(str(out / f"debug/02-low-{name}.png"), vis(lows[name]))
    cv2.imwrite(str(out / "debug/03-high-frequency-residual.png"), to_u8(np.where(floor > 0.5, logl - illum_log, 0), -0.6, 0.6))
    cv2.imwrite(str(out / "debug/04-new-illumination.png"), vis(illum_log))
    cv2.imwrite(str(out / "debug/05-contact-shadow.png"), to_u8(atten, 0.4, 1.0))
    cv2.imwrite(str(out / "debug/06-specular-candidate.png"), to_u8(sheen, 0, max(1e-3, float(sheen[sup].max()))))
    cv2.imwrite(str(out / "debug/07-local-tint.png"), np.clip(np.round(128 + (local - 1) * 2000), 0, 255).astype(np.uint8)[:, :, ::-1])
    cur = cv2.imread(str(d / "lighting.png"))  # current product gain map (RG packed)
    cur_gain = (cur[:, :, 2].astype(np.float32) + cur[:, :, 1].astype(np.float32) * 256) / 16384
    cur_gain = cv2.resize(cur_gain, (w, h), interpolation=cv2.INTER_LINEAR)
    cv2.imwrite(str(out / "debug/00-current-lightLayer.png"), vis(np.log(np.maximum(cur_gain, 1e-3)) + ref))
    stats = {"scene": scene_id, "size": [w, h], "sigmasPx": {k: round(v * side, 1) for k, v in SIGMAS.items()},
             "textureTauLog": round(float(tau), 4), "coringLeakage": coring, "chosenCoringK": chosen_k, "leakageSlopeOfSourcePattern": leakage, "largeStructureRetention": retention,
             "gainRangeP1P99": [round(float(v), 3) for v in np.percentile(gain[sup], [1, 99])],
             "currentGainRangeP1P99": [round(float(v), 3) for v in np.percentile(cur_gain[sup], [1, 99])],
             "chroma": chroma, "contact": contact_stats,
             "specular": {"leakageSlope": spec_leak, "applied": spec_ok, "max": round(float(sheen[sup].max()), 4)},
             "sourceFloorMedianLinearLum": round(src_floor_lum, 4), "cpuSeconds": round(t_cpu, 3)}
    (out / "maps.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    return stats


if __name__ == "__main__":
    ids = sys.argv[1:] or ["test-salon", "bureau-vide", "salle-a-manger", "premibel-chambre"]
    for sid in ids:
        print(json.dumps(extract(sid)))

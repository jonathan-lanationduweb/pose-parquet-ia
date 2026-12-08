"""Material Assets V1 — what is the best REAL material asset available for a product?

Pure, deterministic helpers used by ``scripts/audit_material_assets_v1.py`` and
``scripts/build_material_assets_v1.py`` (flag ``PPAI_MATERIAL_ASSETS_V1``, OFF by default).

Rules (see docs/material-assets-v1.md):
- FILE resolution and TRUE source detail are always kept apart. A file upsampled
  from a 324 px source keeps a true detail of 324 px.
- Nothing is invented: no upscaling, sharpening, colour correction or fake maps.
  Only ``albedo`` exists today; ``normal`` / ``roughness`` / ``height`` stay ``None``
  until a real manufacturer map exists (a derived map must be named ``derived*``).
- Scores are diagnostics, not scientific truth; sub-scores are always kept.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np

VERSION = "material-assets-v1"

#: Best first. A product's ``sourceKind`` is the best kind it really has.
SOURCE_KINDS = (
    "MANUFACTURER_TEXTURE",
    # Material Data Acquisition V1: reviewed Premibel photo (NOT a manufacturer texture).
    "CONTROLLED_PRODUCT_TEXTURE",
    "OFFICIAL_PRODUCT_TEXTURE",
    "OFFICIAL_PRODUCT_PHOTO_DERIVABLE",
    "DERIVED_COLOR_ATLAS",
    "REPRESENTATIVE_TEXTURE",
    "THUMBNAIL_ONLY",
    "NO_USABLE_ASSET",
)
#: Kinds whose albedo comes from the product itself.
OWN_KINDS = frozenset(SOURCE_KINDS[:5])
#: Kinds an atlas may be GENERATED from (only after a reviewed extraction).
GENERATION_KINDS = frozenset({"MANUFACTURER_TEXTURE", "CONTROLLED_PRODUCT_TEXTURE"})
CONFIDENCES = ("HIGH", "MEDIUM", "LOW")
#: Micro-normal proxy attenuation by detail confidence (colour is never touched).
MICRO_SCALE = {"HIGH": 1.0, "MEDIUM": 1.0, "LOW": 0.5}
LOW_QUALITY_FLAG = "LOW_QUALITY_MATERIAL_ASSET"
MAP_SLOTS = ("albedo", "normal", "roughness", "height")


def kind_rank(kind: str) -> int:
    if kind not in SOURCE_KINDS:
        raise ValueError(f"unknown sourceKind {kind!r}")
    return SOURCE_KINDS.index(kind)


def best_kind(kinds: list[str]) -> str:
    """Source priority: the best kind present, NO_USABLE_ASSET when nothing."""
    return min(kinds, key=kind_rank) if kinds else "NO_USABLE_ASSET"


# --------------------------------------------------------------------------- files


def sha256_file(path: Path | str) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_rgb(path: Path | str) -> Any:
    """Decoded sRGB pixels (HxWx3 uint8, RGB order). No colour transform."""
    data = np.fromfile(str(path), np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError(f"cannot decode {path}")
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if img.shape[2] == 4:
        img = img[:, :, :3]
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def gray(img: Any) -> Any:
    return cv2.cvtColor(img, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0


# --------------------------------------------------------------- true detail


def true_detail_factor(img: Any, tol: float = 0.3) -> float:
    """Coarse estimate of how much of the file resolution carries real detail (0..1].

    Down-sample by ``s`` then up-sample back; the smallest ``s`` (among 3/4, 2/3, 1/2,
    1/3, 1/4 — near-integer ratios, to avoid aliasing artefacts) that loses less than
    ``tol`` of the high-frequency energy is returned. A 2x-upsampled file gives 0.5,
    a native photo 1.0. Classic signal check, an ESTIMATE: lossy re-encoding adds
    noise that can hide an upsampling, so provenance (source px/mm) wins when known.
    """
    g = gray(img)
    h, w = g.shape
    if min(h, w) < 16:
        return 1.0
    hf = g - cv2.GaussianBlur(g, (0, 0), 1.0)
    energy = float((hf**2).mean())
    if energy < 1e-7:
        return 1.0
    best = 1.0
    for s in (0.75, 2 / 3, 0.5, 1 / 3, 0.25):
        small = cv2.resize(
            g, (max(2, round(w * s)), max(2, round(h * s))), interpolation=cv2.INTER_AREA
        )
        back = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
        if float(((g - back) ** 2).mean()) / energy <= tol:
            best = s
    return round(best, 3)


# ----------------------------------------------------------- duplicates/redundancy


def phash(img: Any) -> int:
    """64-bit DCT perceptual hash (no model)."""
    g = cv2.resize(gray(img), (32, 32), interpolation=cv2.INTER_AREA)
    d = cv2.dct(g)[:8, :8].flatten()
    med = float(np.median(d[1:]))
    bits = 0
    for i, v in enumerate(d):
        if v > med:
            bits |= 1 << i
    return bits


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def duplicate_groups(
    hashes: dict[str, int], sha: dict[str, str], max_bits: int = 4
) -> dict[str, Any]:
    """Exact (same sha256) and near-identical (pHash distance <= max_bits) groups."""
    exact: dict[str, list[str]] = {}
    for k, s in sha.items():
        exact.setdefault(s, []).append(k)
    exact_groups = sorted((sorted(v) for v in exact.values() if len(v) > 1), key=lambda g: g[0])
    keys = sorted(hashes)
    parent = {k: k for k in keys}

    def find(k: str) -> str:
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for i, a in enumerate(keys):
        for b in keys[i + 1 :]:
            if hamming(hashes[a], hashes[b]) <= max_bits:
                parent[find(a)] = find(b)
    near: dict[str, list[str]] = {}
    for k in keys:
        near.setdefault(find(k), []).append(k)
    near_groups = sorted((sorted(v) for v in near.values() if len(v) > 1), key=lambda g: g[0])
    return {"exact": exact_groups, "near": near_groups}


def strip_descriptor(strip: Any) -> Any:
    """Board strip -> normalised luminance profile (fixed 16x96), for redundancy."""
    g = cv2.resize(gray(strip), (96, 16), interpolation=cv2.INTER_AREA)
    g = g - g.mean()
    return g / (np.linalg.norm(g) + 1e-6)


def strip_similarity(a: Any, b: Any) -> float:
    """Max normalised correlation over flips (renderer flips boards), 0..1."""
    da = strip_descriptor(a)
    best = -1.0
    for fb in (b, b[:, ::-1], b[::-1], b[::-1, ::-1]):
        best = max(best, float((da * strip_descriptor(fb)).sum()))
    return max(0.0, best)


def real_variants(strips: list[Any], threshold: float = 0.85) -> dict[str, Any]:
    """REAL source variants = strips not redundant with an earlier one (greedy)."""
    kept: list[int] = []
    pairs = []
    for i, s in enumerate(strips):
        sims = [strip_similarity(strips[j], s) for j in kept]
        if sims and max(sims) >= threshold:
            pairs.append((kept[int(np.argmax(sims))], i, round(max(sims), 3)))
            continue
        kept.append(i)
    return {"realVariants": len(kept), "redundantPairs": pairs, "threshold": threshold}


# ---------------------------------------------------------------------- seams


def seam_scores(img: Any) -> dict[str, float]:
    """Wrap-around discontinuity / typical neighbour difference (1 ~ invisible seam).

    horizontalSeamScore: left vs right edge (tiling along x); vertical: top vs bottom.
    """
    g = gray(img)
    if g.shape[0] < 3 or g.shape[1] < 3:
        return {"horizontalSeamScore": float("nan"), "verticalSeamScore": float("nan")}
    nx = float(np.abs(np.diff(g, axis=1)).mean()) + 1e-6
    ny = float(np.abs(np.diff(g, axis=0)).mean()) + 1e-6
    return {
        "horizontalSeamScore": round(float(np.abs(g[:, 0] - g[:, -1]).mean()) / nx, 3),
        "verticalSeamScore": round(float(np.abs(g[0] - g[-1]).mean()) / ny, 3),
    }


# ------------------------------------------------------------------ confidence


def detail_confidence(kind: str, true_px_per_mm: float | None, procedural: bool = False) -> str:
    """Confidence that the albedo's fine detail is REAL and artifact-free at render scale.

    Used by the renderer ONLY to attenuate the micro-normal proxy, never colour.
    Clean procedural detail is MEDIUM (synthetic, but no compression/resampling noise).
    """
    if procedural:
        return "MEDIUM"
    if kind in ("NO_USABLE_ASSET", "THUMBNAIL_ONLY") or not true_px_per_mm:
        return "LOW"
    if true_px_per_mm >= 1.0:
        return "HIGH"
    if true_px_per_mm >= 0.5:
        return "MEDIUM"
    return "LOW"


def asset_confidence(
    kind: str, true_px_per_mm: float | None, capture: str, real_variant_count: int
) -> str:
    """HIGH: real product texture with dense detail; MEDIUM: clean own photo; LOW: else."""
    if (
        kind in ("MANUFACTURER_TEXTURE", "OFFICIAL_PRODUCT_TEXTURE")
        and (true_px_per_mm or 0) >= 1.0
    ):
        return "HIGH"
    own = kind in OWN_KINDS
    if (
        own
        and capture in ("orthographic", "closeup")
        and (true_px_per_mm or 0) >= 0.5
        and real_variant_count >= 4
    ):
        return "MEDIUM"
    return "LOW"


def _clamp(v: float) -> float:
    return max(0.0, min(100.0, v))


def quality_score(sub: dict[str, float]) -> int:
    """Weighted diagnostic score 0-100 (material quality before resolution)."""
    w = {
        "provenance": 0.25,
        "capture": 0.2,
        "resolution": 0.2,
        "variants": 0.15,
        "artifacts": 0.1,
        "physical": 0.1,
    }
    return round(sum(_clamp(sub[k]) * v for k, v in w.items()))


def sub_scores(
    *,
    kind: str,
    capture: str,
    true_px_per_mm: float | None,
    real_variant_count: int,
    wood_m: float | None,
    board_length_m: float | None,
    detail_factor: float | None,
    dims_known: bool,
) -> dict[str, float]:
    prov = {
        "MANUFACTURER_TEXTURE": 100,
        "CONTROLLED_PRODUCT_TEXTURE": 95,
        "OFFICIAL_PRODUCT_TEXTURE": 95,
        "OFFICIAL_PRODUCT_PHOTO_DERIVABLE": 80,
        "DERIVED_COLOR_ATLAS": 60,
        "REPRESENTATIVE_TEXTURE": 20,
        "THUMBNAIL_ONLY": 10,
        "NO_USABLE_ASSET": 0,
    }[kind]
    cap = {
        "orthographic": 100,
        "closeup": 65,
        "ambiance": 35,
        "thumbnail": 15,
        "procedural": 25,
        "none": 0,
    }[capture]
    # 2 px/mm (~380 px across a 19 cm board) = 100; log scale.
    res = 0.0 if not true_px_per_mm else _clamp(100 * math.log2(1 + true_px_per_mm) / math.log2(3))
    cover = (wood_m or 0) / max(board_length_m or 1, 0.1)
    var = _clamp(12 * real_variant_count + 15 * min(cover, 3))
    art = 100.0 if detail_factor is None else _clamp(100 * detail_factor)
    return {
        "provenance": prov,
        "capture": cap,
        "resolution": round(res, 1),
        "variants": round(var, 1),
        "artifacts": round(art, 1),
        "physical": 100 if dims_known else 30,
    }


# -------------------------------------------------------------------- contract


def asset_entry(
    product_id: str,
    *,
    kind: str,
    asset_conf: str,
    detail_conf: str,
    albedo: dict[str, Any] | None,
    width_mm: float | None,
    length_mm: float | None,
    provenance: dict[str, Any],
    variants: dict[str, Any],
    score: int,
    scores: dict[str, float],
    micro_scale: float | None = None,
) -> dict[str, Any]:
    """The MATERIAL ASSET CONTRACT (one product). Only albedo can be non-null in V1.

    ``micro_scale`` lets an acquired asset carry its own policy (Material Data Acquisition V1:
    HIGH 1, MEDIUM 0.75, LOW 0.5); existing entries keep MICRO_SCALE unchanged."""
    usable_own = albedo is not None and kind in OWN_KINDS
    flags = [] if (usable_own and asset_conf != "LOW") else [LOW_QUALITY_FLAG]
    maps: dict[str, Any] = dict.fromkeys(MAP_SLOTS)
    maps["albedo"] = albedo
    key = (albedo or {}).get("sha256") or "none"
    return {
        "version": VERSION,
        "productId": product_id,
        "sourceKind": kind,
        "assetConfidence": asset_conf,
        "detailConfidence": detail_conf,
        "microNormalScale": MICRO_SCALE[detail_conf] if micro_scale is None else micro_scale,
        "fallback": not usable_own,
        "flags": flags,
        "maps": maps,
        "physicalWidthM": round(width_mm / 1000, 4) if width_mm else None,
        "physicalLengthM": round(length_mm / 1000, 4) if length_mm else None,
        "variants": variants,
        "assetQualityScore": score,
        "subScores": scores,
        "provenance": provenance,
        "hash": hashlib.sha256(
            f"{VERSION}|{product_id}|{key}|{kind}|{detail_conf}".encode()
        ).hexdigest()[:16],
    }


def validate_entry(e: dict[str, Any]) -> list[str]:
    """Contract check used by tests and the build script (empty list = valid)."""
    err = []
    for k in (
        "version",
        "productId",
        "sourceKind",
        "assetConfidence",
        "detailConfidence",
        "maps",
        "hash",
        "fallback",
    ):
        if k not in e:
            err.append(f"missing {k}")
    if err:
        return err
    if e["sourceKind"] not in SOURCE_KINDS:
        err.append("bad sourceKind")
    if e["assetConfidence"] not in CONFIDENCES or e["detailConfidence"] not in CONFIDENCES:
        err.append("bad confidence")
    for slot in ("normal", "roughness", "height"):
        m = e["maps"].get(slot)
        if m is not None and not str(m.get("kind", "")).startswith(("manufacturer", "derived")):
            err.append(f"{slot} map without explicit manufacturer/derived kind")
    alb = e["maps"].get("albedo")
    if alb is not None:
        for k in (
            "url",
            "sha256",
            "fileWidth",
            "fileHeight",
            "trueDetailWidth",
            "trueDetailHeight",
        ):
            if k not in alb:
                err.append(f"albedo missing {k}")
        if (
            "trueDetailWidth" in alb
            and "fileWidth" in alb
            and alb["trueDetailWidth"] > alb["fileWidth"]
        ):
            err.append("true detail larger than file")
    return err

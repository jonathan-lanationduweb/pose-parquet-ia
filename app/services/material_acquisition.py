"""Material Data Acquisition V1 — turn REAL supplied photos into a reviewed board atlas.

Contract ``material-data-acquisition/1``. Pure, deterministic helpers used by
``scripts/material_acquisition.py`` (CLI) and ``scripts/material_intake_server.py`` (local UI).

Chain: original file (immutable, hashed) -> metadata -> quality checks -> manual wood quad
-> rectification (never upscaled) -> AUTO_CANDIDATE board boundaries -> HUMAN_REVIEWED boards
-> duplicate check -> deterministic atlas (master at true detail + capped runtime + mobile)
-> Material Assets V1 manifest entry.

Nothing here invents material detail: no upscaling, sharpening, colour correction, relighting,
normal/roughness generation. Every output pixel can answer "where do these pixels come from?".
Thresholds are a V1 HEURISTIC policy (documented in docs/material-data-acquisition-v1.md); quality
issues are WARNINGs for a human, not automatic rejections.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import stat
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import ExifTags, Image, ImageOps

from app.services import material_assets as ma

CONTRACT = "material-data-acquisition/1"
SOURCE_TYPES = ("MANUFACTURER", "CONTROLLED_PHOTO", "LEGACY_PRODUCT_PHOTO")
CAPTURE_TYPES = ("ALBEDO_REFERENCE", "FINISH_REFERENCE", "CALIBRATION_REFERENCE")
ACCEPTED_FORMATS = ("JPEG", "PNG", "TIFF", "WEBP")
#: Source type -> Material Assets V1 sourceKind (a Premibel photo is NOT a manufacturer texture).
KIND_OF_SOURCE = {
    "MANUFACTURER": "MANUFACTURER_TEXTURE",
    "CONTROLLED_PHOTO": "CONTROLLED_PRODUCT_TEXTURE",
    "LEGACY_PRODUCT_PHOTO": "DERIVED_COLOR_ATLAS",
}
#: px/mm policy V1 (heuristic).
PPM_CLASSES = ((2.0, "HIGH"), (1.0, "GOOD"), (0.5, "LOW"), (0.0, "VERY_LOW"))
#: Micro-normal proxy scale by detail confidence for acquired assets (base amplitude unchanged).
MICRO_SCALE = {"HIGH": 1.0, "MEDIUM": 0.75, "LOW": 0.5}
#: Runtime atlas cap. The renderer tile is 1280 px / 4.8 m = 0.267 px/mm today; 1.0 px/mm keeps
#: 3.7x headroom without shipping pixels nobody can display. The master keeps the true detail.
RUNTIME_MAX_PPM = 1.0
MOBILE_MAX_PPM = 0.5
MAX_ATLAS_SIDE = 4096  # runtime / mobile
MASTER_MAX_SIDE = 16383  # WebP limit: the master keeps the true detail
BOARD_STATUS = ("AUTO_CANDIDATE", "HUMAN_REVIEWED")


# ------------------------------------------------------------------- raw sources


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def classify_ppm(ppm: float | None) -> str:
    if not ppm or ppm <= 0:
        return "VERY_LOW"
    return next(name for limit, name in PPM_CLASSES if ppm >= limit)


def px_per_mm(pixels: float, millimetres: float | None) -> float | None:
    if not millimetres or millimetres <= 0 or pixels <= 0:
        return None
    return round(pixels / millimetres, 4)


def jpeg_quality_estimate(img: Image.Image) -> int | None:
    """libjpeg-style quality from the luminance quantisation table (None if not a JPEG)."""
    q = getattr(img, "quantization", None)
    if not q or 0 not in q:
        return None
    std = [
        16,
        11,
        10,
        16,
        24,
        40,
        51,
        61,
        12,
        12,
        14,
        19,
        26,
        58,
        60,
        55,
        14,
        13,
        16,
        24,
        40,
        57,
        69,
        56,
        14,
        17,
        22,
        29,
        51,
        87,
        80,
        62,
        18,
        22,
        37,
        56,
        68,
        109,
        103,
        77,
        24,
        35,
        55,
        64,
        81,
        104,
        113,
        92,
        49,
        64,
        78,
        87,
        103,
        121,
        120,
        101,
        72,
        92,
        95,
        98,
        112,
        100,
        103,
        99,
    ]
    table = list(q[0])
    scale = float(np.mean([t * 100 / s for t, s in zip(sorted(table), sorted(std), strict=False)]))
    quality = (200 - scale) / 2 if scale <= 100 else 5000 / scale
    return int(max(1, min(100, round(quality))))


def exif_summary(img: Image.Image) -> dict[str, Any]:
    ex = img.getexif()
    tags = {ExifTags.TAGS.get(k, str(k)): v for k, v in ex.items()}
    sub = ex.get_ifd(0x8769) if ex else {}
    for k, v in sub.items():
        tags[ExifTags.TAGS.get(k, str(k))] = v
    keep = (
        "Make",
        "Model",
        "DateTimeOriginal",
        "FocalLength",
        "FocalLengthIn35mmFilm",
        "DigitalZoomRatio",
        "Software",
    )
    out = {
        k: (float(tags[k]) if k.startswith(("Focal", "Digital")) else str(tags[k]))
        for k in keep
        if k in tags
    }
    out["hasExif"] = bool(tags)
    return out


def read_source(data: bytes) -> tuple[Image.Image, dict[str, Any]]:
    """Decode an original file WITHOUT transforming it (no EXIF rotation applied to the pixels)."""
    try:
        img = Image.open(io.BytesIO(data))
    except Exception as e:  # noqa: BLE001 - user-facing message
        raise ValueError(
            "fichier illisible : envoyer la photo originale en JPEG, PNG ou TIFF"
        ) from e
    fmt = (img.format or "").upper()
    if fmt not in ACCEPTED_FORMATS:
        raise ValueError(
            f"format {fmt or 'inconnu'} non pris en charge : envoyer le JPEG/PNG original "
            "(iPhone : Réglages > Appareil photo > Formats > « Le plus compatible »)"
        )
    img.load()
    facts = {
        "format": fmt,
        "width": img.width,
        "height": img.height,
        "bytes": len(data),
        "jpegQuality": jpeg_quality_estimate(img),
        "exif": exif_summary(img),
        "orientationTag": img.getexif().get(0x0112, 1),
    }
    return img, facts


def ingest_file(
    data: bytes,
    filename: str,
    product_dir: Path,
    *,
    capture_type: str,
    source_type: str,
    notes: str = "",
) -> dict[str, Any]:
    """Store an ORIGINAL file read-only under <product>/source/ and register it.

    Never overwrites; an already imported original is refused (EXACT_DUPLICATE)."""
    if capture_type not in CAPTURE_TYPES:
        raise ValueError(f"captureType must be one of {CAPTURE_TYPES}")
    if source_type not in SOURCE_TYPES:
        raise ValueError(f"sourceType must be one of {SOURCE_TYPES}")
    _, facts = read_source(data)
    digest = sha256_bytes(data)
    src_dir = product_dir / "source"
    src_dir.mkdir(parents=True, exist_ok=True)
    safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in Path(filename).name)
    target = src_dir / f"{digest[:12]}-{safe}"
    meta = load_metadata(product_dir)
    if any(s["originalHash"] == digest for s in meta["sources"]):
        raise FileExistsError(
            "EXACT_DUPLICATE: ce fichier original est déjà importé pour ce produit"
        )
    if target.exists():
        raise FileExistsError(f"{target.name} existe déjà")
    target.write_bytes(data)
    target.chmod(stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)  # originals are immutable
    record = {
        "sourceId": digest[:12],
        "captureType": capture_type,
        "sourceType": source_type,
        "sourceFilename": Path(filename).name,
        "storedAs": f"source/{target.name}",
        "originalHash": digest,
        "notes": notes,
        **facts,
    }
    meta["sources"].append(record)
    save_metadata(product_dir, meta)
    return record


def working_pixels(data: bytes) -> Any:
    """RGB pixels for analysis: EXIF orientation applied (lossless rotation), nothing else.
    The original file on disk is never touched."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    return np.asarray(img).copy()


def verify_raw(product_dir: Path, record: dict[str, Any]) -> bool:
    path = product_dir / record["storedAs"]
    return bool(path.exists() and sha256_bytes(path.read_bytes()) == record["originalHash"])


# --------------------------------------------------------------------- metadata


def empty_metadata(product_id: str) -> dict[str, Any]:
    return {
        "contract": CONTRACT,
        "productId": product_id,
        "boardWidthMm": None,
        "boardLengthMm": None,
        "capturedBoardCount": None,
        "photographer": None,
        "captureDate": None,
        "notes": "",
        "sources": [],
    }


def load_metadata(product_dir: Path) -> dict[str, Any]:
    path = product_dir / "metadata.json"
    if path.exists():
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return data
    return empty_metadata(product_dir.name)


def save_metadata(product_dir: Path, meta: dict[str, Any]) -> None:
    product_dir.mkdir(parents=True, exist_ok=True)
    (product_dir / "metadata.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


def validate_metadata(meta: dict[str, Any]) -> list[str]:
    err = []
    if meta.get("contract") != CONTRACT:
        err.append("contract")
    if not meta.get("productId"):
        err.append("productId")
    for k in ("boardWidthMm", "boardLengthMm"):
        v = meta.get(k)
        if not (isinstance(v, int | float) and 20 <= v <= 6000):
            err.append(f"{k} manquant ou invalide (dimensions physiques nécessaires au px/mm)")
    for s in meta.get("sources", []):
        if s.get("captureType") not in CAPTURE_TYPES:
            err.append(f"{s.get('sourceId')}: captureType")
        if s.get("sourceType") not in SOURCE_TYPES:
            err.append(f"{s.get('sourceId')}: sourceType")
        if not (isinstance(s.get("originalHash"), str) and len(s["originalHash"]) == 64):
            err.append(f"{s.get('sourceId')}: originalHash")
        for k in ("width", "height"):
            if not isinstance(s.get(k), int) or s[k] <= 0:
                err.append(f"{s.get('sourceId')}: {k}")
    return err


# ------------------------------------------------------------- geometry / rectify


def quad_px(quad_norm: list[list[float]], w: int, h: int) -> Any:
    q = np.array(quad_norm, np.float64)
    if q.shape != (4, 2) or not np.all((q >= 0) & (q <= 1)):
        raise ValueError("quad: 4 normalised points [start-left, start-right, end-right, end-left]")
    return q * np.array([w, h], np.float64)


def quad_perspective_deviation(q: Any) -> float:
    """Degrees by which the wood quad departs from a rectangle (0 = shot perpendicular)."""

    def ang(a: Any, b: Any) -> float:
        return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))

    def diff(a: float, b: float) -> float:
        d = abs((a - b + 180) % 360 - 180)
        return min(d, 180 - d)

    across = diff(ang(q[0], q[1]), ang(q[3], q[2]))
    along = diff(ang(q[0], q[3]), ang(q[1], q[2]))
    return round(max(across, along), 2)


def rectify(img: Any, quad_norm: list[list[float]]) -> tuple[Any, dict[str, Any]]:
    """Projective rectification of the wood quad. Output size = SHORTEST opposite edges in source
    pixels, so no part of the output is upsampled relative to its source side (no invented detail).
    Rows of the output follow the board LENGTH (start -> end), columns go across the boards."""
    h, w = img.shape[:2]
    q = quad_px(quad_norm, w, h)
    across = min(np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[2] - q[3]))
    along = min(np.linalg.norm(q[3] - q[0]), np.linalg.norm(q[2] - q[1]))
    ow, oh = max(2, int(math.floor(across))), max(2, int(math.floor(along)))
    dst = np.array([[0, 0], [ow - 1, 0], [ow - 1, oh - 1], [0, oh - 1]], np.float64)
    m = cv2.getPerspectiveTransform(q.astype(np.float32), dst.astype(np.float32))
    out = cv2.warpPerspective(
        img, m, (ow, oh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
    )
    return out, {
        "width": ow,
        "height": oh,
        "homography": [round(float(v), 8) for v in m.flatten()],
        "perspectiveDeviationDeg": quad_perspective_deviation(q),
    }


def line_direction_spread(gray: Any) -> dict[str, Any]:
    """Spread of long straight edges (board joints) orientations, in degrees. On a rectified
    orthographic image the joints are parallel; converging joints mean remaining perspective."""
    edges = cv2.Canny((gray * 255).astype(np.uint8) if gray.dtype != np.uint8 else gray, 40, 120)
    min_len = max(30, int(0.25 * max(gray.shape)))
    lines = cv2.HoughLinesP(
        edges, 1, np.pi / 360, threshold=60, minLineLength=min_len, maxLineGap=8
    )
    if lines is None or len(lines) < 3:
        return {
            "lines": 0 if lines is None else len(lines),
            "spreadDeg": None,
            "status": "AMBIGUOUS",
        }
    angs = np.array(
        [
            math.degrees(math.atan2(y2 - y1, x2 - x1)) % 180
            for x1, y1, x2, y2 in lines.reshape(-1, 4)
        ]
    )
    ref = float(np.median(angs))
    dev = np.abs((angs - ref + 90) % 180 - 90)
    main = angs[dev < 20]  # the dominant family (board joints)
    if len(main) < 3:
        return {"lines": int(len(lines)), "spreadDeg": None, "status": "AMBIGUOUS"}
    spread = float(np.percentile(main, 90) - np.percentile(main, 10))
    return {"lines": int(len(main)), "spreadDeg": round(spread, 2), "status": "MEASURED"}


# ---------------------------------------------------------------- quality checks


def check(status: str, value: Any, message: str) -> dict[str, Any]:
    return {"status": status, "value": value, "message": message}


def illumination_ratio(gray_u8: Any) -> dict[str, float]:
    """Large-scale light falloff on the rectified wood (boards run vertically).

    along: smooth profile ALONG the boards (rows), where wood varies little -> real lighting.
    across: LINEAR trend of column means; board-to-board colour differences are natural, so only
    a strong linear slope is reported (it cannot be separated from wood variation)."""
    g = gray_u8.astype(np.float64)
    rows = cv2.GaussianBlur(g.mean(1).reshape(-1, 1), (0, 0), max(2.0, g.shape[0] / 20)).ravel()
    along = float(np.percentile(rows, 95) / max(1.0, np.percentile(rows, 5)))
    cols = g.mean(0)
    x = np.linspace(-0.5, 0.5, cols.size)
    slope, icpt = np.polyfit(x, cols, 1)
    ends = [icpt - slope / 2, icpt + slope / 2]
    across = float(max(ends) / max(1.0, min(ends)))
    return {"along": round(along, 3), "across": round(across, 3)}


def quality_checks(
    img_rgb: Any,
    rectified: Any | None,
    facts: dict[str, Any],
    *,
    visible_width_mm: float | None,
    visible_length_mm: float | None,
    quad_deviation: float | None,
) -> dict[str, dict[str, Any]]:
    """PASS / WARNING / FAIL per criterion. Only FAIL blocks; WARNINGs need a human decision."""
    res: dict[str, dict[str, Any]] = {}
    region = rectified if rectified is not None else img_rgb
    g = cv2.cvtColor(region, cv2.COLOR_RGB2GRAY)
    # resolution / px/mm
    if rectified is not None and visible_width_mm:
        ppm_a = px_per_mm(rectified.shape[1], visible_width_mm)
        ppm_l = px_per_mm(rectified.shape[0], visible_length_mm) if visible_length_mm else None
        ppm = min(x for x in (ppm_a, ppm_l) if x) if ppm_a else None
        cls = classify_ppm(ppm)
        st = "PASS" if cls in ("GOOD", "HIGH") else "WARNING"
        if ppm_a and ppm_l:
            ratio = ppm_l / ppm_a
            ok = 0.8 <= ratio <= 1.25
            res["scaleConsistency"] = check(
                "PASS" if ok else "WARNING",
                round(ratio, 3),
                "échelles largeur/longueur cohérentes"
                if ok
                else "échelle incohérente : vérifier le nombre de lames, la largeur visible "
                "ou « lames entières en longueur »",
            )
        res["truePixelsPerMm"] = check(
            st,
            {"ppm": ppm, "across": ppm_a, "along": ppm_l, "class": cls},
            f"{ppm} px/mm réels ({cls}) ; cible ≥ 1, idéal ≥ 2",
        )
    else:
        res["truePixelsPerMm"] = check(
            "WARNING", None, "cadrer le bois et indiquer sa largeur réelle pour calculer le px/mm"
        )
    # blur: Laplacian variance (0-255 scale) — heuristic, to calibrate on the first real sessions
    lap = float(cv2.Laplacian(g, cv2.CV_64F).var())
    res["blur"] = check(
        "PASS" if lap >= 30 else "WARNING",
        round(lap, 1),
        "netteté (variance du Laplacien) ; seuil V1 heuristique 30, "
        "à calibrer sur les premières vraies photos",
    )
    # exposure
    hi = float((region.max(2) >= 250).mean() * 100)
    lo = float((region.max(2) <= 6).mean() * 100)
    st = "FAIL" if hi > 5 else "WARNING" if hi > 0.5 or lo > 1 else "PASS"
    res["exposure"] = check(
        st,
        {"highlightsClippedPercent": round(hi, 2), "shadowsClippedPercent": round(lo, 2)},
        "zones brûlées ou bouchées (le veinage y est perdu)",
    )
    # large-scale illumination variation (NOT corrected automatically)
    light = illumination_ratio(g)
    res["illuminationGradient"] = check(
        "PASS" if light["along"] <= 1.25 and light["across"] <= 1.6 else "WARNING",
        light,
        "chute de lumière (le long des lames ≤ 1,25 ; en travers ≤ 1,6, seuils V1) ; "
        "jamais corrigée automatiquement",
    )
    # perspective
    rect_lines = line_direction_spread(g)
    if quad_deviation is None:
        res["perspective"] = check(
            "WARNING", None, "cadrer les 4 coins du bois pour mesurer la perspective"
        )
    else:
        st = "PASS" if quad_deviation <= 3 else "WARNING"
        msg = (
            "prise quasi perpendiculaire"
            if st == "PASS"
            else "SOURCE_NOT_ORTHOGRAPHIC : redressée, mais le détail n'est pas uniforme"
        )
        res["perspective"] = check(
            st,
            {
                "perspectiveDeviation": quad_deviation,
                "rectifiedJointSpreadDeg": rect_lines["spreadDeg"],
                "joints": rect_lines["status"],
            },
            msg,
        )
    # compression / provenance of the file
    q = facts.get("jpegQuality")
    ex = facts.get("exif", {})
    warn = []
    if q is not None and q < 85:
        warn.append(f"JPEG qualité ≈{q}")
    if not ex.get("hasExif"):
        warn.append("aucune donnée EXIF (capture d'écran ou messagerie ?)")
    if (ex.get("DigitalZoomRatio") or 1) > 1.01:
        warn.append(f"zoom numérique ×{ex['DigitalZoomRatio']}")
    res["compression"] = check(
        "WARNING" if warn else "PASS",
        {"jpegQuality": q, "format": facts.get("format")},
        "; ".join(warn) or "fichier original apparemment non recompressé",
    )
    return res


# ------------------------------------------------------------------ board extraction


def board_candidates(rectified: Any, expected_px: float | None) -> dict[str, Any]:
    """Joint positions across the rectified wood (AUTO_CANDIDATE). Boards run vertically."""
    g = cv2.cvtColor(rectified, cv2.COLOR_RGB2GRAY).astype(np.float32)
    w = g.shape[1]
    dark = np.clip(cv2.GaussianBlur(g, (0, 0), max(2.0, w / 200)) - g, 0, None)
    grad = np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3))
    prof = (dark.mean(0) + 0.25 * grad.mean(0)).astype(np.float64)
    prof = np.convolve(prof, np.ones(3) / 3, mode="same")
    med = float(np.median(prof))
    mad = float(np.median(np.abs(prof - med))) + 1e-6
    bounds: list[dict[str, Any]] = [{"x": 0, "strength": None, "confident": True, "kind": "edge"}]
    if expected_px and expected_px > 8:
        n = int(round(w / expected_px))
        for k in range(1, n):
            c = k * w / n
            lo, hi = int(max(1, c - 0.25 * expected_px)), int(min(w - 2, c + 0.25 * expected_px))
            if hi <= lo:
                continue
            x = lo + int(np.argmax(prof[lo:hi]))
            z = (prof[x] - med) / mad
            bounds.append(
                {
                    "x": int(x),
                    "strength": round(float(z), 2),
                    "confident": bool(z >= 4.0),
                    "kind": "joint",
                }
            )
    bounds.append({"x": int(w), "strength": None, "confident": True, "kind": "edge"})
    ambiguous = [b for b in bounds if not b["confident"]]
    return {
        "status": "AUTO_CANDIDATE",
        "boundaries": bounds,
        "ambiguous": len(ambiguous),
        "message": "joints peu nets : à vérifier/déplacer à la main"
        if ambiguous
        else "joints candidats nets — à valider",
    }


def crop_boards(
    rectified: Any,
    xs: list[int],
    *,
    ppm: float,
    product_id: str,
    source_id: str,
    start_index: int = 0,
) -> list[dict[str, Any]]:
    """Board strips between consecutive boundaries (deterministic). Strips < 8 px are refused."""
    xs = sorted({int(x) for x in xs})
    out = []
    for i, (a, b) in enumerate(zip(xs[:-1], xs[1:], strict=True)):
        if b - a < 8:
            continue
        strip = np.ascontiguousarray(rectified[:, a:b])
        vid = f"{product_id}-{source_id}-v{start_index + i + 1:02d}"
        out.append(
            {
                "variantId": vid,
                "sourceId": source_id,
                "rect": [a, 0, b, int(rectified.shape[0])],
                "truePixelResolution": [int(b - a), int(rectified.shape[0])],
                "physicalMm": [round((b - a) / ppm, 1), round(rectified.shape[0] / ppm, 1)],
                "truePxPerMm": round(ppm, 4),
                "sha256": sha256_bytes(strip.tobytes() + f"{strip.shape}".encode()),
                "pixels": strip,
            }
        )
    return out


def board_width_check(
    variants: list[dict[str, Any]], board_width_mm: float | None, tol: float = 0.2
) -> dict[str, Any]:
    """Each reviewed strip should be ONE board: its measured width vs the catalogue width.
    A strip ~1.5x wider holds a hidden joint; a narrower one is a partial board."""
    if not board_width_mm:
        return {"status": "WARNING", "message": "largeur catalogue inconnue", "strips": []}
    strips = [
        {"variantId": v["variantId"], "ratio": round(v["physicalMm"][0] / board_width_mm, 3)}
        for v in variants
    ]
    bad = [x for x in strips if abs(x["ratio"] - 1) > tol]
    return {
        "status": "PASS" if not bad else "WARNING",
        "message": "chaque bande ≈ une lame"
        if not bad
        else f"BOARD_WIDTH_MISMATCH : {len(bad)} bande(s) ≠ largeur catalogue "
        "(joint caché, lame partielle ou mauvais nombre de lames)",
        "strips": strips,
    }


def compare_variants(variants: list[dict[str, Any]], near: float = 0.92) -> list[dict[str, Any]]:
    """EXACT_DUPLICATE (same pixels) / NEAR_DUPLICATE (similar profile or pHash). Never removes."""
    flags = []
    for i, a in enumerate(variants):
        for b in variants[i + 1 :]:
            if a["sha256"] == b["sha256"]:
                flags.append(
                    {
                        "a": a["variantId"],
                        "b": b["variantId"],
                        "kind": "EXACT_DUPLICATE",
                        "similarity": 1.0,
                    }
                )
                continue
            sim = ma.strip_similarity(a["pixels"], b["pixels"])
            hd = ma.hamming(ma.phash(a["pixels"]), ma.phash(b["pixels"]))
            if sim >= near or hd <= 6:
                flags.append(
                    {
                        "a": a["variantId"],
                        "b": b["variantId"],
                        "kind": "NEAR_DUPLICATE",
                        "similarity": round(sim, 3),
                        "phashBits": hd,
                    }
                )
    return flags


# ------------------------------------------------------------------------- atlas


def _resize_to_ppm(strip: Any, ppm: float, target: float) -> Any:
    if target >= ppm - 1e-9:
        return strip  # never upscale
    s = target / ppm
    h, w = strip.shape[:2]
    return cv2.resize(
        strip, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA
    )


def pack_atlas(
    variants: list[dict[str, Any]], max_ppm: float | None, max_side: int = MAX_ATLAS_SIDE
) -> tuple[Any, list[dict[str, Any]], float]:
    """Deterministic shelf packing. Boards are laid LENGTH-horizontal (renderer row format).
    All strips share one px/mm = min(true px/mm, cap): only DOWN-sampling, never up."""
    if not variants:
        raise ValueError("no reviewed board")
    common = min(v["truePxPerMm"] for v in variants)
    ppm = min(common, max_ppm) if max_ppm else common
    strips = []
    for v in variants:
        horiz = np.ascontiguousarray(np.rot90(v["pixels"], -1))  # length -> x
        strips.append((v["variantId"], _resize_to_ppm(horiz, v["truePxPerMm"], ppm)))
    longest = max(s.shape[1] for _, s in strips)
    if longest > max_side:  # still only a down-sample
        k = max_side / longest
        ppm *= k
        strips = [
            (
                i,
                cv2.resize(
                    s,
                    (max(1, int(s.shape[1] * k)), max(1, int(s.shape[0] * k))),
                    interpolation=cv2.INTER_AREA,
                ),
            )
            for i, s in strips
        ]
        longest = max(s.shape[1] for _, s in strips)
    order = sorted(strips, key=lambda t: (-t[1].shape[0], -t[1].shape[1], t[0]))
    shelves: list[dict[str, Any]] = []
    for vid, s in order:
        h, w = s.shape[:2]
        shelf = next((sh for sh in shelves if sh["h"] == h and sh["used"] + w <= longest), None)
        if shelf is None:
            shelf = {"y": sum(x["h"] for x in shelves), "h": h, "used": 0, "items": []}
            shelves.append(shelf)
        shelf["items"].append((vid, s, shelf["used"]))
        shelf["used"] += w
    height = sum(sh["h"] for sh in shelves)
    atlas = np.zeros((height, longest, 3), np.uint8)
    rows = []
    for sh in shelves:
        for vid, s, x in sh["items"]:
            atlas[sh["y"] : sh["y"] + s.shape[0], x : x + s.shape[1]] = s
            rows.append(
                {
                    "x": int(x),
                    "y": int(sh["y"]),
                    "w": int(s.shape[1]),
                    "h": int(s.shape[0]),
                    "variantId": vid,
                }
            )
    return atlas, rows, round(ppm, 4)


def encode_webp(rgb: Any, quality: int = 95) -> bytes:
    ok, buf = cv2.imencode(
        ".webp", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_WEBP_QUALITY, quality]
    )
    if not ok:
        raise RuntimeError("webp encode failed")
    return bytes(buf.tobytes())


def encode_jpeg(rgb: Any, quality: int = 95) -> bytes:
    ok, buf = cv2.imencode(
        ".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, quality]
    )
    if not ok:
        raise RuntimeError("jpeg encode failed")
    return bytes(buf.tobytes())


# ------------------------------------------------------------------------ policy


def confidence(
    source_type: str,
    ppm: float,
    *,
    orthographic: bool,
    diffuse: bool,
    real_variants: int,
    reviewed: bool,
) -> str:
    """HIGH: controlled/manufacturer >= 2 px/mm, orthographic, diffuse, >= 4 real boards, reviewed.
    MEDIUM: >= 1 px/mm, reviewed, >= 4 real boards (one limitation tolerated). LOW otherwise."""
    if not reviewed or source_type == "LEGACY_PRODUCT_PHOTO":
        return "LOW"
    if ppm >= 2.0 and orthographic and diffuse and real_variants >= 4:
        return "HIGH"
    if ppm >= 1.0 and real_variants >= 4 and (orthographic or diffuse):
        return "MEDIUM"
    return "LOW"


def load_product_dir(root: Path, product_id: str) -> Path:
    if not product_id or any(c in product_id for c in "/\\.:") or len(product_id) > 40:
        raise ValueError("productId invalide")
    return root / product_id

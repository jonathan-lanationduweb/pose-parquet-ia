"""Material Assets V1 — read-only audit of every catalogue product.

428 = 394 Premibel references + 34 inspirations.

    python -m scripts.audit_material_assets_v1

Looks for every LOCAL source of each product (catalogue fields, web assets, thumbnails,
official photos, room photos, existing atlases, JSON manifests, the read-only
``pose-parquet.com`` copy) and records what really exists. Writes
``review/material-assets-v1/audit/*.json|csv``. Modifies nothing.
"""

from __future__ import annotations

import csv
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.services import material_assets as ma

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT.parent / "pose-parquet.com"  # READ-ONLY
OUT = ROOT / "review/material-assets-v1/audit"
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".avif")
SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    ".mypy_cache",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
}

#: Thumbnails showing boards close up
#: (visual inventory of 13/10/2026, scripts/premibel_asset_inventory.py).
CLOSEUP_THUMBS = {
    "BAMB36103",
    "BAMB36110",
    "BAMB36126L_1",
    "BAMB36127L_1",
    "CHEN36243",
    "CHEN38163",
    "CHENF228",
    "CHENF238",
    "CHENF240",
    "CHENF2678",
    "CHENF2681",
    "F52386574",
    "MERB16001",
    "POINF38000",
    "POINF39030",
}
#: Official product photos present locally. Every one was inspected on 09/11/2026: all are
#: furnished ROOM AMBIANCES (perspective, furniture, local lighting) — none is a flat material view.
OFFICIAL_PHOTOS = {
    "CHENF39031": ["tools/local-demo-assets/premibel/CHENF39031.jpg"],
    "CHENF36014": ["tools/local-demo-assets/premibel/CHENF36014.jpg"],
    "CHENF36015": [
        "tools/local-demo-assets/premibel/CHENF36015.jpg",
        "web/assets/images/room-premibel-salon.jpg",
    ],
    "BTRPF39009": [
        "tools/local-demo-assets/premibel/BTRPF39009.png",
        "web/assets/images/room-premibel-piano.jpg",
    ],
    "POINF36005": ["tools/local-demo-assets/premibel/POINF36005.jpg"],
    "BTRP38006": ["web/assets/images/room-premibel-entree.jpg"],
    "BTRPF39005": ["web/assets/images/room-premibel-chambre.jpg"],
    "LAME16030": [
        "review/room-expansion/LAME16030.jpg",
        "web/assets/images/room-terrasse-premibel.jpg",
    ],
    "LAME16025": ["review/room-expansion/LAME16025.jpg"],
    "VLAME16010": ["review/room-expansion/VLAME16010.jpg"],
    "VLAME16012": ["review/room-expansion/VLAME16012.jpg"],
}
#: Representative atlas built from a product's own photo (web/data/parquets.json `ipe-terrasse`).
OWN_FAMILY_ATLAS = {"VLAME16012": "ipe-terrasse"}
#: Annotated wood quads of the import (colour fidelity reference).
SOURCE_REGIONS = {
    p["id"]: p["regions"]
    for p in json.loads(
        (ROOT / "web/data/materials/premibel-sources.json").read_text(encoding="utf-8")
    )["products"]
}


def load_catalogue() -> list[dict[str, Any]]:
    js = (
        "global.window={};require('./tools/premibel-catalog-data.js');require('./tools/parquet-inspirations.js');"
        "process.stdout.write(JSON.stringify([...window.PP_PREMIBEL_CATALOG,...window.PP_PARQUET_INSPIRATIONS]))"
    )
    out = subprocess.run(["node", "-e", js], cwd=ROOT, capture_output=True, check=True)
    data: list[dict[str, Any]] = json.loads(out.stdout.decode("utf-8"))
    over = json.loads(
        (ROOT / "web/data/materials/catalog-overrides.json").read_text(encoding="utf-8")
    )
    for p in data:
        if p["id"] in over:
            p.update(over[p["id"]])
    return data


def rel(p: Path) -> str:
    try:
        return p.relative_to(ROOT).as_posix()
    except ValueError:
        return "pose-parquet.com/" + p.relative_to(SITE).as_posix()


def discover(ids: list[str]) -> dict[str, list[str]]:
    """Every image file whose name carries a product id, in both repos."""
    pat = re.compile("|".join(sorted(map(re.escape, ids), key=len, reverse=True)), re.I)
    canon = {i.upper(): i for i in ids}
    hits: dict[str, list[str]] = {}
    for base in (ROOT, SITE):
        if not base.exists():
            continue
        for dp, dn, fn in os.walk(base):
            dn[:] = [d for d in dn if d not in SKIP_DIRS]
            for f in fn:
                if not f.lower().endswith(IMG_EXT):
                    continue
                m = pat.search(f)
                if m:
                    hits.setdefault(canon[m.group(0).upper()], []).append(rel(Path(dp) / f))
    return hits


def role(path: str) -> str:
    if path.startswith("pose-parquet.com/"):
        return "site-thumbnail-copy" if "/products/premibel/" in path else "site-image"
    if path.startswith("web/assets/products/premibel/materials/"):
        return "derived-atlas"
    if path.startswith("web/assets/products/premibel/"):
        return "catalogue-thumbnail"
    if "/local-demo-assets/premibel/thumb." in path:
        return "derived-thumbnail-crop"
    if path.startswith("tools/local-demo-assets/premibel/"):
        return "official-photo"
    if path.startswith(("review/", "experiments/")):
        return "review-derivative"
    return "other"


def img_facts(path: Path, with_detail: bool = True) -> dict[str, Any]:
    img = ma.read_rgb(path)
    h, w = img.shape[:2]
    f = {
        "path": rel(path),
        "fileWidth": w,
        "fileHeight": h,
        "bytes": path.stat().st_size,
        "sha256": ma.sha256_file(path),
    }
    f["phash"] = ma.phash(img)
    if with_detail:
        f["trueDetailFactor"] = ma.true_detail_factor(img)
    return f


def lab_mean(pixels: Any) -> Any:
    px = pixels.reshape(-1, 1, 3).astype(np.uint8)
    lab = cv2.cvtColor(px, cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float32)
    lab[:, 0] *= 100 / 255
    lab[:, 1:] -= 128
    return lab.mean(0)


def quad_pixels(img: Any, quad: list[list[float]]) -> Any:
    h, w = img.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    pts = np.array([[x * w, y * h] for x, y in quad], np.int32)
    cv2.fillPoly(mask, [pts], 1)
    return img[mask > 0]


def audit_atlas(
    pid: str, definition: dict[str, Any], status: str, own_photo: str | None
) -> dict[str, Any]:
    a = definition["atlas"]
    prov = definition.get("provenance", {})
    path = ROOT / "web" / a["url"]
    img = ma.read_rgb(path)
    H, W = img.shape[:2]
    rows = a["rows"]
    strips = [img[r["y"] : r["y"] + r["h"], r["x"] : r["x"] + r["w"]] for r in rows]
    used = sum(r["w"] * r["h"] for r in rows)
    ppm = float(a.get("ppm") or 0.6)
    src_ppm = prov.get("sourcePxPerMm")
    est = [ma.true_detail_factor(s) for s in strips if s.shape[1] >= 24]
    factor = (src_ppm / ppm) if src_ppm else (float(np.median(est)) if est else None)
    true_ppm = src_ppm if src_ppm else (ppm * factor if factor else None)
    ppm_source = "provenance" if src_ppm else "estimate"
    wood_m = sum(r["w"] for r in rows) / ppm / 1000
    variants = ma.real_variants(strips)
    seams = [ma.seam_scores(s)["horizontalSeamScore"] for s in strips]
    res: dict[str, Any] = {
        "productId": pid,
        "status": status,
        "atlasUrl": a["url"],
        "atlasVersion": a.get("version"),
        "sha256": ma.sha256_file(path),
        "fileWidth": W,
        "fileHeight": H,
        "bytes": path.stat().st_size,
        "ppm": ppm,
        "source": prov.get("source"),
        "sourceCapture": prov.get("sourceKind") or "ambiance",
        "sourcePxPerMm": src_ppm,
        "truePxPerMm": round(true_ppm, 3) if true_ppm else None,
        "truePxPerMmSource": ppm_source,
        "trueDetailFactorFromProvenance": round(src_ppm / ppm, 3) if src_ppm else None,
        "trueDetailFactorEstimated": round(float(np.median(est)), 3) if est else None,
        "trueDetailWidth": round(W * factor) if factor else None,
        "trueDetailHeight": round(H * factor) if factor else None,
        "generation": "scripts/import_premibel_material.py "
        "(perspective rectified, joints removed, lighting equalised)",
        "rows": len(rows),
        "rowLengthsM": [round(r["w"] / ppm / 1000, 2) for r in rows],
        "woodMeters": round(wood_m, 2),
        "usedAreaPct": round(100 * used / (W * H)),
        "realSourceVariants": variants["realVariants"],
        "redundantPairs": variants["redundantPairs"],
        "syntheticPresentationVariants": "4 flips x continuous start offset x stretch <=2x, "
        "then mirror extension (renderer)",
        "rowWrapSeamScoreMedian": round(float(np.nanmedian(seams)), 3) if seams else None,
        "seamNote": "rows are never wrapped: a board longer than its strip is stretched (<=2x) "
        "then MIRRORED, so no wrap seam; the score is informative only",
        "inherits": prov.get("inherits"),
        "limits": prov.get("limits") or prov.get("note"),
    }
    # Colour fidelity: mean CIELAB of the annotated wood in the source vs mean of the atlas strips.
    regions = SOURCE_REGIONS.get(pid, [])
    src_path = (
        ROOT / str(prov["source"])
        if prov.get("source") and not str(prov["source"]).startswith("http")
        else None
    )
    if src_path and not src_path.exists():
        src_path = ROOT / "web" / str(prov["source"]).removeprefix("web/")
    if src_path is None and own_photo:
        src_path = ROOT / own_photo
    if src_path and src_path.exists() and regions:
        src = ma.read_rgb(src_path)
        quads = [r["quad"] if isinstance(r, dict) else r for r in regions]
        px = np.concatenate([quad_pixels(src, q) for q in quads if q])
        atl = np.concatenate([s.reshape(-1, 3) for s in strips])
        d = lab_mean(atl) - lab_mean(px)
        res["colorDeltaE76VsSourceWood"] = round(float(np.linalg.norm(d)), 2)
        res["colorDeltaL"] = round(float(d[0]), 2)
    return res


def board_px(
    true_ppm: float | None, width_mm: float | None, length_mm: float | None
) -> dict[str, Any]:
    if not true_ppm or not width_mm:
        return {"effectivePixelsPerBoardWidth": None, "effectivePixelsPerBoardLength": None}
    return {
        "effectivePixelsPerBoardWidth": round(true_ppm * width_mm, 1),
        "effectivePixelsPerBoardLength": round(true_ppm * (length_mm or 0), 1)
        if length_mm
        else None,
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    cat = load_catalogue()
    ids = [p["id"] for p in cat]
    found = discover(ids)
    index = json.loads(
        (ROOT / "web/data/materials/premibel/index.json").read_text(encoding="utf-8")
    )["materials"]
    families = {
        m["id"]: m
        for m in json.loads((ROOT / "web/data/parquets.json").read_text(encoding="utf-8"))[
            "parquets"
        ]
    }

    # ---- current atlases (7 Premibel + the own-photo representative family)
    atlases: dict[str, dict[str, Any]] = {}
    for f in sorted((ROOT / "web/data/materials/premibel").glob("*.json")):
        if f.name == "index.json":
            continue
        pid = f.stem
        st = index.get(pid, {}).get("materialFidelity", "not-indexed")
        atlases[pid] = audit_atlas(pid, json.loads(f.read_text(encoding="utf-8")), st, None)
    for f in sorted((ROOT / "web/assets/products/premibel/materials").glob("*.atlas.webp")):
        pid = f.name.split(".")[0]
        if pid not in atlases:  # atlas file with no definition left (rejected import)
            img = ma.read_rgb(f)
            atlases[pid] = {
                "productId": pid,
                "status": index.get(pid, {}).get("materialFidelity", "orphan"),
                "atlasUrl": rel(f).removeprefix("web/"),
                "fileWidth": img.shape[1],
                "fileHeight": img.shape[0],
                "bytes": f.stat().st_size,
                "sha256": ma.sha256_file(f),
                "rejected": index.get(pid, {}).get("rejected"),
                "source": f"web/assets/products/premibel/{pid}.webp (324 px catalogue thumbnail)",
                "sourceCapture": "closeup-thumbnail",
                "trueDetailFactorEstimated": ma.true_detail_factor(img),
                "used": False,
            }
    for pid, fam in OWN_FAMILY_ATLAS.items():
        atlases[pid] = audit_atlas(
            pid, families[fam], "representative-family-from-own-photo", OFFICIAL_PHOTOS[pid][0]
        )
        atlases[pid]["family"] = fam

    # ---- per product
    rows_out: list[dict[str, Any]] = []
    thumbs_hash: dict[str, int] = {}
    thumbs_sha: dict[str, str] = {}
    for p in cat:
        pid = p["id"]
        insp = p.get("source") == "inspiration"
        files = sorted(set(found.get(pid, [])))
        roles: dict[str, list[str]] = {}
        for fp in files:
            roles.setdefault(role(fp), []).append(fp)
        thumb_path = ROOT / "web/assets/products/premibel" / f"{pid}.webp"
        thumb = img_facts(thumb_path) if thumb_path.exists() else None
        if thumb:
            thumbs_hash[pid] = thumb["phash"]
            thumbs_sha[pid] = thumb["sha256"]
        photos = [img_facts(ROOT / x) for x in OFFICIAL_PHOTOS.get(pid, []) if (ROOT / x).exists()]
        family = (p.get("renderProfile") or {}).get("materialFamily") or (
            p.get("renderMaterial") or {}
        ).get("family")
        renderable = p.get("renderable") is not False and bool(p.get("renderProfile"))
        atl = atlases.get(pid)
        atlas_used = atl is not None and str(atl.get("status")) in (
            "exact",
            "photo-derived",
            "representative-family-from-own-photo",
        )
        kinds = []
        if atlas_used:
            kinds.append("DERIVED_COLOR_ATLAS")
        if renderable and family:
            kinds.append("REPRESENTATIVE_TEXTURE")
        if thumb:
            kinds.append("THUMBNAIL_ONLY")
        kind = ma.best_kind(kinds)
        if insp:
            kind = "REPRESENTATIVE_TEXTURE" if family else "NO_USABLE_ASSET"
        best_src = max(photos, key=lambda x: x["fileWidth"] * x["fileHeight"]) if photos else thumb
        source_res = max(best_src["fileWidth"], best_src["fileHeight"]) if best_src else None
        if kind == "DERIVED_COLOR_ATLAS" and atl is not None:
            capture = "closeup" if str(atl.get("sourceCapture")) == "closeup" else "ambiance"
            true_ppm = atl.get("truePxPerMm")
            variants = atl.get("realSourceVariants") or 0
            wood = atl.get("woodMeters")
            factor = atl.get("trueDetailFactorFromProvenance") or atl.get(
                "trueDetailFactorEstimated"
            )
        elif kind == "REPRESENTATIVE_TEXTURE":
            capture, true_ppm, variants, wood, factor = "procedural", None, 0, None, None
            if family and families.get(family, {}).get("atlas"):
                capture = "ambiance"
        elif kind == "THUMBNAIL_ONLY" and thumb is not None:
            capture, true_ppm, variants, wood, factor = (
                "thumbnail",
                None,
                0,
                None,
                thumb["trueDetailFactor"],
            )
        else:
            capture, true_ppm, variants, wood, factor = "none", None, 0, None, None
        procedural = kind == "REPRESENTATIVE_TEXTURE" and capture == "procedural"
        aconf = ma.asset_confidence(kind, true_ppm, capture, variants)
        dconf = ma.detail_confidence(kind, true_ppm, procedural=procedural)
        subs = ma.sub_scores(
            kind=kind,
            capture=capture,
            true_px_per_mm=true_ppm,
            real_variant_count=variants,
            wood_m=wood,
            board_length_m=(p.get("lengthMm") or 0) / 1000 or None,
            detail_factor=factor,
            dims_known=bool(p.get("widthMm") and p.get("lengthMm")),
        )
        own_photo_note = None
        if photos:
            own_photo_note = "NON_DERIVABLE (room ambiance: perspective, furniture, local light)"
            if atlas_used:
                own_photo_note = (
                    "room ambiance; an atlas was extracted from its floor (LOW confidence)"
                )
        row = {
            "productId": pid,
            "kind": "inspiration" if insp else "product",
            "name": p.get("name"),
            "pattern": p.get("pattern"),
            "widthMm": p.get("widthMm"),
            "lengthMm": p.get("lengthMm"),
            "finish": p.get("finish"),
            "aspect": p.get("aspect"),
            "renderable": renderable,
            "family": family,
            "sourceKind": kind,
            "assetConfidence": aconf,
            "detailConfidence": dconf,
            "capture": capture,
            "trueSourceResolution": source_res,
            "bestOwnSource": best_src["path"] if best_src else None,
            "thumbnail": {
                k: thumb[k]
                for k in ("path", "fileWidth", "fileHeight", "bytes", "sha256", "trueDetailFactor")
            }
            if thumb
            else None,
            "officialPhotos": [
                {k: x[k] for k in ("path", "fileWidth", "fileHeight", "bytes", "sha256")}
                for x in photos
            ],
            "officialPhotoClass": own_photo_note,
            "imageSourceUrlCandidate": p.get("imageSourceUrl"),
            "productUrl": p.get("productUrl"),
            "atlas": pid if atl else None,
            "atlasUsed": atlas_used,
            "truePxPerMm": true_ppm,
            **board_px(true_ppm, p.get("widthMm"), p.get("lengthMm")),
            "realSourceVariants": variants,
            "woodMeters": wood,
            "assetQualityScore": ma.quality_score(subs),
            "subScores": subs,
            "filesFound": {k: len(v) for k, v in roles.items()},
            "surfaceMetadata": [
                t.strip() for t in str(p.get("aspect") or "").split(",") if t.strip()
            ],
        }
        rows_out.append(row)

    dups = ma.duplicate_groups(thumbs_hash, thumbs_sha)
    in_dup = {pid for g in dups["exact"] + dups["near"] for pid in g}
    for r in rows_out:
        r["thumbnailDuplicateOf"] = next(
            (g for g in dups["exact"] + dups["near"] if r["productId"] in g), None
        )

    # ---- summary
    def count(key: str, vals: tuple[str, ...]) -> dict[str, int]:
        return {v: sum(1 for r in rows_out if r[key] == v) for v in vals}

    bins = {"<400": 0, "400-799": 0, "800-1199": 0, "1200-1999": 0, ">=2000": 0, "none": 0}
    for r in rows_out:
        s = r["trueSourceResolution"]
        b = (
            "none"
            if not s
            else "<400"
            if s < 400
            else "400-799"
            if s < 800
            else "800-1199"
            if s < 1200
            else "1200-1999"
            if s < 2000
            else ">=2000"
        )
        bins[b] += 1
    fam_share: dict[str, int] = {}
    for r in rows_out:
        if r["sourceKind"] == "REPRESENTATIVE_TEXTURE":
            fam_share[r["family"]] = fam_share.get(r["family"], 0) + 1
    products = [r for r in rows_out if r["kind"] == "product"]
    own = [r for r in rows_out if r["sourceKind"] in ma.OWN_KINDS]
    ranked = sorted(rows_out, key=lambda r: (-r["assetQualityScore"], r["productId"]))
    renderable_rows = [r for r in rows_out if r["renderable"]]

    def reason(r: dict[str, Any]) -> str:
        parts = [r["sourceKind"], r["capture"]]
        if r["truePxPerMm"]:
            parts.append(
                f"{r['truePxPerMm']} true px/mm "
                f"({r['effectivePixelsPerBoardWidth']} px per board width)"
            )
        if r["realSourceVariants"]:
            parts.append(f"{r['realSourceVariants']} real strips, {r['woodMeters']} m of wood")
        if r["sourceKind"] == "REPRESENTATIVE_TEXTURE":
            parts.append(f"shared family {r['family']} ({fam_share.get(r['family'])} products)")
        if r["sourceKind"] == "THUMBNAIL_ONLY":
            parts.append(
                f"thumbnail {r['thumbnail']['fileWidth']}x{r['thumbnail']['fileHeight']} "
                "only, not renderable"
            )
        if r["sourceKind"] == "NO_USABLE_ASSET":
            parts.append("no image, no renderable material")
        return "; ".join(parts)

    summary = {
        "total": len(rows_out),
        "premibelProducts": len(products),
        "inspirations": len(rows_out) - len(products),
        "sourceKind": count("sourceKind", ma.SOURCE_KINDS),
        "assetConfidence": count("assetConfidence", ma.CONFIDENCES),
        "detailConfidence": count("detailConfidence", ma.CONFIDENCES),
        "trueSourceResolutionBins": bins,
        "thumbnailSizes": dict(
            sorted(
                {
                    f"{w}x{h}": sum(
                        1
                        for r in rows_out
                        if r["thumbnail"]
                        and (r["thumbnail"]["fileWidth"], r["thumbnail"]["fileHeight"]) == (w, h)
                    )
                    for w, h in {
                        (r["thumbnail"]["fileWidth"], r["thumbnail"]["fileHeight"])
                        for r in rows_out
                        if r["thumbnail"]
                    }
                }.items(),
                key=lambda kv: -kv[1],
            )
        ),
        "ownRealMaterial": {
            "count": len(own),
            "pctOfAll": round(100 * len(own) / len(rows_out), 1),
            "pctOfRenderable": round(100 * len(own) / max(1, len(renderable_rows)), 1),
            "ids": [r["productId"] for r in own],
        },
        "representativeShared": {
            "count": sum(fam_share.values()),
            "pctOfAll": round(100 * sum(fam_share.values()) / len(rows_out), 1),
            "byFamily": dict(sorted(fam_share.items(), key=lambda kv: -kv[1])),
        },
        "productsWithOfficialPhoto": sum(1 for r in rows_out if r["officialPhotos"]),
        "officialPhotosAllAmbiance": True,
        "manufacturerMaps": {"normal": 0, "roughness": 0, "height": 0},
        "duplicates": {
            "exactThumbnailGroups": len(dups["exact"]),
            "nearThumbnailGroups": len(dups["near"]),
            "productsInDuplicateGroups": len(in_dup),
        },
        "surfaceMetadataAvailable": {
            t: sum(1 for r in rows_out if t in r["surfaceMetadata"])
            for t in ("Brossé", "Vieilli", "Structuré", "Fumé", "Tramé", "Raboté", "Rustique")
        },
        "top20": [
            {"productId": r["productId"], "score": r["assetQualityScore"], "reason": reason(r)}
            for r in ranked[:20]
        ],
        "worst20": [
            {"productId": r["productId"], "score": r["assetQualityScore"], "reason": reason(r)}
            for r in ranked[-20:][::-1]
        ],
    }
    (OUT / "products.json").write_text(
        json.dumps(rows_out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (OUT / "atlases.json").write_text(
        json.dumps(atlases, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (OUT / "duplicates.json").write_text(
        json.dumps(dups, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (OUT / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    cols = [
        "productId",
        "kind",
        "sourceKind",
        "assetConfidence",
        "detailConfidence",
        "capture",
        "trueSourceResolution",
        "truePxPerMm",
        "effectivePixelsPerBoardWidth",
        "realSourceVariants",
        "assetQualityScore",
        "family",
        "bestOwnSource",
        "finish",
        "aspect",
    ]
    with (OUT / "products.csv").open("w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh)
        out.writerow(cols)
        for r in rows_out:
            out.writerow([r[c] for c in cols])
    print(
        json.dumps(
            {k: v for k, v in summary.items() if k not in ("top20", "worst20")}, ensure_ascii=False
        )
    )


if __name__ == "__main__":
    main()

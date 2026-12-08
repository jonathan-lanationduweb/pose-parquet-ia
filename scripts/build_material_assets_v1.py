"""Material Assets V1 — deterministic builder.

productId -> material asset contract (+ atlas only if a derivable source exists).

    python -m scripts.audit_material_assets_v1          # facts first (read-only)
    python -m scripts.build_material_assets_v1 [ID ...] # all products when no id

Writes ``web/data/material-assets-v1/manifest.json`` (sorted, no timestamps: same
inputs -> same bytes). Original assets are never modified.

Atlas generation is only allowed from a source classified MANUFACTURER_TEXTURE,
OFFICIAL_PRODUCT_TEXTURE or OFFICIAL_PRODUCT_PHOTO_DERIVABLE. The audit found none,
so no new pixel asset is produced: a product keeps its existing derived atlas (with
its TRUE detail declared) or falls back to its current representative material,
flagged LOW_QUALITY_MATERIAL_ASSET. Nothing is upscaled to look "HD".
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from app.services import material_assets as ma

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "review/material-assets-v1/audit"
OUT = ROOT / "web/data/material-assets-v1"
#: Kinds the AUDIT must never produce by itself: they only come from a reviewed acquisition.
DERIVABLE = {
    "MANUFACTURER_TEXTURE",
    "CONTROLLED_PRODUCT_TEXTURE",
    "OFFICIAL_PRODUCT_TEXTURE",
    "OFFICIAL_PRODUCT_PHOTO_DERIVABLE",
}
#: Material Data Acquisition V1 index (reviewed, validated acquisitions).
ACQUIRED = ROOT / "web/data/material-acquisition-v1/index.json"


def acquired_entry(row: dict[str, Any], acq: dict[str, Any]) -> dict[str, Any]:
    """Contract entry for a validated acquisition: its own albedo, its own provenance chain."""
    rt = acq["runtime"]
    albedo = {
        "kind": "acquired-board-atlas",
        "url": rt["url"],
        "sha256": rt["sha256"],
        "atlasVersion": rt["version"],
        "fileWidth": rt["width"],
        "fileHeight": rt["height"],
        "fileBytes": rt["bytes"],
        "trueDetailWidth": rt["width"],  # runtime atlas is a DOWN-sample of the master: all real
        "trueDetailHeight": rt["height"],
        "truePxPerMm": rt["ppm"],
        "truePxPerMmSource": "measured (rectified source / physical width)",
        "storedPxPerMm": rt["ppm"],
        "sourceTruePxPerMm": acq["sourceTruePxPerMm"],
        "effectivePixelsPerBoardWidth": round(rt["ppm"] * (row.get("widthMm") or 0), 1) or None,
        "effectivePixelsPerBoardLength": round(rt["ppm"] * (row.get("lengthMm") or 0), 1) or None,
        "colorSpace": "sRGB, untouched (no white balance, no relighting)",
        "gpuBytesRGBA": rt["width"] * rt["height"] * 4,
        "mobile": acq.get("mobile"),
        "master": acq.get("master"),
    }
    prov = {
        "contract": acq["contract"],
        "derived": True,
        "derivedFrom": [s["storedAs"] for s in acq["sources"]],
        "sources": acq["sources"],
        "variantIds": [v["variantId"] for v in acq["variants"]],
        "generation": "scripts/material_acquisition.py build (rectify, reviewed boards, atlas)",
        "boardReview": "HUMAN_REVIEWED",
        "fallbackMaterial": None,
    }
    variants = {
        "realSourceVariants": acq["realVariants"],
        "syntheticPresentationVariants": "4 flips x start offset x stretch <=2x (renderer)",
        "woodMeters": acq["woodMeters"],
        "duplicates": acq.get("duplicates", []),
    }
    subs = ma.sub_scores(
        kind=acq["sourceKind"],
        capture="orthographic" if acq.get("orthographic") else "ambiance",
        true_px_per_mm=acq["sourceTruePxPerMm"],
        real_variant_count=acq["realVariants"],
        wood_m=acq["woodMeters"],
        board_length_m=(row.get("lengthMm") or 0) / 1000 or None,
        detail_factor=None,
        dims_known=True,
    )
    return ma.asset_entry(
        row["productId"],
        kind=acq["sourceKind"],
        asset_conf=acq["assetConfidence"],
        detail_conf=acq["detailConfidence"],
        albedo=albedo,
        width_mm=row.get("widthMm"),
        length_mm=row.get("lengthMm"),
        provenance=prov,
        variants=variants,
        score=ma.quality_score(subs),
        scores=subs,
        micro_scale=acq["microNormalScale"],
    )


def albedo_of(atlas: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "derived-color-atlas",
        "url": atlas["atlasUrl"],
        "sha256": atlas["sha256"],
        "atlasVersion": atlas.get("atlasVersion"),
        "fileWidth": atlas["fileWidth"],
        "fileHeight": atlas["fileHeight"],
        "fileBytes": atlas["bytes"],
        "trueDetailWidth": atlas.get("trueDetailWidth") or atlas["fileWidth"],
        "trueDetailHeight": atlas.get("trueDetailHeight") or atlas["fileHeight"],
        "truePxPerMm": atlas.get("truePxPerMm"),
        "truePxPerMmSource": atlas.get("truePxPerMmSource"),
        "storedPxPerMm": atlas.get("ppm"),
        "effectivePixelsPerBoardWidth": row.get("effectivePixelsPerBoardWidth"),
        "effectivePixelsPerBoardLength": row.get("effectivePixelsPerBoardLength"),
        "colorSpace": "sRGB (decoded once to linear on the GPU path, unchanged)",
        "gpuBytesRGBA": atlas["fileWidth"] * atlas["fileHeight"] * 4,
    }


def build_entry(row: dict[str, Any], atlases: dict[str, Any]) -> dict[str, Any]:
    pid = row["productId"]
    atlas = atlases.get(pid) if row["atlasUsed"] else None
    kind = row["sourceKind"]
    if kind in DERIVABLE:  # never reached with today's data (audit: 0 such sources)
        raise NotImplementedError(
            f"{pid}: derivable source found — implement + review its extraction first"
        )
    albedo = albedo_of(atlas, row) if atlas else None
    prov: dict[str, Any] = {
        "bestOwnSource": row.get("bestOwnSource"),
        "officialPhotos": [p["path"] for p in row.get("officialPhotos", [])],
        "officialPhotoClass": row.get("officialPhotoClass"),
        "imageSourceUrlCandidate": row.get("imageSourceUrlCandidate"),
        "derived": bool(atlas),
        "derivedFrom": atlas.get("source") if atlas else None,
        "generation": atlas.get("generation") if atlas else None,
        "colorDeltaE76VsSourceWood": atlas.get("colorDeltaE76VsSourceWood") if atlas else None,
        "fallbackMaterial": None
        if atlas
        else (f"representative:{row['family']}" if row.get("family") else None),
        "atlasGeneration": "none: no MANUFACTURER/OFFICIAL texture or derivable product "
        "photo exists locally",
    }
    variants = {
        "realSourceVariants": row.get("realSourceVariants") or 0,
        "syntheticPresentationVariants": atlas.get("syntheticPresentationVariants")
        if atlas
        else ("procedural family generator (not product wood)" if row.get("family") else None),
        "woodMeters": row.get("woodMeters"),
    }
    entry = ma.asset_entry(
        pid,
        kind=kind,
        asset_conf=row["assetConfidence"],
        detail_conf=row["detailConfidence"],
        albedo=albedo,
        width_mm=row.get("widthMm"),
        length_mm=row.get("lengthMm"),
        provenance=prov,
        variants=variants,
        score=row["assetQualityScore"],
        scores=row["subScores"],
    )
    entry["sourceWidth"] = max(
        (p["fileWidth"] for p in row.get("officialPhotos", [])),
        default=(row.get("thumbnail") or {}).get("fileWidth"),
    )
    entry["sourceHeight"] = max(
        (p["fileHeight"] for p in row.get("officialPhotos", [])),
        default=(row.get("thumbnail") or {}).get("fileHeight"),
    )
    errors = ma.validate_entry(entry)
    if errors:
        raise ValueError(f"{pid}: {errors}")
    return entry


def runtime_index(manifest: dict[str, Any]) -> dict[str, Any]:
    """Compact browser index (the full contract stays in manifest.json)."""
    out: dict[str, Any] = {}
    for pid, e in manifest["assets"].items():
        alb = e["maps"]["albedo"]
        r: dict[str, Any] = {
            "h": e["hash"],
            "k": e["sourceKind"],
            "a": e["assetConfidence"],
            "d": e["detailConfidence"],
            "m": e["microNormalScale"],
            "f": e["fallback"],
            "sw": e.get("sourceWidth"),
            "sh": e.get("sourceHeight"),
            "v": e["variants"]["realSourceVariants"],
        }
        if alb:
            r["u"], r["s"] = alb["url"], alb["sha256"][:16]
            r["fw"], r["fh"] = alb["fileWidth"], alb["fileHeight"]
            r["tw"], r["th"] = alb["trueDetailWidth"], alb["trueDetailHeight"]
            r["p"], r["bw"] = alb["truePxPerMm"], alb["effectivePixelsPerBoardWidth"]
        out[pid] = r
    return {"version": manifest["version"], "assets": out}


def build_manifest(
    ids: list[str] | None = None, out_dir: Path = OUT, acquired_path: Path = ACQUIRED
) -> dict[str, Any]:
    """Rebuild manifest.json + runtime.json. Validated acquisitions override the audit row."""
    rows = {
        r["productId"]: r for r in json.loads((AUDIT / "products.json").read_text(encoding="utf-8"))
    }
    atlases = json.loads((AUDIT / "atlases.json").read_text(encoding="utf-8"))
    acquired = (
        json.loads(acquired_path.read_text(encoding="utf-8"))["products"]
        if acquired_path.exists()
        else {}
    )
    ids = ids or []
    unknown = [i for i in ids if i not in rows]
    if unknown:
        raise SystemExit(f"unknown product ids: {unknown}")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "manifest.json"
    manifest = (
        json.loads(path.read_text(encoding="utf-8")) if path.exists() and ids else {"assets": {}}
    )
    for pid in ids or sorted(rows):
        acq = acquired.get(pid)
        if acq and acq.get("status") == "VALIDATED":
            manifest["assets"][pid] = acquired_entry(rows[pid], acq)
        else:
            manifest["assets"][pid] = build_entry(rows[pid], atlases)
        errors = ma.validate_entry(manifest["assets"][pid])
        if errors:
            raise ValueError(f"{pid}: {errors}")
    manifest = {
        "schema": "pose-parquet/material-assets@1",
        "version": ma.VERSION,
        "note": "Best REAL material asset per product. maps.normal/roughness/height stay null "
        "until a real manufacturer map exists (a derived map must be named derived*). "
        "No upscaling, no generated detail.",
        "assets": dict(sorted(manifest["assets"].items())),
    }
    path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1, sort_keys=False) + "\n", encoding="utf-8"
    )
    (out_dir / "runtime.json").write_text(
        json.dumps(runtime_index(manifest), ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*")
    args = ap.parse_args()
    manifest = build_manifest(args.ids)
    own = [k for k, v in manifest["assets"].items() if not v["fallback"]]
    print(f"{len(manifest['assets'])} entries, {len(own)} with own albedo: {own}")


if __name__ == "__main__":
    main()

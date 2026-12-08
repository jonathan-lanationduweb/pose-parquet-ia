"""Material Data Acquisition V1 — intake, review and build of REAL product material photos.

    python -m scripts.material_acquisition ingest CHENF39031 albedo-01.jpg \
        --type ALBEDO_REFERENCE --source CONTROLLED_PHOTO
    python -m scripts.material_acquisition frame CHENF39031 <sourceId> \
        --quad x0,y0,x1,y1,x2,y2,x3,y3 --boards 6
        (4 normalised corners: start-left, start-right, end-right, end-left)
    python -m scripts.material_acquisition review CHENF39031 <sourceId> --xs 0,450,...
    python -m scripts.material_acquisition build CHENF39031
    python -m scripts.material_acquisition status CHENF39031
    python -m scripts.material_acquisition queue   # material-acquisition-queue.csv

Local UI: ``python -m scripts.material_intake_server`` (tools/material-intake.html).
Originals live in datasets/private-real/material-intake-v1/<productId>/source/
(not in Git, read-only, hashed). Contract ``material-data-acquisition/1``;
see docs/material-data-acquisition-v1.md.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.services import material_acquisition as acq

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "review/material-assets-v1/audit/products.json"
FINISH = ROOT / "review/material-finish-v1/finish-matrix.json"
FAMILIES = ROOT / "web/data/parquets.json"
BENCHMARK_PRODUCTS = (
    "CHENF39031",
    "CHENF36014",
    "CHENF36015",
    "CHEN38163",
    "CHEN39225",
    "BTRPF39009",
    "POINF36005",
)


@dataclass(frozen=True)
class Paths:
    intake: Path = ROOT / "datasets/private-real/material-intake-v1"
    web_assets: Path = ROOT / "web/assets/products/premibel/controlled"
    data: Path = ROOT / "web/data/material-acquisition-v1"
    manifest_out: Path = ROOT / "web/data/material-assets-v1"


DEFAULT = Paths()


def web_relative(path: Path) -> str:
    """Path as the renderer fetches it (relative to web/, may climb to review/ for dry runs)."""
    return Path(os.path.relpath(path.resolve(), (ROOT / "web").resolve())).as_posix()


def catalog() -> dict[str, dict[str, Any]]:
    return {r["productId"]: r for r in json.loads(AUDIT.read_text(encoding="utf-8"))}


def product_dir(paths: Paths, pid: str) -> Path:
    if pid not in catalog():
        raise ValueError(f"référence inconnue du catalogue : {pid}")
    return acq.load_product_dir(paths.intake, pid)


def init_metadata(paths: Paths, pid: str) -> dict[str, Any]:
    d = product_dir(paths, pid)
    meta = acq.load_metadata(d)
    row = catalog()[pid]
    meta["boardWidthMm"] = meta.get("boardWidthMm") or row.get("widthMm")
    meta["boardLengthMm"] = meta.get("boardLengthMm") or row.get("lengthMm")
    acq.save_metadata(d, meta)
    return meta


def load_review(d: Path) -> dict[str, Any]:
    p = d / "review.json"
    if p.exists():
        data: dict[str, Any] = json.loads(p.read_text(encoding="utf-8"))
        return data
    return {"contract": acq.CONTRACT, "sources": {}}


def save_review(d: Path, review: dict[str, Any]) -> None:
    (d / "review.json").write_text(
        json.dumps(review, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


def source_record(meta: dict[str, Any], sid: str) -> dict[str, Any]:
    rec: dict[str, Any] | None = next((s for s in meta["sources"] if s["sourceId"] == sid), None)
    if rec is None:
        raise KeyError(f"source {sid} inconnue")
    return rec


def ingest(
    paths: Paths,
    pid: str,
    name: str,
    data: bytes,
    *,
    capture_type: str,
    source_type: str,
    notes: str = "",
) -> dict[str, Any]:
    init_metadata(paths, pid)
    return acq.ingest_file(
        data,
        name,
        product_dir(paths, pid),
        capture_type=capture_type,
        source_type=source_type,
        notes=notes,
    )


def working(paths: Paths, pid: str, sid: str) -> Any:
    d = product_dir(paths, pid)
    rec = source_record(acq.load_metadata(d), sid)
    if not acq.verify_raw(d, rec):
        raise RuntimeError(f"source {sid} modifiée ou absente : hash différent de l'original")
    return acq.working_pixels((d / rec["storedAs"]).read_bytes())


def frame(
    paths: Paths,
    pid: str,
    sid: str,
    quad: list[list[float]],
    *,
    boards: int | None = None,
    visible_width_mm: float | None = None,
    full_length: bool = True,
) -> dict[str, Any]:
    """Crop/perspective of the wood + checks + AUTO_CANDIDATE boards.

    The raw original and the rectified image are stored separately."""
    d = product_dir(paths, pid)
    meta = init_metadata(paths, pid)
    rec = source_record(meta, sid)
    img = working(paths, pid, sid)
    rect, info = acq.rectify(img, quad)
    width_mm = visible_width_mm or ((boards or 0) * (meta["boardWidthMm"] or 0)) or None
    length_mm = meta["boardLengthMm"] if full_length else None
    checks = acq.quality_checks(
        img,
        rect,
        rec,
        visible_width_mm=width_mm,
        visible_length_mm=length_mm,
        quad_deviation=info["perspectiveDeviationDeg"],
    )
    ppm_info = checks["truePixelsPerMm"]["value"] or {}
    ppm = ppm_info.get("ppm")  # conservative (min of both axes): used for the asset's true detail
    across = ppm_info.get(
        "across"
    )  # boards are counted ACROSS: expected board width uses this axis
    expected = across * meta["boardWidthMm"] if across and meta.get("boardWidthMm") else None
    cand = acq.board_candidates(rect, expected)
    work = d / "work"
    work.mkdir(exist_ok=True)
    rect_png = work / f"{sid}-rectified.png"
    cv2.imwrite(str(rect_png), cv2.cvtColor(rect, cv2.COLOR_RGB2BGR))
    review = load_review(d)
    review["sources"][sid] = {
        "quad": quad,
        "boards": boards,
        "visibleWidthMm": width_mm,
        "visibleLengthMm": length_mm,
        "rectified": {
            **info,
            "path": f"work/{rect_png.name}",
            "sha256": acq.sha256_bytes(rect.tobytes()),
        },
        "truePxPerMm": ppm,
        "checks": checks,
        "candidates": cand,
        "boardStatus": "AUTO_CANDIDATE",
        "xs": [b["x"] for b in cand["boundaries"]],
        "excluded": [],
    }
    if rec["captureType"] != "ALBEDO_REFERENCE":
        review["sources"][sid]["boardStatus"] = "NOT_USED_FOR_ALBEDO"
    save_review(d, review)
    result: dict[str, Any] = review["sources"][sid]
    return result


def review_boards(
    paths: Paths, pid: str, sid: str, xs: list[int], excluded: list[str] | None = None
) -> dict[str, Any]:
    """A human accepted/moved/added/removed joints: the boards become HUMAN_REVIEWED."""
    d = product_dir(paths, pid)
    review = load_review(d)
    s = review["sources"].get(sid)
    if not s:
        raise KeyError("cadrer la source avant de valider les lames")
    w = s["rectified"]["width"]
    xs = sorted({max(0, min(w, int(x))) for x in xs} | {0, w})
    s.update({"xs": xs, "excluded": sorted(excluded or []), "boardStatus": "HUMAN_REVIEWED"})
    save_review(d, review)
    out: dict[str, Any] = s
    return out


def collect_variants(
    paths: Paths, pid: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    d = product_dir(paths, pid)
    meta, review = acq.load_metadata(d), load_review(d)
    variants: list[dict[str, Any]] = []
    used_sources = []
    for rec in meta["sources"]:
        s = review["sources"].get(rec["sourceId"])
        if (
            rec["captureType"] != "ALBEDO_REFERENCE"
            or not s
            or s["boardStatus"] != "HUMAN_REVIEWED"
        ):
            continue
        img = working(paths, pid, rec["sourceId"])
        rect, _ = acq.rectify(img, s["quad"])
        got = acq.crop_boards(
            rect, s["xs"], ppm=s["truePxPerMm"], product_id=pid, source_id=rec["sourceId"]
        )
        got = [v for v in got if v["variantId"] not in s["excluded"]]
        variants += got
        used_sources.append(
            {
                k: rec[k]
                for k in (
                    "sourceId",
                    "sourceType",
                    "captureType",
                    "storedAs",
                    "originalHash",
                    "width",
                    "height",
                )
            }
        )
    return variants, used_sources, {"meta": meta, "review": review}


def build(
    paths: Paths, pid: str, *, update_manifest: bool = True, accept_fail: bool = False
) -> dict[str, Any]:
    """Validated boards -> master/runtime/mobile atlases + material definition + manifest entry."""
    d = product_dir(paths, pid)
    meta = init_metadata(paths, pid)
    errors = acq.validate_metadata(meta)
    if errors:
        raise ValueError(f"metadata invalide : {errors}")
    variants, sources, ctx = collect_variants(paths, pid)
    if not variants:
        raise ValueError("aucune lame HUMAN_REVIEWED : valider les lames avant de générer l'asset")
    srcs = {r["sourceId"]: r for r in meta["sources"]}
    fails = [
        (sid, k)
        for sid, s in ctx["review"]["sources"].items()
        for k, c in s["checks"].items()
        if c["status"] == "FAIL" and srcs[sid]["captureType"] == "ALBEDO_REFERENCE"
    ]
    if fails and not accept_fail:
        raise ValueError(
            f"contrôles en échec (FAIL) : {fails} — refaire la photo ou accepter explicitement"
        )
    width_check = acq.board_width_check(variants, meta["boardWidthMm"])
    dups = acq.compare_variants(variants)
    exact = {f["b"] for f in dups if f["kind"] == "EXACT_DUPLICATE"}
    kept = [v for v in variants if v["variantId"] not in exact]  # an exact duplicate counts once
    source_types = {s["sourceType"] for s in sources}
    stype = (
        "MANUFACTURER"
        if "MANUFACTURER" in source_types
        else "CONTROLLED_PHOTO"
        if "CONTROLLED_PHOTO" in source_types
        else "LEGACY_PRODUCT_PHOTO"
    )
    reviews = [ctx["review"]["sources"][s["sourceId"]] for s in sources]
    ppm_src = min(v["truePxPerMm"] for v in kept)
    orthographic = all(r["checks"]["perspective"]["status"] == "PASS" for r in reviews)
    diffuse = all(
        r["checks"]["exposure"]["status"] == "PASS"
        and r["checks"]["illuminationGradient"]["status"] == "PASS"
        for r in reviews
    )
    near = {f["b"] for f in dups if f["kind"] == "NEAR_DUPLICATE"}
    real = len([v for v in kept if v["variantId"] not in near])
    conf = acq.confidence(
        stype,
        ppm_src,
        orthographic=orthographic,
        diffuse=diffuse,
        real_variants=real,
        reviewed=True,
    )
    if width_check["status"] != "PASS" and conf != "LOW":
        conf = (
            "MEDIUM" if conf == "HIGH" else "LOW"
        )  # a strip that is not one board is a limitation
    outputs: dict[str, Any] = {}
    for name, cap in (
        ("master", None),
        ("runtime", acq.RUNTIME_MAX_PPM),
        ("mobile", acq.MOBILE_MAX_PPM),
    ):
        side = acq.MASTER_MAX_SIDE if name == "master" else acq.MAX_ATLAS_SIDE
        atlas, rows, ppm = acq.pack_atlas(kept, cap, side)
        data = acq.encode_webp(atlas)
        sha = acq.sha256_bytes(data)
        version = hashlib.sha256(atlas.tobytes()).hexdigest()[:16]
        if name == "master":
            target = d / "build" / "atlas-master.webp"  # private: true detail kept, never in Git
            url = None
        else:
            target = (
                paths.web_assets
                / pid
                / ("atlas.webp" if name == "runtime" else "atlas-mobile.webp")
            )
            url = web_relative(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        outputs[name] = {
            "url": url,
            "path": target.relative_to(ROOT).as_posix()
            if target.is_relative_to(ROOT)
            else target.as_posix(),
            "sha256": sha,
            "version": version,
            "width": int(atlas.shape[1]),
            "height": int(atlas.shape[0]),
            "bytes": len(data),
            "jpegBytesQ95": len(acq.encode_jpeg(atlas)),
            "ppm": ppm,
            "rows": rows,
            "gpuBytesRGBA": int(atlas.shape[0] * atlas.shape[1] * 4),
        }
    kind = acq.KIND_OF_SOURCE[stype]
    rt = outputs["runtime"]
    entry = {
        "contract": acq.CONTRACT,
        "status": "VALIDATED",
        "productId": pid,
        "pattern": "lames",
        "widthMm": catalog()[pid].get("widthMm"),
        "lengthMm": catalog()[pid].get("lengthMm"),
        "sourceType": stype,
        "sourceKind": kind,
        "assetConfidence": conf,
        "detailConfidence": conf,
        "microNormalScale": acq.MICRO_SCALE[conf],
        "sourceTruePxPerMm": round(ppm_src, 4),
        "sourcePpmClass": acq.classify_ppm(ppm_src),
        "orthographic": orthographic,
        "diffuse": diffuse,
        "realVariants": real,
        "woodMeters": round(sum(v["physicalMm"][1] for v in kept) / 1000, 2),
        "duplicates": dups,
        "boardWidthCheck": width_check,
        "sources": sources,
        "variants": [{k: v[k] for k in v if k != "pixels"} for v in kept],
        "runtime": {
            k: rt[k]
            for k in ("url", "sha256", "version", "width", "height", "bytes", "ppm", "gpuBytesRGBA")
        },
        "mobile": {
            k: outputs["mobile"][k]
            for k in ("url", "sha256", "version", "width", "height", "bytes", "ppm")
        },
        "master": {
            k: outputs["master"][k]
            for k in ("path", "sha256", "version", "width", "height", "bytes", "ppm")
        },
        "formatComparison": {
            n: {"webpQ95": o["bytes"], "jpegQ95": o["jpegBytesQ95"]} for n, o in outputs.items()
        },
        "annotationsHash": hashlib.sha256(
            json.dumps(
                {
                    s: {k: r[k] for k in ("quad", "xs", "excluded")}
                    for s, r in ctx["review"]["sources"].items()
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()[:16],
        "definition": web_relative(paths.data / f"{pid}.json"),
    }
    definition = material_definition(pid, rt, entry)
    paths.data.mkdir(parents=True, exist_ok=True)
    (paths.data / f"{pid}.json").write_text(
        json.dumps(definition, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    index_path = paths.data / "index.json"
    index: dict[str, Any] = (
        json.loads(index_path.read_text(encoding="utf-8"))
        if index_path.exists()
        else {"contract": acq.CONTRACT, "products": {}}
    )
    index["products"][pid] = entry
    index["products"] = dict(sorted(index["products"].items()))
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if update_manifest:
        from scripts.build_material_assets_v1 import build_manifest

        build_manifest(out_dir=paths.manifest_out, acquired_path=index_path)
    return entry


def material_definition(pid: str, rt: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    """Renderer material (same format as the existing exact materials). Joints/bevel inherited from
    the product's representative family; base/grain are STATISTICS of the atlas, not a recolour."""
    row = catalog()[pid]
    fams = {m["id"]: m for m in json.loads(FAMILIES.read_text(encoding="utf-8"))["parquets"]}
    fam = fams.get(row.get("family") or "", fams["chene-naturel"])
    atlas_path = (ROOT / "web" / rt["url"]).resolve()
    pixels = None
    if atlas_path.exists():
        bgr = cv2.imdecode(np.frombuffer(atlas_path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if bgr is not None:
            pixels = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    texture = dict(fam["texture"])
    if pixels is not None:
        rgb = pixels.reshape(-1, 3).astype(np.float64)
        lum = rgb @ [0.2126, 0.7152, 0.0722]
        texture["base"] = [int(round(v)) for v in rgb[lum >= np.percentile(lum, 35)].mean(0)]
        texture["grain"] = [int(round(v)) for v in rgb[lum <= np.percentile(lum, 15)].mean(0)]
    return {
        "id": f"controlled-{pid}",
        "name": f"Matière acquise {pid}",
        "slug": f"controlled-{pid.lower()}",
        "wood": fam.get("wood", "Chêne"),
        "tone": fam.get("tone"),
        "finish": row.get("finish") or fam.get("finish"),
        "boardWidth": (row.get("widthMm") or 0) / 1000,
        "boardLength": (row.get("lengthMm") or 0) / 1000,
        "defaultPattern": "lames",
        "compatiblePatterns": ["lames"],
        "texture": texture,
        "atlas": {
            "url": rt["url"],
            "ppm": rt["ppm"],
            "version": rt["version"],
            "rows": [{k: r[k] for k in ("x", "y", "w", "h")} for r in rt["rows"]],
        },
        "provenance": {
            "kind": "controlled"
            if entry["sourceType"] != "LEGACY_PRODUCT_PHOTO"
            else "legacy-acquired",
            "contract": acq.CONTRACT,
            "product": pid,
            "sourceType": entry["sourceType"],
            "sources": entry["sources"],
            "variants": entry["variants"],
            "sourcePxPerMm": entry["sourceTruePxPerMm"],
            "runtimePxPerMm": rt["ppm"],
            "inherits": fam["id"],
            "inheritedFields": ["joint", "bevel", "sheen", "finish"],
            "limits": "Couleur et veinage de la photo, non corrigés. "
            "Joint et chanfrein empruntés à la famille.",
        },
    }


def status(paths: Paths, pid: str) -> dict[str, Any]:
    d = product_dir(paths, pid)
    meta = acq.load_metadata(d)
    review = load_review(d)
    index_path = paths.data / "index.json"
    built = (
        json.loads(index_path.read_text(encoding="utf-8"))["products"].get(pid)
        if index_path.exists()
        else None
    )
    return {
        "productId": pid,
        "catalog": catalog()[pid],
        "metadata": meta,
        "metadataErrors": acq.validate_metadata(meta) if meta["sources"] else [],
        "rawIntact": {s["sourceId"]: acq.verify_raw(d, s) for s in meta["sources"]},
        "review": review,
        "built": built,
    }


# ------------------------------------------------------------------- queue


def technical_priority(
    r: dict[str, Any], fam_count: dict[str, int], finish: dict[str, Any]
) -> tuple[int, str]:
    """NO sales data exists in the project: this is a TECHNICAL priority only."""
    score, why = 0, []
    if r["renderable"]:
        score += 40
        why.append("rendable")
    if r["pattern"] == "lames":
        score += 20
        why.append("lames droites")
    if r["productId"] in BENCHMARK_PRODUCTS:
        score += 25
        why.append("produit de benchmark")
    if r["sourceKind"] == "REPRESENTATIVE_TEXTURE" and r.get("family"):
        n = fam_count.get(r["family"], 0)
        score += min(20, n // 4)
        why.append(f"matière générique partagée par {n}")
    if r["sourceKind"] == "DERIVED_COLOR_ATLAS":
        score += 10
        why.append("matière propre LOW à remplacer")
    f = finish.get(r["productId"])
    if f and f["confidence"] == "high":
        score += 10
        why.append(f"finition connue ({f['category']})")
    if r["kind"] == "inspiration":
        return 0, "inspiration (pas une référence vendue)"
    return score, ", ".join(why) or "non rendable, vignette seule"


def write_queue(out: Path) -> list[dict[str, Any]]:
    rows = list(catalog().values())
    fin = {r["id"]: r for r in json.loads(FINISH.read_text(encoding="utf-8"))["rows"]}
    fam_count: dict[str, int] = {}
    for r in rows:
        if r["sourceKind"] == "REPRESENTATIVE_TEXTURE" and r.get("family"):
            fam_count[r["family"]] = fam_count.get(r["family"], 0) + 1
    out_rows = []
    for r in rows:
        prio, why = technical_priority(r, fam_count, fin)
        dup = r.get("thumbnailDuplicateOf")
        out_rows.append(
            {
                "productId": r["productId"],
                "name": r.get("name"),
                "renderable": r["renderable"],
                "pattern": r.get("pattern"),
                "finish": (fin.get(r["productId"]) or {}).get("category") or r.get("finish"),
                "currentSourceKind": r["sourceKind"],
                "currentQuality": f"{r['assetConfidence']}/{r['assetQualityScore']}",
                "duplicateGroup": "+".join(dup) if dup else "",
                "representativeFamily": r.get("family") or "",
                "technicalPriority": prio,
                "reason": why,
                "status": "TO_CAPTURE" if prio > 0 else "NOT_PLANNED",
            }
        )
    out_rows.sort(key=lambda x: (-x["technicalPriority"], x["productId"]))
    pilot_ids = {p["productId"] for p in select_pilots(out_rows)}
    for r in out_rows:
        if r["productId"] in pilot_ids:
            r["status"] = "PILOT_TO_CAPTURE"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out_rows[0]))
        w.writeheader()
        w.writerows(out_rows)
    return out_rows


REQUIRED_PILOTS = ("CHENF39031", "CHENF36014", "CHENF36015", "CHEN38163", "CHEN39225")


def select_pilots(rows: list[dict[str, Any]], n: int = 10) -> list[dict[str, Any]]:
    """5 required pilots + the best-priority straight-board products that add a NEW
    (representative family, finish) combination. Deterministic, technical only."""
    by_id = {r["productId"]: r for r in rows}
    pilots = [dict(by_id[p], pilotReason="pilote imposé") for p in REQUIRED_PILOTS]
    seen = {(r["representativeFamily"], r["finish"]) for r in pilots}
    fams = {r["representativeFamily"] for r in pilots}
    for new_family_only in (True, False):  # pass 1: up to 3 new families; pass 2: new combinations
        added = 0
        for r in rows:  # already sorted by technical priority
            if len(pilots) >= n or (new_family_only and added >= 3):
                break
            if r["productId"] in REQUIRED_PILOTS or not r["renderable"] or r["pattern"] != "lames":
                continue
            if any(p["productId"] == r["productId"] for p in pilots):
                continue
            combo = (r["representativeFamily"], r["finish"])
            if combo in seen or (new_family_only and combo[0] in fams):
                continue
            seen.add(combo)
            fams.add(combo[0])
            added += 1
            pilots.append(dict(r, pilotReason=f"couvre {combo[0]} / {combo[1]}"))
    return pilots


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ingest")
    p.add_argument("pid")
    p.add_argument("files", nargs="+")
    p.add_argument("--type", default="ALBEDO_REFERENCE", choices=acq.CAPTURE_TYPES)
    p.add_argument("--source", default="CONTROLLED_PHOTO", choices=acq.SOURCE_TYPES)
    p.add_argument("--notes", default="")
    p = sub.add_parser("frame")
    p.add_argument("pid")
    p.add_argument("sid")
    p.add_argument("--quad", required=True, help="8 normalised numbers")
    p.add_argument("--boards", type=int)
    p.add_argument("--width-mm", type=float)
    p.add_argument("--partial-length", action="store_true")
    p = sub.add_parser("review")
    p.add_argument("pid")
    p.add_argument("sid")
    p.add_argument("--xs", required=True)
    p.add_argument("--exclude", default="")
    p = sub.add_parser("build")
    p.add_argument("pid")
    p.add_argument("--accept-fail", action="store_true")
    p = sub.add_parser("status")
    p.add_argument("pid")
    sub.add_parser("queue")
    a = ap.parse_args()
    if a.cmd == "ingest":
        for f in a.files:
            print(
                json.dumps(
                    ingest(
                        DEFAULT,
                        a.pid,
                        Path(f).name,
                        Path(f).read_bytes(),
                        capture_type=a.type,
                        source_type=a.source,
                        notes=a.notes,
                    ),
                    ensure_ascii=False,
                )
            )
    elif a.cmd == "frame":
        v = [float(x) for x in a.quad.split(",")]
        r = frame(
            DEFAULT,
            a.pid,
            a.sid,
            [v[0:2], v[2:4], v[4:6], v[6:8]],
            boards=a.boards,
            visible_width_mm=a.width_mm,
            full_length=not a.partial_length,
        )
        print(
            json.dumps(
                {k: r[k] for k in ("truePxPerMm", "checks", "candidates")},
                ensure_ascii=False,
                indent=1,
            )
        )
    elif a.cmd == "review":
        print(
            json.dumps(
                review_boards(
                    DEFAULT,
                    a.pid,
                    a.sid,
                    [int(x) for x in a.xs.split(",")],
                    [x for x in a.exclude.split(",") if x],
                ),
                ensure_ascii=False,
            )[:800]
        )
    elif a.cmd == "build":
        e = build(DEFAULT, a.pid, accept_fail=a.accept_fail)
        print(
            json.dumps(
                {
                    k: e[k]
                    for k in (
                        "sourceKind",
                        "assetConfidence",
                        "sourceTruePxPerMm",
                        "realVariants",
                        "runtime",
                        "duplicates",
                    )
                },
                ensure_ascii=False,
                indent=1,
            )
        )
    elif a.cmd == "status":
        print(json.dumps(status(DEFAULT, a.pid), ensure_ascii=False, indent=1)[:4000])
    elif a.cmd == "queue":
        rows = write_queue(
            ROOT / "review/material-data-acquisition-v1/material-acquisition-queue.csv"
        )
        pilots = select_pilots(rows)
        (ROOT / "review/material-data-acquisition-v1/pilots.json").write_text(
            json.dumps(pilots, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
        for pilot in pilots:
            print(
                "PILOT",
                pilot["productId"],
                pilot["representativeFamily"],
                pilot["finish"],
                pilot["currentSourceKind"],
                pilot["pilotReason"],
            )
        print(f"{len(rows)} produits ; top 15 :")
        for r in rows[:15]:
            print(" ", r["productId"], r["technicalPriority"], r["reason"])


if __name__ == "__main__":
    main()

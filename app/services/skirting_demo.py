"""Resolve trusted review data ONLY for catalogue scenes, never uploaded photos."""

from __future__ import annotations

import copy
import json
from collections import OrderedDict
from pathlib import Path
from threading import Lock
from typing import Any

import cv2
import numpy as np

from app.services import skirting as sk
from app.services import skirting_review as sr
from app.services.mask_contours import cell_polygons

ROOT = Path(__file__).resolve().parents[2]
_CACHE: OrderedDict[tuple, dict[str, Any]] = OrderedDict()
_LOCK = Lock()


def scene_baseline(raw: dict[str, Any]) -> np.ndarray:
    w, h = raw["image"]["width"], raw["image"]["height"]
    total = np.zeros((h, w), bool)
    for zone in raw["floorZones"]:
        m = zone["mask"]
        geo = {
            "outer": [[p["x"] * w, p["y"] * h] for p in m["polygon"]],
            "holes": [[[p["x"] * w, p["y"] * h] for p in hole] for hole in m.get("holes", [])],
        }
        total |= ~sr.appliquer_geometrie(np.ones((h, w), bool), [geo])
    return total


def resolve_demo(
    scene_id: str,
    *,
    reviews_path: Path | None = None,
    automatic: bool = False,
    allow_test: bool = False,
    root: Path = ROOT,
) -> dict[str, Any]:
    # Registry membership, not an arbitrary path supplied by a browser.
    rooms = json.loads((root / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    entry = next((s for s in rooms if s["id"] == scene_id), None)
    if entry is None:
        raise KeyError(scene_id)
    scene_bytes = (root / "web/data/scenes" / f"{scene_id}.json").read_bytes()
    raw = json.loads(scene_bytes)
    diag = {
        "source": "baseline",
        "provenance": sr.PROV_BASE,
        "reason": "disabled_no_review",
        "automaticEnabled": automatic,
        "reviewContext": "precalibrated-floor-domain",
    }
    reviews = {}
    reviews_bytes = reviews_path.read_bytes() if reviews_path and reviews_path.is_file() else b""
    if reviews_bytes:
        try:
            reviews = sr.charger_revues(reviews_bytes.decode("utf-8"))
        except (ValueError, KeyError, TypeError):
            diag["reason"] = "review_ignored:invalid_file"
    source = (root / "web/assets/images" / entry["image"]).read_bytes()
    raw["image"]["file"] = entry["image"]
    diag["sourcePhotoHash"] = sr.photo_hash(source)
    diag["sceneDataRevision"] = sr.photo_hash(
        scene_bytes
        + source
        + reviews_bytes
        + sr.config_hash().encode()
        + str((automatic, allow_test)).encode()
    )
    if not automatic and scene_id not in reviews:
        raw["skirtingReview"] = diag
        return raw
    key = (
        scene_id,
        sr.photo_hash(scene_bytes),
        sr.photo_hash(source),
        sr.photo_hash(reviews_bytes),
        automatic,
        sr.config_hash(),
        allow_test,
    )
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return copy.deepcopy(_CACHE[key])
    base = scene_baseline(raw)
    # Same file bytes and exact pixel domain used by the review tool.
    rgb = cv2.cvtColor(
        cv2.imdecode(np.frombuffer(source, np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB
    )
    if rgb.shape[:2] != base.shape:
        raise ValueError("source resolution mismatch")
    result = sk.separer_plinthe_sure(base, rgb, raw.get("camera", {}).get("horizon"))
    candidate = result.candidat if result.candidat is not None else result.masque
    context = sr.review_context(source, base, candidate)
    automatic_result = result
    gate_diag = None
    if automatic:
        from app.services.skirting_resolution import guarded_skirting

        # Curated scenes without retained semantic/camera diagnostics cannot
        # silently borrow automatic eligibility from a human contour.
        guarded = guarded_skirting(
            base, rgb, raw.get("camera", {}).get("horizon"), None, evidence=None, normalized=False
        )
        automatic_result = guarded.result
        gate_diag = guarded.diagnostic(base.shape[1], base.shape[0])
    product = sr.masque_produit(
        scene_id,
        base,
        automatic_result.masque,
        automatic and automatic_result.applique,
        reviews,
        context=context,
        allow_test=allow_test,
    )
    diag["automaticGate"] = gate_diag
    diag.update(
        source=product.source,
        provenance=product.provenance,
        reason=product.raison,
        context=context,
        maskHash=sr.mask_hash(product.masque),
        automaticState=result.etat,
    )
    if not np.array_equal(product.masque, base):
        zones = []
        # Intersect each original zone independently, retain its actual camera/plane link.
        for zone in raw["floorZones"]:
            one = copy.deepcopy(raw)
            one["floorZones"] = [zone]
            clipped = scene_baseline(one) & product.masque
            for i, (outer, holes, _area) in enumerate(cell_polygons(clipped)):
                z = copy.deepcopy(zone)
                z["id"] = f"{zone['id']}-skirting-{i}"
                z["mask"] = {
                    "polygon": [p.model_dump() for p in outer],
                    "holes": [[p.model_dump() for p in ring] for ring in holes],
                }
                z.pop("runtimeMask", None)
                zones.append(z)
        raw["floorZones"] = zones
    raw["skirtingReview"] = diag
    with _LOCK:
        _CACHE[key] = copy.deepcopy(raw)
        while len(_CACHE) > 8:
            _CACHE.popitem(last=False)
    return raw

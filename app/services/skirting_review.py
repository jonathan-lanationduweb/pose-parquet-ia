"""Strict source-bound review data. Skirting V3 itself is deliberately frozen."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field, is_dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

ALGORITHM_VERSION = "skirting-v3"
CANDIDATE_VERSION = "skirting-v3-candidate-1"
FORMAT = "ppai-skirting-human-review/2"
ACCEPTED, REJECTED, CORRECTED = "accepted", "rejected", "corrected"
DECISIONS = (ACCEPTED, REJECTED, CORRECTED)
PROV_REVUE = "skirting-v3-human-reviewed"
PROV_CORRIGE = "skirting-v3-human-corrected"
PROV_AUTO = "skirting-v3-automatic-unvalidated"
PROV_BASE = "baseline"
STATUT_REVUE = {
    ("SKIRTING_CONFIDENT", ACCEPTED): "human-reviewed-positive",
    ("SKIRTING_ALREADY_CORRECT", ACCEPTED): "human-reviewed-already-correct",
    ("SKIRTING_REVIEW_RECOMMENDED", ACCEPTED): "human-reviewed-skirting-contour",
}
Polygone = list[list[float]]


def photo_hash(source: bytes) -> str:
    """Hash exact source FILE bytes (before browser decoding)."""
    return hashlib.sha256(source).hexdigest()


def mask_hash(mask: np.ndarray) -> str:
    a = np.ascontiguousarray(mask, dtype=np.uint8)
    if a.ndim != 2:
        raise ValueError("two-dimensional mask required")
    header = f"ppai-mask-u8/1:{a.shape[1]}:{a.shape[0]}:".encode("ascii")
    return hashlib.sha256(header + a.tobytes()).hexdigest()


def _trie(v: Any) -> Any:
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, dict):
        return {k: _trie(v[k]) for k in sorted(v)}
    if isinstance(v, list):
        return [_trie(x) for x in v]
    return v


def geometry_hash(geometry: list[Any]) -> str:
    data = json.dumps(
        _trie(geometry), sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _ring(poly: Any, w: int, h: int) -> Polygone:
    if not isinstance(poly, list) or not 3 <= len(poly) <= 10000:
        raise ValueError("polygon requires 3..10000 vertices")
    points = []
    for point in poly:
        if not isinstance(point, list) or len(point) != 2:
            raise ValueError("x/y pair required")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in point):
            raise ValueError("numeric x/y required")
        x, y = map(float, point)
        if not math.isfinite(x + y) or not 0 <= x <= w or not 0 <= y <= h:
            raise ValueError("nonfinite or out-of-source coordinate")
        points.append([x, y])
    if len({tuple(p) for p in points}) != len(points):
        raise ValueError("duplicate polygon vertex")
    a = np.array(points)
    b = np.roll(a, -1, axis=0)
    if abs(float(np.sum(a[:, 0] * b[:, 1] - b[:, 0] * a[:, 1]))) < 1e-8:
        raise ValueError("degenerate polygon")
    # Reject self intersections, including collinear non-adjacent contacts.
    for i in range(len(a)):
        js = np.arange(i + 2, len(a))
        if i == 0:
            js = js[js != len(a) - 1]
        if not len(js):
            continue
        c, d = a[js], b[js]
        ab = b[i] - a[i]
        cd = d - c

        def cross(u: np.ndarray, v: np.ndarray) -> np.ndarray:
            return u[..., 0] * v[..., 1] - u[..., 1] * v[..., 0]

        t1 = cross(ab, c - a[i])
        t2 = cross(ab, d - a[i])
        t3 = cross(cd, a[i] - c)
        t4 = cross(cd, b[i] - c)
        overlap = (
            np.maximum(np.minimum(a[i], b[i]), np.minimum(c, d))
            <= np.minimum(np.maximum(a[i], b[i]), np.maximum(c, d)) + 1e-9
        ).all(axis=1)
        if np.any((t1 * t2 <= 0) & (t3 * t4 <= 0) & overlap):
            raise ValueError("self-intersecting polygon")
    return points


def validate_geometry(value: Any, w: int, h: int) -> list[Any]:
    """Pixel EDGE coordinates, x in [0,w], y in [0,h], optional explicit holes."""
    if not isinstance(value, list) or len(value) > 100000:
        raise ValueError("geometry list required")
    result = []
    for poly in value:
        if isinstance(poly, dict):
            if set(poly) - {"outer", "holes"}:
                raise ValueError("unknown geometry field")
            outer = _ring(poly.get("outer"), w, h)
            holes = poly.get("holes", [])
            if not isinstance(holes, list):
                raise ValueError("holes list required")
            result.append({"outer": outer, "holes": [_ring(r, w, h) for r in holes]})
        else:
            result.append(_ring(poly, w, h))
    return result


def _paint_ring(mask: np.ndarray, ring: Polygone) -> None:
    """Even/odd fill evaluated at pixel centers; no inclusive-edge expansion."""
    p = np.asarray(ring, float)
    q = np.roll(p, -1, axis=0)
    h, w = mask.shape
    for y in range(max(0, math.ceil(p[:, 1].min() - 0.5)), min(h, math.ceil(p[:, 1].max() - 0.5))):
        sy = y + 0.5
        take = (p[:, 1] > sy) != (q[:, 1] > sy)
        a, b = p[take], q[take]
        xs = np.sort(a[:, 0] + (sy - a[:, 1]) * (b[:, 0] - a[:, 0]) / (b[:, 1] - a[:, 1]))
        for x0, x1 in zip(xs[::2], xs[1::2], strict=True):
            mask[y, max(0, math.ceil(x0 - 0.5)) : min(w, math.ceil(x1 - 0.5))] = True


@lru_cache(maxsize=8)
def _geometry_mask(serialized: str, w: int, h: int) -> np.ndarray:
    geometry = validate_geometry(json.loads(serialized), w, h)
    removed = np.zeros((h, w), dtype=bool)
    for poly in geometry:
        local = np.zeros_like(removed)
        _paint_ring(local, poly["outer"] if isinstance(poly, dict) else poly)
        if isinstance(poly, dict):
            for hole in poly["holes"]:
                hm = np.zeros_like(removed)
                _paint_ring(hm, hole)
                local &= ~hm
        removed |= local
    removed.setflags(write=False)
    return removed


def appliquer_geometrie(base: np.ndarray, polygones: list[Any]) -> np.ndarray:
    h, w = base.shape
    serialized = json.dumps(_trie(polygones), separators=(",", ":"), allow_nan=False)
    return np.asarray(base, bool) & ~_geometry_mask(serialized, w, h)


def geometrie_retiree(base: np.ndarray, candidat: np.ndarray) -> list[Any]:
    """Exact run rectangles; holes, isolated pixels and diagonal contacts survive."""
    removed = np.asarray(base, bool) & ~np.asarray(candidat, bool)
    result = []
    active = {}
    for y, row in enumerate(removed):
        delta = np.diff(np.pad(row.astype(np.int8), (1, 1)))
        spans = set(
            zip(np.where(delta == 1)[0].tolist(), np.where(delta == -1)[0].tolist(), strict=True)
        )
        for span, start in list(active.items()):
            if span not in spans:
                x0, x1 = span
                result.append([[x0, start], [x1, start], [x1, y], [x0, y]])
                del active[span]
        for span in spans:
            active.setdefault(span, y)
    for (x0, x1), start in active.items():
        result.append([[x0, start], [x1, start], [x1, len(removed)], [x0, len(removed)]])
    return sorted(result, key=lambda p: (p[0][1], p[0][0]))


@dataclass
class DecisionRevue:
    scene_id: str
    decision: str
    timestamp: str
    reviewer: str
    source_resolution: tuple[int, int]
    automatic_state: str
    automatic_risk: float | None
    automatic_removed_ratio: float
    candidate_geometry: list[Any]
    correction_geometry: list[Any] | None = None
    notes: str = ""
    candidate_version: str = CANDIDATE_VERSION
    algorithm_version: str = ALGORITHM_VERSION
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def statut(self) -> str:
        if self.decision == REJECTED:
            return "human-reviewed-rejected"
        if self.decision == CORRECTED:
            return "human-corrected"
        return STATUT_REVUE.get((self.automatic_state, ACCEPTED), "human-reviewed-positive")

    def vers_json(self) -> dict[str, Any]:
        return {
            **self.extra,
            "sceneId": self.scene_id,
            "candidateVersion": self.candidate_version,
            "algorithmVersion": self.algorithm_version,
            "decision": self.decision,
            "reviewStatus": self.statut,
            "timestamp": self.timestamp,
            "reviewer": self.reviewer,
            "sourceResolution": dict(zip(("width", "height"), self.source_resolution, strict=True)),
            "automaticState": self.automatic_state,
            "automaticRisk": self.automatic_risk,
            "automaticRemovedRatio": self.automatic_removed_ratio,
            "candidateGeometry": self.candidate_geometry,
            "optionalCorrectionGeometry": self.correction_geometry,
            "notes": self.notes,
            "kind": "human-reviewed product contour",
            "groundTruth": False,
        }


def decision_depuis_json(d: dict[str, Any]) -> DecisionRevue:
    if d.get("decision") not in DECISIONS:
        raise ValueError("unknown decision")
    res = d.get("sourceResolution", {})
    w = res.get("width", 0)
    h = res.get("height", 0)
    if type(w) is not int or type(h) is not int or min(w, h) <= 0:
        raise ValueError("invalid resolution")
    cg = validate_geometry(d.get("candidateGeometry", []), w, h)
    correction = d.get("optionalCorrectionGeometry")
    if correction is not None:
        correction = validate_geometry(correction, w, h)
    if d["decision"] == CORRECTED and not correction:
        raise ValueError("empty correction")
    known = {
        "sceneId",
        "candidateVersion",
        "algorithmVersion",
        "decision",
        "reviewStatus",
        "timestamp",
        "reviewer",
        "sourceResolution",
        "automaticState",
        "automaticRisk",
        "automaticRemovedRatio",
        "candidateGeometry",
        "optionalCorrectionGeometry",
        "notes",
        "kind",
        "groundTruth",
    }
    return DecisionRevue(
        str(d["sceneId"]),
        d["decision"],
        str(d.get("timestamp", "")),
        str(d.get("reviewer") or "human-review"),
        (w, h),
        str(d.get("automaticState", "")),
        d.get("automaticRisk"),
        float(d.get("automaticRemovedRatio") or 0),
        cg,
        correction,
        str(d.get("notes", "")),
        str(d.get("candidateVersion", "")),
        str(d.get("algorithmVersion", "")),
        {k: v for k, v in d.items() if k not in known},
    )


def charger_revues(contenu: str | dict[str, Any]) -> dict[str, DecisionRevue]:
    data = json.loads(contenu) if isinstance(contenu, str) else contenu
    if data.get("format") != FORMAT:
        raise ValueError("legacy/unexpected review format; re-review required")
    result = {}
    for sid, d in data.get("decisions", {}).items():
        decision = decision_depuis_json(d)
        if sid != decision.scene_id:
            raise ValueError("inconsistent sceneId")
        result[sid] = decision
    return result


def exporter_revues(revues: dict[str, DecisionRevue]) -> str:
    return (
        json.dumps(
            _trie({"format": FORMAT, "decisions": {k: v.vers_json() for k, v in revues.items()}}),
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
        + "\n"
    )


def config_hash(parameters: Any = None, *, normalized: bool = False) -> str:
    from app.services import skirting
    from app.services.skirting_resolution import (
        ABSOLUTE_SUPPORT_COLUMNS,
        REFERENCE_SIZE,
    )
    from app.services.skirting_resolution import (
        ALGORITHM_VERSION as NORMALIZED_ALGORITHM_VERSION,
    )
    from app.services.skirting_resolution import (
        CANDIDATE_VERSION as NORMALIZED_CANDIDATE_VERSION,
    )

    params = parameters if parameters is not None else skirting.PARAMETRES
    files = [
        Path(__file__).with_name("skirting.py"),
        Path(__file__).with_name("skirting_resolution.py"),
    ]
    payload = {
        "schema": "ppai-skirting-config/1",
        "algorithmVersion": NORMALIZED_ALGORITHM_VERSION if normalized else ALGORITHM_VERSION,
        "candidateVersion": NORMALIZED_CANDIDATE_VERSION if normalized else CANDIDATE_VERSION,
        "parameters": asdict(params) if is_dataclass(params) else params,
        "implementation": {f.name: photo_hash(f.read_bytes()) for f in files},
        "referenceSize": REFERENCE_SIZE,
        "absoluteSupportColumns": ABSOLUTE_SUPPORT_COLUMNS,
        "normalized": normalized,
    }
    return photo_hash(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    )


def review_context(
    photo: bytes, base: np.ndarray, candidate: np.ndarray, *, normalized: bool = False
) -> dict[str, str]:
    from app.services.skirting_resolution import ALGORITHM_VERSION as NORMALIZED_ALGORITHM_VERSION
    from app.services.skirting_resolution import CANDIDATE_VERSION as NORMALIZED_CANDIDATE_VERSION

    return {
        "algorithmVersion": NORMALIZED_ALGORITHM_VERSION if normalized else ALGORITHM_VERSION,
        "candidateVersion": NORMALIZED_CANDIDATE_VERSION if normalized else CANDIDATE_VERSION,
        "photoHash": photo_hash(photo),
        "baselineMaskHash": mask_hash(base),
        "candidateHash": mask_hash(candidate),
        "skirtingConfigHash": config_hash(normalized=normalized),
    }


@dataclass
class MasqueProduit:
    masque: np.ndarray
    provenance: str
    source: str
    raison: str


def masque_produit(
    scene_id: str,
    base: np.ndarray,
    auto_masque: np.ndarray,
    auto_applique: bool,
    revues: dict[str, DecisionRevue],
    *,
    context: dict[str, str] | None = None,
    allow_test: bool = False,
    user_import: bool = False,
) -> MasqueProduit:
    d = revues.get(scene_id) if not user_import else None
    reason = "user_import_no_review" if user_import else "no_review"
    if d is not None:
        expected = context or {}
        bad = None
        if d.source_resolution != (base.shape[1], base.shape[0]):
            bad = "resolution"
        elif d.algorithm_version != expected.get("algorithmVersion", ALGORITHM_VERSION):
            bad = "algorithm"
        elif d.candidate_version != expected.get("candidateVersion", CANDIDATE_VERSION):
            bad = "candidate_version"
        elif d.extra.get("scope") == "test-only" and not allow_test:
            bad = "test_only"
        elif d.extra.get("scope") not in ("test-only", "human-review"):
            bad = "scope"
        else:
            for key in ["photoHash", "baselineMaskHash", "skirtingConfigHash"] + (
                [] if d.decision == CORRECTED else ["candidateHash"]
            ):
                if not expected.get(key) or d.extra.get(key) != expected[key]:
                    bad = key
                    break
            if not bad and expected.get("baselineMaskHash") != mask_hash(base):
                bad = "baselineMaskHash"
        if not bad:
            geo = d.correction_geometry if d.decision == CORRECTED else d.candidate_geometry
            if d.decision == CORRECTED and d.extra.get("manualGeometryHash") != geometry_hash(geo):
                bad = "manualGeometryHash"
            else:
                try:
                    applied = appliquer_geometrie(base, geo)
                    if d.decision != CORRECTED and mask_hash(applied) != expected["candidateHash"]:
                        bad = "candidate_geometry"
                except (ValueError, TypeError, KeyError):
                    bad = "geometry"
        if bad:
            reason = "review_ignored:" + bad
        elif d.decision == REJECTED:
            return MasqueProduit(base.copy(), PROV_BASE, "human", d.statut)
        else:
            return MasqueProduit(
                applied, PROV_CORRIGE if d.decision == CORRECTED else PROV_REVUE, "human", d.statut
            )
    return MasqueProduit(
        auto_masque.copy() if auto_applique else base.copy(),
        PROV_AUTO if auto_applique else PROV_BASE,
        "automatic" if auto_applique else "baseline",
        reason,
    )

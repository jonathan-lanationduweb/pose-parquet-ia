"""Versioned internal reference raster and safety gates around frozen Skirting V3.

The display photo/camera is never rotated or warped. This module adds no inference.
Reference pixels are 1600 x 1067; mappings use independent X/Y scale factors.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, replace
from typing import Any

import cv2
import numpy as np

from app.services import skirting as frozen
from app.services.camera_geometry import MIN_VP_COUNT, MIN_VP_SUPPORT
from app.services.floor_segmentation import ADE20K_FLOOR, ADE20K_WALL

ALGORITHM_VERSION = "skirting-v3-resolution-normalized"
CANDIDATE_VERSION = ALGORITHM_VERSION + "-candidate-1"
REFERENCE_SIZE = (1600, 1067)
# A fitted support needs at least two endpoint neighborhoods and an interior
# sample at each end: 2*(3+3)=12 actual columns. This is a sampling floor,
# not a replacement for the projected 60-reference-column requirement.
ABSOLUTE_SUPPORT_COLUMNS = 12
FAILURES = {
    "NO_HORIZON": ("SKIRTING_NO_HORIZON", "Horizon absent : séparation non évaluée."),
    "HORIZON_UNUSABLE": (
        "SKIRTING_HORIZON_UNUSABLE",
        "Horizon insuffisamment établi : masque conservé.",
    ),
    "IMAGE_TILT_UNSUPPORTED": (
        "SKIRTING_UNSUPPORTED_TILT",
        "Inclinaison incompatible avec un horizon horizontal.",
    ),
    "WALL_FLOOR_UNUSABLE": (
        "SKIRTING_WALL_FLOOR_UNUSABLE",
        "Jonction mur/sol insuffisamment établie.",
    ),
    "INSUFFICIENT_RESOLUTION": (
        "SKIRTING_INSUFFICIENT_RESOLUTION",
        "La source ne résout pas les fenêtres nécessaires.",
    ),
    "EVIDENCE_DEPENDENT": (
        "SKIRTING_REVIEW_RECOMMENDED",
        "Familles de preuves insuffisantes ou dépendantes.",
    ),
    "AMBIGUOUS": (frozen.SKIRTING_AMBIGUOUS, "La séparation reste ambiguë."),
    "IMPLAUSIBLE": (
        frozen.SKIRTING_IMPLAUSIBLE,
        "La bande proposée est géométriquement invraisemblable.",
    ),
    "ALREADY_CORRECT": (
        frozen.SKIRTING_ALREADY_CORRECT,
        "Le détecteur estime le bord déjà correct.",
    ),
    "NOT_PRESENT": (
        frozen.SKIRTING_NOT_PRESENT,
        "Aucune bande exploitable détectée ; absence non prouvée.",
    ),
    "REVIEW_RECOMMENDED": (
        frozen.SKIRTING_REVIEW_RECOMMENDED,
        "Candidat réservé à la revue humaine.",
    ),
    "HARD_LIMIT": (
        frozen.SKIRTING_REVIEW_RECOMMENDED,
        "Limite automatique de retrait du sol dépassée.",
    ),
    "BOUNDARY_UNSTABLE": (
        "SKIRTING_REVIEW_RECOMMENDED",
        "Décision sensible à une perturbation du bord dans sa tolérance : baseline conservée.",
    ),
    "ERROR_FAILSAFE": ("SKIRTING_ERROR_FAILSAFE", "Erreur technique : masque initial conservé."),
}


@dataclass
class GuardedResult:
    result: frozen.SeparationPlinthe
    details: dict[str, Any]

    @property
    def masque(self) -> np.ndarray:
        return self.result.masque

    @property
    def etat(self) -> str:
        return self.result.etat

    @property
    def applique(self) -> bool:
        return self.result.applique

    @property
    def candidat(self) -> np.ndarray | None:
        return self.result.candidat

    def diagnostic(self, w: int, h: int) -> dict[str, Any]:
        return {**self.result.diagnostic(w, h), **self.details}


def _blocked(
    base: np.ndarray,
    code: str,
    details: dict[str, Any],
    raw: frozen.SeparationPlinthe | None = None,
) -> GuardedResult:
    state, message = FAILURES[code]
    result = frozen.SeparationPlinthe(base.copy(), state, failsafe=True, raisons=[code])
    if raw is not None:
        result.candidat = raw.candidat
        result.segments = [
            replace(s, etat=state, pixels=0, raisons=[code] + s.raisons) for s in raw.segments
        ]
    clean = {k: v for k, v in details.items() if k != "_start"}
    clean["totalMs"] = round(
        (time.perf_counter() - details.get("_start", time.perf_counter())) * 1000, 3
    )
    return GuardedResult(result, {**clean, "fallbackReason": code, "fallbackMessage": message})


def horizon_gate(
    horizon: float | None, base: np.ndarray, evidence: dict[str, Any] | None
) -> tuple[bool, str, dict[str, Any]]:
    if horizon is None:
        return False, "NO_HORIZON", {}
    if not math.isfinite(horizon):
        return False, "HORIZON_UNUSABLE", {"reason": "nonfinite"}
    e = evidence or {}
    h, w = base.shape
    ys = np.flatnonzero(base.any(axis=1))
    # Negative/out-of-frame horizons are permitted; the horizon must precede
    # at least one floor ray. Never clamp to [0,1].
    if not len(ys) or horizon * h >= int(ys.max()):
        return False, "HORIZON_UNUSABLE", {"reason": "behind_all_floor_rays"}
    # Both projected band edges must fit in the photo. This bounds pathological
    # negative horizons without forbidding valid off-frame horizons.
    rmin = frozen.PARAMETRES.ratio_plausible[0]
    minimum_band = rmin * max(0, float(ys.min()) - horizon * h) / (1 - rmin)
    if minimum_band > h:
        return False, "HORIZON_UNUSABLE", {"reason": "all_plausible_bands_exceed_frame"}
    if e.get("geometryStatus") in ("failed", "unstable") or e.get("stable") is False:
        return False, "HORIZON_UNUSABLE", {"reason": "existing_geometry_rejected"}
    if e.get("source") not in ("lines-2vp", "lines-vp", "vanishing-points", "human-measured"):
        return False, "HORIZON_UNUSABLE", {"reason": "unverified_or_mask_derived_provenance"}
    conf = e.get("confidence")
    if conf is None or not math.isfinite(conf) or conf < 0.5:
        return False, "HORIZON_UNUSABLE", {"reason": "below_existing_camera_acceptance_0.5"}
    support = e.get("architecturalSupport")
    if support is not None and support < MIN_VP_COUNT:
        return False, "HORIZON_UNUSABLE", {"reason": "insufficient_existing_vp_consensus"}
    if e.get("physicalCameraValid") is False:
        return False, "HORIZON_UNUSABLE", {"reason": "existing_camera_physical_check_failed"}
    focal = e.get("cameraFocalPx")
    if focal is not None and (not math.isfinite(focal) or focal <= 0):
        return False, "HORIZON_UNUSABLE", {"reason": "existing_camera_focal_invalid"}
    ch = e.get("cameraHorizon")
    if ch is not None and (
        not math.isfinite(ch)
        or abs(ch - horizon) * REFERENCE_SIZE[1] > frozen.PARAMETRES.tolerance_bord_px
    ):
        return False, "HORIZON_UNUSABLE", {"reason": "camera_horizon_inconsistent"}
    roll = e.get("rollDeg")
    if roll is None or not math.isfinite(roll):
        return False, "HORIZON_UNUSABLE", {"reason": "roll_not_measured"}
    # Worst supported skirting height ratio: lateral horizon error propagated
    # to the bottom edge must stay inside the EXISTING 3 reference-pixel tolerance.
    rmax = frozen.PARAMETRES.ratio_plausible[1]
    tolerance = math.degrees(
        math.atan(frozen.PARAMETRES.tolerance_bord_px * (1 - rmax) / (REFERENCE_SIZE[0] * rmax))
    )
    roll_reference = math.degrees(
        math.atan(math.tan(math.radians(roll)) * w * REFERENCE_SIZE[1] / (h * REFERENCE_SIZE[0]))
    )
    info = {
        "rollDeg": roll,
        "rollReferenceDeg": roll_reference,
        "rollToleranceDeg": tolerance,
        "position": horizon,
        "source": e["source"],
    }
    if abs(roll_reference) > tolerance:
        return False, "IMAGE_TILT_UNSUPPORTED", info
    return True, "", info


def wall_floor_gate(
    base: np.ndarray, labels: np.ndarray | None, horizon: float = 0.0
) -> tuple[bool, dict[str, Any]]:
    if labels is None or labels.shape != base.shape:
        return False, {"reason": "semantic_labels_unavailable"}
    if not base.any():
        return False, {"reason": "no_floor_domain"}
    # Existing V3 majority wall/floor requirement, not a vote multiplied by
    # attachment/proximity. These measurements form ONE semantic family.
    floor_fraction = float(np.mean(labels[base] == ADE20K_FLOOR))
    top = frozen.bord_superieur(base)
    valid = top >= 5
    xs = np.where(valid)[0]
    rmax = frozen.PARAMETRES.ratio_plausible[1]
    band = rmax * np.maximum(0, top[xs] - horizon * base.shape[0]) / (1 - rmax)
    samples = [
        labels[np.clip(np.rint(top[xs] - 3 - band * t).astype(int), 0, base.shape[0] - 1), xs]
        == ADE20K_WALL
        for t in np.linspace(0, 1, 5)
    ]
    wall = float(np.mean(samples)) if len(xs) else 0.0
    supported = xs[np.mean(samples, axis=0) >= 0.5] if len(xs) else np.array([], int)
    lengths = (
        np.diff(np.r_[0, np.where(np.diff(supported) > 1)[0] + 1, len(supported)])
        if len(supported)
        else np.array([0])
    )
    long_support = int(lengths.max())
    info = {
        "wallAboveFraction": wall,
        "floorLabelFraction": floor_fraction,
        "boundarySupportBreaks": int(np.count_nonzero(np.diff(supported) > 1)),
        "fragmentationMeaning": "wall-supported boundary runs, not full 2D component count",
        "longestWallSupportReferenceColumns": long_support,
        "correlatedFamily": "SEMANTIC_MASK",
    }
    return (
        long_support >= frozen.PARAMETRES.application_min_colonnes and floor_fraction >= 0.5,
        info,
    )


def geometry_evidence(perspective: Any) -> dict[str, Any]:
    """Adapt existing camera diagnostics only. No line detector/calibration here."""
    if perspective is None:
        return {}
    camera = getattr(perspective, "camera", {}) or {}
    pair = camera.get("selectedPair")
    hypos = camera.get("hypotheses") or []
    selected = next((h for h in hypos if pair and [h.get("a"), h.get("b")] == list(pair)), None)
    vps = camera.get("vanishingPoints") or []
    counts = [p.get("count", 0) for p in vps if p.get("support", 0) >= MIN_VP_SUPPORT]
    return {
        "source": camera.get("horizonSource"),
        "confidence": camera.get("horizonConfidence"),
        "cameraHorizon": camera.get("horizon"),
        "cameraFocalPx": getattr(perspective, "focal_px", None),
        "physicalCameraValid": (getattr(perspective, "plausibility", {}) or {}).get("ok"),
        "rollDeg": selected.get("rollDeg") if selected else None,
        "architecturalSupport": min(counts) if counts else 0,
        "geometryStatus": "failed" if selected and not selected.get("valid") else "not_rejected",
    }


def reference_rgb(image: np.ndarray) -> np.ndarray:
    """Antialias each shrinking axis, including a mixed up/down resize."""
    h, w = image.shape[:2]
    rw, rh = REFERENCE_SIZE
    if w > rw and h < rh:
        reduced = cv2.resize(image, (rw, h), interpolation=cv2.INTER_AREA)
        return cv2.resize(reduced, (rw, rh), interpolation=cv2.INTER_LINEAR)
    if w < rw and h > rh:
        reduced = cv2.resize(image, (w, rh), interpolation=cv2.INTER_AREA)
        return cv2.resize(reduced, (rw, rh), interpolation=cv2.INTER_LINEAR)
    return cv2.resize(
        image, (rw, rh), interpolation=cv2.INTER_AREA if w >= rw and h >= rh else cv2.INTER_LINEAR
    )


def normalize_only(
    base: np.ndarray,
    image: np.ndarray,
    horizon: float | None,
    labels: np.ndarray | None = None,
    *,
    stability_check: bool = True,
) -> GuardedResult:
    """Candidate mechanic, deliberately separable from eligibility gates for audits."""
    t = time.perf_counter()
    h, w = base.shape
    rw, rh = REFERENCE_SIZE
    if image.shape != (*base.shape, 3) or image.dtype != np.uint8:
        raise ValueError("matching source uint8 RGB required")
    rgb = reference_rgb(image)
    mask = cv2.resize(base.astype("uint8"), (rw, rh), interpolation=cv2.INTER_NEAREST) > 0
    labs = (
        cv2.resize(labels, (rw, rh), interpolation=cv2.INTER_NEAREST)
        if labels is not None
        else None
    )
    prep = (time.perf_counter() - t) * 1000
    r = frozen.separer_plinthe_sure(mask, rgb, horizon, labs)
    original_state = r.etat
    stability = []
    if stability_check and horizon is not None:
        # Same existing positional tolerance, expressed in reference pixels.
        radius = frozen.PARAMETRES.tolerance_bord_px
        kernel = np.ones((2 * radius + 1, 1), np.uint8)
        for sign, probe in [
            (-1, cv2.dilate(mask.astype("uint8"), kernel) > 0),
            (1, cv2.erode(mask.astype("uint8"), kernel) > 0),
        ]:
            check = frozen.separer_plinthe_sure(probe, rgb, horizon, labs)
            stability.append(
                {"offsetReferencePx": sign * radius, "state": check.etat, "applied": check.applique}
            )
        if any(x["state"] != r.etat or x["applied"] != r.applique for x in stability):
            candidate = r.candidat if r.candidat is not None else (r.masque if r.applique else None)
            r = replace(
                r,
                masque=mask.copy(),
                etat=frozen.SKIRTING_REVIEW_RECOMMENDED,
                candidat=candidate,
                pixels_retires=0,
                failsafe=True,
                raisons=["BOUNDARY_UNSTABLE"] + r.raisons,
                segments=[
                    replace(
                        seg,
                        etat=frozen.SKIRTING_REVIEW_RECOMMENDED,
                        pixels=0,
                        raisons=["BOUNDARY_UNSTABLE"] + seg.raisons,
                    )
                    for seg in r.segments
                ],
            )

    def mapped(cut: np.ndarray) -> np.ndarray:
        return base & ~(
            cv2.resize(cut.astype("uint8"), (w, h), interpolation=cv2.INTER_NEAREST) > 0
        )

    final = mapped(mask & ~r.masque) if r.applique else base.copy()
    candidate = mapped(mask & ~r.candidat) if r.candidat is not None else None
    segments = []
    for s in r.segments:
        segments.append(
            replace(
                s,
                x0=round(s.x0 * w / rw),
                x1=round(s.x1 * w / rw),
                hauteur_px=s.hauteur_px * h / rh,
                pixels=int(
                    (
                        base[:, round(s.x0 * w / rw) : round(s.x1 * w / rw)]
                        & ~final[:, round(s.x0 * w / rw) : round(s.x1 * w / rw)]
                    ).sum()
                )
                if r.applique
                else 0,
                trace=[
                    [x * w / rw, ym * h / rh, yt * h / rh, yb * h / rh] for x, ym, yt, yb in s.trace
                ],
            )
        )
    result = replace(
        r,
        masque=final,
        candidat=candidate,
        segments=segments,
        pixels_retires=int((base & ~final).sum()),
        colonnes=round(r.colonnes * w / rw),
    )
    return GuardedResult(
        result,
        {
            "algorithmVersion": ALGORITHM_VERSION,
            "candidateVersion": CANDIDATE_VERSION,
            "referenceSize": [rw, rh],
            "scaleX": w / rw,
            "scaleY": h / rh,
            "normalizationMs": round(prep, 3),
            "rawDecision": original_state,
            "sourceSize": [w, h],
            "boundarySensitivity": stability,
            "fallbackReason": "BOUNDARY_UNSTABLE" if "BOUNDARY_UNSTABLE" in r.raisons else None,
        },
    )


def guarded_skirting(
    base: np.ndarray,
    image: np.ndarray,
    horizon: float | None,
    labels: np.ndarray | None = None,
    *,
    evidence: dict[str, Any] | None = None,
    normalized: bool = False,
) -> GuardedResult:
    start = time.perf_counter()
    details = {
        "algorithmVersion": ALGORITHM_VERSION if normalized else "skirting-v3-gated",
        "segments": [],
        "_start": start,
    }
    try:
        if image.shape != (*base.shape, 3) or labels is not None and labels.shape != base.shape:
            return _blocked(base, "ERROR_FAILSAFE", details)
        ok, reason, hdiag = horizon_gate(horizon, base, evidence)
        details["horizonUsableForSkirting"] = ok
        details["horizonGate"] = hdiag
        if not ok:
            return _blocked(base, reason, details)
        rmax = frozen.PARAMETRES.ratio_plausible[1]
        max_possible_band = (
            rmax
            * max(0, float(np.flatnonzero(base.any(axis=1))[-1]) - horizon * base.shape[0])
            / (1 - rmax)
        )
        if max_possible_band < frozen.PARAMETRES.hauteur_min_px:
            return _blocked(base, "INSUFFICIENT_RESOLUTION", details)
        rw, rh = REFERENCE_SIZE
        bm = cv2.resize(base.astype("uint8"), (rw, rh), interpolation=cv2.INTER_NEAREST) > 0
        labs = (
            cv2.resize(labels, (rw, rh), interpolation=cv2.INTER_NEAREST)
            if labels is not None
            else None
        )
        usable, semantic = wall_floor_gate(bm, labs, horizon)
        details["wallFloorUsableForSkirting"] = usable
        details["wallFloorGate"] = semantic
        sem_conf = (evidence or {}).get("semanticConfidence")
        if sem_conf is not None and (not math.isfinite(sem_conf) or sem_conf < 0.55):
            usable = False
            details["wallFloorUsableForSkirting"] = False
            semantic["reason"] = "below_existing_floor_confidence_0.55"
        if not usable:
            return _blocked(base, "WALL_FLOOR_UNUSABLE", details)
        raw = (
            normalize_only(base, image, horizon, labels)
            if normalized
            else GuardedResult(frozen.separer_plinthe_sure(base, image, horizon, labels), {})
        )
        details.update(raw.details)
        details.pop("segments", None)
        r = raw.result
        active = [
            s
            for s in r.segments
            if s.etat in (frozen.SKIRTING_CONFIDENT, frozen.SKIRTING_REVIEW_RECOMMENDED)
        ]
        # Minimum source quality follows the detector's four-pixel pair
        # separation and twelve actual statistical support columns.
        if active and any(
            s.hauteur_px < frozen.PARAMETRES.hauteur_min_px
            or s.x1 - s.x0 < ABSOLUTE_SUPPORT_COLUMNS
            for s in active
        ):
            return _blocked(base, "INSUFFICIENT_RESOLUTION", details, r)
        groups = {
            "GEOMETRY": ok,
            "SEMANTIC_MASK": usable,
            "IMAGE_EDGES": all(
                s.bande.get("DUAL_EDGE", 0) >= frozen.PARAMETRES.sauvetage_double_arete_min
                for s in active
            )
            if active
            else False,
            "TEXTURE": any(
                max(
                    s.bande.get(k, 0)
                    for k in ("TEXTURE_DIFFERENCE", "GRADIENT_ORIENTATION", "INTERIOR_CONSISTENCY")
                )
                >= frozen.PARAMETRES.sauvetage_indice_min
                for s in active
            ),
            "CONTINUITY": bool(active),
            "countingPolicy": (
                "mandatory conjunction of geometry/semantics/edges; no sum of correlated votes"
            ),
        }
        details["evidenceGroups"] = groups
        if r.applique and not all(groups[k] for k in ("GEOMETRY", "SEMANTIC_MASK", "IMAGE_EDGES")):
            return _blocked(base, "EVIDENCE_DEPENDENT", details, r)
        if (
            r.applique
            and (base & ~r.masque).sum() / max(1, base.sum())
            > frozen.PARAMETRES.retrait_max_fraction
        ):
            return _blocked(base, "HARD_LIMIT", details, r)
        code = (
            "BOUNDARY_UNSTABLE"
            if "BOUNDARY_UNSTABLE" in r.raisons
            else "HARD_LIMIT"
            if any(x.startswith("hard_safety_limit") for x in r.raisons)
            else r.etat.replace("SKIRTING_", "")
        )
        details["fallbackReason"] = None if r.applique else code
        details["fallbackMessage"] = (
            "Coupe admissible selon les garde-fous ; précision non validée."
            if r.applique
            else FAILURES.get(code, FAILURES["AMBIGUOUS"])[1]
        )
        details.pop("_start", None)
        details["totalMs"] = round((time.perf_counter() - start) * 1000, 3)
        return GuardedResult(r, details)
    except (ValueError, TypeError, cv2.error, OverflowError):
        return _blocked(base, "ERROR_FAILSAFE", details)

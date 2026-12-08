"""Placement E2E Consistency V1 — safe gating of a NEW projective placement (decision layer only).

The search (candidates, scores, gates of Placement Engine V1) is unchanged. This module decides,
from the already computed CURRENT / NEW reports, which path is allowed:

  CURRENT_AUTO        CURRENT is credible and NEW brings no clear, uncontradicted gain
  NEW_AUTO            NEW plane + architectural axes + scale are supported by independent evidence
  PROJECTIVE_ONLY     NEW plane is reliable, but scale and/or architectural axes are weak
  MANUAL_RECOMMENDED  contradictions / under-constrained architecture, CURRENT not credible
  UNSUPPORTED         scene domain not supported by the interior engine (CURRENT fallback)

Separated on purpose: A floor PLANE (projective), B ARCHITECTURAL AXES, C suggested board
ORIENTATION, D the user's orientation (floor UV, never touches H). Nothing here reads scene ids.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from app.services import placement_quality as pq

ORDER = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
# ADE20K (0-indexed) classes that only exist outdoors / through a large opening.
OUTDOOR = (2, 4, 6, 9, 11, 13, 16, 21, 26, 29, 46, 52, 60, 68)
ADE_WALL, ADE_CEILING, ADE_BUILDING = 0, 5, 1
CURRENT_CREDIBLE_SCORE = 0.8  # same scale as the engine score (line support - misalignment)
AXIS_CONTRADICTION_DEG = 8.0  # two credible hypotheses whose axis families differ more
CURRENT_SELF_CONSISTENCY_DEG = 8.0  # = renderer architectureFailedDeg (geometry-validation.js)
AUTO_CONTRADICTION_MAX = 0.3  # above: no automatic NEW render (MANUAL_RECOMMENDED)


def at_least(level: str | None, minimum: str) -> bool:
    return ORDER.get(level or "LOW", 0) >= ORDER[minimum]


def scene_domain(labels: np.ndarray | None, junction_length: float, width: int) -> dict[str, Any]:
    """INTERIOR / EXTERIOR / UNKNOWN from labels already computed (no new model)."""
    if labels is None:
        return {"domain": "UNKNOWN", "reason": "no semantic labels"}
    n = max(1, labels.size)
    outdoor = float(np.isin(labels, OUTDOOR).sum() / n)
    wall = float((labels == ADE_WALL).sum() / n)
    ceiling = float((labels == ADE_CEILING).sum() / n)
    building = float((labels == ADE_BUILDING).sum() / n)
    junction = junction_length / max(1, width)
    d = {
        "outdoorShare": round(outdoor, 4),
        "wallShare": round(wall, 4),
        "ceilingShare": round(ceiling, 4),
        "buildingShare": round(building, 4),
        "floorWallJunction": round(junction, 3),
    }
    if outdoor >= 0.10 or (outdoor >= 0.01 and wall + ceiling < 0.05):
        return {"domain": "EXTERIOR", **d}
    if wall + ceiling >= 0.05 and outdoor < 0.05 and junction >= 0.10:
        return {"domain": "INTERIOR", **d}
    return {"domain": "UNKNOWN", **d}


def axis_family_diff(a: list[np.ndarray], b: list[np.ndarray], floor: np.ndarray) -> float:
    """Worst image-angle difference between the two axis families over floor samples (deg)."""
    # T4 guard: no floor sample or a non-finite direction must never read as "no contradiction".
    if floor is None or not np.asarray(floor).any():
        return math.inf
    if not all(np.isfinite(np.asarray(v, float)).all() for v in (*a, *b)):
        return math.inf
    pts = pq.floor_samples(floor, 60)
    if len(pts) == 0:
        return math.inf
    worst = 0.0
    for x, y in pts:
        fam = []
        for dirs in (a, b):
            angs = []
            for v in dirs:
                if abs(v[2]) < 1e-9:
                    dx, dy = v[0], v[1]
                else:
                    dx, dy = v[0] / v[2] - x, v[1] / v[2] - y
                ang = math.degrees(math.atan2(dy, dx)) % 180
                if not math.isfinite(ang):
                    return math.inf
                angs.append(ang)
            fam.append(angs)

        def distance(p: float, q: float) -> float:
            delta = abs(p - q) % 180.0
            return min(delta, 180.0 - delta)

        # Unoriented lines and an unordered pair: sorting angles fails across 0/180.
        direct = max(distance(fam[0][0], fam[1][0]), distance(fam[0][1], fam[1][1]))
        swapped = max(distance(fam[0][0], fam[1][1]), distance(fam[0][1], fam[1][0]))
        worst = max(worst, min(direct, swapped))
    return worst


def gate(
    new: dict[str, Any] | None,
    current: dict[str, Any],
    *,
    new_conf: dict[str, str] | None,
    same: bool,
    floor: np.ndarray,
    domain: dict[str, Any],
    declared: list[np.ndarray] | None = None,
    current_conf: dict[str, str] | None = None,
) -> dict[str, Any]:
    reasons: list[str] = []
    cur_valid = bool(current["quality"]["valid"])
    # CURRENT must agree with ITSELF: its quad axes vs the vanishing points it declares to the
    # renderer (a fallback trapezoid inconsistent with its own VPs fails the physical gate).
    cur_consistency = (
        axis_family_diff(current["directions"], declared, floor)
        if declared and len(declared) >= 2
        else None
    )
    cur_consistent = cur_consistency is None or cur_consistency <= CURRENT_SELF_CONSISTENCY_DEG
    # A CURRENT without a declared vanishing-point pair (frontal fallback) is only "consistent by
    # default"; with or without a pair, valid contradicting evidence still applies (P2, below).
    cur_declared_pair = cur_consistency is not None
    floor_ok = floor is not None and bool(np.asarray(floor).any())
    cur_credible = (
        cur_valid and cur_consistent and floor_ok and current["score"] >= CURRENT_CREDIBLE_SCORE
    )
    out: dict[str, Any] = {
        "currentSelfConsistencyDeg": None
        if cur_consistency is None
        else (round(cur_consistency, 2) if math.isfinite(cur_consistency) else 999.0),
        "sceneDomain": domain.get("domain", "UNKNOWN"),
        "domainEvidence": domain,
        "currentCredible": cur_credible,
        "currentDeclaredVanishingPair": cur_declared_pair,
        "currentScore": current["score"],
    }

    def finish(path: str, reason: str, replacement: str = "LOW") -> dict[str, Any]:
        # Candidate diagnostics stay available, but product confidences ALWAYS own the rendered H.
        fields = (
            "projectiveConfidence",
            "architecturalAxisConfidence",
            "scaleConfidence",
            "boundaryConfidence",
            "cameraPhysicalConfidence",
            "orientationSuggestionConfidence",
        )
        alternative = {k: out.get(k, "LOW") for k in fields} if new is not None else None
        cc = current_conf or {}
        current_levels = {
            "projectiveConfidence": cc.get("perspective", "LOW"),
            # Legacy CURRENT has no independently verified architectural-axis confidence.
            "architecturalAxisConfidence": "LOW",
            "scaleConfidence": cc.get("scale", "LOW"),
            "boundaryConfidence": cc.get("floorBoundary", "LOW"),
            "cameraPhysicalConfidence": cc.get("cameraPhysical", "LOW"),
            "orientationSuggestionConfidence": "LOW",
        }
        projective = path in ("NEW_AUTO", "PROJECTIVE_ONLY")
        selected = alternative if projective else current_levels
        out["candidateEvidence"] = {
            k: out.get(k)
            for k in (
                "axisSources",
                "measuredLineVanishingPoints",
                "axesDerivedFromJunctions",
                "independentFamilies",
                "independentEvidenceCount",
                "evidenceFamilyCount",
            )
        }
        out.update(selected or current_levels)
        out.update(
            selectedPath=path,
            fallbackReason=reason,
            replacementConfidence=replacement,
            selectedPlacementSource="PROJECTIVE" if projective else "CURRENT",
            selectedPlacementConfidence=dict(selected or current_levels),
            alternativePlacementConfidence=current_levels if projective else alternative,
        )
        if not projective:
            families = sorted(k for k, v in (current.get("perGroup") or {}).items() if v >= 0.12)
            out.update(
                evidenceFamilyCount=len(families),
                independentEvidenceCount=len(families),
                independentFamilies=families,
            )
        return out

    # Domain policy precedes EVERY early return; UNKNOWN remains distinct from EXTERIOR.
    if out["sceneDomain"] == "EXTERIOR":
        return finish(
            "UNSUPPORTED", "UNSUPPORTED_EXTERIOR: interior engine not applied (CURRENT fallback)"
        )
    if new is None or new_conf is None:
        return finish(
            "CURRENT_AUTO" if cur_credible else "MANUAL_RECOMMENDED",
            "no NEW hypothesis" if cur_credible else "no NEW hypothesis; CURRENT not credible",
        )
    q_valid = bool(new["quality"]["valid"])
    src = [str(s) for s in (new.get("from") or [])]

    # Primitive that MEASURED each axis: LINES (segments), JUNCTIONS (floor/wall boundary) or PRIOR.
    def axis_source(s: str) -> str:
        if "CAMERA_PRIOR" in s or "layout-horizon" in s:
            return "PRIOR"
        if "SEMANTICS" in s or "ROOM_LAYOUT" in s:
            return "JUNCTIONS"
        return "LINES" if s == "LINE_GEOMETRY" else "PRIOR"

    sources = (
        ["JUNCTIONS", "JUNCTIONS"]
        if new.get("orientation") == "walls"
        else [axis_source(s) for s in src]
    )
    measured = sum(1 for s in sources if s == "LINES")  # VPs measured from line segments only
    both_measured = len(sources) == 2 and "PRIOR" not in sources
    derived_from_junctions = "JUNCTIONS" in sources
    al = (new.get("alignment") or {}).get("SEMANTICS") or {}
    share, pieces = al.get("lengthShareWithin3Deg"), al.get("pieces") or 0
    # The junctions VERIFY the axes only when no axis was built from them (no double counting).
    junction_independent = (not derived_from_junctions) and share is not None and pieces >= 2
    families = sorted(
        {s for s in sources if s != "PRIOR"}
        | ({"JUNCTIONS"} if junction_independent and (share or 0) >= 0.75 else set())
    )
    independent = len(families)
    # --- contradictions (independent hypotheses that disagree) ---
    contradiction, why = 0.0, []
    diff = None
    if cur_credible and not same:
        diff = axis_family_diff(new["directions"], current["directions"], floor)
        out["axisFamilyDiffVsCurrentDeg"] = round(diff, 2) if math.isfinite(diff) else 999.0
        if diff > AXIS_CONTRADICTION_DEG:
            contradiction = max(contradiction, min(1.0, diff / 30.0))
            why.append(f"CURRENT (score {current['score']}) and NEW axes differ by {diff:.1f} deg")
    if share is not None and pieces >= 2 and share < 0.75:
        contradiction = max(contradiction, round(1 - share, 3))
        why.append(f"only {share:.0%} of the floor/wall junction length follows the NEW axes")
    # T4 guard: unmeasurable evidence is maximal contradiction, never silent.
    new_dirs = new.get("directions") or []
    unmeasurable = not floor_ok or len(new_dirs) < 2 or not all(
        np.isfinite(np.asarray(v, float)).all() for v in new_dirs
    )
    if unmeasurable:
        contradiction = 1.0
        why.append("NEW axes or floor samples not measurable (non-finite / empty)")
    # --- confidences (A plane, B axes, scale, boundary, camera, C suggestion) ---
    per = new.get("perGroup") or {}
    persp = (
        "LOW"
        if not q_valid
        else (
            "HIGH"
            if len([v for v in per.values() if v >= 0.12]) >= 2
            else "MEDIUM"
            if max(per.values(), default=0) >= 0.12
            else "LOW"
        )
    )
    if (
        measured == 2
        and junction_independent
        and share is not None
        and share >= 0.9
        and contradiction < 0.3
    ):
        axes = "HIGH"  # two line-measured axes, independently verified by the floor/wall junctions
    elif both_measured and contradiction < 0.3 and (share is None or pieces < 2 or share >= 0.75):
        axes = "MEDIUM"  # each axis measured by real evidence, no redundancy
    else:
        axes = "LOW"  # an axis comes from the focal prior, or the evidence contradicts itself
    scale = "MEDIUM" if new.get("physical") else "LOW"  # never HIGH without a metric reference
    boundary = new_conf.get("floorBoundary", "LOW")
    camera = new_conf.get("cameraPhysical", "LOW")
    out.update(
        {
            "projectiveConfidence": persp,
            "architecturalAxisConfidence": axes,
            "scaleConfidence": scale,
            "boundaryConfidence": boundary,
            "cameraPhysicalConfidence": camera,
            "orientationSuggestionConfidence": axes,
            "evidenceFamilyCount": independent,
            "independentEvidenceCount": independent,  # deprecated alias of evidenceFamilyCount
            "independentFamilies": families,
            "measuredLineVanishingPoints": measured,
            "axisSources": sources,
            "axesDerivedFromJunctions": derived_from_junctions,
            "evidenceContradiction": round(contradiction, 3),
            "contradictions": why,
        }
    )
    # --- path ---
    interior = out["sceneDomain"] == "INTERIOR"
    if out["sceneDomain"] == "EXTERIOR":
        path, fb = (
            "UNSUPPORTED",
            "UNSUPPORTED_EXTERIOR: interior engine not applied (CURRENT fallback)",
        )
    elif same and cur_credible:
        path, fb = "CURRENT_AUTO", "NEW confirms CURRENT"
    elif not q_valid or persp == "LOW":
        path, fb = (
            ("CURRENT_AUTO" if cur_credible else "MANUAL_RECOMMENDED"),
            "NEW plane not reliable",
        )
    elif cur_credible:
        strong = (
            axes == "HIGH"
            and independent >= 2
            and contradiction < 0.3
            and new["score"] >= current["score"] + 0.25
            and interior
        )
        path, fb = (
            ("NEW_AUTO", "")
            if strong
            else ("CURRENT_AUTO", "CURRENT credible; NEW gain not independently supported")
        )
    elif contradiction >= AUTO_CONTRADICTION_MAX:
        path, fb = "MANUAL_RECOMMENDED", "contradictory architectural evidence"
    elif (
        interior
        and at_least(axes, "MEDIUM")
        and at_least(scale, "MEDIUM")
        and independent >= 2
        and contradiction < 0.3
        and (at_least(boundary, "MEDIUM") or axes == "HIGH")
    ):
        path, fb = "NEW_AUTO", ""
    elif contradiction < AUTO_CONTRADICTION_MAX:
        weak = [
            n
            for n, ok in (
                ("scale", at_least(scale, "MEDIUM")),
                ("axes", at_least(axes, "MEDIUM")),
                ("independent evidence", independent >= 2),
                ("domain", interior),
                ("boundary", at_least(boundary, "MEDIUM") or axes == "HIGH"),
            )
            if not ok
        ]
        path, fb = "PROJECTIVE_ONLY", "plane reliable; weak: " + ", ".join(weak)
    else:
        path, fb = "MANUAL_RECOMMENDED", "insufficient constraints"
    # P2 (Gate 03 V2): may a CURRENT_AUTO still be presented as automatic? Only evidence that is
    # itself valid AND comparable to CURRENT can contradict it (no new threshold; no sceneId):
    #  - T4: unmeasurable evidence (empty floor, non-finite axes) always counts;
    #  - the observed floor/wall junction CONFIRMS CURRENT when >= 75 % of it (>= 2 pieces) follows
    #    CURRENT: a confirmed CURRENT is not overruled by another estimate. A LOW share is NOT used
    #    against CURRENT: the detected junction also catches doorways, glazing and furniture, and on
    #    real photos a low share alone flagged correct placements (Gate 03 final review);
    #  - NEW axes count only if NEW is a comparable measurement: plane usable, both axes measured
    #    (an axis built from the focal PRIOR is an estimate, not a measurement) and NEW not itself
    #    contradicted by the junction.
    # A declared vanishing-point pair no longer exempts CURRENT. Active exactly when this gate runs
    # (PPAI_PLACEMENT_ENGINE_V1); the CURRENT H is still the one rendered, only the decision changes.
    cur_al = (current.get("alignment") or {}).get("SEMANTICS") or {}
    cur_share, cur_pieces = cur_al.get("lengthShareWithin3Deg"), cur_al.get("pieces") or 0
    junction_observed = cur_share is not None and cur_pieces >= 2
    current_confirmed = junction_observed and cur_share >= 0.75
    new_comparable = (
        q_valid
        and persp != "LOW"
        and both_measured
        and (share is None or pieces < 2 or share >= 0.75)
    )
    against, against_why = 0.0, []
    if unmeasurable:
        against = 1.0
        against_why.append("unmeasurable evidence")
    if (
        new_comparable
        and not current_confirmed
        and diff is not None
        and diff > AXIS_CONTRADICTION_DEG
    ):
        against = max(against, min(1.0, diff / 30.0))
        against_why.append(f"measured NEW axes differ from CURRENT by {diff:.1f} deg")
    out.update(
        contradictionAgainstCurrent=round(against, 3),
        contradictionAgainstCurrentReasons=against_why,
        currentConfirmedByJunction=bool(current_confirmed),
        newComparableToCurrent=bool(new_comparable),
    )
    if path == "CURRENT_AUTO" and against >= AUTO_CONTRADICTION_MAX:
        path, fb = (
            "MANUAL_RECOMMENDED",
            "valid evidence contradicts CURRENT: " + "; ".join(against_why),
        )
    if path == "PROJECTIVE_ONLY":
        out["orientationSuggestionConfidence"] = "LOW" if not at_least(axes, "MEDIUM") else axes
    replacement = (
        "HIGH"
        if path == "NEW_AUTO" and not cur_credible
        else "MEDIUM"
        if path in ("NEW_AUTO", "PROJECTIVE_ONLY")
        else "LOW"
    )
    if reasons:
        out["notes"] = reasons
    return finish(path, fb, replacement)

# Auto-presentation gate V1 (flag PPAI_PLACEMENT_MASK_QUALITY_GATE_V1, OFF by default).
# Decides only whether a selected placement may be PRESENTED as automatic; it never changes which
# H is rendered. Frozen on DEV before the holdout was read (see agents/A-gating-wave4.md):
#   "1"      : PROJECTIVE_ONLY is never automatic (the gate itself lists weak evidence).
#   "strict" : additionally, no automatic path with boundaryConfidence LOW (floor/wall junction not
#              observed). NOTE: none of these signals measures the floor MASK quality.
AUTO_PRESENTATION_MODES = ("0", "1", "strict")


def auto_presentation_gate(safe: dict[str, Any] | None, mode: str | None) -> dict[str, Any] | None:
    """Returns a NEW dict (the input is never mutated, handoff 03 C9). Mode "0"/unknown: unchanged.

    A demotion changes only the PRESENTED path; the selected source and its confidences are those of
    the H actually rendered (the demoted path is kept in ``autoDemotedFrom``).
    """
    mode = (mode or "0").strip().lower()
    if safe is None or mode not in ("1", "strict"):
        return safe
    path = safe.get("selectedPath")
    why = None
    if path == "PROJECTIVE_ONLY":
        why = "projective-only placement is not presented as automatic"
    elif (
        mode == "strict"
        and path in ("CURRENT_AUTO", "NEW_AUTO")
        and not at_least(safe.get("boundaryConfidence"), "MEDIUM")
    ):
        why = "floor/wall junction not observed (boundaryConfidence LOW)"
    out = dict(safe)
    out["autoPresentationGate"] = {"mode": mode, "demoted": why is not None}
    if why is None:
        return out
    out["autoDemotedFrom"] = path
    out["selectedPath"] = "MANUAL_RECOMMENDED"
    previous = safe.get("fallbackReason") or ""
    out["fallbackReason"] = f"AUTO_PRESENTATION_GATE: {why}" + (f" ({previous})" if previous else "")
    out["autoPresentationGate"]["reason"] = why
    return out

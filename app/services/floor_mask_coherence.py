"""Floor Mask Coherence V1 (flag PPAI_FLOOR_MASK_COHERENCE_V1, signal only, no model).

Principle: the semantic model already says "this is floor" for some pixels. The
pipeline then removes pixels from what will be painted (foreground understanding,
GrabCut-like photo refinement, object evidence). When a LARGE share of floor that the
model sees is NOT painted, the final mask disagrees with its own semantic evidence:
either the floor was taken for an object (old-floor island under a table, half of a
room left untouched) or the refinement was wrong. Small shares are normal (furniture
feet, legitimately-protected rugs, plinth bands).

  unpaintedSemanticFrac = |semantic_floor AND NOT painted| / |painted|

Benchmark A3 cycle 2 (MQ-001..00x): best single signal of 20 compared on DEV (labels
frozen before signals). Exposed in provenance only; it never changes the mask, the
H, nor the gate (gate wiring is a separate, reviewed decision).
"""
from __future__ import annotations

import os
import time
from typing import Any

import numpy as np

VERSION = "floor-mask-coherence-v1"
# Rule of principle (not fitted on one scene): the floor the model sees (top1 = floor) but
# that is not painted must stay a small fraction of the painted floor: 5 % (1/20).
# Measured (A3 cycle 2, MQ-002): DEV GOOD max 0.030, DEV BAD max 0.040; DEV-DIAGNOSTIC
# (contaminated) H01 0.41, H03 0.23, H04 0.28, H05 0.10. Any threshold in [0.031, 0.10]
# gives the same DEV / DIAG outcome.
LOW_THRESHOLD = 0.05
MIN_PAINTED_FRACTION = 0.01

_TRUE = ("1", "true", "yes", "on")


def _flag(env: str, attr: str) -> bool:
    """Declared setting (``Settings.<attr>``, also read from ``.env``); an explicit process
    environment value wins (read at call time, so a restart is not needed in tests)."""
    raw = os.environ.get(env)
    if raw is not None:
        return raw.strip().lower() in _TRUE
    from app.core.config import get_settings

    return bool(getattr(get_settings(), attr, False))


def coherence_enabled() -> bool:
    """Signal computed (PPAI_FLOOR_MASK_COHERENCE_V1) or needed by the veto (PPAI_MASK_QUALITY_VETO_V1)."""
    return (_flag("PPAI_FLOOR_MASK_COHERENCE_V1", "floor_mask_coherence_v1")
            or veto_enabled())


def veto_enabled() -> bool:
    return _flag("PPAI_MASK_QUALITY_VETO_V1", "mask_quality_veto_v1")


def assess_floor_mask_coherence(semantic_floor: np.ndarray, painted: np.ndarray) -> dict[str, Any]:
    t0 = time.perf_counter()
    sem = np.asarray(semantic_floor, dtype=bool)
    vis = np.asarray(painted, dtype=bool)
    if sem.shape != vis.shape:
        return {"version": VERSION, "maskQuality": "UNKNOWN", "reasons": ["shape mismatch"],
                "elapsedMs": round((time.perf_counter() - t0) * 1000, 2)}
    painted_px = int(vis.sum())
    if painted_px < MIN_PAINTED_FRACTION * vis.size:
        return {"version": VERSION, "maskQuality": "UNKNOWN", "reasons": ["painted floor too small"],
                "paintedFraction": round(painted_px / max(vis.size, 1), 4),
                "elapsedMs": round((time.perf_counter() - t0) * 1000, 2)}
    unpainted = sem & ~vis
    frac = float(unpainted.sum()) / painted_px
    claimed = float((vis & ~sem).sum()) / painted_px
    level = "LOW" if frac >= LOW_THRESHOLD else "OK"
    reasons = ([f"model floor not painted = {frac:.3f} of painted floor (>= {LOW_THRESHOLD})"]
               if level == "LOW" else [])
    return {
        "version": VERSION,
        "maskQuality": level,
        "reasons": reasons,
        "unpaintedSemanticFrac": round(frac, 4),
        "paintedNotSemanticFrac": round(claimed, 4),
        "paintedFraction": round(painted_px / vis.size, 4),
        "threshold": LOW_THRESHOLD,
        "elapsedMs": round((time.perf_counter() - t0) * 1000, 2),
    }


# Mask Quality Veto V1 (flag PPAI_MASK_QUALITY_VETO_V1, OFF by default). Presentation only:
# a LOW floor-mask coherence never lets an automatic path be PRESENTED as automatic. The
# placement (H, source, renderer class) is untouched and the proposal is still shown: the
# decision becomes MANUAL_RECOMMENDED (UI "Proposition a verifier"), never a refusal.
# Applied per pass, on the mask of THAT pass (the one the UI would show), so the fast scene
# (shown alone when the quality worker is unavailable) and the quality scene follow one rule.
VETO_VERSION = "mask-quality-veto-v1"
# Paths the visualizer PRESENTS as automatic (parquet laid, no draft bar). PROJECTIVE_ONLY is one of
# them while the auto-presentation gate (Gate 03, PPAI_PLACEMENT_MASK_QUALITY_GATE_V1) is "0", which is
# the product profile; with the gate at "1"/"strict" it is already MANUAL_RECOMMENDED when it gets here.
AUTO_PATHS = ("CURRENT_AUTO", "NEW_AUTO", "PROJECTIVE_ONLY")


def mask_quality_veto(floor_placement: dict[str, Any] | None,
                      mask_quality: dict[str, Any] | None,
                      verified_pass: bool = True) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """-> (floorPlacement for this scene, veto report). Never mutates its inputs: the
    placement dict is shared with later rebuilds of the same photo (stable perspective).

    ``verified_pass`` is False for the progressive FAST scene: its mask has not been through the
    quality-pass foreground refinement, so its coherence is not the one of the mask the product
    keeps (cloud CPU f32, A3 wave 3: fast-pass values < 0.03 on every AUTO scene of DEV, DEV-DIAG
    and BLIND-V2, including the ones LOW on the quality pass). The fast scene is shown alone only
    when the quality worker is unavailable; it is then presented as a draft, never as AUTO."""
    import copy

    level = (mask_quality or {}).get("maskQuality", "UNKNOWN")
    path = (floor_placement or {}).get("selectedPath")
    report: dict[str, Any] = {
        "version": VETO_VERSION, "maskQuality": level,
        "unpaintedSemanticFrac": (mask_quality or {}).get("unpaintedSemanticFrac"),
        "threshold": (mask_quality or {}).get("threshold", LOW_THRESHOLD),
        "verifiedPass": bool(verified_pass), "inputPath": path, "demoted": False,
    }
    if floor_placement is None or path not in AUTO_PATHS:
        return floor_placement, report
    if level == "LOW":
        why = (f"floor mask disagrees with model floor (unpaintedSemanticFrac "
               f"{report['unpaintedSemanticFrac']} >= {report['threshold']})")
    elif not verified_pass:
        why = "fast pass: floor mask quality not verified (quality pass pending or unavailable)"
    else:
        return floor_placement, report
    out = copy.deepcopy(floor_placement)
    out["autoDemotedFrom"] = out.get("autoDemotedFrom") or path
    out["selectedPath"] = "MANUAL_RECOMMENDED"
    previous = out.get("fallbackReason") or ""
    out["fallbackReason"] = f"MASK_QUALITY_VETO: {why}" + (f" ({previous})" if previous else "")
    safe = (out.get("diagnostics") or {}).get("safeGate")
    if isinstance(safe, dict):
        safe["selectedPath"] = "MANUAL_RECOMMENDED"
        safe["autoDemotedFrom"] = safe.get("autoDemotedFrom") or path
    report.update(demoted=True, reason=why)
    out["maskQualityVeto"] = report
    return out, report

"""Placement E2E Consistency V1 — safe gating (decision layer) + regenerated scene outcomes."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from app.services.placement_gate import gate, scene_domain

ROOT = Path(__file__).resolve().parents[1]
W, H = 800, 600
FLOOR = np.zeros((H, W), bool)
FLOOR[350:, :] = True
INTERIOR = {"domain": "INTERIOR"}
NEW_CONF = {"floorBoundary": "MEDIUM", "cameraPhysical": "HIGH"}


def cand(
    score: float,
    dirs: list[tuple[float, float]],
    *,
    valid: bool = True,
    physical: bool = True,
    sources: tuple[str, str] = ("LINE_GEOMETRY", "LINE_GEOMETRY"),
    share: float | None = 0.95,
    pieces: int = 3,
    orientation: str = "lines",
) -> dict[str, Any]:
    return {
        "score": score,
        "quality": {"valid": valid},
        "perGroup": {"LINE_GEOMETRY": 1.0},
        "alignment": {
            "SEMANTICS": {"errorDeg": 0.5, "pieces": pieces, "lengthShareWithin3Deg": share}
        }
        if share is not None
        else {},
        "from": list(sources),
        "physical": physical,
        "orientation": orientation,
        "directions": [np.array([x, y, 1.0]) for x, y in dirs],
    }


A = [(-900.0, 250.0), (1700.0, 260.0)]
B = [(100.0, 250.0), (3000.0, 270.0)]  # another axis family


def test_current_fallback_without_new() -> None:
    g = gate(None, cand(1.0, A), new_conf=None, same=False, floor=FLOOR, domain=INTERIOR)
    assert g["selectedPath"] == "CURRENT_AUTO"


def test_new_selection_when_current_invalid_and_evidence_independent() -> None:
    g = gate(
        cand(1.3, A),
        cand(-1.0, B, valid=False),
        new_conf=NEW_CONF,
        same=False,
        floor=FLOOR,
        domain=INTERIOR,
    )
    assert g["selectedPath"] == "NEW_AUTO"
    assert g["architecturalAxisConfidence"] == "HIGH" and g["independentEvidenceCount"] == 2


def test_contradiction_keeps_credible_current() -> None:
    # CURRENT credible and line-supported, NEW axes ~ another family: NEW is not promoted.
    # Gate 03 V2: the floor/wall junction (95 % along CURRENT) confirms CURRENT, with or without
    # a declared vanishing-point pair; without junction evidence two measurements disagree -> MANUAL.
    declared = [np.array([x, y, 1.0]) for x, y in B]
    for kw in ({"declared": declared}, {}):
        g = gate(
            cand(1.3, A), cand(0.95, B), new_conf=NEW_CONF, same=False, floor=FLOOR,
            domain=INTERIOR, **kw,
        )
        assert g["selectedPath"] == "CURRENT_AUTO" and g["evidenceContradiction"] >= 0.3
        assert g["currentConfirmedByJunction"] is True
    g = gate(
        cand(1.3, A, share=None), cand(0.95, B, share=None), new_conf=NEW_CONF, same=False,
        floor=FLOOR, domain=INTERIOR, declared=declared,
    )
    assert g["selectedPath"] == "MANUAL_RECOMMENDED" and g["contradictionAgainstCurrent"] >= 0.3


def test_manual_recommended_on_contradiction_without_credible_current() -> None:
    g = gate(
        cand(1.3, A, share=0.3),
        cand(-1.0, B, valid=False),
        new_conf=NEW_CONF,
        same=False,
        floor=FLOOR,
        domain=INTERIOR,
    )
    assert g["selectedPath"] == "MANUAL_RECOMMENDED"


def test_projective_only_when_scale_or_axes_weak() -> None:
    g = gate(
        cand(1.3, A, physical=False, sources=("LINE_GEOMETRY", "LINE_GEOMETRY+CAMERA_PRIOR")),
        cand(-1.0, B, valid=False),
        new_conf=NEW_CONF,
        same=False,
        floor=FLOOR,
        domain=INTERIOR,
    )
    assert g["selectedPath"] == "PROJECTIVE_ONLY"
    assert g["scaleConfidence"] == "LOW" and g["orientationSuggestionConfidence"] == "LOW"
    assert g["projectiveConfidence"] in ("MEDIUM", "HIGH")  # the plane stays valid


def test_scale_never_high_without_metric_reference() -> None:
    g = gate(
        cand(1.3, A),
        cand(-1.0, B, valid=False),
        new_conf=NEW_CONF,
        same=False,
        floor=FLOOR,
        domain=INTERIOR,
    )
    assert g["scaleConfidence"] != "HIGH"


def test_junction_derived_axes_not_double_counted() -> None:
    g = gate(
        cand(1.3, A, sources=("LINE_GEOMETRY", "LINE_GEOMETRY+SEMANTICS")),
        cand(-1.0, B, valid=False),
        new_conf=NEW_CONF,
        same=False,
        floor=FLOOR,
        domain=INTERIOR,
    )
    assert g["axesDerivedFromJunctions"] and g["architecturalAxisConfidence"] != "HIGH"


def test_exterior_rejected() -> None:
    labels = np.full((H, W), 3, np.int32)
    labels[:200] = 2  # sky
    d = scene_domain(labels, 0.0, W)
    assert d["domain"] == "EXTERIOR"
    g = gate(
        cand(1.3, A),
        cand(-1.0, B, valid=False),
        new_conf=NEW_CONF,
        same=False,
        floor=FLOOR,
        domain=d,
    )
    assert g["selectedPath"] == "UNSUPPORTED"


def test_unknown_domain_never_new_auto() -> None:
    g = gate(
        cand(1.3, A),
        cand(-1.0, B, valid=False),
        new_conf=NEW_CONF,
        same=False,
        floor=FLOOR,
        domain={"domain": "UNKNOWN"},
    )
    assert g["selectedPath"] == "PROJECTIVE_ONLY"


def scene(sid: str) -> dict[str, Any]:
    p = ROOT / f"review/placement-engine-v1/scenes/new/{sid}.json"
    if not p.exists():
        pytest.skip("regenerated scenes not available")
    return json.loads(p.read_text(encoding="utf-8"))["floorPlacement"]


def test_premibel_chambre_recovery_stays_automatic() -> None:
    fp = scene("premibel-chambre")
    assert fp["selectedPath"] in ("NEW_AUTO", "PROJECTIVE_ONLY") and fp["source"] != "CURRENT"


def test_piece_arcades_new_rejected() -> None:
    assert scene("piece-arcades")["selectedPath"] in ("CURRENT_AUTO", "MANUAL_RECOMMENDED")


def test_bureau_vide_current() -> None:
    assert scene("bureau-vide")["source"] == "CURRENT"


def test_terrasse_premibel_unsupported() -> None:
    assert scene("terrasse-premibel")["selectedPath"] == "UNSUPPORTED"


def test_no_scene_ids_in_gate() -> None:
    src = (ROOT / "app/services/placement_gate.py").read_text(encoding="utf-8")
    ids = [
        s["id"]
        for s in json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    ]
    for sid in ids:
        assert not re.search(rf"\b{re.escape(sid)}\b", src), sid


def test_js_e2e_invariant() -> None:
    out = subprocess.run(
        ["node", "tools/placement-e2e.check.mjs"], cwd=ROOT, capture_output=True, text=True
    )
    assert out.returncode == 0, out.stderr[-2000:]

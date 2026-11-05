"""Revue humaine des plinthes : une DONNÉE de scène, séparée de la politique automatique.

L'automatique (V3 gelée) garde sa limite dure de 3 % ; un humain peut accepter
un candidat au-delà, pour CETTE scène, sans jamais changer la politique.
"""

import json
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from app.services import skirting as sk
from app.services import skirting_review as sr

sys.path.insert(0, str(Path(__file__).parent))
import test_skirting_v3 as synth  # noqa: E402


def _scene_au_dela_de_3_pourcent():
    """Plinthe nette, mais si peu de sol visible que la coupe dépasse 3 %."""
    img, masque, verite, labels = synth._piece()
    h = 1000
    horizon = synth.HORIZON * synth.H / h
    return img[:h], masque[:h], verite[:h], labels[:h], horizon


def _decision(base, geometrie, decision=sr.ACCEPTED, correction=None, etat="X", **kw):
    h, w = base.shape
    return sr.DecisionRevue(
        scene_id=kw.get("scene_id", "scene"),
        decision=decision,
        timestamp="2026-11-04T10:00:00Z",
        reviewer="human-review",
        source_resolution=kw.get("resolution", (w, h)),
        automatic_state=etat,
        automatic_risk=0.25,
        automatic_removed_ratio=0.04,
        candidate_geometry=geometrie,
        correction_geometry=correction,
        extra={
            "scope": "test-only",
            "skirtingConfigHash": sr.config_hash(),
            "photoHash": sr.photo_hash(b"test-photo"),
            "baselineMaskHash": sr.mask_hash(base),
            "candidateHash": sr.mask_hash(sr.appliquer_geometrie(base, geometrie)),
            "manualGeometryHash": sr.geometry_hash(correction or []),
        },
    )


def apply_review(sid, base, auto, applied, reviews):
    candidate = (
        sr.appliquer_geometrie(base, reviews[sid].candidate_geometry) if sid in reviews else auto
    )
    return sr.masque_produit(
        sid,
        base,
        auto,
        applied,
        reviews,
        context=sr.review_context(b"test-photo", base, candidate),
        allow_test=True,
    )


@pytest.fixture(scope="module")
def au_dela():
    img, masque, verite, labels, horizon = _scene_au_dela_de_3_pourcent()
    r = sk.separer_plinthe(masque, img, horizon, labels)
    return img, masque, verite, labels, horizon, r


def test_automatic_3pct_limit_unchanged(au_dela):
    _, masque, _, _, _, r = au_dela
    assert sk.PARAMETRES.retrait_max_fraction == 0.03
    assert r.etat == sk.SKIRTING_REVIEW_RECOMMENDED and r.failsafe
    assert any(x.startswith("hard_safety_limit") for x in r.raisons)
    assert np.array_equal(r.masque, masque)
    assert r.candidat is not None
    assert (masque & ~r.candidat).sum() / masque.sum() > 0.03


def test_review_can_accept_candidate_above_3pct(au_dela):
    _, masque, verite, _, _, r = au_dela
    geo = sr.geometrie_retiree(masque, r.candidat)
    revues = {"scene": _decision(masque, geo, etat=r.etat)}
    produit = apply_review("scene", masque, r.masque, r.applique, revues)
    assert produit.provenance == sr.PROV_REVUE and produit.source == "human"
    assert np.array_equal(produit.masque, r.candidat)
    assert (masque & ~produit.masque).sum() / masque.sum() > 0.03
    assert revues["scene"].statut == "human-reviewed-skirting-contour"


def test_review_acceptance_does_not_change_automatic_policy(au_dela):
    img, masque, _, labels, horizon, r = au_dela
    geo = sr.geometrie_retiree(masque, r.candidat)
    apply_review(
        "scene", masque, r.masque, r.applique, {"scene": _decision(masque, geo, etat=r.etat)}
    )
    again = sk.separer_plinthe(masque, img, horizon, labels)
    assert again.etat == r.etat and np.array_equal(again.masque, masque)
    assert sk.PARAMETRES.retrait_max_fraction == 0.03


def test_rejected_candidate_returns_baseline():
    img, masque, _, labels = synth._piece()
    r = sk.separer_plinthe(masque, img, synth.HORIZON, labels)
    assert r.applique  # une coupe automatique existe…
    revues = {"s": _decision(masque, [], decision=sr.REJECTED, etat=r.etat, scene_id="s")}
    produit = apply_review("s", masque, r.masque, r.applique, revues)
    assert np.array_equal(produit.masque, masque)  # … le refus humain rend le départ
    assert produit.provenance == sr.PROV_BASE and produit.source == "human"


def test_corrected_candidate_uses_source_coordinates():
    base = np.zeros((100, 200), bool)
    base[50:, :] = True
    poly = [[10.0, 50.0], [59.0, 50.0], [59.0, 54.0], [10.0, 54.0]]  # pixels SOURCE
    revues = {"s": _decision(base, [], decision=sr.CORRECTED, correction=[poly], scene_id="s")}
    produit = apply_review("s", base, base, False, revues)
    retire = base & ~produit.masque
    assert produit.provenance == sr.PROV_CORRIGE
    assert retire.sum() == 49 * 4 and retire[50:54, 10:59].all()
    # Même décision, autre résolution : ignorée, jamais rééchelonnée en silence.
    autre = {
        "s": _decision(
            base, [], decision=sr.CORRECTED, correction=[poly], scene_id="s", resolution=(400, 200)
        )
    }
    p2 = apply_review("s", base, base, False, autre)
    assert np.array_equal(p2.masque, base) and p2.raison.startswith("review_ignored:resolution")


def test_human_reviewed_precedence():
    base = np.ones((40, 40), bool)
    auto = base.copy()
    auto[:5] = False
    geo = [[[0.0, 0.0], [39.0, 0.0], [39.0, 9.0], [0.0, 9.0]]]
    humain = apply_review("s", base, auto, True, {"s": _decision(base, geo, scene_id="s")})
    assert humain.source == "human" and (~humain.masque).sum() == 39 * 9
    automatique = apply_review("s", base, auto, True, {})
    assert automatique.provenance == sr.PROV_AUTO and np.array_equal(automatique.masque, auto)
    depart = apply_review("s", base, auto, False, {})
    assert depart.provenance == sr.PROV_BASE and np.array_equal(depart.masque, base)


def test_json_export_import_roundtrip_is_deterministic(au_dela):
    _, masque, _, _, _, r = au_dela
    geo = sr.geometrie_retiree(masque, r.candidat)
    revues = {
        "b": _decision(masque, geo, etat=r.etat, scene_id="b"),
        "a": _decision(
            masque,
            [],
            decision=sr.CORRECTED,
            scene_id="a",
            correction=[[[1.5, 2.0], [30.0, 2.0], [30.0, 9.25]]],
        ),
    }
    texte = sr.exporter_revues(revues)
    relu = sr.charger_revues(texte)
    assert sr.exporter_revues(relu) == texte
    donnees = json.loads(texte)
    assert list(donnees["decisions"]) == ["a", "b"]
    d = donnees["decisions"]["b"]
    for champ in (
        "sceneId",
        "candidateVersion",
        "decision",
        "timestamp",
        "reviewer",
        "sourceResolution",
        "algorithmVersion",
        "automaticState",
        "automaticRisk",
        "automaticRemovedRatio",
        "candidateGeometry",
        "optionalCorrectionGeometry",
        "notes",
    ):
        assert champ in d
    assert d["groundTruth"] is False and d["kind"] == "human-reviewed product contour"
    assert '"x": 12.0' not in texte  # entiers écrits comme dans le navigateur


def test_invalid_review_files_are_refused():
    with pytest.raises(ValueError):
        sr.charger_revues({"format": "autre", "decisions": {}})
    base = {"sceneId": "s", "decision": "maybe", "sourceResolution": {"width": 4, "height": 4}}
    with pytest.raises(ValueError):
        sr.charger_revues({"format": sr.FORMAT, "decisions": {"s": base}})
    corr = {**base, "decision": "corrected", "optionalCorrectionGeometry": [[[0, 0], [1, 1]]]}
    with pytest.raises(ValueError):
        sr.charger_revues({"format": sr.FORMAT, "decisions": {"s": corr}})


def test_no_scene_specific_exception_in_code():
    racine = Path(__file__).resolve().parents[1] / "app/services"
    for nom in ("skirting.py", "skirting_review.py"):
        code = (racine / nom).read_text(encoding="utf-8")
        for scene in ("petite-piece", "petite_piece", "chambre", "salon", "sejour"):
            assert scene not in code, (nom, scene)


def test_stored_human_contour_is_cheap(au_dela):
    _, masque, _, _, _, r = au_dela
    grand = np.zeros((1067, 1600), bool)
    grand[:1000, :1000] = masque
    cand = grand.copy()
    cand[:1000, :1000] = r.candidat
    geo = sr.geometrie_retiree(grand, cand)
    revues = {"s": _decision(grand, geo, scene_id="s")}
    hits_before = sr._geometry_mask.cache_info().hits
    t = time.perf_counter()
    for _ in range(20):
        apply_review("s", grand, grand, False, revues)
    ms = (time.perf_counter() - t) * 1000 / 20
    assert sr._geometry_mask.cache_info().hits > hits_before
    assert sr._geometry_mask.cache_info().currsize <= 8
    assert ms < 500, ms  # source hashes + strict validation, once per photo

"""Séparation sol / plinthe V3 : preuve STRUCTURELLE (bande) pour le cas bois / bois.

La V3 ne baisse aucun seuil V2 : elle ajoute un profil aligné le long du mur
(haut + surface + bas à l'espacement géométrique) qui peut sauver un segment
que la V2 refusait seulement pour confiance faible ou ressemblance de joint.
"""

from dataclasses import replace

import cv2
import numpy as np

from app.services import skirting as sk
from app.services.floor_segmentation import ADE20K_FLOOR, ADE20K_WALL

H, W = 1500, 1000
HORIZON = 0.15
Y_H = HORIZON * H
R_VRAI = 0.05
MUR = (232, 226, 216)
PLINTHE_BOIS = (98, 60, 36)
SOL_BOIS = (104, 64, 38)  # presque la même couleur que la plinthe


def _piece(sol=SOL_BOIS, plinthe=PLINTHE_BOIS, ligne_contact=True, joints_alignes=None,
           masque_mode="deborde", graine=5, plinthe_continue=False):
    """Mur clair, plinthe bois, parquet bois proche. `joints_alignes` : liste de u
    (en hauteurs de plinthe sous le bas) où tracer des joints parallèles au mur."""
    rng = np.random.default_rng(graine)
    xs = np.arange(W)
    y_b = 600 + 0.08 * xs
    haut = R_VRAI * (y_b - Y_H)
    y_t = y_b - haut
    ys = np.arange(H)[:, None]
    est_sol = ys >= y_b[None, :]
    est_plinthe = (ys >= y_t[None, :]) & ~est_sol
    img = np.empty((H, W, 3), np.float32)
    img[:] = MUR
    img[est_plinthe] = plinthe
    # Lames qui fuient vers le mur + veinage fort (le bois n'est pas uniforme).
    grain = cv2.GaussianBlur(rng.normal(0, 1, (H, W)).astype(np.float32), (0, 0),
                             sigmaX=1.0, sigmaY=6.0)  # veinage allongé dans le sens des lames
    veinage = (np.sin(xs / 7.0)[None, :] * 9 + grain / grain.std() * 6)[..., None]
    fond = np.broadcast_to(np.asarray(sol, np.float32), (H, W, 3)) + veinage
    if ligne_contact:
        fond = np.where((np.abs(ys - y_b[None, :]) < 1)[..., None], fond - 30, fond)
    for u in joints_alignes or []:
        ligne = np.abs(ys - (y_b + u * haut)[None, :]) < 1
        fond = np.where(ligne[..., None], fond - 70, fond)
    if plinthe_continue:
        # Le parquet « continue » dans la plinthe : aucune preuve visuelle du bas.
        est_sol_ou_plinthe = est_sol | est_plinthe
        img = np.where(est_sol_ou_plinthe[..., None], fond, img)
    else:
        img = np.where(est_sol[..., None], fond, img)
    img = np.clip(img + rng.normal(0, 2, img.shape), 0, 255).astype(np.uint8)
    masque = (est_sol | est_plinthe) if masque_mode == "deborde" else est_sol.copy()
    labels = np.full((H, W), ADE20K_WALL, np.uint8)
    labels[masque] = ADE20K_FLOOR
    return img, masque, est_sol, labels


def test_wood_on_wood_band_rescue():
    img, masque, verite, labels = _piece()
    r = sk.separer_plinthe(masque, img, HORIZON, labels)
    assert r.etat == sk.SKIRTING_CONFIDENT, (r.etat, r.raisons,
                                             [(s.raisons, s.bande) for s in r.segments])
    perdu = int((verite & ~r.masque).sum())
    reste = int((r.masque & ~verite).sum())
    assert perdu < 0.002 * verite.sum()
    assert reste < 0.35 * int((masque & ~verite).sum())
    seg = r.segments[0]
    assert seg.bande["DUAL_EDGE"] >= 0.6 and seg.bande["WALL_ATTACHMENT"] >= 0.6


def test_aligned_parallel_joints_block_the_cut():
    """Des joints alignés plus forts que le bas de plinthe : on ne coupe pas."""
    img, masque, _, labels = _piece(joints_alignes=[1.0, 2.0, 2.6])
    r = sk.separer_plinthe(masque, img, HORIZON, labels)
    assert r.etat != sk.SKIRTING_CONFIDENT, (r.etat, [(s.raisons, s.bande) for s in r.segments])
    assert np.array_equal(r.masque, masque)


def test_no_bottom_edge_no_cut():
    """Plinthe indiscernable du parquet (même bois, même lames, sans ligne de contact)."""
    img, masque, _, labels = _piece(ligne_contact=False, plinthe_continue=True)
    r = sk.separer_plinthe(masque, img, HORIZON, labels)
    assert r.etat != sk.SKIRTING_CONFIDENT, (r.etat, [(s.raisons, s.bande) for s in r.segments])
    assert np.array_equal(r.masque, masque)


def test_already_correct_wood_stays_bit_identical():
    img, masque, _, labels = _piece(masque_mode="correct")
    r = sk.separer_plinthe(masque, img, HORIZON, labels)
    assert r.etat == sk.SKIRTING_ALREADY_CORRECT, (r.etat, r.raisons)
    assert np.array_equal(r.masque, masque) and r.masque.dtype == masque.dtype


def test_review_recommended_applies_nothing():
    img, masque, _, labels = _piece()
    p = replace(sk.PARAMETRES, retrait_max_fraction=1e-4)
    r = sk.separer_plinthe(masque, img, HORIZON, labels, p)
    assert r.etat == sk.SKIRTING_REVIEW_RECOMMENDED and r.failsafe
    assert np.array_equal(r.masque, masque)
    assert r.candidat is not None and not np.array_equal(r.candidat, masque)
    assert not (r.candidat & ~masque).any()  # le candidat n'ajoute jamais de sol
    d = r.diagnostic(W, H)
    assert d["reviewCandidate"] and d["candidateValidation"] == "automatic-unvalidated"


def test_thick_edge_artifact_stays_safe():
    """Mur très clair / plinthe foncée, plinthe basse près de l'horizon : la recherche
    de hauteur peut prendre les deux flancs de la même arête épaisse (petit `r`).
    Limite connue : l'issue doit rester SANS coupe (implausible ou ambigu)."""
    img, masque, _, labels = _piece()
    petit = img[:900].copy()
    r = sk.separer_plinthe(masque[:900], petit, 0.30, labels[:900])
    if r.etat != sk.SKIRTING_CONFIDENT:
        assert np.array_equal(r.masque, masque[:900])


def test_v3_never_lowers_v2_thresholds():
    p = sk.PARAMETRES
    assert (p.marge_decision_min, p.confiance_min, p.soutien_min) == (0.25, 0.60, 0.60)
    assert (p.application_min_colonnes, p.retrait_max_fraction, p.risque_max) == (60, 0.03, 0.45)


def test_v2_mode_is_reproducible():
    """`modele_bande=False` rend la V2 : aucune revue, aucun sauvetage."""
    img, masque, _, labels = _piece()
    p2 = replace(sk.PARAMETRES, modele_bande=False)
    r2 = sk.separer_plinthe(masque, img, HORIZON, labels, p2)
    assert r2.etat != sk.SKIRTING_REVIEW_RECOMMENDED
    assert all(not s.bande for s in r2.segments)
    assert all("band_structure_evidence" not in s.raisons for s in r2.segments)

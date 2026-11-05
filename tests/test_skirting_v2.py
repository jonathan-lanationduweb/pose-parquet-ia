"""Séparation sol / plinthe V2 : ne retirer QUE la plinthe, et seulement sûr.

Pièce synthétique : mur, plinthe, sol de lames veinées. Le bord mur / sol est
une droite oblique sous l'horizon, la hauteur de plinthe suit la contrainte
projective `y_b − y_t = r · (y_b − y_h)`. Les étiquettes imitent le
segmenteur : la plinthe débordée est vue comme du sol.
"""

from dataclasses import replace

import numpy as np

from app.services import skirting as sk
from app.services.floor_segmentation import ADE20K_FLOOR, ADE20K_RUG, ADE20K_WALL

H, W = 1000, 1000
HORIZON = 0.25
Y_H = HORIZON * H
R_VRAI = 0.05

BEIGE = (222, 205, 180)
BLANC = (246, 244, 240)
CLAIR = (235, 230, 222)
BLEU_SOMBRE = (70, 80, 110)
BOIS_SOMBRE = (110, 70, 40)
CHENE = (165, 110, 65)


def _piece(mur=CLAIR, plinthe=BOIS_SOMBRE, sol=CHENE, r=R_VRAI, masque_mode="deborde",
           avec_plinthe=True, joints=False, ombre=False, graine=3):
    rng = np.random.default_rng(graine)
    xs = np.arange(W)
    y_b = 420 + 0.08 * xs
    y_t = y_b - r * (y_b - Y_H) if avec_plinthe else y_b.copy()
    ys = np.arange(H)[:, None]
    img = np.empty((H, W, 3), np.float32)
    img[:] = mur
    est_sol = ys >= y_b[None, :]
    est_plinthe = (ys >= y_t[None, :]) & ~est_sol
    img[est_plinthe] = plinthe
    # Lames qui fuient vers le mur (bords quasi verticaux) + veinage léger.
    lames = (np.sin(xs / 9.0)[None, :] * 6 + rng.normal(0, 5, (H, W)))[..., None]
    fond = np.broadcast_to(np.asarray(sol, np.float32), (H, W, 3)) + lames
    if joints:
        # Joints parallèles au mur, nets et sombres, tous les 16 px sous le bord.
        dist = ys - y_b[None, :]
        joint = (dist > 6) & (np.mod(dist, 16) < 2)
        fond = np.where(joint[..., None], fond - 55, fond)
    if ombre:
        dist = np.clip(ys - y_b[None, :], 0, None)
        fond = fond * (1 - 0.45 * np.exp(-dist / 18.0))[..., None]
    img = np.where(est_sol[..., None], fond, img)
    img = np.clip(img + rng.normal(0, 2, img.shape), 0, 255).astype(np.uint8)
    deborde = masque_mode == "deborde" and avec_plinthe
    masque = est_sol | est_plinthe if deborde else est_sol.copy()
    labels = np.full((H, W), ADE20K_WALL, np.uint8)
    labels[masque] = ADE20K_FLOOR
    return img, masque, est_sol, labels


def _resume(r, masque, verite):
    perdu = int((verite & ~r.masque).sum())
    reste = int((r.masque & ~verite).sum())
    return perdu, reste, int((masque & ~verite).sum())


def _identique(r, masque):
    assert r.masque.dtype == masque.dtype
    assert np.array_equal(r.masque, masque)
    assert r.masque is not masque


def test_bright_to_dark():
    img, masque, verite, labels = _piece(mur=CLAIR, plinthe=BOIS_SOMBRE)
    r = sk.separer_plinthe(masque, img, HORIZON, labels)
    assert r.etat == sk.SKIRTING_CONFIDENT, (r.etat, r.raisons, [s.raisons for s in r.segments])
    perdu, reste, avant = _resume(r, masque, verite)
    assert reste < 0.3 * avant
    assert perdu < 0.002 * verite.sum()


def test_dark_to_bright():
    img, masque, verite, labels = _piece(mur=BLEU_SOMBRE, plinthe=BLANC)
    r = sk.separer_plinthe(masque, img, HORIZON, labels)
    assert r.etat == sk.SKIRTING_CONFIDENT, (r.etat, r.raisons, [s.raisons for s in r.segments])
    perdu, reste, avant = _resume(r, masque, verite)
    assert reste < 0.3 * avant
    assert perdu < 0.002 * verite.sum()


def test_low_contrast_white():
    """Mur beige → plinthe blanche, masque déjà au bas : rien ne bouge (cas du séjour)."""
    img, masque, _, labels = _piece(mur=BEIGE, plinthe=BLANC, masque_mode="correct")
    r = sk.separer_plinthe(masque, img, HORIZON, labels)
    assert r.etat == sk.SKIRTING_ALREADY_CORRECT, (r.etat, r.raisons)
    _identique(r, masque)


def test_already_correct_is_bit_identical():
    img, masque, _, labels = _piece(masque_mode="correct")
    r = sk.separer_plinthe(masque, img, HORIZON, labels)
    assert r.etat == sk.SKIRTING_ALREADY_CORRECT, (r.etat, r.raisons)
    _identique(r, masque)
    assert r.pixels_retires == 0


def test_implausible_height():
    img, masque, _, labels = _piece(r=0.12)
    r = sk.separer_plinthe(masque, img, HORIZON, labels)
    assert r.etat == sk.SKIRTING_IMPLAUSIBLE, (r.etat, r.raisons, r.ratio)
    _identique(r, masque)


def test_parquet_joint():
    """Pas de plinthe, joints nets parallèles au mur : jamais pris pour une plinthe."""
    img, masque, _, labels = _piece(avec_plinthe=False, joints=True)
    r = sk.separer_plinthe(masque, img, HORIZON, labels)
    assert r.etat != sk.SKIRTING_CONFIDENT, (r.etat, [s.composantes for s in r.segments])
    _identique(r, masque)


def test_shadow():
    """Pas de plinthe, ombre douce au pied du mur : pas un haut de plinthe."""
    img, masque, _, labels = _piece(avec_plinthe=False, ombre=True)
    r = sk.separer_plinthe(masque, img, HORIZON, labels)
    assert r.etat != sk.SKIRTING_CONFIDENT, (r.etat, [s.composantes for s in r.segments])
    _identique(r, masque)


def test_rug_interruption():
    """Un tapis / obstacle au-dessus du bord : ces colonnes ne sont jamais coupées."""
    img, masque, verite, labels = _piece()
    labels[:, 400:600] = np.where(labels[:, 400:600] == ADE20K_WALL, ADE20K_RUG,
                                  labels[:, 400:600])
    r = sk.separer_plinthe(masque, img, HORIZON, labels)
    assert np.array_equal(r.masque[:, 400:600], masque[:, 400:600])
    assert r.etat == sk.SKIRTING_CONFIDENT
    assert (masque & ~r.masque)[:, :400].any()


def test_door_interruption():
    """Une porte : le sol monte dans l'embrasure. Pas de coupe à travers la porte."""
    img, masque, verite, labels = _piece()
    porte = slice(450, 560)
    haut_porte = 300
    img[haut_porte:, porte] = np.asarray(CHENE, np.uint8)
    masque[haut_porte:, porte] = True
    labels[haut_porte:, porte] = ADE20K_FLOOR
    r = sk.separer_plinthe(masque, img, HORIZON, labels)
    assert np.array_equal(r.masque[:, porte], masque[:, porte])
    for s in r.segments:  # aucun support ne chevauche un bord de la porte
        assert s.x1 <= 450 or s.x0 >= 450, (s.x0, s.x1)
        assert s.x1 <= 560 or s.x0 >= 560, (s.x0, s.x1)


def test_neighbor_continuity():
    """Une plinthe sur 20 colonnes seulement : trop courte pour une décision."""
    img, masque, verite, labels = _piece(avec_plinthe=False)
    img2, masque2, _, labels2 = _piece()
    img[:, :20], masque[:, :20], labels[:, :20] = img2[:, :20], masque2[:, :20], labels2[:, :20]
    r = sk.separer_plinthe(masque, img, HORIZON, labels)
    assert np.array_equal(r.masque[:, :20], masque[:, :20])


def test_decision_margin():
    p = sk.PARAMETRES
    assert p.marge_decision_min == 0.25
    assert not sk.decision_marge(1.0, 0.9)  # gain minuscule : on garde le masque
    assert not sk.decision_marge(1.0, 0.76)
    assert sk.decision_marge(1.0, 0.70)
    assert not sk.decision_marge(0.0, 0.0)


def test_hard_safety_limit():
    img, masque, _, labels = _piece()
    p = replace(sk.PARAMETRES, retrait_max_fraction=1e-4)
    r = sk.separer_plinthe(masque, img, HORIZON, labels, p)
    # V2 : ambigu ; V3 : revue recommandée. Dans les deux cas RIEN n'est appliqué.
    assert r.etat in (sk.SKIRTING_AMBIGUOUS, sk.SKIRTING_REVIEW_RECOMMENDED) and r.failsafe
    assert any("hard_safety_limit" in x for x in r.raisons)
    p2 = replace(p, modele_bande=False)
    assert sk.separer_plinthe(masque, img, HORIZON, labels, p2).etat == sk.SKIRTING_AMBIGUOUS
    _identique(r, masque)


def test_fallback():
    img, masque, _, labels = _piece()
    casse = sk.separer_plinthe_sure(masque, img[:10], HORIZON, labels)
    assert casse.failsafe and casse.etat == sk.SKIRTING_AMBIGUOUS
    _identique(casse, masque)
    sans_horizon = sk.separer_plinthe_sure(masque, img, None, labels)
    assert sans_horizon.etat == sk.SKIRTING_NOT_PRESENT
    _identique(sans_horizon, masque)
    vide = np.zeros_like(masque)
    r = sk.separer_plinthe(vide, img, HORIZON, labels)
    assert r.etat == sk.SKIRTING_NOT_PRESENT and not r.masque.any()


def test_diagnostic_is_json_ready():
    import json

    img, masque, _, labels = _piece()
    r = sk.separer_plinthe(masque, img, HORIZON, labels)
    d = r.diagnostic(W, H)
    json.dumps(d)
    assert {"state", "margin", "floorRemovalRisk", "ratio", "heightPx", "reasons",
            "segments", "timingsMs"} <= d.keys()
    assert all(0 <= v <= 1 for s in d["segments"] for pt in s["trace"] for v in pt)

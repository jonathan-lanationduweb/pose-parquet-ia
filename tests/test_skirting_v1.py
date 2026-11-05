"""Séparation sol / plinthe par la géométrie, sur une pièce synthétique.

Mur clair, plinthe de bois sombre, sol de bois moyen veiné. Le bord
mur/sol est une droite oblique sous l'horizon ; la hauteur de la plinthe à
l'image suit la contrainte projective `y_b − y_t = (y_b − y_h) · r`. Le
masque de départ déborde sur la plinthe, comme le vrai segmenteur.
"""

import numpy as np

from app.services.skirting_v1 import separer_plinthe

H, W = 800, 1200
HORIZON = 0.40  # normalisé
R_VRAI = 0.05


def _piece(avec_plinthe: bool = True, r: float = R_VRAI):
    rng = np.random.default_rng(7)
    y_h = HORIZON * H
    xs = np.arange(W)
    y_b = 560 + 0.12 * xs  # vrai bord du sol (bas de plinthe), en oblique
    y_t = y_b - (y_b - y_h) * r  # haut de plinthe
    ys = np.arange(H)[:, None]
    img = np.empty((H, W, 3), np.float32)
    img[:] = (232, 226, 218)  # mur
    sol = ys >= y_b[None, :]
    plinthe = (ys >= y_t[None, :]) & ~sol
    veinage = rng.normal(0, 9, (H, W))[..., None]
    img[sol] = (150, 96, 58)
    img[sol] += veinage[sol]
    if avec_plinthe:
        img[plinthe] = (118, 74, 44)
    img = np.clip(img, 0, 255).astype(np.uint8)
    verite = sol
    masque = sol | plinthe if avec_plinthe else sol.copy()
    return img, masque, verite


def _premier_sol(m: np.ndarray) -> np.ndarray:
    return np.argmax(m, axis=0)


def test_la_plinthe_est_retiree_du_sol():
    img, masque, verite = _piece()
    r = separer_plinthe(masque, img, HORIZON)
    assert r.statut == "applied", r
    assert abs(r.ratio - R_VRAI) <= 0.0075, r.ratio
    ecart = np.abs(_premier_sol(r.masque) - _premier_sol(verite))
    assert np.median(ecart) <= 2, np.median(ecart)
    avant = (masque & ~verite).sum()
    apres = (r.masque & ~verite).sum()
    assert apres < 0.3 * avant  # la plinthe a quasiment disparu du sol


def test_seuls_des_pixels_de_sol_sont_retires():
    img, masque, _ = _piece()
    r = separer_plinthe(masque, img, HORIZON)
    assert not (r.masque & ~masque).any()


def test_sans_plinthe_aucune_coupe_franche():
    img, masque, verite = _piece(avec_plinthe=False)
    r = separer_plinthe(masque, img, HORIZON)
    perdus = (verite & ~r.masque).sum()
    assert r.statut != "applied" or perdus < 0.002 * verite.sum(), (r.statut, perdus)


def test_sans_bord_sous_l_horizon_rien_ne_se_passe():
    vide = np.zeros((H, W), bool)
    r = separer_plinthe(vide, np.zeros((H, W, 3), np.uint8), HORIZON)
    assert r.statut == "no_boundary" and not r.masque.any()

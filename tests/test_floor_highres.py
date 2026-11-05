"""Seconde passe haute résolution du bord du sol, avec un faux segmenteur.

Le faux segmenteur « voit » la vérité à la résolution de la tuile qu'on lui
donne, mais ne rend rien de plus fin que sa grille de masque (1/4 de
l'entrée), comme le vrai modèle. On vérifie qu'à l'échelle ×2 un pied fin
perdu par la passe globale réapparaît, et que rien ne change hors du bord.
"""

import cv2
import numpy as np

from app.services.floor_highres import ENTREE_MODELE, bande_de_bord, raffiner_bord

H, W = 1067, 1600


#: Le pied fin : 10 px de large, x = 793..803.
PIED = (slice(750, 880), slice(793, 803))


def _verite() -> np.ndarray:
    """Sol en bas de l'image, un pied de 10 px qui le coupe.

    10 px vaut 0,8 case de masque en passe globale (12,5 px) : perdu ; et
    1,25 case à ×2 (8 px) : retrouvé. Balayé de 9 à 15 px et sur deux
    alignements : la passe globale perd tout pied ≤ 11 px, ×2 les retrouve
    tous. Seul cas limite : un pied pile à cheval sur deux cases ×2, où le
    faux modèle rend exactement 0,5 (x = 795).
    """
    sol = np.zeros((H, W), bool)
    sol[700:, :] = True
    sol[620:900, 793:803] = False  # pied fin
    return sol


def _modele_grossier(sol_tuile: np.ndarray) -> np.ndarray:
    """Probabilité de sol vue à travers une grille de masque 4× plus petite."""
    h, w = sol_tuile.shape
    grille = cv2.resize(
        sol_tuile.astype(np.float32), (w // 4, h // 4), interpolation=cv2.INTER_AREA
    )
    return cv2.resize(grille, (w, h), interpolation=cv2.INTER_LINEAR)


def _global(verite: np.ndarray) -> np.ndarray:
    """Passe globale : la photo réduite à 512 px, grille 128 × 85."""
    petit = cv2.resize(verite.astype(np.float32), (512, 341), interpolation=cv2.INTER_AREA)
    p = _modele_grossier(petit)
    return cv2.resize(p, (W, H), interpolation=cv2.INTER_NEAREST) >= 0.5


def _raffiner(verite: np.ndarray, echelle: float):
    """La vraie fonction, avec un segmenteur qui lit la vérité de la tuile."""
    appels: list[tuple[int, int, int, int]] = []
    image = np.zeros((H, W, 3), np.uint8)
    rendu_global = _global(verite)
    # La vérité est écrite dans l'image elle-même : la tuile redimensionnée
    # vers ENTREE_MODELE la transporte, et le faux modèle la relit.
    image[..., 0] = verite.astype(np.uint8) * 255

    def sol_tuile(entree: np.ndarray) -> np.ndarray:
        assert entree.shape[:2] == ENTREE_MODELE
        appels.append(entree.shape)
        return _modele_grossier(entree[..., 0] >= 128)

    r = raffiner_bord(image, rendu_global, sol_tuile, echelle=echelle)
    return rendu_global, r, appels


def test_la_passe_globale_perd_le_pied_fin():
    rendu = _global(_verite())
    assert rendu[PIED].mean() > 0.5  # le pied est majoritairement vu comme du sol


def test_le_bord_x2_retrouve_le_pied_fin():
    verite = _verite()
    rendu_global, r, appels = _raffiner(verite, 2.0)
    assert appels, "aucune tuile traitée"
    pied = r.masque[PIED]
    assert pied.mean() < rendu_global[PIED].mean()
    assert pied.mean() < 0.5


def test_rien_ne_change_hors_de_la_bande():
    verite = _verite()
    rendu_global, r, _ = _raffiner(verite, 2.0)
    hors = ~r.bande
    assert np.array_equal(r.masque[hors], rendu_global[hors])


def test_sans_bord_aucune_inference():
    vide = np.zeros((H, W), bool)
    r = raffiner_bord(np.zeros((H, W, 3), np.uint8), vide, lambda e: np.zeros(e.shape[:2]))
    assert r.tuiles == 0 and np.array_equal(r.masque, vide)


def test_la_bande_entoure_le_bord_des_deux_cotes():
    m = np.zeros((100, 100), bool)
    m[50:, :] = True
    b = bande_de_bord(m, 5)
    assert b[45:55, 50].all() and not b[30, 50] and not b[80, 50]

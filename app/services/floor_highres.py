"""Seconde passe à haute résolution sur le bord du sol.

Le modèle de segmentation voit la photo réduite à 512 × 352 px et rend ses
masques sur une grille quatre fois plus petite (128 × 88). Pour une photo de
1 600 px, une case de masque couvre 12,5 px : rien de plus fin n'existe dans
sa sortie. Un pied de chaise de 9 px ou un tuyau de 10 px tombe sous la
moitié de la grille et disparaît avant tout post-traitement (mesuré le
3 novembre 2026 sur `room-petite-piece.jpg`).

Ici, le même modèle est relancé sur des tuiles de la photo prises autour du
bord du sol, à une échelle plus fine : la case tombe à 4 ou 8 px. Les tuiles
se recouvrent et sont fondues par une fenêtre triangulaire ; seule la bande
du bord change, le reste du masque global est gardé tel quel.

Le modèle est injecté (`sol_tuile`) : ce module ne sait rien de OneFormer ni
d'OpenVINO, et les tests le font tourner avec un faux segmenteur.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

import cv2
import numpy as np

#: Taille d'entrée du modèle (hauteur, largeur), celle du profil paysage.
ENTREE_MODELE = (352, 512)


@dataclass
class RaffinementBord:
    """Le masque raffiné et ce qu'il a coûté."""

    masque: np.ndarray
    bande: np.ndarray
    tuiles: int
    echelle: float
    ms: float
    changes: int
    details: dict[str, float] = field(default_factory=dict)


def bande_de_bord(masque: np.ndarray, rayon: int) -> np.ndarray:
    """Pixels à moins de `rayon` px du bord du sol, d'un côté ou de l'autre."""
    noyau = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * rayon + 1, 2 * rayon + 1))
    m = masque.astype(np.uint8)
    dedans = np.asarray(cv2.erode(m, noyau), dtype=bool)
    autour: np.ndarray = np.asarray(cv2.dilate(m, noyau), dtype=bool)
    bande: np.ndarray = np.logical_and(autour, np.logical_not(dedans))
    return bande


def _positions(debut: int, fin: int, taille: int, limite: int, pas: int) -> list[int]:
    """Départs de tuiles couvrant [debut, fin) sans sortir de [0, limite)."""
    if limite <= taille:
        return [0]
    premier = max(0, min(debut, limite - taille))
    dernier = max(0, min(fin - taille, limite - taille))
    pos = list(range(premier, dernier + 1, pas))
    if not pos or pos[-1] < dernier:
        pos.append(dernier)
    return pos


def _fenetre(h: int, w: int) -> np.ndarray:
    """Poids triangulaire : le centre d'une tuile compte, ses bords peu."""
    wy = 1.0 - np.abs(np.linspace(-1, 1, h)) * 0.9
    wx = 1.0 - np.abs(np.linspace(-1, 1, w)) * 0.9
    return (wy[:, None] * wx[None, :]).astype(np.float32)


def raffiner_bord(
    image_rgb: np.ndarray,
    masque_global: np.ndarray,
    sol_tuile: Callable[[np.ndarray], np.ndarray],
    *,
    echelle: float = 1.0,
    rayon_bande: int = 26,
    recouvrement: float = 0.25,
    zone: str = "sol",
) -> RaffinementBord:
    """Raffine le masque du sol dans la bande de son bord.

    :param sol_tuile: rend, pour une image de taille ``ENTREE_MODELE``, la
        probabilité (ou le vote 0/1) que chaque pixel soit du sol visible.
    :param echelle: pixels de la photo par pixel d'entrée du modèle dans les
        tuiles. 1 → une case de masque = 4 px ; 2 → 8 px.
    :param rayon_bande: largeur de la bande traitée de part et d'autre du bord
        global — deux cases de la passe globale suffisent à couvrir son erreur.
    :param zone: ``"bord"`` ne relit que cette bande ; ``"sol"`` relit tout le
        sol global plus la bande. Un pied fin que la passe globale a perdu se
        trouve À L'INTÉRIEUR du sol global, loin de son bord : seul ``"sol"``
        peut le retrouver. À l'échelle ×2, tout le sol tient en 2 à 4 tuiles.
    """
    t0 = time.perf_counter()
    h, w = masque_global.shape
    bande = bande_de_bord(masque_global, rayon_bande)
    if zone == "sol":
        bande = bande | masque_global.astype(bool)
    th = int(round(ENTREE_MODELE[0] * echelle))
    tw = int(round(ENTREE_MODELE[1] * echelle))
    if not bande.any():
        return RaffinementBord(masque_global.copy(), bande, 0, echelle, 0.0, 0)
    ys, xs = np.nonzero(bande)
    pas_y = max(1, int(th * (1 - recouvrement)))
    pas_x = max(1, int(tw * (1 - recouvrement)))
    somme = np.zeros((h, w), np.float32)
    poids = np.zeros((h, w), np.float32)
    fen = _fenetre(min(th, h), min(tw, w))
    tuiles = 0
    for y0 in _positions(int(ys.min()), int(ys.max()) + 1, th, h, pas_y):
        for x0 in _positions(int(xs.min()), int(xs.max()) + 1, tw, w, pas_x):
            y1, x1 = min(h, y0 + th), min(w, x0 + tw)
            if not bande[y0:y1, x0:x1].any():
                continue
            tuile = image_rgb[y0:y1, x0:x1]
            entree = cv2.resize(
                tuile, (ENTREE_MODELE[1], ENTREE_MODELE[0]), interpolation=cv2.INTER_AREA
            )
            proba = np.asarray(sol_tuile(entree), dtype=np.float32)
            p = np.asarray(
                cv2.resize(proba, (x1 - x0, y1 - y0), interpolation=cv2.INTER_LINEAR),
                dtype=np.float32,
            )
            f = fen[: y1 - y0, : x1 - x0]
            somme[y0:y1, x0:x1] += p * f
            poids[y0:y1, x0:x1] += f
            tuiles += 1
    couvert = poids > 0
    fin = masque_global.copy()
    relue = bande & couvert
    fin[relue] = (somme[relue] / poids[relue]) >= 0.5
    return RaffinementBord(
        fin,
        bande,
        tuiles,
        echelle,
        round((time.perf_counter() - t0) * 1000, 1),
        int((fin != masque_global).sum()),
    )

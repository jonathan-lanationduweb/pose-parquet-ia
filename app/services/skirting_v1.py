"""V1 FIGÉE de la séparation sol / plinthe — référence de comparaison seulement.

Le pipeline utilise `app.services.skirting` (V2). Ce module reste pour la
revue V1/V2 (`scripts/review_skirting_separation_v2.py`) et ses tests.

Séparer le sol de la plinthe par la géométrie de la caméra.

Le segmenteur classe souvent la plinthe en bois comme du sol : le masque
monte jusqu'au HAUT de la plinthe, et le parquet est peint dessus. Ce n'est pas
une question de résolution (voir docs/highres-boundary-v1.md) ; c'est une
question de sens, que la géométrie tranche.

## La contrainte

Caméra sténopé sans roulis, horizon à la ligne `y_h`, caméra à la hauteur
`H`. Un objet vertical de hauteur `h`, posé sur le sol à la ligne `y_b`,
apparaît avec une hauteur de `(y_b − y_h) · h / H` pixels. La plinthe a son
haut en `y_t` (le bord actuel du masque) et son bas en `y_b` (le vrai bord du
sol) :

    y_b − y_t = (y_b − y_h) · r      avec   r = h / H
    ⇒  y_b = (y_t − r · y_h) / (1 − r)

Une pièce n'a qu'UNE hauteur de plinthe : un seul `r` vaut pour tous les murs,
et il se lit dans la photo sans connaître `H`. On essaie une gamme de `r`, on
mesure pour chacun la force du contour horizontal de la photo le long de la
courbe `y_b(x)` prédite, et on garde le `r` qui donne un pic net. Le vrai bas
de plinthe est une arête franche (changement de matière, ombre de joint) ;
une courbe prédite au mauvais `r` tombe dans le veinage du parquet ou le
corps de la plinthe.

## Prudence

* rien n'est coupé sans pic net : pas de plinthe détectée, masque inchangé ;
* la coupe se fait colonne par colonne, seulement là où l'arête prédite est
  réellement présente (un meuble posé contre le mur n'a pas de plinthe), et
  par plages d'au moins `PLAGE_MIN` colonnes : pas de dents isolées ;
* seuls des pixels de sol deviennent « non sol » ; aucun n'est ajouté ;
* hypothèses écrites dans le résultat : sans roulis, horizon de la scène.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from app.services.floor_segmentation import ADE20K_WALL

#: Hauteur de plinthe / hauteur de caméra essayées. 3,5 cm à 1,8 m ≈ 0,02 ;
#: 15 cm à 1,2 m ≈ 0,125. En dessous de 0,02, le haut et le bas cherchés
#: tombent sur la même arête épaisse (mesuré : faux pic à 0,015).
RATIOS = np.round(np.arange(0.02, 0.13, 0.0025), 4)
#: Pic exigé : le meilleur `r` doit dépasser la médiane des scores d'au moins
#: ce facteur. Mesuré sur le petit bureau : 1,10 à 1,16 selon les variantes,
#: stable sur r = 0,040 ; 1,06 laisse une marge sans accepter un plateau.
PIC_MIN = 1.06
#: Où chercher le haut de plinthe autour du bord du masque (px).
RECHERCHE_HAUT = range(-14, 7)
#: Une colonne n'est coupée que si son score lissé atteint cette fraction de
#: la médiane des colonnes : un meuble contre le mur (pas de plinthe) tombe
#: nettement en dessous. Un centile fixe excluait toujours la même part des
#: colonnes, même quand la plinthe court tout du long.
#: Balayé le 3 novembre 2026 sur le petit bureau : de 0,4 à 0,8, l'IoU reste
#: à 0,942–0,943 ; plus bas on retire plus de plinthe, mais aussi du vrai sol
#: là où le masque s'arrêtait déjà au bon endroit. 0,8 : sol en trop −24 %,
#: sol manqué +225 px seulement.
FRACTION_COLONNE = 0.8
#: Exiger en plus que l'arête du bas domine le corps de la plinthe : écarté,
#: il refusait des plinthes à l'ombre sans éviter aucune erreur.
EXIGER_CORPS = False
#: Colonnes sur lesquelles le score est lissé avant la décision.
LISSAGE = 15
#: Hypothèse concurrente « le masque s'arrête déjà au bas de la plinthe » :
#: la colonne n'est pas coupée si cette lecture, au même `r`, vaut au moins
#: cette part de la meilleure lecture « débord » (voir `separer_plinthe`).
DEJA_AU_BAS = 0.7
#: Tolérance (px) autour du bord du masque pour l'hypothèse « déjà au bas ».
TOLERANCE_BAS = range(-3, 4)
#: Une coupe isolée sur moins de colonnes n'est pas une plinthe.
PLAGE_MIN = 20
#: Le bord doit être sous l'horizon d'au moins ce nombre de pixels.
MARGE_HORIZON = 8


@dataclass
class SeparationPlinthe:
    """Le masque sans plinthe, et la lecture qui l'a produit."""

    masque: np.ndarray
    statut: str  # applied | no_skirting | no_boundary
    ratio: float | None = None
    colonnes: int = 0
    pixels_retires: int = 0
    scores: dict[str, float] = field(default_factory=dict)


def bord_superieur(masque: np.ndarray) -> np.ndarray:
    """Pour chaque colonne, la première ligne de sol en partant du haut (-1 sinon)."""
    a_sol = masque.any(axis=0)
    premier = np.argmax(masque, axis=0)
    return np.where(a_sol, premier, -1)


def force_horizontale(image_rgb: np.ndarray) -> np.ndarray:
    """Intensité du contour horizontal (dérivée verticale), toutes couleurs."""
    f = cv2.GaussianBlur(image_rgb.astype(np.float32), (0, 0), 1.0)
    gy = cv2.Sobel(f, cv2.CV_32F, 0, 1, ksize=3)
    force: np.ndarray = np.sqrt((gy * gy).sum(axis=2))
    return force


def plages_contigues(xs: np.ndarray, ok: np.ndarray, longueur_min: int) -> np.ndarray:
    """Garde les `ok` qui forment des plages d'au moins `longueur_min` colonnes voisines."""
    garde = np.zeros(len(xs), dtype=bool)
    debut = 0
    for i in range(1, len(xs) + 1):
        rupture = i == len(xs) or not ok[i] or not ok[i - 1] or xs[i] != xs[i - 1] + 1
        if rupture:
            if ok[i - 1] and i - debut >= longueur_min:
                garde[debut:i] = True
            debut = i
    return garde


def _bas_predit(y_t: np.ndarray, y_h: float, r: float) -> np.ndarray:
    resultat: np.ndarray = (y_t - r * y_h) / (1.0 - r)
    return resultat


def _echantillon(force: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Force maximale à ±1 ligne autour de chaque point (tolère l'arrondi)."""
    h = force.shape[0]
    yi = np.rint(ys).astype(int)
    vals = [force[np.clip(yi + d, 0, h - 1), xs] for d in (-1, 0, 1)]
    resultat: np.ndarray = np.max(vals, axis=0)
    return resultat


def arete_haute(image_rgb: np.ndarray) -> np.ndarray:
    """Arête « s'assombrit vers le bas » : du mur clair au bois de la plinthe."""
    gris = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    lum = cv2.GaussianBlur(gris, (0, 0), 1.0)
    arete: np.ndarray = np.maximum(0.0, -cv2.Sobel(lum, cv2.CV_32F, 0, 1, ksize=3))
    return arete


def separer_plinthe(
    masque: np.ndarray, image_rgb: np.ndarray, horizon: float,
    labels: np.ndarray | None = None,
) -> SeparationPlinthe:
    """Retire la plinthe du masque de sol.

    Le bord du masque ne suit pas exactement le haut de la plinthe : il
    s'arrête quelque part sur sa hauteur (mesuré le 3 novembre 2026 sur le
    petit bureau : de 2 à 21 px au-dessus du vrai bord du sol). On cherche donc
    ENSEMBLE, colonne par colonne, le haut de plinthe `y_t` près du bord du
    masque et le bas `y_b` qui s'en déduit par la contrainte, avec un `r`
    unique pour toute la pièce ; le score d'un `r` est la moyenne, sur les
    colonnes, de la moyenne géométrique des deux arêtes.

    :param horizon: ligne d'horizon NORMALISÉE (0 = haut de l'image).
    :param labels: classes ADE20K du segmenteur, à la taille du masque. Quand
        elles sont fournies, seules les colonnes où un MUR surmonte le bord du
        sol sont traitées : le bord d'un tapis, d'un meuble ou d'une marche
        n'est pas une jonction mur / sol (mesuré : sans ce filtre, la coupe
        suivait le bord d'un tapis rond).
    """
    h, w = masque.shape
    y_h = horizon * h
    y_m_toutes = bord_superieur(masque)
    candidates = (y_m_toutes > y_h + MARGE_HORIZON) & (y_m_toutes > 0)
    if labels is not None:
        # Le mur se lit au-dessus de toute plinthe plausible : 15 % de la
        # distance à l'horizon (r ≤ 0,13), plus une marge.
        cols = np.arange(w)
        au_dessus = np.clip(y_m_toutes - (0.15 * (y_m_toutes - y_h) + 4).astype(int), 0, h - 1)
        candidates &= labels[au_dessus, cols] == ADE20K_WALL
    xs = np.nonzero(candidates)[0]
    if xs.size < PLAGE_MIN:
        return SeparationPlinthe(masque.copy(), "no_boundary")
    y_m = y_m_toutes[xs].astype(np.float64)
    bas = force_horizontale(image_rgb)
    haut = arete_haute(image_rgb)

    def lecture(r: float) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Meilleur (score, y_t, y_b, force du bas) par colonne pour ce `r`."""
        meilleur = np.full(xs.size, -1.0)
        yt_m = np.zeros(xs.size)
        yb_m = np.zeros(xs.size)
        fb_m = np.zeros(xs.size)
        for c in RECHERCHE_HAUT:
            yt = y_m + c
            yb = _bas_predit(yt, y_h, r)
            valide = (yb - yt >= 4) & (yb < h - 2) & (yt >= 0)
            fh = _echantillon(haut, xs, np.clip(yt, 0, h - 1))
            fb = _echantillon(bas, xs, np.clip(yb, 0, h - 1))
            # Moyenne GÉOMÉTRIQUE : les deux arêtes sont exigées. Avec une
            # somme, l'arête mur → plinthe (de loin la plus forte) pouvait
            # servir de « bas » à un « haut » posé sur le mur uni au-dessus.
            score = np.where(valide, np.sqrt(fh * fb), -1.0)
            mieux = score > meilleur
            meilleur[mieux] = score[mieux]
            yt_m[mieux] = yt[mieux]
            yb_m[mieux] = yb[mieux]
            fb_m[mieux] = fb[mieux]
        return meilleur, yt_m, yb_m, fb_m

    scores = {float(r): float(np.mean(lecture(float(r))[0])) for r in RATIOS}
    valeurs = np.array(list(scores.values()))
    r_best = max(scores, key=lambda k: scores[k])
    pic = scores[r_best] / max(1e-6, float(np.median(valeurs)))
    resume = {"pic": round(pic, 3), "score": round(scores[r_best], 1),
              "mediane": round(float(np.median(valeurs)), 1)}
    if pic < PIC_MIN or r_best in (float(RATIOS[0]), float(RATIOS[-1])):
        return SeparationPlinthe(masque.copy(), "no_skirting", r_best, scores=resume)

    score, y_t, y_b, f_bas = lecture(r_best)
    # Colonne par colonne : les deux arêtes doivent être franches (un meuble
    # contre le mur n'a pas de plinthe), et le bas plus marqué que le corps.
    corps = _echantillon(bas, xs, (y_t + y_b) / 2)
    # Une plinthe est continue : la décision se prend sur le score lissé le
    # long du mur, pas pixel par pixel (le veinage du sol la faisait clignoter).
    lisse = np.convolve(score, np.ones(LISSAGE) / LISSAGE, mode="same")
    # Hypothèse concurrente : le masque s'arrête DÉJÀ au bas de la plinthe
    # (mesuré sur l'entrée cadrée). Alors, au même `r`, le haut de plinthe
    # est au-dessus du bord du masque, et les deux arêtes y sont franches ;
    # la recherche « débord » prenait au contraire ce bord pour le haut et
    # descendait le bas dans le veinage du sol, rongeant du vrai sol.
    au_bas = np.zeros(xs.size)
    for c in TOLERANCE_BAS:
        yb0 = y_m + c
        yt0 = yb0 - r_best * (yb0 - y_h)
        s0 = np.sqrt(_echantillon(haut, xs, np.clip(yt0, 0, h - 1))
                     * _echantillon(bas, xs, np.clip(yb0, 0, h - 1)))
        au_bas = np.maximum(au_bas, s0)
    lisse_bas = np.convolve(au_bas, np.ones(LISSAGE) / LISSAGE, mode="same")
    deborde = lisse_bas < DEJA_AU_BAS * lisse
    ok = (lisse >= FRACTION_COLONNE * np.median(lisse)) & (y_b > y_m) & deborde
    if EXIGER_CORPS:
        ok &= f_bas > corps
    garde = plages_contigues(xs, ok, PLAGE_MIN)
    if not garde.any():
        # Une hauteur de pièce lisible, mais aucune colonne où couper sans risque.
        return SeparationPlinthe(masque.copy(), "no_skirting", r_best, scores=resume)
    fin = masque.copy()
    retires = 0
    for x, ym, yb in zip(xs[garde], y_m[garde], y_b[garde], strict=True):
        a, b = int(ym), int(np.ceil(yb))
        retires += int(fin[a:b, x].sum())
        fin[a:b, x] = False
    return SeparationPlinthe(fin, "applied", r_best, int(garde.sum()), retires, resume)

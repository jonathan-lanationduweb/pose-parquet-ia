"""Séparation sol / plinthe — V2 : conservatrice, bidirectionnelle, sûre.

Le segmenteur classe parfois la plinthe comme du sol : le masque monte sur
la plinthe et le parquet est peint dessus. Cette étape retire la plinthe du
masque **uniquement quand la preuve est forte**. Dans le doute, elle rend le
masque d'entrée à l'identique (bit pour bit).

Elle appartient à l'ANALYSE PHOTO : elle ne dépend d'aucun produit et un
changement de parquet ne la relance jamais. Pas de modèle ici : traitement
d'image et géométrie seulement.

## Géométrie (inchangée depuis la V1)

Caméra sans roulis, horizon `y_h`. Une plinthe de hauteur `h`, caméra à
hauteur `H`, posée au sol à la ligne `y_b`, a une hauteur à l'image de

    y_b − y_t = r · (y_b − y_h)        r = h / H, un seul `r` par pièce.

La hauteur en pixels suit donc la perspective ; elle n'est jamais fixée.

## Ce qui change en V2 (cause de la V1 : le signe du contraste)

La V1 cherchait le haut de plinthe comme une arête « s'assombrit vers le
bas ». Une plinthe BLANCHE sous un mur beige fait l'inverse : son haut était
invisible, la lecture « le masque est déjà bon » échouait, et la coupe
descendait dans le parquet. En V2 :

1. **Arête bidirectionnelle** : norme du gradient vertical dans Lab
   (luminance ET chroma). Le signe n'est gardé que pour le diagnostic.
2. **Une paire d'arêtes** `(y_t, y_b)` liée par la contrainte, cherchée
   AUTOUR du bord du masque, sans supposer où il tombe (haut, milieu ou bas
   de la plinthe).
3. **Hypothèses concurrentes par colonne**, au même `r` :
   * H0 / H2 — le bord du masque EST le bas de la plinthe (masque correct) ;
   * H1 — le masque a débordé : haut de plinthe au-dessus ou au niveau du
     bord, bas de plinthe plus bas → couper `[y_m, y_b)` ;
   * « dans le sol » — la meilleure paire est entièrement sous le bord : ce
     sont des joints ou du veinage, jamais une plinthe ;
   * H3 — aucune ne domine : on ne touche à rien.
4. **Segments** : les colonnes sont groupées en supports continus (coupés aux
   portes, meubles, angles, tapis). La décision se prend par segment, avec un
   score combiné documenté et une marge de décision minimale.
5. **Garde-fous** : hauteur implausible → rien ; risque de retrait de sol
   élevé → rien ; surface retirée au-delà d'une limite dure → rien.

Tous les paramètres sont dans `ParametresPlinthe`, ci-dessous, et nulle part
ailleurs.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any

import cv2
import numpy as np

from app.services.floor_segmentation import ADE20K_FLOOR, ADE20K_WALL

SKIRTING_CONFIDENT = "SKIRTING_CONFIDENT"
SKIRTING_AMBIGUOUS = "SKIRTING_AMBIGUOUS"
SKIRTING_IMPLAUSIBLE = "SKIRTING_IMPLAUSIBLE"
SKIRTING_NOT_PRESENT = "SKIRTING_NOT_PRESENT"
SKIRTING_ALREADY_CORRECT = "SKIRTING_ALREADY_CORRECT"
#: V3 : une bande plausible, mais pas assez de preuve. N'APPLIQUE RIEN ; sert
#: seulement à proposer le candidat en revue (compare.html).
SKIRTING_REVIEW_RECOMMENDED = "SKIRTING_REVIEW_RECOMMENDED"


def _ratios() -> tuple[float, ...]:
    return tuple(float(v) for v in np.round(np.arange(0.02, 0.1301, 0.0025), 4))


@dataclass(frozen=True)
class ParametresPlinthe:
    """TOUS les réglages de la séparation (mesurés le 4 novembre 2026)."""

    #: `r = h / H` essayés : 2 cm à 1,8 m … 15 cm à 1,15 m.
    ratios: tuple[float, ...] = field(default_factory=_ratios)
    #: Plage où l'on accepte d'AGIR. Au-delà, la hauteur est jugée douteuse et
    #: la scène est `SKIRTING_IMPLAUSIBLE` (on ne force jamais une hauteur).
    #: 0,09 ≈ 13,5 cm de plinthe vue d'1,5 m : déjà une plinthe haute.
    ratio_plausible: tuple[float, float] = (0.025, 0.09)
    #: Pic exigé du meilleur `r` (meilleur / médiane des scores).
    pic_min: float = 1.08
    #: Le bord du sol doit être sous l'horizon d'au moins ce nombre de pixels.
    marge_horizon: int = 8
    #: Hauteur de plinthe minimale à l'image (px) : en dessous, haut et bas
    #: se confondent dans la même arête.
    hauteur_min_px: float = 4.0
    #: |y_b − y_m| ≤ tolérance : le bas de plinthe EST le bord du masque (H0).
    tolerance_bord_px: int = 3
    #: Le bas cherché peut être au-dessus du bord du masque de tant de px
    #: (masque un peu court) : lu, jamais corrigé (on n'ajoute pas de sol).
    recherche_dessus_px: int = 8

    # --- arêtes ---
    #: Poids de la chroma (a*, b*) face à L* dans la norme du gradient :
    #: 1 = ΔE76. Une plinthe blanche sous un mur beige se lit surtout en chroma.
    poids_chroma: float = 1.0
    #: Netteté = gradient à σ=1 / gradient à σ=3. Bord franc ≈ 2,5 ; ombre
    #: douce ≈ 1,2. Sous `nettete_floue`, l'arête est diffuse.
    nettete_floue: float = 1.5

    # --- segments ---
    #: Saut de bord entre colonnes voisines qui coupe un support (porte, meuble).
    saut_max_px: float = 4.0
    #: Écart à la droite au-delà duquel un segment est scindé (angle de mur).
    residu_angle_px: float = 3.0
    #: Longueur minimale d'un segment pour être jugé.
    segment_min_colonnes: int = 30
    #: Longueur minimale d'un segment pour AGIR. Mesuré : un segment de 30
    #: colonnes collé à un chambranle (bureau vide) passait tous les tests
    #: alors que son voisin, sur le même mur, était ambigu. Une plinthe se
    #: prouve sur une longueur de mur, pas sur un bout.
    application_min_colonnes: int = 60

    # --- score combiné d'un segment (somme des poids positifs = 1) ---
    poids: dict[str, float] = field(default_factory=lambda: {
        "GEOMETRY": 0.20,               # la paire H1 est la meilleure lecture de la colonne
        "EDGE_MAGNITUDE": 0.15,         # les deux arêtes dominent celles du sol voisin
        "LAB_DIFFERENCE": 0.15,         # la bande coupée diffère du sol sous elle
        "HORIZONTAL_CONTINUITY": 0.15,  # le bas de plinthe suit une droite
        "WALL_ABOVE": 0.10,             # un mur au-dessus du haut de plinthe
        "FLOOR_BELOW": 0.05,            # du sol sous le bas de plinthe
        "NEIGHBOR_SUPPORT": 0.20,       # part des colonnes où H1 gagne nettement
        "TEXTURE_REJECTION": -0.25,     # le bas ressemble à un joint de parquet
        "SHADOW_REJECTION": -0.25,      # arête diffuse et achromatique : une ombre
    })
    #: Confiance combinée minimale d'un segment pour agir.
    confiance_min: float = 0.60
    #: `minimumDecisionMargin` : médiane de (S_H1 − S_H0) / S_H1 sur le
    #: segment. 0,25 : la lecture « débord » doit être ≥ 1,33 × plus forte
    #: que « déjà correct ». Un gain minuscule ne déplace jamais le contour.
    marge_decision_min: float = 0.25
    #: Part des colonnes d'un segment où H1 doit gagner avec cette marge.
    soutien_min: float = 0.60
    #: Une colonne où S_H0 ≥ cette part de S_H1 est « déjà correcte ».
    deja_correct: float = 0.85

    # --- sûreté ---
    #: `floorRemovalRisk` maximal pour appliquer.
    risque_max: float = 0.45
    #: Limite DURE : part du sol que la séparation peut retirer. Garde-fou,
    #: pas preuve : une plinthe sur trois murs fait rarement plus de 2–3 % du
    #: sol photographié.
    retrait_max_fraction: float = 0.03

    # --- V3 : modèle « bande » (preuve STRUCTURELLE, jamais un seuil abaissé) ---
    #: Active la V3. Faux = V2 exacte (gardée pour la comparaison).
    modele_bande: bool = True
    #: Une arête de la bande est « présente » si elle vaut au moins ce
    #: multiple du gradient moyen À L'INTÉRIEUR de la bande candidate.
    bande_arete_ratio: float = 1.5
    #: Diagnostic seulement : une ligne du sol sous le bas candidat compte comme
    #: joint si elle atteint cette part de l'arête du bas (colonne par colonne).
    #: Mesuré : trop bruité pour décider (l'arête du bas d'une plinthe bois sur
    #: parquet bois est faible) ; la décision lit le profil ALIGNÉ.
    joint_ratio: float = 0.6
    #: Profil aligné (voir `profil_aligne`) : un pic est « net » s'il dépasse
    #: d'au moins ce facteur le maximum du profil à ±0,2–0,4 hauteur de lui.
    pic_net_min: float = 1.25
    #: Le bas de plinthe doit dépasser l'intérieur de la bande de ce facteur.
    bas_sur_interieur_min: float = 1.5
    #: Rejet renforcé des joints : une ligne ALIGNÉE plus bas dans le sol
    #: (u ∈ [1,3 ; 3]) au moins aussi forte que le bas candidat signe des lames
    #: parallèles au mur. Même un segment V2 confiant tombe alors.
    ligne_dessous_max: float = 1.0
    #: Sauvetage bois / bois : un segment que la V2 refusait SEULEMENT pour
    #: confiance faible ou ressemblance de joint peut être coupé si TOUS ces
    #: indices convergent (les autres garde-fous V2 restent exigés tels quels).
    sauvetage_geometrie_min: float = 0.80
    sauvetage_double_arete_min: float = 0.60
    sauvetage_attache_mur_min: float = 0.60
    sauvetage_continuite_min: float = 0.70
    #: … et au moins un indice indépendant de matière (texture, orientation,
    #: homogénéité intérieure) au-dessus de ce niveau.
    sauvetage_indice_min: float = 0.50
    #: Confiance V3 de la bande (somme des poids positifs = 1), même seuil
    #: `confiance_min` que la V2.
    poids_bande: dict[str, float] = field(default_factory=lambda: {
        "GEOMETRY": 0.20,
        "DUAL_EDGE": 0.20,
        "WALL_ATTACHMENT": 0.15,
        "HORIZONTAL_CONTINUITY": 0.15,
        "NEIGHBOR_SUPPORT": 0.15,
        "BEST_MATERIAL_CUE": 0.15,  # max(texture, orientation, homogénéité)
        "ALIGNED_JOINT": -0.30,     # ligne alignée plus bas, relative au bas candidat
    })
    #: Revue recommandée (rien n'est appliqué) : bande plausible mais preuve
    #: insuffisante.
    revue_min: float = 0.50


PARAMETRES = ParametresPlinthe()


@dataclass
class SegmentPlinthe:
    """Un support continu (une portion de mur) et sa décision."""

    x0: int
    x1: int  # exclu
    etat: str
    confiance: float
    marge: float
    composantes: dict[str, float]
    raisons: list[str]
    hauteur_px: float  # hauteur médiane de plinthe candidate
    pixels: int = 0  # retirés si appliqué
    trace: list[list[float]] = field(default_factory=list)  # [x, y_m, y_t, y_b] échantillonné
    #: V3 : indices de bande (DUAL_EDGE, WALL_ATTACHMENT, TEXTURE_DIFFERENCE,
    #: GRADIENT_ORIENTATION, INTERIOR_CONSISTENCY, JOINT_REPETITION, BAND_CONFIDENCE).
    bande: dict[str, float] = field(default_factory=dict)


@dataclass
class SeparationPlinthe:
    """Résultat : le masque (identique si rien n'est sûr) et le diagnostic."""

    masque: np.ndarray
    etat: str
    ratio: float | None = None
    pic: float | None = None
    marge: float | None = None
    risque: float | None = None
    pixels_retires: int = 0
    colonnes: int = 0
    failsafe: bool = False
    raisons: list[str] = field(default_factory=list)
    segments: list[SegmentPlinthe] = field(default_factory=list)
    temps_ms: dict[str, float] = field(default_factory=dict)
    signe: dict[str, float] = field(default_factory=dict)
    #: Masque CANDIDAT (segments confiants + revue recommandée), pour la revue
    #: humaine seulement. Jamais appliqué par le pipeline.
    candidat: np.ndarray | None = None

    @property
    def applique(self) -> bool:
        return self.etat == SKIRTING_CONFIDENT

    def diagnostic(self, largeur: int, hauteur: int) -> dict[str, Any]:
        """Ce que lit le Diagnostic DEV (traces en coordonnées normalisées)."""
        segs = []
        for s in self.segments:
            d = asdict(s)
            d["trace"] = [[round(x / largeur, 4), round(ym / hauteur, 4), round(yt / hauteur, 4),
                           round(yb / hauteur, 4)] for x, ym, yt, yb in s.trace]
            segs.append(d)
        hauteur_px = (float(np.median([s.hauteur_px for s in self.segments]))
                      if self.segments else None)
        return {
            "state": self.etat, "applied": self.applique, "ratio": self.ratio, "peak": self.pic,
            "margin": self.marge, "floorRemovalRisk": self.risque, "heightPx": hauteur_px,
            "removedPixels": self.pixels_retires, "columns": self.colonnes,
            "failsafe": self.failsafe, "reasons": self.raisons, "edgeSign": self.signe,
            "timingsMs": self.temps_ms, "segments": segs,
            "reviewCandidate": self.candidat is not None and not self.applique,
            "candidateValidation": "automatic-unvalidated",
        }


# --------------------------------------------------------------------------- arêtes


def _lab(image_rgb: np.ndarray) -> np.ndarray:
    f = image_rgb.astype(np.float32) / 255.0
    lab: np.ndarray = cv2.cvtColor(f, cv2.COLOR_RGB2Lab)
    return lab


def gradient_vertical(lab: np.ndarray, sigma: float, poids_chroma: float
                      ) -> tuple[np.ndarray, np.ndarray]:
    """Norme du gradient vertical en ΔE par pixel, et dérivée signée de L*."""
    flou = cv2.GaussianBlur(lab, (0, 0), sigma)
    g = cv2.Sobel(flou, cv2.CV_32F, 0, 1, ksize=3) / 4.0
    norme: np.ndarray = np.sqrt(g[..., 0] ** 2 + poids_chroma * (g[..., 1] ** 2 + g[..., 2] ** 2))
    signe_l: np.ndarray = g[..., 0]
    return norme, signe_l


def _echantillon(carte: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Maximum à ±1 ligne (tolère l'arrondi)."""
    h = carte.shape[0]
    yi = np.rint(ys).astype(int)
    vals = [carte[np.clip(yi + d, 0, h - 1), xs] for d in (-1, 0, 1)]
    resultat: np.ndarray = np.max(vals, axis=0)
    return resultat


def _moyenne_bande(cumul: np.ndarray, xs: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Moyenne par colonne entre les lignes [a, b), via une somme cumulée (H+1, W, C)."""
    h = cumul.shape[0] - 1
    ai = np.clip(np.rint(a).astype(int), 0, h - 1)
    bi = np.clip(np.rint(b).astype(int), ai + 1, h)
    resultat: np.ndarray = (cumul[bi, xs] - cumul[ai, xs]) / (bi - ai)[:, None]
    return resultat


def bord_superieur(masque: np.ndarray) -> np.ndarray:
    """Première ligne de sol par colonne en partant du haut (-1 sinon)."""
    premier = np.argmax(masque, axis=0)
    return np.where(masque.any(axis=0), premier, -1)


# --------------------------------------------------------------------------- segments


def segmenter_supports(xs: np.ndarray, y_m: np.ndarray, p: ParametresPlinthe = PARAMETRES
                       ) -> list[tuple[int, int]]:
    """Indices [i0, i1) de supports continus : coupés aux trous, sauts et angles."""
    morceaux = []
    debut = 0
    for i in range(1, len(xs) + 1):
        if i == len(xs) or xs[i] != xs[i - 1] + 1 or abs(y_m[i] - y_m[i - 1]) > p.saut_max_px:
            morceaux.append((debut, i))
            debut = i

    def scinder(i0: int, i1: int, profondeur: int) -> list[tuple[int, int]]:
        # Un angle de mur casse la droite du bord : on coupe au pire écart.
        if i1 - i0 < 2 * p.segment_min_colonnes or profondeur > 3:
            return [(i0, i1)]
        x = xs[i0:i1].astype(np.float64)
        a, b = np.polyfit(x, y_m[i0:i1], 1)
        residu = np.abs(y_m[i0:i1] - (a * x + b))
        if np.percentile(residu, 90) <= p.residu_angle_px:
            return [(i0, i1)]
        k = i0 + int(np.argmax(residu))
        k = min(max(k, i0 + p.segment_min_colonnes), i1 - p.segment_min_colonnes)
        return scinder(i0, k, profondeur + 1) + scinder(k, i1, profondeur + 1)

    sortie = []
    for i0, i1 in morceaux:
        sortie.extend(scinder(i0, i1, 0))
    return sortie


def _ajuster_droite(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, float]:
    """Droite robuste (deux passes) ; rend la droite évaluée et la part d'inliers à 2 px."""
    a, b = np.polyfit(x, y, 1)
    r = np.abs(y - (a * x + b))
    garde = r <= max(2.0, float(np.percentile(r, 70)))
    if garde.sum() >= 2:
        a, b = np.polyfit(x[garde], y[garde], 1)
    droite: np.ndarray = a * x + b
    return droite, float(np.mean(np.abs(y - droite) <= 2.0))


# --------------------------------------------------------------------------- décision


def _preuves_colonnes(
    cumul: np.ndarray, cumul_t: np.ndarray, e1: np.ndarray, labels: np.ndarray | None,
    xs: np.ndarray, yt: np.ndarray, yb: np.ndarray, haut: np.ndarray, e_t: np.ndarray,
    e_b: np.ndarray, h: int, p: ParametresPlinthe, temps: dict[str, float],
) -> dict[str, np.ndarray]:
    """V3 : indices de BANDE par colonne (haut + surface + bas), pour le candidat H1."""
    t = time.perf_counter()
    # Intérieur de la bande (sans ses deux arêtes) et sol de contrôle dessous.
    a_in, b_in = yt + 2, np.maximum(yt + 3, yb - 1)
    a_sol, b_sol = yb + 3, yb + 3 + np.maximum(6, haut)
    t_in = _moyenne_bande(cumul_t, xs, a_in, b_in)
    t_sol = _moyenne_bande(cumul_t, xs, a_sol, b_sol)
    e_in, e_sol = t_in[:, 3], t_sol[:, 3]
    # dualEdge : les DEUX arêtes dominent l'intérieur de la bande.
    double = (e_t >= p.bande_arete_ratio * e_in) & (e_b >= p.bande_arete_ratio * e_in)
    temps["dual_edge"] = round((time.perf_counter() - t) * 1000, 2)

    t = time.perf_counter()
    if labels is not None:
        # wallAttachment : du MUR juste au-dessus du haut de plinthe (1 à 5 px).
        vals = [labels[np.clip(np.rint(yt - k).astype(int), 0, h - 1), xs] == ADE20K_WALL
                for k in range(1, 6)]
        attache = np.mean(vals, axis=0)
    else:
        attache = np.full(xs.size, 0.5)  # neutre : le sauvetage reste impossible
    l_in = _moyenne_bande(cumul, xs, a_in, b_in)[:, 0]
    l_sol = _moyenne_bande(cumul, xs, a_sol, b_sol)[:, 0]
    temps["band_analysis"] = round((time.perf_counter() - t) * 1000, 2)

    t = time.perf_counter()
    # Joints parallèles : lignes fortes RÉPÉTÉES dans le sol sous le bas candidat.
    fenetre = 3 * haut
    seuil = p.joint_ratio * e_b
    lignes = np.zeros(xs.size)
    for k in range(5, int(fenetre.max()) + 5):
        y = np.clip(np.rint(yb + k).astype(int), 1, h - 2)
        v = e1[y, xs]
        pic = (v >= e1[y - 1, xs]) & (v >= e1[y + 1, xs]) & (v >= seuil) & (k < fenetre + 5)
        lignes += pic
    temps["texture_analysis"] = round((time.perf_counter() - t) * 1000, 2)
    return {"double": double, "attache": attache, "t_in": t_in, "t_sol": t_sol,
            "e_in": e_in, "e_sol": e_sol, "l_in": l_in, "l_sol": l_sol, "lignes": lignes}


#: Profil aligné : coordonnée u le long de la hauteur de plinthe prédite
#: (0 = haut, 1 = bas prédit par la géométrie), de −0,6 à 3.
PROFIL_U = np.round(np.arange(-0.6, 3.0001, 0.05), 3)


def profil_aligne(e1: np.ndarray, xs: np.ndarray, yt_droite: np.ndarray, r: float, y_h: float
                  ) -> np.ndarray:
    """Gradient moyen le long du mur, colonnes réalignées sur la droite du haut.

    Chaque colonne est lue en `y = y_t + u · hauteur(x)`, la hauteur suivant la
    perspective. La moyenne sur tout le segment efface le grain et les joints
    à distance variable ; une vraie plinthe laisse DEUX pics nets, à u = 0 et
    u = 1. C'est la preuve « bande » : haut + surface + bas, à l'espacement
    géométrique attendu, continue le long du mur.
    """
    h = e1.shape[0]
    hauteur = r * ((yt_droite - r * y_h) / (1 - r) - y_h)  # y_b − y_t prédit
    ys = yt_droite[None, :] + PROFIL_U[:, None] * hauteur[None, :]
    yi = np.clip(np.rint(ys).astype(int), 0, h - 1)
    resultat: np.ndarray = e1[yi, xs[None, :]].mean(axis=1)
    return resultat


def lire_profil(prof: np.ndarray) -> dict[str, float]:
    """Netteté des pics à u = 0 et u = 1, et ligne alignée plus forte plus bas."""
    u = PROFIL_U

    def zone(a: float, b: float) -> np.ndarray:
        valeurs: np.ndarray = prof[(u >= a - 1e-9) & (u <= b + 1e-9)]
        return valeurs

    interieur = float(np.median(zone(0.25, 0.75))) + 1e-3

    def nettete(c: float) -> float:
        pic = float(zone(c - 0.1, c + 0.1).max())
        autour = float(np.concatenate([zone(c - 0.4, c - 0.2), zone(c + 0.2, c + 0.4)]).max())
        return pic / (autour + 1e-3)

    bas = float(zone(0.9, 1.1).max())
    return {
        "TOP_PEAK": nettete(0.0), "BOTTOM_PEAK": nettete(1.0),
        "TOP_OVER_INTERIOR": float(zone(-0.1, 0.1).max()) / interieur,
        "BOTTOM_OVER_INTERIOR": bas / interieur,
        "BELOW_OVER_BOTTOM": float(zone(1.3, 3.0).max()) / (bas + 1e-3),
    }


def _lisse(v: np.ndarray, n: int = 31) -> np.ndarray:
    """Moyenne glissante centrée (bords répétés)."""
    k = max(1, min(n, v.size if v.size % 2 else v.size - 1))
    pad = np.pad(v, k // 2, mode="edge")
    resultat: np.ndarray = np.convolve(pad, np.ones(k) / k, mode="valid")
    return resultat


def _preuves_segment(c: dict[str, np.ndarray], sl: slice, x: np.ndarray, droite: np.ndarray,
                     avec_labels: bool, profil: dict[str, float], p: ParametresPlinthe
                     ) -> dict[str, float]:
    """V3 : indices de bande d'un segment (scores dans [0, 1], profil brut à côté)."""
    eps = 1e-6
    # Orientation : part de l'énergie de gradient PERPENDICULAIRE au mur
    # (structures parallèles au mur). Plinthe : élevée ; lames qui fuient
    # vers le mur : faible. Des lames parallèles au mur donnent la même valeur
    # dans les deux zones : l'indice reste bas (prudent).
    pente = float(np.polyfit(x, droite, 1)[0]) if x.size >= 2 else 0.0
    nx, ny = -pente / np.hypot(pente, 1.0), 1.0 / np.hypot(pente, 1.0)

    def perp(tz: np.ndarray) -> float:
        num = nx * nx * tz[:, 0] + ny * ny * tz[:, 1] + 2 * nx * ny * tz[:, 2]
        return float(np.median(num / np.maximum(tz[:, 0] + tz[:, 1], eps)))

    orientation = float(np.clip((perp(c["t_in"][sl]) - perp(c["t_sol"][sl])) / 0.3, 0, 1))
    # Texture : énergie de gradient de l'intérieur de la bande face au sol.
    rapport = (np.median(c["e_in"][sl]) + 0.5) / (np.median(c["e_sol"][sl]) + 0.5)
    texture = float(np.clip(abs(np.log(rapport)) / np.log(2.0), 0, 1))

    # Homogénéité intérieure le long du mur : une plinthe varie peu d'une
    # colonne à l'autre ; un parquet alterne ses lames.
    def ecart(v: np.ndarray) -> float:
        return float(np.std(v - _lisse(v)))

    homogene = float(np.clip(1 - ecart(c["l_in"][sl]) / (ecart(c["l_sol"][sl]) + 1e-3), 0, 1))
    # dualEdgeSupport : deux pics NETS dans le profil aligné (u = 0 et u = 1),
    # le bas au-dessus de l'intérieur de la bande. 0 sous `pic_net_min`, 1 à +0,5.
    nets = min(profil["TOP_PEAK"], profil["BOTTOM_PEAK"])
    double = float(np.clip((nets - 1.0) / 0.5, 0, 1))
    if (nets < p.pic_net_min
            or profil["BOTTOM_OVER_INTERIOR"] < p.bas_sur_interieur_min):
        double = min(double, 0.49)
    return {
        "DUAL_EDGE": double,
        "DUAL_EDGE_COLUMNS": float(np.mean(c["double"][sl])),  # diagnostic
        "WALL_ATTACHMENT": float(np.mean(c["attache"][sl])) if avec_labels else 0.5,
        "TEXTURE_DIFFERENCE": texture,
        "GRADIENT_ORIENTATION": orientation,
        "INTERIOR_CONSISTENCY": homogene,
        "ALIGNED_JOINT": float(np.clip((profil["BELOW_OVER_BOTTOM"] - 0.5) / 0.5, 0, 1)),
        "JOINT_REPETITION": float(np.mean(c["lignes"][sl] >= 2)),  # diagnostic
        **profil,
    }


def _decision_bande(etat: str, raisons: list[str], composantes: dict[str, float],
                    b: dict[str, float], p: ParametresPlinthe) -> tuple[str, list[str]]:
    """Décision V3 d'un segment. Ne baisse AUCUN seuil V2 : ajoute une preuve.

    * un segment V2 confiant tombe s'il ressemble à une série de joints ;
    * un segment V2 refusé UNIQUEMENT pour confiance faible ou ressemblance de
      joint est sauvé si TOUS les indices structurels convergent ;
    * sinon, une bande plausible devient « revue recommandée » (rien appliqué).
    """
    meilleur_indice = max(b["TEXTURE_DIFFERENCE"], b["GRADIENT_ORIENTATION"],
                          b["INTERIOR_CONSISTENCY"])
    poids = p.poids_bande
    conf_bande = float(
        poids["GEOMETRY"] * composantes["GEOMETRY"] + poids["DUAL_EDGE"] * b["DUAL_EDGE"]
        + poids["WALL_ATTACHMENT"] * b["WALL_ATTACHMENT"]
        + poids["HORIZONTAL_CONTINUITY"] * composantes["HORIZONTAL_CONTINUITY"]
        + poids["NEIGHBOR_SUPPORT"] * composantes["NEIGHBOR_SUPPORT"]
        + poids["BEST_MATERIAL_CUE"] * meilleur_indice
        + poids["ALIGNED_JOINT"] * b["ALIGNED_JOINT"])
    b["BAND_CONFIDENCE"] = conf_bande
    ligne_dessous = b["BELOW_OVER_BOTTOM"] > p.ligne_dessous_max
    if etat == SKIRTING_CONFIDENT:
        # La V3 exige la preuve de bande de TOUTE coupe, même confiante en V2.
        if ligne_dessous:
            return SKIRTING_AMBIGUOUS, [
                f"stronger_aligned_line_below({b['BELOW_OVER_BOTTOM']:.2f})"]
        if b["DUAL_EDGE"] < p.sauvetage_double_arete_min:
            return SKIRTING_REVIEW_RECOMMENDED, [
                f"weak_dual_edge({b['DUAL_EDGE']:.2f}<{p.sauvetage_double_arete_min})"]
        return etat, raisons
    if etat != SKIRTING_AMBIGUOUS:
        return etat, raisons
    manques = []
    if not {r.split("(")[0] for r in raisons} <= {"low_confidence", "looks_like_parquet_joint"}:
        manques.append("v2_guard_failed")
    for nom, valeur, seuil in (
            ("geometry", composantes["GEOMETRY"], p.sauvetage_geometrie_min),
            ("dual_edge", b["DUAL_EDGE"], p.sauvetage_double_arete_min),
            ("wall_attachment", b["WALL_ATTACHMENT"], p.sauvetage_attache_mur_min),
            ("continuity", composantes["HORIZONTAL_CONTINUITY"], p.sauvetage_continuite_min),
            ("material_cue", meilleur_indice, p.sauvetage_indice_min),
            ("band_confidence", conf_bande, p.confiance_min)):
        if valeur < seuil:
            manques.append(f"weak_{nom}({valeur:.2f}<{seuil})")
    if ligne_dessous:
        manques.append(f"stronger_aligned_line_below({b['BELOW_OVER_BOTTOM']:.2f})")
    if not manques:
        return SKIRTING_CONFIDENT, ["band_structure_evidence"] + [f"v2:{r}" for r in raisons]
    plausible = (b["DUAL_EDGE"] >= p.revue_min * 0.8 and b["WALL_ATTACHMENT"] >= p.revue_min
                 and composantes["GEOMETRY"] >= p.revue_min and not ligne_dessous
                 and composantes["SHADOW_REJECTION"] < 0.5)
    etat_final = SKIRTING_REVIEW_RECOMMENDED if plausible else SKIRTING_AMBIGUOUS
    return etat_final, raisons + manques


def decision_marge(s_h1: float, s_h0: float, p: ParametresPlinthe = PARAMETRES) -> bool:
    """H1 ne l'emporte que si sa marge sur H0 atteint `marge_decision_min`."""
    if s_h1 <= 0:
        return False
    return (s_h1 - s_h0) / s_h1 >= p.marge_decision_min


def _confiance(composantes: dict[str, float], p: ParametresPlinthe) -> float:
    return float(sum(p.poids[k] * v for k, v in composantes.items()))


def separer_plinthe(
    masque: np.ndarray, image_rgb: np.ndarray, horizon: float,
    labels: np.ndarray | None = None, p: ParametresPlinthe = PARAMETRES,
) -> SeparationPlinthe:
    """Retire la plinthe du masque de sol SEULEMENT quand la preuve est forte.

    :param horizon: ligne d'horizon NORMALISÉE (0 = haut de l'image).
    :param labels: classes ADE20K à la taille du masque (mur au-dessus, sol
        au-dessous). Sans elles, ces deux indices restent neutres (0,5).
    Le masque rendu est ``masque.copy()`` sauf si l'état est
    ``SKIRTING_CONFIDENT``.
    """
    t0 = time.perf_counter()
    temps: dict[str, float] = {}
    h, w = masque.shape
    y_h = horizon * h
    y_m_toutes = bord_superieur(masque)
    candidates = (y_m_toutes > y_h + p.marge_horizon) & (y_m_toutes > 0)
    if labels is not None:
        # Règle du piano / tapis : une jonction mur / sol, pas un bord de tapis.
        cols = np.arange(w)
        dessus = np.clip(y_m_toutes - (0.15 * (y_m_toutes - y_h) + 4).astype(int), 0, h - 1)
        candidates &= labels[dessus, cols] == ADE20K_WALL
    xs = np.nonzero(candidates)[0]

    def rendu(etat: str, **kw: Any) -> SeparationPlinthe:
        temps["total"] = round((time.perf_counter() - t0) * 1000, 2)
        return SeparationPlinthe(masque.copy(), etat, temps_ms=temps, **kw)

    if xs.size < p.segment_min_colonnes:
        return rendu(SKIRTING_NOT_PRESENT, raisons=["no_wall_floor_junction"])
    y_m = y_m_toutes[xs].astype(np.float64)

    # Tout se lit dans une bande autour du bord du sol : une plinthe entière
    # au-dessus et au-dessous, le mur et le sol de contrôle. Coordonnées
    # locales à la bande à partir d'ici ; `y0` les ramène à l'image.
    r_max = max(p.ratios)
    plinthe_max = r_max * (y_m - y_h) / (1 - r_max)
    y0 = int(max(0, np.floor((y_m - 2 * plinthe_max).min()) - p.recherche_dessus_px - 12))
    y1 = int(min(h, np.ceil((y_m + 3 * plinthe_max).max()) + 30))
    image_rgb = image_rgb[y0:y1]
    labels = labels[y0:y1] if labels is not None else None
    y_m = y_m - y0
    y_h = y_h - y0
    h = y1 - y0

    t = time.perf_counter()
    lab = _lab(image_rgb)
    cumul = np.zeros((h + 1, w, 3), np.float32)
    np.cumsum(lab, axis=0, out=cumul[1:])
    temps["lab"] = round((time.perf_counter() - t) * 1000, 2)

    t = time.perf_counter()
    e1, signe_l = gradient_vertical(lab, 1.0, p.poids_chroma)
    e3, _ = gradient_vertical(lab, 3.0, p.poids_chroma)
    # Maximum vertical à ±1 ligne, une fois : chaque lecture devient un seul accès.
    e1m = cv2.dilate(e1, np.ones((3, 1), np.uint8))
    temps["gradient"] = round((time.perf_counter() - t) * 1000, 2)
    cumul_t = np.zeros((1, 1, 4), np.float32)
    if p.modele_bande:
        t = time.perf_counter()
        # Gradient 2D de L* (orientation des structures) et sommes cumulées
        # par colonne : chaque moyenne de bande devient deux accès.
        lum = cv2.GaussianBlur(lab[..., 0], (0, 0), 1.0)
        gx = cv2.Sobel(lum, cv2.CV_32F, 1, 0, ksize=3) / 4.0
        gy = cv2.Sobel(lum, cv2.CV_32F, 0, 1, ksize=3) / 4.0
        tenseur = np.stack([gx * gx, gy * gy, gx * gy, e1], axis=-1)
        cumul_t = np.zeros((h + 1, w, 4), np.float32)
        np.cumsum(tenseur, axis=0, out=cumul_t[1:])
        temps["band_gradient"] = round((time.perf_counter() - t) * 1000, 2)

    t = time.perf_counter()
    hauteur_max = np.ceil(r_max * (y_m - y_h) / (1 - r_max)) + p.tolerance_bord_px
    decalages = np.arange(-p.recherche_dessus_px, int(hauteur_max.max()) + 1)
    yb_grille = y_m[None, :] + decalages[:, None]  # (O, N) : bas de plinthe essayés
    lignes_b = np.clip(np.rint(yb_grille).astype(int), 0, h - 1)
    e_bas = e1m[lignes_b, xs[None, :]]

    def paires(r: float) -> tuple[np.ndarray, np.ndarray]:
        """Score de paire (O, N) = √(E(y_t)·E(y_b)), et les y_t, pour ce `r`."""
        haut = r * (yb_grille - y_h)
        yt = yb_grille - haut
        valide = (haut >= p.hauteur_min_px) & (yt >= 0) & (yb_grille < h - 2)
        # Au plus une plinthe entière sous le bord (masque arrêté à son haut).
        valide &= decalages[:, None] <= np.ceil(r * (y_m - y_h) / (1 - r)) + p.tolerance_bord_px
        e_haut = e1m[np.clip(np.rint(yt).astype(int), 0, h - 1), xs[None, :]]
        score = np.where(valide, np.sqrt(e_haut * e_bas), 0.0)
        return score, yt

    # Grossier (un `r` sur deux) puis affinage autour du meilleur : même pic,
    # deux fois moins de lectures.
    lectures = {r: float(np.mean(paires(r)[0].max(axis=0))) for r in p.ratios[::2]}
    valeurs = np.array(list(lectures.values()))
    i_best = p.ratios.index(max(lectures, key=lambda k: lectures[k]))
    for r in p.ratios[max(0, i_best - 1):i_best + 2]:
        if r not in lectures:
            lectures[r] = float(np.mean(paires(r)[0].max(axis=0)))
    r_best = max(lectures, key=lambda k: lectures[k])
    pic = lectures[r_best] / max(1e-6, float(np.median(valeurs)))
    temps["ratio_search"] = round((time.perf_counter() - t) * 1000, 2)
    commun: dict[str, Any] = {"ratio": r_best, "pic": round(pic, 3)}
    if pic < p.pic_min:
        return rendu(SKIRTING_NOT_PRESENT, raisons=[f"no_ratio_peak({pic:.2f})"], **commun)
    if not (p.ratio_plausible[0] <= r_best <= p.ratio_plausible[1]):
        return rendu(SKIRTING_IMPLAUSIBLE,
                     raisons=[f"ratio_out_of_plausible_range({r_best})"], **commun)

    t = time.perf_counter()
    score, yt_grille = paires(r_best)
    tol = p.tolerance_bord_px
    d = decalages[:, None]
    au_bord = np.abs(d) <= tol
    deborde = (d > tol) & (yt_grille <= y_m[None, :] + tol)
    dans_sol = yt_grille > y_m[None, :] + tol
    s_h0 = np.where(au_bord, score, 0).max(axis=0)
    s_h1 = np.where(deborde, score, 0).max(axis=0)
    s_sol = np.where(dans_sol, score, 0).max(axis=0)
    i_h1 = np.argmax(np.where(deborde, score, -1), axis=0)
    cols_n = np.arange(xs.size)
    yb1 = yb_grille[i_h1, cols_n]
    yt1 = yt_grille[i_h1, cols_n]
    hauteur1 = yb1 - yt1

    # Diagnostic seulement : la V1 ne voyait que « clair → foncé ».
    pos = np.clip(np.rint(yt1).astype(int), 0, h - 1)
    signe = {"topDarkensDown": round(float(np.mean(signe_l[pos, xs] > 0)), 3)}

    e_t = _echantillon(e1, xs, yt1)
    e_b = _echantillon(e1, xs, yb1)
    nettete = np.minimum(e_t / (_echantillon(e3, xs, yt1) + 1e-3),
                         e_b / (_echantillon(e3, xs, yb1) + 1e-3))
    # L'arête la plus forte du sol juste sous le bas candidat (joints, veinage).
    fenetre = np.maximum(10, 1.5 * hauteur1)
    max_sol = np.zeros(xs.size)
    for k in range(4, int(fenetre.max()) + 4):
        ligne = yb1 + k
        ok = (k < fenetre + 4) & (ligne < h)
        valeur = e1[np.clip(ligne, 0, h - 1).astype(int), xs]
        max_sol = np.where(ok, np.maximum(max_sol, valeur), max_sol)
    bande = _moyenne_bande(cumul, xs, y_m, yb1)
    dessous = _moyenne_bande(cumul, xs, yb1 + 3, yb1 + 3 + np.maximum(6, hauteur1))
    delta = bande - dessous
    delta_e = np.sqrt((delta ** 2).sum(axis=1))
    achromatique = np.sqrt((delta[:, 1:] ** 2).sum(axis=1)) < 0.35 * np.abs(delta[:, 0]) + 1.0
    if labels is not None:
        lab_cls = labels

        def part(classe: int, a: np.ndarray, b: np.ndarray) -> np.ndarray:
            vals = [lab_cls[np.clip(np.rint(a + (b - a) * i / 4).astype(int), 0, h - 1), xs]
                    == classe for i in range(5)]
            resultat: np.ndarray = np.mean(vals, axis=0)
            return resultat

        mur = part(ADE20K_WALL, yt1 - 3 - hauteur1, yt1 - 3)
        sol = part(ADE20K_FLOOR, yb1 + 3, yb1 + 3 + hauteur1)
    else:
        mur = np.full(xs.size, 0.5)
        sol = np.full(xs.size, 0.5)
    temps["candidate_scoring"] = round((time.perf_counter() - t) * 1000, 2)
    bande_cols: dict[str, np.ndarray] = {}
    if p.modele_bande:
        bande_cols = _preuves_colonnes(cumul, cumul_t, e1, labels, xs, yt1, yb1, hauteur1,
                                       e_t, e_b, h, p, temps)

    t = time.perf_counter()
    morceaux = segmenter_supports(xs, y_m, p)
    temps["segment_grouping"] = round((time.perf_counter() - t) * 1000, 2)

    t = time.perf_counter()
    segments: list[SegmentPlinthe] = []
    coupes: list[tuple[SegmentPlinthe, np.ndarray, np.ndarray, np.ndarray]] = []
    revues: list[tuple[SegmentPlinthe, np.ndarray, np.ndarray, np.ndarray]] = []
    eps = 1e-6
    for i0, i1 in morceaux:
        n = i1 - i0
        if n < p.segment_min_colonnes:
            continue
        sl = slice(i0, i1)
        x = xs[sl].astype(np.float64)
        h1, h0 = s_h1[sl], s_h0[sl]
        marge_col = (h1 - h0) / np.maximum(h1, eps)
        droite, continuite = _ajuster_droite(x, yb1[sl])
        ratio_tex = e_b[sl] / np.maximum(max_sol[sl], eps)
        composantes = {
            "GEOMETRY": float(np.mean(h1 >= np.maximum(s_sol[sl], h0) - eps)),
            "EDGE_MAGNITUDE": float(np.clip(
                np.median(np.minimum(e_t[sl], e_b[sl]) / np.maximum(max_sol[sl], eps)) - 0.5,
                0, 1)),
            "LAB_DIFFERENCE": float(np.clip(np.median(delta_e[sl]) / 12.0, 0, 1)),
            "HORIZONTAL_CONTINUITY": continuite,
            "WALL_ABOVE": float(np.mean(mur[sl])),
            "FLOOR_BELOW": float(np.mean(sol[sl])),
            "NEIGHBOR_SUPPORT": float(np.mean(marge_col >= p.marge_decision_min)),
            "TEXTURE_REJECTION": float(np.clip((1.3 - np.median(ratio_tex)) / 0.3, 0, 1)),
            "SHADOW_REJECTION": float(np.mean((nettete[sl] < p.nettete_floue) & achromatique[sl])),
        }
        conf = _confiance(composantes, p)
        marge = float(np.median(marge_col))
        raisons: list[str] = []
        if float(np.mean(h0 >= p.deja_correct * h1)) >= 0.5:
            etat = SKIRTING_ALREADY_CORRECT
            raisons.append("mask_edge_is_skirting_bottom")
        else:
            if marge < p.marge_decision_min:
                raisons.append(f"decision_margin({marge:.2f}<{p.marge_decision_min})")
            if composantes["NEIGHBOR_SUPPORT"] < p.soutien_min:
                raisons.append("weak_neighbor_support")
            if conf < p.confiance_min:
                raisons.append(f"low_confidence({conf:.2f})")
            if composantes["TEXTURE_REJECTION"] >= 0.5:
                raisons.append("looks_like_parquet_joint")
            if composantes["SHADOW_REJECTION"] >= 0.5:
                raisons.append("looks_like_shadow")
            if labels is not None and composantes["WALL_ABOVE"] < 0.5:
                raisons.append("no_wall_above")
            if n < p.application_min_colonnes:
                raisons.append(f"segment_too_short({n}<{p.application_min_colonnes})")
            etat = SKIRTING_AMBIGUOUS if raisons else SKIRTING_CONFIDENT
        preuves_bande: dict[str, float] = {}
        if p.modele_bande:
            droite_haut, _ = _ajuster_droite(x, yt1[sl])
            profil = lire_profil(profil_aligne(e1, xs[sl], droite_haut, r_best, y_h))
            preuves_bande = _preuves_segment(bande_cols, sl, x, droite, labels is not None,
                                             profil, p)
            etat, raisons = _decision_bande(etat, raisons, composantes, preuves_bande, p)
        pas = max(1, n // 40)
        trace = [[float(xs[i]), float(y_m[i] + y0), float(yt1[i] + y0), float(yb1[i] + y0)]
                 for i in range(i0, i1, pas)]
        seg = SegmentPlinthe(
            int(xs[i0]), int(xs[i1 - 1]) + 1, etat, round(conf, 3), round(marge, 3),
            {k: round(v, 3) for k, v in composantes.items()}, raisons,
            round(float(np.median(hauteur1[sl])), 1), trace=trace,
            bande={k: round(v, 3) for k, v in preuves_bande.items()})
        segments.append(seg)
        if etat == SKIRTING_CONFIDENT:
            # Le bas de plinthe d'un mur droit est une droite à l'image : la
            # coupe suit la droite robuste, pas le meilleur pixel de chaque colonne.
            coupes.append((seg, xs[sl], y_m[sl], droite))
        elif etat == SKIRTING_REVIEW_RECOMMENDED:
            revues.append((seg, xs[sl], y_m[sl], droite))
    temps["segment_scoring"] = round((time.perf_counter() - t) * 1000, 2)

    def couper(base: np.ndarray,
               liste: list[tuple[SegmentPlinthe, np.ndarray, np.ndarray, np.ndarray]],
               compter: bool) -> np.ndarray:
        for seg, seg_xs, seg_ym, seg_yb in liste:
            for x, ym, yb in zip(seg_xs, seg_ym, seg_yb, strict=True):
                a, b = int(ym) + y0, int(np.ceil(yb)) + y0
                if b > a:
                    if compter:
                        seg.pixels += int(base[a:b, x].sum())
                    base[a:b, x] = False
        return base

    colonnes_jugees = sum(s.x1 - s.x0 for s in segments)
    commun.update(segments=segments, signe=signe)
    if revues or coupes:
        # Candidat de REVUE seulement (jamais appliqué) : ce que donneraient les
        # segments confiants et recommandés ensemble.
        commun["candidat"] = couper(masque.copy(), coupes + revues, compter=False)
    if not coupes:
        correctes = sum(s.x1 - s.x0 for s in segments if s.etat == SKIRTING_ALREADY_CORRECT)
        if segments and correctes >= 0.5 * colonnes_jugees:
            return rendu(SKIRTING_ALREADY_CORRECT, raisons=["mask_already_at_skirting_bottom"],
                         **commun)
        if revues:
            return rendu(SKIRTING_REVIEW_RECOMMENDED, raisons=["plausible_band_needs_review"],
                         **commun)
        if segments:
            return rendu(SKIRTING_AMBIGUOUS, raisons=["no_confident_segment"], **commun)
        return rendu(SKIRTING_NOT_PRESENT, raisons=["no_segment"], **commun)

    fin = couper(masque.copy(), coupes, compter=True)
    retires = sum(c[0].pixels for c in coupes)
    appliques = [c[0] for c in coupes]
    poids_cols = [s.x1 - s.x0 for s in appliques]
    fraction = retires / max(1, int(masque.sum()))
    # floorRemovalRisk : monte avec un support faible, une hauteur douteuse,
    # une grosse perte de sol, une continuité faible, un conflit image/géométrie.
    moy = {k: float(np.average([s.composantes[k] for s in appliques], weights=poids_cols))
           for k in ("NEIGHBOR_SUPPORT", "HORIZONTAL_CONTINUITY", "GEOMETRY")}
    doute_hauteur = min(1.0, float(np.clip((r_best - 0.07) / 0.02, 0, 1)
                                   + np.clip((0.03 - r_best) / 0.01, 0, 1)))
    risque = float(np.clip(
        0.25 * (1 - moy["NEIGHBOR_SUPPORT"]) + 0.20 * doute_hauteur
        + 0.20 * min(1.0, fraction / p.retrait_max_fraction)
        + 0.20 * (1 - moy["HORIZONTAL_CONTINUITY"]) + 0.15 * (1 - moy["GEOMETRY"]), 0, 1))
    marge_globale = float(np.average([s.marge for s in appliques], weights=poids_cols))
    commun.update(marge=round(marge_globale, 3), risque=round(risque, 3))
    # Un garde-fou arrête une coupe que les segments jugeaient sûre : rien
    # n'est appliqué. En V3, la scène est proposée en revue humaine avec son
    # candidat ; en V2, elle reste ambiguë.
    bloque = SKIRTING_REVIEW_RECOMMENDED if p.modele_bande else SKIRTING_AMBIGUOUS
    if fraction > p.retrait_max_fraction:
        return rendu(bloque, failsafe=True,
                     raisons=[f"hard_safety_limit({fraction:.4f}>{p.retrait_max_fraction})"],
                     **commun)
    if risque > p.risque_max:
        return rendu(bloque, failsafe=True,
                     raisons=[f"floor_removal_risk({risque:.2f}>{p.risque_max})"], **commun)
    temps["total"] = round((time.perf_counter() - t0) * 1000, 2)
    return SeparationPlinthe(fin, SKIRTING_CONFIDENT, pixels_retires=retires,
                             colonnes=sum(poids_cols), temps_ms=temps, **commun)


def separer_plinthe_sure(
    masque: np.ndarray, image_rgb: np.ndarray, horizon: float | None,
    labels: np.ndarray | None = None, p: ParametresPlinthe = PARAMETRES,
) -> SeparationPlinthe:
    """Comme `separer_plinthe`, mais tout incident rend le masque intact (failsafe)."""
    if horizon is None:
        return SeparationPlinthe(masque.copy(), SKIRTING_NOT_PRESENT, raisons=["no_horizon"])
    try:
        return separer_plinthe(masque, image_rgb, horizon, labels, p)
    except Exception as exc:  # garde-fou : le sol d'origine prime
        return SeparationPlinthe(masque.copy(), SKIRTING_AMBIGUOUS, failsafe=True,
                                 raisons=[f"error:{type(exc).__name__}"])

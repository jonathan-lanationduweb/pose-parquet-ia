"""Scene Understanding V3 from existing semantic floor/foreground labels.

One physical floor envelope, independent visibility/foreground masks, original
photo refinement, existing multi-candidate camera solver and conservative gate.
A quality pass reuses the fast pass camera; material changes run in the browser.
Metric scale remains assumed. The API retains its experimental envelope for
backwards compatibility; confidence here is not segmentation ground truth.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field, replace
from typing import Any

import cv2
import numpy as np

from app.schemas.scene_data import (
    Camera,
    FloorZone,
    ImageRef,
    Light,
    Mask,
    Meters,
    Occluder,
    Plane,
    Point,
    SceneData,
    Surface,
    VanishingPoint,
)
from app.services.boundary_refiner import BoundaryRefiner, guided_boundary_seed
from app.services.camera_geometry import (
    FOCAL_PRIOR_RATIO,
    focal_prior_px,
    CameraEstimate,
    estimate_camera,
    focal_from_exif_35mm,
)
from app.services.floor_segmentation import ADE20K_FLOOR, ADE20K_RUG, clean_mask
from app.services.foreground import _CLASS_LOOKUP as _OBJ_LOOKUP
from app.services.foreground import build_foreground, polygons
from app.services.foreground_understanding import understand_foreground
from app.services.lighting_layers import build_lighting_layers, encode_lighting_layers
from app.services.mask_contours import cell_polygons
from app.services.photo_mask_refiner import refine_photo_mask
from app.services.room_layout import estimate_room_layout
from app.services.scene_quality import scene_quality_gate

#: Focale **a priori**, en fraction de la largeur d'image, quand ni l'EXIF ni
#: les droites de la photo ne la mesurent. 0,70 ≈ 71° de champ horizontal :
#: la caméra principale d'un téléphone. LOT PHOTO.1 supposait 0,85 (≈ 61°,
#: un 35 mm) ; la revue a mesuré ce que cela coûte sur une photo grand-angle :
#: une chambre de cinq mètres rendue à quinze. Voir `camera_geometry`.
FOCAL_RATIO = FOCAL_PRIOR_RATIO
#: Hauteur de prise de vue supposée, en mètres. Debout, téléphone à hauteur
#: de poitrine. Même statut : une hypothèse écrite, pas une mesure — et la
#: seule grandeur de la chaîne qu'aucune photo ne permet de lire.
CAMERA_HEIGHT_M = 1.5
#: Largeur de lame de référence pour la vérification d'échelle : la plus
#: étroite du catalogue de démonstration, donc la plus vite illisible.
REFERENCE_PLANK_M = 0.092
#: Rapport profondeur / largeur du sol rendu au-delà duquel la géométrie
#: n'est plus celle d'une pièce vue depuis un mur : un couloir atteint 4, une
#: pièce ordinaire reste sous 2,5. Ce n'est pas une borne appliquée — c'est
#: le seuil à partir duquel on **dit** que l'échelle métrique est douteuse.
DEPTH_OVER_WIDTH_MAX = 5.0
#: Part de l'image sous laquelle on ne cherche pas de sol : il n'y en a pas.
MIN_COVERAGE = 0.03
#: Small Floor Proposal V1 (flag) : entre ce seuil et MIN_COVERAGE, le sol vu par le modèle est réel
#: mais peu visible (sous un îlot, derrière un canapé) ; il est posé, toujours « à vérifier ».
MIN_COVERAGE_PROPOSAL = 0.004

#: Statuts de la scène expérimentale. Le front ne lit que ces trois mots.
STATUS_AUTO = "auto_render"
STATUS_ADJUST = "needs_manual_adjustment"
STATUS_NONE = "no_floor"


# ---------------------------------------------------------------------------
# 1. Raffinage du masque
# ---------------------------------------------------------------------------


def refine_image_edges(mask: np.ndarray, image_rgb: np.ndarray) -> np.ndarray:
    """Snap locally to continuous image edges, preserving semantic holes."""
    seed = guided_boundary_seed(mask, image_rgb)
    return BoundaryRefiner().refine(seed, image_rgb).mask


def refine_mask(
    mask: np.ndarray,
    *,
    image_rgb: np.ndarray | None = None,
    min_component_ratio: float = 0.002,
    max_hole_ratio: float = 0.0004,
) -> np.ndarray:
    """Masque brut → masque posable.

    Trois gestes, chacun borné par la taille de l'image et jamais par la
    photo :

    1. une ouverture morphologique **petite** (3 à 7 px selon la résolution)
       retire les filaments et les miettes collées au bord du sol ;
    2. les composantes sous `min_component_ratio` disparaissent — ce sont des
       éclats de prédiction, pas des sols ;
    3. les trous sont bouchés **seulement s'ils sont petits ET compacts**.
       Un trou allongé reste un trou : c'est la forme d'un pied de chaise, d'un
       pied de table, d'un barreau. Les boucher repeindrait le meuble.

    Aucune fermeture morphologique large : elle effacerait justement ces
    pieds fins, et c'est la mesure que le LOT C.0 avait relevée comme la
    plus fragile (4 objets fins sur 6 perdus par le modèle seul).
    """
    if mask.dtype != bool:
        mask = mask.astype(bool)
    if image_rgb is not None:
        mask = refine_image_edges(mask, image_rgb)
    hauteur, largeur = mask.shape[:2]
    if not mask.any():
        return mask.copy()

    k = max(3, int(round(min(largeur, hauteur) * 0.0035)))
    k += 1 - (k % 2)  # impair
    noyau = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    brut = mask.astype(np.uint8)
    ouvert = cv2.morphologyEx(brut, cv2.MORPH_OPEN, noyau)
    # Fermeture minimale : trois pixels, de quoi recoller une fissure d'un
    # pixel sans toucher à un pied de 10.
    ferme = cv2.morphologyEx(ouvert, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))

    propre = clean_mask(ferme.astype(bool), min_area_ratio=min_component_ratio)

    # Trous : petits ET compacts.
    inverse = (~propre).astype(np.uint8)
    nb, etiquettes, stats, _ = cv2.connectedComponentsWithStats(inverse, connectivity=4)
    seuil_aire = propre.size * max_hole_ratio
    cote_max = 0.03 * min(largeur, hauteur)
    for i in range(1, nb):
        x, y, w, h, aire = (int(v) for v in stats[i])
        touche_bord = x == 0 or y == 0 or x + w >= largeur or y + h >= hauteur
        if touche_bord or aire >= seuil_aire:
            continue
        compact = aire / max(1, w * h) > 0.45 and max(w, h) < cote_max
        if compact:
            propre[etiquettes == i] = True
    return propre


# ---------------------------------------------------------------------------
# 2. Perspective
# ---------------------------------------------------------------------------


@dataclass
class PerspectiveEstimate:
    """Ce qu'on sait du plan du sol, et comment on l'a su."""

    horizon: float  # y normalisé
    vanishing: tuple[float, float] | None  # normalisé
    method: str  # 'vanishing-point' | 'lines-vp' | 'far-edge-fallback'
    far_edge: float  # y normalisé du mur du fond (bord haut du sol)
    quad: list[tuple[float, float]]  # fond-gauche, fond-droite, proche-droite, proche-gauche
    meters: tuple[float, float]  # largeur, profondeur
    focal_px: float
    camera_height_m: float
    confidence: float
    notes: list[str] = field(default_factory=list)
    #: D'où vient la focale : 'exif' | 'vanishing-points' | 'prior'.
    focal_source: str = "prior"
    #: Ce que vaut l'échelle métrique : 'medium' quand la focale est mesurée
    #: (la hauteur de caméra reste supposée), 'low' quand elle est supposée
    #: aussi ou quand la géométrie obtenue n'est pas celle d'une pièce.
    metric_scale_confidence: str = "low"
    #: Vérification de plausibilité : rapport profondeur/largeur, largeur de
    #: lame projetée proche / milieu / fond, en pixels de l'image analysée.
    plausibility: dict[str, Any] = field(default_factory=dict)
    #: Les points de fuite lus dans les droites de l'image, pour le rapport.
    camera: dict[str, Any] = field(default_factory=dict)


def _fit_rail(ys: np.ndarray, xs: np.ndarray) -> tuple[float, float, float] | None:
    """Droite x = a·y + b par moindres carrés. Rend (a, b, rms) ou None."""
    if len(ys) < 8:
        return None
    a, b = np.polyfit(ys, xs, 1)
    residus = xs - (a * ys + b)
    return float(a), float(b), float(np.sqrt(np.mean(residus**2)))


@dataclass
class _Rails:
    """Point de fuite des deux rails du masque, quand ils existent."""

    vx: float
    vy: float
    confidence: float


def _rails_vanishing_point(
    mask: np.ndarray, far_edge_px: float, y_bas_px: int, notes: list[str]
) -> _Rails | None:
    """Les deux bords latéraux du sol, ajustés par deux droites.

    Si les deux existent et se croisent au-dessus du mur du fond, leur
    intersection est un point de fuite. Ce n'est qu'**une** mesure : un bord de
    masque qui longe un meuble plutôt qu'un mur donne une droite parfaitement
    ajustée et parfaitement fausse — la revue l'a vu sur un bureau.
    """
    hauteur, largeur = mask.shape[:2]
    y0 = int(max(0, far_edge_px))
    rangs = np.arange(y0, y_bas_px + 1)
    gauche: list[tuple[int, int]] = []
    droite: list[tuple[int, int]] = []
    for y in rangs:
        ligne = mask[y]
        if not ligne.any():
            continue
        nz = np.nonzero(ligne)[0]
        xl, xr = int(nz[0]), int(nz[-1])
        if xl > 1:
            gauche.append((int(y), xl))
        if xr < largeur - 2:
            droite.append((int(y), xr))

    min_support = max(8, int(0.12 * len(rangs)))
    ajust_g = ajust_d = None
    if len(gauche) >= min_support:
        ys, xs = np.array(gauche, dtype=float).T
        if ys.max() - ys.min() >= 0.15 * hauteur:
            ajust_g = _fit_rail(ys, xs)
    if len(droite) >= min_support:
        ys, xs = np.array(droite, dtype=float).T
        if ys.max() - ys.min() >= 0.15 * hauteur:
            ajust_d = _fit_rail(ys, xs)

    if not (ajust_g and ajust_d):
        notes.append("rails latéraux insuffisants")
        return None
    ag, bg, rg = ajust_g
    ad, bd, rd = ajust_d
    if abs(ag - ad) <= 1e-6:
        notes.append("rails parallèles")
        return None
    y_star = (bd - bg) / (ag - ad)
    x_star = ag * y_star + bg
    # Le point de fuite doit être au-dessus du mur du fond, et pas
    # absurdement loin au-dessus de l'image.
    if not (-0.5 * hauteur < y_star < far_edge_px - 0.02 * hauteur):
        notes.append("point de fuite des rails hors plage")
        return None
    rms = (rg + rd) / 2 / largeur
    # 0,01 de la largeur de résidu → pleine confiance ; 0,04 → basse.
    confiance = float(np.clip(0.85 - (rms - 0.01) * 10, 0.5, 0.85))
    return _Rails(float(x_star), float(y_star), confiance)


def _choose_horizon(
    rails: _Rails | None,
    cam: CameraEstimate | None,
    far_edge_px: float,
    largeur: int,
    hauteur: int,
    notes: list[str],
) -> tuple[float, float, str, float, bool]:
    """Horizon et point de fuite : droites de l'image, rails du masque, ou repli.

    Rend (horizon_px, vx_px, méthode, confiance, point de fuite mesuré ?).

    La règle de fusion tient en trois lignes, et chacune a été payée par un
    défaut vu :

    * quand les deux mesures existent et s'accordent (moins de 5 % de la
      hauteur), on les moyenne et la confiance monte — deux mesures
      indépendantes qui disent la même chose, c'est ce qu'on a de mieux ;
    * quand elles se contredisent, les droites gagnent **si leur support est
      réel** : elles résument des dizaines d'arêtes de la pièce, là où les
      rails ne sont que deux bords de masque ;
    * quand il n'y a ni l'une ni l'autre, l'horizon est supposé un peu
      au-dessus du mur du fond, et la confiance le dit.
    """
    lignes_px: float | None = None
    if cam is not None and cam.horizon is not None:
        candidat = cam.horizon * hauteur
        if candidat < far_edge_px - 0.02 * hauteur:
            lignes_px = candidat
        else:
            notes.append("horizon des droites sous le sol visible, ignoré")

    def vx_des_droites(horizon_px: float) -> float | None:
        if cam is None:
            return None
        proches = [
            p
            for p in cam.vanishing_points
            if abs(p.y - horizon_px) < 0.08 * hauteur and abs(p.x - largeur / 2) < 3 * largeur
        ]
        return proches[0].x if proches else None

    if rails is not None and lignes_px is not None:
        if abs(lignes_px - rails.vy) <= 0.05 * hauteur:
            horizon = 0.5 * (lignes_px + rails.vy)
            notes.append("horizon confirmé par les droites de l'image")
            conf = min(0.92, max(rails.confidence, cam.horizon_confidence) + 0.05)  # type: ignore[union-attr]
            return horizon, rails.vx, "vanishing-point", conf, True
        if cam is not None and cam.horizon_confidence >= 0.5:
            notes.append(
                f"rails du masque ({rails.vy / hauteur:.3f}) contredits par les droites "
                f"({lignes_px / hauteur:.3f}) : droites retenues"
            )
            vx = vx_des_droites(lignes_px)
            conf = cam.horizon_confidence * 0.9
            return lignes_px, vx if vx is not None else rails.vx, "lines-vp", conf, True
        notes.append("droites peu soutenues, rails du masque retenus")
        return rails.vy, rails.vx, "vanishing-point", rails.confidence - 0.1, True

    if lignes_px is not None and cam is not None:
        vx = vx_des_droites(lignes_px)
        conf = cam.horizon_confidence
        return lignes_px, vx if vx is not None else largeur / 2, "lines-vp", conf, True

    if rails is not None:
        return rails.vy, rails.vx, "vanishing-point", rails.confidence, True

    notes.append("aucun point de fuite mesuré, horizon supposé")
    return far_edge_px - 0.12 * hauteur, largeur / 2, "far-edge-fallback", 0.45, False


def _projected_plank_px(
    d_px: float, camera_height_m: float, plank_m: float = REFERENCE_PLANK_M
) -> float:
    """Largeur projetée d'une lame posée en travers, à `d_px` sous l'horizon.

    `p · f / z` avec `z = f · H / d` donne `p · d / H` : la largeur apparente ne
    dépend **pas** de la focale, seulement de la hauteur de caméra. C'est ce
    qui rend cette vérification lisible même quand la focale est supposée.
    """
    return plank_m * d_px / camera_height_m


def camera_floor_reference(
    cam: CameraEstimate, width: int, height: int, focal: float, camera_height: float
) -> list[tuple[float, float]] | None:
    """Project a 4 m reference square on the measured infinite ground plane.

    It is a coordinate frame, NOT a measurement of the room dimensions. The
    renderer extrapolates this homography and clips only by the floor mask.
    This preserves camera pitch/roll and both measured Manhattan directions.
    """
    if cam.selected_pair is None:
        return None
    k = np.array([[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1.]])
    inverse = np.linalg.inv(k)
    directions = []
    for i in cam.selected_pair:
        vp = cam.vanishing_points[i]
        ray = inverse @ np.array([vp.x, vp.y, 1.])
        directions.append(ray / np.linalg.norm(ray))
    u, v = directions
    # EXIF can disagree with the pair; don't silently bend its measured focal.
    if abs(float(u @ v)) > 0.12:
        return None
    v = v - float(u @ v) * u
    v /= np.linalg.norm(v)
    normal = np.cross(u, v)
    if normal[1] < 0:
        normal = -normal
    ray = inverse @ np.array([width / 2, height * 0.65, 1.])
    denominator = float(normal @ ray)
    if denominator <= 0.02:
        return None
    center = ray * camera_height / denominator
    quad = []
    for a, b in ((1, 1), (-1, 1), (-1, -1), (1, -1)):
        point = center + 2 * a * u + 2 * b * v
        pixel = k @ point
        if pixel[2] <= 0.05:
            return None
        quad.append((float(pixel[0] / pixel[2] / width),
                     float(pixel[1] / pixel[2] / height)))
    polygon = np.asarray(quad, dtype=np.float32)
    if not cv2.isContourConvex(polygon) or abs(cv2.contourArea(polygon)) < 0.001:
        return None
    # Ordering convention shared by Canvas/WebGL and the scene validator.
    if polygon[0, 0] > polygon[1, 0]:
        quad = [quad[1], quad[0], quad[3], quad[2]]
    if not (quad[0][1] < quad[3][1] and quad[1][1] < quad[2][1]):
        return None
    return quad


def estimate_perspective(
    mask: np.ndarray,
    *,
    image_rgb: np.ndarray | None = None,
    exif_focal_px: float | None = None,
    focal_ratio: float = FOCAL_RATIO,
    camera_height_m: float = CAMERA_HEIGHT_M,
    small_floor: bool = False,
) -> PerspectiveEstimate | None:
    """Plan du sol : horizon, point de fuite, échelle — et ce que chacun vaut.

    Trois sources d'horizon, de la plus riche à la plus pauvre : les droites de
    la photo (`camera_geometry`), les deux rails du masque, le mur du fond. La
    focale vient de l'EXIF quand il la déclare, des points de fuite quand la
    photo en montre deux perpendiculaires, et d'un a priori sinon — avec
    `metric_scale_confidence` qui dit lequel des trois a servi.

    Le quadrilatère rendu est un rectangle du sol vu en perspective : ses deux
    côtés fuient vers le point de fuite, ses deux autres sont horizontaux à
    l'image. Un rectangle aligné sur l'axe de visée, donc — la rotation du
    motif se règle ensuite, librement, dans le moteur.

    Sans `image_rgb`, le comportement est celui du LOT PHOTO.1 (rails seuls),
    ce qui garde les tests de géométrie synthétique valides.
    """
    hauteur, largeur = mask.shape[:2]
    # Small Floor Proposal V1 : un sol peu visible garde sa perspective (l'horizon se lit dans les
    # droites de la photo) ; la scène reste « à vérifier » (voir build_experimental_scene).
    if mask.mean() < (MIN_COVERAGE_PROPOSAL if small_floor else MIN_COVERAGE):
        return None
    notes: list[str] = []

    colonnes = mask.any(axis=0)
    if colonnes.sum() < largeur * (0.04 if small_floor else 0.1):
        return None
    # Première rangée de sol par colonne : le bord haut, c'est-à-dire le mur
    # du fond (ou ce qui en tient lieu).
    y_top = np.where(colonnes, mask.argmax(axis=0), hauteur)
    y_top_valides = y_top[colonnes]
    far_edge_px = float(np.percentile(y_top_valides, 15))
    # Dernière rangée de sol de l'image.
    lignes = mask.any(axis=1)
    y_bas_px = int(np.max(np.nonzero(lignes)[0]))

    # --- Horizon : droites de l'image, rails du masque, ou repli ------------
    rails = _rails_vanishing_point(mask, far_edge_px, y_bas_px, notes)
    cam: CameraEstimate | None = None
    if image_rgb is not None:
        try:
            cam = estimate_camera(image_rgb, floor_mask=mask)
            notes.extend(cam.notes)
        except (cv2.error, ValueError, np.linalg.LinAlgError) as exc:
            # La lecture des droites est un bonus de mesure, jamais une
            # condition : si OpenCV refuse l'image, on retombe sur les rails.
            notes.append(f"droites illisibles ({type(exc).__name__}), rails seuls")
    horizon_px, vx_px, method, confiance, mesure = _choose_horizon(
        rails, cam, far_edge_px, largeur, hauteur, notes
    )
    vanishing: tuple[float, float] | None = (
        (vx_px / largeur, horizon_px / hauteur) if mesure else None
    )

    # Bornes de sanité. Un horizon hors de cette plage n'est pas une photo de
    # pièce prise debout.
    borne_bas = (-0.5 if cam is not None and cam.horizon_source == "lines-2vp" else 0.12) * hauteur
    borne_haut = 0.75 * hauteur
    if horizon_px < borne_bas or horizon_px > borne_haut:
        notes.append("horizon borné")
        horizon_px = float(np.clip(horizon_px, borne_bas, borne_haut))
        confiance -= 0.1

    # --- Quadrilatère : rectangle du sol dans l'axe de visée -----------------
    y_near = 1.08 * hauteur
    y_farq = max(far_edge_px - 0.004 * hauteur, horizon_px + 0.05 * hauteur)
    xnl, xnr = -0.08 * largeur, 1.08 * largeur

    # A single off-axis rail VP does not determine two orthogonal floor axes.
    # With a horizontal reference U axis, V must meet the horizon at cx;
    # otherwise the declared pinhole camera yields a sheared, rejected plane.
    # Measured rail evidence remains in the report, not a false rectangular basis.
    reference_vx = largeur / 2

    def rail(xn: float, y: float) -> float:
        return float(reference_vx + (xn - reference_vx) * (y - horizon_px) / (y_near - horizon_px))

    quad_px = [
        (rail(xnl, y_farq), y_farq),
        (rail(xnr, y_farq), y_farq),
        (xnr, y_near),
        (xnl, y_near),
    ]
    quad = [(x / largeur, y / hauteur) for x, y in quad_px]

    # --- Focale : EXIF, points de fuite, ou a priori -------------------------
    if exif_focal_px is not None and exif_focal_px > 0:
        f, focal_source, metric = float(exif_focal_px), "exif", "medium"
    elif cam is not None and cam.focal_px is not None:
        f, focal_source, metric = float(cam.focal_px), "vanishing-points", "medium"
    else:
        f, focal_source, metric = focal_prior_px(largeur, hauteur) * (focal_ratio / FOCAL_RATIO), "prior", "low"
        notes.append("focale supposée, échelle métrique indicative")

    # --- Échelle : sténopé ---------------------------------------------------
    #
    # z = f·H / d pour un point du sol à d pixels sous l'horizon. La largeur
    # ne dépend que de H ; la profondeur, et donc le rapport profondeur /
    # largeur qui comprime ou étire le motif, dépend de f. C'est pour cela
    # que la focale est mesurée quand elle peut l'être.
    d_near = y_near - horizon_px
    d_far = y_farq - horizon_px
    z_near = f * camera_height_m / d_near
    z_far = f * camera_height_m / d_far
    depth = z_far - z_near
    width = (xnr - xnl) / f * z_near
    w_m = float(np.clip(width, 1.5, 14.0))
    d_m = float(np.clip(depth, 0.8, 20.0))
    if w_m != width or d_m != depth:
        notes.append("échelle bornée")
        confiance -= 0.05
        metric = "low"

    if cam is not None and cam.selected_pair is not None:
        reference = camera_floor_reference(cam, largeur, hauteur, f, camera_height_m)
        if reference is not None:
            quad = reference
            w_m, d_m = 4.0, 4.0
            metric = "medium" if focal_source != "prior" else "low"
            assert cam.horizon is not None
            horizon_px = cam.horizon * hauteur
            vanishing = (cam.vanishing_points[cam.selected_pair[1]].x / largeur,
                         cam.vanishing_points[cam.selected_pair[1]].y / hauteur)
            method = "lines-vp"
            confiance = cam.horizon_confidence
            notes = [n for n in notes if n != "échelle bornée"]
            notes.append("plan métrique de référence 4×4 m, pas les dimensions de la pièce")

    # --- Plausibilité : la géométrie obtenue est-elle celle d'une pièce ? ----
    rapport = d_m / w_m
    d_mid = 0.5 * (d_near + d_far)
    plausibility: dict[str, Any] = {
        "depthOverWidth": round(rapport, 2),
        "projectedPlankWidthPx": {
            "near": round(_projected_plank_px(hauteur - horizon_px, camera_height_m), 1),
            "mid": round(_projected_plank_px(d_mid, camera_height_m), 1),
            "far": round(_projected_plank_px(d_far, camera_height_m), 1),
        },
        "referencePlankM": REFERENCE_PLANK_M,
        "ok": True,
    }
    if method == "lines-vp" and cam is not None and cam.selected_pair is not None:
        # The square is a reference frame: its aspect ratio says nothing about
        # room plausibility. Measure actual projected metric widths instead.
        corners = np.asarray(quad, np.float32) * np.array([largeur, hauteur])
        ground = np.array([[0, 0], [w_m, 0], [w_m, d_m], [0, d_m]], np.float32)
        forward = cv2.getPerspectiveTransform(ground, corners.astype(np.float32))
        inverse = np.linalg.inv(forward)
        samples = {}
        for name, y in (("near", 0.95 * hauteur), ("mid", (far_edge_px + hauteur) / 2),
                        ("far", far_edge_px + 0.02 * hauteur)):
            ray = inverse @ np.array([largeur / 2, y, 1.])
            uv = ray[:2] / ray[2]
            origin = forward @ np.array([*uv, 1.])
            widths = {}
            for mm in (92, 150, 190):
                shifted = forward @ np.array([uv[0], uv[1] + mm / 1000, 1.])
                widths[str(mm)] = round(float(np.linalg.norm(
                    shifted[:2] / shifted[2] - origin[:2] / origin[2])), 1)
            samples[name] = widths
        plausibility["metricReferenceOnly"] = True
        plausibility["projectedWidthsPx"] = samples
        plausibility["projectedPlankWidthPx"] = {name: values["92"]
                                                for name, values in samples.items()}
        plausibility["ok"] = all(math.isfinite(v) and v > 0
                                 for values in samples.values() for v in values.values())
        if samples["near"]["92"] < MIN_NEAR_PLANK_PX:
            plausibility["ok"] = False

    if (not plausibility.get("metricReferenceOnly")
            and (rapport > DEPTH_OVER_WIDTH_MAX or rapport < 0.2)):
        plausibility["ok"] = False
        notes.append(f"rapport profondeur/largeur {rapport:.1f} hors d'une pièce ordinaire")
        confiance -= 0.1
        metric = "low"
    if plausibility["projectedPlankWidthPx"]["far"] < 1.5:
        notes.append("lame de référence sous 1,5 px au fond : motif illisible là-bas")

    # Complete, inspectable candidate planes; never derive metric certainty
    # from the score. Heights and the 4m reference are explicit assumptions.
    candidates = []
    if cam is not None:
        strong = [p for p in cam.vanishing_points
                  if p.support >= .8 and p.count >= 4]
        for index, item in enumerate(cam.hypotheses):
            pair = (cam.vanishing_points.index(strong[item["a"]]),
                    cam.vanishing_points.index(strong[item["b"]]))
            candidate_cam = replace(cam, selected_pair=pair, horizon=item["horizon"])
            plane = (camera_floor_reference(candidate_cam, largeur, hauteur,
                                            item["focalPx"], camera_height_m)
                     if item["valid"] else None)
            candidates.append({**item, "id": f"pair-{index}", "vp": pair,
                               "floorPlane": plane, "referenceMeters": [4., 4.],
                               "scaleMeasured": False,
                               "chosen": pair == cam.selected_pair})
    if not any(c["chosen"] for c in candidates):
        candidates.append({"id": "conservative-fallback", "chosen": True,
                           "score": confiance, "horizon": horizon_px/hauteur,
                           "focalPx": f, "floorPlane": quad,
                           "referenceMeters": [w_m, d_m], "scaleMeasured": False,
                           "reason": "weak wall evidence; estimated placement retained"})
    plausibility["geometryCandidates"] = candidates
    plausibility["chosenCandidate"] = next(c["id"] for c in candidates if c["chosen"])

    return PerspectiveEstimate(
        horizon=horizon_px / hauteur,
        vanishing=vanishing,
        method=method,
        far_edge=far_edge_px / hauteur,
        quad=quad,
        meters=(round(w_m, 2), round(d_m, 2)),
        focal_px=round(f, 1),
        camera_height_m=camera_height_m,
        confidence=float(np.clip(confiance, 0.0, 1.0)),
        notes=notes,
        focal_source=focal_source,
        metric_scale_confidence=metric,
        plausibility=plausibility,
        camera=(
            {
                "horizon": None if cam.horizon is None else round(cam.horizon, 4),
                "horizonSource": cam.horizon_source,
                "horizonConfidence": round(cam.horizon_confidence, 2),
                "focalPx": None if cam.focal_px is None else round(cam.focal_px, 1),
                "segments": cam.segments,
                "selectedPair": cam.selected_pair,
                "hypotheses": cam.hypotheses,
                "vanishingPoints": [p.as_dict(largeur, hauteur) for p in cam.vanishing_points],
            }
            if cam is not None
            else {}
        ),
    )


# ---------------------------------------------------------------------------
# 3. Contours, tapis, confiance
# ---------------------------------------------------------------------------


def _normaliser(contour: np.ndarray, largeur: int, hauteur: int) -> list[Point]:
    return [
        Point(x=float(p[0][0]) / (largeur - 1), y=float(p[0][1]) / (hauteur - 1)) for p in contour
    ]


def mask_zones(
    mask: np.ndarray, *, epsilon_ratio: float = 0.0015, max_zones: int = 3, min_area: float = .01
) -> list[tuple[list[Point], list[list[Point]]]]:
    """Composantes extérieures du sol, chacune avec ses trous.

    Plusieurs zones quand le sol visible est coupé en morceaux — un canapé au
    milieu, une porte ouverte. Elles partagent toutes le même plan : c'est le
    même sol, vu en plusieurs fois.
    """
    del epsilon_ratio  # Pixel cells are exact; retained for API compatibility.
    # SceneData fractions address image edges (x/width), not pixel centres.
    # Keep the existing component/zone limits without simplifying occupied cells.
    return [(outer,holes) for outer,holes,area in cell_polygons(mask)
            if area >= mask.size * min_area][:max_zones]


def rug_occluders(
    labels: np.ndarray | None, *, min_ratio: float = 0.002,
    floor_mask: np.ndarray | None = None,
) -> list[Occluder]:
    """Tapis vus par la sémantique ADE20K — **signal non validé**.

    Le corpus officiel ne contient aucun tapis : rien ici n'a été mesuré
    contre une vérité. On s'en sert parce que la classe existe et que c'est
    mieux que de peindre par-dessus un tapis, pas parce qu'on sait qu'elle est
    juste.
    """
    if labels is None:
        return []
    tapis = labels == ADE20K_RUG
    if floor_mask is not None and floor_mask.shape == tapis.shape:
        tapis &= ~floor_mask
    if not tapis.any():
        return []
    hauteur, largeur = tapis.shape[:2]
    contours, _ = cv2.findContours(
        tapis.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )
    occ: list[Occluder] = []
    for n, c in enumerate(contours):
        if cv2.contourArea(c) < tapis.size * min_ratio:
            continue
        poly = _normaliser(
            cv2.approxPolyDP(c, min(0.5, 0.002 * max(largeur, hauteur)), True), largeur, hauteur
        )
        if len(poly) < 3:
            continue
        occ.append(
            Occluder(
                id=f"rug-{n + 1}",
                label="Tapis (expérimental)",
                kind="rug",
                polygon=poly,
                depth=0.6,
                casts_shadow=False,
                feather=0.002,
            )
        )
    return occ


# Indices de la configuration ADE20K du modèle local ; aucune nouvelle inférence.
SEMANTIC_OCCLUDERS = {
    7: "Lit", 10: "Meuble", 15: "Table", 19: "Chaise", 23: "Canapé",
    30: "Fauteuil", 64: "Table basse", 75: "Chaise de bureau", 146: "Radiateur",
}


def furniture_occluders(
    labels: np.ndarray | None, *, floor_mask: np.ndarray | None = None,
) -> list[Occluder]:
    """Protection sémantique additive, avec ouvertures entre les pieds."""
    if labels is None:
        return []
    height, width = labels.shape[:2]
    result: list[Occluder] = []
    for label_id, name in SEMANTIC_OCCLUDERS.items():
        mask = (labels == label_id).astype(np.uint8)
        if floor_mask is not None and floor_mask.shape == mask.shape:
            mask[floor_mask] = 0
        contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        if hierarchy is None:
            continue
        for i, contour in enumerate(contours):
            if hierarchy[0][i][3] != -1 or cv2.contourArea(contour) < mask.size * 0.00025:
                continue
            epsilon = max(0.5, min(width, height) * 0.0008)
            polygon = _normaliser(cv2.approxPolyDP(contour, epsilon, True), width, height)
            if len(polygon) < 3:
                continue
            holes: list[list[Point]] = []
            child = int(hierarchy[0][i][2])
            while child != -1:
                hole = _normaliser(
                    cv2.approxPolyDP(contours[child], epsilon, True), width, height
                )
                if len(hole) >= 3:
                    holes.append(hole)
                child = int(hierarchy[0][child][0])
            result.append(Occluder(
                id=f"object-{label_id}-{i}", label=f"{name} (expérimental)", kind="furniture",
                polygon=polygon, holes=holes, casts_shadow=False, feather=0.0008,
            ))
    return result


def scene_confidence(persp: PerspectiveEstimate, mask: np.ndarray) -> float:
    """Une confiance qui descend quand quelque chose cloche, jamais l'inverse."""
    c = persp.confidence
    couverture = float(mask.mean())
    if couverture < 0.08:
        c *= 0.6
    elif couverture > 0.65:
        c *= 0.7
    nb, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    grosses = sum(1 for i in range(1, nb) if stats[i, cv2.CC_STAT_AREA] >= mask.size * 0.005)
    if grosses > 4:
        c *= 0.85
    # Un sol dont le bord haut est dans le tiers inférieur de l'image : on ne
    # voit presque rien de la pièce. Quand l'horizon ne vient que du masque
    # (rails, ou mur du fond), la perspective est alors mal contrainte et la
    # confiance baisse franchement. Quand il vient des droites de l'image
    # (LOT PHOTO.2), la contrainte est ailleurs que dans le sol : un petit sol
    # visible reste un petit sol, mais sa fuite est mesurée — la baisse est
    # légère, et dit seulement qu'on voit peu de pièce.
    if persp.far_edge > 0.7:
        c *= 0.95 if persp.method == "lines-vp" else 0.8
    return float(np.clip(c, 0.0, 1.0))


# ---------------------------------------------------------------------------
# 4. Décision d'auto-rendu — MISSION STABILISATION
# ---------------------------------------------------------------------------

#: Problèmes qui interdisent l'auto-rendu, quelle que soit la confiance. Chacun
#: décrit une scène que le moteur rendrait FAUSSE — ou ne rendrait pas du tout.
BLOCKING_CHECKS = (
    "non_finite",
    "degenerate_plane",
    "horizon_below_floor",
    "horizon_out_of_frame",
    "non_positive_meters",
    "degenerate_zone",
    "zone_outside_image",
    "geometry_implausible",
    "plank_microscopic",
    "floor_touches_top",
    "fragmented_floor",
    "refiner_rewrote_mask",
)

#: Largeur projetée minimale d'une lame de 92 mm AU PREMIER PLAN, en pixels de
#: l'image analysée. Sous ce seuil, le motif est illisible là même où il devrait
#: être le plus grand : la projection est incohérente, pas seulement l'échelle.
MIN_NEAR_PLANK_PX = 6.0


def _finite(*valeurs: float) -> bool:
    return all(math.isfinite(v) for v in valeurs)


def validate_scene(
    scene: SceneData,
    persp: PerspectiveEstimate,
    raw_mask: np.ndarray,
    refined_mask: np.ndarray,
) -> dict[str, bool]:
    """Contrôles d'une scène AVANT tout rendu automatique.

    Rend `{code: échoué}` pour chaque contrôle. Tous sont généraux : ils lisent
    la scène, le masque et la perspective — jamais le nom d'une photo.
    """
    checks: dict[str, bool] = {}
    plan = scene.planes["sol"]
    coords = [v for p in plan.quad for v in (p.x, p.y)]
    zone_pts = [(p.x, p.y) for z in scene.floor_zones for p in z.mask.polygon]
    trous = [(p.x, p.y) for z in scene.floor_zones for t in z.mask.holes for p in t]
    checks["non_finite"] = not _finite(
        *coords,
        persp.horizon,
        plan.meters.width,
        plan.meters.depth,
        *[v for xy in zone_pts + trous for v in xy],
    )
    if checks["non_finite"]:
        return checks

    # Homographie : quadrilatère convexe, d'aire non nulle, coins dans l'ordre
    # fond-gauche, fond-droite, proche-droite, proche-gauche.
    quad = np.array([[p.x, p.y] for p in plan.quad], dtype=np.float32)
    aire = float(cv2.contourArea(quad))
    carre = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=np.float32)
    det = float(np.linalg.det(cv2.getPerspectiveTransform(carre, quad)))
    checks["degenerate_plane"] = (
        aire < 1e-3
        or not bool(cv2.isContourConvex(quad.reshape(-1, 1, 2)))
        or abs(det) < 1e-9
        or not (quad[0, 1] < quad[3, 1] and quad[1, 1] < quad[2, 1])
    )
    checks["horizon_below_floor"] = not persp.horizon < float(min(quad[0, 1], quad[1, 1]))
    checks["horizon_out_of_frame"] = not (-0.5 <= persp.horizon <= 0.85)
    checks["non_positive_meters"] = plan.meters.width <= 0 or plan.meters.depth <= 0

    degenerees = 0
    for z in scene.floor_zones:
        poly = np.array([[p.x, p.y] for p in z.mask.polygon], dtype=np.float32)
        if len(poly) < 3 or float(cv2.contourArea(poly)) < 0.005:
            degenerees += 1
    checks["degenerate_zone"] = degenerees == len(scene.floor_zones)
    checks["zone_outside_image"] = any(
        not (-0.01 <= x <= 1.01 and -0.01 <= y <= 1.01) for x, y in zone_pts
    )

    pl = persp.plausibility or {}
    checks["geometry_implausible"] = pl.get("ok") is False
    pw = pl.get("projectedPlankWidthPx") or {}
    checks["plank_microscopic"] = float(pw.get("near", MIN_NEAR_PLANK_PX)) < MIN_NEAR_PLANK_PX

    # Frontière : un « sol » qui atteint le haut de l'image est un mur ou un
    # plafond pris pour du sol ; un sol en plus de trois grands morceaux est un
    # masque éclaté ; un raffinage qui change plus d'un quart de la surface a
    # réécrit la prédiction au lieu de la nettoyer.
    hauteur = refined_mask.shape[0]
    checks["floor_touches_top"] = bool(refined_mask[: max(1, int(0.04 * hauteur))].any())
    nb, _, stats, _ = cv2.connectedComponentsWithStats(
        refined_mask.astype(np.uint8), connectivity=8
    )
    grandes = sum(1 for i in range(1, nb) if stats[i, cv2.CC_STAT_AREA] >= refined_mask.size * 0.01)
    checks["fragmented_floor"] = grandes > 3
    brut = max(1, int(raw_mask.sum()))
    change = int(np.logical_xor(raw_mask.astype(bool), refined_mask).sum())
    checks["refiner_rewrote_mask"] = change / brut > 0.25
    return checks


def decide(
    confidence: float, min_confidence: float, checks: dict[str, bool]
) -> tuple[str, list[str]]:
    """`auto_render` seulement si la confiance ET tous les contrôles passent.

    Rend le statut et les raisons, lisibles dans `sceneProvenance.decision` :
    une scène proposée à la correction doit pouvoir dire pourquoi.
    """
    raisons = [code for code in BLOCKING_CHECKS if checks.get(code)]
    if confidence < min_confidence:
        raisons.insert(0, "low_confidence")
    return (STATUS_AUTO if not raisons else STATUS_ADJUST), raisons


# ---------------------------------------------------------------------------
# 5. Assemblage
# ---------------------------------------------------------------------------


@dataclass
class ExperimentalScene:
    """Ce que le pipeline renvoie dans `experimental.floor`."""

    scene: SceneData | None
    status: str
    confidence: float | None
    perspective: dict[str, Any]
    rug: dict[str, Any]
    provenance: dict[str, Any]
    geometry: PerspectiveEstimate | None = None


def _released_floor(
    image_rgb: np.ndarray,
    support: np.ndarray,
    seeds: np.ndarray,
    released: np.ndarray,
    raffine: np.ndarray,
    local_envelope: bool,
    occupied: np.ndarray,
    junction_step: bool = False,
) -> tuple[np.ndarray, int]:
    """Thick Object Floor Priority V1: refined floor uncovered by the released seeds.

    Returns only pixels that are currently `occupied` (object) in the main pass.

    The photo refiners are re-run on crops around the released pixels only (at the scales of
    the full photo, so a crop behaves like the full photo locally); only pixels within reach
    of a release and inside the refined floor mask can be returned.
    """
    shape = released.shape
    radius = max(8, min(24, round(max(shape) / 64)))
    margin = 4 * radius
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * margin + 1, 2 * margin + 1))
    reach = cv2.dilate(released.astype(np.uint8), kernel) > 0
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(reach.astype(np.uint8), 8)
    floor = np.asarray(raffine, bool)
    uncovered = np.zeros(shape, bool)
    windows = 0
    height, width = shape
    for index in range(1, count):
        x, y, w, h = (int(v) for v in stats[index, :4])
        x0, y0 = max(0, x - margin), max(0, y - margin)
        x1, y1 = min(width, x + w + margin), min(height, y + h + margin)
        window = (slice(y0, y1), slice(x0, x1))
        domain = np.ascontiguousarray(support[window])
        if not domain.any():
            continue
        crop = np.ascontiguousarray(image_rgb[window])
        local_seeds = np.ascontiguousarray(seeds[window])
        visible = refine_photo_mask(crop, domain, local_seeds, convex_envelope=not local_envelope,
                                    reference_shape=shape, junction_step=junction_step).visible_floor
        refined_seeds = local_seeds.copy()
        refined_seeds[domain] = ~visible[domain]
        objects = understand_foreground(crop, domain, refined_seeds, reference_shape=shape).mask
        uncovered[window] |= domain & ~objects & reach[window] & floor[window]
        windows += 1
    return uncovered & np.asarray(occupied, bool), windows


def build_experimental_scene(
    mask: np.ndarray,
    width: int,
    height: int,
    *,
    labels: np.ndarray | None = None,
    candidate: str = "inconnu",
    min_confidence: float = 0.55,
    image_rgb: np.ndarray | None = None,
    exif_focal_35mm: float | None = None,
    floor_confidence: float | None = None,
    quality_pass: bool = True,
    stable_perspective: PerspectiveEstimate | None = None,
    placement_v1: bool | None = None,
    room_layouts: list[Any] | None = None,
    object_votes: np.ndarray | None = None,
    realism_v1: bool | None = None,
) -> ExperimentalScene:
    """Masque → scène expérimentale, statut et confiance.

    Trois issues, et les trois sont honnêtes :

    * `no_floor` : trop peu de sol ou aucune géométrie possible — pas de scène,
      le front dit qu'il faut ajuster ;
    * `needs_manual_adjustment` : une scène existe mais la confiance est sous
      le seuil — le front la montre comme proposition, pas comme résultat ;
    * `auto_render` : scène et confiance suffisante — le parquet se pose, et
      reste corrigible.

    `image_rgb` permet de lire l'horizon et la focale dans les droites de la
    photo (LOT PHOTO.2) ; sans lui, la géométrie vient du masque seul.
    `exif_focal_35mm` est l'équivalent 35 mm déclaré par l'appareil, quand la
    photo le porte : c'est la seule focale réellement mesurée dont on dispose.
    """
    provenance: dict[str, Any] = {
        "pipeline": "Scene Understanding V3 — semantic layout / foreground / metric floor",
        "candidate": candidate,
        "modelSelected": False,
        "refiner": "BoundaryRefiner: local edges + lines + floor-side color + protected holes",
        "finalFloorBoundary": "physical floorZones envelope minus independent occluder matte",
        "perspective": None,
        "horizonSources": "droites de l'image (points de fuite) > rails du masque > mur du fond",
        "focalSources": f"EXIF 35 mm > deux points de fuite > a priori {FOCAL_RATIO} × largeur",
        "cameraHeightAssumption": f"{CAMERA_HEIGHT_M} m (toujours supposée)",
        "disclaimer": (
            "EXPERIMENTAL — scène dérivée d'une segmentation exploratoire ; "
            "échelle métrique indicative, voir metricScaleConfidence ; aucun modèle retenu"
        ),
    }
    rug: dict[str, Any] = {
        "status": "EXPERIMENTAL / UNVALIDATED",
        "present": False,
        "areaRatio": 0.0,
    }

    stage_start = time.perf_counter()
    measured: dict[str, float] = {}
    provenance["timingsMs"] = measured
    provenance["sceneQuality"] = {
        "decision": "MANUAL_REQUIRED", "imageQuality": None, "floorQuality": floor_confidence,
        "boundaryQuality": None, "layoutQuality": None, "cameraQuality": None,
        "scaleQuality": None, "foregroundQuality": None, "illuminationQuality": None,
    }
    raffine = refine_mask(mask, image_rgb=image_rgb if quality_pass else None)
    measured["FloorMaskRefiner"] = round((time.perf_counter() - stage_start) * 1000, 3)
    stage_start = time.perf_counter()
    from app.core.config import get_settings as _sf_settings

    small_floor = (bool(getattr(_sf_settings(), "small_floor_proposal_v1", False))
                   and MIN_COVERAGE_PROPOSAL <= raffine.mean() < MIN_COVERAGE)
    if raffine.mean() < MIN_COVERAGE and not small_floor:
        return ExperimentalScene(None, STATUS_NONE, None, {"method": None}, rug, provenance)
    if small_floor:
        provenance["smallFloorProposal"] = {"coverage": round(float(raffine.mean()), 4),
                                            "minCoverage": MIN_COVERAGE}

    layout = estimate_room_layout(raffine, labels)
    measured["RoomLayoutEstimator"] = round((time.perf_counter() - stage_start) * 1000, 3)
    provenance["roomLayout"] = layout.report
    stage_start = time.perf_counter()
    persp = stable_perspective or estimate_perspective(
        layout.support,
        image_rgb=image_rgb,
        exif_focal_px=focal_from_exif_35mm(exif_focal_35mm, width, height),
        small_floor=small_floor,
    )
    measured["camera_geometry"] = round((time.perf_counter() - stage_start) * 1000, 3)
    stage_start = time.perf_counter()
    if persp is None:
        return ExperimentalScene(None, STATUS_NONE, None, {"method": None}, rug, provenance)
    if placement_v1 is None:
        from app.core.config import get_settings

        placement_v1 = bool(getattr(get_settings(), "placement_engine_v1", False))
    # Placement Engine V1: once per photo. Rebuilds reuse `stable_perspective` (no new analysis).
    if placement_v1 and stable_perspective is None and image_rgb is not None:
        from app.services.placement_engine import apply_to_perspective

        exif_px = focal_from_exif_35mm(exif_focal_35mm, width, height)
        persp = apply_to_perspective(
            persp, image_rgb, layout.support, labels, layouts=room_layouts,
            focal_prior=exif_px or focal_prior_px(width, height),
            focal_prior_source="exif" if exif_px else "prior",
        )
        measured["placementEngineV1"] = round((time.perf_counter() - stage_start) * 1000, 3)
        stage_start = time.perf_counter()

    # Small Floor Proposal V1 : les petites zones de sol réel sont gardées (même seuil que l'entrée).
    zones = mask_zones(raffine, min_area=MIN_COVERAGE_PROPOSAL / 2 if small_floor else .01)
    if not zones:
        return ExperimentalScene(None, STATUS_NONE, None, {"method": persp.method}, rug, provenance)

    measured["mask_zones"] = round((time.perf_counter() - stage_start) * 1000, 3)
    stage_start = time.perf_counter()
    confiance = scene_confidence(persp, raffine)
    from app.core.config import get_settings as _fp_settings

    floor_priority = bool(getattr(_fp_settings(), "thick_object_floor_priority_v1", False))
    foreground = build_foreground(labels, raffine, None, serialize=False)
    # Thick Object Floor Priority V1 (flag): label seeds of thick soft objects (sofa, rug,
    # ottoman...) that overflow onto the high-resolution floor are released. The main pass
    # below is UNCHANGED (original seeds); a second pass with the released seeds runs only in
    # windows around the released pixels, and only refined floor it uncovers there is added.
    # So the release can uncover floor, never hide floor nor paint outside the floor mask,
    # and costs nothing when the release is negligible (< 0.02 % of the photo).
    released = np.zeros_like(foreground.refined)
    candidate = None
    if floor_priority:
        soft_bands = bool(getattr(_fp_settings(), "soft_object_band_release_v1", False))
        candidate = build_foreground(labels, raffine, None, serialize=False, floor_priority=True,
                                     soft_bands=soft_bands)
        released = foreground.refined & ~candidate.refined
        if np.count_nonzero(released) < 0.0002 * released.size:
            released[:] = False
    source_foreground = foreground.refined.copy()
    foreground_quality = None
    visible = layout.support & ~foreground.refined
    if quality_pass and image_rgb is not None:
        from app.core.config import get_settings as _settings

        local_envelope = bool(getattr(_settings(), "photo_refiner_local_envelope_v1", False))
        junction_step = bool(getattr(_settings(), "photo_refiner_junction_step_v1", False))
        enclosed = bool(getattr(_settings(), "enclosed_floor_release_v1", False))
        model_floor = (labels == ADE20K_FLOOR
                       if enclosed and labels is not None and labels.shape == layout.support.shape
                       else None)
        refinement = refine_photo_mask(image_rgb, layout.support, foreground.refined,
                                       convex_envelope=not local_envelope,
                                       junction_step=junction_step, model_floor=model_floor)
        visible = refinement.visible_floor
        provenance["foregroundRefinement"] = {
            "radiusPx": refinement.radius_px, "changedPixels": refinement.changed_pixels,
            "instancesRefined": refinement.instances_refined,
            "localEnvelopeV1": local_envelope,
            **({"junctionStepV1": True} if junction_step else {}),
            **({"enclosedFloorReleaseV1": True} if model_floor is not None else {}),
            "inputResolution": [width, height], "newInference": False,
        }
    if quality_pass and image_rgb is not None:
        source_foreground[layout.support] = ~visible[layout.support]
        from app.core.config import get_settings as _ml_settings

        if (bool(getattr(_ml_settings(), "mislabeled_floor_release_v1", False))
                and labels is not None and labels.shape == visible.shape):
            from app.services.mislabeled_floor import release_mislabeled_floor

            t_ml = time.perf_counter()
            mislabeled, ml_report = release_mislabeled_floor(
                image_rgb, layout.support, visible, labels)
            source_foreground &= ~mislabeled
            visible = visible | mislabeled
            # Released floor may lie outside the support (recompressed copy): extend it, or
            # the final `support & ~foreground` would clip it away again.
            layout.support = layout.support | mislabeled
            layout.envelope = (layout.envelope.astype(bool) | mislabeled).astype(layout.envelope.dtype)
            provenance["mislabeledFloorRelease"] = {
                "releasedPixels": int(mislabeled.sum()), "components": ml_report,
                "ms": round((time.perf_counter() - t_ml) * 1000, 1),
            }
        if (bool(getattr(_ml_settings(), "edge_rug_release_v1", False))
                and labels is not None and labels.shape == visible.shape):
            from app.services.mislabeled_floor import release_edge_rug

            edge_rug, er_report = release_edge_rug(layout.support, visible, labels)
            source_foreground &= ~edge_rug
            visible = visible | edge_rug
            # Released floor may lie outside the support (recompressed copy): extend it, or
            # the final `support & ~foreground` would clip it away again.
            layout.support = layout.support | edge_rug
            layout.envelope = (layout.envelope.astype(bool) | edge_rug).astype(layout.envelope.dtype)
            provenance["edgeRugRelease"] = {"releasedPixels": int(edge_rug.sum()), "components": er_report}
        if (bool(getattr(_ml_settings(), "shadowed_floor_release_v1", False))
                and labels is not None and labels.shape == visible.shape):
            from app.services.mislabeled_floor import release_shadowed_floor

            shadowed, sh_report = release_shadowed_floor(image_rgb, layout.support, visible, labels)
            source_foreground &= ~shadowed
            visible = visible | shadowed
            layout.support = layout.support | shadowed
            layout.envelope = (layout.envelope.astype(bool) | shadowed).astype(layout.envelope.dtype)
            provenance["shadowedFloorRelease"] = {"releasedPixels": int(shadowed.sum()), "components": sh_report}
        understanding = understand_foreground(image_rgb, layout.support, source_foreground)
        source_foreground = understanding.mask
        if released.any() and candidate is not None:
            t_fp = time.perf_counter()
            uncovered, windows = _released_floor(image_rgb, layout.support, candidate.refined,
                                                 released, raffine, local_envelope,
                                                 source_foreground, junction_step)
            source_foreground = source_foreground & ~uncovered
            provenance["thickObjectFloorPriority"] = {
                "releasedPixels": int(released.sum()),
                "uncoveredPixels": int(uncovered.sum()),
                "windows": windows,
                "ms": round((time.perf_counter() - t_fp) * 1000, 1),
            }
        visible = layout.support & ~source_foreground
        foreground_quality = understanding.report["foregroundQuality"]
        # Foreground Evidence V1 (flag, via object_votes): object evidence of fine tiles that the
        # floor post-processing discarded; localisation by the model, shape by the photo.
        if object_votes is not None and object_votes.shape == source_foreground.shape:
            from app.services.foreground_evidence import recover_foreground

            semantic = (np.take(_OBJ_LOOKUP, labels.astype(np.int32), mode="clip")
                        if labels is not None and labels.shape == source_foreground.shape
                        else np.zeros_like(source_foreground))
            added, ev_report = recover_foreground(
                image_rgb, layout.support, semantic, source_foreground, object_votes)
            source_foreground = source_foreground | added
            visible = layout.support & ~source_foreground
            provenance["foregroundEvidence"] = ev_report
        if (bool(getattr(_ml_settings(), "floor_speck_release_v1", False))
                and labels is not None and labels.shape == source_foreground.shape):
            from app.services.mislabeled_floor import release_floor_specks

            specks, sp_report = release_floor_specks(image_rgb, layout.support, source_foreground, labels)
            source_foreground = source_foreground & ~specks
            visible = layout.support & ~source_foreground
            provenance["floorSpeckRelease"] = sp_report
        provenance["foregroundUnderstanding"] = understanding.report
        measured.update({"foregroundV5_" + key: value
                         for key, value in understanding.report["timingsMs"].items()})
    # Floor Mask Coherence V1 (flag, signal only): semantic floor that is NOT painted,
    # relative to the painted floor. Removes nothing, does not touch H nor the gate.
    from app.services.floor_mask_coherence import coherence_enabled as _mc_enabled

    if _mc_enabled():
        from app.services.floor_mask_coherence import assess_floor_mask_coherence

        # Raw model floor (top1 == ADE20K floor) when labels match; else the semantic mask.
        if labels is not None and labels.shape == visible.shape:
            _sem = np.asarray(labels) == 3
        elif labels is not None:
            _sem = cv2.resize((np.asarray(labels) == 3).astype(np.uint8),
                              (visible.shape[1], visible.shape[0]),
                              interpolation=cv2.INTER_NEAREST) > 0
        else:
            _sem = np.asarray(mask, dtype=bool)
        if _sem.shape == visible.shape:
            _mc = assess_floor_mask_coherence(_sem, visible)
            provenance["floorMaskQuality"] = _mc
            measured["floorMaskCoherence"] = _mc.get("elapsedMs", 0.0)
    # A single physical plane continues behind objects; precise visibility
    # lives in a separate matte, including unknown structural exclusions.
    rug_pixels = (labels == ADE20K_RUG) if labels is not None else np.zeros_like(visible)
    blocked = ~visible
    foreground.objects = (
        polygons(blocked & ~layout.support, kind="fixture", prefix="structural")
        + polygons(source_foreground & rug_pixels, kind="rug", prefix="rug")
        + polygons(source_foreground & ~rug_pixels,
                   kind="furniture", prefix="foreground")
    )
    foreground.refined = blocked & layout.support
    zones = [(outer, []) for outer, _holes, _area in cell_polygons(layout.envelope)]
    measured["highResolutionForeground"] = round((time.perf_counter() - stage_start) * 1000, 3)
    occluders = foreground.objects
    rug_masks = [obj for obj in occluders if obj.kind == "rug"]
    furniture_masks = [obj for obj in occluders if obj.kind == "furniture"]
    measured.update(foreground.timings_ms)
    provenance["occluders"] = {"rugs": len(rug_masks), "furniture": len(furniture_masks),
                              "maskOpenings": sum(o.kind == "mask-opening" for o in occluders),
                              "source": "existing semantic output + refined mask openings",
                              "floorMask": "floorZones outer polygons",
                              "occluderMask": "independent foreground polygons, minimal AA"}
    if labels is not None:
        part = float((labels == ADE20K_RUG).mean())
        rug.update({"present": bool(rug_masks), "areaRatio": round(part, 4)})

    measured["occlusion"] = round((time.perf_counter() - stage_start) * 1000, 3)
    stage_start = time.perf_counter()
    plan = Plane(
        quad=[Point(x=x, y=y) for x, y in persp.quad],
        meters=Meters(width=persp.meters[0], depth=persp.meters[1]),
    )
    floor_zones = [
        FloorZone(
            id=f"sol-{n + 1}",
            label="Sol détecté" if n == 0 else f"Sol détecté ({n + 1})",
            surface_id="sol",
            plane_ref="sol",
            order=n,
            confidence=confiance,
            mask=Mask(polygon=ext, holes=[]),
        )
        for n, (ext, _trous) in enumerate(zones)
    ]
    selected = persp.camera.get("selectedPair")
    measured_points = persp.camera.get("vanishingPoints", [])
    camera_points = ([VanishingPoint(x=measured_points[i]["x"], y=measured_points[i]["y"],
                                    weight=min(1., measured_points[i]["support"] / 3),
                                    role=f"floor-{axis}")
                      for axis, i in zip(("u", "v"), selected, strict=True)]
                     if selected is not None else
                     [VanishingPoint(x=persp.vanishing[0], y=persp.vanishing[1],
                                     weight=1., role="rails-sol")] if persp.vanishing else [])
    camera = Camera(
        focal_px=persp.focal_px,
        horizon=round(persp.horizon, 4),
        vanishing_points=camera_points,
        fov_deg=round(math.degrees(2 * math.atan(width / (2 * persp.focal_px))), 1),
        height_m=persp.camera_height_m,
    )
    warnings = ["experimental_scene", f"perspective_{persp.method}"] + [
        "scale_assumed",
    ]
    if confiance < min_confidence:
        warnings.append("low_confidence")

    scene = SceneData(
        id="photo",
        label="Ma pièce",
        source="ai",
        confidence=round(confiance, 3),
        image=ImageRef(width=width, height=height, alt="Photo importée"),
        camera=camera,
        surfaces=[Surface(id="sol", label="Sol", continuous=True)],
        planes={"sol": plan},
        floor_zones=floor_zones,
        occluders=occluders,
        # Flou un peu plus large que le défaut des scènes calibrées : on ne
        # sait rien de l'ancien revêtement, et un joint ou une veine de
        # l'ancien sol qui réapparaîtrait sous le nouveau est le défaut le
        # plus visible. 0,045 contre 0,035 : mesuré sur le séjour, cela coûte
        # un peu de modelé et retire le fantôme des anciennes lames.
        # `exposure` 0,25 au lieu du 0,55 des pièces calibrées — LOT PHOTO.2.
        # L'ancrage rapproche la clarté du parquet de celle de l'ancien sol.
        # Sur une pièce calibrée, on sait ce qu'était ce sol ; ici non, et un
        # sol foncé l'est par sa MATIÈRE, pas par la lumière. Mesuré sur la
        # petite pièce : un chêne miel tombait à 62 % de sa clarté et se lisait
        # kaki à côté d'une photo orangée, alors que sa teinte était juste
        # (rendu 125/97/53, matière 191/146/92, même rapport R/G).
        light=Light(
            kind="photo-luma",
            strength=1.0,
            blur_radius=0.045,
            ambient=0.22,
            tint=0.5,
            contact=0.4,
            exposure=0.25,
        ),
        warnings=warnings,
    )
    if placement_v1 and persp.camera.get("floorPlacement"):
        scene.floor_placement = persp.camera["floorPlacement"]
        # Mask Quality Veto V1 (flag, presentation only): LOW mask coherence of THIS pass
        # -> MANUAL_RECOMMENDED (proposal shown as a draft). Same rule on fast and quality passes;
        # the fast scene (mask not refined, quality unverified) is never presented as AUTO.
        from app.services.floor_mask_coherence import veto_enabled as _veto_enabled

        if _veto_enabled():
            from app.services.floor_mask_coherence import mask_quality_veto

            scene.floor_placement, provenance["maskQualityVeto"] = mask_quality_veto(
                scene.floor_placement, provenance.get("floorMaskQuality"),
                verified_pass=quality_pass)
    from app.core.config import get_settings as _settings

    if _settings().fine_occlusion_v1:
        scene.occlusion_policy = "fine-v1"
    if _settings().foreground_seed_recovery_v1:
        scene.seed_recovery_policy = "v1"
    if _settings().occlusion_halo_v1:
        scene.occlusion_halo_policy = "v1"
    if _settings().seed_decontamination_v1:
        scene.seed_decontamination_policy = "v1"
    if image_rgb is not None:
        lighting_started = time.perf_counter()
        lighting_mask = layout.envelope.astype(np.float32)
        layers = build_lighting_layers(
            np.ascontiguousarray(image_rgb[:, :, ::-1]), lighting_mask,
            blocked.astype(np.float32),
        )
        scene.light.light_layer = encode_lighting_layers(layers, lighting_mask)
        measured["lightingLayerV4"] = round((time.perf_counter() - lighting_started) * 1000, 3)
        if realism_v1 is None:
            from app.core.config import get_settings

            realism_v1 = bool(getattr(get_settings(), "renderer_realism_v1", False))
        # Photometric maps: quality pass only (the scene the user keeps), once per photo.
        if realism_v1 and quality_pass:
            from app.core.config import get_settings
            from app.services.realism_maps import (
                compute_realism_maps,
                encode_realism_maps,
                material_response_marker,
            )

            realism_started = time.perf_counter()
            try:
                maps = compute_realism_maps(
                    np.ascontiguousarray(image_rgb[:, :, ::-1]), layout.envelope, blocked,
                    separation=bool(getattr(get_settings(), "specular_separation_v1", False)),
                )
                scene.light.realism_v1 = encode_realism_maps(maps)
                if getattr(get_settings(), "material_response_v1", False):
                    scene.light.material_response_v1 = material_response_marker(
                        product_finish=bool(getattr(get_settings(), "material_finish_v1", False)),
                        material_assets=bool(getattr(get_settings(), "material_assets_v1", False)))
                provenance["rendererRealismV1"] = {"status": "computed", **maps.stats}
            except ValueError as error:
                provenance["rendererRealismV1"] = {"status": "skipped", "reason": str(error)}
            measured["rendererRealismV1"] = round((time.perf_counter() - realism_started) * 1000, 3)
    provenance["perspective"] = persp.method
    provenance["focalSource"] = persp.focal_source
    perspective = {
        "method": persp.method,
        "horizon": round(persp.horizon, 4),
        "vanishingPoint": (
            {"x": round(persp.vanishing[0], 4), "y": round(persp.vanishing[1], 4)}
            if persp.vanishing
            else None
        ),
        "farEdge": round(persp.far_edge, 4),
        "metersWidth": persp.meters[0],
        "metersDepth": persp.meters[1],
        "focalPx": persp.focal_px,
        "focalSource": persp.focal_source,
        "metricScaleConfidence": persp.metric_scale_confidence,
        "plausibility": persp.plausibility,
        "camera": persp.camera,
        "notes": persp.notes,
    }
    measured["SceneData"] = round((time.perf_counter() - stage_start) * 1000, 3)
    stage_start = time.perf_counter()
    checks = validate_scene(scene, persp, mask.astype(bool), raffine)
    checks["low_visible_floor_coverage"] = image_rgb is not None and float(raffine.mean()) < .08
    status, raisons = decide(confiance, min_confidence, checks)
    measured["scene_validation"] = round((time.perf_counter() - stage_start) * 1000, 3)
    change_ratio = float(np.logical_xor(mask.astype(bool), raffine).sum()) / max(1, int(mask.sum()))
    quality = {
        "floorConfidence": floor_confidence,
        "floorConfidenceSource": ("model semantic score, not calibrated"
                                  if floor_confidence is not None else "not measured"),
        "boundaryQuality": round(max(0, 1 - change_ratio), 3),
        "boundaryQualitySource": "stability relative to the raw mask, not ground truth",
        "geometryQuality": round(persp.confidence, 3),
        "scaleQuality": (0.5 if persp.metric_scale_confidence == "low" else 0.75)
            if persp.plausibility.get("ok") else 0.0,
        "scaleQualitySource": ("projection plausibility with assumed camera height, "
                               "not measured meters"),
        "sceneDataValid": not any(checks.values()),
        # No calibrated object confidence is produced by the semantic backend.
        # Do not turn floor confidence into a false guarantee about foreground.
        "occlusionQuality": foreground_quality,
        "occlusionQualitySource": "V5 local boundary evidence; confidence uncalibrated",
        "occlusionAreaRatio": round(float(foreground.refined.mean()), 4),
    }
    if status == STATUS_AUTO and float(foreground.refined.mean()) > 0.05:
        status = "approximate_render"
        raisons.append("occlusion_confidence_unmeasured")
    if floor_confidence is not None:
        if float(raffine.mean()) < 0.08:
            status = STATUS_ADJUST
            raisons.append("low_floor_coverage")
        elif floor_confidence < 0.35:
            status = STATUS_ADJUST
            raisons.append("low_floor_confidence")
        elif not any(checks.values()) and (floor_confidence < 0.55 or confiance < min_confidence):
            status = "approximate_render"
    if (image_rgb is not None and status in (STATUS_AUTO, "approximate_render")
            and persp.metric_scale_confidence == "low"):
        status = "approximate_render"
        raisons.append("metric_scale_estimated")
    scene_quality = {
        "imageQuality": None,
        "floorQuality": floor_confidence,
        "boundaryQuality": quality["boundaryQuality"],
        "layoutQuality": layout.report["layoutConfidence"],
        "cameraQuality": persp.confidence,
        "scaleQuality": quality["scaleQuality"],
        "foregroundQuality": foreground_quality,
        "illuminationQuality": None,
    }
    gate = scene_quality_gate(scene_quality, checks=checks)
    # Existing manual decisions cannot be promoted by an incomplete score.
    if (status == STATUS_ADJUST
            and (any(checks.values()) or (floor_confidence is None and confiance < min_confidence))
            and gate.decision != "FAILED_GRACEFULLY"):
        gate.decision = "MANUAL_REQUIRED"
    status = {"AUTO_RENDER": STATUS_AUTO, "APPROXIMATE_RENDER": "approximate_render",
              "MANUAL_REQUIRED": STATUS_ADJUST, "FAILED_GRACEFULLY": STATUS_NONE}[gate.decision]
    if small_floor and status != STATUS_NONE:
        status = STATUS_ADJUST  # jamais automatique : le sol visible est trop petit pour être sûr
    raisons.extend(gate.reasons)
    provenance["sceneQuality"] = {"decision": gate.decision, **scene_quality}
    provenance["pass"] = "quality" if quality_pass else "fast"
    layout.report.update({"horizon": persp.horizon,
                          "vanishingDirections": persp.camera.get("vanishingPoints", []),
                          "cameraCandidates": persp.plausibility.get("geometryCandidates", [])})
    provenance["stageTrace"] = [
        {"stage": name, "ms": duration, "dimensions": [width, height],
         "confidence": quality.get("geometryQuality") if name == "camera_geometry" else None,
         "decision": status, "warnings": raisons}
        for name, duration in measured.items()
    ]
    provenance["decision"] = {
        "status": status,
        "reasons": raisons,
        "confidence": round(confiance, 3),
        "minConfidence": min_confidence,
        "quality": quality,
        "checks": checks,
    }
    if checks.get("non_finite"):
        # Une scène qui porte un NaN ne doit même pas voyager : le front la
        # refuserait, et la proposer à la correction serait mentir.
        return ExperimentalScene(None, STATUS_NONE, None, perspective, rug, provenance)
    if status == STATUS_ADJUST and "low_confidence" not in (scene.warnings or []):
        scene.warnings = [*(scene.warnings or []), "needs_manual_adjustment"]
    return ExperimentalScene(
        scene, status, round(confiance, 3), perspective, rug, provenance, persp
    )

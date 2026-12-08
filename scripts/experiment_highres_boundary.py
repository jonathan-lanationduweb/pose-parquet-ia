"""Seconde passe haute résolution sur le bord du sol — mesure contre la référence.

    python -m scripts.experiment_highres_boundary

Photo : ``web/assets/images/room-petite-piece.jpg``. Référence : l'alpha du
parquet rendu avec le contour éditorial
(``review/automatic-import-reference-v1/reference-controlled-floor.png`` moins
``reference-controlled-alpha.png``, ses occultants),
et les occultants fins de ``web/data/scenes/petite-piece.json``. C'est une
référence éditoriale, pas une vérité terrain humaine certifiée.

Quatre variantes, même modèle, mêmes poids :

* ``global``          la passe actuelle (512 px, étiquettes agrandies au plus proche) ;
* ``global-bilineaire`` la même probabilité, agrandie en bilinéaire puis seuillée ;
* ``bord-x2``         bord recalculé sur tuiles, case de masque = 8 px ;
* ``bord-x1``         bord recalculé sur tuiles, case de masque = 4 px.

Écrit ``review/highres-boundary-v1/`` (non versionné) : ``report.json``,
superpositions par variante et gros plans.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.services import floor_semantic as fs
from app.services.floor_highres import ENTREE_MODELE, bande_de_bord, raffiner_bord
from app.services.floor_segmentation import clean_mask

RACINE = Path(__file__).resolve().parents[1]
PHOTO = RACINE / "web/assets/images/room-petite-piece.jpg"
SCENE = RACINE / "web/data/scenes/petite-piece.json"
REFERENCE_DIR = RACINE / "review/automatic-import-reference-v1"
SORTIE = RACINE / "review/highres-boundary-v1"


def probabilite_modele(proc: Any, modele: Any, entree_rgb: np.ndarray) -> np.ndarray:
    """Probabilité de sol rendue par le modèle pour une entrée 352 × 512."""
    from PIL import Image

    torch = fs._torch()
    e = proc(
        images=Image.fromarray(entree_rgb),
        task_inputs=["semantic"],
        return_tensors="pt",
        do_resize=False,
    )
    with torch.inference_mode():
        o = modele(**e)
    return np.asarray(o.floor_probability[0], dtype=np.float32)


def distance_de_bord(pred: np.ndarray, ref: np.ndarray) -> dict[str, float]:
    """Distance (px) du bord prédit au bord de référence, et inversement."""

    def bord(m: np.ndarray) -> np.ndarray:
        m8 = m.astype(np.uint8)
        return (m8 ^ cv2.erode(m8, np.ones((3, 3), np.uint8))).astype(bool)

    bp, br = bord(pred), bord(ref)
    d_ref = cv2.distanceTransform((~br).astype(np.uint8), cv2.DIST_L2, 5)
    d_pred = cv2.distanceTransform((~bp).astype(np.uint8), cv2.DIST_L2, 5)
    a, b = d_ref[bp], d_pred[br]
    return {
        "moyenne_px": round(float((a.mean() + b.mean()) / 2), 2),
        "p90_px": round(float(np.percentile(np.concatenate([a, b]), 90)), 2),
        "part_sous_3px": round(float(np.concatenate([a, b]).__le__(3).mean()), 3),
    }


def occultants_fins(
    scene: dict, w: int, h: int, largeur_max: float = 40
) -> list[tuple[str, np.ndarray]]:
    """Polygones des pieds, tuyaux… : ceux dont la plus petite dimension est fine."""
    out = []
    for o in scene.get("occluders", []):
        pts = np.array([[p["x"] * w, p["y"] * h] for p in o["polygon"]], np.float32)
        (_, _), (a, b), _ = cv2.minAreaRect(pts)
        if min(a, b) <= largeur_max:
            m = np.zeros((h, w), np.uint8)
            cv2.fillPoly(m, [pts.astype(np.int32)], 1)
            out.append((o["id"], m.astype(bool)))
    return out


def main() -> None:
    SORTIE.mkdir(parents=True, exist_ok=True)
    img = cv2.cvtColor(cv2.imread(str(PHOTO)), cv2.COLOR_BGR2RGB)
    h, w = img.shape[:2]
    # Sol visible de référence : domaine du sol éditorial, moins ses occultants.
    domaine = (
        cv2.imread(str(REFERENCE_DIR / "reference-controlled-floor.png"), cv2.IMREAD_GRAYSCALE)
        > 127
    )
    occulte = (
        cv2.imread(str(REFERENCE_DIR / "reference-controlled-alpha.png"), cv2.IMREAD_GRAYSCALE)
        > 127
    )
    ref = domaine & ~occulte
    scene = json.loads(SCENE.read_text(encoding="utf-8"))
    fins = occultants_fins(scene, w, h)

    eng = fs.OneFormerFloor()
    proc, modele, _ = eng._charger()

    def sol_tuile(entree: np.ndarray) -> np.ndarray:
        return probabilite_modele(proc, modele, entree)

    variantes: dict[str, np.ndarray] = {}
    temps: dict[str, float] = {}

    t = time.perf_counter()
    variantes["global"] = eng.segment(img).mask.astype(bool)
    temps["global"] = (time.perf_counter() - t) * 1000

    # Même entrée que la passe globale (512 × 341 + marge), probabilité en bilinéaire.
    t = time.perf_counter()
    petit = cv2.resize(img, (512, round(h * 512 / w)), interpolation=cv2.INTER_AREA)
    entree = cv2.copyMakeBorder(
        petit, 0, ENTREE_MODELE[0] - petit.shape[0], 0, 0, cv2.BORDER_REPLICATE
    )
    p = sol_tuile(entree)[: petit.shape[0]]
    variantes["global-bilineaire"] = clean_mask(
        cv2.resize(p, (w, h), interpolation=cv2.INTER_LINEAR) >= 0.5
    )
    temps["global-bilineaire"] = (time.perf_counter() - t) * 1000

    details = {}
    for nom, echelle, zone in (
        ("bord-x2", 2.0, "bord"),
        ("bord-x1", 1.0, "bord"),
        ("sol-x2", 2.0, "sol"),
        ("sol-x1.5", 1.5, "sol"),
    ):
        r = raffiner_bord(img, variantes["global"], sol_tuile, echelle=echelle, zone=zone)
        variantes[nom] = r.masque
        temps[nom] = temps["global"] + r.ms
        details[nom] = {"tuiles": r.tuiles, "pixels_changes": r.changes, "raffinement_ms": r.ms}

    # Séparation sol / plinthe par la géométrie : horizon de la scène
    # AUTOMATIQUE (pas celui de la référence).
    from app.services.floor_scene import build_experimental_scene
    from app.services.skirting import separer_plinthe

    sc = build_experimental_scene(variantes["sol-x2"], w, h, image_rgb=img, quality_pass=True)
    horizon = sc.geometry.horizon if sc.geometry else None
    if horizon is not None:
        t = time.perf_counter()
        sep = separer_plinthe(variantes["sol-x2"], img, horizon)
        variantes["sol-x2+plinthe"] = sep.masque
        temps["sol-x2+plinthe"] = temps["sol-x2"] + (time.perf_counter() - t) * 1000
        details["sol-x2+plinthe"] = {"plinthe": sep.statut, "ratio": sep.ratio,
                                     "colonnes": sep.colonnes, "retires": sep.pixels_retires,
                                     "horizon": round(horizon, 4), **sep.scores}
        print("plinthe", details["sol-x2+plinthe"])

    bande = bande_de_bord(ref, 26)
    rapport = {
        "photo": PHOTO.name,
        "taille": [w, h],
        "reference": "editoriale (non certifiee)",
        "variantes": {},
    }
    for nom, m in variantes.items():
        inter = (m & ref).sum()
        union = (m | ref).sum()
        dans_bande = bande & (m != ref)
        occ = {oid: round(float(1 - m[z].mean()), 3) for oid, z in fins}
        rapport["variantes"][nom] = {
            "iou": round(float(inter / union), 4),
            "pixels_faux_bande_bord": int(dans_bande.sum()),
            "bord": distance_de_bord(m, ref),
            "occultants_fins_detectes": occ,
            "occultants_fins_moyenne": round(float(np.mean(list(occ.values()))), 3)
            if occ
            else None,
            "ms": round(temps[nom], 1),
            **details.get(nom, {}),
        }
        vue = img.copy()
        vue[m & ~ref] = (vue[m & ~ref] * 0.4 + np.array([255, 40, 40]) * 0.6).astype(
            np.uint8
        )  # sol en trop
        vue[ref & ~m] = (vue[ref & ~m] * 0.4 + np.array([40, 120, 255]) * 0.6).astype(
            np.uint8
        )  # sol manqué
        cv2.imwrite(
            str(SORTIE / f"{nom}.jpg"),
            cv2.cvtColor(vue, cv2.COLOR_RGB2BGR),
            [cv2.IMWRITE_JPEG_QUALITY, 88],
        )
    (SORTIE / "report.json").write_text(
        json.dumps(rapport, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for nom, v in rapport["variantes"].items():
        print(
            f"{nom:<18} IoU {v['iou']:.4f}  bord moy {v['bord']['moyenne_px']:5.2f} px"
            f"  p90 {v['bord']['p90_px']:5.1f}  faux bande {v['pixels_faux_bande_bord']:6d}"
            f"  fins {v['occultants_fins_moyenne']}  {v['ms']:.0f} ms"
            + (f"  tuiles {v['tuiles']}" if "tuiles" in v else "")
        )


if __name__ == "__main__":
    main()

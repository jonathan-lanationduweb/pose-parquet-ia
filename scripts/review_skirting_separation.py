"""Revue visuelle de la séparation sol / plinthe sur les photos de démonstration.

    python -m scripts.review_skirting_separation

Pour chaque photo de ``web/data/rooms.json`` : passe globale, bord ×2, scène
automatique (horizon), puis séparation. Écrit, sous
``review/skirting-separation-v1/`` (non versionné), une vignette par photo où
la bande retirée est en magenta, et ``report.json``. Aucune référence ici :
c'est une revue de plausibilité (rien d'absurde, rien hors des plinthes).
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from app.services import floor_semantic as fs
from app.services.floor_highres import raffiner_bord
from app.services.floor_scene import build_experimental_scene
from app.services.skirting import separer_plinthe

RACINE = Path(__file__).resolve().parents[1]
SORTIE = RACINE / "review/skirting-separation-v1"


def main() -> None:
    SORTIE.mkdir(parents=True, exist_ok=True)
    rooms = json.loads((RACINE / "web/data/rooms.json").read_text(encoding="utf-8"))
    eng = fs.OneFormerFloor()
    rapport = {}
    vignettes = []
    for scene in rooms["scenes"]:
        chemin = RACINE / "web/assets/images" / scene["image"]
        img = cv2.cvtColor(cv2.imread(str(chemin)), cv2.COLOR_BGR2RGB)
        h, w = img.shape[:2]
        seg = eng.segment(img)
        masque = raffiner_bord(img, seg.mask.astype(bool), eng.probabilite_sol).masque
        sc = build_experimental_scene(masque, w, h, image_rgb=img, quality_pass=True)
        horizon = sc.geometry.horizon if sc.geometry else None
        if horizon is None:
            rapport[scene["id"]] = {"statut": "pas d'horizon"}
            continue
        sep = separer_plinthe(masque, img, horizon, seg.labels)
        retire = masque & ~sep.masque
        rapport[scene["id"]] = {"statut": sep.statut, "ratio": sep.ratio, "colonnes": sep.colonnes,
                                "retires": sep.pixels_retires, "horizon": round(horizon, 4),
                                **sep.scores}
        vue = img.copy()
        vue[retire] = (vue[retire] * 0.2 + np.array([255, 0, 200]) * 0.8).astype(np.uint8)
        m8 = masque.astype(np.uint8)
        bord = m8 - cv2.erode(m8, np.ones((3, 3), np.uint8))
        vue[bord > 0] = (0, 220, 255)
        vue = cv2.resize(vue, (800, round(800 * h / w)))
        cv2.putText(vue, f"{scene['id']} {sep.statut} r={sep.ratio}", (10, 28),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 3)
        cv2.putText(vue, f"{scene['id']} {sep.statut} r={sep.ratio}", (10, 28),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 1)
        vignettes.append(vue)
        cv2.imwrite(str(SORTIE / f"{scene['id']}.jpg"), cv2.cvtColor(vue, cv2.COLOR_RGB2BGR),
                    [cv2.IMWRITE_JPEG_QUALITY, 88])
        print(scene["id"], json.dumps(rapport[scene["id"]]))
    (SORTIE / "report.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=2) + "\n",
                                        encoding="utf-8")
    hauteur = max(v.shape[0] for v in vignettes)
    lignes = []
    for i in range(0, len(vignettes), 3):
        rang = [cv2.copyMakeBorder(v, 0, hauteur - v.shape[0], 0, 0, cv2.BORDER_CONSTANT,
                                   value=(255, 255, 255)) for v in vignettes[i:i + 3]]
        while len(rang) < 3:
            rang.append(np.full_like(rang[0], 255))
        lignes.append(np.hstack(rang))
    planche = cv2.cvtColor(np.vstack(lignes), cv2.COLOR_RGB2BGR)
    cv2.imwrite(str(SORTIE / "planche.jpg"), planche, [cv2.IMWRITE_JPEG_QUALITY, 85])


if __name__ == "__main__":
    main()

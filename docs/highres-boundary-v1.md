# Bord du sol en haute résolution — V1

## Le problème était d'abord mathématique

Le modèle de segmentation (OneFormer, OpenVINO) reçoit la photo réduite à
512 × 352 px et rend ses masques sur une grille quatre fois plus petite,
128 × 88. Pour une photo de 1 600 px, **une case de masque couvre 12,5 px**.
Rien de plus fin n'existe dans sa sortie.

Conséquences mesurées sur `room-petite-piece.jpg` (3 novembre 2026) :

* bord du sol en escalier, par marches de 12,5 px ; erreur de bord moyenne
  10,1 px contre le contour éditorial ;
* un objet doit couvrir environ deux cases (≈ 25 px) pour être capté. Pied
  arrière de chaise ≈ 9 px (0,7 case), tuyaux du radiateur 10 et 13 px (0,8 et
  1,0 case) : perdus avant tout post-traitement. C'est pourquoi l'extension
  des supports fins (`thin-support-extension-v1`) ne pouvait pas réussir ;
* l'agrandissement final des étiquettes au plus proche voisin
  (`floor_semantic.py`) n'ajoute que ≤ 1,7 px d'erreur : réel, mais mineur.

## La correction

`app/services/floor_highres.py` relance le **même** modèle sur des tuiles de
la photo couvrant le sol global et la bande de son bord, à l'échelle ×2 : la
case tombe à 8 px. Les tuiles se recouvrent de 25 % et sont fondues par une
fenêtre triangulaire. Hors de la zone relue, le masque global est gardé tel
quel. Sur le petit bureau, tout le sol tient en 2 tuiles : +0,75 à 0,9 s.

Branchement (`app/services/pipeline.py`) : uniquement dans la **passe
qualité** (la passe rapide n'est pas ralentie) et dans le mode à passe unique.
Provenance : `sceneProvenance.highResBoundary` (`applied`, échelle, tuiles,
pixels changés, ms). Réglages : `PPAI_HIGHRES_BOUNDARY` (vrai par défaut),
`PPAI_HIGHRES_BOUNDARY_SCALE` (2,0). Un verrou protège le modèle compilé,
désormais appelé aussi depuis le fil de la passe qualité ; le profil OpenVINO
se choisit sous ce verrou.

## Mesures (référence éditoriale, pas une vérité terrain certifiée)

| variante | IoU | bord moyen | p90 | pieds/tuyaux détectés |
| --- | --- | --- | --- | --- |
| passe globale actuelle | 0,911 | 10,1 px | 17,2 px | 70 % |
| probabilité bilinéaire seule | 0,914 | 9,9 px | 17,2 px | 74 % |
| bord seul ×2 | 0,928 | 7,1 px | 12,8 px | 84 % |
| bord seul ×1 (case 4 px) | 0,905 | 9,1 px | 21,2 px | 86 % |
| **sol ×2 (retenu)** | **0,928** | **6,5 px** | **12,0 px** | **85 %** |
| sol ×1,5 | 0,908 | 7,9 px | 18,6 px | 89 % |

Plus fin que ×2, les tuiles manquent de contexte : le modèle confond alors
franchement plinthe et sol, et le bord se dégrade (p90 18–21 px).

## Ce qui reste — et n'est plus une question de résolution

Après la passe ×2, l'erreur restante est un liseré régulier le long des
plinthes : le modèle classe la plinthe en bois comme du sol. C'est une erreur
de **sens**, pas d'échantillonnage. Elle relève de la séparation sol/plinthe
par la géométrie du mur (bas de plinthe = intersection du sol et du mur).

Limites : une seule photo mesurée ; la référence est éditoriale. Reproduction :
`python -m scripts.experiment_highres_boundary` (sorties privées sous
`review/highres-boundary-v1/`). Tests : `tests/test_floor_highres.py`.

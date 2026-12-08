# Fine Occlusion V1

Couche de **compositing objet/sol** autour des contours d'objets : pieds fins, contacts, petits objets.
Le placement (Placement Engine V1, CameraModel, FloorPlacement, homographie, horizon, échelle,
orientation, masque sol, plinthe), l'éclairage (Realism V1, D2), les matériaux et le renderer restent gelés.

Flag : `PPAI_FINE_OCCLUSION_V1` (`Settings.fine_occlusion_v1`, **OFF par défaut**). ON : le backend
écrit `occlusionPolicy: "fine-v1"` dans la SceneData (import et `/v1/demo-scenes`). Le renderer
l'applique ; `?fineocclusion=1|0` force ON/OFF pour la revue. OFF = politique Conservative inchangée,
vérifiée pixel par pixel contre le code d'avant le lot (10/10 rendus identiques, 0 pixel différent).

## Modules

| Fichier | Rôle |
|---|---|
| `web/scene/fine-occlusion.js` | Module pur : seed → trimap, épaisseur locale, composants, modèle couleur local, alpha, plaque décontaminée |
| `web/scene/mask.js` | Calcule Conservative (référence éclairage) puis Fine si flag ; expose `occlusion`, `compositeSource`, `lightingOcclusion`, `lightingSource`, `fineOcclusion` |
| `web/scene/projective-v2-adapter.js` | L'éclairage projectif lit `lightingSource` / `lightingOcclusion` (= Conservative) : éclairage strictement gelé |
| `app/core/config.py`, `app/schemas/scene_data.py`, `app/services/floor_scene.py`, `app/api/demo_scenes.py` | Flag et marquage de la scène |

## Pipeline (une fois par photo, jamais au changement de parquet)

1. **Seed** = `max(refined, coarse ≥ 224, tapis)` : exactement les objets déjà fournis (OneFormer,
   foreground V5/V6, polygones démo). Les contours `source-traced` restent des mattes éditoriales,
   fusionnées après coup sans modification.
2. **Distances** (EDT approchée, propagation du site le plus proche) : profondeur dans le seed,
   distance au seed hors seed.
3. **Épaisseur locale** (px source) = 2 × plus grand rayon inscrit atteignable dans une fenêtre de
   6 px source (filtre max). THIN ≤ 8 px, MEDIUM ≤ 24, LARGE au-delà.
4. **Composants au niveau du sol** (seed ≤ 4 px au-dessus de la couverture sol) : aire, bbox, aspect,
   épaisseur médiane, pixels de contact, continuité vers le haut (`connectedAbove`),
   `floatingFragmentScore` (petit, isolé, entouré de sol). Un fragment flottant ne reçoit aucune
   bande de protection, mais il n'est jamais supprimé.
5. **Trimap** CORE / UNKNOWN_EDGE / FLOOR :
   - vers l'intérieur, la bande vaut `min(3, 0,35 × épaisseur)` px source. Elle est **nulle pour THIN** : un pied fin n'est jamais érodé ;
   - vers l'extérieur, la bande vaut 2 / 1,5 / 1 px source (THIN / MEDIUM / LARGE). Elle peut croître jusqu'à 4 px, mais seulement par des pixels « objet » connectés à l'objet ;
   - les largeurs sont en px **source**, converties à la densité du raster (pas de DPR, pas de flou global).
6. **Modèle couleur local** (Lab, sRGB → linéaire) :
   - l'objet est représenté par le meilleur échantillon CORE voisin ;
   - le sol est représenté par le meilleur échantillon voisin au-delà de la portée, **inlier** d'un modèle robuste (médiane Lab + MAD par bloc 3×3). Une partie d'objet manquée par le seed (semelle blanche, sabot métallique) est un outlier : elle ne peut pas servir d'échantillon sol.
7. **Décision par pixel UNKNOWN_EDGE extérieur**, par ordre de priorité :
   1. plus proche du cœur objet que du sol (dF < 0,7·dB, non « sol ») → objet ;
   2. ombre (même chroma que le sol, plus sombre) → sol (l'ombre relève de l'éclairage, jamais de l'objet) ;
   3. mélange objet/sol cohérent → alpha par projection linéaire (démélange) ;
   4. outlier du modèle sol avec une autre chroma → objet (croissance bornée) ;
   5. même chroma, autre luminance → ombrage du sol, a priori de l'anneau 0 seulement ;
   6. couleurs ambiguës → a priori par anneau.

   Sécurité : les 2 premiers anneaux gardent au moins 50 % de photo, sauf pixel clairement sol. L'alpha ne peut que décroître en s'éloignant de l'objet, sans halo détaché.
8. **Intérieur** : un pixel du seed n'est retiré que s'il est clairement du sol (contour trop large).
9. **Décontamination de l'ancien sol** : un pixel mixte reçoit une couleur objet estimée en linéaire, `F = (C − (1−α)·B)/α`, mélangée à l'échantillon cœur quand α est faible. Les pixels CORE et confirmés gardent **exactement** le RGB source du master. Le shader V4 / Projective V2 est inchangé : `mix(photo', parquet, couverture × (1 − α))`.
10. **Tapis** : politique Conservative conservée (contour complet, couronne de 2 px, aucune décontamination).
11. **Objets transparents** (verre, lanterne) : hors critère principal, classés `TRANSPARENT_OCCLUSION_UNSUPPORTED`.

Un objet absent du seed reste absent : c'est le diagnostic `MISSING_FOREGROUND_SEED`. Aucune hallucination (fixture « aucun objet dans le seed »).

## Revue

Outils de revue :
- `scripts/fine_occlusion_scenes.py` fige une scène USER_IMPORT par photo (vrai `analyse_room`, Placement V1 ON) ;
- `tools/fine-occlusion-v1.capture.mjs` capture CURRENT et FINE sur la **même** SceneData. Il vérifie la géométrie, le hash d'occlusion avant/après 5 produits et le compteur de builds. Options : `--mobile` (390 DPR2) et `--flag-off-check` (comparaison au code d'avant) ;
- `scripts/fine_occlusion_rois.py` produit les ROI et les références (non humaines, provenance par ROI) ;
- `scripts/fine_occlusion_report.py [--scaling]` calcule les métriques ROI et le test 100/75/50 %, et produit `review/fine-occlusion-v1/index.html` ;
- `tools/fine-occlusion-roi.html` est l'outil d'annotation humaine d'une ROI agrandie. Il écrit `<roi>.human.png`, qui remplace automatiquement la référence assistant.

Deux jeux sont évalués séparément :
- **DEMO_PRECALIBRATED** : JSON démo stocké ;
- **USER_IMPORT** : pipeline réel.

Une mauvaise annotation démo n'est pas une preuve contre OneFormer, et une annotation démo propre ne prouve pas que l'import est bon.

## Tests

- `tools/fine-occlusion-v1.check.mjs` (12 fixtures) couvre :
  - pied de 5 px antialiasé : cœur conservé, bord démélangé, sol au parquet ;
  - objet sombre : aucun halo à 3 px ou plus ;
  - aucun seed : aucun objet halluciné ;
  - contour trop large ;
  - cœur ambigu conservé ;
  - aucune dilatation globale ;
  - ombre de contact ;
  - fragment flottant ;
  - échelle 50 % ;
  - validité du trimap ;
  - semelle blanche conservée ;
  - latte sombre restée sol.
- `tests/test_fine_occlusion.py` couvre le flag OFF, le schéma, le marquage démo ON/OFF et les fixtures JS.

## Limites

- Les références ROI ne sont **pas humaines** et n'ont qu'une précision d'environ 2 px. Les tracés `source-traced` sont plus larges que les vrais pieds.
- Sur le pipeline d'import, l'overpaint EDGE reste supérieur à Conservative. Le halo d'ancien sol baisse de 30 %.
- Coût de 0,7 à 1,5 s une fois par photo dans Chrome (objectif de 300 ms non atteint).
- Le mélange de bord se fait en sRGB dans le shader gelé ; seule l'estimation de couleur est linéaire.

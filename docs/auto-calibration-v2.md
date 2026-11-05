# Auto calibration V2 — résultat de la revue

**Verdict : AUTO_CALIBRATION_V2_NEEDS_WORK.**

Le lot ajoute des contraintes visuelles pondérées, une recherche bornée, des diagnostics de stabilité et un réglage manuel pinhole. Il ne démontre pas encore de gain visuel automatique sur les neuf scènes. Les neuf caméras précédentes sont conservées. Le candidat du séjour augmentait le score mais comprimait visiblement la grille ; il a été rejeté.

## Résultats par scène

| Scène | Contraintes | VP / paires compatibles | Candidats | Stabilité | État V2 | Solveur / extraction ms |
|---|---:|---:|---:|---:|---|---:|
| thin-legs | 190 | 2 / 5 | 38 | 0.934 | PLACEMENT_APPROXIMATE | 78.7 / 843.0 |
| sofa | 135 | 2 / 5 | 38 | 0.931 | PLACEMENT_MANUAL_REVIEW | 68.7 / 895.7 |
| plant | 43 | 3 / 10 | 58 | 0.929 | PLACEMENT_MANUAL_REVIEW | 88.0 / 1047.3 |
| dark | 186 | 2 / 1 | 34 | 0.966 | PLACEMENT_APPROXIMATE | 41.4 / 1197.3 |
| chambre | 127 | 2 / 0 | 33 | 0.924 | PLACEMENT_MANUAL_REVIEW | 40.8 / 759.2 |
| petite-piece | 181 | 2 / 5 | 38 | 0.948 | PLACEMENT_APPROXIMATE | 47.5 / 805.7 |
| chambre-parisienne | 64 | 3 / 0 | 37 | 0.933 | PLACEMENT_MANUAL_REVIEW | 47.7 / 763.6 |
| salon-angle | 70 | 2 / 0 | 31 | 0.925 | PLACEMENT_MANUAL_REVIEW | 36.1 / 670.3 |
| tilted-control | 139 | 3 / 5 | 53 | 0.918 | PLACEMENT_APPROXIMATE | 58.3 / 791.2 |

Toutes les références d’échelle appliquées sont ASSUMED_REFERENCE ; aucun cas HIGH_CONFIDENCE. Les nombres de score V1 et V2 utilisent des définitions différentes et ne doivent pas être soustraits. baselineScoreV2 et scoreV2 utilisent la même définition. Le nombre de VP fiables localement ne signifie pas qu’ils forment une paire orthogonale compatible.

## Fonctionnement

- Photo réduite au plus à 900 px : LSD existant, sans nouveau modèle ni dépendance. Les pixels ne sont pas enregistrés par le nouvel endpoint.
- Classification géométrique pondérée : verticales, axes A/B après consensus, texture, mobilier à partir des occlusions existantes, inconnu. Les fixtures restent disponibles comme indices architecturaux. Aucune reconnaissance sémantique certaine de porte/table/canapé.
- RANSAC déterministe, longueur individuelle plafonnée, minimum quatre segments structurels et dispersion spatiale ; affinage angulaire IRLS. Les meubles et textures ne peuvent fournir seuls le consensus architectural.
- Candidats multi-VP et mono-VP bornés ; principal point ±2 % seulement avec plusieurs VP. Hauteur caméra figée. Refinement local de focale, puis score et stabilité.
- Le score non probabiliste comprend support des lignes, horizon, principal point, boundary secondaire, rayons, plausibilité, reprojection et stabilité. Les perturbations de directions, focale, principal point et horizon sont diagnostiques ; pas une covariance statistique calibrée.
- Protection de non-régression : gain minimal de 3 points, couverture non dégradée, stabilité minimale, et refus des changements de focale supérieurs à ×1.5 ou inférieurs à ×0.67 sans validation complémentaire. Cette dernière borne est une protection de revue, pas une mesure de la pièce.
- Analyse attendue avant disponibilité du rendu, partagée avec la préparation de photo et mise en cache. Produit, largeur, motif et rotation utilisateur ne relancent pas cette analyse.
- Bouton Perspective à ajuster : trois poignées (horizon, deux axes), grille 50 cm, Appliquer/Annuler. Recalcule CameraModel/FloorPlane et leurs matrices ; aucun warp après rendu. Un axe à l’infini conserve la focale supposée et ne la transforme pas en mesure.

## Échelle et limites

Les quatre états existent : MEASURED_REFERENCE, PLAUSIBLE_REFERENCE, ASSUMED_REFERENCE, UNKNOWN. Les rectangles ressemblant à une porte donnent seulement des suggestions avec provenance et intervalle nominal, jamais une mesure appliquée. Une référence physique explicitement confirmée peut être fournie au solveur. La confirmation de mesure n’est pas exposée dans ce petit outil manuel.

Les verticales sont extraites et utilisées comme résidu d’orientation ; leur VP isolé est diagnostique et non fiable pour inférer une focale. Les lignes d’un meuble aligné peuvent encore biaiser une famille. Le masque sol est un indice secondaire imparfait, inchangé. Le mode manuel ne certifie aucune précision réelle. Le contrôle incliné est une rotation de la chambre existante, pas une dixième photo indépendante.

## Vérifications

- 22 tests Python ciblés (caméra existante + contraintes / endpoint).
- Tests Node : anciennes corrections VP/principal point/horizon, inverse projection, DPR et cache ; V2 sous-contrainte, récupération synthétique de caméra à deux VP, états d’échelle, caméra manuelle orthogonale.
- Vraies captures WebGL : neuf scènes, current/v2 grille 50 cm, flat sans matière/lumière et final.
- Desktop 1440 et mobile 390×844 DPR2 : matrices identiques ; produit/rotation sans nouvel endpoint ; poignées visibles ; annulation et application d’un déplacement réel testées.
- Quality pass avant reveal : attente photo originale, échec sans reveal et résultat périmé ignoré. Projection shader réelle : 660 points, erreur maximale 0.000049 pixel ; masque source 0.000085 pixel.
- Aucun nouveau test global de 600+ cas annoncé. Le résultat visuel prime sur le nombre de tests.

## Fichiers de ce lot

`app/services/placement_constraints.py`, `app/api/placement.py`, `app/main.py`, `web/scene/auto-calibration.js`, export des primitives existantes dans `web/scene/placement-solver.js`, intégration préparation/cache dans `web/scene/renderer.js`, métadonnées dans `web/scene/schema.js`, pont manuel dans `web/product/local-renderer.js`, `web/product/placement-controls.js`, labels et exclusion des gestes dans `tools/product-concept.html`, tests V2 et documentation.

Les modifications antérieures présentes dans le dépôt ont été conservées. Pas de changement principal SAM2, foreground, matériaux, lighting, catalogue ni dépendances dans ce lot. Aucun commit ou push distant.

Ouvrir `review/auto-calibration-v2/index.html` pour les paires et `summary.json` pour les métriques. Le dossier review est local et ignoré par Git.

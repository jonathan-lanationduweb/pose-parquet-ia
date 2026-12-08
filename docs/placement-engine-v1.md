# Placement Engine V1

Couche de **placement projectif du sol** : à partir d'une photo inconnue, produire une homographie sol→image
cohérente (bon plan, bonne perspective, échelle crédible) sans dépendre d'une caméra physiquement prouvée.

Flag : `PPAI_PLACEMENT_ENGINE_V1` (`Settings.placement_engine_v1`, **OFF par défaut**).
OFF = pipeline actuel strict (rendu pixel-identique au lot D2 vérifié sur bureau-vide, premibel-chambre,
salle-a-manger-meublee).

## Modules

| Fichier | Rôle |
|---|---|
| `app/services/room_layout_evidence.py` | `RoomLayoutEvidence` (format neutre) + `semantic_evidence` (ADE20K) + `parse_ulayout` (adaptateur benchmark) |
| `app/services/placement_quality.py` | Gates projectifs : H fini/inversible, front coverage, no-flip, gradient d'échelle, alignement jonctions |
| `app/services/placement_engine.py` | Evidence, candidats VP, scoring, fusion par groupes, `FloorPlacement`, `apply_to_perspective` |
| `app/services/floor_scene.py` | Branche le moteur (flag) après `camera_geometry`, avant `SceneData` |
| `web/scene/floor-projection.js` | `applyProjectiveGate` : échec physique seul → `PHYSICAL_CAMERA_UNCERTAIN` + `PROJECTIVE_AUTO_RENDER` |

## Contrat `FloorPlacement` (SceneData.floorPlacement)

`floorPolygonImage`, `H_floor_to_image`, `H_image_to_floor` (coordonnées image normalisées),
`dominantDirectionU/V`, `horizon`, `horizonLine` (a,b,c — roll conservé), `rollDeg`, `focalPx`, `focalSource`,
`perspectiveConfidence`, `orientationConfidence`, `scaleConfidence`, `floorBoundaryConfidence`,
`cameraPhysicalConfidence`, `materialScalePrior`, `status` (AUTO_HIGH / AUTO_MEDIUM / PROJECTIVE_ONLY /
MANUAL_RECOMMENDED / NO_RELIABLE_PLACEMENT), `source` (CURRENT / ROOM_LAYOUT / LINES+LAYOUT / FUSION),
`diagnostics` (décision, variantes, gates, conflit de bordure). Aucun format de modèle n'y est propagé.

Le contrat legacy `planes.sol.quad` est conservé : le quad est **dérivé de H** (carré de référence 4→0,4 m,
profondeur > 0,25, ordre conventionnel), donc le front et le renderer existants n'ont pas changé de lecture.

## Géométrie

H = K [r1 r2 t] à partir de deux points de fuite horizontaux, focale par orthogonalité
(f² = −(v1−c)·(v2−c)) ou prior 0,7·W, ancre pixel au sol, hauteur caméra 1,5 m (échelle absolue = prior).
Ligne d'horizon = H⁻ᵀ(0,0,1). H ne suit jamais le contour du masque et n'encode jamais la largeur de lame
(la lame est appliquée en aval par le matériau, inchangé).

## Fusion des évidences (groupes comptés une fois)

ROOM_LAYOUT (jonctions sol/mur sémantiques, uLayout en benchmark), LINE_GEOMETRY (VP des segments, dont
segments intérieurs au sol), SEMANTICS, IMAGE_BOUNDARIES, CAMERA_PRIOR. Vote d'horizon par groupe plafonné,
VP lointains pondérés min(1, w/r). Paires complétées par la focale prior : pas de bonus physique.
Roll ≤ 1,5° vs verticale mesurée, ≤ 2° sans verticale.

## Règle de remplacement

NEW remplace CURRENT seulement si classe ∈ {AUTO_HIGH, AUTO_MEDIUM, PROJECTIVE_ONLY} **et**
(score ≥ CURRENT + 0,25 **ou** CURRENT invalide). Même géométrie → CURRENT conservé à l'octet.

## Gates qualité (placement_quality)

H fini/inversible · front coverage ≥ 0,97 (côté de l'origine sol) · pas de flip (signe du jacobien) ·
gradient d'échelle (cellule 10 cm near/far ≤ 40, saut local ≤ 2,2 / 5 % de hauteur, cellule proche ≤ 0,35·W) ·
alignement directions/jonctions sol-mur (ré-axe mur seulement si désalignement > 3°).

## Caméra vs projectif

`cameraPhysicalConfidence` et `perspectiveConfidence` sont séparés. Le gate physique JS reste calculé ;
s'il échoue **uniquement** pour des raisons physiques (`PHYSICAL_ONLY_REASONS`) et que la classe projective
est valide, la décision devient `PROJECTIVE_AUTO_RENDER` (raison `PHYSICAL_CAMERA_UNCERTAIN`) au lieu de
NO_RENDER. Un échec projectif reste un refus.

## Réglage

Constantes réglées sur DEV uniquement (premibel-chambre, premibel-entree, petite-piece), contrôles
(bureau-vide, salle-a-manger-meublee) puis 20 autres scènes sans retuning. Aucun identifiant de scène dans
le code algorithmique (test `test_no_scene_id_in_algorithmic_code`).

## Outils de revue

`scripts/placement_cache.py` → `placement_review.py` → `placement_scenes.py` →
`tools/renderer-realism.capture.mjs --sceneset=…` → `tools/placement-gate.report.mjs` →
`scripts/placement_report.py` → `review/placement-engine-v1/index.html`.
Test import réel : `tools/placement-import.check.mjs` (serveur `ppai-placement-v1`, port 8011, flag ON).

## Limites

Focale inconnue sans paire orthogonale mesurée (orientation/aspect incertains, cf. premibel-entree) ;
échelle absolue = prior hauteur caméra ; scènes extérieures non supportées ; occlusion des pieds fins
non traitée (hors périmètre) ; uLayout non intégré (benchmark seulement).

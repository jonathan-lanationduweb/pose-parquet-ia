# Placement E2E Consistency V1

Garantit que **la H évaluée est exactement la H rendue**, puis applique un gating prudent. Pas de
nouveau modèle, aucune modification de la recherche de candidats de Placement Engine V1.

## Cause racine (prouvée dans le vrai renderer)

Chaîne avant correctif :
1. Python : FloorPlacement (H évaluée) → quad dérivé ;
2. JS `normalizeScene` : décomposition du quad + `solvePlacement`. La H reste celle du quad pour les placements NEW, mais le chemin CURRENT re-résout souvent (`vp-single-*`) ;
3. **JS renderer `calibratePhoto` (auto-calibration V2)** : appelle `/v1/placement-constraints`, puis **remplace** `zone.plane.projection` par un autre candidat (`local-focal-1.01`, focale modifiée).

La grille et les métriques portaient sur (1) ; le parquet était rendu avec (3). Mesures (tracer `tools/placement-e2e.capture.mjs`) :

| Scène | Hash canonique | Hash rendu | Écart de familles d'axes |
|---|---|---|---|
| appartement-ancien | `ab7ec534` | `bbfc4d66` | 56,1° |
| salle-a-manger | `efead2ba` | `0b7be3d7` | 9,8° |

Codex avait mesuré 60,3° et 11,4°. Toutes les étapes amont (Python évalué = SceneData = schéma) étaient identiques.

## Correctif

- `web/scene/placement-canonical.js` : représentation canonique, contenant :
  - `H_floor_to_image` / `H_image_to_floor` en pixels source, normalisées ;
  - axes U/V ;
  - ligne d'horizon ;
  - origine ;
  - provenance.

  Il fournit aussi le hash FNV (normalisé, arrondi 1e-6) et `compareH`, qui calcule la reprojection sur 10 points sol, la rotation du repère, l'horizon et l'écart de familles d'axes.
- `floor-projection.js` : si la scène porte une FloorPlacement (Placement V1 ON), la zone principale reçoit `canonicalH`. Le solveur JS ne re-résout pas. La décomposition caméra ne sert plus qu'à l'éclairage et à la validation, et son écart avec la H canonique est mesuré (`plane.e2e`).
- `geometry.js` `zoneTransform` consomme `canonicalH` directement, mise à l'échelle du raster. Aucune nouvelle H n'est reconstruite.
- `auto-calibration.js` : pas de re-résolution navigateur d'un placement canonique (et aucun appel réseau).
- Édition manuelle (`manualPlacement`, `confirmPlacement` éditée) : le placement de l'utilisateur remplace le canonique.
- `checkPlacementE2E` : compare le hash canonique et le hash rendu. S'ils diffèrent → `PLACEMENT_PIPELINE_MISMATCH`, décision MANUAL_REQUIRED (AUTO interdit).
- `projective-v2-adapter.js` expose `rendererPlacementHash`, calculé sur la matrice réellement passée au shader.
- L'orientation utilisateur agit en floor UV (`rotationDeg`, angle produit) et ne modifie jamais la H : vérifié avec une rotation de 37° et 5 produits.

Tous les chemins (NEW comme CURRENT) rendent leur H canonique quand le flag est ON. Sans FloorPlacement (flag OFF), le code d'avant est appliqué à l'identique.

## Safe gating (`app/services/placement_gate.py`)

Décision prise après la recherche, à partir de confiances séparées :

| Confiance | Mesure |
|---|---|
| `projectiveConfidence` | le plan du sol (A) |
| `architecturalAxisConfidence` | les axes architecturaux (B) |
| `orientationSuggestionConfidence` | l'orientation suggérée du parquet (C) |
| `scaleConfidence` | jamais HIGH sans référence métrique ; LOW si la focale vient du prior |
| `boundaryConfidence` | la frontière du sol |
| `cameraPhysicalConfidence` | la caméra physique |

Diagnostics complémentaires :
- `independentEvidenceCount` : primitives LINES / JUNCTIONS distinctes. Les jonctions ne vérifient les axes que si aucun axe n'a été construit à partir d'elles ;
- `evidenceContradiction` : CURRENT crédible dont les axes diffèrent de plus de 8° de ceux de NEW, ou jonctions incompatibles avec les axes NEW ;
- `sceneDomain` : INTERIOR / EXTERIOR / UNKNOWN, calculé à partir des labels ADE20K existants.

| Chemin | Condition |
|---|---|
| `UNSUPPORTED` | domaine EXTERIOR (repli CURRENT) |
| `CURRENT_AUTO` | NEW confirme CURRENT ; ou CURRENT crédible (score ≥ 0,8) et NEW sans gain indépendant (axes HIGH, 2 familles, intérieur, marge) |
| `NEW_AUTO` | CURRENT non crédible ; plan ≥ MEDIUM, axes ≥ MEDIUM, échelle ≥ MEDIUM, 2 familles indépendantes, contradiction < 0,3, INTERIOR, frontière ≥ MEDIUM (ou axes HIGH) |
| `PROJECTIVE_ONLY` | plan fiable, mais échelle, axes, indépendance, domaine ou frontière faible → rendu automatique de la nouvelle H, suggestion d'orientation LOW si les axes sont faibles |
| `MANUAL_RECOMMENDED` | contradictions ≥ 0,5 ou plan non fiable, sans CURRENT crédible |

Le seuil `score ≥ current + 0,25` n'est plus une preuve suffisante.

## Revue et tests

- `review/placement-e2e-consistency-v1/index.html` :
  - vues SOURCE, CANONICAL GRID, ACTUAL RENDER GRID, FINAL PARQUET, CURRENT, et grille rendue avant correctif ;
  - panneau des confiances ;
  - matrice des 25 scènes.
- `tools/placement-e2e.check.mjs` (invariants, Node) : aller-retour de la H, H canonique contre H rendue sur 24 scènes, taille de raster, détection du mismatch, permutation et inversion d'axes, indépendance à la rotation.
- `tests/test_placement_gate.py` (gate) : repli CURRENT, sélection NEW, contradiction, PROJECTIVE_ONLY, MANUAL, extérieur, UNKNOWN, échelle jamais HIGH, absence de double comptage, scènes clés, absence d'identifiant de scène.
- `tools/placement-e2e.capture.mjs` : Chrome 1440 et 390 DPR2, 5 produits, rotation, mode `--baseline` (flag OFF comparé au code d'avant).
- `tools/placement-e2e-import.check.mjs` : vrai chemin d'import.

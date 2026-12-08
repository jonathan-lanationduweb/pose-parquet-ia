# Renderer realism V1

Statut : `RENDERER_REALISM_V1_PRODUCT_READY_FOR_HUMAN_REVIEW`. Flag **OFF par défaut**. Pas « production ready ».
Origine : benchmark `experiments/renderer-realism-v1/` (verdict `LIGHTING_PIPELINE_IMPROVED_PARTIAL`, variante E).

## Activation

- Analyse : `PPAI_RENDERER_REALISM_V1=1`. La passe qualité ajoute `light.realismV1` à la SceneData.
- Front : le nouveau rendu s'active seul quand la scène porte ces cartes. Sans elles, rendu historique inchangé (vérifié au pixel).
- Comparaison : `?realism=off` force le rendu historique même si les cartes sont présentes.
- Scène déjà figée : `python -m scripts.add_realism_maps <scene.json> <photo> <out.json>` (géométrie inchangée).

## Ce qui change (et seulement cela)

| Couche | Avant | V1 |
|---|---|---|
| Illumination | gain normalisé médiane (exposition perdue) | carte log-luminance multi-échelle, fuite du motif source ≤ 5 % ; exposition `clamp(sqrt(Lsol/Lproduit), 0,6, 1)` |
| Teinte | `lightTint` global (inversé sur bois orangé, ±8 %) | aucune teinte globale ; teinte locale relative, ×0,5, bornée [0,94 ; 1,06], luminance 1 |
| Contact | halo issu du masque × déficit | écart observé dans la photo près des contours, portée 2 % du grand côté, atténuation [0,45 ; 1] |
| Lames droites | décalage fractionnaire (faux joint au milieu) | lame alignée sur une lame source entière + variation par lame (rangée, lame, 180°, ±4 % luminance, ±1,5 % chaud/froid) |
| Bâton rompu / Point de Hongrie | — | ancien système de lames conservé ; seuls lumière, contact et exposition changent |

Non intégré : reflets/spéculaire (non validés), micro-relief (artificiel), correction des hautes lumières près des fenêtres (`WINDOW_HIGHLIGHTS_NOT_SOLVED`). Le réglage MATTE/SATIN/GLOSS n'a pas d'effet physique dans V1.

## Format SceneData

`light.realismV1 = {version, illumination{width,height,encoding:"png-rg-u16",scale:16384,data}, tint{..."png-rgb-offset128",scale:1280}, contact{..."png-gray-u8",min:0.45}, stats, provenance}`. Illumination et teinte : grille ≤ 512 px ; contact : pleine résolution. Toutes les cartes couvrent le cadre source entier (uv normalisés) : alignement identique à la photo master, aux masques et au ViewTransform.

## Code

- `app/services/realism_maps.py` : calcul et encodage (OpenCV/NumPy).
- `app/services/floor_scene.py` : appel, passe qualité uniquement.
- `web/scene/projective-v2-core.js` : shader (uniforms `useIllum`, `useContact`, `useVariation`, `useJointFix`).
- `web/scene/projective-v2-adapter.js` : décodage/upload une fois par photo, statistiques texture en cache.
- `web/scene/renderer.js` : attente du décodage dans `preparer()`. `web/scene/schema.js` : champ conservé.
- Validation : `tools/renderer-realism.capture.mjs`, `tools/renderer-realism.upload.check.mjs`, `scripts/verify_renderer_realism.py`, `tests/test_realism_maps.py`.

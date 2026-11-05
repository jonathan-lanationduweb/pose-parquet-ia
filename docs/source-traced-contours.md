# Contours source explicites — application à petite-piece

Le contour du pied `chaise-pied-avant-droit` dans `web/data/scenes/petite-piece.json` reprend le tracé présenté à l’utilisateur et accepté pour application (« ok vasy »). Il ne s’agit pas d’une alpha GT humaine certifiée. Aucun autre objet ni paramètre caméra/sol/lumière de la scène n’a été changé.

## Contrat

`Occluder.contourPolicy` vaut `automatic` par défaut. Les sources de segmentation restent sur ce comportement. La valeur explicite `source-traced` désigne un contour éditorial tracé sur la photo et accepté pour application ; elle n’est jamais déduite d’un score de modèle.

Le frontend et le schéma Pydantic préservent ce champ. Le constructeur de masques prépare les objets automatiques comme auparavant (refiner et protection Conservative). Les contours source sont rasterisés séparément, trous compris, puis fusionnés par couverture alpha, une seule fois, sans raffinement couleur ni marge automatique. Les autres objets gardent leur protection, même en cas de recouvrement. Les strokes manuels Add gardent leur fonctionnement existant.

La carte fusionnée continue d’alimenter le renderer V4 et ses ombres de contact. Le cœur du pied utilise les pixels de la photo source. Le moteur de matériau, CameraModel, FloorPlane et les réglages de lumière ne sont pas modifiés. Les cartes dérivées restent préparées depuis les masques de la photo ; changer de parquet ne reconstruit pas ces masques.

## Vérification

- `tools/source-traced-occlusion.check.mjs` : structure de 1 px, couverture alpha partielle exacte, aucune marge autour du contour source, recouvrement automatique conservé et cohérence des statistiques.
- `tools/conservative-occlusion-v1.check.mjs` : comportement automatique existant inchangé.
- `tests/test_source_traced_occlusion.py` : défaut automatic, round-trip camelCase et rejet d’une politique inconnue.
- `tools/source-traced-application-v1.check.mjs` : comparaison avec les fichiers avant modification, matrices métriques identiques, RGB source exact dans les pixels opaques, cache photo réutilisé pour trois produits. Chargement réel du catalogue à 1440 et 390 px.
- Contrôles sofa, thin-legs, plant et chambre : mêmes hashes de masques et de rendus avant/après. Seule petite-piece change.
- Comparaison structurelle JSON : seuls le polygone et la politique de ce pied ont changé. Les autres occultations et toutes les autres données de scène sont identiques.

Résultats privés : `review/source-traced-application-v1/render-tests.json`, `data-tests.json`, `comparison-applied-400.png` et captures du vrai chemin catalogue. Les baselines préservent aussi les changements non commités des lots précédents. Aucun commit, push, merge ou rebase réalisé.

Cette correction est activée pour le seul pied tracé. Elle ne résout pas les contours approximatifs des autres objets, ni l’extraction des photos importées. Ne pas marquer un masque automatique comme source-traced pour cacher son incertitude.

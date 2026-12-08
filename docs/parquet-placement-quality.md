# PARQUET PLACEMENT QUALITY — 2026-10-29

Comparaison locale : http://127.0.0.1:8770/ — visualiseur : http://127.0.0.1:8000/tools/product-concept.html?dev=1&prefetch=0

## ROOT CAUSE

Quatre défauts concrets, situés avant le matériau :

1. `metricFloor` décomposait le quadrilatère historique, mais ne sélectionnait pas de nouveau plan à partir des VP déclarés. Avec un seul VP, les scènes importées pouvaient donc conserver un repère centré sur l’image malgré une direction architecturale oblique mesurée. La grille elle-même suivait ce mauvais repère.
2. `normalizeScene` supprimait le `principalPoint` des photos recadrées, ainsi que rôle/poids/composante homogène des VP. Le point principal était ensuite implicitement ramené au centre. Les scènes `salon-angle` et `chambre-parisienne` déclarent pourtant explicitement un centre de projection décalé.
3. Le solveur Python excluait un horizon au-dessus du cadre, puis `estimate_perspective` bornait l’horizon à 12–75 % de la hauteur. Une vue plongeante physique peut avoir un horizon négatif ; la chambre testée fournit une paire cohérente autour de −6.8 % de la hauteur.
4. Les indices d’inliers RANSAC se rapportaient à la liste privée de verticales, mais le score proche des plinthes les relisait dans la liste originale. Le support géométrique était donc parfois attribué aux mauvais segments.

Les images avant/après conservent le même matériau, les mêmes réglages de lumière et les mêmes masques. Pour les quatre scènes importées, les JSON comparés sont strictement identiques après retrait du champ `camera`. Aucun gain n’est attribué à un nouveau foreground.

## CAMERA MODEL

Caméra pinhole source, focale en pixels, hauteur en mètres. Le contrat Python transporte maintenant `focalPx` sans passer uniquement par un FOV arrondi, et peut conserver `principalPoint` normalisé. Les anciennes scènes restent valides grâce aux champs optionnels.

Le solveur navigateur compare le plan actuel, les paires de VP orthogonales plausibles, et une famille bornée de candidats pour le cas à un VP. Il conserve le plan stable quand le gain de score est inférieur à 0.15. Une convention caméra-centrique est utilisée : la rotation caméra peut être identité et le pitch/roll est alors porté par la normale du plan. C’est une représentation équivalente du même pinhole, pas un second warp 2D.

Le centre de l’image reste une **hypothèse** quand le point principal n’est pas fourni. Aucune nouvelle mesure absolue de hauteur ou de focale n’est inventée.

## HORIZON

Les horizons mesurés à deux VP peuvent désormais se trouver entre −0.5 et 0.85 hauteur d’image ; les anciens replis restent bornés conservativement. Le gate ne refuse plus mécaniquement une vue plongeante parce que l’horizon est hors cadre. Les contrôles de plan dégénéré, sol derrière la caméra et données non finies restent présents.

Les captures `13-*-horizon.png` isolent la ligne d’horizon ; les données JSON gardent ses coordonnées exactes lorsqu’elle sort du cadre.

## VANISHING POINTS

Les indices des segments de support sont corrigés et testés avec des verticales intercalées. Le front conserve les rôles et poids des VP ; les familles explicitement étiquetées chevrons/joints/texture ne deviennent pas des axes de murs. Les VP de poids faible ne sont pas promus en preuve forte.

Deux directions orthogonales permettent d’inférer une focale sous hypothèse de point principal connu. Un seul VP ne suffit pas à mesurer toute la caméra : le second axe est construit orthogonalement avec focale/horizon supposés et le résultat reste `approximate`. Les captures `14-*-vp.png` distinguent coordonnées réelles et repères affichés au bord quand un VP est hors champ.

## FLOOR PLANE

Le nouveau plan a des axes U/V unitaires et orthogonaux. Les mètres sont obtenus avec la hauteur caméra déclarée ou supposée, non avec la taille CSS. Le plan est infini ; le quad de rendu couvre l’intersection avec le frustum, et seuls les masques existants limitent sa visibilité. Il reste continu sous les meubles.

L’origine est ancrée au repère source précédent quand il est physiquement visible. Le sens/signe des axes est rapproché du repère précédent pour éviter une rotation arbitraire de 90°. Les origines métriques partagées entre zones continuent à décaler la même trame. Aucun offset par filename ou sceneId n’est présent dans le solveur.

## FLOOR BOUNDARY

Aucun algorithme de masque ou d’occlusion modifié. `02-current-floor-mask.png` montre le masque seul et `09-floor-boundary.png` son bord rouge sur la photo. Le contrôle de couverture existant est conservé.

`boundaryImageAlignment` reste explicitement `null` : la cohérence du bord avec les vrais pixels doit être inspectée dans cet overlay. Le score de visibilité des rayons et la couverture du masque ne sont pas présentés comme une précision de segmentation.

## METRIC SCALE

Les dimensions produit et joints restent exprimées en mètres. Le mode de diagnostic utilise exactement la partition métrique du renderer, avec repères de 10 cm, 50 cm et 1 m. Les tests existants couvrent notamment 90/92/150 mm et 450/500/600 mm, y compris des longueurs non entières de tuile.

L’échelle absolue n’est pas mesurable dans une photo seule sans référence : une hauteur supposée de 1.5 m reste une hypothèse. Les valeurs métriques et la plausibilité sont exposées sans les appeler dimensions mesurées de la pièce.

## ORIENTATION

Les axes sont issus des directions de la pièce, pas d’une orientation écran fixe commune à toutes les images. L’angle utilisateur est appliqué ensuite dans le plan. Les tests 0/90° et changements de produit ne changent ni caméra ni FloorPlane.

Les lames droites existantes utilisent une disposition à joints décalés (running bond). Il ne s’agit pas de deux nouveaux types de matériau distincts. Des captures supplémentaires comparent ce mode à 0/90°, le bâton rompu et le Point de Hongrie avec leurs profils produit existants.

## GRID BEFORE / AFTER

Galerie : `review/parquet-placement/index.html`. Neuf références : table/chaises, séjour, chambre plongeante, couloir profond, pièce bleue, petite pièce, deux photos recadrées et contrôle incliné de 2.5°.

Le contrôle incliné est explicitement dérivé d’une vraie photo avec la même transformation appliquée à ses références : ce n’est pas une nouvelle photo réelle indépendante. La grille utilise des carrés de 50 cm. Les corrections les plus visibles concernent le repère oblique de la salle à manger et les photos recadrées. Les calibrations déjà cohérentes, comme la pièce bleue, servent de contrôles stables.

## FLAT PARQUET BEFORE / AFTER

`05-current-flat-parquet.png` / `06-new-flat-parquet.png`. `FLAT_PARQUET_DEBUG` est accessible dans **Diagnostic DEV**. Il utilise la vraie partition des lames et les joints métriques, une couleur uniforme, aucune texture de bois ni éclairage complexe. WebGL et le repli Canvas prennent en charge ce diagnostic. Des guides de bord d’environ un pixel source rendent les cellules lisibles en flat ; ce sont des traits DEV, pas une augmentation de la largeur physique des joints du matériau final.

Le mode est compilé/activé pour DEV ; la géométrie des matériaux de production n’a pas été réécrite. Le composite V4 est conservé et son mode diagnostic existant sans lumière est réutilisé.

## FINAL PARQUET BEFORE / AFTER

`07-current-final.png` / `08-new-final.png` : même produit, même lumière et mêmes masques. `before-after.png` résume une grille et un flat avant/après. Les rendus supplémentaires de `salon-angle/` montrent lames/running bond, bâton rompu et Point de Hongrie.

Il reste des défauts de contours/objets présents avant ce lot ; ils ne sont pas cachés avec flou, transparence ou assombrissement. Ce lot ne les revendique pas comme corrigés.

## QUALITY SCORE

`placementQuality` est un score heuristique **non calibré**, pas une probabilité. Il expose candidat choisi, scores des alternatives, paramètres de chaque caméra/plan, résidu angulaire aux VP d’entrée, écart d’horizon, visibilité des rayons du sol, plausibilité d’échelle, hypothèses et temps de résolution. Une pénalité explicite conserve l’incertitude de l’échelle et du cas à un VP.

Le round trip projection/inverse mesure une cohérence numérique interne. Le résidu aux VP mesure l’ajustement aux estimations fournies, qui servent aussi à résoudre la caméra : ni l’un ni l’autre ne prouve une erreur géométrique réelle nulle. La comparaison photographique reste nécessaire.

Raffinement local borné : focale ×0.85/1/1.15 et horizon ±1.2 % hauteur dans le cas à un VP ; pitch, yaw et origine en découlent géométriquement. Pas d’optimisation arbitraire de la hauteur pour faire paraître le score meilleur.

Avant reveal, le produit garde la photo tant qu’un quality pass est annoncé comme pending. La normalisation/sélection caméra précède le rendu hors écran. Le frame n’est présenté qu’après ces étapes et les contrôles existants. Si le quality pass échoue, la photo reste affichée ; aucune version grossière n’est révélée en remplacement. Les anciennes réponses sans quality pass explicite restent compatibles (`not-requested`).

## PERFORMANCE

Sur ce poste : sélection navigateur médiane **1.90 ms**, maximum **7.10 ms** sur les neuf références. Analyse caméra Python sur les quatre photos : **84–140 ms**, sans nouvelle inférence.


Cache mémoire borné à 32 géométries, clé sur dimensions source, intrinsics, VP et repère. Changer produit, motif, largeur ou angle réutilise cette géométrie. Le ViewTransform affine est recalculé pour l’affichage si le viewport change, sans résoudre à nouveau la caméra. Les changements de produit à la première utilisation peuvent encore payer la fabrication de leur texture : ce n’est pas une réanalyse caméra.

## TESTS

- Suite Python complète : **601 passed**, deux avertissements de dépréciation déjà présents, environ 5 minutes.
- Projection GPU réelle : 660 points ; erreur maximale image <0.00005 px et masque source <0.00009 px.
- Projection/inverse, VP unique, point principal recadré, horizon négatif, cache, ancien SceneData et types Python.
- ViewTransform : 72 probes portrait/paysage, cover/contain/zoom/crop ; dimensions métriques et 40 000 probes de bâton rompu.
- Vrai produit : caméra/plan identiques en 1440 et 390×844 DPR2 ; produit et orientation sans analyse ; dernière intention conservée lors d’un changement rapide de pièce.
- Reveal contrôlé : photo conservée en attente, frame après qualité, échec conservant la photo, ancienne photo rejetée.
- 25 scènes pré-calculées contrôlées : aucune nouvelle scène bloquée ; les scènes déjà cohérentes gardent leur plan. Huit repères changent, dont deux scènes auparavant refusées passent en approximation.
- Masques et occlusions des quatre comparaisons importées inchangés ; aucune donnée GT nécessaire ni créée.

Preuves privées : `matrix.json`, `summary.json`, `catalogue-geometry.json`, `mobile-desktop.json`, `reveal-gate.json`, `python-camera-performance.json`, `patterns.json`, `pytest.log`, captures PNG et `index.html`, sous `review/parquet-placement/`.

Replay : `python -m scripts.benchmark_parquet_placement --prepare` (masques privés V5 requis), puis les scripts Node `tools/parquet-placement*.check.mjs` avec `PPAI_PLAYWRIGHT_CORE` configuré. Le contrôle incliné est une fixture dérivée locale ; ses fichiers privés doivent être conservés pour le replay de cette capture.

## FILES MODIFIED

Production : `app/services/camera_geometry.py`, `app/services/floor_scene.py`, `app/schemas/scene_data.py`, `web/scene/schema.js`, `web/scene/floor-projection.js`, nouveau `web/scene/placement-solver.js`.

Diagnostics DEV / reveal : `web/scene/renderer-gl.js`, `web/scene/renderer-canvas.js`, `web/product/local-renderer.js`, `web/product/diagnostic-layers.js`, `web/product/geometry-review.js`, `tools/product-concept.html`.

Validation / documentation : `tests/test_camera_geometry.py`, `scripts/benchmark_parquet_placement.py`, `tools/parquet-placement.check.mjs`, `tools/parquet-placement-review.check.mjs`, `tools/parquet-placement-mobile.check.mjs`, `tools/parquet-placement-reveal.check.mjs`, `tools/parquet-placement-patterns.check.mjs`, ce rapport.

## GIT STATUS

Branche conservée : `feature/foreground-seed-recovery-v6`. Aucun commit, push, merge, rebase ou force push. Les modifications locales préexistantes SAM2, audit de dépendances et logo sont conservées ; elles ne sont pas attribuées à ce lot. Les photos, scènes de comparaison et rapports privés sous `review/` ne sont pas ajoutés à Git.

## LIMITATIONS

Un VP seul, une focale a priori ou une hauteur supposée ne donnent pas une calibration métrique absolue. Les miroirs, meubles obliques, distorsions optiques et directions non Manhattan peuvent encore tromper l’estimation de lignes. Le score ne remplace pas la revue de la grille sur la photo. Les poses marquées approximatives ne deviennent pas des mesures certaines.

Les masques/occlusions n’ont pas été améliorés ici. Une meilleure projection peut rendre leurs erreurs existantes plus visibles. Aucun modèle, bibliothèque, catalogue ou outil d’annotation n’a été ajouté ou modifié dans ce lot.

## VERDICT

`PARQUET_PLACEMENT_IMPROVED_PARTIAL`

Une différence géométrique observable est fournie sur les vrais rendus, avec grille et flat pour l’isoler. L’intégration et les invariances sont testées. La calibration absolue et les vues sous-contraintes restent à valider humainement ; ce verdict ne promet pas une pose parfaite sur toute photo.

# Placement assisté V3

**Verdict : PLACEMENT_ASSISTED_V3_READY_FOR_HUMAN_REVIEW.**

Le parcours produit est désormais PHOTO → GRILLE → VALIDATION → PARQUET. Auto V2 reste l’initialisation. Aucun nouveau score ou solveur automatique n’a été ajouté dans ce lot. La validation visuelle ne devient pas une mesure de la pièce.

## Règle de révélation

- HIGH_CONFIDENCE : `placementResolved=true`, rendu direct, sous réserve des contrôles physiques existants.
- APPROXIMATE / MANUAL_REVIEW : `placementResolved=false`, photo originale et grille 50 cm, sans nouveau parquet. Les captures statiques, comparaison, rendu CPU/GPU et retours tardifs ne contournent pas cette règle.
- « La perspective est correcte » confirme la photo, enregistre les paramètres et autorise le rendu. Une confirmation invalide est atomique : elle ne remplace pas la caméra précédente.

## Réglage proposé

Trois grandes poignées tactiles de 44 px : ligne jaune, direction bleue, direction rose. La première grille utilise exactement les matrices Auto V2 ; accepter sans déplacer préserve ces matrices. Le déplacement recalcule la caméra pinhole et son plan orthonormal. L’inclinaison d’horizon existante, les points de fuite hors cadre, le principal point décentré et les directions à l’infini restent possibles. Aucun warp 2D du rendu.

L’aide se limite à « Alignez les lignes avec les directions de la pièce » et « La grille doit suivre le sol ». Lorsqu’une direction approche une famille architecturale cohérente, un repère pointillé et le bouton facultatif « Aligner sur les repères » sont proposés. Le snap ne s’impose jamais.

Le curseur facultatif « Taille des lames » applique un facteur borné 0.65–1.50 au mapping physique existant. Il ne change pas la caméra, les axes, l’horizon ou les dimensions nominales du produit. Les états MEASURED_REFERENCE, PLAUSIBLE_REFERENCE, ASSUMED_REFERENCE, UNKNOWN restent distincts ; une référence plausible ou une simple confirmation visuelle ne devient pas mesurée.

## Cache et durée

La calibration reste en mémoire dans la session, par identité de photo, avec une limite de 24 entrées : caméra, projections du plan, principal point, horizon/axes, état d’échelle, guides, ajustement, validation géométrique et placementQuality. Elle survit à l’éviction de la préparation lourde des images. Produit, teinte, largeur, motif, orientation et réouverture de la photo n’entraînent pas un nouveau solveur. Un rechargement complet de la page ouvre une nouvelle session. Aucune photo n’est conservée par ce mécanisme sur le disque ou envoyée à un service tiers.

## Neuf scènes de revue

Les neuf dossiers contiennent 01-original, 02-auto-grid, 03-corrected-grid, 04-auto-flat, 05-corrected-flat, 06-auto-final et 07-corrected-final. Les textures « auto » sont des diagnostics DEV uniquement ; elles ne sont pas révélées dans le parcours produit non validé.

| Scène | Intervention de revue |
|---|---|
| thin-legs | Guides ajustés visuellement par l’agent |
| sofa | Contrôle stable conservé après inspection |
| plant | Contrôle stable conservé après inspection |
| dark | Guides ajustés visuellement par l’agent |
| chambre | Contrôle stable conservé après inspection |
| petite-piece | Guides ajustés visuellement par l’agent |
| chambre-parisienne | Guides ajustés visuellement par l’agent |
| salon-angle | Guides ajustés visuellement par l’agent |
| tilted-control | Contrôle stable conservé après inspection |

Ces cinq corrections ont été effectuées par l’agent sur les photos, sans optimisation d’un nouveau score ; quatre contrôles ont été conservés. Leur provenance est `agent-visual-review-not-human-ground-truth`. Elles ne constituent pas une validation humaine ni une preuve d’échelle absolue. Une personne doit encore juger les paires de grille, flat et final. Les contours/occlusions existants sont conservés et leurs défauts éventuels restent visibles. Le contrôle incliné est une rotation d’une photo existante.

## Tests exécutés

- `placement-assisted-v3-state.check.mjs` : résolution explicite, branche HIGH, matrices initiales inchangées, cache, échelle séparée, refus atomique, absence de promotion d’une référence plausible en référence mesurée.
- `placement-assisted-v3.check.mjs` : parcours normal sans DEV, photo table/chaises, analyse de segmentation rejouée depuis la référence pour isoler ce lot, vrai endpoint de lignes, vrais trois gestes (CDP touch sur mobile), grille avant confirmation, GPU après confirmation, trois produits et rotation sans nouvelle analyse. À réglages source identiques, projection identique sur desktop/mobile ; la quantification souris/doigt n’est pas confondue avec un changement de caméra.
- `placement-assisted-v3-cache.check.mjs` : changement de photo pendant l’étape, refus d’une ancienne confirmation, réouverture approuvée, taille des lames modifiant les pixels mais pas la caméra, annulation d’un réglage restaurant l’approbation.
- `placement-assisted-v3-review.check.mjs` : neuf paires via le vrai rendu WebGL, appel normal bloqué avant validation, diagnostic DEV séparé ; réouverture de la première photo après neuf scènes avec la même caméra validée.
- `parquet-placement-reveal.check.mjs` : le quality pass d’analyse reste obligatoire ; sa réussite montre d’abord la grille. Échec et résultat périmé ne révèlent pas de parquet.
- `auto-calibration-v2.check.mjs`, `parquet-placement.check.mjs` : corrections antérieures VP / principal point / horizon négatif, inverse, cache et géométrie manuelle conservées.
- `camera-gpu.check.mjs` : 660 points ; erreur de projection maximale 0.000049 px, masque source 0.000085 px.

## Réactivité observée

La préparation de grille interactive utilise un raster de 720 px au maximum et regroupe les déplacements dans requestAnimationFrame. Ce raster ne modifie jamais les paramètres source de la caméra. Les grilles de revue restent produites à la résolution complète de diagnostic.
- 1440 px, DPR2 : dernier rafraîchissement 53.6 ms ; 1 analyse de photo et 1 extraction de contraintes pour trois changements de produit et une rotation.
- 390 px, DPR2 : dernier rafraîchissement 33.0 ms ; 1 analyse de photo et 1 extraction de contraintes pour trois changements de produit et une rotation.

Ces mesures proviennent de Chrome headless sur le PC de test, pas d’un téléphone physique. Elles ne constituent pas une garantie 60 fps. Les captures 390×844 DPR2 ont été inspectées : les trois poignées et les boutons ne se masquent pas.

## Expérience modèle séparée

**ROOM_LAYOUT_MODEL_NOT_USEFUL pour l’intégration de ce lot.** Un seul candidat a été exécuté : [GeoCalib officiel](https://github.com/cvg/GeoCalib). Il fournit des intrinsèques et une direction de gravité ; son point principal est supposé centré. Il ne fournit pas directement les deux axes horizontaux de la pièce, donc le banc conserve l’orientation dans le plan existante. Voir la [description officielle](https://github.com/cvg/GeoCalib/blob/main/README.md).

Les neuf photos ont été inférées localement sur CPU, médiane 11.5 s. Sept grilles candidates ont été générées ; deux photos déclarant un principal point décentré ont été refusées pour cette comparaison plutôt que de perdre cette information. Les grilles table/chaises et séjour se compriment excessivement avec ce candidat. Le gain multi-scènes sans régression n’est pas démontré : aucune intégration automatique, aucune nouvelle dépendance de production. Les sorties, durées et empreinte des poids sont dans experiments/. Aucun modèle générique de profondeur n’a été ajouté.

Le code officiel et Kornia sont placés uniquement dans review/placement-assisted-v3/experiments/. Le script `scripts/experiment_room_layout_v3.py` ajoute ces répertoires à son propre processus puis exécute les neuf inférences ; il ne modifie pas l’environnement du serveur. Le code et les poids officiels conservent leurs licences respectives décrites dans le dépôt source. Les photos ne quittent pas le PC.

## Fichiers de ce lot

- `web/scene/placement-state.js` : validation, sérialisation par photo, initialisation des guides.
- `web/scene/renderer.js` : verrou moteur, cache de calibration indépendant de la préparation lourde et facteur d’échelle du mapping.
- `web/scene/auto-calibration.js` : uniquement géométrie du réglage manuel (horizon incliné / infini), textes courts et préservation des états d’échelle ; Auto V2 inchangé.
- `web/product/placement-controls.js` : étape, gestes, grille rapide, alignement proposé, validation, taille des lames.
- `web/product/local-renderer.js` et `tools/product-concept.html` : pont, invalidation des captures et parcours produit avant révélation.
- `web/product/diagnostic-layers.js` : commentaire actualisé ; algorithmes de diagnostic conservés.
- Outils de test V3, test de reveal actualisé et script expérimental isolé.

## Git et limites

Branche conservée : feature/foreground-seed-recovery-v6. Aucun merge main, rebase, force push, commit ou push distant. Le dossier review et ses données/photos/poids restent ignorés par Git. Les modifications antérieures non commitées du dépôt sont conservées et ne sont pas attribuées à ce lot.

Le parcours assisté est prêt à être essayé par une personne ; la précision visuelle finale dépend de la validation des repères par cette personne. La géométrie n’est pas déclarée mesurée et les masques/occlusions ne sont pas corrigés par ce lot. Une entrée dépourvue de toute initialisation physique reste sur la photo et doit reprendre le chemin de définition du sol existant.

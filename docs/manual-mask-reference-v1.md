> Mise à jour : le contour présenté dans cette expérience a été accepté pour application et est désormais activé avec la politique source-traced. Voir [la correction appliquée](source-traced-contours.md). Les résultats ci-dessous décrivent le test historique avant application ; utiliser le nouveau harnais source-traced-application-v1 pour rejouer avant/après.

# Test de référence : pied de chaise de petite-piece

Le test montre deux causes distinctes sur cette photo : **un contour stocké incorrect**, puis **une protection Conservative qui remet une petite marge d’ancien sol autour du contour corrigé**.

## Ce qui a été comparé

1. Photo source 1600×1067.
2. Masque et rendu actuels.
3. Polygone corrigé envoyé dans le constructeur de masques existant (refiner + Conservative), puis rendu avec l’éclairement global figé.
4. Alpha de référence appliquée directement dans la zone du pied, après ces étapes automatiques, avec le même shader V4. Cette version distingue le problème de silhouette de la capacité du compositor à afficher l’objet.

Le contour a été tracé visuellement par l’assistant sur la photo agrandie, puis rasterisé avec une couverture de pixel à 8× dans une petite ROI. **C’est un candidat à valider par l’utilisateur, pas une annotation humaine ni une GT alpha certifiée.** Le pied est parfois mélangé à son ombre au niveau du contact ; sa limite subpixel reste discutable.

## Défaut trouvé dans les données

Fichier : `web/data/scenes/petite-piece.json`, objet `chaise-pied-avant-droit`.

Le polygone existant mesure 0,012×1600 ≈ **19,2 px de large** et s’arrête à 0,876×1067 ≈ **ligne 935**. Sur la source, ce pied mesure visuellement environ 5–7 px et descend vers la ligne 1028. Le masque actuel ne protège aucun pixel du cœur du pied de référence sur **91 lignes**, de 937 à 1027 incluses.

Cette scène indique `source: precalibrated` et charge des contours déjà présents dans son JSON. Ce test **ne démontre pas une défaillance d’OneFormer** : il démontre d’abord un défaut dans la représentation foreground actuellement fournie au renderer pour cette pièce de démonstration.

## Résultat visuel

Le contour corrigé rétablit le pied entier et retire la grosse bande de sol. Avec le constructeur de masques courant, un liseré plus fin réapparaît. Avec la référence directe, le même compositor affiche un pied beaucoup plus propre, sans reconstruction de couleur ni nouveau modèle.

Il peut rester des pixels mixtes et une limite de contact approximative : ce test ne garantit pas une qualité parfaite à 400 %, ni une généralisation à toutes les photos. Mais il fournit une preuve concrète que réécrire la projection ou ajouter un modèle n’est pas nécessaire pour supprimer le défaut principal de **ce pied**.

## Contrôles

- Même image, BTRPF39009, angle 0, paramètres d’éclairement et géométrie.
- Matrices métriques et hash des données light/source inchangés.
- Aucune nouvelle analyse du renderer entre les deux alphas directes : compteur 1 → 1.
- Masque initial chargé dans le test identique au masque du simulateur actuel : écart maximal 0.
- 2737 pixels alpha changés dans une zone de 10550 pixels ; aucun changement alpha hors de cette zone pour la référence directe.
- Parmi ces changements : 1994 pixels passent sous le seuil de protection et 442 retrouvent une protection au seuil 128. Ces nombres ne sont pas des TP/FP sans référence humaine.
- Écart RGB source sur les pixels opaque du rendu direct : 0.
- Comparaison sans contact shadow, désactivée identiquement dans les deux diagnostics : aucun écart hors de la zone de masque.
- Comparaison V4 normale : les ombres de contact dépendent de l’alpha, leur support peut donc changer jusqu’à 24 px autour de la zone. Aucun écart hors de ce support. Les paramètres et la formule V4 restent identiques.

## Suite justifiée

Faire valider le contour candidat, puis corriger les contours stockés des pièces de démonstration et contrôler leur provenance. Tester séparément la marge Conservative sur les structures fines, sans éroder globalement tous les objets. Les photos importées nécessiteront ensuite leur propre évaluation de segmentation : cette expérience ne prouve pas que leur extraction automatique est résolue.

Les scènes de production n’ont pas été modifiées par cette expérience. Aucun modèle/dépendance installé ; aucune opération Git distante. Fichiers reproductibles : `scripts/manual_mask_reference_v1.py`, `tools/manual-mask-reference-v1.check.mjs`, `scripts/report_manual_mask_reference_v1.py`. Résultats privés sous `review/manual-mask-reference-v1/`.

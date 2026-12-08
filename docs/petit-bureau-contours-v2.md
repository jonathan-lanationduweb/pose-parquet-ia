# Petit bureau : contours source et plinthes, version 2

Correction activée dans `web/data/scenes/petite-piece.json`.

- Le secrétaire a un contour de corps repris et trois pieds source distincts, complets.
- Les pieds métalliques restants sont repris ; le pied arrière central absent est ajouté. Le premier pied validé conserve exactement son polygone ; seule sa ligne de contact est mise à jour.
- Deux petits tuyaux du radiateur sont préservés explicitement. Le corps du radiateur conserve sa politique existante : ses intervalles montrent du mur, que le nouveau domaine du sol exclut désormais du parquet.
- Le masque du sol a été repris sur la jonction visible sol/plinthe : l’ancien relevé suivait trop haut les plinthes et coupait aussi le bas du radiateur. Les portions cachées par le mobilier sont interpolées entre les segments visibles.

Il s’agit de données éditoriales pour cette photo de démonstration, sans modèle nouveau ni alpha GT humaine certifiée. Les contours précis utilisent la politique source-traced déjà ajoutée. Les paramètres CameraModel, FloorPlane, lumière et matériaux n’ont pas été modifiés. Le domaine de couverture du sol est distinct du plan de projection ; les matrices métriques sont vérifiées identiques avant/après, pour les deux matériaux.

La scène passe la validation Pydantic (12 occultations dont 10 source-traced). Les paramètres hors occluders, masque du sol et notes sont strictement inchangés. Les rendus utilisent BTRPF39009 (clair) et BTRP26000 / chene-brun (foncé), avec le placement V3 gelé. Un premier essai avait demandé la référence inexistante BTRPF26000 : aucun résultat de cet essai n’est présenté comme validé. Le contrôle a ensuite rencontré un timeout de chargement de page ; il a été borné à DOMContentLoaded et aux ressources locales avant la passe complète réussie.

Vérifications réussies : pixels opaques et pixels hors domaine sol égaux au RGB source, source et matrices inchangées avant/après, alpha et compteur de construction identiques au changement de produit, véritable chargement catalogue à 1440 et 390 px. Les cartes d’éclairement dérivées sont naturellement recalculées depuis le masque corrigé ; leurs paramètres et leur algorithme restent inchangés.

Aucun fichier moteur ou autre scène n’a été modifié dans ce lot. Aucun commit, push, merge ou rebase. Les modifications des lots précédents restent en place. Revue privée : `review/petit-bureau-contours-v2/`, avant/après clair/foncé, gros plans source 200 %, tracés cyan et bord de sol vert, `render-tests.json`, `data-tests.json`.

Reproduction : `scripts/refine_petit_bureau_contours_v2.py` reprend la baseline privée sans dupliquer les notes ; `tools/petit-bureau-contours-v2.check.mjs` génère les captures ; `scripts/report_petit_bureau_contours_v2.py` assemble le rapport et la revue existante sur 127.0.0.1:8777. Playwright core et Chrome doivent être disponibles ; aucune dépendance n’est installée par ces scripts. Le changement ne corrige pas automatiquement les autres photos du catalogue ou les imports.

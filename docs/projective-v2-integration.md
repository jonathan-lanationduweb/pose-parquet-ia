# Intégration du rendu projectif V2 — 5 novembre 2026

Le simulateur principal utilise désormais le shader de `experiments/visualizer-v2/renderer.js`, copié dans un module de production indépendant. Le prototype et ses données restent intacts. Aucun import runtime de `experiments/` ou d'asset de benchmark n'est nécessaire.

## Chaîne réelle

Photo importée ou démo → analyse et confirmation de perspective existantes → masques vivants → homographie inverse issue de la géométrie confirmée → shader V2 → canvas déjà consommé par l'interface. Les corrections au pinceau changent la signature des masques et invalident la préparation V2. Produit, orientation, largeur et échelle ne relancent ni IA ni calibration.

Le plan et la caméra ne sont pas réestimés par le nouveau shader. La transformation image/sol est dérivée du même `zoneTransform` et convertie des coordonnées du carré unité en mètres. Rotation de plan, origine du motif et échelle de placement sont conservées.

## Éclairage et matériaux

Atlas réels du catalogue et mêmes conventions de motifs que le prototype. Composition en RGB linéaire, mipmaps et anisotropie maximale disponible. Une couche photo-dépendante de luminance basse fréquence normalisée par le support sol remplace les passes d'apparence historiques dans cette voie.

La préparation navigateur utilise Canvas blur et une grille lumineuse bornée à 512 px, sigma 4,5 % du grand côté, gain [0,35 ; 1,8]. C'est une adaptation portable de la préparation OpenCV du prototype, pas une reproduction pixel-identique de son GaussianBlur float. Le grain/couleur de l'ancien parquet ne sont pas utilisés comme matériau. Une ombre de contact est dérivée du masque d'objets.

Les masques existants sont conservés sans dilatation supplémentaire imposée : la protection Conservative est déjà incluse et les retouches utilisateur doivent rester effectives. La détection des contours n'est donc pas améliorée par cette intégration. Un contour faux ou une calibration fausse peut toujours produire un résultat faux.

## Compatibilité et repli

V2 est actif par défaut dans le moteur WebGL du simulateur. `?presentation=legacy` garde une comparaison explicite. Les diagnostics flat/grid/compositing continuent à utiliser le moteur historique. Les scènes avec plusieurs zones et les matériaux `exterior_deck` utilisent également l'ancien moteur pour préserver leurs fonctions spécifiques. Sans WebGL, le chemin Canvas existant reste disponible. Une erreur du shader entraîne un repli dont la raison figure dans les diagnostics de présentation.

Ni modèle IA, ni dépendance Python, ni catalogue, ni règle de validation de perspective, ni flag Skirting n'a été modifié. L'intégration ne supprime pas la confirmation manuelle des perspectives approximatives.

## Vérifications exécutées

- 30 rendus : 5 scènes connues × 3 produits × viewport 1440/390 (mobile DPR2).
- Scènes : bureau-vide, thin-legs, chambre, petite-piece, premibel-entree.
- Produits : CHENF36014, BTRPF39009, POINF36005.
- Moteur V2 réellement utilisé, sans fallback sur ces 30 rendus.
- Pixels entièrement protégés : erreur RGB maximale 0/255 sur ces captures.
- Géométrie et masques identiques lors des changements de produit ; compteur de préparation lumière inchangé.
- Orientation, largeur, échelle, zoom : géométrie et construction des masques inchangées.
- Sélection de démo via l'interface principale et bouton réel de confirmation de perspective sur desktop/mobile.
- Tests existants `world-pattern-metric.check.mjs` et `placement-assisted-v3-state.check.mjs` : PASS.
- Syntaxe Node des trois modules : PASS.

Les tests d'entrée photo emploient des scènes connues et leur analyse existante : ils ne constituent pas une validation de segmentation sur de nouvelles photos. Le test mobile est une émulation Chrome, pas une mesure sur appareil physique.

Données et captures : `review/projective-v2-integration/tests.json`, `public-ui-tests.json` et `index.html`.

## Fichiers de ce lot

- `web/scene/projective-v2-core.js` : shader V2 repris directement.
- `web/scene/projective-v2-adapter.js` : adaptation des données vivantes, lumière et caches.
- `web/scene/renderer.js` : branchement dans paint, diagnostics et repli.
- `tools/projective-v2-integration.check.mjs`, `tools/projective-v2-public.check.mjs` : tests navigateur.

Aucun commit, push, merge, rebase ni changement de branche. Les modifications préexistantes du dépôt ont été conservées.

Verdict : intégration fonctionnelle du moteur de présentation V2 ; validation visuelle utilisateur à poursuivre. Aucun verdict de précision automatique, de segmentation parfaite ou de généralisation photographique.

## Mise à jour : aperçu immédiat

À la demande utilisateur, une perspective techniquement utilisable déclenche désormais le rendu directement. Le panneau ne s’ouvre plus automatiquement. « Ajuster la perspective » reste une action facultative. `resolvedBy=automatic-preview` distingue cet affichage d’une confirmation humaine, et la capsule indique « Perspective estimée · ajustement facultatif ». Les géométries invalides restent bloquées. Aucun score de calibration n’est promu et aucun contour n’est modifié. Tests dédiés : `tools/automatic-preview.check.mjs`, résultats `review/automatic-preview/tests.json`.

## Cuisine de la capture : contours et hautes lumières

La scène `cuisine-ilot` avait des propositions sémantiques irrégulières (12 occludeurs, dont de petits fragments parasites). Son contact sol/éléments fixes a été retracé à partir de la photographie source, avec un masque éditorial `source-traced`, et la grille d’aération est conservée comme trou de sol. Provenance : tracé par agent, non validé humainement, uniquement pour cette scène de catalogue. Aucun branchement algorithmique par identifiant de scène et aucune prétention à corriger la segmentation des imports.

Le shader de production V2 diffère maintenant explicitement du prototype sur un point : une compression des hautes lumières conserve la texture des bois clairs lorsque le gain dépasse 1, au lieu de laisser le clamp final écrêter le matériau en blanc. Caméra, plan et projection métrique effectifs restent identiques avant/après sur cette cuisine. Cambridge : 13 935 pixels de sol presque blancs (RGB >= 250), puis 0 après correction. Ce nombre mesure l’écrêtage de cette capture, pas le réalisme ou une précision de segmentation.

Les 30 rendus de non-régression desktop/mobile ont été rejoués avec succès. Captures cuisine et script : `review/kitchen-placement/`, `tools/kitchen-placement.check.mjs`. La correction ne transforme pas les scènes connues en corpus indépendant.

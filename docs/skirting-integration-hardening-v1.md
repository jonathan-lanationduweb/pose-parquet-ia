# Skirting V3 — intégration renforcée, validation indépendante insuffisante

Date : 4 novembre 2026. Aucun commit/push/merge/rebase. V3 gelée, aucune règle de détection modifiée.

## INTEGRATION AUDIT

Deux parcours explicites :

- Import utilisateur : photo -> /v1/analyze-room -> masque -> Skirting automatique si flag ON -> SceneData -> visualiseur. Aucune consultation du fichier de revue, aucun champ client pour injecter une décision.
- Démo : catalogue/analyzeScene(precalibrated) -> GET /v1/demo-scenes/{id} -> registre de démos connu -> source réelle + domaine précalibré -> décision humaine valide > automatique autorisé > baseline -> SceneData -> moteur WebGL2 normal.

Le serveur accepte seulement un fichier de décisions choisi côté configuration (`PPAI_SKIRTING_REVIEW_FILE`). Le défaut est vide. `PPAI_SKIRTING_ALLOW_TEST_REVIEWS=False` ; son ouverture exige aussi le mode développement. Aucun paramètre d'URL n'autorise une décision de test sur cette API. Sans serveur compatible, le front statique garde sa baseline.

Point important : le masque de l'ancien benchmark d'analyse n'est pas toujours le domaine précalibré de la démo. Une acceptation dans ce contexte n'est pas transférable silencieusement. La nouvelle page `review/skirting-demo-review-v1/compare.html` prépare les quatre sources sur les domaines réellement chargés par le simulateur ; l'ancienne revue d'analyse reste séparée. Par exemple, chambre est déjà correcte sur le domaine précalibré, alors que son masque issu de l'analyse permettait une coupe. Cela ne constitue pas une modification de V3.

## PHOTO HASH / BASELINE HASH / CANDIDATE HASH

SHA-256 des bytes du fichier photo exact. Masque binaire canonique uint8 C-order, en-tête versionné comprenant largeur/hauteur, puis SHA-256. Même convention pour le candidat complet. La résolution, algorithmVersion et candidateVersion sont contrôlées. Une correction manuelle exige aussi le hash JSON canonique de sa géométrie et reste liée à la photo et au baseline. Les contextes périmés retournent explicitement `review_ignored:<raison>`.

Le format d'export est désormais `ppai-skirting-human-review/2`. Les anciens exports V1 ne sont pas appliqués : une nouvelle revue est nécessaire. Les caches sont bornés et leur clé dépend du contenu de la source, de la scène, du fichier de décisions et de la politique.

## POLYGON VALIDATION / HOLES ROUNDTRIP

Coordonnées numériques finies, couples x/y, bornes source, au moins 3 sommets, aire non nulle, pas de sommets répétés ni d'auto-intersections. Convention explicite : coordonnées de BORDS de pixels, x dans [0,width], y dans [0,height], rasterisation aux centres de pixels. Les polygones manuels ne sont pas des listes de centres inclusifs de l'ancien format.

Les masques candidats sont sérialisés en rectangles de runs exacts ; les trous restent des zones vides. Des géométries outer/holes explicites sont également lisibles. Donut, pixels isolés et contacts diagonaux : export -> import JSON -> rasterisation bit-identique, hash identique. Les fonctions n'ajoutent jamais de sol.

## PIXEL IDENTITY

`review/skirting-integration-v1/pixel-matrix.json` : 25 scènes, baselineHash, v2Hash, v3Hash et comparaison numpy pixel par pixel. **25/25 identiques entre V2 et V3.** Ce résultat ne signifie pas que les contours sont justes ; il prouve l'absence de différence dans ce lot.

L'ancien rapport ne possédait pas les hashes de référence : l'identité avec cet ancien fichier ne peut pas être prétendue sur la seule égalité état + quantité. Le script humain retourne désormais « non prouvé » en l'absence de hash historique. Le nouveau rapport constitue une référence reproductible. SHA-256 de skirting.py : `3dbf39977c6d5b5875c21f4698095b2f77a169e4ddeaa980e142e1eb3e271839`, identique avant/après.

## WEBGL INTEGRATION

6 cas Chrome réels, renderer **WebGL2** exigé : 1440 et 390 DPR2, chacun baseline / correction manuelle test-only / décision dont photoHash est invalidé. Chargement par le catalogue normal et l'API réelle, confirmation de perspective par le bouton normal, application matière BTRPF39009, overlay, zoom et captures.

Caméra, projections métriques, lumière et matière ont les mêmes hashes entre variantes. Le contour valide change les pixels et la couverture. Le contour invalide restitue exactement les hashes de frame et de couverture du baseline. Le zoom ne modifie pas caméra/plan. Aucune erreur JavaScript. La correction artificielle est volontairement un petit rectangle dans le sol ; elle ne doit jamais être interprétée comme une correction réelle de plinthe.

Les figures et l'index sont sous `review/skirting-integration-v1/`. Le workflow de revue (accepter/refuser/corriger, persistance, export/import) a aussi été testé en Chrome à 1440 et 390 DPR2, décisions exclusivement test-only. 51 tests Python ciblés passent ; Ruff passe sur les fichiers du lot.

## HUMAN REVIEW STATUS

**WAITING_FOR_HUMAN_VALIDATION**. Zéro décision humaine réelle. Les quatre démos sont préparées, aucune décision n'est inventée. Les décisions du test navigateur sont des données test-only, exclues par défaut de l'application.

## INDEPENDENT CORPUS / CORPUS COMPOSITION

Emplacement privé préparé : `datasets/private-real/skirting-validation-v1/`. Manifeste initialisé, sources de démo/pilote exclues. Cible 20 nouvelles photos distinctes ; 0 disponible et 0 référence humaine, confirmé par l'utilisateur. Protocole dans `docs/skirting-independent-validation-v1.md` ; outil de tracé source seule dans `scripts/templates/skirting_independent_annotation.html`.

Diversité planifiée : plinthes blanches/noires/bois, couleurs proches, murs clairs/sombres, parquet/carrelage/tapis, portes/chambranles, radiateurs, meubles contre mur, peu de sol, perspectives fortes, pièces petites/profondes et inclinaison naturelle. Aucun de ces quotas n'est déclaré couvert en l'absence de sources.

## USEFUL CUTS / FALSE CUTS / GOOD ABSTENTIONS / MISSED CUTS

Non évalués sur corpus indépendant. Les compteurs zéro du manifeste vide ne sont pas des observations validées. Une annotation de source indépendante du candidat est exigée ; la classification après dévoilement exige un humain et son jugement du besoin de correction. Une abstention prudente reste une correction manquée si une correction était effectivement nécessaire.

## COVERAGE / FALSE CUT RATE

Non calculables : dénominateurs absents. Les taux sont null, jamais « 0 % d'erreur ». Le rapport prévoit automaticCoverage selon la définition demandée, usefulCoverage pour distinguer les corrections utiles, et falseCutRate parmi les actions effectivement jugées.

## TILT RESULTS

Pas de nouvelles photos naturellement inclinées disponibles : **NOT_EVALUATED**. Aucun résultat FAIL SAFE/BAD CUT inventé. Horizon scalaire et inclinaison demeurent un risque critique.

## RESOLUTION RESULTS

Stress test sur quatre scènes CONNUES, hors corpus indépendant : versions natives, 75 % et 50 %. Huit variantes, sept changements d'état ; deux changements d'application (chambre, native CONFIDENT, réduites ALREADY_CORRECT). Salon reste sans coupe mais change d'état ; petite-piece passe à ALREADY_CORRECT ou AMBIGUOUS ; piece-claire devient NOT_PRESENT à 50 %.

Masques, géométries normalisées et états sont rapportés dans resolution.json. Les IoU globales des candidats ne doivent pas masquer les changements d'action ou les erreurs locales. Sensibilité documentée ; aucun seuil modifié pour la faire disparaître.

## RISKS

- CRITIQUE : OVERFIT non évalué sur nouveaux cas ; WALL_FLOOR_SEGMENTATION ; HORIZON ; IMAGE_TILT.
- MOYEN : WOOD_WOOD, WHITE_WHITE, BLACK_BLACK, DOORFRAME, RADIATOR : pas de preuve indépendante ; RESOLUTION : sensibilité observée sur les scènes connues.
- WEBGL : intégration fonctionnelle couverte sur les deux viewports ; qualité de coupe réelle toujours à juger par un humain. Les mêmes photos ne prouvent pas la généralisation.

## FEATURE FLAG

`PPAI_SKIRTING_SEPARATION=False`, vérifié via les réglages locaux. Aucun changement du seuil de 3 %. Le serveur de test local a explicitement autorisé les seules décisions test-only ; ce réglage n'est pas le défaut et ne constitue pas une activation production.

## V4 JUSTIFIED YES/NO

**NON à ce stade.** Aucun échec récurrent établi sur un nouveau corpus indépendant. V3 demeure gelée. Le changement de résolution est documenté sans réajustement.

## FILES

- app/services/skirting_review.py : contrat strict, hashes, rasterisation exacte et priorité.
- app/services/skirting_demo.py ; app/api/demo_scenes.py : résolveur fiable des seules démos.
- app/main.py ; app/core/config.py : route et paramètres OFF par défaut.
- web/scene/analyzer.js : résolution normale des démos, fallback baseline statique.
- scripts/skirting_human_review.py ; scripts/templates/skirting_human_review.html : export V2 lié au contexte.
- scripts/prepare_skirting_demo_review.py : revue sur domaines précalibrés réels.
- scripts/skirting_integration_matrix.py : matrice de hashes et stress résolution.
- scripts/skirting_independent_validation.py ; scripts/templates/skirting_independent_annotation.html : préparation du holdout et référence aveugle.
- tests/test_skirting_review.py ; tests/test_skirting_integration.py : contrats et non-régression.
- tools/skirting-integration-webgl.check.mjs ; tools/skirting-review.check.mjs : tests réels Chrome.
- docs/skirting-independent-validation-v1.md ; présent rapport ; mise à jour de la politique de docs/skirting-human-review.md.

Données et captures privées dans review/, corpus privé dans datasets/private-real/. Les changements antérieurs du dépôt n'ont pas été réinitialisés.

## GIT

Aucun commit, push, merge ou rebase. Branche conservée : feature/foreground-seed-recovery-v6.

## VERDICT

**SKIRTING_V3_INTEGRATION_HARDENED**

**SKIRTING_V3_INDEPENDENT_VALIDATION_INSUFFICIENT**

Aucun SAFE_TO_ENABLE. Attente des quatre revues humaines et de nouvelles photos indépendantes.

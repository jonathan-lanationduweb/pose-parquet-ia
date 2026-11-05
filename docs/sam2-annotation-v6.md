# SAM2 — annotation interactive V6

## SAM2 AVAILABILITY

Disponible et exécuté localement avec Python 3.12.10, Torch 2.14.0+cpu, torchvision 0.29.0+cpu et Transformers 5.17.0 déjà installés. Aucun paquet supplémentaire installé dans `.venv`. Torch n’a pas accès à CUDA dans cet environnement ; le code d’annotation utilise explicitement le CPU, deux threads, sans VRAM.

L’adaptateur image `Sam2Model` / `Sam2Processor` de Transformers évite une installation du dépôt SAM2 et de ses extensions CUDA. Les poids sont chargés avec `local_files_only=True`, sans code distant ; aucun téléchargement n’est fait à l’ouverture de l’outil. Le chargement est paresseux au premier appel. Le statut vérifie fichiers et présence des paquets ; une erreur d’inférence conserve les outils manuels.

Sources primaires : [API image SAM2 Transformers](https://huggingface.co/docs/transformers/model_doc/sam2), [poids Meta Tiny](https://huggingface.co/facebook/sam2.1-hiera-tiny), [poids Meta Small](https://huggingface.co/facebook/sam2.1-hiera-small), [dépôt Meta](https://github.com/facebookresearch/sam2). Poids Apache-2.0 ; Transformers Apache-2.0. Le dépôt Meta contient aussi des composants sous BSD-3-Clause ; il n’est pas installé par ce lot.

## MODEL / VARIANT TESTED

SAM2.1 Hiera Tiny et Small, FP32 sur CPU. Small retenu par défaut pour l’annotation : dans la première série, il rejette mieux le fond du miroir ; le pied reste continu avec les deux variantes. Des clics supplémentaires changent cette comparaison sur la plante : aucune supériorité universelle n’est déduite de ces quelques essais. Ce choix est une observation visuelle sur ces scènes, pas un classement par GT humaine. Small reste une petite variante ; Large n’a pas été téléchargé.

| Variante | Poids octets | Médiane embedding s | Corrections min–max ms | Pic processus MiB |
|---|---:|---:|---:|---:|
| tiny | 155,908,064 | 8.07 | 277–399 | 995 |
| small | 184,305,280 | 10.52 | 263–534 | 1004 |

Révisions fixes : Tiny `de431c4043854a71d8101e17995dfe596bf101a5`, Small `ee5bba1d82bb8749febdf90f45e84b687142ba03`. Le setup écrit une empreinte SHA256 des poids dans chaque manifeste privé. Les deux variantes sont testées séquentiellement, pas chargées ensemble.

```powershell
# Poids uniquement, aucun pip install implicite :
.\.venv\Scripts\python.exe -m scripts.setup_sam2_annotation --variant small
.\.venv\Scripts\python.exe -m scripts.foreground_annotation_v6 --port 8768
# Variante Tiny facultative :
.\.venv\Scripts\python.exe -m scripts.foreground_annotation_v6 --port 8769 --sam-model review/sam2-annotation-eval/tiny
```

Sur une installation neuve, installer le stack sémantique optionnel du projet dans un environnement dédié à l’annotation si souhaité ; choisir explicitement les roues Torch CPU. Les versions réellement utilisées sont indiquées plus haut. Le serveur manuel seul ne dépend ni de Torch ni de Transformers. Les poids restent sous `review/`, hors Git.

## ANNOTATION WORKFLOW

Version en cours : `http://127.0.0.1:8768/` sur ce PC. L’ancienne instance 8766 n’est pas remplacée silencieusement.

1. Choisir la photo, renseigner son nom, puis sélectionner **SAM 2 · Clics et boîte**.
2. Cliquer avec **+ Clic objet**. Un nouvel objet est créé si nécessaire ; sélectionner sa catégorie. SAM n’attribue pas automatiquement une catégorie sémantique.
3. Si une partie seulement est sélectionnée, utiliser **Boîte objet**, ajouter des clics + sur les parties oubliées et − sur le fond inclus par erreur. La boîte cible l’objet ; elle n’est pas la ROI bleue d’évaluation.
4. Pour un pied ou une tige : cocher **Détail haute résolution dans la boîte**. Le crop garde les pixels source et ajoute du contexte. Un clic hors de ce détail est rejeté avec un message : élargir la boîte ou désactiver Détail.
5. **Utiliser le masque courant comme aide** est facultatif, décoché par défaut : V5.1, une proposition SAM ou des corrections manuelles peuvent servir de prompt dense. Un mauvais masque initial peut biaiser la correction ; le désactiver pour repartir des clics.
6. Inspecter à 100/200/400/800 %, en overlay, contour seul ou original. Compléter au pinceau, à la gomme ou avec **Incertain** ; undo/redo conserve les différentes bases de proposition et ne restaure jamais une approbation.
7. Relire la catégorie, les contours et le vrai sol dans la ROI bleue. Ajuster **Zone à examiner** si nécessaire. Une ROI automatique s’élargit avec les nouvelles propositions ; une ROI redessinée manuellement reste sous contrôle humain. La ROI proposée autour du masque est seulement une aide : elle ne prouve pas que son fond est réellement du sol.
8. Cocher la relecture puis **Valider cet objet**. La validation globale explicite reste disponible. **Enregistrer le brouillon** seul ne crée aucune GT.

Les trois sources d’aide restent combinables : V5.1, SAM2, dessin manuel. Les références SAM sont immuables et séparées du dataset humain dans `review/sam2-annotation-proposals`. Conserver ce cache pour rouvrir les bases des propositions et les éditer ; les PNG humains exportés restent autonomes pour les métriques.

Une sortie SAM seule porte `AUTOMATIC_PROPOSAL`, `humanReviewed=false`, `humanConfirmed=false`. Une validation humaine exportée porte `annotationMode=sam-assisted-review`, `proposalSource=sam2`, `humanReviewed=true`, `humanConfirmed=true`, `humanDrawnFromScratch=false`. Les gestes ultérieurs révoquent cette validation. Les chemins arbitraires, références périmées, mauvaises dimensions et masques modifiés sont refusés.

## SOURCE RESOLUTION PRECISION

Points, boîtes, tracés et ROI sont en coordonnées photo source. Le zoom 100 % signifie un pixel source pour un pixel CSS, indépendamment du DPR ; 800 % signifie huit pixels CSS. L’overlay et la photo partagent la même transformation.

SAM calcule ses features à sa résolution interne (1024), **pas** à une résolution native arbitraire garantie. Le post-traitement restitue un masque logique booléen aux dimensions exactes de la photo ; le crop Détail est replacé par offsets entiers, sans changer la taille finale. Aucun feather ou alpha manuel n’est demandé. La restauration de dimensions ne peut pas recréer un détail que SAM aurait manqué : inspection et correction source restent nécessaires.

## THIN OBJECT TEST

Tests synthétiques : traits de largeur 1, 2, 3, 4, 5 pixels conservés exactement après sauvegarde/rechargement et chargement GT, sur une image 97×83 non liée au viewport. Un tronçon de 50 pixels reste exactement de surface `50 × largeur`. Incertain peint en centres de pixels est exclu du domaine valide. Ces tests prouvent le transport/raster source, pas le rappel de SAM sur de vrais objets fins.

Essais photo : pied de chaise/table en crop détaillé, plante et tige. Les clics ont été vérifiés visuellement sur la photo source à fort zoom ; les premiers clics de benchmark placés à côté du pied ont été corrigés avant les mesures finales. Le pied réel utilisé est plus large que 1–5 pixels : il n’est pas présenté comme un succès SAM sur un pied réel de 1 pixel. Les tiges fines, franges et reflets restent à relire. Un clic négatif de l’essai plante Small n’a pas été respecté par le masque : les clics sont des indications au modèle, pas une garantie pixel parfaite. Ce résultat doit être corrigé ou marqué Incertain avant confirmation. Aucun score de précision réelle ni halo « résolu » n’est revendiqué sans GT humaine.

## INTERACTION LATENCY

Cinq scènes : canapé, chaise, pied, plante, tapis ; deux variantes ; une proposition initiale puis une correction conservant l’embedding. La correction plante utilise quatre clics supplémentaires dont un sur la tige et des exclusions du fond ; les autres cas deux. Les tableaux comparent les mêmes prompts, pas des métriques de GT. Les coordonnées et durées exactes sont dans les JSON privés.

L’embedding est recalculé à chaque photo ou changement de crop Détail, puis réutilisé pour les clics suivants. Les temps « clic » incluent décodage et retour au masque source, sans le transport HTTP ni la compression PNG/JSON. Le tout premier import Torch/Transformers peut porter le premier appel au-delà de 30 s sur ce PC ; cette initialisation n’est pas cachée dans une promesse de clic instantané. Le test réel Chrome a donc un délai CPU de 120 s. Le modèle reste chargé pour les requêtes suivantes. Test réel Chrome Small : premier clic complet 49.98 s (imports + chargement + embedding + transport), puis boîte de correction 460 ms de décodage, embedding réutilisé. La capture `real-click-sofa.png` montre la proposition obtenue, encore non validée ; coussins, plaid et jonctions restent à vérifier.

Une seule inférence à la fois ; l’interface reste utilisable. Les nouvelles corrections pendant un calcul sont regroupées pour le recalcul suivant. Une réponse arrivée après changement de photo, d’objet, de workflow ou de geste est rejetée. Sauvegarde et validation attendent la fin de la proposition. La fermeture d’une page pendant le calcul ne déclenche pas une seconde réponse HTTP.

## MEMORY

Environ 1 GiB de pic processus lors des essais, imports et buffers compris ; ce n’est pas la mémoire incrémentale du décodeur. RAM totale inspectée : 15.69 GiB, environ 1.24 GiB libre au contrôle initial. Pas de VRAM utilisée. Un seul modèle et un seul embedding sont conservés par serveur d’annotation. Ne pas lancer inutilement plusieurs instances chargées en parallèle sur ce poste.

## FALLBACK

SAM2 est facultatif. Les propositions V5.1, dessin manuel, gomme, Incertain, zones négatives et sauvegarde fonctionnent sans ses poids ou paquets. Une erreur SAM ne valide rien. **+ Zone de sol contrôlée** reste entièrement humain et n’utilise pas SAM.

Le serveur existant relance automatiquement son `EvaluationRunner` après chaque sauvegarde validée : dès que 5 objets positifs / 3 catégories / 1 zone négative sont réellement validés, le pipeline V6 existant reprend sans nouveau prompt. SAM n’est jamais une prédiction évaluée à la place de OneFormer / V5.1 / OneFormer local.

À la fin de ce lot : aucun objet réel ni zone négative n’a été validé par l’automatisation. Les illustrations `FINAL HUMAN GT` de la galerie portent donc explicitement « EN ATTENTE DE VALIDATION HUMAINE ». Aucun résultat SAM ne remplit artificiellement le gate.

## FILES MODIFIED

- `scripts/sam2_annotation_v6.py` : aide SAM2 locale, cache d’embedding, prompts et stockage immuable.
- `scripts/setup_sam2_annotation.py` : setup explicite des poids épinglés et manifests.
- `scripts/benchmark_sam2_annotation.py` : essais privés et galerie, sans validation humaine simulée.
- `scripts/foreground_annotation_v6.py` : routes locales, provenance, option modèle et reprise de l’évaluation existante.
- `scripts/foreground_proposals_v6.py` : résolution des références SAM, confirmation humaine requise.
- `tools/foreground-annotate.html`, `.css`, `.js` : interactions, zoom source et vues.
- `tests/test_sam2_annotation_v6.py`, `tools/sam2-annotation-v6.check.mjs` : tests synthétiques et UI.
- `docs/sam2-annotation-v6.md`, lien dans `docs/foreground-v6.md`.

Aucun fichier de CameraModel, FloorPlane, matériau, renderer WebGL, lighting V4, contact compositor ou OneFormer de production modifié dans ce lot.

## TESTS

67 tests Python foreground/annotation/SAM2 réussis. Ruff et mypy sur les modules concernés. Tests Chrome : prompts +/−, masque précédent, undo/redo, rechargement, validation explicite, rejet anti-stale, zoom 100/200/400/800 %, vues overlay/contour/original. Toutes les approbations automatisées utilisent exclusivement des fixtures synthétiques isolées. Revue des vraies photos en desktop et mobile 390×844 DPR2, sans POST d’annotation ni erreur JavaScript.

Les anciennes régressions V5.1 assistée/manuelle sont également rejouées. Les preuves privées restent dans `review/sam2-annotation-eval/`, notamment `index.html`, résultats Tiny/Small, captures desktop/mobile, détails agrandis et `ui-results.json`. Le test du vrai parcours Chrome génère une proposition sur le canapé sans enregistrer de relevé humain.

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_sam2_annotation_v6.py tests/test_foreground_annotation_v6.py tests/test_foreground_assisted_v6.py tests/test_foreground_understanding_v5.py
.\.venv\Scripts\python.exe -m scripts.benchmark_sam2_annotation --variant tiny
.\.venv\Scripts\python.exe -m scripts.benchmark_sam2_annotation --variant small
.\.venv\Scripts\python.exe -m scripts.benchmark_sam2_annotation --review
```

Pour les contrôles UI, définir `PPAI_PLAYWRIGHT_CORE` vers le module Playwright local et `PPAI_ANNOTATION_URL` vers le serveur à jour, puis lancer `node tools/sam2-annotation-v6.check.mjs`. Les données réelles V5/V5.1 privées sont nécessaires au benchmark ; il ne télécharge aucune photo.

## GIT STATUS

Branche conservée : `feature/foreground-seed-recovery-v6`. Aucun commit/push, merge, rebase ou force push dans ce lot. Les changements locaux préexistants d’audit des dépendances et de logo sont conservés. Photos, poids, cache SAM, GT et galeries privées ne sont pas ajoutés à Git.

## VERDICT

`SAM2_ANNOTATION_ASSIST_READY_FOR_HUMAN_REVIEW`

L’outil permet clic/boîte → proposition → corrections → inspection → validation explicite. Ce verdict concerne l’aide à l’annotation, pas la qualité finale du foreground V6 du visualiseur. Les parties ambiguës restent Incertain ou à corriger ; aucune GT humaine n’est inventée et aucune amélioration du parquet de production n’est annoncée par ce lot.

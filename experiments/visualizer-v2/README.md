# Visualizer V2 — prototype local parallèle

Double-cliquer `tools/visualizer-v2.cmd`, puis ouvrir le benchmark depuis la page.
Le lanceur démarre le serveur local sur `127.0.0.1:8896` s'il n'est pas déjà lancé.
Le renderer ne charge aucun modèle IA. Pour une photo personnelle, le serveur relaie une seule demande vers le service d'analyse existant sur le port 8000. Le lanceur démarre ce service s'il est absent, avec les modèles déjà installés et les téléchargements désactivés. Il ne remplace pas un service déjà en cours.

Pour arrêter le serveur, terminer le processus Python dont la ligne de commande contient `experiments/visualizer-v2/server.py` (ou Ctrl+C en lancement manuel).

## Lancement manuel

Depuis la racine du dépôt :

```powershell
.venv\Scripts\python.exe experiments/visualizer-v2/server.py
```

Page : `http://127.0.0.1:8896/tools/visualizer-v2.html`

Benchmark : `http://127.0.0.1:8896/review/visualizer-v2-benchmark/index.html`

## Reproduction du benchmark

Serveur démarré, exécuter **dans cet ordre**, depuis la racine :

```powershell
node experiments/visualizer-v2/capture-current.mjs
node experiments/visualizer-v2/capture-materials.mjs
.venv\Scripts\python.exe experiments/visualizer-v2/prepare.py
node experiments/visualizer-v2/benchmark.check.mjs
node experiments/visualizer-v2/alignment.check.mjs
.venv\Scripts\python.exe experiments/visualizer-v2/review.py
```

Les scripts Chrome utilisent le Playwright déjà présent dans le runtime local. Pour un autre poste, définir `PPAI_PLAYWRIGHT_CORE` vers le module Playwright installé. Aucun téléchargement de navigateur ou de dépendance n'est requis ici.

`assessment.py` contient les observations rédigées après la revue visuelle de cette livraison. Ne pas les réutiliser comme une évaluation automatique après des modifications.

## Contrat du renderer

Entrées figées : photo source, floorMask, occluderMask, lightLayer précalculée, deux homographies inverses et atlas d'apparence identique à CURRENT.

Chemin de rendu : `app.js` → `view-transform.js` + `renderer.js`, sans renderer historique.

Les captures de référence et d'apparence utilisent le moteur historique pour garantir des matériaux identiques dans le benchmark. L'adaptateur d'import charge séparément le seul helper `buildConservativeOcclusion` pour protéger les objets. La projection et le rendu restent indépendants.

Le rapport détaillé se trouve dans `review/visualizer-v2-benchmark/REPORT.md`.

## Importer une photo personnelle

Cliquer « Importer ma photo » et choisir JPEG, PNG ou WebP (20 Mo maximum). La photo s'affiche pendant l'analyse. Après détection du sol et des obstacles, V2 applique le parquet ; vérifier la perspective, puis utiliser « Ajuster la perspective » et « Valider » si nécessaire.

La photo master reste en mémoire dans la page. Pour les très grandes images, le rendu conserve le ratio et utilise au maximum 4096 pixels de côté et 8 mégapixels. L'export utilise cette résolution de rendu, affichée dans le diagnostic. Aucune photo personnelle n'est écrite sur disque par le pont V2.

Produit, motif, échelle, orientation, zoom et retour entre la photo importée et les scènes de démonstration ne relancent pas l'analyse. Une seule photo personnelle est conservée dans la session. Une nouvelle sélection remplace la précédente après réussite. En cas d'échec, la photo reste affichée sans parquet et un message explique le problème. L'annulation empêche l'application d'une réponse tardive ; une inférence déjà démarrée peut finir en arrière-plan dans le service existant.

Le pont réutilise les polygones sol/objets et le helper Conservative existants. Il n'importe ni CameraModel, ni FloorPlane, ni le renderer historique. La projection vient d'OpenCV. Les sols à plusieurs niveaux ne sont pas fusionnés : seul le plan dominant est traité et l'interface le signale. La référence CURRENT est désactivée sur une photo personnelle, puisqu'aucune capture de comparaison correspondante n'existe.

Les masques restent expérimentaux : pieds fins, surfaces réfléchissantes, tapis et pièces très encombrées peuvent nécessiter des corrections que cette interface V2 ne propose pas encore. Une perspective à quatre points ne corrige pas une erreur de masque.

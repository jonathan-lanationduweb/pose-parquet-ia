# DEPENDENCY AUDIT — 2026-10-29

## Périmètre et décision

Audit de `pyproject.toml`, des requirements du projet, des distributions de `.venv` et des imports AST de `app/`, `scripts/`, `tests/`. Python 3.12.10, Windows AMD64. Aucun lockfile projet ni `requirements*.txt` racine trouvé. Les versions ci-dessous sont celles effectivement installées, pas des versions proposées.

**Aucun candidat ajouté à l’environnement principal ou activé en production.** Les essais utilisent un environnement séparé sous `review/dependency-audit/eval-venv`. Le renderer WebGL2, le compositing V4, OneFormer et les masques logiques ne sont pas modifiés. Les nouvelles dépendances du benchmark sont épinglées dans `tools/dependency-audit-requirements.txt`, exclusivement pour rejouer cette évaluation.

Le seul changement de déclaration runtime concerne les extras `semantic` et `openvino` : Torch et Transformers vision étaient déjà installés et réellement utilisés par `app/services/floor_semantic.py`, mais non déclarés. L’adaptateur OpenVINO emploie également les tenseurs Torch et le processor Hugging Face. Ces extras rendent explicite ce besoin existant ; la base API reste identique. Aucun paquet n’a été installé dans `.venv` pour ce changement. Les plages de versions ne constituent pas un verrouillage complet du projet.

## Tableau de décision

Dans « ADDED », principal = environnement/runtime du visualiseur ; évaluation = environnement isolé uniquement.

| LIBRARY | ALREADY INSTALLED | REAL USE CASE / alternative actuelle | BENCHMARK | LICENSE | DECISION | ADDED YES/NO |
|---|---|---|---|---|---|---|
| NumPy | Oui 2.5.2 | Arrays, masques, calculs vectorisés | Base des essais, conservée | BSD-3-Clause et notices embarquées | Conserver base | Non |
| OpenCV headless | Oui 5.0.0.93 | Distances, morphologie, composantes, géométrie | Distance exacte 26.11 ms ; composantes 9.83 ms | Apache-2.0 | Conserver base | Non |
| OpenVINO | Oui 2026.4.1 | Inférence existante | Pas de rebenchmark modèle ni téléchargement | Apache-2.0 | Conserver extra | Non |
| FastAPI | Oui 0.141.1 | API existante | pip check / régressions | MIT | Conserver base | Non |
| Pydantic | Oui 2.13.5 | Contrats et validation | pip check / régressions | MIT | Conserver base | Non |
| Pillow | Oui 12.3.0 | Lecture/export images | Utilisé par les crops et planches | MIT-CMU | Conserver base | Non |
| pytest | Oui 9.1.1 | Tests | Régressions foreground/annotation | MIT | Conserver dev | Non |
| SciPy | Oui 1.18.1, aucun import applicatif direct avant audit | EDT exact, calcul spécialisé ; alternative OpenCV | EDT 414.17 ms, sortie float64 12.58 MB | BSD-3-Clause ; notices OpenBLAS/LAPACK/GCC du binaire | Ne pas remplacer OpenCV ; disponible pour évaluation | Non |
| PyMatting | Non ; testé 1.1.16 | Alpha depuis trimap ; alternative `occlusion-refiner.js` | 6 crops photo + 2 cas synthétiques ; détail ci-dessous | MIT | Évaluation seulement ; pas d’activation automatique | Principal NON ; évaluation OUI |
| scikit-image | Non ; testé 0.26.0 | Composantes/squelette ; alternatives OpenCV + contours par cellules existants | label 8.40 ms ; squelette 878.19 ms | BSD-3-Clause principalement, notices incluses | Pas de bénéfice runtime démontré | Principal NON ; évaluation OUI |
| Numba | Non ; testé 0.68.1 | Recherche de seeds profilée ; alternative NumPy existante | 52.76 → 7.85 ms à chaud ; compilation 3.65 s | BSD-2-Clause ; llvmlite et LLVM ont leurs notices | Prototype prometteur, pas d’intégration sans couverture étendue | Principal NON ; évaluation OUI |
| Shapely | Non | Unions/intersections vectorielles futures ; contours exacts et trous déjà couverts par `mask_contours.py` | Non nécessaire : aucun besoin bloquant identifié | BSD-3-Clause ; GEOS embarqué LGPL-2.1 | Ne pas installer actuellement | NON |
| PyOpenGL | Non | Aucun besoin : WebGL2 existant | Non exécuté, conformément à la mission | Notices BSD-style variables par composant, à auditer si usage futur | Aucun deuxième pipeline GPU Python | NON |
| Blender / bpy | bpy absent ; Blender absent du PATH et du dossier standard inspecté | Future GT géométrique synthétique, caméra/depth/normales connues | Aucun benchmark Blender développé ici | Blender complet GPL-3.0 ; fichiers individuels compatibles | Outil séparé futur, jamais runtime actuel | NON |
| Torch / Transformers vision | Oui 2.14.0+cpu / 5.17.0 ; torchvision 0.29.0+cpu | Stack OneFormer déjà importée | Pas d’inférence supplémentaire | Torch : notices composites ; Transformers Apache-2.0 | Déclarer les extras déjà utilisés | Paquets NON ; déclaration OUI |

SciPy n’est requis par aucune dépendance active hors extra recensée dans cet environnement. Son installation historique est documentée dans `docs/FLOOR-SEGMENTATION-EXPLORATORY.md`. L’audit ne la désinstalle pas.

## Compatibilité vérifiée

Les métadonnées installées et celles des roues ont été contrôlées. Python 3.12 satisfait NumPy 2.5.2 (>=3.12), SciPy 1.18.1 (>=3.12), scikit-image 0.26.0 (>=3.11), OpenVINO 2026.4.1 (>=3.10, NumPy <2.6), FastAPI >=3.10, Pydantic >=3.9 et Pillow/pytest >=3.10. Numba 0.68.1 / llvmlite 0.50.0 acceptent Python 3.12 et NumPy 2.5.2 (<2.6). PyMatting demande NumPy, Pillow, Numba et SciPy. Shapely 2.2 demanderait Python >=3.11, NumPy >=1.26 et GEOS >=3.10 ; compatibilité théorique, aucune installation ni exécution.

Sources primaires : [PyMatting et ses prérequis](https://github.com/pymatting/pymatting), [version PyPI](https://pypi.org/project/PyMatting/), [compatibilité Numba](https://github.com/numba/numba/blob/main/docs/source/user/installing.rst), [licence Numba](https://github.com/numba/numba/blob/main/LICENSE), [installation scikit-image](https://scikit-image.org/docs/stable/user_guide/install.html), [licences scikit-image](https://scikit-image.org/docs/stable/license.html), [Shapely](https://shapely.readthedocs.io/en/latest/), [roues Shapely/GEOS](https://shapely.readthedocs.io/en/stable/installation.html). [licence PyOpenGL](https://pyopengl.sourceforge.net/), [licence de Blender complet](https://github.com/blender/blender/blob/main/README.md), [détails Blender](https://www.blender.org/about/license/). Les fichiers de licences des distributions installées restent la référence pour leurs binaires complets.

## PyMatting : comparaison alpha ciblée

Méthode : `estimate_alpha_cf`, RGB float64, solveur CG maxiter 1000, bande inconnue de 4 px autour du masque, seeds minces préservés. Cinq mesures par crop natif ; médiane et p95 des quatre passages après le premier. OpenCV et Numba limités à deux threads. Le comparateur est le vrai `refineOcclusion` de production exécuté sous Node/V8, six passages, sans copie alternative du renderer. Ces temps comparent deux raffinements alpha CPU, pas deux visualiseurs complets.

| Crop natif | Dimensions | Alpha actuel médiane ms | CF premier ms | CF médiane ms | CF p95 ms | Pic processus CF MiB |
|---|---:|---:|---:|---:|---:|---:|
| Pied de chaise | 235×280 | 11.65 | 221.64 | 188.51 | 215.50 | 165.9 |
| Pied de table | 210×220 | 2.39 | 136.03 | 86.03 | 162.92 | 158.5 |
| Plante / tige | 110×210 | 3.09 | 76.67 | 83.13 | 86.38 | 416.8 |
| Bord de tapis | 500×300 | 8.25 | 461.70 | 380.14 | 435.16 | 194.3 |
| Tissu de lit | 320×270 | 3.05 | 163.48 | 214.60 | 219.91 | 171.2 |
| Tissu de canapé | 406×280 | 3.12 | 122.21 | 210.77 | 233.92 | 178.8 |
| Synthétique fin | 240×160 | 5.43 | 70.06 | 115.20 | 143.94 | 154.6 |
| Synthétique doux | 240×160 | 7.12 | 178.22 | 150.21 | 168.64 | 154.7 |

Le tout premier import PyMatting sans cache a pris **181.7 s**, compilation Numba comprise. Les workers suivants avec cache ont encore demandé 4.2–7.3 s d’import, hors temps solveur du tableau. Le pic de 416.8 MB inclut cette première compilation. Tous les pics sont ceux du processus entier (imports compris), pas la RAM incrémentale du solveur ; la mémoire du comparateur Node n’a pas été isolée. Aucun résultat plein cadre 4K n’est déduit de ces petites ROI.

Les huit essais ont conservé les ancrages connus et les seeds fins ; alpha fini entre 0 et 1 ; masque logique non modifié. Les deux scènes synthétiques ont un alpha connu créé séparément : MAE dans la bande inconnue 0.002638 → 0.000732 (fin), 0.013502 → 0.005629 (doux). Sur le cas fin, petite somme d’alpha sur le fond nul : 0 → 0.000626. Ces métriques synthétiques ne prouvent pas une amélioration sur les vraies photos.

Revue visuelle des crops chaise/plante/tapis : CF lisse les marches et crée des transitions plus douces ; les franges du tapis peuvent être lissées. Les erreurs sémantiques déjà fixées dans le trimap restent présentes. Une tige ou un pied absent des seeds ne devient pas automatiquement correct. Pas de GT alpha humaine : pas de score de rappel réel ni de conclusion « halos résolus ». Le V4 utilise aussi une correction de backing plate : changer seulement l’alpha avec le RGB original peut réintroduire des halos. Aucune intégration F/B/couleur dans V4 n’a été faite ou validée ici.

Décision : garder CF comme expérience hors ligne, candidat éventuel pour alpha précalculé, sans remplacer le foreground logique. Le coût à froid, les temps chauds et l’absence de validation humaine interdisent une activation automatique justifiée par cet audit.

## SciPy / scikit-image / Numba

Photo canapé native 1536×1024, mêmes données et connectivité 8. Valeurs médianes chaudes, six passages, un seul poste ; pas de conclusion universelle de performance.

| Opération | Médiane ms | p95 ms | Observation |
|---|---:|---:|---|
| OpenCV distance L2 masque 5 | 9.34 | 14.65 | Approximation existante |
| OpenCV distance L2 exacte | 26.11 | 32.11 | float32, 6,291,456 octets de sortie |
| SciPy EDT exacte | 414.17 | 516.78 | float64, 12,582,912 octets de sortie |
| OpenCV composantes | 9.83 | 12.76 | Nombre de labels vérifié |
| skimage label | 8.40 | 13.34 | Même nombre de labels ; écart faible et variable |
| skimage skeletonize | 878.19 | 935.43 | Analyse de forme, pas conservation de largeur |
| Recherche seeds NumPy actuelle | 52.76 | 111.26 | Boucle réellement profilée |
| Prototype Numba équivalent | 7.85 | 8.93 | Premier appel compilation incluse 3650.95 ms |

Écart maximal EDT exacte OpenCV/SciPy 0.00000763 ; masque 5/SciPy 3.739 px. Ne pas changer silencieusement l’approximation ni les seuils qui en dépendent. La documentation [SciPy EDT](https://docs.scipy.org/doc/scipy/reference/generated/scipy.ndimage.distance_transform_edt.html) précise la distance euclidienne exacte et la sortie float64.

Profil `understand_foreground` : 1.612 s au total ; `_thin_bridges` 0.490 s, LSD 0.369 s, conversions couleur 0.263 s, deux recherches seeds 0.223 s. Le prototype Numba concerne uniquement cette recherche : zéro élément couleur ou erreur différent sur le cas testé, gain chaud ~6.7× du kernel, **pas du pipeline complet**. Couverture multi-scènes/end-to-end et amortissement du démarrage restent à démontrer. Les appels OpenCV C++ ne seront pas accélérés en ajoutant `njit` autour. Aucun décorateur ajouté à l’application.

Shapely n’a pas de besoin démontré ici : `mask_contours.py` suit les cellules du masque et les trous, avec tests OpenCV de parenté. Une union vectorielle future pourrait justifier GEOS, pas cette mission.

## Rejouer l’évaluation

Scripts : `scripts/audit_python_dependencies.py`, `scripts/benchmark_dependency_candidates.py`, `tools/dependency-alpha-reference.check.mjs`. Ne pas les importer dans l’application.

```powershell
.\.venv\Scripts\python.exe -m scripts.audit_python_dependencies
.\.venv\Scripts\python.exe -m venv review/dependency-audit/replay-venv
.\review\dependency-audit\replay-venv\Scripts\python.exe -m pip install -r tools/dependency-audit-requirements.txt
.\review\dependency-audit\replay-venv\Scripts\python.exe -m pip check
$env:NUMBA_NUM_THREADS = "2"
$env:NUMBA_CACHE_DIR = "$PWD/review/dependency-audit/replay-numba-cache"
.\review\dependency-audit\replay-venv\Scripts\python.exe -m scripts.benchmark_dependency_candidates --prepare
node tools/dependency-alpha-reference.check.mjs
$cases = Get-Content review/dependency-audit/cases.json -Raw | ConvertFrom-Json
foreach ($case in $cases) {
  .\review\dependency-audit\replay-venv\Scripts\python.exe -m scripts.benchmark_dependency_candidates --matting-case $case.name
}
.\review\dependency-audit\replay-venv\Scripts\python.exe -m scripts.benchmark_dependency_candidates --numerics
.\review\dependency-audit\replay-venv\Scripts\python.exe -m scripts.benchmark_dependency_candidates --review
```

Les sources privées V5/V5.1 sous `review/foreground-mask-v5` et `review/foreground-mask-v5-1` sont nécessaires. Les scripts ne téléchargent aucune photo, aucun poids, ni ne chargent un modèle. Le replay neuf utilise les pins complets ; l’exécution mesurée a utilisé une overlay read-only vers les paquets de la `.venv` principale et uniquement des roues binaires candidates installées avec `--no-deps`. Les contrôles `pip check` ont réussi dans les deux environnements. `install-report.json` conserve URL/hash des roues réellement installées.

Preuves privées, ignorées par Git : `review/dependency-audit/inventory.json`, `inventory-final.json`, `install-report.json`, `pypi-metadata.json`, `matting.json`, `numerics.json`, `foreground-profile.txt`, `index.html`, `alpha-contact.png`, crops/trimaps/alpha et résultats par cas. Aucune de ces sorties n’est exportée comme GT humaine. Voir `docs/foreground-v6.md` : V6 attend toujours des annotations humaines validées.

## Vérifications finales

- 57 tests foreground V5 / annotation manuelle V6 / révision assistée V6 réussis. Deux avertissements de dépréciation existants dans Starlette/TestClient ; aucune modification liée à ces avertissements.
- Ruff check/format et mypy réussis sur les deux scripts ajoutés.
- Huit essais CF : alpha borné/fini, ancrages et seeds fins conservés ; composantes et parité du prototype Numba vérifiées.
- `pip check` réussi dans le principal et l’évaluation ; inventaire final : PyMatting, Numba, scikit-image, Shapely, PyOpenGL et bpy toujours absents du principal.
- Aucune donnée humaine validée produite par l’audit ; aucun renderer modifié ; aucune opération Git distante.

NO_UNJUSTIFIED_DEPENDENCY_ADDED

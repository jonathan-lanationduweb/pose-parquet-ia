"""Build the private comparison index and the tracked RTMDet evaluation report."""



# Long lines below are literal report/HTML templates.

# ruff: noqa: E501

from __future__ import annotations

import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

R = ROOT / "review/rtmdet-obstacle-eval"

SCENES = ["sofa", "thin-legs", "plant", "chambre", "petite-piece", "empty-control"]

VERDICT = "INSTANCE_SEGMENTATION_CANDIDATES_NOT_VALIDATED"

NOTES = {

    "sofa": "Potted plant déjà détectée : ajout marginal au pied du pot, aucun nouvel objet. GOOD_EDGE / légères franges existantes. Canapé conservé par la baseline.",

    "thin-legs": "Chaises reconnues ; compléments de pieds partiels, parfois de l’ancien sol autour du contact. GOOD_EDGE local, OLD_FLOOR_FRINGE et MASK_TOO_LARGE résiduels. La table de Tiny ne prouve pas un nouvel objet manqué.",

    "plant": "Identifiant historique : la source est une chambre. Lit complété au bord inférieur ; Tiny classe le pouf en chair (sémantique imparfaite), Small ne l’ajoute pas. Pas de récupération démontrée des tiges/feuilles du petit pot. MASK_TOO_SMALL / OLD_FLOOR_FRINGE possibles au contact.",

    "chambre": "Contrôle stable sans ajout accepté aux deux résolutions. Aucun gain revendiqué. Aucun changement final.",

    "petite-piece": "Vrai pied de chaise auparavant tronqué : Tiny en récupère davantage, mais garde une bande d’ancien sol trop large ; Small est moins large mais crée un fragment détaché. DETECTION_PARTIAL_RECOVERY ; MASK_TOO_LARGE / OLD_FLOOR_FRINGE / MASK_TOO_SMALL. Non acceptable comme résultat précis.",

    "empty-control": "Aucune instance au seuil 0,60 et aucun pixel foreground ajouté, Tiny/Small à 640/960. Résultat limité à cette photo vide ; aucun taux général de faux positifs n’est déduit.",

}





def main() -> None:

    rows = {v: json.loads((R / f"{v}-results.json").read_text()) for v in ["tiny", "small"]}

    render = json.loads((R / "render-tests.json").read_text())

    summary = {"verdict": VERDICT, "humanGT": False, "productionEnabled": False, "scenes": []}

    table = []

    timing = []

    for name in SCENES:

        scene = {"scene": name, "inspection": NOTES[name], "humanGT": False, "results": []}

        for res in [640, 960]:

            a, b = [

                next(r for r in rows[v] if r["scene"] == name and r["resolution"] == res)

                for v in ["tiny", "small"]

            ]

            scene["results"].append({"resolution": res, "tiny": a, "small": b})

            table.append(

                f"| {name} | {res} | {a['acceptedCount']} / {a['addedFloorPixels']} | {b['acceptedCount']} / {b['addedFloorPixels']} | {a['timing']['totalWarmMs'] / 1000:.2f} | {b['timing']['totalWarmMs'] / 1000:.2f} |"

            )

        (R / name / "quality.json").write_text(

            json.dumps(scene, indent=2, ensure_ascii=False), encoding="utf-8"

        )

        summary["scenes"].append({"scene": name, "inspection": NOTES[name]})

    keys = [

        "preprocessMs",

        "inferenceMs",

        "postprocessMs",

        "maskResizeMs",

        "gateMs",

        "fusionMs",

        "totalWarmMs",

    ]

    for v in rows:

        for res in [640, 960]:

            selected = [r for r in rows[v] if r["resolution"] == res]

            med = [statistics.median(r["timing"][k] for r in selected) for k in keys]

            timing.append(f"| {v} | {res} | " + " | ".join(f"{x:.2f}" for x in med) + " |")

    report = f"""# Évaluation RTMDet-Ins — 30 octobre 2026



Verdict : **{VERDICT}**.



Détection sémantique prometteuse et coût CPU bien inférieur à SAM2 après filtrage précoce. Un pied de chaise partiellement manqué est complété dans `petite-piece`. Cependant les masques ajoutent aussi de l’ancien sol et des fragments ; Small ne justifie pas une validation automatique. La licence propre aux poids n’est pas explicitement établie. Aucun modèle n’est intégré au routeur standard. Ce verdict ne signifie pas que la détection est inutile : le candidat reste intéressant pour un lot séparé de contours, après clarification des poids.



## Environment / compatibilité



Windows, Intel Core 5 120U (10 cœurs / 12 processeurs logiques), deux threads Torch. Environnement principal vérifié intact : Python 3.12, Torch 2.14.0+cpu, MMDetection absent. Aucun wheel MMCV officiel correspondant à Torch 2.14 n’a été trouvé (index HTTP 404). Pas de compilation ni installation dans `.venv`.



Évaluation isolée : `review/rtmdet-obstacle-eval/venv`, Python 3.11.15, Torch 2.1.0+cpu, torchvision 0.16.0+cpu, MMCV 2.1.0, MMDetection 3.3.0, MMEngine 0.10.7, NumPy 1.26.4, OpenCV 4.10.0.84. NMS CPU natif testé. Le fichier privé `environment-lock.txt` contient toutes les versions. Installer cette ancienne pile n’est pas proposé comme changement du runtime produit.



L’amorçage Python/Torch a nécessité un téléchargement CPU d’environ 185 Mo, extraction et dépendances ; ce coût d’installation ponctuel n’est pas une mesure d’inférence.



## License / checkpoint provenance



Vérification initiale enregistrée dans `preflight.json` avant les deux téléchargements.



- **Framework** : [MMDetection 3.3.0 Apache-2.0](https://github.com/open-mmlab/mmdetection/blob/v3.3.0/LICENSE). Les notices et conditions de redistribution du code doivent être conservées. Ce constat ne vaut pas autorisation automatique sur les poids.

- **Code du modèle** : RTMDet dans le même dépôt, couvert par sa licence de projet ; aucune licence distincte de code RTMDet trouvée dans les configurations examinées.

- **Poids** : liens officiels depuis le [model index RTMDet](https://github.com/open-mmlab/mmdetection/blob/v3.3.0/configs/rtmdet/README.md). Aucun texte séparé explicitant les droits propres aux deux checkpoints n’a été trouvé. Statut : `WEIGHT_LICENSE_UNRESOLVED`, aucune validation de redistribution propriétaire. Pas d’affirmation que les poids seraient interdits ; la preuve est incomplète.

- **Entraînement** : COCO2017 ; backbone CSPNeXt préentraîné ImageNet selon les configurations officielles. Aucun dataset ni préentraînement supplémentaire téléchargé. `backbone.init_cfg=None` empêche un téléchargement implicite.

- **Dataset** : [conditions COCO officielles](https://github.com/cocodataset/cocodataset.github.io/blob/master/dataset/termsofuse.htm), annotations sous CC-BY 4.0 ; copyright des photos distinct, appartenant aux auteurs. La consultation complète de cette source a été précisée après le préflight. Cela ne tranche pas les droits des poids dérivés. Les termes ImageNet n’ont pas été audités comme autorisation de redistribution de ces checkpoints.



SHA256 calculés après téléchargement et préfixes comparés aux noms officiels :



- Tiny, 22 757 492 octets : `ec670f7ee9e20bd7931e15f15b7016f7fe531baaab81f2e6153382d046111885`.

- Small, 40 976 121 octets : `fdc5d7ec327cf46dba079d664be98a853e80936098c1778edf5ffb726b084908`.



URLs complètes et provenance : `checkpoint-manifest.json`. Les deux fichiers `.pth` restent privés et ignorés.



## Méthode / gate



Exactement les cinq sources SAM2 et le contrôle vide existant. Résolutions : grand côté 640 et 960, ratio conservé, padding carré natif. Seuil de score **0,60 avant reconstruction des masques**, égal au seuil du gate ; aucun ajustement par scène. Les sorties conservées sont les détections après ce seuil, pas les logits sous le seuil. Le passage initial à 100 masques/score faible est gardé dans `tiny-ungated-score-results.json` comme diagnostic incomplet, pas mélangé aux mesures finales.



Par instance : classe/id réels du checkpoint, score non calibré, bbox source, masque booléen source dans `instances.npz`, décision et raisons dans `result.json`. Le postprocessing natif restaure les masques avant binarisation ; un bord inférieur/droit manquant de 1–2 pixels par arrondi natif peut être complété par zéro, jamais étiré. Le padding réellement appliqué est enregistré.



Whitelist : chair, couch, bed, dining table, potted plant. Pas de classe COCO rug, radiator ou cabinet inventée ; pot seul et mobilier spécifique ne sont pas garantis. Tapis conservés par la baseline.



Gate : bbox finie et valide dans la source, classe autorisée, score ≥0,60, ≥12 pixels de masque/sol et ≥1 % de contact avec le domaine sol, ≥4 nouveaux pixels de protection, limites d’aire par instance et cumulées, support de contours ≥0,25. Une instance presque absente du foreground exige score ≥0,80 et support ≥0,40. Le contact est un **proxy d’intersection masque/sol**, pas une preuve physique du pied ; les résultats montrent sa limite. Pas d’union aveugle. Budget maximal 18 % du domaine sol, toujours complété par inspection qualitative.



## Tiny results / Small results



Instances acceptées / nouveaux pixels protégés dans le domaine sol, **avant** Conservative. Ce nombre n’est ni un TP ni une surface d’objet correcte.



| Scène | Entrée | Tiny instances/pixels | Small instances/pixels | Tiny warm s | Small warm s |

|---|---:|---:|---:|---:|---:|

{chr(10).join(table)}



960 n’apporte pas un gain constant : moins de pixels ajoutés pour certaines scènes, parfois un meilleur pied, parfois une autre omission. Aucun choix opportuniste par scène ; la revue finale utilise 640 pour les deux modèles.



## Objects recovered / false positives / thin legs / plant / edge defects



{chr(10).join("- **" + s + "** : " + NOTES[s] for s in SCENES)}



Aucun objet entièrement manqué n’est démontré comme proprement récupéré. Le complément du pied de chaise satisfait seulement le cas de silhouette partielle, avec défaut de masque significatif. Pas de précision, rappel, Dice, TP/FP/FN de référence humaine : aucune GT humaine n’a été utilisée. Les nouvelles surfaces de sol conservées à tort sont décrites visuellement, sans nombre de faux pixels prétendument exact. Aucun COLOR_SPILL certain n’est isolé ; pas de nouveau matting, blur ou changement de couleur pour cacher les défauts.



## CPU cold / CPU warm / RAM



Mesures sur ce PC, une passe warm mesurée par scène/résolution après un warmup initial par modèle, modèles exécutés séquentiellement. Ce petit échantillon ne constitue pas un benchmark statistique ni une preuve que Small soit plus rapide que Tiny. Caches et charge du PC influencent les résultats.



- Premier import Tiny après installation/cache de fontes : 233,90 s ; build+poids 2,61 s ; prêt observé 238,24 s (`tiny-first-startup.json`).

- Processus final Tiny : import 32,94 s + build/poids 0,90 s ; prêt observé 33,84 s.

- Processus final Small : import 21,55 s + build/poids 0,55 s ; prêt observé 22,41 s.

- Ces processus frais bénéficient du cache disque déjà chaud. Le premier import Small sur système sans cache n’a pas été mesuré indépendamment. Modèle résident nécessaire pour éviter ce coût par photo.

- RAM pic processus : Tiny 523,61 MiB ; Small 661,16 MiB. Cela inclut le runtime et les masques ; pas l’ensemble du serveur OneFormer ni une projection de RAM production.



Médianes en millisecondes sur les six photos (les médianes par étape ne s’additionnent pas nécessairement) :



| Modèle | Résolution | Preprocess | Inference | Postprocess | Native mask resize | Gate (fusion incluse) | Fusion | Total warm |

|---|---:|---:|---:|---:|---:|---:|---:|---:|

{chr(10).join(timing)}



`totalWarmMs` exclut ouverture du fichier source, encodage/écriture des artefacts, HTTP et rendu navigateur. Il comprend pipeline image, forward, postprocessing natif, restauration des masques, gate et fusion. Mask resize est le temps des appels interpolation pendant le postprocessing, soustrait de celui-ci pour éviter le double comptage. Le total observé conserve aussi les frais Python/conversion non ventilés. Le temps gate inclut sa sous-étape fusion, fournie séparément : ne pas additionner ces deux colonnes. Aucun chiffre GPU publié n’est utilisé.



Au seuil bas initial, Tiny faisait jusqu’à 100 masques et prenait environ 15–35 s/photo sur les premières scènes : reconstruction et gate dominaient. Le seuil anticipé est indispensable. À 640 le warm final est de 1,17–3,27 s Tiny, 1,00–2,69 s Small ; à 960 de 2,39–5,62 s Tiny, 2,64–4,44 s Small. Nettement inférieur au SAM2 précédent, sans démontrer pour autant une qualité de masque suffisante.



## Visual before / after / Conservative integration preview



Revue privée : `review/rtmdet-obstacle-eval/index.html` ; elle compare A courant, B Conservative, C Tiny+Conservative et D Small+Conservative, avec source et overlays. Chaque scène contient les 12 fichiers numérotés demandés, `conservative-final.png`, les masques intermédiaires et `quality.json`. Crops 200 % par duplication des pixels, sans interpolation qui masquerait les défauts.



Les ajouts offline sont vectorisés sur les cellules source puis envoyés au **Conservative Occlusion V1 existant et au compositor V4 existant**. Matériau BTRPF39009, angle 0, même lumière, même photo master et viewport 390×844 à DPR2. Pour les cinq scènes, les matrices métriques ont été vérifiées identiques aux baselines gelées V3. Pour le contrôle vide, matrice figée à sa baseline puis comparée Tiny/Small et avant Conservative.



18 rendus B/C/D passent les assertions géométrie et préservation RGB ; pour tous les pixels d’occlusion opaque, écart maximal RGB source = **0**. Le contrôle A vide est rendu séparément avec les modules baseline existants et passe la même égalité géométrique/RGB. A des cinq autres scènes reprend les captures avant Conservative du lot précédent. Pas de changement caméra, zoom, matériau ou compositor pour favoriser un candidat.



## Decision



`DETECTION_PARTIAL_RECOVERY`, `EDGE_QUALITY_NOT_VALIDATED`, `WEIGHT_LICENSE_UNRESOLVED`.



Small utilise environ 138 MiB de pic mémoire supplémentaire. Son masque est parfois plus étroit, sans amélioration visuelle propre et constante suffisante pour justifier sa sélection. Tiny conserve un intérêt pour une future étape de contours, mais aucun des deux n’est promu aujourd’hui. Pas de troisième modèle testé. OneFormer + V5/V6 + Conservative restent le parcours standard.



Une éventuelle intégration serait un lot séparé : clarifier la licence des poids, limiter l’ajout aux silhouettes vérifiées, traiter les fragments/franges sans nouveau sol conservé, puis refaire une revue humaine indépendante. Aucun entraînement ou intégration n’est déclenché ici.



## Files / tests / Git



Nouveaux fichiers de ce lot :



- `app/services/instance_obstacle_recovery.py` : gate pur, aucun chargement de modèle ni appel depuis le routeur.

- `scripts/benchmark_rtmdet_obstacles.py` : runner natif CPU isolé.

- `scripts/prepare_rtmdet_review.py` : scènes privées et overlays.

- `scripts/report_rtmdet_obstacles.py` : index et rapport.

- `tools/rtmdet-obstacle-review.check.mjs` : comparaison source/geometry/RGB avec le moteur existant.

- `tests/test_instance_obstacle_recovery.py` : tests synthétiques du gate.

- `docs/rtmdet-obstacle-eval.md` : ce rapport.



Validation : 7 tests ciblés ; replay des 24 décisions de gate après ajout de la validation bbox, résultats inchangés ; 18 rendus principaux + contrôle A vide ; Ruff sur les nouveaux fichiers Python. Les tests synthétiques ne mesurent pas la qualité visuelle réelle. La revue passe 36 contrôles (6 scènes, 3 modes, viewports 1440 et 390 px) : images décodées, aucune erreur JavaScript ni débordement horizontal. Captures `review-1440.png` et `review-390.png`, preuves `review-ui-tests.json`. Artefacts privés : `gate-replay-tests.json`, `render-tests.json`, `empty-current-render-tests.json`.



Branche conservée : `feature/foreground-seed-recovery-v6`. Poids, environnement et revue sous `review/` ignorés par Git. Aucun merge, rebase, commit, push ou autre opération distante. Les nombreuses modifications antérieures restent en place. Aucun fichier du routeur, renderer, foreground V6, matériaux, lighting ou contact shadows modifié par ce lot.



## Reproduction



Utiliser la pile isolée ci-dessus, verrouillée dans `environment-lock.txt` ; wheel Windows CPU officiel : `https://download.openmmlab.com/mmcv/dist/cpu/torch2.1.0/mmcv-2.1.0-cp311-cp311-win_amd64.whl`. Torch/torchvision proviennent de l’index officiel CPU PyTorch. Télécharger uniquement les deux checkpoints officiels du manifeste après vérification de provenance/licence, puis vérifier leur SHA256. Aucune dépendance n’est ajoutée au projet principal.



Depuis la racine, séquentiellement :



```powershell

.\\review\\rtmdet-obstacle-eval\\venv\\Scripts\\python.exe scripts/benchmark_rtmdet_obstacles.py --variant tiny

.\\review\\rtmdet-obstacle-eval\\venv\\Scripts\\python.exe scripts/benchmark_rtmdet_obstacles.py --variant small

.\\.venv\\Scripts\\python.exe scripts/prepare_rtmdet_review.py

# Serveur produit local sur 8000 ; Playwright core et Chrome installés.

# PPAI_PLAYWRIGHT_CORE doit désigner le module Playwright disponible localement.

node tools/rtmdet-obstacle-review.check.mjs

.\\.venv\\Scripts\\python.exe scripts/prepare_rtmdet_review.py

.\\.venv\\Scripts\\python.exe scripts/report_rtmdet_obstacles.py

```



Les scripts privés `final_crops.py` et `render_empty_current.mjs` fournissent aussi les crops et le contrôle A vide produits dans ce lot. La génération du rapport suppose ces captures disponibles ; le set de revue gelé demeure la référence de cette évaluation.

"""

    (ROOT / "docs/rtmdet-obstacle-eval.md").write_text(report, encoding="utf-8")

    (R / "summary.json").write_text(

        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"

    )

    options = "".join(f'<option value="{s}">{s}</option>' for s in SCENES)

    html = """<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>RTMDet — revue privée</title><style>body{overflow-wrap:anywhere;margin:24px;background:#f5f3ee;color:#25241f;font:16px system-ui}h1{font-size:24px}select,button{font:inherit;padding:10px;border:1px solid #ccc;border-radius:8px;background:white}nav{position:sticky;top:0;background:#f5f3ee;padding:12px 0;z-index:2;display:flex;gap:10px;flex-wrap:wrap}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}figure{min-width:0;margin:0;background:white;padding:10px;border-radius:12px}img{width:100%;height:auto;display:block}figcaption{padding:8px}p{max-width:1000px;line-height:1.6}.crop img{width:auto;max-width:100%}a{color:#57472d}@media(max-width:700px){.grid{grid-template-columns:1fr}body{margin:12px}}</style><h1>RTMDet-Ins : comparaison sur les sources existantes</h1><p><b>INSTANCE_SEGMENTATION_CANDIDATES_NOT_VALIDATED</b><br>Détection partielle utile, mais franges d’ancien sol et fragments. Licence des poids non explicitement établie. Aucun changement en production. Sans annotations humaines : aucune précision / rappel / Dice revendiquée.</p><nav><label>Scène <select id="scene">OPTIONS</select></label><label>Afficher <select id="mode"><option value="final">Rendus A / B / C / D</option><option value="crop">Contacts à 200 %</option><option value="mask">Source / foreground / instances</option></select></label><a id="quality" href="">Mesures JSON</a><a href="summary.json">Bilan</a></nav><p id="note"></p><main class="grid" id="images"></main><p>Rouge : foreground existant ; violet : Tiny ; cyan : Small ; bleu : instances rejetées ; orange : protection Conservative (les couches d’instances peuvent la recouvrir). Classes et scores sont ceux du checkpoint COCO. Entrée retenue 640, métriques 960 disponibles dans les JSON. Les ajouts de pixels ne prouvent pas une récupération correcte.</p><script>const notes=NOTES;const sets={final:[['A · OneFormer/V5-V6','07-current-final.png'],['B · Conservative V1','conservative-final.png'],['C · Tiny + Conservative','08-tiny-final.png'],['D · Small + Conservative','09-small-final.png']],crop:[['A · Courant 200 %','10-crop-current-200.png'],['B · Conservative 200 %','crop-conservative-200.png'],['C · Tiny 200 %','11-crop-tiny-200.png'],['D · Small 200 %','12-crop-small-200.png']],mask:[['Photo source','01-original.png'],['Foreground courant','02-current-mask.png'],['Tiny : instances et décisions','03-tiny-instances.png'],['Small : instances et décisions','04-small-instances.png'],['Tiny accepté','05-tiny-accepted.png'],['Small accepté','06-small-accepted.png']]};function show(){const s=document.querySelector('#scene').value,m=document.querySelector('#mode').value;document.querySelector('#note').textContent=notes[s];document.querySelector('#quality').href=s+'/quality.json';const root=document.querySelector('#images');root.classList.toggle('crop',m==='crop');root.replaceChildren(...sets[m].map(([label,file])=>{const f=document.createElement('figure'),c=document.createElement('figcaption'),i=document.createElement('img');c.textContent=label;i.src=s+'/'+file;i.alt=label+' '+s;i.loading='lazy';f.append(c,i);return f}))}document.querySelectorAll('select').forEach(s=>s.onchange=show);show();</script></html>"""

    (R / "index.html").write_text(

        html.replace("OPTIONS", options).replace("NOTES", json.dumps(NOTES, ensure_ascii=False)),

        encoding="utf-8",

    )

    print(f"Report and private index ready; {len(render)} render checks")





if __name__ == "__main__":

    main()

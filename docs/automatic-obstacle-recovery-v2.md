# Automatic obstacle recovery V2 â€” SAM2 CPU

Verdict : `SAM2_AUTOMATIC_RECOVERY_TOO_SLOW`.

Decision : ne pas integrer au parcours standard. Le critere de recuperation nette d un objet reel totalement manque n est PAS atteint. La scene table/chaises montre une regression : ancien sol/ombre conserve autour du pied. Cela invalide une simple revendication de gain au nombre de pixels. Decision C pour le risque de faux positifs, avec un second motif independant de refus : latence CPU. Au sens de la section28 de la mission : SAM2_PRODUCTION_RECOVERY_TOO_SLOW.

## Ce qui a ete teste

SAM2.1 Hiera Tiny deja disponible localement, FP32 CPU,2 threads Torch. API image Sam2Model/Sam2Processor de Transformers, identique a l adaptateur d annotation existant mais SANS clic humain, boite manuelle, GT, sceneId ou nom de fichier dans le calcul des ROI/gates. Les identifiants ne servent qu a retrouver les fixtures du benchmark et nommer les dossiers. Aucun poids ni paquet nouveau telecharge. Poids locaux : 155908064 octets; revision de431c4043854a71d8101e17995dfe596bf101a5.

OneFormer et V5/V6 restent la source globale. La seconde source utilise des points automatiques avec multimask_output=True; les3 sorties d un point sont des alternatives, pas3 votes independants et pas3 classes. Il ne s agit pas du generateur dense AMG avec pyramide de crops : seule sa strategie de grilles de points, permise par la mission, est testee dans un budget CPU.

## Gate conditionnel / ROI

needsObstacleRecovery combine domaine sol, foreground courant, densite des edges aux contours et composantes rectilignes verticales. Il retourne RUN_RECOVERY pour sofa/thin-legs/plant et SKIP_RECOVERY pour chambre/petite-piece. Aucun signal ne vient de GT. Les ROI sont calculees a640px maximum pour localiser les points puis remises en coordonnees source. Cette reduction ne sert pas de backing plate. La dependence au foreground existant peut aussi manquer une scene avec objets totalement absents : limite du gate, pas un resultat resolu.

Strategies : A grille globale4x4 (16 points); B grille dans le domaine sol/moitie inferieure (9 a15 points); C maximum8 ROI avec un second jeu decale de3 pixels source (16 points). Le modele encode une fois la photo entiere; aucun embedding supplementaire par ROI/crop. Les trois strategies reutilisent exactement cet embedding. La generation forcee des controles SKIP est reservee au benchmark anti-faux-positifs, pas au futur comportement produit.

Consensus : seuls les points de la strategie ciblee portent deux observations decalees. Les strategies globale/sol n ont donc pas de consensus independant pour accepter un objet entierement nouveau sous le gate strict; elles testent principalement les completions d objets connus. Ce choix est une limite de comparaison clairement exposee; il ne prouve pas que SAM2 serait incapable avec une grille plus dense, qui couterait davantage.

## ObstacleProposalGate / fusion

Chaque proposition est restituee aux dimensions source et mesuree : area,bbox,stabilite par logits Â±1, predictedIoU, contact/overlap sol, overlap foreground, support edges, position, fragmentation, distance aux objets, contraste Lab et orientation de bord. IoU predit/stabilite sont des scores modele non calibres, pas des probabilites ni des IoU mesures contre une GT.

Rejets explicites : grande region de sol (>12% du domaine), ajout individuel ou cumulatif >3%, bandes tres longues, regions sans edges, fragmentation/periodicite, absence de contact sol, scores faibles, duplications. Les objets sans accord foreground exigent un consensus de deux observations et des signaux de structure/couleur plus stricts. Aucune operation OR aveugle de tous les masques SAM. Le budget3% n est pas une garantie que ces3% soient de vrais objets : le contre-exemple du pied le montre.

Fusion : foreground existant OR candidats acceptes seulement, puis contours CELL existants vers la scene de revue et Conservative Occlusion V1. SAM reste sans classe semantique (kind sam-recovery), jamais appele tapis sur la seule base du masque. RGB SOURCE original conserve, aucun gros blur/dilation/matting nouveau. Le renderer, CameraModel, FloorPlane, material scale, zoom, lightLayer, contacts et compositor V4 ne changent pas.

## Performance CPU mesuree

Initialisation froide, imports Torch/Transformers + chargement modele compris :53.53s dans la serie principale;110.89s au pilote precedent. Ce champ aggregate ne separe pas le temps imports du seul chargement des poids. Le modele reste ensuite resident pour5photos et15strategies; il n est pas recharge par photo. Precharger est donc techniquement possible au demarrage, mais aucun hook de preload n est ajoute au backend standard puisque la solution est rejetee.

Embedding par photo : sofa 9.54s, thin-legs 13.01s, plant 11.49s, chambre 11.01s, petite-piece 8.90s. Cinq embeddings seulement pour quinze strategies, verification explicite d un second embed de la meme photo retournant0ms. Un seul embedding est conserve a la fois pour limiter la RAM.

Le tableau quality pass inclut l embedding dans chaque hypothese de strategie independante, puis generation/gate/fusion; la serie reelle reutilise son cout entre strategies. Il exclut startup, compression/transport HTTP et ecriture des fichiers de review. RAM de processus (pas la RAM incrementale du modele) : pic 942.5 MiB. Aucun resultat GPU extrapole.

| Scene | Strategie | Propositions | Gate acceptes | Acceptes dans budget | Embedding s | Propositions s | Gate s | Fusion ms | Qualite s | Statut |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| sofa | global | 48 | 0 | 0 | 9.54 | 5.94 | 19.06 | 2.21 | 34.57 | RECOVERY_TIMEOUT |
| sofa | floor | 36 | 2 | 0 | 9.54 | 10.27 | 18.64 | 1.82 | 38.54 | RECOVERY_TIMEOUT |
| sofa | targeted | 48 | 2 | 0 | 9.54 | 7.23 | 18.63 | 2.03 | 35.44 | RECOVERY_TIMEOUT |
| thin-legs | global | 48 | 0 | 0 | 13.01 | 4.03 | 3.86 | 0.18 | 20.92 | RECOVERY_TIMEOUT |
| thin-legs | floor | 36 | 3 | 3 | 13.01 | 2.87 | 3.04 | 0.34 | 18.95 | EXPERIMENTAL_COMPLETE |
| thin-legs | targeted | 48 | 0 | 0 | 13.01 | 4.45 | 5.20 | 0.32 | 22.68 | RECOVERY_TIMEOUT |
| plant | global | 48 | 1 | 0 | 11.49 | 6.34 | 4.60 | 0.22 | 22.45 | RECOVERY_TIMEOUT |
| plant | floor | 45 | 2 | 0 | 11.49 | 4.72 | 3.93 | 0.33 | 20.15 | RECOVERY_TIMEOUT |
| plant | targeted | 48 | 5 | 0 | 11.49 | 4.01 | 5.15 | 0.60 | 20.67 | RECOVERY_TIMEOUT |
| chambre | global | 48 | 1 | 0 | 11.01 | 6.22 | 8.34 | 0.78 | 25.60 | RECOVERY_TIMEOUT |
| chambre | floor | 42 | 1 | 0 | 11.01 | 3.79 | 7.04 | 0.91 | 21.86 | RECOVERY_TIMEOUT |
| chambre | targeted | 48 | 6 | 0 | 11.01 | 4.51 | 8.11 | 1.26 | 23.66 | RECOVERY_TIMEOUT |
| petite-piece | global | 48 | 1 | 0 | 8.90 | 4.61 | 9.61 | 1.06 | 23.15 | RECOVERY_TIMEOUT |
| petite-piece | floor | 27 | 1 | 1 | 8.90 | 2.51 | 5.09 | 1.77 | 16.54 | EXPERIMENTAL_COMPLETE |
| petite-piece | targeted | 48 | 2 | 0 | 8.90 | 5.52 | 13.74 | 2.69 | 28.25 | RECOVERY_TIMEOUT |

13/15 passes depassent20s. Les trois essais sofa depassent30s meme sans startup. La grille sol a la mediane la plus basse : 20.15s; c est pourquoi la review utilise floor de facon uniforme pour les5photos. Aucune selection par scene ou GT. Les ROI ciblees ne reduisent pas le cout dans cet essai a budget de points comparable. Une optimisation unique a partage les cartes edges/Lab/distance et evite des IoU pleine image inutiles; pas de recherche de dix variantes supplementaires.

## Timeout / FAST / QUALITY / cache

Le benchmark hors ligne a mesure le gate complet meme au-dela du budget; les candidats hors delai ont ensuite ete ecartes et le masque existant conserve (RECOVERY_TIMEOUT). On ne pretend pas que ces essais se sont interrompus exactement a20s : les valeurs reelles du tableau vont jusqu a38.54s. Un arret cooperatif au milieu du gate a ensuite ete ajoute et teste; il jette aussi les candidats partiellement acceptes. Aucun benchmark complet plus rapide n est revendique apres ce garde. Un processus supervise borne le job offline a600s avec arret/repli en cas de blocage. Ce superviseur est un garde du benchmark, PAS un timeout de requete production de600s.

Aucune route/API ou initialisation standard ne charge ce modele, donc aucun nouveau spinner/reveal premature,0 appel SAM au changement de parquet/motif/couleur/largeur/orientation. La generation appartient au script de photo analysis experimental. Si une integration est reevaluee plus tard, elle doit retenir la photo pendant QUALITY et utiliser un worker resident interruptible avec delai de requete strict; cela n est pas livre comme une integration validee aujourd hui.

## Resultats visuels / faux positifs

Source des masques et photos : les memes5scenes locales que le lot conservatif. Pas de photos privees envoyees a un service externe, aucun geste humain utilise pour guider les propositions. Aucun masque SAM n est transforme en annotation humaine.

thin-legs/floor :612 pixels de sol proposes en plus avant conservation. Le crop du pied avant montre que la partie principale correspond a de l ancien sol/ombre a droite du pied; le pied etait deja conserve. Ce n est pas un objet reel totalement manque recupere. Le gate ombre seul passe sur la fixture synthetique, mais echoue ici sur une ombre rattachee a un objet connu : risque reel, pas un defaut que du dehalo suffirait a corriger.

petite-piece/floor :6563 pixels proposes dans le domaine sol hors masque courant, mais le gate de scene est SKIP. Le rendu hors ligne est fourni sans le presenter comme accepte en runtime; les contours/bords pres du bureau peuvent conserver inutilement de l ancien sol.

sofa/plant : les ajouts possibles restent hors budget de latence et/ou autour d objets connus. Pas de nouveau pot, meuble ou pied entierement manque correctement valide.

Controle piece vide chambre : SKIP_RECOVERY et0 nouveau pixel en logique conditionnelle. Les generations forcees prouvent qu un generateur class-agnostique propose aussi des morceaux de sol/structures et ne peut etre fusionne aveuglement. Ce test ne valide pas le rappel d objets absents. Controle sol existant : toutes les sources ont du parquet/texture; les grandes nappes/bandes sont rejetees, mais le contre-exemple d ancien sol adjacent au pied reste un echec du gate.

## Review et source RGB

review/automatic-obstacle-recovery-v2/index.html : comparaison CURRENT / CONSERVATIVE V1 / SAM+CONSERVATIVE. Par scene :01-original,02-current-foreground,03-sam-proposals,04-accepted-proposals,05-rejected-proposals,06-recovered-foreground,07-conservative-final-mask,08-current-final,09-recovered-final,10-crop-200. Source actuelle et CONSERVATIVE sont toutes deux disponibles.

Les candidats acceptes par le gate mais hors temps restent visibles comme propositions, jamais comme nouveaux pixels publies. Un bouton explicite OFFLINE WITHOUT LATENCY GATE montre leur effet pour analyser les echecs. Les couleurs debug sont rouge existant, violet SAM accepte par gate, bleu rejete, orange incertain conservatif, jaune contact. La review fournit cet overlay DEV; aucun menu SAM experimental n a ete ajoute a l interface produit.

Dix renders de controle (5scenes x runtime/offline) conservent strictement les matrices de geometrie du lot conservatif. RGB source sur tous les pixels opaques proteges : ecart maximum0/255. Les crops200% sont en nearest sans sharpen. Le respect de ces invariants ne constitue pas un gain de detection.

## Releve EDGE COMPOSITING / DEHALO

- OLD_FLOOR_FRINGE : pied avant de thin-legs, bord tapis sofa, bord du lit plant. Visible dans les crops; peut aussi relever d un faux positif de masque, pas seulement du matting.
- MASK_OFFSET : silhouette SAM qui englobe le sol/ombre sous le pied; probleme de proposal/gate avant de parler de dehalo.
- EDGE_HALO : petits liserets autour du lit/pot sur la source plant correctement detectee. Observation qualitative d agent, pas mesure contre GT humaine.
- COLOR_SPILL : couleur de l ancien sol sur certains pixels source mixtes; origine suspectee, non quantifiee sans matting/GT.
- SOFT_EDGE : quelques franges/fins details restent doux; origine photo/source ou resolution modele a departager. Aucun grand lot de finition lance ici.

## Deux alternatives maximum â€” aucune telechargee

1. RTMDet-Ins-tiny :5.6M parametres (environ22.4MB de parametres FP32, estimation, pas une mesure de checkpoint). Segmentation d instances COCO, pertinente pour meubles/plantes/lits/chaises connus; rappel des petits pieds a mesurer sur ces photos. MMDetection Apache-2.0; respecter aussi la provenance des poids/datasets. Export ONNXRuntime/TensorRT documente. CPU local non mesure; le1.70ms publie concerne RTX3090 FP16 et ne predit pas ce PC. OpenVINO non etabli pour cette variante dans les sources consultees. [Modele/deploiement officiel](https://github.com/open-mmlab/mmdetection/blob/main/configs/rtmdet/README.md), [licence](https://github.com/open-mmlab/mmdetection/blob/main/LICENSE).

2. YOLO11n-seg :2.9M parametres, instance segmentation COCO et exports ONNX/OpenVINO. Candidat compact CPU/GPU pour objets indoor connus; ni tapis generiques ni petits pieds garantis. L editeur publie65.9ms CPU ONNX sur son benchmark, pas sur ce PC. AGPL-3.0 ou offre Enterprise de l editeur pour integration proprietaire; ce lot n en installe ni paquet ni poids. [Table modele officielle](https://huggingface.co/Ultralytics/YOLO11/blob/main/README.md), [OpenVINO](https://docs.ultralytics.com/integrations/openvino/), [conditions editeur](https://www.ultralytics.com/license).

Ces deux pistes reduisent le risque de confondre sol et instance grace a la classe, mais aucune n est evaluee ici. Une proposition precise reste a verifier sur sols textures, occlusions et petites structures.

## Tests / fichiers / Git

7 tests Python ciblent piece vide, sol entier, joints, ombre seule, mur, fusion d un pied synthetique, consensus pour un objet synthetique absent, expiration et annulation des acceptations partielles. Ces fixtures ne sont pas de la GT photo. Ruff passe sur les4modules experimentaux/tests; mypy passe sur3modules avec follow-imports=skip (pas une validation de tout Torch/Transformers). Le rendu de review verifie10matrices source et la conservation RGB.

- app/services/obstacle_recovery.py : gate conditionnel automatique, ROI, mesures et fusion sans import modele.
- scripts/automatic_obstacle_recovery_v2.py : modele local CPU/cache, points automatiques, benchmark et garde de temps.
- scripts/prepare_obstacle_recovery_review.py : contours CELL et scenes privees pour le renderer existant.
- scripts/report_obstacle_recovery_v2.py : rapport visuel et comparateurs.
- tools/automatic-obstacle-recovery-v2-review.check.mjs : rendu et invariants.
- tests/test_obstacle_recovery.py : controles synthetiques.
- docs/automatic-obstacle-recovery-v2.md : present rapport.

Branche courante feature/foreground-seed-recovery-v6 conservee. Aucun merge/rebase/push/commit distant. Les reviews, photos, poids et masques restent dans review/ ignore par Git. Aucun renderer, geometrique, lighting, materiau, catalogue, dependance Python ou routeur standard modifie dans ce lot.

## Verification de la revue

Le comparateur fonctionne a1440px et390px DPR2 : curseur, selection CURRENT/CONSERVATIVE/SOURCE et avertissement visible lors du passage en vue hors delai. Preuve : review-ui-tests.json et captures review-1440.png/review-390.png. git diff --check passe; review/automatic-obstacle-recovery-v2 est ignore. Aucune reference au modele dans app/main.py, les routeurs ou le code web standard.

## Conclusion

Le test est termine avec une conclusion negative pour la production CPU actuelle. La condition absolue de succes (objet reel manque puis correctement recupere automatiquement) n est pas atteinte. Conserver le parcours OneFormer/V5-V6 + Conservative Occlusion V1 et etudier une instance segmentation compacte dans un lot separe, sans telechargement automatique aujourd hui.

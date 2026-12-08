# Validation indépendante Skirting V3

V3 est gelée. Ne pas régler de seuil à partir des résultats de ce corpus.

## Acquisition et indépendance

Cible initiale : 20 photos distinctes, au moins 15 exploitables. Aucune photo nouvelle n'est actuellement disponible : 0 photo, 0 référence humaine. Les anciennes photos de démo et de pilote sont explicitement exclues par empreinte dans le manifeste privé.

Dossier privé : `datasets/private-real/skirting-validation-v1/`. Initialisation et contrôle : `python -m scripts.skirting_independent_validation`. Ce dossier n'est ni versionné ni servi par le serveur Web. Ne pas y copier des démos, des captures du simulateur ou des variantes redimensionnées pour augmenter l'effectif.

Pour chaque nouvelle source, documenter : id, fichier relatif, photoHash SHA-256 des bytes, provenance et droit d'usage local, attestation previouslyUsed=false, traits et résolution. Une empreinte distincte ne prouve pas à elle seule l'indépendance : recadrages et variantes de photos connues sont aussi exclus. Vérifier visuellement la provenance avant inscription au manifeste.

Répartir les cas : plinthes blanches/noires/bois, couleurs proches du sol, murs clairs/sombres, parquet/carrelage/tapis, portes/chambranles, radiateurs, meubles contre mur, peu de sol visible, petite pièce, pièce profonde, forte perspective. Chercher au moins quelques photos naturellement inclinées et des jonctions mur/sol difficiles. Ne pas remplacer ces cas par des rotations synthétiques comptées comme nouvelles photos.

## Référence humaine aveugle

Ouvrir localement `scripts/templates/skirting_independent_annotation.html` et sélectionner la source originale. Aucun candidat V3 n'est chargé. Tracer seulement le pied de plinthe pertinent, par segments ; laisser les occlusions et parties indiscernables non annotées et les décrire. Exporter sous `annotations/` dans le dossier privé. Ne pas transformer une annotation produite automatiquement en référence humaine.

Figer les références et leurs empreintes AVANT d'afficher les candidats. Ensuite seulement comparer le baseline au bord humain et renseigner `correctionNeeded=true/false/null` ; null signifie non déterminé, pas absence de correction nécessaire. Utiliser la même source décodée et la même orientation dans l'analyse et dans l'annotation ; figer toute normalisation avant cette étape.

## Exécution et jugement

Conserver la version et le SHA-256 de skirting.py, les bytes des sources, le baseline, les labels et l'horizon. Une seule analyse par photo, sauvegardée. Exécuter V3 sans modification de paramètres. Pour chaque photo : SOURCE, BASELINE MASK, V3 MASK, SOURCE/BASELINE/V3 RENDERS dans le vrai WebGL, référence humaine si disponible. Même caméra, plan, matière, lumière et zoom ; une erreur de placement ne doit pas être attribuée à la plinthe.

Après dévoilement, un humain classe : TRUE_USEFUL_CUT, FALSE_CUT, CORRECT_ABSTENTION, MISSED_USEFUL_CUT. Une modification partiellement utile mais coupant du vrai sol compte comme FALSE_CUT. Une abstention sur un cas nécessitant une correction est un MISSED_USEFUL_CUT, même si l'abstention était prudente. Un cas dont la référence reste incertaine demeure non classé.

Renseigner le manifeste : `humanReference` (scope=human-reference, reviewer, photoHash, boundaries, correctionNeeded), puis `result` (automaticModified, humanAssessment). Ne jamais inventer ces champs pour débloquer un rapport.

## Mesures et limites

Le script rend séparément les quatre classes et leurs dénominateurs. Il laisse les taux à null tant que des cas restent sans jugement.

- automaticCoverage demandée : nombre de photos modifiées / nombre nécessitant une correction. Cette définition peut inclure des actions erronées au numérateur ; lire aussi usefulCoverage = corrections utiles / cas nécessitant une correction.
- falseCutRate : fausses coupes / actions automatiques effectivement jugées, uniquement si toutes les actions sont jugées.
- Rapporter aussi les abstentions, les erreurs visibles et les cas incertains ; ne pas utiliser 1/24 comme réussite.

Sur quelques sources indépendantes, tester native, 75 % et 50 %, sans les compter plusieurs fois. Comparer état, application et géométrie normalisée ; conserver les masques et leur diff. Sur les photos inclinées et les segmentations difficiles : NO CUT / CUT REQUIRES HUMAN REVIEW puis jugement humain FAIL SAFE / BAD CUT.

Risques à rapporter : OVERFIT, WALL_FLOOR_SEGMENTATION, HORIZON, IMAGE_TILT, WOOD_WOOD, WHITE_WHITE, BLACK_BLACK, DOORFRAME, RADIATOR, RESOLUTION, WEBGL.

Les 4 validations des démos ne démontrent aucune généralisation. Pas de SAFE_TO_ENABLE sans preuves indépendantes. Un échec isolé est documenté ; une éventuelle V4 exige un mode d'échec récurrent observé sur plusieurs nouvelles sources. Flag production OFF pendant tout le protocole.

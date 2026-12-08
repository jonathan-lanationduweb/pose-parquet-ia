# Foreground Evidence Preservation V1

Flag : `PPAI_FOREGROUND_EVIDENCE_V1` (OFF par défaut). Échelle des tuiles :
`PPAI_FOREGROUND_EVIDENCE_SCALE` (défaut 1.0, bornes 0.5–3.0).

## Problème mesuré

Sur la même exécution (instrumentation `scripts/foreground_evidence_trace.py`), les pieds fins
manquants de petite-pièce (P1, P2) ne sont **pas** absents de OneFormer :

- passe globale 512 px : le sol est top1 sur 100 % des pixels manquants de P1 ; la classe
  chaise a une part médiane de 0,05. À cette résolution, le pied n'existe pas ;
- passe tuilée existante (`floor_highres`, échelle 2) : la chaise est top1 sur 105 des 136 pixels
  manquants de P1 et sur 120 des 152 de P2. Mais cette passe ne sert qu'à la **probabilité
  sol**, et le post-traitement du masque sol (accrochage aux bords, ouverture/fermeture,
  remplissage des petits trous compacts) remet ces pixels en sol. P1 : 441 px hors sol après
  les tuiles, 0 après `refine_mask`.

Le masque sol alimente le placement, qui est gelé. On ne le modifie donc pas : on conserve
l'évidence objet à part.

## Mécanisme (backend, `app/services/foreground_evidence.py`)

1. **Votes objet tuilés** (`tiled_object_votes`) : on tuile le domaine sol (sol et bande de bord)
   à l'échelle 1.0, avec le même modèle compilé et le même graphe fusionné
   (`OneFormerFloor.classes_tuile`). On garde les labels top1 uniquement : aucun logit, aucun
   nouveau modèle. Les votes sont mélangés avec la fenêtre de `floor_highres`. Le tapis est
   exclu, car il suit sa propre politique.
2. **Localisation** (`evidence_blobs`) : une région de vote ≥ 0,5 dans le support sol n'est
   gardée que si elle touche une évidence objet existante (sémantique ou foreground affiné,
   à 2 px près).
3. **La photo décide de la forme** (`carve`) : dans le blob seulement, on garde un pixel s'il
   diffère de l'anneau de sol local (Lab, d > max(12 ; 2,5 × dispersion)) et s'il n'est pas une
   ombre. Une ombre est un pixel plus sombre et soit de même chroma (Δab < 6), soit de même
   teinte (< 6°) avec un rapport de chroma entre 0,6 et 1,15. Le pixel doit aussi être connexe
   à l'évidence existante. Le blob grossier n'est jamais recopié : pas d'auréole d'ancien sol.
4. **Intégration** (`floor_scene.build_experimental_scene`, kwarg `object_votes`) :
   `source_foreground |= added` après V5. On recalcule `visible = support & ~foreground`, puis
   les polygones occluders. Le masque sol, la caméra, le placement et l'éclairage sont
   inchangés.

`sceneProvenance.objectEvidence` = {status, tiles, scale, ms} et
`sceneProvenance.foregroundEvidence` = {blobPixels, addedPixels, ms}. Aucun score ne quitte le
backend.

## Garanties

- Flag OFF : la scène est identique, hors timings, à une exécution instrumentée.
  `scripts/foreground_evidence_runs.py` le vérifie.
- Flag ON : seule la liste `occluders` change.
- Rien n'est ajouté si les votes sont < 0,5 : une évidence faible ou ambiguë ne devient jamais
  un objet certain.
- Une ombre de contact, un joint de parquet ou un blob non connecté restent du sol (tests).
- Coût : 4 à 9 tuiles, soit 2,7 à 5,9 s CPU sur les photos de référence, plus 0,1 à 0,4 s de
  découpe.

## Limites

- P4/P5 (pied sombre sur parquet sombre) : la couleur ne sépare pas le pied du sol. Rien n'est
  ajouté, ce qui est voulu.
- Le renderer Conservative dilate les occluders. Sur un pied rallongé, l'auréole visible
  augmente ; la Fine Occlusion la réduit en partie.
- Les références restent des approxGT.

Rapport complet : `review/foreground-evidence-v1/REPORT.md`.

# Occlusion Halo Containment V1

Flag : `PPAI_OCCLUSION_HALO_V1` (OFF par défaut). La scène porte alors
`occlusionHaloPolicy: "v1"`. En DEV, `?occlusionhalo=1|0` force le mode.

## Problème mesuré

Avec Foreground Evidence V1, le pied P1 est récupéré, mais l'ancien sol reste visible autour de lui.
La trace hors ligne (`tools/occlusion-halo-v1.offline.mjs`) rejoue les politiques réelles sur les
entrées exactes du navigateur, et le variant A est identique au navigateur à 0 px près. Elle montre
trois mécanismes :

1. **Anneaux autour des structures fines.**
   - Conservative : un bord « fin » obtient un score ≥ 0,5, donc `complexRadius` = 2, soit un anneau
     de 2,5 px source.
   - Fine : une structure THIN reçoit `outThin` = 2, `priorThin` [1 ; 0,5] et deux anneaux de
     sécurité à 50 %.
   - Le pied fin reçoit donc plus de bande qu'un canapé.
2. **Ancien sol à l'intérieur du seed.** Le polygone du pied déborde de 2 à 3 px sur le sol, et Fine
   ne rogne jamais une structure THIN.
3. **Un cercle vicieux de couleur.** Comme le seed contient du sol, les échantillons « objet »
   ressemblent au sol. Le contraste paraît alors faible, et Fine protège par prudence.

Les anneaux compensaient aussi deux défauts du seed : des trous à l'intérieur du pied (seed fragmenté)
et des liserés sombres absents du seed.

## Politique (`HALO_POLICY`, `web/scene/fine-occlusion.js`)

Elle s'applique seulement aux structures **fines** (épaisseur locale ≤ 12 px source, estimateur de Fine
réutilisé), hors tapis et hors confiance explicite < 0,6. Canapés, gros meubles et tapis gardent
exactement la politique actuelle.

- **Ponts.** Une coupure d'au plus 5 px à l'intérieur d'une structure fine est comblée en photo
  (fermeture « en ligne », 4 directions). Le sol entre deux pieds écartés de 6 px reste du parquet.
- **Fine, à l'extérieur du seed.**
  - Bande d'1 px décidée par la couleur, sans a priori ni anneau de sécurité.
  - Uniquement là où la photo tranche : mélange à deux couleurs, ou pixel ambigu qui est un inlier du
    modèle de sol robuste local à moins de 8 ΔE.
  - Les autres pixels ambigus (liseré sombre, pied sombre sur sol sombre) gardent la protection
    actuelle.
  - La croissance « couleur objet » de Fine est conservée : elle récupère des morceaux de pied absents
    du seed.
- **Fine, à l'intérieur du seed.** À moins de 2 px du contour, un pixel inlier du modèle de sol
  robuste (0,7 × tolérance) devient parquet. La ligne médiane n'est jamais retirée, et un pixel de
  couleur objet n'est jamais un inlier du sol : le pied n'est pas érodé.
- **Conservative** (pas de modèle de couleur). Plus d'anneau autour d'un bord fin, mais seulement si
  la photo y montre une vraie marche de luminance (≥ 2 voisins sur 8).

L'éclairage reste figé : il utilise le masque Conservative sans halo, et seul l'alpha final change.
Le seed d'entrée est bit-identique.

## Garanties

- **Flag OFF :** 0 px de différence avec le code d'avant le lot (Conservative et Fine). Contrôle :
  `tools/occlusion-halo-v1.capture.mjs --flag-off-check`.
- **Flag ON :** changements strictement locaux, 0 px modifié à plus de 3 px d'un changement d'alpha.
- **Performance :** masque calculé une fois. 5 changements de produit, 0 recalcul. Mobile 390 DPR 2
  identique au desktop.

## Outils

| Rôle | Fichier |
|---|---|
| Dump des entrées des politiques (DEV) | `tools/occlusion-halo-v1.dump.mjs` (getter `masks.occlusionInputs`) |
| Banc hors ligne A/B/C/D | `tools/occlusion-halo-v1.offline.mjs` |
| Rendus navigateur | `tools/occlusion-halo-v1.capture.mjs` |
| Métriques | `scripts/occlusion_halo_report.py` |
| Autres photos | `scripts/occlusion_halo_scenes.py`, `scripts/occlusion_halo_others.py` |
| Tests synthétiques | `tools/occlusion-halo-v1.check.mjs`, `tests/test_occlusion_halo.py` |

Rapport : `review/occlusion-halo-v1/REPORT.md`.

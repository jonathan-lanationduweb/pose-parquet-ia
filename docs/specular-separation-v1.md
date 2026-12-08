# Specular Separation V1 — diffus vs directionnel

Statut : expérimental, flag **`PPAI_SPECULAR_SEPARATION_V1` OFF**. Ne s'applique qu'avec Realism V1 + Material
Response V1 actifs (eux aussi OFF par défaut). Pas « physically correct », pas Roomvo-level.

## Problème corrigé : double comptage

Realism V1 transforme toute la clarté du sol de la photo en éclairement diffus (`illumination`). Près d'une fenêtre,
cette clarté contient le reflet de l'ancien sol. Material Response ajoutait ensuite un reflet GGX dont l'irradiance
était… ce même gain total. Le reflet source était donc compté dans le diffus, puis une seconde fois dans le spéculaire.

## Décomposition (analyse, une fois par photo — `app/services/realism_maps.separate_directional`)

Sur la grille d'illumination (≤ 512 px), en log :
1. fond très large `b0` (convolution normalisée, σ = 10 % du grand côté) ;
2. second fond `b1` sur les valeurs écrêtées à `b0 + 0,10` (robuste aux zones claires isolées) ;
3. `diffuse = min(illumination, b1 + 0,10)` — garde toutes les ombres et le fond lumineux ;
4. `directional = illumination − diffuse` (≥ 0) — évidence directionnelle, **jamais** multipliée comme lumière.

Payload `light.realismV1.diffuse` / `.directional` (PNG RG u16). Sans flag : cartes Realism inchangées octet pour octet.

## Briques (shader + adaptateur), testées séparément

| Brique | Effet |
|---|---|
| `diffuse` | diffus ET irradiance du spéculaire utilisent la carte diffuse |
| `budget` | `spec ← spec·H/(spec+H)`, `H = directional × luminance médiane du sol source × cavité × contact` : le reflet synthétique reste dans l'excès observé (soft-min, pas une copie) |
| `strength` (dev seulement) | direction/confiance de la lumière depuis l'évidence ; trop prudent avec plusieurs fenêtres → non retenu |

Défaut avec le flag : `diffuse` + `budget`, part directionnelle **0,25**, SATIN, micro LOW, épaule tonale conservée.
Dev : `?sep=diffuse,budget,strength`, `?separation=off`.

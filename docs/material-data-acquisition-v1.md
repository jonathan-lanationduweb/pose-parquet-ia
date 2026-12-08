# Material Data Acquisition V1 — de la photo réelle à la matière du visualiseur

Contrat `material-data-acquisition/1`. Outil interne, pas intégré au site client. Le renderer n'est pas modifié :
- Realism ;
- Material Response ;
- D2 ;
- Material Finish ;
- Material Assets ;
- géométrie, masques et échelle.

Ce lot construit le **chemin d'entrée** des vraies données matière.

## Chaîne

```
photo / fichier fourni  ──►  intake (copie originale, lecture seule, SHA-256)
   ──►  métadonnées (référence, dimensions catalogue, type de prise, origine)
   ──►  cadrage du BOIS (4 coins) + redressement, jamais agrandi
   ──►  contrôles : px/mm, netteté, exposition, éclairage, perspective, échelle, fichier
   ──►  joints candidats (AUTO_CANDIDATE)  ──►  revue humaine (HUMAN_REVIEWED)
   ──►  doublons (EXACT / NEAR) + largeur de bande vs largeur catalogue
   ──►  atlas déterministe : master (vrai détail, privé) + runtime (≤ 1 px/mm) + mobile (≤ 0,5 px/mm)
   ──►  définition matière + index acquisition  ──►  manifest Material Assets V1 + runtime index
   ──►  visualiseur (?materialassets=1) ──► comparaison test-salon CURRENT / NEW
```

## Fichiers

| Rôle | Chemin | Git |
|---|---|---|
| Bibliothèque (pure, déterministe) | `app/services/material_acquisition.py` | oui |
| CLI (ingest / frame / review / build / status / queue) | `scripts/material_acquisition.py` | oui |
| Serveur local (127.0.0.1:8897) | `scripts/material_intake_server.py` | oui |
| Interface | `tools/material-intake.html` | oui |
| Photos originales, métadonnées, revue, images redressées, atlas master | `datasets/private-real/material-intake-v1/<ID>/` | **non** (`datasets/private-real/*`) |
| Atlas runtime et mobile | `web/assets/products/premibel/controlled/<ID>/` | **non** (pixels dérivés de photos privées) |
| Définitions matière + index (JSON léger) | `web/data/material-acquisition-v1/` | oui |
| File d'acquisition, pilotes | `review/material-data-acquisition-v1/` | oui |

Structure d'un produit :

```
datasets/private-real/material-intake-v1/CHENF39031/
  source/<hash12>-CHENF39031_albedo_01.jpg   (originaux, lecture seule)
  metadata.json                              (contrat, dimensions, sources + hash, EXIF)
  review.json                                (cadrage, contrôles, joints, statut, exclusions)
  work/<sourceId>-rectified.png              (redressé, séparé du brut)
  build/atlas-master.webp                    (vrai détail conservé)
```

## Types d'origine et de prise

- `sourceType` :
  - `MANUFACTURER` donne `MANUFACTURER_TEXTURE` ;
  - `CONTROLLED_PHOTO` donne **`CONTROLLED_PRODUCT_TEXTURE`** (une photo Premibel n'est pas une texture
    fabricant) ;
  - `LEGACY_PRODUCT_PHOTO` donne `DERIVED_COLOR_ATLAS`, toujours en confiance LOW.
- `captureType` :
  - `ALBEDO_REFERENCE` : seule prise utilisée pour le rendu ;
  - `FINISH_REFERENCE` : stockée pour un futur travail matériau, aucune roughness n'en est dérivée ;
  - `CALIBRATION_REFERENCE` : charte ou mètre, stockée sans recoloration automatique.
- Priorité dans le manifeste :
  1. `MANUFACTURER_TEXTURE`
  2. `CONTROLLED_PRODUCT_TEXTURE`
  3. `OFFICIAL_*`
  4. `DERIVED_COLOR_ATLAS`
  5. `REPRESENTATIVE_TEXTURE`
  6. `THUMBNAIL_ONLY`
  7. `NO_USABLE_ASSET`

## Politique px/mm V1 (heuristique)

| Classe | px/mm réels |
|---|---|
| VERY_LOW | < 0,5 |
| LOW | 0,5 à 0,99 |
| GOOD | 1,0 à 1,99 |
| HIGH | ≥ 2,0 |

- Le px/mm se mesure **après redressement**, sur la largeur réelle visible : nombre de lames × largeur
  catalogue, ou largeur saisie.
- On retient la valeur la plus prudente entre la largeur et la longueur. Une incohérence entre les deux
  axes déclenche un WARNING.
- Sous 1 px/mm : WARNING, mais acceptable.
- Ces seuils sont une politique V1, à recalibrer sur les premières vraies séances.

## Contrôles (PASS / WARNING / FAIL)

| Contrôle | Mesure | Politique V1 |
|---|---|---|
| Vraie résolution | px/mm après redressement | WARNING sous GOOD |
| Netteté | variance du Laplacien | WARNING < 30 (heuristique, à calibrer) |
| Exposition | % de pixels brûlés (≥ 250) / bouchés (≤ 6) | **FAIL** > 5 % brûlés ; WARNING > 0,5 % |
| Éclairage | p95/p5 de la luminance très lissée | WARNING > 1,25 ; jamais corrigé automatiquement |
| Perspective | `perspectiveDeviation` (écart du quadrilatère au rectangle, en degrés) + dispersion des joints redressés | WARNING > 3° : `SOURCE_NOT_ORTHOGRAPHIC` |
| Cohérence d'échelle | px/mm longueur ÷ px/mm largeur | WARNING hors 0,8 à 1,25 |
| Fichier | qualité JPEG estimée, EXIF, zoom numérique | WARNING si < 85, sans EXIF ou zoomé |
| Largeur de bande | largeur mesurée ÷ largeur catalogue | `BOARD_WIDTH_MISMATCH` hors ±20 % : la confiance baisse |

- Seul un FAIL bloque la génération, sauf acceptation explicite.
- Les WARNING demandent une décision humaine. Aucun score n'est un rejet automatique.

## Lames, revue, doublons

- Les joints sont détectés par le profil de joint sombre et de gradient, autour de multiples de la
  largeur attendue (statut `AUTO_CANDIDATE`). Un joint peu net est marqué incertain.
- L'humain accepte, déplace, ajoute ou supprime les joints et exclut des lames : statut `HUMAN_REVIEWED`.
  **Sans cette revue, aucun atlas n'est produit.**
- Chaque lame (variante) porte :
  - `variantId` et `sourceId` ;
  - le rectangle dans l'image redressée ;
  - les dimensions physiques et la résolution réelle ;
  - un `sha256`.
- `EXACT_DUPLICATE` (mêmes pixels) : la lame compte une seule fois.
- `NEAR_DUPLICATE` (profil ou pHash proche) : signalé, conservé tant que l'humain ne l'exclut pas.
- Les lames ne sont **pas** égalisées en couleur : la variation naturelle est la donnée recherchée.

## Atlas, sans agrandissement

- Les lames sont posées dans le sens de la longueur à l'horizontale (format de rangées du moteur), avec un
  rangement en étagères déterministe.
- Un seul px/mm commun = min(vrai px/mm des lames, plafond). **Uniquement de la réduction.**
- Trois versions :
  - **master** : sans plafond, vrai détail, privé ;
  - **runtime** : ≤ 1 px/mm ;
  - **mobile** : ≤ 0,5 px/mm.
- Le plafond runtime vient du moteur actuel : sa tuile fait 1280 px pour 4,8 m, soit **0,267 px/mm**.
  1 px/mm laisse une marge de ×3,7 sans envoyer de pixels invisibles. Le master garde tout.
- Format : WebP qualité 95 (comparé au JPEG 95 dans chaque build), opaque, sans alpha.
- Même source + mêmes annotations = même atlas, octet pour octet (testé).

## Confiance et micro-normale

| Confiance | Conditions | Micro-normale |
|---|---|---|
| HIGH | photo contrôlée ou fabricant ≥ 2 px/mm, orthographique, diffuse, ≥ 4 vraies lames, revue | ×1 |
| MEDIUM | ≥ 1 px/mm, ≥ 4 lames, revue, une limitation tolérée | ×0,75 |
| LOW | tout le reste, et toute photo « legacy » | ×0,5 |

- L'amplitude de base de la micro-normale n'est pas modifiée.
- La rugosité vient toujours de Material Finish V1, jamais de la photo.
- Aucune carte normal, roughness ou height n'est générée.

## Visualiseur

- Le choix de la matière est fait **au niveau de la page** : `?materialassets=1` charge l'index des
  acquisitions validées après les anciennes matières exactes, et l'acquisition remplace l'ancienne pour le
  même produit.
- Sans ce paramètre, rien ne change (vérifié pixel pour pixel).
- Le marqueur d'analyse `PPAI_MATERIAL_ASSETS_V1` ne suffit pas à changer l'albedo : les matières sont
  choisies avant l'analyse. Le descripteur le signale (`OWN_ATLAS_NOT_LOADED`).
- Dev : `&dev=1&acquisitionindex=<chemin sous web/>` pour les essais à blanc.
- Bouton de l'outil « Tester dans le visualiseur » :
  - rend test-salon en CURRENT puis NEW, avec la même scène, la même géométrie, le même D2 et la même finition ;
  - affiche l'image complète, le crop 100 % et le crop 200 % au plus proche voisin.

## Démarrer

```
python -m scripts.material_acquisition queue        # file + pilotes
python -m scripts.material_intake_server            # http://127.0.0.1:8897/
```

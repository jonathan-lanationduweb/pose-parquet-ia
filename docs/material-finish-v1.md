# Material Finish V1 — finition produit → rugosité / spéculaire

Statut : expérimental, flag **`PPAI_MATERIAL_FINISH_V1` OFF par défaut**. Ne s'applique qu'avec Realism V1 +
Material Response V1 (+ Specular Separation D2) actifs, eux aussi OFF par défaut. Pas « physically correct »,
pas Roomvo-level, pas de cartes fabricant.

## Ce qui change

Avant ce lot, le shader recevait toujours la finition du marqueur (SATIN, rugosité 0,50), quel que soit le produit.
Désormais, avec le flag, chaque produit envoie **sa** finition catalogue. Seule la réponse optique change :
rugosité GGX et F0 diélectrique. La couleur moyenne, la texture, l'exposition diffuse, l'éclairage, la direction de
lumière, la segmentation et la perspective restent inchangés.

## Chemin des données

```
catalogue (finish, aspect)
  → tools/product-concept.html : renderProfile.productFinish = {finish, aspect}
      (aussi dans appliquerMatieresExactes, qui reconstruisait le profil sans la finition)
  → studio.setProductFinish() (web/product/local-renderer.js) → config.productFinish
  → adaptateur (web/scene/projective-v2-adapter.js) : normalizeFinish() → roughness / specF0 (uniforms seuls)
  → shader (web/scene/projective-v2-core.js, inchangé dans ce lot)
```

La finition était perdue à deux endroits : `renderProfile` (famille, motif et dimensions seulement), puis la
reconstruction du profil des produits à matière exacte (`appliquerMatieresExactes`).

## Normalisation (`web/scene/material-finish.js`)

Basée uniquement sur les champs du catalogue Premibel : `finish` (verni / huile / brut) et `aspect` (Mat / Satiné /
Brillant, plus Brossé / Vieilli / Fumé / Tramé, qui sont relevés mais sans effet optique en V1).

| Catégorie | Règle | Rugosité | F0 |
|---|---|---|---|
| VARNISH_GLOSS | « Brillant » | 0,30 | 0,045 |
| VARNISH_SATIN | « Satiné » | 0,50 | 0,040 |
| VARNISH_MATTE | « Mat » | 0,70 | 0,035 |
| OIL_SATIN | huile + satiné/brillant | 0,58 | 0,035 |
| OIL_MATTE | huile (mat ou sans précision) | 0,76 | 0,035 |
| RAW | brut | 0,86 | 0,035 |
| UNKNOWN | pas de mot de brillance pour un vernis / pas de donnée | 0,50 (= SATIN, **repli signalé**) | 0,040 |

Les rugosités sont bornées à [0,2 ; 0,9]. La variation ±0,04 par lame, la micro-normale LOW et l'anisotropie sont
conservées.

Confiance : `high` quand le mot de brillance est explicite, `medium` quand seul le revêtement est connu, `low` pour
le repli.

## Provenance (jamais silencieuse)

`realismInfo.materialResponse.finishInfo.source` vaut :
- `product` : la finition vient du produit ;
- `product-fallback-satin` : finition inconnue, repli SATIN ;
- `dev-override` : forçage `?finish=` ;
- `marker-default` : flag OFF ou `?productfinish=off`.

## Flags et paramètres dev

- Analyse : `PPAI_MATERIAL_FINISH_V1=1` ajoute `productFinish: true` au marqueur `light.materialResponseV1`.
  Hors ligne : `scripts/add_realism_maps.py --material-finish`.
- Avec `?dev=1` :
  - `productfinish=1` force l'usage de la finition produit ;
  - `productfinish=off` sert de kill switch ;
  - `finish=matte|satin|gloss|VARNISH_MATTE|…` force une finition, prioritaire sur le produit.

## Tests

- `node tools/material-finish-v1.check.mjs` : parsing, normalisation, repli, bornes.
- `tests/test_realism_maps.py::test_material_finish_marker_flag_off_by_default`.
- `python -m scripts.review_material_finish` : invariants, régressions, valeurs envoyées, mobile, déterminisme, kill
  switch. Le comparateur est `review/material-finish-v1/index.html`.

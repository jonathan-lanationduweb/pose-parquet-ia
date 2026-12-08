# Material Assets V1 — meilleur asset matière réel par produit

Statut : expérimental, flag **`PPAI_MATERIAL_ASSETS_V1` OFF par défaut**. Flag OFF : rendu pixel-identique au lot
précédent (vérifié sur 4 scènes). Pas « Roomvo-level », pas « production ready ».

Question traitée pour chaque produit : *quel est le meilleur asset matière réellement disponible, et comment le
fournir au renderer sans inventer de détail ?* Les systèmes suivants restent gelés :
- Realism V1 ;
- Material Response ;
- D2 ;
- Material Finish ;
- géométrie, masques, échelle et orientation.

## Architecture

```
catalogue + fichiers locaux (deux dépôts, pose-parquet.com en lecture seule)
  → scripts/audit_material_assets_v1.py      faits, lecture seule → review/material-assets-v1/audit/
  → app/services/material_assets.py          classification, vraie résolution, doublons, coutures, scores, contrat
  → scripts/build_material_assets_v1.py      productId → contrat ; déterministe (mêmes entrées = mêmes octets)
      web/data/material-assets-v1/manifest.json   contrat complet (428 entrées)
      web/data/material-assets-v1/runtime.json    index compact pour le navigateur (54 Ko)
  → web/scene/material-assets.js             lecture, repli, clé de cache, albedo réellement dessiné
  → tools/product-concept.html               profil.productId → studio.setMaterialAsset(descripteur)
  → web/scene/projective-v2-adapter.js       micro-normale proxy × microNormalScale + diagnostics dev
```

Le shader (`projective-v2-core.js`) n'est pas modifié : il reçoit la même texture et une amplitude de micro-normale.

## Priorité des sources

1. `MANUFACTURER_TEXTURE`
2. `OFFICIAL_PRODUCT_TEXTURE`
3. `OFFICIAL_PRODUCT_PHOTO_DERIVABLE`
4. `DERIVED_COLOR_ATLAS`
5. `REPRESENTATIVE_TEXTURE`
6. `THUMBNAIL_ONLY`
7. `NO_USABLE_ASSET`

Une photo de pièce n'est jamais « dérivable » parce qu'elle est grande. Une ambiance avec perspective, meubles et
lumière locale reste `NON_DERIVABLE`, ou donne au mieux un atlas `LOW`. La génération d'atlas n'est autorisée que
depuis les catégories 1 à 3 ; aucune source de ce type n'existe aujourd'hui.

## Contrat (`manifest.json`, une entrée par produit)

`version`, `productId`, `sourceKind`, `assetConfidence`, `detailConfidence`, `microNormalScale`, `fallback`,
`flags` (`LOW_QUALITY_MATERIAL_ASSET`), `maps` {`albedo`, `normal`, `roughness`, `height`}, `physicalWidthM`,
`physicalLengthM`, `variants` {`realSourceVariants`, `syntheticPresentationVariants`, `woodMeters`},
`assetQualityScore` + `subScores`, `provenance`, `hash`, `sourceWidth`/`sourceHeight`.

`maps.albedo` contient :
- `url`, `sha256`, `atlasVersion` ;
- `fileWidth/Height` et `trueDetailWidth/Height`, toujours séparés ;
- `truePxPerMm` et `truePxPerMmSource` (provenance ou estimation) ;
- `storedPxPerMm` ;
- `effectivePixelsPerBoardWidth/Length` ;
- `gpuBytesRGBA`.

`normal`, `roughness` et `height` restent `null` tant qu'aucune carte fabricant réelle n'existe. Une carte dérivée
devra s'appeler `derived*` : `validate_entry` refuse une carte sans `kind` manufacturer/derived. Le contrat accepte
donc plus tard albedo, normal, roughness et height sans changer de forme. Seul l'albedo est implémenté.

## Vraie résolution

- `trueDetail = fichier × (px/mm source ÷ px/mm stocké)` quand la provenance est connue. Exemple : l'atlas
  CHENF36014 fait 818 px stockés à 0,6 px/mm, depuis une source à 0,304 px/mm, soit 414 px de vrai détail.
- Sinon, une estimation par ré-échantillonnage (`true_detail_factor`) détecte un suréchantillonnage propre (×2 → 0,5).
  Elle peut être masquée par la recompression WebP. La provenance prime donc toujours ; l'estimation est étiquetée
  `estimate`.

## detailConfidence et micro-normale

| detailConfidence | Cas | micro-normale |
|---|---|---|
| HIGH | ≥ 1 px/mm réel | ×1 |
| MEDIUM | 0,5–1 px/mm réel, ou procédural propre (détail synthétique sans artefact de compression) | ×1 |
| LOW | < 0,5 px/mm (atlas d'ambiance suréchantillonné, vignette) | ×0,5 |

Seule l'amplitude de la micro-normale proxy est touchée, jamais la couleur, la rugosité, le F0 ni D2. L'atténuation
ne s'applique que si l'atlas propre est réellement dessiné (`albedoInUse`).

## Replis

| Situation | Comportement |
|---|---|
| Flag OFF | rien ne change |
| Flag ON, produit sans asset propre | matière actuelle, `fallback: true`, flag `LOW_QUALITY_MATERIAL_ASSET` |
| Index absent, entrée invalide ou produit inconnu | `NO_USABLE_ASSET`, repli, pas de crash |
| Atlas déclaré mais non servi | matière actuelle, avertissement `OWN_ATLAS_NOT_LOADED` |

## Flag et paramètres dev

- Analyse : `PPAI_MATERIAL_ASSETS_V1=1` ajoute `materialAssets: true` au marqueur `light.materialResponseV1`.
  Hors ligne : `scripts/add_realism_maps.py --material-assets`.
- Dev : `?dev=1&materialassets=1` force l'usage ; `?materialassets=off` sert de kill switch.
- L'effet de rendu n'existe qu'avec Material Response actif, puisque la micro-normale y vit.

## Cache

- Index : un fetch par URL (`loadMaterialAssetsIndex`).
- Descripteur : clé `version|productId|hash`. Le hash inclut le sha256 de l'albedo, donc des pixels changés
  invalident la clé.
- Texture GPU et tuile CPU : cache existant, dont la clé contient `atlas.version`. Changer de scène avec le même
  produit réutilise la tuile.

## Build et vérification

```
python -m scripts.audit_material_assets_v1
python -m scripts.build_material_assets_v1 [ID ...]
python -m scripts.review_material_assets          # captures : tools/renderer-realism.capture.mjs
node tools/material-assets-v1.check.mjs
pytest tests/test_material_assets.py
```

## Limitations et cartes fabricant futures

Aucune texture fabricant, aucune vue produit à plat, aucune carte normal/roughness/height n'existe localement. Toutes
les photos officielles sont des ambiances. Quand le fournisseur livrera de vraies textures :
1. les déposer dans un cache privé avec leur provenance ;
2. les classer `MANUFACTURER_TEXTURE` ;
3. implémenter puis faire relire l'extraction en banque de lames (le build lève volontairement `NotImplementedError`
   tant que ce n'est pas fait) ;
4. renseigner `maps.normal` / `maps.roughness` avec `kind: "manufacturer"`.

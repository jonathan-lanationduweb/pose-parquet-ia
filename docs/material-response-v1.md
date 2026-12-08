# Material Response V1 — physically-inspired floor material response

Statut : expérimental, flag **`PPAI_MATERIAL_RESPONSE_V1` OFF par défaut**. Ce n'est **pas** un PBR complet :
ni environnement HDR, ni vraies lumières 3D, ni cartes normal/roughness fabricant.

## Trois rendus possibles

| Rendu | Condition |
|---|---|
| A. ancien renderer | scène sans `light.realismV1` |
| B. Realism V1 | `light.realismV1` présent, pas de `light.materialResponseV1` (ou `?material=off`) |
| C. Realism V1 + Material Response V1 | `light.realismV1` + `light.materialResponseV1` (analyse avec les deux flags) |

Dev uniquement (`?dev=1`) : `material=v1` force C ; `mr=spec,micro,aniso,tone` choisit les briques ;
`finish=matte|satin|gloss` ; `micro=off|low|medium` ; `mrdebug=spec|normal|rough|light`.

## Modèle (shader `web/scene/projective-v2-core.js`)

Pipeline : texture sRGB → linéaire → diffus Realism V1 (albedo × illumination × teinte locale × contact)
+ spéculaire → épaule tonale (optionnelle) → sRGB. Chaque conversion n'a lieu qu'une fois.

- **Normale macroscopique** : normale du `FloorPlane` calibré (projection existante), orientée vers la caméra.
- **Direction de vue** : rayon du pixel par la caméra calibrée (focale, point principal, rotation) — varie avec la position du pixel.
- **Lumière dominante** : centroïde pondéré de la zone la plus claire de la carte d'illumination sur le sol visible ;
  la direction est le **miroir du rayon caméra** en ce point (le reflet observé définit la lumière).
  Confiance = pic (P99/médiane, 1,3→2,0) × compacité (étalement 0,25→0,6) × élévation. Confiance faible ⇒ spéculaire ≈ 0.
- **Spéculaire** : GGX (Trowbridge-Reitz) + Smith-Schlick G + Fresnel Schlick, F0 diélectrique 0,035–0,045.
  Irradiance = gain local observé × part directionnelle 0,25 (défaut, était 0,5) × confiance. Borné à 2, NaN/Inf → 0.
  Le diffus est réduit de (1 − part·F) : pas de double énergie. Le spéculaire n'est teinté que par la lumière locale, jamais par l'albedo.
- **Rugosité** : MATTE 0,72, SATIN 0,50 (défaut), GLOSS 0,32 ; ±0,04 par lame (déterministe) ; bornée [0,2 ; 0,9].
- **Micro-normale** (lames droites) : pente de luminance de la texture au niveau de mip courant, amplitude faible,
  pente bornée à ±0,12, atténuée sur les joints sombres. Sinon normale plate.
- **Anisotropie** (lames droites) : GGX anisotrope de Burley, 0,3, tangente = sens longitudinal de chaque lame
  (axes du sol reprojetés en 3D + orientation de pose). Bâton rompu / Point de Hongrie : isotrope, normale plate.
- **Tonalité** : épaule douce sur la luminance (identité sous 0,6, roll-off exponentiel vers 1), teinte conservée.
  Remplace, dans ce mode seulement, la compression `albedo·gain/(1+albedo·max(gain−1,0))`.
- **Contact** : la carte de contact Realism V1 module le gain, donc diffus ET spéculaire. Elle est construite comme
  le déficit AU-DELÀ de l'illumination (`illum − near`) : pas de double ombre.

Non fait : reflets d'objets (canapé, fenêtre…), SSR, ray tracing, environnement.
Calculé une fois par photo et par géométrie (adaptateur) ; changer de parquet ne recalcule que les données matière.

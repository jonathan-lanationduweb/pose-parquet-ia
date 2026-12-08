# Cambridge : cause du rendu artificiel et correction

La capture utilisateur utilisait BTRPF39005, associé à `chene-craie`, une texture procédurale blanche. La photographie fabricant locale montre un bois beige. Corriger uniquement le contour ou le moteur de projection ne pouvait pas résoudre cette erreur de matière.

## Changements

- Atlas fabriqué à partir de `room-premibel-chambre.jpg`, photo locale du même produit Cambridge. Quatre fragments retenus après inspection ; fragments contenant des joints transversaux écartés.
- Statut `photo-derived`, aperçu approximatif. La résolution disponible est insuffisante pour certifier la matière exacte. Aucune génération d'image, aucun téléchargement, aucun albedo mesuré inventé.
- Le chargeur accepte cette catégorie photographique sans attribuer le badge « exact ». Si l'atlas est indisponible, le repli Cambridge est beige `chene-sable`, plus craie blanche.
- Ombres observées et grands résidus de lumière déjà calculés par le pipeline repris dans le shader V2. Les reflets sont stockés séparément de l'image RG de gain, pour éviter une perte de données liée à l'alpha Canvas. Température lumineuse globale existante conservée.
- Cache lumineux invalidé aussi lorsque les résidus sont renouvelés après une retouche ; changer de produit garde les préparations photo.
- Bug corrigé : « verni » et « vernis » reçoivent le même profil de finition. « verni mat » reste mat.
- Caméra et projection métrique inchangées ; aucune nouvelle calibration ni inférence IA.

## Vérification

Comparaison réellement rendue dans le simulateur : `review/kitchen-placement/after.png` (ancienne matière blanche) et `photographic-final.png` (matière photographique). Tests de rendu sur cinq scènes × quatre produits × deux viewports ; test spécifique cuisine à 390 px. Les pixels entièrement protégés par les masques restent ceux de la source et la sélection de produit conserve géométrie/masques.

Cette correction ne constitue pas une validation photoréaliste de l'ensemble du catalogue. Les références sans atlas gardent une apparence représentative et les silhouettes des photos importées restent dépendantes de l'analyse. Aucune revendication de perfection ou de qualité Roomvo.

## Reproduction de la matière

`.venv/Scripts/python.exe -m scripts.build_photo_material_candidate web/data/materials/cambridge-source.json BTRPF39005`

Aucun Git distant. Les sources photographiques sont conservées sans modification.

# Conservative occlusion V1

Verdict : `CONSERVATIVE_OCCLUSION_IMPROVED_PARTIAL`.

## Rug preservation

Un tapis etiquete rug est conserve comme patch RGB original dans son contour exterieur existant. Ses trous de segmentation internes sont remplis; ni bounding box, ni convex hull, ni agrandissement global. Une couronne locale de2 pixels source protege les franges. La confiance semantique absente reste absente; ce choix est une politique de conservation, pas une mesure de confiance. Le salon de reference ferme1 trou de masque; les autres protections peuvent deja couvrir le meme trou.

## Complex object strategy / thin objects / contact protection

Les pixels foreground existants ne sont jamais retires par la nouvelle strategie. Les interieurs du contour coarse sont recuperes si le refiner couleur les avait erodes. Les silhouettes ordinaires et les structures fines ont un rayon de1 pixel source; le rayon de2 pixels est reserve aux indices de complexite et aux tapis. La couverture analytique du bord ajoute au plus un demi-pixel d AA, sans gros blur. Les marques protegees ne sortent pas de cette bande, sauf recuperation a l interieur du contour objet/tapis deja fourni.

La complexite combine localement desaccord coarse/refined, structure fine, transitions de masque, edges RGB et confiance de segmentation manquante/faible. Elle ne classe pas de nouveaux objets. Les bas de silhouettes dans le domaine sol produisent contactProtectionMask; ils ne sont pas des contacts physiques mesures. Les contacts et l incertitude sont reunis par max pour eviter de doubler leur alpha.

## Uncertain occlusion / compositor V4

Entrees exposees par createSceneMasks : confirmedOccluderMask, uncertainOccluderMask, contactProtectionMask, occlusionComplexity, occlusionSafety.

Le masque transmis au compositor V4 est C + (1-C)*U. La couverture visible reste donc floor*(1-C)*(1-U). Les shaders GPU et le moteur Canvas continuent d utiliser le meme compositor, sans pipeline supplementaire. Le parquet est toujours calcule geometriquement sous les objets; seule sa visibilite est reduite. Les priorites sont confirmed/rug, protection fine/contact, incertitude puis sol.

Le backing plate est directement la photo du raster de rendu issue du master source Render Quality V1. Dans cette strategie, aucune inversion de melange ne reconstruit les couleurs du bord: les pixels source mixtes sont conserves volontairement. Cela accepte un tres leger liseret d ancien sol au lieu d un parquet sur l objet. V4 est reapplique autour de ce masque, avec ses constantes inchangees. Les champs foreground et eclairage source ne sont pas inferes de nouveau par produit.

## Mask resolution / zoom alignment

Les rayons utilisent sourceWidth/sourceHeight du master decode, transmis par le renderer, pas les dimensions CSS ni le DPR. La carte est rasterisee a la densite du rendu. Les changements de densite reconstruisent la rasterisation depuis la source et les retouches normalisees existantes; aucune calibration complete n est demandee. Les contours du refiner V6 existant ne constituent pas une GT.

## Preserved area / quality gate

Les aires sont ponderees par floor coverage. confirmedOccluderArea est la partie du domaine sol deja masquee par les objets. uncertainProtectedArea exclut le confirmed. preservedOriginalRatio inclut les objets reels; additionalPreservedRatio mesure uniquement le supplement par rapport au masque refined actuel. Le budget3% concerne ce supplement, pas la taille du lit ou du tapis. Un depassement est UNRESOLVED, sans supprimer un objet pour artificiellement rentrer dans le budget. SAFE veut dire aucune alerte detectee par ces controles; jamais preuve que tous les obstacles ont ete detectes.

| Scene | Supplement sol original | Total masque dans domaine sol | Protection seule ms | Preparation masques ms | Etat |
|---|---:|---:|---:|---:|---|
| sofa | 0.747% | 13.40% | 951.4 | 1741.6 | CONSERVATIVE |
| thin-legs | 1.892% | 21.78% | 315.0 | 830.6 | CONSERVATIVE |
| plant | 1.332% | 30.01% | 378.4 | 1199.1 | CONSERVATIVE |
| chambre | 0.273% | 4.26% | 289.3 | 440.8 | CONSERVATIVE |
| petite-piece | 0.602% | 4.56% | 169.3 | 481.7 | CONSERVATIVE |

Tous les cas restent sous3% supplementaire. Les valeurs totales21.8% table et30.0% chambre comprennent deja les meubles/lit detectes, pas des blobs ajoutes par prudence. Les temps sont un releve local Chrome headless pendant d autres tests; ni percentile de production ni mesure sur vrai telephone.

## Visual before / after

review/conservative-occlusion-v1/index.html :5 scenes, meme materiau BTRPF39009 et geometrie strictement identique avant/apres. Fichiers par scene01-original,02-current-final,03-conservative-final,04-confirmed-mask,05-uncertain-mask,06-contact-mask,07-current-200,08-conservative-200; contacts source et overlay ajoutes. Les crops200% utilisent nearest-neighbor et exactement les memes coordonnees, sans sharpen.

Inspection visuelle : tapis conserve et coins plus continus, contacts des chaises plus remplis, reduction des petits pixels de parquet au pied du lit. Des liserets d ancien sol et des fragments deja mal classes restent visibles sous certains meubles et au bas des pieds. Ce lot ne corrige pas une grande region d objet totalement absente du masque. La plante n utilise pas de boite englobante: seuls pot/tiges/feuilles deja declares et leurs voisins immediats sont proteges.

Aucune capture Roomvo correspondante verifiee localement. Aucune photo privee n a ete envoyee a un service externe pour fabriquer une comparaison. Pas de score de rappel foreground ni de validation humaine GT inventes.

## Source RGB preservation / tests

- Tous les pixels occlusion=255 des cinq scenes sont exactement identiques au RGB source dans les renders captures (ecart max0/255). Cela prouve la conservation dans le support connu, pas la detection de tous les objets.
- Matrices camera/plan rigoureusement identiques current/conservative sur5/5 scenes.
- Deux changements de produit par scene benchmark : compteur protectionBuilds1 ->1.
- Test tapis synthetique dans createSceneMasks : trou interne rempli, coeur intact, zone distante libre, backing plate meme objet source.
- Tests purs : foreground erode recupere, structures1px conservees, rayon exprime en source, aucune protection distante, budget excede signale UNRESOLVED.
- Non-regressions GPU compositor57 600 canaux (erreur max0.501 niveau), fallback Canvas50 043 pixels hors sol (ecart0), validation V3 et reprojection GPU660 points passes.

## Zoom/mobile/cache : resultat

Controle UI effectif sur bureau-meuble :1440 DPR1 et390x844 DPR2. Les deux donnent le meme SHA256 de masque. Aux zooms1/1.5/2, photo, parquet et overlay ont exactement le meme ViewTransform, et les masques ne changent pas. Cinq produits successifs gardent protectionBuilds=1, matrices camera identiques et0 appel analyze-room. Preuve : review/conservative-occlusion-v1/zoom-mobile-cache.json et les six captures zoom.

Le premier harness de ce controle transferait de grands tableaux de pixels a chaque etape et est reste trop long; il a ete arrete, puis remplace par des empreintes SHA256 calculees dans le navigateur et un watchdog180s. Aucun autre navigateur ou serveur n a ete arrete.

## DEV mode

Diagnostic DEV > Protection objets : confirmed rouge, incertain orange, contact jaune, sol vert. L overlay partage le meme data-vp/ViewTransform que les photos. La legende et le panneau Qualite/resolutions exposent le budget, le statut et le nombre de constructions. Les controles de retouche explicite Ajouter gardent leur priorite utilisateur; les statistiques precisent qu elles portent sur les masques automatiques avant cette derogation.

## Performance

Construction liee a la photo et mise en cache avec le masque existant. Aucun nouveau SAM2, depth model, appel analyse obstacle ni calibration lors du changement de produit. Les protections recouvrent les memes supports de masque avant/apres zoom; pas de recalcul lie directement a l orientation ou a la largeur des lames. Les operations lourdes se limitent au build photo/rasterisation ou retouche explicite.

## Files

- web/scene/conservative-occlusion.js : politique locale pure et diagnostics.
- web/scene/mask.js : masques de groupes, tapis opaques, cache, fusion et source RGB.
- web/scene/renderer.js : dimensions master pour les rayons et diagnostics de securite.
- web/scene/schema.js : preservation du champ confidence existant si fourni, null sinon.
- web/product/diagnostic-layers.js et geometry-review.js : overlay DEV et legende.
- tools/conservative-occlusion-v1*.check.mjs et conservative-occlusion-v1-report.py : tests et revue reproductible.

## Git / limitations / verdict

Branche feature/foreground-seed-recovery-v6 conservee, aucune operation distante. Le working tree contenait les lots precedents; aucun reset, rebase ou merge. Les fichiers prives de review restent ignores par Git. Aucun catalogue, materiau, lighting V4, modele de profondeur, calibration ou dependance Python modifie.

CONSERVATIVE_OCCLUSION_IMPROVED_PARTIAL : moins de petites fuites dans les contours connus, avec preservation supplementaire bornee sur ces scenes. Les objets completement manquants et les grosses erreurs semantiques restent a corriger par annotation/retouche; des franges ou halos existants demandent encore une revue humaine.

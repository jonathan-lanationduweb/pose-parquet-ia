# Qualite de rendu V1

Verdict : `RENDER_QUALITY_IMPROVED_PARTIAL`.

Le lot conserve la geometrie et le foreground V6. Aucune nouvelle calibration, IA, dependance Python ou reference produit. Le theme clair/sombre est une option interface uniquement, a droite de Favoris; choix persiste localement et respect de la preference systeme au premier chargement.

## Causes et corrections

- Q1/Q3 : le loader reduisait la photo a 1100 x 825 maximum sur mobile. Le rendu GPU partait de cette version et le zoom CSS agrandissait ses pixels. Le master original decode est maintenant conserve; toute densification repart de lui, en une seule reduction si necessaire.
- Q12 : Fit montre maintenant toute la photo centree. Zoom molette/pointeur et pinch/pan restent dans le ViewTransform partage; les marges autorisent le deplacement ancre au lieu du recentrage force. Borne utile source/DPR/GPU, plafond 4096 px / 8 MP. Pas de warp post-rendu.
- Q5 : couverture analytique des joints avec derivee fwidth et convergence vers la moyenne en minification. Pas de sharpen global.
- Q6/Q7 : les rayons de feather/contact sont en pixels source, avec correction du ratio X/Y. Hors floor coverage, restitution directe du backing plate. Les retouches vectorielles et leur historique sont transportes entre resolutions.
- Q2 : tuile materiau 1024 -> 1280 (plafond existant); cela ne cree pas de grain absent dans les assets.
- Q4 : mipmaps/trilineaire et anisotropie existaient deja. Le lot conserve le defaut min(16, deviceMax), ajoute un comparatif GPU reel et les controles DEV 1/4/8/max et mipmaps on/off.

## Audit des buffers

| Etape | Format / espace | Resolution et traitement |
|---|---|---|
| Original | image decodee navigateur, sRGB | Master natif conserve. Aucun backing plate issu de segmentation. |
| Analyse | SceneData / coordonnees source | Normalisation existante preservee, aucune nouvelle inference. |
| Floor / foreground | UNORM8 | Raster vectoriel a la resolution de rendu; contours normalises conserves. Augmenter le raster ne recree pas la precision absente du masque V6. |
| Photo / framebuffer / canvas | RGBA8, sRGB | Meme raster; GL photo NEAREST a 1:1; rendu direct. Export PNG natif borne, independant du CSS. |
| Shading / residuals | maps lentes encodees, upload flottant/UNORM selon carte | Carte shading jusqu a 460 px de large pour ces cas; ce signal module le parquet, ne remplace pas les pixels photo. |
| lightLayer V4 | gain scalaire, decode Float32 puis RGBA16F | Aucun des cinq fichiers benchmark ne contient de lightLayer explicite; fallback shading existant actif. Pas de revendication de validation V4 complete sur cet echantillon. |
| Materiaux | albedo/relief RGBA8 | Tuiles 1280; 11 niveaux mip GPU, LINEAR_MIPMAP_LINEAR; aniso max observe16. WebP atlas d origine inchange, pas de recompression ajoutee. |
| CSS / DPR | viewport 390 x 844 DPR2 et 1440 desktop | ViewTransform unique, toutes les couches groupees. Densite requise = taille CSS photo x DPR, avant plafond source/GPU. |

## Mesures 5 photos x 3 motifs

| Scene | Avant | Nouveau | Source |
|---|---|---|
| chambre | 1100 x 734 | 1600 x 1067 | 1600 x 1067 |
| thin-legs | 1100 x 733 | 1125 x 750 | 1125 x 750 |
| plant | 722 x 825 | 900 x 1029 | 900 x 1029 |
| sofa | 1100 x 733 | 1536 x 1024 | 1536 x 1024 |
| petite-piece | 1100 x 734 | 1600 x 1067 | 1600 x 1067 |

Hors sol : SSIM minimum 0.99999326, ecart maximum 1/255. SSIM moyen ancien 0.950149, apres remise dans les coordonnees source. Ces chiffres de conservation ne mesurent pas la justesse du parquet.

Toutes les matrices de projection avant/apres sont strictement identiques (15/15). Le deplacement des contours est mesure dans metrics.json; il inclut l arrondi raster du masque de base, pas une modification de geometrie. Edge energy, contraste et energie haute frequence sont diagnostics sans GT; une energie plus forte peut aussi signifier aliasing.

## References materiaux

| Produit | Motif | Fidelite | Detail disponible |
|---|---|---|
| CHENF36014 | Lames | exact | Atlas0.6 px/mm, rangees90 px pour150 mm. |
| BTRPF39009 | Baton rompu | exact | Atlas0.6 px/mm, rangees54 px pour90 mm. |
| POINF36005 | Point de Hongrie | representative | Pas d atlas exact propre dans le depot; sert a verifier le motif, exclu de toute conclusion de fidelite exacte. |

La mission demande trois motifs avec de bons assets. Deux references exactes seulement sont disponibles pour ce trio; le troisieme est un controle moteur explicitement limite. Aucune nouvelle texture inventee.

## Revue visuelle

review/render-quality-v1/index.html fournit15 comparateurs, crops100% et200%, bords sol/objet et profondeur. Le current est remis UNE fois en coordonnees source par bilineaire pour aligner les crops. Les200% sont agrandis en nearest, sans sharpen. Les vues11/12 sont des vues du raster, pas des captures de gestes fabriquees; les gestes sont controles separement dans zoom-export-tests.json.

Inspection : la piece vide gagne nettement en lisibilite des lames/joints dans le fond et conserve les details du mur. La chambre gagne en definition mais montre encore des pixels/halos au pied du lit. La table conserve des defauts ponctuels de contour/contacts et la lumiere peut rester trop brillante sur certaines zones. Les crops200% peuvent reveler un joint en escalier; le lot ne peut pas etre declare equivalent a Roomvo. Le sofa et le petit bureau gardent leurs limites de masques et d echelle de reference.

Aucune capture Roomvo correspondante verifiee localement. Le dossier roomvo-core contient notre propre UI Pose Parquet (verification de01-demo-room.jpg), pas une reference concurrente. Aucun upload prive vers un service externe. Pas de score comparatif Roomvo invente.

## Lumiere et contacts

Audit du shader : avec lightLayer explicite, le gain spatial shading/residual est remplace, exposition/tint conserves; le compositor applique la couche V4. Sans lightLayer, fallback existant. La photo hors sol ne traverse pas ce gain. La carte lente ne floute donc pas le backing plate. Contacts conserves a strength0.45, feather1.5px source, spread12px source; pas de retuning arbitraire. Les halos residuels viennent notamment du contour foreground et de l ancienne apparence autour des objets; ils demandent une validation dediee, pas une sur-nettete globale.

## Tests

- Theme :1440 et390 DPR2, preference conservee au reload, aucun debordement header, canvas et camera bit-identiques au basculement. Captures light/dark.
- Zoom :1/1.5/2/3,1440 et390 DPR2 sur source technique3200x2134; ancrage pointeur et pinch/pan exacts; aucune mutation camera.
- Export3200x2134 : plus de5millions de pixels hors sol compares, ecart RGB maximum0 dans le navigateur. PNG source independant du viewport; JPEG existant utilise aussi cet export source.
- Cinq produits successifs : resolution conservee, matrices camera inchangees, une analyse photo seulement et aucun appel placement-constraints.
- GPU :660 points, erreur reprojection max0.000049px; masque0.000085px.
- Confirmation V3/cache/scale/stale/cancel et cache materiaux : passent.
- Matrice filtres GPU :sans mip/aniso1 puis mip1/4/8/16; captures et metadonnees en review.
- Politique raster :no upscale, limites8MP/4096/GPU, densite dynamique; retouches normalisees et undo/redo preservables.

## Limites et prochaine revue

Verdict partiel : definition et zoom corriges, pas une promesse de detourage parfait ni de qualite Roomvo. Les assets exacts haute definition du chevron, des references visuelles comparables et la revue des contours foreground restent necessaires pour aller au-dela. Controle navigateur Chrome logiciel local; pas un test de performance sur vrai telephone. Le temps de densification depend du GPU et des maps; la densification est debouncee140ms, sans reduction repetee ni recalibration.

Branche courante conservee. Reviews privees ignorees par Git. Aucune operation distante.

Deux anciens controles V4 ont ete confrontes au lot : le harness de rendu ancien ne confirmait pas le placement V3 (`no render`), et le harness GLSL exigeait `uTexel`, desormais optimise car le rayon utilise `uImageSize`. Ils n ont pas ete declares verts. Leur controle pertinent a ete repris dans `render-quality-v1-compositor.check.mjs` avec les dimensions source explicites :57 600 canaux testes, erreur max0.501 niveau. Le fallback Canvas passe aussi50 043 pixels hors sol avec ecart0. Le test normalise des retouches conserve stroke, undo et redo entre100x80 et200x160.

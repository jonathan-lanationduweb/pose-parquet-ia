# Audit des paramètres spatiaux Skirting V3

V3 gelée : aucun paramètre ci-dessous n’a été modifié. La variante transporte les données vers un raster de référence 1600 × 1067 ; elle n’applique pas aveuglément un multiplicateur aux scores.

| PARAMETER | CURRENT UNIT / VALUE | RESOLUTION DEPENDENCE | SHOULD SCALE |
|---|---|---|---|
| ratios | [0.02, 0.0225, 0.025, 0.0275, 0.03, 0.0325, 0.035, 0.0375, 0.04, 0.0425, 0.045, 0.0475, 0.05, 0.0525, 0.055, 0.0575, 0.06, 0.0625, 0.065, 0.0675, 0.07, 0.0725, 0.075, 0.0775, 0.08, 0.0825, 0.085, 0.0875, 0.09, 0.0925, 0.095, 0.0975, 0.1, 0.1025, 0.105, 0.1075, 0.11, 0.1125, 0.115, 0.1175, 0.12, 0.1225, 0.125, 0.1275, 0.13] (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| ratio_plausible | [0.025, 0.09] (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| pic_min | 1.08 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| marge_horizon | 8 (reference y px) | geometric distance | YES — reference raster |
| hauteur_min_px | 4.0 (reference y px + source sampling floor) | projected edge separation | YES — reference raster |
| tolerance_bord_px | 3 (reference y px) | H0/H1 decision neighborhood | YES — reference raster |
| recherche_dessus_px | 8 (reference y px) | top/bottom search extent | YES — reference raster |
| poids_chroma | 1.0 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| nettete_floue | 1.5 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| saut_max_px | 4.0 (reference y px) | support segmentation jump | YES — reference raster |
| residu_angle_px | 3.0 (reference y px) | line fit residual | YES — reference raster |
| segment_min_colonnes | 30 (reference x columns) | relative wall support length | YES — reference raster |
| application_min_colonnes | 60 (reference x columns + source count floor) | relative actionable wall support | YES — reference raster |
| poids | {"GEOMETRY": 0.2, "EDGE_MAGNITUDE": 0.15, "LAB_DIFFERENCE": 0.15, "HORIZONTAL_CONTINUITY": 0.15, "WALL_ABOVE": 0.1, "FLOOR_BELOW": 0.05, "NEIGHBOR_SUPPORT": 0.2, "TEXTURE_REJECTION": -0.25, "SHADOW_REJECTION": -0.25} (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| confiance_min | 0.6 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| marge_decision_min | 0.25 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| soutien_min | 0.6 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| deja_correct | 0.85 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| risque_max | 0.45 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| retrait_max_fraction | 0.03 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| modele_bande | True (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| bande_arete_ratio | 1.5 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| joint_ratio | 0.6 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| pic_net_min | 1.25 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| bas_sur_interieur_min | 1.5 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| ligne_dessous_max | 1.0 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| sauvetage_geometrie_min | 0.8 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| sauvetage_double_arete_min | 0.6 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| sauvetage_attache_mur_min | 0.6 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| sauvetage_continuite_min | 0.7 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| sauvetage_indice_min | 0.5 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| poids_bande | {"GEOMETRY": 0.2, "DUAL_EDGE": 0.2, "WALL_ATTACHMENT": 0.15, "HORIZONTAL_CONTINUITY": 0.15, "NEIGHBOR_SUPPORT": 0.15, "BEST_MATERIAL_CUE": 0.15, "ALIGNED_JOINT": -0.3} (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| revue_min | 0.5 (dimensionless / configuration) | ratio, score, physical proportion, or policy | NO |
| gradient Gaussian | sigma=1 and 3 px (sigma=1 and 3 px) | 2D spatial smoothing, scales X and Y | YES — reference raster |
| Sobel derivative | 3x3 px, /4 amplitude (3x3 px, /4 amplitude) | spatial derivative support; amplitude stays in reference-pixel units | YES — reference raster |
| _echantillon | vertical +/-1 row (vertical +/-1 row) | rounding tolerance | YES — reference raster |
| e1m local max | 3x1 dilation (3x1 dilation) | vertical +/-1 row | YES — reference raster |
| ROI bounds | -12 above / +30 below (-12 above / +30 below) | spatial buffer around projected band | YES — reference raster |
| band interior | yt+2, max(yt+3,yb-1) (yt+2, max(yt+3,yb-1)) | interior sampling offsets | YES — reference raster |
| floor control strip | yb+3, max(6,height) (yb+3, max(6,height)) | spatial offsets and sampling width | YES — reference raster |
| wall attachment | yt-[1..5] px (yt-[1..5] px) | semantic sampling offset | YES — reference raster |
| wall/floor class samples | 5 samples between yt-3-height / yt-3 and yb+3 / yb+3+height (5 samples between yt-3-height / yt-3 and yb+3 / yb+3+height) | offsets scale; number of samples does not | YES — reference raster |
| parallel joint search | k=5..3*height+5, local maxima +/-1 row (k=5..3*height+5, local maxima +/-1 row) | search extent and sampling stencil | YES — reference raster |
| near-floor edge search | k=4..max(10,1.5*height)+4 (k=4..max(10,1.5*height)+4) | offset and minimum window | YES — reference raster |
| robust line inlier cutoff | max(2 px, residual percentile 70) (max(2 px, residual percentile 70)) | 2 px scales; percentile does not | YES — reference raster |
| homogeneity smoothing | 31 columns (31 columns) | horizontal spatial smoothing | YES — reference raster |
| aligned profile | u=-0.6..3, step .05 (u=-0.6..3, step .05) | u is normalized by predicted band height; no extra scale | NO |
| profile peak/neighbor windows | +/- .1 / .2.. .4 height, interior .25.. .75 (+/- .1 / .2.. .4 height, interior .25.. .75) | fractions of projected band height | NO |
| Lab thresholds | 12 deltaE, .5 / 1 / .001 stabilizers (12 deltaE, .5 / 1 / .001 stabilizers) | color/gradient magnitude, not spatial length | NO |
| texture ratios | 0.3 orientation, ln(2), joint counts >=2 (0.3 orientation, ln(2), joint counts >=2) | dimensionless contrast/statistics | NO |
| trace decimation | n//40, minimum step1 (n//40, minimum step1) | diagnostic sample count only; one grid step is numerical | NO |
| round/ceil/clip | integer index, nearest row (integer index, nearest row) | numerical discretization; not a confidence threshold | NO |
| segmentation recursion | max depth3 (max depth3) | algorithmic work/partition bound | NO |
| retirement hard cap | 3% of source baseline (3% of source baseline) | product safety, reapplied after mapping to source | NO |

Le minimum de 60 colonnes correspond à 3,75 % de la largeur de référence. À 800 px il représente 30 colonnes source, avec un plancher d’échantillonnage supplémentaire de 12 colonnes source. Le plancher statistique n’est pas une preuve calibrée de fiabilité.

La bande doit encore posséder au moins les 4 pixels source exigés par le détecteur pour séparer ses arêtes et leurs voisinages. Le upsampling ne satisfait pas cette exigence.

Les valeurs numériques epsilon, les proportions de hauteur, les coefficients de score et la limite 3 % restent sans dimension. Voir le manifeste exhaustif numeric-literals.json pour les constantes implicites et leurs lignes source.

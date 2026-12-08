# Séparation sol / plinthe — V2 (conservatrice, désactivée par défaut)

> Étendue par la V3 « bande » : `docs/skirting-separation-v3.md`. La V2 reste
> reproductible avec `ParametresPlinthe(modele_bande=False)`.

> Principe : **sans preuve suffisante que le pixel est de la plinthe, on garde
> le sol.** Hors `SKIRTING_CONFIDENT`, le masque rendu est le masque reçu,
> bit pour bit (testé).

Code : `app/services/skirting.py`. La V1 est figée dans
`app/services/skirting_v1.py`, pour comparaison seulement. Réglage :
`PPAI_SKIRTING_SEPARATION`, **faux par défaut**, en attente d'une revue
humaine. L'étape appartient à l'analyse PHOTO, dans la passe qualité de
`pipeline.py`. Elle ne reçoit aucun produit, et un changement de parquet ne la
relance pas : l'analyse est mise en cache par empreinte de photo côté client.

## Cause racine de la V1

La V1 lisait le haut de plinthe comme une arête « s'assombrit vers le bas ».
Une plinthe **blanche** sous un mur beige fait l'inverse. Son haut devenait
donc invisible, l'hypothèse « le masque est déjà bon » perdait, et la coupe
descendait dans le parquet : environ 5 500 px de vrai sol sur le séjour,
2 542 px sur l'entrée cadrée.

## Méthode V2

1. **Arête bidirectionnelle** : norme du gradient vertical dans Lab, avec
   `ΔE = √(ΔL² + w·(Δa² + Δb²))` et `w = 1`. Une transition faible en
   luminance mais forte en chroma compte. Le signe de L* n'est gardé que pour
   le diagnostic (`edgeSign.topDarkensDown`).
2. **Paires géométriques** : la relation `y_b − y_t = r·(y_b − y_h)` est
   conservée, avec un `r` unique par pièce. Elle est lue par une recherche
   grossière puis affinée. On cherche le bas `y_b` autour du bord du masque,
   sans supposer qu'il est au haut, au milieu ou au bas de la plinthe ;
   `score = √(E(y_t)·E(y_b))`.
3. **Hypothèses par colonne, au même `r`** :
   * H0 / H2 : le bord actuel EST le bas de plinthe (|y_b − y_m| ≤ 3 px) ;
   * H1 : il y a débordement, avec le haut au-dessus ou au niveau du bord et
     le bas plus bas. On coupe alors `[y_m, y_b)` ;
   * « dans le sol » : la paire est entièrement sous le bord. Ce sont des
     joints ou du veinage, et cela ne compte jamais pour H1 ;
   * H3 : rien ne domine, donc aucune modification.
4. **Candidats → segments → consensus → validation** :
   * les colonnes sont groupées en supports. Un support est coupé aux trous,
     aux sauts de bord de plus de 4 px (porte, meuble) et aux angles (écart à
     la droite de plus de 3 px). Rien n'est lissé à travers une porte, un
     meuble, un angle ou un tapis ;
   * la règle « mur au-dessus » de la V1 est conservée (cas du piano et du
     tapis) ;
   * sur un segment retenu, la coupe suit la **droite robuste** du bas de
     plinthe, pas le meilleur pixel de chaque colonne.
5. **Score combiné d'un segment** :

| composante | poids | mesure |
| --- | --- | --- |
| GEOMETRY | +0,20 | part des colonnes où H1 est la meilleure lecture |
| EDGE_MAGNITUDE | +0,15 | arêtes face à l'arête la plus forte du sol voisin |
| LAB_DIFFERENCE | +0,15 | ΔE entre la bande coupée et le sol dessous, /12 |
| HORIZONTAL_CONTINUITY | +0,15 | part d'inliers à 2 px de la droite |
| WALL_ABOVE | +0,10 | étiquette mur au-dessus du haut |
| FLOOR_BELOW | +0,05 | étiquette sol sous le bas |
| NEIGHBOR_SUPPORT | +0,20 | part des colonnes où H1 gagne avec la marge |
| TEXTURE_REJECTION | −0,25 | le bas n'est pas plus fort qu'un joint du sol proche |
| SHADOW_REJECTION | −0,25 | arête diffuse (netteté σ1/σ3 < 1,5) et achromatique |

6. **Décision** :
   * un segment est coupé seulement si toutes ces conditions sont réunies :
     confiance ≥ 0,60, `minimumDecisionMargin` ≥ 0,25, soutien des voisins
     ≥ 0,60, rejets texture et ombre < 0,5, mur au-dessus, et **au moins 60
     colonnes** ;
   * `minimumDecisionMargin` est la médiane de `(S_H1 − S_H0) / S_H1`. À
     0,25, la lecture « débord » doit être au moins 1,33 fois plus forte que
     « déjà correct ». Un gain minuscule ne déplace jamais le contour ;
   * la condition des 60 colonnes vient d'une mesure : un segment de 30
     colonnes, collé à un chambranle sur `bureau-vide`, passait alors que son
     voisin sur le même mur était ambigu.
7. **Garde-fous** :
   * si `r` est hors de [0,025 ; 0,09], l'état est `SKIRTING_IMPLAUSIBLE`.
     On ne force jamais une hauteur ;
   * `floorRemovalRisk` combine soutien faible (0,25), hauteur douteuse
     (0,20), part de sol retirée (0,20), continuité faible (0,20) et conflit
     image / géométrie (0,15). Au-dessus de 0,45, rien n'est appliqué
     (failsafe) ;
   * **limite dure** : si la coupe retire plus de 3 % du sol, rien n'est
     appliqué (failsafe). C'est un garde-fou, pas une preuve ;
   * en cas d'exception, le masque d'origine est rendu avec
     `failsafe = true`, via `separer_plinthe_sure`.

Tous les seuils sont dans `ParametresPlinthe`, et nulle part ailleurs.

États : `SKIRTING_CONFIDENT`, `SKIRTING_AMBIGUOUS`, `SKIRTING_IMPLAUSIBLE`,
`SKIRTING_NOT_PRESENT`, `SKIRTING_ALREADY_CORRECT`.

## Diagnostic DEV

`sceneProvenance.skirting` contient :
* l'état, la marge, `floorRemovalRisk`, le ratio, le pic et la hauteur ;
* les raisons, les temps et le signe de l'arête haute ;
* pour chaque segment : composantes, raisons et trace.

Le bouton « Plinthe V2 · candidats » du panneau Diagnostic DEV dessine ces
traces : bord actuel en bleu, haut candidat en jaune, bas candidat en cyan,
contour retenu en vert, candidat rejeté en rouge
(`web/product/skirting-diagnostic.js`).

## Mesures (4 novembre 2026, 24 scènes de démonstration)

`python -m scripts.review_skirting_separation_v2`, sorties dans
`review/skirting-separation-v2/` :
* `index.html` : la matrice ;
* `compare.html` : comparaison et décisions ;
* par scène, les vues 01 à 10.

| scène | V1 retirés | état V2 | V2 retirés |
| --- | --- | --- | --- |
| séjour (plinthe blanche) | 5 498 | ALREADY_CORRECT | **0** |
| entrée cadrée | 2 542 | ALREADY_CORRECT | **0** |
| piece-claire | 5 352 | AMBIGUOUS (marge, joints) | **0** |
| premibel-piano (tapis) | 0 | NOT_PRESENT | 0 |
| petit bureau | 8 034 | AMBIGUOUS (`looks_like_parquet_joint`) | 0 |
| chambre | 756 | **CONFIDENT** | 1 228 (0,59 % du sol) |

* 23 scènes sur 24 restent bit-identiques. La dernière, `terrasse-mer`, n'a
  pas d'horizon et n'est pas modifiée non plus.
* La V2 rend 30 510 px que la V1 retirait, sur les 31 134 px qu'elle retirait
  en tout.
* Sur `chambre`, le rendu parquet montre la plinthe en bois réapparaître
  entre le mur et le parquet ; la coupe est jugée juste à l'œil.
* Petit bureau : l'IoU contre la référence éditoriale reste à 0,905 (pas de
  dégradation), mais le gain de la V1 (0,937) n'est **pas** repris. La bande
  du mur gauche est une vraie plinthe, mais le parquet sombre juste dessous a
  des arêtes aussi fortes que le bas de plinthe : la preuve est jugée
  insuffisante.

Temps sur la bande du bord du sol, médiane (max), en ms :
* Lab 39 (268) ;
* gradients 91 (156) ;
* recherche de `r` 32 (347) ;
* score des candidats 7 (30) ;
* groupement 4 (8) ;
* score des segments 8 (24) ;
* **total 179 (587)**.

Machine chargée, mesures bruitées. C'est un ordre de grandeur sous la passe
OneFormer + bord ×2, qui prend plusieurs secondes.

## Limites

* La référence du séjour blanc est un **candidat automatique**, pas une
  vérité terrain humaine. `compare.html` permet de l'accepter, de la refuser
  ou de la corriger (via l'annotateur). Les décisions vont dans
  `localStorage` et s'exportent en JSON.
* Le rendu parquet de la revue est un rendu Python :
  * homographie du carré de référence de la scène ;
  * chêne procédural ;
  * ombrage tiré de la photo.

  Il compare deux masques à l'identique mais ne remplace pas le moteur WebGL.
* Une seule scène est coupée en confiance sur 24 : la V2 est sûre, mais
  encore peu utile. Le cas « plinthe de même bois que le parquet » (petit
  bureau) reste non résolu.
* L'hypothèse est une caméra sans roulis.

Tests :
* `tests/test_skirting_v2.py` (14 tests : contraste dans les deux sens, blanc
  peu contrasté, déjà correct bit-identique, hauteur implausible, joints,
  ombre, tapis, porte, continuité, marge, limite dure, repli,
  diagnostic JSON) ;
* `tools/skirting-diagnostic.check.mjs` ;
* `tests/test_skirting_v1.py` (la V1 figée).

# Séparation sol / plinthe — V3 « bande » (désactivée par défaut)

> La V3 **ajoute une preuve structurelle**. Elle ne baisse aucun seuil de la
> V2 : marge 0,25, confiance 0,60, soutien des colonnes voisines 0,60,
> 60 colonnes, `floorRemovalRisk` ≤ 0,45 et limite dure de 3 % restent tels
> quels (testé).
>
> `PPAI_SKIRTING_SEPARATION` reste **faux**.
>
> Code : `app/services/skirting.py`. `ParametresPlinthe(modele_bande=False)`
> reproduit la V2 à l'identique.

## Statut de la revue humaine

Aucune décision humaine n'a été fournie : il n'existe aucun export
`skirting-v2-decisions.json` ni `skirting-v3-decisions.json`. Tous les
candidats restent donc **`automatic-unvalidated`**.

La validation de `sejour` et de `chambre` se fait dans
`review/skirting-separation-v3/compare.html`, avec les boutons Accepter,
Refuser, Corriger et l'export JSON.

## Cause racine du cas bois / bois (petit bureau)

Vu de près, avec un grossissement ×6 :
* le masque monte jusqu'au haut de la plinthe ;
* le haut de plinthe (mur clair / bois foncé) est une arête très forte ;
* le bas n'est qu'un fin liseré, entre une plinthe brun foncé et une lame brun
  foncé. Colonne par colonne, il est plus faible que le joint « lame foncée /
  lame claire » situé juste en dessous.

La V2 le classait donc à raison `looks_like_parquet_joint`, avec une confiance
de 0,58. La couleur seule ne peut pas trancher.

## Modèle bande

Une plinthe est une BANDE : haut, surface, bas, à l'espacement géométrique
`y_b − y_t = r · (y_b − y_h)`.

**Profil aligné** (`profil_aligne`) :
1. On ajuste la droite robuste du haut de plinthe sur tout le segment.
2. On lit chaque colonne à `y = y_t + u · hauteur(x)`, où u = 0 est le haut et
   u = 1 le bas *prédit par la géométrie*, indépendamment de l'image.
3. On fait la moyenne sur tout le segment.

Le grain s'annule. Les joints de lames, à des distances variables, s'étalent.
Une vraie plinthe laisse deux pics nets, à u = 0 et à u = 1.

Les indices calculés, tous centralisés dans `ParametresPlinthe` :

| indice | mesure |
| --- | --- |
| `DUAL_EDGE` (dualEdgeSupport) | les deux pics du profil sont nets (≥ 1,25 × leur voisinage à ±0,2–0,4 hauteur) et le bas dépasse 1,5 × l'intérieur de la bande |
| `WALL_ATTACHMENT` | étiquette MUR à 1–5 px au-dessus du haut de plinthe |
| `ALIGNED_JOINT` | une ligne alignée plus bas (u ∈ [1,3 ; 3]) au moins aussi forte que le bas : lames parallèles au mur |
| `TEXTURE_DIFFERENCE` | énergie de gradient de l'intérieur de la bande face au sol dessous |
| `GRADIENT_ORIENTATION` | part de l'énergie perpendiculaire au mur, bande contre sol |
| `INTERIOR_CONSISTENCY` | homogénéité de la bande le long du mur, comparée au parquet |
| `JOINT_REPETITION`, `DUAL_EDGE_COLUMNS` | diagnostic seulement : ces versions colonne par colonne sont trop bruitées pour décider (mesuré) |

## Décision V3, par segment

* **Toute coupe**, y compris un segment que la V2 jugeait confiant, exige
  `DUAL_EDGE` ≥ 0,6 et l'absence de ligne alignée plus forte en dessous. Sans
  double bord, le segment passe en revue ; avec une ligne alignée plus forte,
  il devient ambigu.
* **Sauvetage bois / bois** : seul un segment que la V2 refusait
  *uniquement* pour `low_confidence` ou `looks_like_parquet_joint` peut être
  sauvé. Il faut alors que tous ces indices convergent :
  * géométrie ≥ 0,8 ;
  * double bord ≥ 0,6 ;
  * attache au mur ≥ 0,6 ;
  * continuité ≥ 0,7 ;
  * au moins un indice de matière (texture, orientation ou homogénéité) ≥ 0,5 ;
  * confiance de bande ≥ 0,60 ;
  * aucune ligne alignée plus forte dessous.

  Les garde-fous V2 (marge, soutien, 60 colonnes, mur, ombre) restent exigés.
* **`SKIRTING_REVIEW_RECOMMENDED`** : une bande plausible sans preuve
  suffisante, ou une coupe arrêtée par un garde-fou (risque, limite de 3 %).
  **Rien n'est appliqué** : le candidat (`SeparationPlinthe.candidat`) n'existe
  que pour la revue.

Poids de la confiance de bande :

| composante | poids |
| --- | --- |
| GEOMETRY | 0,20 |
| DUAL_EDGE | 0,20 |
| WALL_ATTACHMENT | 0,15 |
| HORIZONTAL_CONTINUITY | 0,15 |
| NEIGHBOR_SUPPORT | 0,15 |
| meilleur indice de matière | 0,15 |
| ALIGNED_JOINT | −0,30 |

### Écarté après mesure

Imposer un « creux » du gradient entre le haut et le bas *dans la recherche
globale de `r`* changeait la hauteur estimée de la pièce. Sur `salon`, cela a
rendu confiant un segment sans aucun double bord, qui rongeait 5 à 8 px de
vrai parquet sous une plinthe blanche : le bug de la V1. Ce creux a été
retiré.

La V3 garde exactement la recherche de `r` de la V2 et n'agit qu'au niveau
des segments. Limite connue : une arête mur blanc / plinthe très foncée,
épaisse, peut encore donner un petit `r` faux. L'issue est alors
`SKIRTING_IMPLAUSIBLE`, sans aucune coupe (testé).

## Résultats (4 novembre 2026, 24 scènes)

`python -m scripts.review_skirting_separation_v3 [--cache analyses.pkl]`,
sorties dans `review/skirting-separation-v3/` :
* `index.html` : la matrice ;
* `compare.html` : comparaison et décisions ;
* par scène critique, les vues 01 à 11.

| scène | V2 | V3 | masque |
| --- | --- | --- | --- |
| petit bureau | AMBIGUOUS | **REVIEW_RECOMMENDED** | inchangé ; candidat IoU 0,905 → **0,944** (V1 : 0,937) |
| chambre | CONFIDENT 1 228 px | CONFIDENT 1 228 px | identique à la V2 (double bord 1,0) |
| séjour | ALREADY_CORRECT | ALREADY_CORRECT | identique, 0 px |
| entrée cadrée | ALREADY_CORRECT | ALREADY_CORRECT | identique, 0 px |
| piece-claire | AMBIGUOUS | AMBIGUOUS | identique (ligne alignée plus forte dessous : 1,09) |
| premibel-piano | NOT_PRESENT | NOT_PRESENT | identique |
| salon | AMBIGUOUS | REVIEW_RECOMMENDED | identique ; candidat de 197 px **douteux** (près d'un chambranle), à refuser en revue |

* Les 24 masques V3 sont **identiques** aux masques V2 ; seuls deux états
  changent (vers la revue).
* Petit bureau : le segment du mur gauche est sauvé par la preuve de bande
  (pics du profil 4,8 et 1,31, rien de plus fort dessous à 0,92, mur 1,0). Mais
  la coupe retirerait 3,9 % du sol, au-delà de la limite dure de 3 %, qui n'est
  pas assouplie. Elle n'est donc **pas appliquée** et reste proposée en revue.
* Sur le rendu parquet, la plinthe en bois réapparaît au lieu d'être couverte
  de parquet.
* Marge à surveiller : le pic du bas (1,31) est proche du seuil de 1,25, et
  la confiance de bande (0,62–0,64) est proche de 0,60.

Coût V3 (médiane / max sur 24 scènes, ms, machine chargée) :
* gradient 2D de bande : 72 / 280 ;
* double bord : 1 / 2 ;
* analyse de bande : 1 / 3 ;
* texture et joints : 7 / 48 ;
* profil aligné, dans le score des segments : 49 / 91 ;
* **total : 256 / 1 402**, contre 179 / 587 pour la V2.

Aucun modèle n'est ajouté. L'étape reste dans l'analyse PHOTO : aucun
recalcul au changement de parquet.

## Tests

* `tests/test_skirting_v3.py` :
  * bois sur bois sauvé ;
  * joints alignés plus forts que le bas : pas de coupe ;
  * plinthe indiscernable du parquet : pas de coupe ;
  * masque déjà correct : identique au bit près ;
  * revue recommandée : n'applique rien, et le candidat n'ajoute jamais de
    sol ;
  * seuils V2 inchangés ;
  * mode V2 reproductible ;
  * arête épaisse : issue sûre.
* `tests/test_skirting_v2.py` : les 14 tests V2 passent avec la V3 active.
* `tools/skirting-diagnostic.check.mjs` : couche DEV « Plinthe · candidats
  (V3) », avec l'état revue en orange et les indices de bande.

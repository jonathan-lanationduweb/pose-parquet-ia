# Séparation sol / plinthe par la géométrie — V1 (désactivée par défaut)

> Remplacée par la V2 : voir `docs/skirting-separation-v2.md`. Le code V1 est
> figé dans `app/services/skirting_v1.py` pour comparaison.

## Pourquoi

Après la passe haute résolution (`docs/highres-boundary-v1.md`), l'erreur
restante sur le petit bureau est un liseré le long des murs : le segmenteur
classe la plinthe en bois comme du sol. C'est une erreur de sens, pas de
résolution.

## Principe (`app/services/skirting.py`)

Caméra sans roulis, horizon `y_h` lu dans la scène automatique. Une plinthe de
hauteur `h`, pour une caméra à hauteur `H`, vérifie à l'image :

    y_b − y_t = (y_b − y_h) · r      r = h / H   ⇒   y_b = (y_t − r·y_h) / (1 − r)

* un seul `r` par pièce (0,02 à 0,13), choisi s'il donne un pic net
  (meilleur / médiane ≥ 1,06) et n'est pas en bord de gamme ;
* par colonne, on cherche ENSEMBLE le haut `y_t` (arête « s'assombrit vers le
  bas », près du bord du masque) et le bas `y_b` prédit (gradient vertical),
  avec une moyenne géométrique des deux arêtes ;
* colonnes gardées : un MUR (classe ADE20K) au-dessus du bord (sinon bords de
  tapis, de meubles) ; un score lissé ≥ 0,8 × la médiane ; des plages d'au
  moins 20 colonnes ;
* hypothèse concurrente « le masque est DÉJÀ au bas de la plinthe » : au même
  `r`, haut prédit au-dessus du bord du masque. Si elle vaut ≥ 0,7 × la
  lecture « débord », la colonne n'est pas coupée ;
* seuls des pixels de sol sont retirés, jamais ajoutés.

Le branchement se fait dans `pipeline.py`, en passe qualité ou en passe
unique, après le bord ×2. La perspective est conservée, et la provenance est
écrite dans `sceneProvenance.skirting`. Le réglage `PPAI_SKIRTING_SEPARATION`
vaut **faux par défaut**.

## Mesures (3 novembre 2026)

* Petit bureau, contre la référence éditoriale : l'IoU passe de 0,905 à
  0,937 (masque de départ : bord ×2). L'hypothèse concurrente ne change rien
  ici, donc les vraies plinthes sont gardées.
* Entrée cadrée : la coupe tombe de 7 222 px à 2 542 px de **vrai sol** retiré.
* Revue des 24 photos de démonstration
  (`python -m scripts.review_skirting_separation`, dans
  `review/skirting-separation-v1/`) :
  * 12 photos sont coupées ;
  * les autres reçoivent `no_skirting` ou `no_boundary` ;
  * le piano (bord de tapis) n'est plus touché.

## Pourquoi c'est désactivé

Il reste de fausses coupes là où le masque s'arrêtait déjà au bon endroit :

* **plinthes blanches** (séjour : environ 5 500 px de parquet sous la
  plinthe). Le mur beige qui passe à la plinthe blanche *s'éclaircit* vers le
  bas, alors la lecture « déjà au bas » ne trouve pas son arête haute ;
* **entrée cadrée** : il reste des coins de sol coupés sous une plinthe déjà
  bien détourée ;
* `piece-claire` : `r = 0,1075`, une plinthe très haute, à vérifier.

La comparaison des couleurs entre la bande coupée et le sol voisin ne sépare
pas les bons cas des mauvais. Elle a été mesurée puis écartée.

Pistes :

* une arête haute **non signée** pour l'hypothèse « déjà au bas » ;
* une référence éditoriale sur une 2ᵉ photo, à plinthe blanche, avant
  d'activer la séparation ;
* un `r` plausible par défaut.

Tests : `tests/test_skirting.py`, sur une pièce synthétique.

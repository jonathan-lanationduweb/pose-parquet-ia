# Foreground Seed Decontamination V1

Flag : `PPAI_SEED_DECONTAMINATION_V1` (OFF par défaut). La scène porte alors
`seedDecontaminationPolicy: "v1"`. En DEV, `?seeddecon=1|0` force le mode.

Le flag n'agit que sur le passage seed → Fine (`buildFineOcclusion`, option `deconPolicy`). OneFormer,
Evidence V1, Seed Recovery, le modèle de couleur Fine, la politique Halo, l'éclairage et le placement
sont inchangés.

## Classification (bande intérieure du seed)

Chaque pixel du seed proche du contour reçoit une classe parmi KEEP_FOREGROUND, MOVE_TO_UNKNOWN et
REMOVE_TO_FLOOR.

**Bande examinée.**
- Structure fine (épaisseur locale ≤ 12 px source) : 3 px.
- Structure épaisse : min(8 px ; 0,4 × épaisseur).

**Pixels protégés** (jamais examinés) :
- l'axe médian d'une structure fine, et 1 px autour ;
- le cœur (profondeur > 3 px) ;
- les structures récupérées par Seed Recovery (provenance 3) ;
- les ponts Halo et les tapis.

**Modèle de couleur.** Celui de Fine (`solve`, modèle de sol robuste), avec :
- des échantillons objet pris dans le cœur et l'axe seulement, jamais dans l'anneau contaminé ni dans
  un pixel de continuité de sol ;
- des échantillons sol pris dans les pixels clairement extérieurs au seed.

**Preuves de sol :**
- **continuité du sol** : croissance depuis le sol extérieur, pas de couleur ≤ 6 ΔE, dérive ≤ 22 ΔE.
  Elle est réservée aux structures fines, et un vrai bord d'objet l'arrête ;
- **ombre ou joint** : même chroma que le sol, plus sombre, différent de l'objet ;
- **excès de largeur locale** : historique de demi-largeur le long de l'axe.

**Règles de classe :**
- FLOOR seulement si la preuve de sol est là, que l'affinité sol est nette (> 2,5 ×), que la largeur
  locale n'est pas cohérente, et que le pixel touche déjà le sol (épluchage de l'extérieur vers
  l'intérieur, jamais de trou) ;
- couleur ambiguë (contraste objet/sol < 10 ΔE) : jamais FLOOR ;
- en cas de doute : UNKNOWN.

**Résolution d'un pixel UNKNOWN par Fine :**
- sol clair → parquet ;
- mélange à deux couleurs → alpha démélangé et couleur décontaminée ;
- sinon → photo ;
- sur une structure fine, l'alpha reste ≥ 0,5 sauf continuité de sol nette.

## Résultat (voir le rapport)

La contamination visée sur P2 (« 372 px d'ancien sol dans le seed ») était surtout **la plinthe** :
60 % des pixels sont au-dessus de la ligne de plinthe, que la référence approximative compte comme
« sol ». La politique prudente change moins de quelques pixels par ROI, d'où le verdict
**NOT_USEFUL** pour ces scènes.

Rapport : `review/seed-decontamination-v1/REPORT.md`.

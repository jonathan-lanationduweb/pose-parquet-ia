# Foreground Seed Recovery V1

Prolongement **prudent** des structures fines déjà présentes dans le seed foreground : pieds partiels,
supports, petits morceaux reliés à un objet. Le module fournit un meilleur seed à Conservative et à
Fine Occlusion V1. Il ne touche ni au trimap, ni au modèle de bord, ni à la décontamination (Fine est gelé),
ni au placement, au masque sol, à la plinthe, à l'éclairage ou aux matériaux.

Flag : `PPAI_FOREGROUND_SEED_RECOVERY_V1` (`Settings.foreground_seed_recovery_v1`, **OFF par défaut**).
- ON : le backend écrit `seedRecoveryPolicy: "v1"` dans la scène (import et `/v1/demo-scenes`).
- `?seedrecovery=1|0` permet de forcer le comportement pour la revue.
- OFF : seed et rendus identiques au code d'avant le lot (vérification `--flag-off-check`).

## Principe

- **PARTIAL_SEED uniquement.** Une récupération part toujours d'une extrémité d'une structure du seed.
- **ZERO_SEED** (aucune partie détectée) : jamais ajouté. Il est seulement mesuré, comme benchmark séparé.
- Classique et local : aucun modèle, aucun identifiant de scène, aucune annotation. Le test `test_no_scene_ids_or_references_in_solver` le vérifie.

## Étapes (`web/scene/seed-recovery.js`)

1. **Analyse des composants** : on retient les pixels de bord du seed au niveau du sol (couverture sol à 6 px source au plus en dessous) qui ont un pixel de sol non-seed voisin.
2. **Extrémités** : ACP locale du seed dans un disque de 12 px source.
   - On retient les formes allongées (λ1/λ2 ≥ 3) dont la largeur estimée vaut √(12·λ2) ≤ 12 px source.
   - Une extrémité existe si la dalle juste devant (1 à 2 px, largeur de la structure) ne contient pas de seed, dans un sens ou dans l'autre. Un trou court entre deux morceaux est donc aussi une extrémité.
   - Une suppression des non-maxima garde une seule extrémité par bout de structure.
3. **Recherche locale** : marche le long de la tangente, 1 px à la fois.
   - Légère courbure permise (±1 px latéral), puis recentrage sur le segment « objet ».
   - Longueur maximale = min(120, max(8, 10 × largeur + 0,75 × longueur de la structure du seed)) px source.
   - Arrêts :
     - sortie du sol visible (limite contact / sol) ;
     - rencontre d'un autre seed (pontage) ;
     - 2 tranches invalides consécutives ;
     - longueur maximale atteinte.
4. **Indices par tranche** (Lab) :
   - **couleur** : l'intérieur est plus proche de la référence objet que les flancs. La référence est adaptative et lente, et sa dérive est bornée ;
   - **paire de bords** : contraste intérieur/flanc des deux côtés ;
   - **largeur** : largeur détectée stable par rapport à la largeur récente. L'affinement est toléré ;
   - **pénalité ombre** : même chroma que le sol, plus sombre, avec une référence objet d'une autre chroma ; l'élargissement progressif est aussi pénalisé ;
   - **pénalité joint** : direction de marche parallèle (moins de 10°) à l'orientation dominante de la texture du sol. Elle est mesurée par tenseur de structure **hors du couloir de recherche**.
5. **Confiance** :

   | Niveau | Conditions | Effet |
   |---|---|---|
   | HIGH | pas ≥ 3, continuité ≥ 0,85, bord ≥ 0,55, couleur ≥ 0,6, largeur ≥ 0,5, pénalités < 0,3 ; ou pontage court entièrement cohérent | ajouté au seed (255) |
   | MEDIUM | indices partiels | 127 : demi-protection sous le seuil du seed, jamais du foreground certain |
   | LOW | le reste | diagnostic uniquement |

## Revue

- `tools/seed-recovery-v1.capture.mjs` produit les variantes A/B/C/D, `--all-demo`, `--mobile` et `--flag-off-check`.
- `scripts/seed_recovery_report.py` calcule les métriques du seed et du rendu, puis alimente `review/foreground-seed-recovery-v1/index.html`.
- Références :
  - **approxGT** : références assistant du lot Fine Occlusion, précises à ±2 px ;
  - **humanGT** : fichiers `<roi>.human.png` produits avec `tools/fine-occlusion-roi.html`.

## Tests

- `tools/seed-recovery-v1.check.mjs` couvre :
  - pied partiel prolongé uniquement sur le pied ;
  - ZERO_SEED jamais créé ;
  - ombre rejetée ;
  - joint rejeté ;
  - longueur bornée ;
  - pontage d'un trou de 2 px ;
  - seed jamais réduit.
- `tests/test_seed_recovery.py` couvre le flag OFF, le marquage démo, les fixtures JS et l'absence d'identifiants de scène ou de références dans le solveur.

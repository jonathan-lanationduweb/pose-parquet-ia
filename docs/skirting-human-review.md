> Politique du 4 novembre 2026 après revue indépendante : les quatre revues
> qualifient les démos uniquement. Elles NE SUFFISENT PAS à activer V3 sur les
> imports. Flag OFF jusqu'à validation indépendante. Le contrat de revue V2,
> les empreintes strictes et les contextes démo/analyse séparés sont décrits dans
> [skirting-integration-hardening-v1.md](skirting-integration-hardening-v1.md).
> Les conditions d'activation ci-dessous sont historiques et ne constituent
> plus une autorisation d'activation globale.

# Plinthe V3 — revue humaine et décision d'activation

> V3 est GELÉE pour cette revue (`app/services/skirting.py` non modifié).
> L'automatique reste strict : limite dure de **3 %** du sol, failsafes,
> `PPAI_SKIRTING_SEPARATION=False`. La revue humaine est une DONNÉE de scène,
> traitée par un module séparé (`app/services/skirting_review.py`), jamais une
> exception dans l'algorithme.

## Deux mécanismes séparés

| | décision AUTOMATIQUE | décision REVUE PAR UN HUMAIN |
| --- | --- | --- |
| code | `skirting.py` (V3) | `skirting_review.py` + export JSON |
| s'applique à | toute photo (y compris les photos utilisateur) | une scène de démo précise, à SA résolution source |
| limite de 3 % | toujours appliquée | un humain peut accepter un candidat au-delà |
| effet sur l'autre | aucun | aucun : la politique automatique ne change jamais |

Ordre pour une scène de démo :

1. contour revu par un humain ;
2. décision automatique V3 ;
3. masque de départ.

Une décision n'est retenue que si elle porte sur la même résolution source et
la même version d'algorithme. Sinon elle est ignorée, et la raison est
enregistrée (`review_ignored:…`) : elle n'est jamais rééchelonnée.

Les **photos importées par les utilisateurs** n'ont pas de décision revue :
pour elles, seuls jouent la V3 automatique, la limite de 3 % et les failsafes.
Une photo qui produit `SKIRTING_REVIEW_RECOMMENDED` garde son masque
d'origine. À terme, cet état pourrait alimenter une correction utilisateur
légère, mais ce n'est **pas** fait dans ce lot.

## Provenances

* `skirting-v3-human-reviewed` : candidat accepté par un humain.
* `skirting-v3-human-corrected` : contour corrigé à la main, en coordonnées
  SOURCE.
* `skirting-v3-automatic-unvalidated` : coupe automatique sans revue.
* `baseline` : masque de départ (aucune coupe, ou candidat refusé).

Statuts de revue :
* `human-reviewed-positive` : coupe automatique confirmée ;
* `human-reviewed-already-correct` : masque déjà juste confirmé ;
* `human-reviewed-skirting-contour` : candidat en revue accepté ;
* `human-reviewed-rejected` ;
* `human-corrected`.

Un contour revu est un **human-reviewed product contour**, pas une vérité
terrain de segmentation (`groundTruth: false`).

## Outil : `review/skirting-separation-v3/compare.html`

Généré par
`python -m scripts.skirting_human_review --cache <analyses.pkl>`.

* **Quatre scènes, chacune avec sa question** :
  * `chambre` : la coupe de 1 228 px est-elle la plinthe ?
  * `sejour` : le masque actuel s'arrête-t-il déjà à la plinthe blanche ?
  * `petite-piece` : le candidat, refusé automatiquement par la limite de
    3 %, est-il la plinthe ? Recouvrement avec la référence éditoriale :
    courant 0,9051, candidat 0,944.
  * `salon` : le candidat de 197 px est-il la plinthe ? Rien n'est jugé
    d'avance.
* **Vues** : source, courant / V2, candidat V3, parquet courant, parquet
  candidat. Curseur et bascule pour comparer.
* **Décisions** : Accepter, Refuser, Corriger. Pour corriger, on trace des
  polygones de la zone de plinthe à retirer ; les points sont stockés en
  pixels SOURCE, pas en coordonnées CSS.
* **Relecteur** : champ libre, `human-review` par défaut. L'outil ne prétend
  pas connaître l'identité de la personne.
* **Persistance** : `localStorage`. Changer de scène ne fait pas perdre une
  décision.
* **Export JSON déterministe** (clés triées, indentation 2), avec pour chaque
  décision :
  * `sceneId`, `candidateVersion`, `decision`, `timestamp`, `reviewer` ;
  * `sourceResolution`, `algorithmVersion` ;
  * `automaticState`, `automaticRisk`, `automaticRemovedRatio` ;
  * `candidateGeometry`, `optionalCorrectionGeometry`, `notes`.

  Le même texte ressort, octet pour octet, en Python et dans le navigateur.
* **Import** : refusé si le format, la scène, la résolution ou la décision
  sont invalides.

Après la revue :

```bash
python -m scripts.skirting_human_review --cache <analyses.pkl> --decisions skirting-v3-human-review.json
```

Cette commande écrit, dans `review/skirting-separation-v3/human-review/`, la
**matrice A** (automatique seule), la **matrice B** (produit de démo avec
données revues) et les rendus parquet AVANT / APRÈS. L'option `--essai <dossier>`
sert aux décisions de test : la vraie revue n'est alors pas touchée.

Le rendu AVANT / APRÈS est le rendu de revue Python : même carré de
référence, même texture, même ombrage, même cadrage pour les deux masques.
Il compare des masques ; il ne remplace pas le moteur WebGL.

## Conditions d'activation par défaut (`PPAI_SKIRTING_SEPARATION=True`)

Toutes sont exigées :

* A. `chambre` validée positivement ou corrigée ;
* B. `sejour` confirmé comme déjà correct ;
* C. `petite-piece` acceptée, refusée ou corrigée explicitement ;
* D. `salon` acceptée, refusée ou corrigée explicitement ;
* E. aucune modification des seuils automatiques ;
* F. matrice automatique des 24 scènes inchangée ;
* G. aucune régression du moteur de rendu.

`SAFE_TO_ENABLE` veut dire « quand la V3 coupe seule, le comportement testé
est prudent ». Cela ne veut pas dire qu'elle retire toutes les plinthes : la
couverture peut rester faible.

Même activée, aucun de ces états n'applique de coupe :
`SKIRTING_AMBIGUOUS`, `SKIRTING_IMPLAUSIBLE`, `SKIRTING_REVIEW_RECOMMENDED`,
`SKIRTING_ALREADY_CORRECT`, `SKIRTING_NOT_PRESENT`. Le drapeau reste en place
pour désactiver rapidement.

## État au 4 novembre 2026

**En attente de validation humaine** : aucune décision n'a été fournie.

* La matrice automatique compte 25 lignes sur 25 identiques au rapport V3 (24
  scènes, plus `terrasse-mer`, qui n'a pas d'horizon).
* Le circuit est vérifié dans un vrai navigateur (Chrome headless, 1440 px et
  390 px en DPR 2, `tools/skirting-review.check.mjs`). Les décisions de ce test
  sont des décisions de TEST, gardées hors de la revue.
* Tests Python : `tests/test_skirting_review.py`.
* Appliquer un contour humain stocké coûte environ 4 ms, contre environ 640 ms
  pour la V3 automatique sur la même photo.

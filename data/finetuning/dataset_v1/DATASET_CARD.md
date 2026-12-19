# Jeu de données d'adaptation du reranker — `maintidoc-rerank-v1` (livrable L2.3)

| Élément | Valeur |
|---|---|
| Exemples | **1 075** (entraînement 573, validation 306, test 196) |
| Format | question, passage pertinent, passage négatif difficile (+ tous les passages pertinents) |
| Source | 32 PDF synthétiques (`data/corpus/`), 8 modèles, 2 familles d'équipements |
| Passages | 108, découpés exactement comme à l'indexation (`extract_pdf` + `build_text_nodes`) |
| Faits sources | 428 (`data/corpus/facts.jsonl`, vérité terrain) |
| Négatifs | 100 % « autre équipement » : même alarme / voyant / tâche, autre modèle, autres valeurs |
| Graines | corpus 2026, jeu de données 13 (régénération identique) |

## Répartition (par document, via le modèle)

| Ensemble | Pompes centrifuges | Compresseurs à vis |
|---|---|---|
| Entraînement | PCN-40, PCN-100 | CVS-15, CVS-55 |
| Validation | PCN-80 | CVS-37 |
| Test | PCN-65 | CVS-22 |

Les questions de test utilisent des **gabarits jamais vus** à l'entraînement (gabarits 3-4
contre 0-2) : on mesure la généralisation à de nouveaux documents ET à de nouvelles formulations.
Les négatifs des exemples d'entraînement proviennent uniquement des documents d'entraînement.

## Types de questions

| Type | Exemples | Exemple de question |
|---|---|---|
| Seuil d'alarme | 220 | À quel seuil se déclenche l'alarme A02 du PCN-40 ? |
| Cause d'alarme | 210 | Pourquoi le CVS-15 affiche-t-il l'alarme A04 ? |
| Caractéristique | 187 | Donne-moi débit nominal de la pompe centrifuge PCN-100. |
| Action d'alarme | 182 | Que faire en cas d'alarme A07 sur le CVS-55 ? |
| Intervalle | 132 | Périodicité de la tâche « vidange de l'huile » pour le CVS-15 ? |
| Voyant | 88 | Que signifie le voyant orange clignotant sur le PCN-40 ? |
| Procédure | 56 | Délai d'attente avant réarmement du PCN-100 ? |

## Vérification

Contrôles automatiques sur **chaque** exemple (champ `checks`, exemple rejeté sinon) :

- le passage positif vient du bon modèle et contient toutes les ancres du fait (code + valeur) ;
- le négatif n'est pas pertinent pour la question ;
- la question cite le modèle ; pas de doublon ;
- aucun passage de validation/test dans les exemples d'entraînement.

Rejetés : 18 faits coupés en deux par le découpage (code et valeur dans deux passages
différents) et 54 questions sans négatif possible. Relecture humaine : `python
scripts/review_dataset.py --n 60` produit un échantillon CSV à annoter.

## Limites

- Données **synthétiques** : vocabulaire et structure homogènes, plus faciles que de vrais
  manuels constructeurs. Les résultats ne se transposent pas tels quels à un corpus réel.
- Les questions sont produites par gabarits, pas par des techniciens.
- Toutes les données (modèles, valeurs, références) sont fictives.

## Régénérer

```bash
python scripts/generate_corpus.py      # corpus + jeu de données, identiques à cette version
```

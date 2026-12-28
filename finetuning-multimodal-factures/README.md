# Fine-tuning multimodal de Qwen2.5-VL-3B — extraction de factures en JSON

TP de fine-tuning multimodal : adapter `Qwen/Qwen2.5-VL-3B-Instruct` avec LoRA pour lire l'**image** d'une facture et répondre **uniquement** par un objet JSON. C'est la suite de [finetuning-lora-qwen-json](https://github.com/maryam-farhoune/finetuning-lora-qwen-json), qui faisait la même chose à partir de texte.

```json
{"numero": "FAC-2026-00001", "date": "2026-10-13", "...": "...", "total_ttc": 21860.43}
```

## Démarche

1. **Données** : 300 factures fictives générées par `generer_factures.py` (240 train / 30 validation / 30 test), 3 mises en page, effet scan léger.
2. **Ligne de base** : évaluation du modèle non entraîné sur le jeu de test.
3. **SFT + LoRA** (r=8, α=16, `q_proj` et `v_proj`) : 2 époques, perte calculée sur la réponse uniquement, encodeur visuel gelé.
4. **Comparaison** : rechargement de l'adaptateur, mêmes métriques, liste des erreurs restantes.

## Résultats

Sur les 30 factures de test, après 2 époques (Colab, GPU T4, environ 25 min d'entraînement) :

| Métrique | Base (%) | Fine-tuné (%) | Gain (points) |
|---|---:|---:|---:|
| `json_strict` | 100,00 | 100,00 | 0,00 |
| `json_valide` | 100,00 | 100,00 | 0,00 |
| `champs` | 94,30 | 100,00 | +5,70 |
| `numero` | 100,00 | 100,00 | 0,00 |
| `total_ttc` | 100,00 | 100,00 | 0,00 |
| `lignes` | 76,67 | 100,00 | +23,33 |
| `facture_exacte` | 70,00 | 100,00 | +30,00 |
| `totaux_coherents` | 100,00 | 100,00 | 0,00 |

![Comparaison avant / après](images/comparaison.png)

La validation loss passe de 0,0031 (époque 1) à 0,0021 (époque 2).

![Courbes d'entraînement](images/historique.png)

**Ce que le fine-tuning corrige.** Le modèle de base lisait déjà bien les montants. Sur ses 9 factures inexactes, 7 n'avaient pas le prix unitaire sous la clé attendue (par exemple `prix_unitaire_HT` au lieu de `prix_unitaire_ht`) ; les autres erreurs portent sur une date ou un nom de société. Le gain vient donc surtout du respect du schéma JSON.

**Limite.** Le jeu de test vient du même générateur que l'entraînement (mêmes mises en page, mêmes listes de noms et d'articles) et ne compte que 30 factures. Un score de 100 % ne garantit pas le même niveau sur de vraies factures.

## Métriques

| Métrique | Sens |
|---|---|
| `json_strict` / `json_valide` | JSON directement exploitable / lisible après nettoyage |
| `champs` | part des champs identiques (les champs en trop pénalisent) |
| `numero`, `total_ttc`, `lignes` | exactitude par élément |
| `facture_exacte` | tous les champs justes |
| `totaux_coherents` | somme des lignes = HT et HT + TVA = TTC |

Dates et nombres sont normalisés avant comparaison. Une sortie illisible compte 0.

## Lancer

```bash
pip install -r requirements.txt
jupyter notebook finetuning_multimodal_factures.ipynb
```

GPU nécessaire (Colab possible). Mettre `RAPIDE = True` pour un essai de bout en bout sur quelques factures. Les scores et graphiques sont écrits dans `resultats/`.

L'adaptateur entraîné (3,7 Mo, demi-précision) est fourni dans `adaptateur/`. Extraire une facture en ligne de commande :

```bash
python inference.py ma_facture.jpg
```

Pour utiliser un autre jeu de données, placer dans `factures/` un dossier `images/` et les fichiers `train.jsonl`, `validation.jsonl`, `test.jsonl` (une ligne = `{"image": "images/x.jpg", "label": {...}}`).

## Structure

```
├── finetuning_multimodal_factures.ipynb   # notebook complet
├── generer_factures.py                    # génération du jeu de données
├── adaptateur/                            # adaptateur LoRA entraîné
├── inference.py                           # inférence avec l'adaptateur
├── src/
│   ├── donnees.py                         # prompts, format SFT multimodal
│   ├── modele.py                          # chargement et prédiction
│   └── evaluation.py                      # parsing JSON, normalisation, métriques
├── images/                                # graphiques du README
├── requirements.txt
└── LICENSE
```

> Les données générées et les checkpoints ne sont pas versionnés. Un nouvel entraînement écrit son adaptateur dans `resultats/adaptateur` (option `--adaptateur`).

## Licence

MIT, voir [LICENSE](LICENSE).

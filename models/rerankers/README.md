# Rerankers

Chaque sous-dossier est un reranker entraîné par `scripts/train_reranker.py`, chargeable par
`sentence_transformers.CrossEncoder` et par l'application (`RERANKER_MODEL=<dossier>`).

La version est tracée par `model_card.json` : modèle de base, version et empreinte SHA-256
du jeu de données, hyperparamètres, métriques de validation, commit Git, date.
Les poids (~470 Mo) ne sont pas versionnés dans Git : ils se régénèrent à l'identique depuis
le jeu de données et la graine, ou se publient comme pièce jointe d'une *release* GitHub.

| Version | Base | Données | Statut |
|---|---|---|---|
| `maintidoc-reranker-v1` | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` | `maintidoc-rerank-v1` | à entraîner (`notebooks/etape2_reranker_colab.ipynb`) |

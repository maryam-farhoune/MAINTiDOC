# 🛠️ MaintiDoc — Assistant documentaire multimodal et agentique

Assistant pour techniciens de maintenance (projet intégrateur IA générative multimodale et
agentique, EMSI). Il répond à partir de manuels PDF (texte, tableaux, figures) **et de photos
d'équipement**, montre la **page citée surlignée**, consulte l'historique d'un équipement via
**MCP** et prépare des **tickets créés uniquement après approbation humaine**.

> Aide documentaire uniquement : le système ne pilote aucun équipement, ne garantit aucun
> diagnostic et ne remplace pas un technicien habilité.

## Avancement

| Étape | Contenu | État |
|---|---|---|
| 1 — RAG documentaire | Extraction PDF (texte, tableaux, images), BGE-M3 + CLIP → PGVector, RAG + agent LangChain, Streamlit | ✅ |
| 1 — API (L1.4) | API FastAPI : documents, questions, rendu des pages citées | ✅ |
| 2 — Multimodalité | Analyse photo (Qwen2.5-VL) + recherche CLIP image→image, clarification si photo illisible | ✅ |
| 2 — Reranking | Cross-encoder multilingue après fusion RRF (activable, initial ou adapté) | ✅ |
| 2 — Sorties structurées | Pydantic : statut, citations vérifiées, incertitudes, question de clarification | ✅ |
| 2 — Corpus | 32 manuels synthétiques, 2 familles (pompes centrifuges, compresseurs à vis) | ✅ |
| 2 — Jeu d'adaptation (L2.3) | 1 075 exemples vérifiés (question, positif, négatif difficile), répartis par document | ✅ |
| 2 — Reranker adapté (L2.4) | Entraînement listwise + fiche `model_card.json` ; notebook Colab GPU | ✅ code / ⏳ entraînement |
| 2 — Rapport (L2.5) | Sans reranker / initial / adapté : nDCG@5, MRR@10, IC 95 % | ✅ code / ⏳ chiffres |
| 3 — MCP | Serveur MCP (`get_equipment_history`, `get_open_tickets`, `create_ticket`), client stdio | ✅ |
| 3 — Approbation | Jeton HMAC lié à l'utilisateur **et** au contenu exact, expiration, idempotence, journal d'audit | ✅ |
| 3 — LangGraph | Graphe d'états avec interruption pour validation humaine ([doc](docs/workflow_langgraph.md)) | ✅ |
| 4 — Client web | Interface React (chat sourcé, photo, équipements, tickets, documents) | ✅ |
| 4 — Bot Telegram | Commandes, photo, liaison de compte signée, approbation par boutons ([guide](docs/guide_bot_telegram.md)) | ✅ |
| 4 — Évaluation | ~150 scénarios, latence, qualité des citations | ⏳ |

## Interface web

![Réponse sourcée avec la page citée surlignée](docs/captures/assistant.jpg)

![Approbation d'un ticket par appui maintenu](docs/captures/approbation.jpg)

| Vue | Ce qu'elle fait |
|---|---|
| **Assistant** | Question ou photo (glisser-déposer, coller, bouton 📷). Mode *Agent* (choix d'outils) ou *RAG direct*. Chaque citation `S1 p. 8` ouvre la page du PDF avec l'élément cité surligné. |
| **Preuves** (panneau droit) | Page rendue, figure extraite, tableau retenu, sources citées / non citées, démarche de l'agent, versions (modèle, prompt). |
| **Équipements** | Voyants d'état, historique des interventions, tickets ouverts, nouveau ticket → carte d'approbation → **appui maintenu** pour créer (un clic accidentel ne crée rien). Toute modification annule l'approbation. |
| **Documents** | Import PDF avec indexation, comptage passages / tableaux / figures, retrait (responsable). |

Profils de démonstration (en-tête `X-User-Id`) : `tech.amine` (technicien), `resp.salma`
(responsable), `stagiaire` (lecture seule). Données de maintenance **fictives**.

## Architecture

```mermaid
flowchart LR
  subgraph Client
    WEB[Interface React] -->|X-User-Id| API
    ST[Streamlit étape 1]
  end
  subgraph API[FastAPI]
    ASK["/api/ask"] --> AG[Agent LangChain]
    ASK --> RAG[RAG direct]
    AN["/api/analyze"] --> VLM[Qwen2.5-VL : observations]
    TK["/api/tickets"] --> SVC[Service maintenance]
  end
  AG & RAG & VLM --> R[Retriever : BGE-M3 + CLIP → RRF → reranker]
  R --> PG[(PGVector)]
  AG & RAG --> LLM[Qwen 2.5 / Ollama]
  SVC --> DB[(SQLite démo)]
  MCP[Serveur MCP stdio] --> SVC
```

```
maintidoc/
├── api/main.py              # API FastAPI (+ sert frontend/dist)
├── schemas.py               # sorties structurées Pydantic
├── ingestion/               # extraction PDF, CLIP, descriptions VLM, localisation sur la page
├── indexing/                # PGVector, pipeline d'indexation
├── rag/                     # retriever hybride, reranker, pipeline RAG
├── agent/                   # agent LangChain + outils
├── vision/photo_analyzer.py # analyse de photo d'équipement
├── finetuning/              # corpus synthétique, jeu d'adaptation, entraînement, évaluation
├── maintenance/             # service de démo, serveur et client MCP
├── workflow/                # graphe LangGraph (approbation humaine)
└── bot/                     # bot Telegram + liaison des comptes
frontend/                    # React + Vite + TypeScript
prompts/                     # answer_v1, agent_v1, visual_analysis_v1 (versionnés)
tests/                       # pytest (faux modèles, PGVector réel si disponible)
```

## Installation

**Prérequis** : Python 3.10+, Node 20+, Docker, [Ollama](https://ollama.com).

```bash
python -m venv .venv && source .venv/bin/activate   # Windows : .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                 # changer APPROVAL_SECRET

docker compose up -d postgres
ollama pull qwen2.5:7b && ollama pull qwen2.5vl:3b
python scripts/ingest.py data/pdfs/attention_is_all_you_need.pdf
```

### Lancer

```bash
# API (http://localhost:8000/docs)
uvicorn maintidoc.api.main:app --reload --port 8000

# Interface web en développement (http://localhost:5173, /api relayé vers :8000)
cd frontend && npm install && npm run dev

# Ou interface construite, servie directement par l'API sur http://localhost:8000
cd frontend && npm run build

# Tout en conteneurs (Ollama sur la machine hôte)
docker compose --profile app up -d --build

# Serveur MCP seul (stdio), pour un client MCP externe
python -m maintidoc.maintenance.mcp_server

# Interface Streamlit de l'étape 1
streamlit run app.py
```

Machine modeste : `LLM_MODEL=qwen2.5:3b`, ou `EMBED_BACKEND=ollama` + `EMBED_MODEL=nomic-embed-text`
+ `EMBED_DIM=768` (vider alors la table `data_text_chunks`). Reranker : `USE_RERANKER=true`.

## Étape 2 — Fine-tuning du reranker

Le composant adapté est un **petit reranker multilingue** (`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`,
118 M paramètres) ; le VLM reste inchangé.

```bash
python scripts/generate_corpus.py      # 32 PDF synthétiques + jeu de 1 075 exemples (déterministe)
python scripts/train_reranker.py       # -> models/rerankers/maintidoc-reranker-v1/ (+ model_card.json)
python scripts/evaluate_reranking.py   # -> reports/etape2_reranking.md / .json
python scripts/review_dataset.py       # échantillon CSV pour une relecture humaine
```

Sans GPU : `notebooks/etape2_reranker_colab.ipynb` exécute entraînement et évaluation sur Colab (~15 min).

| Choix | Pourquoi |
|---|---|
| Corpus synthétique | Le sujet autorise des documents synthétiques ; les valeurs connues servent de vérité terrain |
| Négatifs « autre équipement » | Même alarme, même voyant, autre modèle et autres valeurs : l'erreur la plus dangereuse sur le terrain |
| Répartition par document | Les manuels de test (PCN-65, CVS-22) ne sont jamais vus à l'entraînement |
| Gabarits de test distincts | On mesure la généralisation à de nouvelles formulations, pas la mémorisation |
| Perte listwise | Le positif doit sortir premier parmi [positif, négatif difficile, 2 aléatoires] |
| IC bootstrap + test apparié | Avec ~200 requêtes, un écart de 0,02 peut être du bruit ; le rapport le dit |

Détails : [`data/finetuning/dataset_v1/DATASET_CARD.md`](data/finetuning/dataset_v1/DATASET_CARD.md).
Indexer le corpus dans l'application : `python scripts/ingest.py data/corpus/*.pdf`.

## API

| Méthode | Route | Rôle |
|---|---|---|
| GET | `/api/health` | État PostgreSQL, Ollama, modèles |
| GET/POST/DELETE | `/api/documents` | Lister, indexer un PDF, retirer (responsable) |
| GET | `/api/documents/{doc}/pages/{p}?highlight={élément}` | Page en PNG, élément cité surligné |
| POST | `/api/ask` | Question → `StructuredAnswer` (mode `agent` ou `rag`) |
| POST | `/api/analyze` | Photo + question → `StructuredAnswer` avec observations |
| GET | `/api/equipment`, `/{id}/history`, `/{id}/tickets` | Données de maintenance |
| POST | `/api/tickets/draft` | Brouillon + jeton d'approbation |
| POST | `/api/tickets` | Création (409 si le contenu diffère de l'approbation) |
| POST | `/api/workflow`, `/api/workflow/{id}/resume` | Workflow LangGraph (s'arrête avant la création) |
| POST | `/api/messaging/link-code` | Code de liaison du bot Telegram |
| GET | `/api/audit` | Journal (métadonnées uniquement, responsable) |

## Tests

```bash
pytest -q
```
Couvre : extraction et localisation des éléments, PGVector (ignoré si PostgreSQL absent),
RRF et reranker, corpus et jeu d'adaptation (répartition, absence de fuite), métriques,
chaîne entraînement → sauvegarde → évaluation avec un mini-modèle hors ligne, sorties structurées, analyse photo et clarification, approbation des tickets
(contenu modifié, autre utilisateur, jeton expiré, doublon), serveur MCP en stdio, API.

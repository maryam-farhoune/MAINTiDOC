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
| 2 — Reranking | Cross-encoder `bge-reranker-v2-m3` après fusion RRF (activable) | ✅ |
| 2 — Sorties structurées | Pydantic : statut, citations vérifiées, incertitudes, question de clarification | ✅ |
| 2 — Fine-tuning | Jeu de 800–1 500 exemples, reranker adapté, nDCG@5 / MRR@10 | ⏳ |
| 3 — MCP | Serveur MCP (`get_equipment_history`, `get_open_tickets`, `create_ticket`), client stdio | ✅ |
| 3 — Approbation | Jeton HMAC lié à l'utilisateur **et** au contenu exact, expiration, idempotence, journal d'audit | ✅ |
| 3 — LangGraph | Graphe d'états avec interruption pour validation humaine | ⏳ |
| 4 — Client web | Interface React (chat sourcé, photo, équipements, tickets, documents) | ✅ |
| 4 — Bot / déploiement | Telegram/Discord, tests de sécurité, ~150 scénarios d'évaluation | ⏳ (Docker Compose prêt) |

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
└── maintenance/             # service de démo, serveur et client MCP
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
| GET | `/api/audit` | Journal (métadonnées uniquement, responsable) |

## Tests

```bash
pytest -q
```
Couvre : extraction et localisation des éléments, PGVector (ignoré si PostgreSQL absent),
RRF et reranker, sorties structurées, analyse photo et clarification, approbation des tickets
(contenu modifié, autre utilisateur, jeton expiré, doublon), serveur MCP en stdio, API.

# 🛠️ MaintiDoc — Étape 1 : RAG multimodal agentique

Assistant documentaire pour techniciens de maintenance (projet intégrateur IA générative
multimodale et agentique — EMSI). Cette étape couvre la **partie I : RAG multimodal agentique** :
question-réponse sourcée sur des PDF contenant **texte, tableaux et images**.

> Le système est une aide documentaire : il ne pilote aucun équipement, ne garantit aucun
> diagnostic et ne remplace pas un technicien habilité.

## Fonctionnalités

| # | Exigence | Implémentation |
|---|----------|----------------|
| 1 | Document multimodal | `data/pdfs/attention_is_all_you_need.pdf` (11 p., 3 tableaux, 3 figures) |
| 2 | Extraction + indexation | LlamaIndex `PyMuPDFReader` + `SentenceSplitter`, tableaux PyMuPDF → Markdown, embeddings **BGE-M3**, stockage **PGVector** |
| 3 | Images | **CLIP** (`clip-vit-base-patch32`) → table vectorielle dédiée ; descriptions par **Qwen2.5-VL** (Ollama) indexées comme du texte |
| 4 | RAG | Recherche hybride texte + CLIP, fusion **RRF**, génération **Qwen 2.5** (Ollama), citations `[Sx]` vérifiées |
| 5 | Interface | **Streamlit** : chargement PDF, indexation, chat, sources (page, type, image) |
| 6 | Agentique | **LangChain** `create_agent` + 4 outils : `search_documents`, `search_tables`, `search_figures`, `read_page` |

## Architecture

```mermaid
flowchart LR
  subgraph Indexation
    PDF[PDF] --> LI[LlamaIndex / PyMuPDF]
    LI -->|texte| SPLIT[SentenceSplitter]
    LI -->|tableaux| MD[Markdown]
    LI -->|images| IMG[PNG]
    IMG --> CLIP[CLIP image encoder]
    IMG --> VLM[Qwen2.5-VL : description]
    SPLIT & MD & VLM --> BGE[BGE-M3]
    BGE --> T[(PGVector<br/>data_text_chunks)]
    CLIP --> I[(PGVector<br/>data_image_clip)]
  end
  subgraph Requête
    UI[Streamlit] --> AG[Agent LangChain]
    AG -->|outils| R[Retriever multimodal + RRF]
    R --> T & I
    AG --> LLM[Qwen 2.5 via Ollama]
    LLM --> UI
  end
```

## Structure

```
maintidoc/
├── app.py                     # interface Streamlit
├── maintidoc/
│   ├── config.py              # paramètres (.env)
│   ├── models.py              # fabriques embeddings / LLM
│   ├── ingestion/
│   │   ├── pdf_extractor.py   # texte, tableaux, images + métadonnées
│   │   └── image_processing.py# CLIP + descriptions VLM
│   ├── indexing/
│   │   ├── store.py           # tables PGVector
│   │   └── indexer.py         # pipeline d'indexation
│   ├── rag/
│   │   ├── retriever.py       # recherche texte / CLIP / hybride (RRF)
│   │   └── pipeline.py        # RAG simple + vérification des citations
│   └── agent/
│       ├── tools.py           # outils LangChain
│       └── agent.py           # agent create_agent
├── prompts/                   # prompts versionnés (answer_v1, agent_v1)
├── scripts/                   # ingest.py, ask.py, init_db.sql
├── tests/                     # pytest (faux modèles, PGVector réel)
├── docs/NOTE_TECHNIQUE.md
└── docker-compose.yml         # PostgreSQL + pgvector (+ Ollama optionnel)
```

## Installation

**Prérequis** : Python 3.10+, Docker, [Ollama](https://ollama.com).

```bash
git clone <url-du-depot> && cd maintidoc
python -m venv .venv && source .venv/bin/activate   # Windows : .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env

# 1. Base vectorielle
docker compose up -d postgres

# 2. Modèles Ollama
ollama pull qwen2.5:7b        # LLM (supporte l'appel d'outils)
ollama pull qwen2.5vl:3b      # VLM pour décrire les figures (optionnel)
```

BGE-M3 et CLIP sont téléchargés automatiquement depuis Hugging Face au premier lancement.
Machine modeste : `LLM_MODEL=qwen2.5:3b`, ou `EMBED_BACKEND=ollama` + `EMBED_MODEL=nomic-embed-text`
+ `EMBED_DIM=768` (changer la dimension impose de vider la table `data_text_chunks`).

## Utilisation

```bash
# Interface web
streamlit run app.py

# Ou en ligne de commande
python scripts/ingest.py data/pdfs/attention_is_all_you_need.pdf
python scripts/ask.py "Quel score BLEU obtient le Transformer big en anglais-allemand ?"
python scripts/ask.py "Décris l'architecture du modèle" --simple
```

## Tests

```bash
pytest -q
```
Les tests remplacent BGE-M3, CLIP et le LLM par des faux modèles et vérifient l'extraction,
l'écriture/lecture PGVector, la ré-indexation idempotente, la fusion RRF, la vérification des
citations et la boucle d'outils de l'agent. Les tests PGVector sont ignorés si PostgreSQL n'est pas lancé.

## Feuille de route

- [x] **Étape 1** — RAG multimodal agentique (ce dépôt)
- [ ] Étape 2 — VLM sur photos d'équipement, reranker fine-tuné (nDCG@5, MRR@10)
- [ ] Étape 3 — Workflow LangGraph + serveur MCP (historique, tickets avec approbation humaine)
- [ ] Étape 4 — Bot Telegram/Discord, FastAPI, sécurité, Docker Compose complet

# 🛠️ MaintiDoc — Assistant documentaire de maintenance

Projet intégrateur IA générative multimodale et agentique (EMSI). MaintiDoc répond aux questions
d'un technicien à partir des manuels, en **citant ses sources**, comprend une **photo d'équipement**,
consulte l'**historique** et prépare des **tickets qu'un responsable approuve**.

> Le système est une aide documentaire : il ne pilote aucun équipement, ne garantit aucun
> diagnostic et ne remplace pas un technicien habilité. Le manuel `manuel_maintenance_fictif.pdf`
> et l'historique de démonstration sont fictifs.

## Les 4 étapes

| Étape | Contenu | Où |
|---|---|---|
| 1. RAG multimodal agentique | PDF (texte, tableaux, images), BGE-M3 + CLIP, PGVector, agent LangChain, citations `[Sx]` vérifiées | `maintidoc/ingestion`, `indexing`, `rag`, `agent` |
| 2. Photos et reranker | Qwen2.5-VL lit la photo en JSON validé ; reranker cross-encoder fine-tuné avec LoRA, mesuré en nDCG@5 et MRR@10 | `maintidoc/vision`, `rag/reranker.py`, `evaluation`, `notebooks` |
| 3. Workflow et MCP | LangGraph avec pause réelle avant approbation, état conservé dans PostgreSQL ; serveur MCP qui propose mais n'approuve jamais | `maintidoc/workflow`, `maintenance`, `mcp_server` |
| 4. Accès et déploiement | API FastAPI, bot Telegram, interface Streamlit, rôles, limites de débit, Docker Compose | `maintidoc/api`, `bot`, `security.py`, `app.py` |

## Architecture

```mermaid
flowchart LR
  WEB[Streamlit] --> WF
  TG[Bot Telegram] --> API[API FastAPI<br/>clés, rôles, limites]
  API --> WF{{Workflow LangGraph}}
  WF -->|documentation| AG[Agent LangChain]
  WF -->|historique| DB[(PostgreSQL)]
  WF -->|ticket| P[Proposition] --> H[/Approbation humaine/] --> DB
  API -->|photo| VLM[Qwen2.5-VL] --> R
  WEB -->|photo| VLM
  AG --> R[BGE-M3 + CLIP + RRF<br/>puis reranker LoRA] --> V[(PGVector)]
  MCP[Clients MCP] --> S[Serveur MCP] -->|lecture, proposition| DB
  S --> R
```

## Interface web

Interface React (Vite, TypeScript) : connexion par clé d'API, assistant avec la **page citée du manuel
surlignée** à côté de la réponse, analyse de photo, historique en frise, file d'approbation des tickets
pour les responsables (**appui maintenu** pour approuver : un clic accidentel n'ouvre rien), documents.

```bash
cd frontend && npm install
npm run dev      # http://localhost:5173 (l'API doit tourner sur :8000)
npm run build    # puis http://localhost:8000/app, servie par l'API
```

![Réponse avec la page citée surlignée](docs/captures/assistant.jpg)
![File d'approbation d'un responsable](docs/captures/tickets.jpg)

## Résultats du reranker

256 questions de test, équipements jamais vus à l'entraînement, 20 candidats par question (Colab T4) :

| Version 1 | nDCG@5 | MRR@10 |
|---|---:|---:|
| BGE-M3 seul | **0,821** | **0,793** |
| + reranker de base | 0,782 | 0,742 |
| + reranker fine-tuné (v1) | 0,783 | 0,740 |

**Lecture honnête :** la version 1 n'améliore pas la recherche. Elle atteignait 100 % en validation parce que
la validation reprenait les formulations d'entraînement : le modèle avait mémorisé les gabarits.
La version 2 corrige le protocole (9 formulations par rubrique au lieu de 3, formulations propres à la
validation, nouveau jeu de test). **Son entraînement reste à lancer** ; en attendant, mettre
`RERANKER_ENABLED=false` dans `.env`.

## Installation

**Prérequis** : Python 3.10+, Docker, [Ollama](https://ollama.com).

```bash
git clone <url-du-depot> && cd maintidoc
python -m venv .venv && source .venv/bin/activate   # Windows : .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env

# 1. Base vectorielle
docker compose up -d postgres

# 2. Données de démonstration (fictives)
python scripts/seed_demo.py

# 3. Modèles Ollama
ollama pull qwen2.5:7b        # LLM (supporte l'appel d'outils)
ollama pull qwen2.5vl:3b      # VLM : photos d'équipement et description des figures
```

BGE-M3 et CLIP sont téléchargés automatiquement depuis Hugging Face au premier lancement.
Machine modeste : `LLM_MODEL=qwen2.5:3b`, ou `EMBED_BACKEND=ollama` + `EMBED_MODEL=nomic-embed-text`
+ `EMBED_DIM=768` (changer la dimension impose de vider la table `data_text_chunks`).

## Utilisation

```bash
python scripts/ingest.py data/pdfs/manuel_maintenance_fictif.pdf   # indexer un manuel
streamlit run app.py                                               # interface : http://localhost:8501
python scripts/ask.py "Quelle graisse pour la pompe PC-920 ?"      # ligne de commande
```

### Comptes et rôles

```bash
python scripts/create_key.py amina responsable     # affiche la clé une fois + la ligne à mettre dans API_KEYS (.env)
```

Un **technicien** pose des questions, envoie des photos et propose des tickets. Un **responsable** peut en plus
approuver ou rejeter les tickets, ajouter des manuels et lire le journal.

### API

```bash
uvicorn maintidoc.api.main:app --port 8000         # documentation interactive : http://localhost:8000/docs
curl -H "X-API-Key: $CLE" -H "Content-Type: application/json" \
     -d '{"question": "Historique de PC-920"}' http://localhost:8000/questions
```

### Bot Telegram

1. Créer un bot avec @BotFather et mettre le jeton dans `TELEGRAM_TOKEN`.
2. Lancer l'API puis `python -m maintidoc.bot.telegram_bot`.
3. Écrire au bot : il donne ton identifiant. L'ajouter dans `TELEGRAM_UTILISATEURS=identifiant=clé`, puis relancer le bot.

### Serveur MCP

```json
{"mcpServers": {"maintidoc": {"command": "python", "args": ["-m", "maintidoc.mcp_server.server"], "cwd": "/chemin/vers/le/depot"}}}
```

Outils : `rechercher_documentation`, `lister_equipements`, `historique_equipement`, `proposer_ticket`, `consulter_ticket`.

### Tout en Docker

```bash
cp .env.example .env          # changer PG_PASSWORD et renseigner API_KEYS
docker compose up -d --build                        # base, Ollama, API, interface
docker compose --profile bot up -d --build          # avec le bot Telegram
docker compose exec api python scripts/seed_demo.py
```

Le premier démarrage télécharge plusieurs Go de modèles. Sans GPU, `LLM_MODEL=qwen2.5:3b` est plus rapide.

## Reranker : refaire l'entraînement

`python scripts/generate_corpus.py` régénère le jeu de données ; `notebooks/etape2_reranker_vlm.ipynb`
entraîne et évalue sur Colab (GPU T4). L'adaptateur va dans `models/reranker-lora` ; sans lui, le modèle de base est utilisé.

## Tests

```bash
pytest -q        # 34 tests ; ceux qui utilisent la base sont ignorés si PostgreSQL n'est pas lancé
```

Les modèles lourds sont remplacés par des faux ; PostgreSQL/PGVector, LangGraph, le serveur MCP (lancé en
sous-processus), l'API et l'interface sont réels.

## Autre projet du dépôt

[`finetuning-multimodal-factures`](finetuning-multimodal-factures) : fine-tuning LoRA de Qwen2.5-VL-3B pour
extraire une facture en JSON (70 % → 100 % de factures exactes sur 30 factures de test synthétiques).

# Workflow LangGraph de MaintiDoc (livrable L3.1)

Code : `maintidoc/workflow/graph.py` · tests : `tests/test_workflow.py` · API : `/api/workflow`.

## Graphe (généré depuis le code : `GET /api/workflow/graph`)

```mermaid
graph TD;
	__start__([<p>__start__</p>]):::first
	router(router)
	identify(identify)
	consult(consult)
	documentation(documentation)
	draft_ticket(draft_ticket)
	create_ticket(create_ticket)
	approval(approval)
	__end__([<p>__end__</p>]):::last
	__start__ --> router;
	approval -.-> __end__;
	approval -.-> create_ticket;
	approval -.-> draft_ticket;
	consult -.-> __end__;
	consult -.-> documentation;
	documentation -.-> __end__;
	documentation -.-> draft_ticket;
	draft_ticket -.-> __end__;
	draft_ticket -.-> approval;
	identify -.-> __end__;
	identify -.-> consult;
	router -.-> documentation;
	router -.-> identify;
	create_ticket --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc

```

## Nœuds

| Nœud | Rôle | Sortie |
|---|---|---|
| `router` | Classe la demande par règles : question, historique ou ticket | `intent`, repère détecté |
| `identify` | Exige un repère d'équipement (P-101…) ; sinon clarification | modèle documenté (P-101 → PCN-65) |
| `consult` | Historique + tickets ouverts via le service de maintenance (direct ou **client MCP**) | `history`, `open_tickets` |
| `documentation` | Réponse sourcée du RAG (citations, incertitudes) | `answer` |
| `draft_ticket` | Rédige titre, description (historique, extrait documentaire, références), priorité ; obtient un jeton d'approbation signé | `draft` |
| `approval` | `interrupt()` : arrêt du graphe, état sauvegardé, attente de la décision humaine | approuver / modifier / annuler |
| `create_ticket` | Contrôle de doublon puis création avec le jeton | `ticket`, `duplicate` |

## États de sortie

| `status` | Signification | Suite |
|---|---|---|
| `done` | Réponse, historique ou ticket créé | — |
| `awaiting_approval` | Brouillon prêt, rien n'est créé | `POST /api/workflow/{thread_id}/resume` |
| `needs_clarification` | Repère manquant ou inconnu | reformuler |
| `cancelled` | Brouillon annulé par l'utilisateur | — |
| `error` | Droit refusé (ex. profil lecteur) ou jeton invalide | — |

## Garde-fous

| Risque | Contrôle |
|---|---|
| Le LLM décide seul d'une action | Routage par règles ; le LLM ne fait que rédiger la réponse documentaire |
| Ticket créé sans validation | Seul `approval` mène à `create_ticket`, et uniquement sur décision `approve` |
| Contenu modifié après validation | Toute modification repasse par `draft_ticket` → nouveau jeton (HMAC sur le contenu exact) |
| Reprise d'un fil par un autre utilisateur | L'API vérifie que le fil appartient à l'appelant (404 sinon) |
| Boucle de modifications | `MAX_REVISIONS = 3`, puis annulation ; `recursion_limit = 25` |
| Doublons | Titre identique déjà ouvert → ticket existant renvoyé ; clé d'idempotence côté service |
| Droits | Vérifiés par le service à chaque appel (le lecteur ne peut pas rédiger) |

## Exemple

```bash
curl -s -X POST localhost:8000/api/workflow -H "X-User-Id: tech.amine" \
     -H "Content-Type: application/json" \
     -d '{"message": "Créer un ticket pour la P-101 : vibrations côté accouplement"}'
# -> {"status": "awaiting_approval", "thread_id": "…", "draft": {...}}

curl -s -X POST localhost:8000/api/workflow/<thread_id>/resume -H "X-User-Id: tech.amine" \
     -H "Content-Type: application/json" -d '{"decision": "approve"}'
# -> {"status": "done", "ticket": {"id": 3, ...}, "duplicate": false}
```

Limites : le checkpointer est en mémoire (`MemorySaver`) : un fil en attente est perdu au
redémarrage de l'API. En production, remplacer par `SqliteSaver` / `PostgresSaver`.

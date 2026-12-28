"""Serveur MCP de MaintiDoc (transport stdio).

Lancer :  python -m maintidoc.mcp_server.server

Un client MCP (Claude Desktop, un IDE, un agent) peut lire la documentation et l'historique et
PROPOSER un ticket. Volontairement, aucun outil ne permet d'approuver : la décision reste
humaine, dans l'interface, l'API ou le bot.
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Annotated, Literal

from mcp.server import MCPServer
from pydantic import Field

from ..maintenance.repository import get_repository

DEMANDEUR = f"mcp:{os.getenv('MCP_UTILISATEUR', 'client')}"[:80]
Code = Annotated[str, Field(description="Code de l'équipement, ex. PC-920", max_length=20)]

mcp = MCPServer("maintidoc", instructions=(
    "Documentation et historique de maintenance. Les tickets proposés restent en attente jusqu'à "
    "l'approbation d'un responsable humain : ne dis jamais qu'un ticket est ouvert avant de l'avoir vérifié."))


@lru_cache(maxsize=1)
def _retriever():
    from ..rag.retriever import MultimodalRetriever

    return MultimodalRetriever()


def _ticket(t: dict) -> dict:
    return {k: (t[k].isoformat() if hasattr(t[k], "isoformat") else t[k])
            for k in ("id", "equipement", "titre", "description", "priorite", "statut", "demandeur", "cree_le", "decide_par", "commentaire")}


@mcp.tool()
def rechercher_documentation(question: Annotated[str, Field(min_length=3, max_length=500)],
                             limite: Annotated[int, Field(ge=1, le=10)] = 5) -> list[dict]:
    """Cherche les passages utiles dans les manuels indexés (document, page, extrait)."""
    return [{"document": h.doc_name, "page": h.page, "type": h.element_type, "extrait": h.content[:1200]}
            for h in _retriever().search(question, k=limite)]


@mcp.tool()
def lister_equipements() -> list[dict]:
    """Liste les équipements connus (code, nom, localisation)."""
    return get_repository().equipements()


@mcp.tool()
def historique_equipement(code: Code, limite: Annotated[int, Field(ge=1, le=50)] = 10) -> list[dict]:
    """Dernières interventions réalisées sur un équipement, de la plus récente à la plus ancienne."""
    return [{**l, "date": l["date"].isoformat()} for l in get_repository().historique(code, limite)]


@mcp.tool()
def proposer_ticket(code: Code, titre: Annotated[str, Field(min_length=3, max_length=200)],
                    description: Annotated[str, Field(min_length=3, max_length=4000)],
                    priorite: Literal["basse", "normale", "haute", "critique"] = "normale") -> dict:
    """Propose un ticket d'intervention. Il reste « en_attente » tant qu'un responsable ne l'a pas approuvé."""
    return _ticket(get_repository().proposer_ticket(code, titre, description, priorite, DEMANDEUR, "mcp"))


@mcp.tool()
def consulter_ticket(ticket_id: Annotated[int, Field(ge=1)]) -> dict:
    """Statut actuel d'un ticket : en_attente, ouvert ou rejete."""
    return _ticket(get_repository().ticket(ticket_id))


if __name__ == "__main__":
    mcp.run()

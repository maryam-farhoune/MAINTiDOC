"""Serveur MCP de démonstration simulant le service de maintenance (étape 3).

Outils exposés (conformes à la feuille de route) :
  - get_equipment_history(equipment_id)
  - get_open_tickets(equipment_id)
  - create_ticket(equipment_id, title, description, approval_token)

L'identité de l'appelant est fixée CÔTÉ SERVEUR (variable MCP_USER), jamais par le
modèle : le LLM ne peut pas s'attribuer d'autres droits. Les autorisations et le jeton
d'approbation sont vérifiés à chaque appel par `MaintenanceService`.

Lancer :  python -m maintidoc.maintenance.mcp_server            (transport stdio)
"""
from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from ..config import settings
from .service import ApprovalError, AuthorizationError, MaintenanceService, NotFoundError

mcp = FastMCP("maintidoc-maintenance")
_service: MaintenanceService | None = None


def service() -> MaintenanceService:
    global _service
    if _service is None:
        _service = MaintenanceService()
    return _service


def _safe(fn, *args, **kwargs) -> str:
    """Les erreurs métier sont renvoyées comme données (JSON), pas comme exceptions."""
    try:
        return json.dumps(fn(*args, **kwargs), ensure_ascii=False, default=str)
    except (AuthorizationError, ApprovalError, NotFoundError, ValueError) as exc:
        return json.dumps({"error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False)


@mcp.tool()
def get_equipment_history(equipment_id: str) -> str:
    """Historique des interventions de maintenance d'un équipement (ex. « P-101»)."""
    return _safe(service().get_equipment_history, settings.mcp_user, equipment_id)


@mcp.tool()
def get_open_tickets(equipment_id: str) -> str:
    """Tickets de maintenance encore ouverts pour un équipement."""
    return _safe(service().get_open_tickets, settings.mcp_user, equipment_id)


@mcp.tool()
def create_ticket(equipment_id: str, title: str, description: str, approval_token: str,
                  priority: str = "normale") -> str:
    """Crée un ticket UNIQUEMENT avec un jeton d'approbation humaine valide pour ce contenu
    exact. Sans jeton valide, la création est refusée."""
    return _safe(service().create_ticket, settings.mcp_user, equipment_id, title, description,
                 approval_token, priority)


if __name__ == "__main__":
    mcp.run()

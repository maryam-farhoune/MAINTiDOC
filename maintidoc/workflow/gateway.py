"""Accès au service de maintenance depuis le workflow (étape 3).

Deux implémentations interchangeables :
  - `ServiceGateway` : appel direct (tests, API locale) ;
  - `MCPGateway`     : passe par le serveur MCP en stdio (client MCP intégré, L3.3).
Dans les deux cas l'identité et les droits sont vérifiés côté service.
"""
from __future__ import annotations

import asyncio
from typing import Protocol

from ..maintenance.service import MaintenanceService, draft_to_dict


class MaintenanceGateway(Protocol):
    def history(self, user_id: str, equipment_id: str) -> dict: ...
    def open_tickets(self, user_id: str, equipment_id: str) -> list[dict]: ...
    def draft(self, user_id: str, equipment_id: str, title: str, description: str,
              priority: str) -> dict: ...
    def create(self, user_id: str, draft: dict) -> dict: ...


class ServiceGateway:
    def __init__(self, service: MaintenanceService | None = None):
        self.service = service or MaintenanceService()

    def history(self, user_id, equipment_id):
        return self.service.get_equipment_history(user_id, equipment_id)

    def open_tickets(self, user_id, equipment_id):
        return self.service.get_open_tickets(user_id, equipment_id)

    def draft(self, user_id, equipment_id, title, description, priority):
        return draft_to_dict(self.service.draft_ticket(user_id, equipment_id, title, description,
                                                       priority))

    def create(self, user_id, draft):
        return self.service.create_ticket(user_id, draft["equipment_id"], draft["title"],
                                          draft["description"], draft["approval_token"],
                                          draft["priority"])


class MCPGateway(ServiceGateway):
    """Lecture et création via le serveur MCP (stdio). Le brouillon et son jeton sont
    produits par le service (étape d'approbation, hors MCP) ; le serveur MCP revérifie
    le jeton à la création. L'utilisateur MCP est fixé côté serveur (MCP_USER)."""

    def __init__(self, service: MaintenanceService | None = None, env: dict[str, str] | None = None):
        super().__init__(service)
        self.env = env

    def _call(self, name: str, args: dict):
        from ..maintenance.mcp_client import call_tools

        _, (result,) = asyncio.run(call_tools([(name, args)], self.env))
        if isinstance(result, dict) and "error" in result:
            from ..maintenance.service import ApprovalError, AuthorizationError, NotFoundError
            exc = {"ApprovalError": ApprovalError, "AuthorizationError": AuthorizationError,
                   "NotFoundError": NotFoundError}.get(result["error"], ValueError)
            raise exc(result["message"])
        return result

    def history(self, user_id, equipment_id):
        return self._call("get_equipment_history", {"equipment_id": equipment_id})

    def open_tickets(self, user_id, equipment_id):
        return self._call("get_open_tickets", {"equipment_id": equipment_id})

    def create(self, user_id, draft):
        return self._call("create_ticket", {k: draft[k] for k in
                                            ("equipment_id", "title", "description",
                                             "approval_token", "priority")})

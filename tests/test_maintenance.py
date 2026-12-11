import asyncio

import pytest

from maintidoc.maintenance.service import (ApprovalError, AuthorizationError, MaintenanceService,
                                           NotFoundError)


@pytest.fixture
def svc(tmp_path):
    return MaintenanceService(tmp_path / "m.db", secret="test")


def test_history_and_open_tickets(svc):
    h = svc.get_equipment_history("tech.amine", "P-102")
    assert h["equipment"]["family"] == "pompe" and h["interventions"]
    assert svc.get_open_tickets("stagiaire", "C-202")[0]["priority"] == "haute"
    with pytest.raises(NotFoundError):
        svc.get_equipment_history("tech.amine", "X-999")
    with pytest.raises(AuthorizationError):
        svc.get_equipment_history("inconnu", "P-101")


def test_ticket_requires_exact_approval_and_is_idempotent(svc):
    d = svc.draft_ticket("tech.amine", "P-101", "Contrôler les vibrations", "4,1 mm/s au palier")
    # contenu modifié après approbation -> refus
    with pytest.raises(ApprovalError):
        svc.create_ticket("tech.amine", "P-101", "Contrôler les vibrations", "autre texte",
                          d.approval_token)
    # autre utilisateur avec le jeton d'un autre -> refus
    with pytest.raises(ApprovalError):
        svc.create_ticket("resp.salma", "P-101", d.title, d.description, d.approval_token)
    with pytest.raises(ApprovalError):
        svc.create_ticket("tech.amine", "P-101", d.title, d.description, "")
    first = svc.create_ticket("tech.amine", "P-101", d.title, d.description, d.approval_token)
    again = svc.create_ticket("tech.amine", "P-101", d.title, d.description, d.approval_token)
    assert not first["duplicate"] and again["duplicate"]
    assert first["ticket"]["id"] == again["ticket"]["id"]
    assert [t["title"] for t in svc.get_open_tickets("tech.amine", "P-101")] == [d.title]
    outcomes = [a["outcome"] for a in svc.audit_log()]
    assert "doublon" in outcomes and "jeton invalide" in outcomes


def test_reader_and_expiry(svc, tmp_path):
    with pytest.raises(AuthorizationError):
        svc.draft_ticket("stagiaire", "P-101", "t", "d")
    expired = MaintenanceService(tmp_path / "e.db", secret="test", approval_ttl=-1)
    d = expired.draft_ticket("tech.amine", "C-201", "t", "d")
    with pytest.raises(ApprovalError, match="expirée"):
        expired.create_ticket("tech.amine", "C-201", "t", "d", d.approval_token)


def test_mcp_server_over_stdio(tmp_path):
    from maintidoc.maintenance.mcp_client import call_tools

    db = str(tmp_path / "mcp.db")
    svc = MaintenanceService(db, secret="s3cret")
    d = svc.draft_ticket("tech.amine", "C-201", "Vidange", "Prévoir la vidange")
    env = {"MAINTENANCE_DB": db, "APPROVAL_SECRET": "s3cret", "MCP_USER": "tech.amine"}
    tools, (hist, refused, created) = asyncio.run(call_tools([
        ("get_equipment_history", {"equipment_id": "C-201"}),
        ("create_ticket", {"equipment_id": "C-201", "title": "Vidange", "description": "modifié",
                           "approval_token": d.approval_token}),
        ("create_ticket", {"equipment_id": "C-201", "title": "Vidange",
                           "description": "Prévoir la vidange", "approval_token": d.approval_token}),
    ], env))
    assert set(tools) == {"get_equipment_history", "get_open_tickets", "create_ticket"}
    assert hist["equipment"]["id"] == "C-201"
    assert refused["error"] == "ApprovalError"
    assert created["ticket"]["title"] == "Vidange" and not created["duplicate"]

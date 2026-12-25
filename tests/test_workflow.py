import pytest

from maintidoc.maintenance.service import MaintenanceService
from maintidoc.workflow.gateway import ServiceGateway
from maintidoc.workflow.graph import MaintenanceWorkflow, classify, find_equipment


def fake_answer(question):
    return {"status": "answered", "answer": "Contrôler l'alignement [S1].", "uncertainties": [],
            "citations": [{"index": 1, "doc_name": "PCN-65_alarmes.pdf", "page": 1,
                           "document_id": "x", "element_id": "e", "element_type": "text"}],
            "sources": [], "question_seen": question}


@pytest.fixture
def wf(tmp_path):
    svc = MaintenanceService(tmp_path / "wf.db", secret="t")
    return MaintenanceWorkflow(gateway=ServiceGateway(svc), answer_fn=fake_answer), svc


def test_routing_rules():
    assert classify("Que signifie l'alarme A01 ?") == "question"
    assert classify("Historique de la P-101") == "history"
    assert classify("Créer un ticket pour la P-101 : vibrations") == "ticket"
    assert find_equipment("pompe p 101 qui vibre") == "P-101"
    assert find_equipment("rien") is None


def test_question_goes_to_documentation_only(wf):
    w, _ = wf
    out = w.start("tech.amine", "Que signifie l'alarme A01 sur la P-101 ?")
    assert out["status"] == "done" and out["answer"]["status"] == "answered"
    assert out["steps"] == ["router", "documentation"]
    assert "PCN-65" not in out["answer"]["question_seen"]  # pas d'identification pour une question


def test_history_consults_maintenance(wf):
    w, _ = wf
    out = w.start("stagiaire", "Historique de la C-202")
    assert out["status"] == "done" and out["history"]["equipment"]["id"] == "C-202"
    assert out["open_tickets"][0]["priority"] == "haute"
    assert "documentation" not in out["steps"]


def test_missing_or_unknown_equipment_asks_clarification(wf):
    w, _ = wf
    assert w.start("tech.amine", "Créer un ticket : ça vibre")["status"] == "needs_clarification"
    assert w.start("tech.amine", "Historique de la P-999")["status"] == "needs_clarification"


def test_ticket_interrupts_then_creates_only_after_approval(wf):
    w, svc = wf
    out = w.start("tech.amine", "Créer un ticket pour la P-101 : vibrations élevées côté accouplement")
    assert out["status"] == "awaiting_approval"
    d = out["draft"]
    assert d["title"].startswith("P-101 :") and "PCN-65_alarmes.pdf" in d["description"]
    assert svc.get_open_tickets("tech.amine", "P-101") == []        # rien créé avant approbation

    done = w.resume(out["thread_id"], {"decision": "approve"})
    assert done["status"] == "done" and not done["duplicate"]
    assert [t["title"] for t in svc.get_open_tickets("tech.amine", "P-101")] == [d["title"]]
    with pytest.raises(ValueError):
        w.resume(out["thread_id"], "approve")                          # plus rien en attente


def test_edit_redrafts_with_new_token_then_cancel(wf):
    w, svc = wf
    out = w.start("tech.amine", "Ouvrir un ticket sur C-201, fuite d'huile")
    first = out["draft"]
    edited = w.resume(out["thread_id"], {"decision": "edit", "title": "C-201 : fuite au carter",
                                         "priority": "haute"})
    assert edited["status"] == "awaiting_approval"
    assert edited["draft"]["title"] == "C-201 : fuite au carter"
    assert edited["draft"]["approval_token"] != first["approval_token"]
    cancelled = w.resume(out["thread_id"], {"decision": "cancel"})
    assert cancelled["status"] == "cancelled"
    assert svc.get_open_tickets("tech.amine", "C-201") == []


def test_reader_cannot_draft_and_duplicates_are_detected(wf):
    w, _ = wf
    assert w.start("stagiaire", "Créer un ticket pour la P-102 : fuite")["status"] == "error"
    msg = "Créer un ticket pour la P-102 : contrôle presse-étoupe"
    a = w.start("tech.amine", msg)
    assert w.resume(a["thread_id"], "approve")["duplicate"] is False
    b = w.start("tech.amine", msg)
    assert w.resume(b["thread_id"], "approve")["duplicate"] is True


def test_graph_diagram():
    w = MaintenanceWorkflow(gateway=ServiceGateway(MaintenanceService(":memory:", secret="t")),
                            answer_fn=fake_answer)
    m = w.mermaid()
    assert "approval" in m and "create_ticket" in m


def test_workflow_through_mcp_client(tmp_path):
    """Lectures et création passent par le serveur MCP (stdio), approbation comprise."""
    from maintidoc.workflow.gateway import MCPGateway

    db = str(tmp_path / "mcp.db")
    svc = MaintenanceService(db, secret="s3cret")
    env = {"MAINTENANCE_DB": db, "APPROVAL_SECRET": "s3cret", "MCP_USER": "tech.amine"}
    w = MaintenanceWorkflow(gateway=MCPGateway(svc, env), answer_fn=fake_answer)
    out = w.start("tech.amine", "Créer un ticket pour la C-201 : contrôler la courroie")
    assert out["history"]["equipment"]["id"] == "C-201"
    done = w.resume(out["thread_id"], "approve")
    assert done["status"] == "done" and done["ticket"]["equipment_id"] == "C-201"

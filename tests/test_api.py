import pytest
from fastapi.testclient import TestClient

from maintidoc.api import main
from maintidoc.maintenance.service import MaintenanceService
from maintidoc.rag.pipeline import RAGAnswer
from maintidoc.rag.retriever import Hit

TECH = {"X-User-Id": "tech.amine"}
READER = {"X-User-Id": "stagiaire"}


class FakeRAG:
    def answer(self, question, doc_id=None, rerank=None):
        h = Hit(content="Table 2 : BLEU 28.4", score=0.9, page=8, element_type="table",
                element_id="table_p8_1", doc_name="attention.pdf", doc_id="abc", retrievers=["text"])
        return RAGAnswer(answer="Le score est 28.4 [S1].", sources=[h], cited=[1],
                         prompt_version="answer_v1")


class FakeEngines:
    rag = FakeRAG()
    agent = None
    photo = None


@pytest.fixture
def client(tmp_path):
    main.app.dependency_overrides[main.get_engines] = lambda: FakeEngines()
    svc = MaintenanceService(tmp_path / "api.db", secret="t")
    main.app.dependency_overrides[main.get_maintenance] = lambda: svc
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_identity_required(client):
    assert client.get("/api/equipment").status_code == 401
    assert client.get("/api/equipment", headers={"X-User-Id": "pirate"}).status_code == 401
    assert len(client.get("/api/users").json()) == 3


def test_ask_returns_structured_answer(client):
    r = client.post("/api/ask", headers=TECH, json={"question": "BLEU ?", "mode": "rag"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "answered" and body["citations"][0]["page"] == 8
    assert body["sources"][0]["cited"] and body["latency_ms"] is not None


def test_ticket_flow_with_human_approval(client):
    content = {"equipment_id": "P-101", "title": "Contrôle vibrations",
               "description": "Vibrations 4,1 mm/s", "priority": "haute"}
    assert client.post("/api/tickets/draft", headers=READER, json=content).status_code == 403
    draft = client.post("/api/tickets/draft", headers=TECH, json=content).json()
    tampered = {**content, "description": "autre", "approval_token": draft["approval_token"]}
    assert client.post("/api/tickets", headers=TECH, json=tampered).status_code == 409
    ok = client.post("/api/tickets", headers=TECH,
                     json={**content, "approval_token": draft["approval_token"]})
    assert ok.status_code == 200 and not ok.json()["duplicate"]
    dup = client.post("/api/tickets", headers=TECH,
                      json={**content, "approval_token": draft["approval_token"]})
    assert dup.json()["duplicate"]
    tickets = client.get("/api/equipment/P-101/tickets", headers=TECH).json()
    assert tickets[0]["title"] == "Contrôle vibrations"
    assert client.get("/api/equipment/Z-9/history", headers=TECH).status_code == 404
    assert client.get("/api/audit", headers=TECH).status_code == 403


def test_upload_validation(client):
    r = client.post("/api/documents", headers=TECH, files={"file": ("x.pdf", b"not a pdf")})
    assert r.status_code == 422
    r = client.post("/api/documents", headers=READER, files={"file": ("x.pdf", b"%PDF-1.4")})
    assert r.status_code == 403
    r = client.post("/api/analyze", headers=TECH, files={"photo": ("p.gif", b"GIF", "image/gif")})
    assert r.status_code == 422


def test_workflow_endpoints_require_owner_and_approval(client, tmp_path):
    from maintidoc.workflow.gateway import ServiceGateway
    from maintidoc.workflow.graph import MaintenanceWorkflow

    svc = main.app.dependency_overrides[main.get_maintenance]()
    wf = MaintenanceWorkflow(gateway=ServiceGateway(svc),
                             answer_fn=lambda q: {"status": "not_found", "answer": "", "citations": []})
    main.app.dependency_overrides[main.get_workflow] = lambda: wf
    r = client.post("/api/workflow", headers=TECH, json={"message": "Créer un ticket pour la C-201 : bruit"})
    body = r.json()
    assert body["status"] == "awaiting_approval" and body["draft"]["equipment_id"] == "C-201"
    tid = body["thread_id"]
    other = {"X-User-Id": "resp.salma"}
    assert client.post(f"/api/workflow/{tid}/resume", headers=other, json={"decision": "approve"}).status_code == 404
    ok = client.post(f"/api/workflow/{tid}/resume", headers=TECH, json={"decision": "approve"}).json()
    assert ok["status"] == "done" and ok["ticket"]["equipment_id"] == "C-201"
    assert "mermaid" in client.get("/api/workflow/graph").json()

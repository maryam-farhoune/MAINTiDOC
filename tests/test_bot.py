import pytest
from fastapi.testclient import TestClient

from maintidoc.api import main
from maintidoc.bot.linking import AccountRegistry, make_link_code, verify_link_code
from maintidoc.bot.service import ApiClient, BotService
from maintidoc.maintenance.service import MaintenanceService
from maintidoc.rag.pipeline import RAGAnswer
from maintidoc.rag.retriever import Hit
from maintidoc.workflow.gateway import ServiceGateway
from maintidoc.workflow.graph import MaintenanceWorkflow


class FakeAgent:
    def run(self, question, history=None, doc_id=None):
        h = Hit(content="A01 seuil 85 °C", score=1, page=1, element_type="text", element_id="e",
                doc_name="PCN-65_alarmes.pdf", doc_id="d", retrievers=["text"])
        return RAGAnswer("Le seuil est 85 °C [S1].", [h], [1], "agent_v1")


class FakeEngines:
    agent = FakeAgent()
    rag = FakeAgent()
    photo = None


@pytest.fixture
def bot(tmp_path):
    svc = MaintenanceService(tmp_path / "b.db", secret="t")
    wf = MaintenanceWorkflow(gateway=ServiceGateway(svc),
                             answer_fn=lambda q: {"status": "not_found", "answer": "", "citations": []})
    main.app.dependency_overrides.update({main.get_engines: lambda: FakeEngines(),
                                          main.get_maintenance: lambda: svc,
                                          main.get_workflow: lambda: wf})
    b = BotService(ApiClient(http=TestClient(main.app)), AccountRegistry(tmp_path / "acc.json"))
    yield b, svc
    main.app.dependency_overrides.clear()


def test_link_codes():
    code = make_link_code("tech.amine")
    assert verify_link_code(code) == "tech.amine"
    assert verify_link_code(code.replace("tech.amine", "resp.salma")) is None    # signature
    assert verify_link_code(make_link_code("tech.amine", now=0)) is None         # expiré
    assert verify_link_code("n'importe quoi") is None


def test_unlinked_account_is_blocked(bot):
    b, _ = bot
    assert "pas lié" in b.handle(1, "/ask seuil A01 ?").text
    assert "invalide" in b.handle(1, "/start faux.123.code").text
    assert "pas lié" in b.handle(1, "/history P-101").text


def test_ask_history_and_ticket_flow(bot):
    b, svc = bot
    assert "tech.amine" in b.handle(7, f"/start {make_link_code('tech.amine')}").text
    ans = b.handle(7, "/ask Seuil de l'alarme A01 de la PCN-65 ?").text
    assert "85 °C" in ans and "PCN-65_alarmes.pdf, p. 1" in ans
    assert "2026-11-02" in b.handle(7, "/history P-101").text
    assert "Aucun ticket" in b.handle(7, "/tickets P-101").text

    draft = b.handle(7, "/create_ticket P-101 vibrations côté accouplement")
    assert "Brouillon" in draft.text and [d for _, d in draft.buttons] == ["approve", "cancel"]
    assert svc.get_open_tickets("tech.amine", "P-101") == []
    assert "créé" in b.handle(7, "/approve").text
    assert len(svc.get_open_tickets("tech.amine", "P-101")) == 1
    assert "Aucune action" in b.handle(7, "/approve").text           # pas de double approbation

    b.handle(7, "/create_ticket C-201 bruit anormal")
    assert "annulé" in b.decide(7, "cancel").text
    assert svc.get_open_tickets("tech.amine", "C-201") == []


def test_reader_cannot_create_and_rate_limit(bot):
    b, _ = bot
    b.handle(9, f"/start {make_link_code('stagiaire')}")
    assert "refusée" in b.handle(9, "/create_ticket P-101 fuite").text
    b.rate_limit = 2
    b.handle(9, "/tickets P-101")
    b.handle(9, "/tickets P-101")
    assert "Trop de demandes" in b.handle(9, "/tickets P-101").text


def test_telegram_application_builds():
    from maintidoc.bot.telegram_bot import build_application
    app = build_application("123:ABC", BotService(ApiClient(), AccountRegistry("/tmp/x.json")))
    assert len(app.handlers[0]) == 4

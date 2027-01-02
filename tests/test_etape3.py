"""Étape 3 : workflow LangGraph, tickets avec approbation humaine et serveur MCP."""
import asyncio
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from types import SimpleNamespace

import pytest
from conftest import pg_available

from maintidoc.maintenance.repository import DroitInsuffisant, ErreurMetier, Utilisateur
from maintidoc.rag.pipeline import RAGAnswer
from maintidoc.rag.retriever import Hit
from maintidoc.workflow.graph import (Brouillon, MaintenanceWorkflow, Orientation, orienter_par_regles,
                                      trouver_code)

needs_pg = pytest.mark.skipif(not pg_available(), reason="PostgreSQL indisponible")
TECH, CHEF = Utilisateur("tech", "technicien"), Utilisateur("chef", "responsable")


@pytest.fixture
def repo():
    """Base isolée : un schéma PostgreSQL temporaire, supprimé après le test."""
    import uuid

    from sqlalchemy import create_engine, text

    from maintidoc.config import settings
    from maintidoc.maintenance.repository import MaintenanceRepository

    nom = "t_" + uuid.uuid4().hex[:8]
    admin = create_engine(settings.sqlalchemy_url)
    with admin.begin() as c:
        c.execute(text(f"CREATE SCHEMA {nom}"))
    r = MaintenanceRepository(create_engine(settings.sqlalchemy_url, connect_args={"options": f"-csearch_path={nom}"}))
    r.schema = nom
    r.ajouter_equipement("pc-920", "Pompe", "Atelier A")
    r.ajouter_intervention("PC-920", date(2026, 1, 5), "correctif", "Garniture remplacée", "T1", 2)
    r.ajouter_intervention("PC-920", date(2026, 5, 5), "préventif", "Graissage", "T2", 1)
    yield r
    r.engine.dispose()
    with admin.begin() as c:
        c.execute(text(f"DROP SCHEMA {nom} CASCADE"))


class FauxAgent:
    class retriever:
        @staticmethod
        def search(q, k=None, use_images=True, doc_id=None):
            return [Hit("Remplacer la garniture", 1.0, 3, "text", "e1", "manuel.pdf", "d1")]

    def run(self, question, history=None, doc_id=None):
        return RAGAnswer("10 g [S1]", sources=self.retriever.search(question), cited=[1], prompt_version="x")


class FauxLLM:
    """Réponses structurées imposées ; lève une erreur si aucune n'est prévue."""
    def __init__(self, **rep):
        self.rep = rep

    def with_structured_output(self, schema):
        def invoke(_):
            return self.rep[schema.__name__]
        return SimpleNamespace(invoke=invoke)


def wf(repo, **rep):
    return MaintenanceWorkflow(FauxAgent(), repo, FauxLLM(**rep))


B = Brouillon(titre="Fuite garniture", description="Fuite le long de l'arbre, à vérifier", priorite="haute")


def test_regles():
    assert trouver_code("la pompe pc 920 fuit") == "PC-920" and trouver_code("rien ici") is None
    assert orienter_par_regles("Crée un ticket pour PC-920") == "ticket"
    assert orienter_par_regles("Quelles sont les dernières interventions sur PC-920 ?") == "historique"
    assert orienter_par_regles("Quel couple de serrage pour PC-920 ?") is None


@needs_pg
def test_documentation_et_historique(repo):
    r = wf(repo, Orientation=Orientation(intention="documentation")).demander("Quelle graisse pour PC-920 ?", TECH)
    assert r["intention"] == "documentation" and r["rag"]["sources"][0]["page"] == 3 and r["rag"]["citees"] == [1]
    r = wf(repo).demander("historique de PC-920", TECH)
    assert [l["date"] for l in r["lignes"]] == ["2026-05-05", "2026-01-05"]
    # LLM en panne -> documentation ; code absent ou inconnu -> aucune écriture
    assert wf(repo).demander("Quelle graisse ?", TECH)["intention"] == "documentation"
    assert "Précise" in wf(repo).demander("crée un ticket", TECH)["reponse"]
    assert "inconnu" in wf(repo).demander("crée un ticket pour ZZ-999", TECH)["reponse"]
    assert repo.tickets() == []


@needs_pg
def test_ticket_attend_un_humain(repo):
    w = wf(repo, Brouillon=B)
    r = w.demander("Crée un ticket pour PC-920 : elle fuit", TECH)
    t = repo.ticket(r["ticket_id"])
    assert t["statut"] == "en_attente" and t["priorite"] == "haute" and "manuel.pdf" in t["sources"][0]
    with pytest.raises(DroitInsuffisant):
        w.decider(t["id"], True, TECH)
    assert repo.ticket(t["id"])["statut"] == "en_attente"
    assert w.decider(t["id"], True, CHEF, "ok")["statut"] == "ouvert"
    with pytest.raises(ErreurMetier, match="déjà traité"):
        w.decider(t["id"], False, CHEF)
    assert repo.ticket(t["id"])["decide_par"] == "chef"
    assert [j["action"] for j in repo.journal()] == ["ticket_ouvert", "ticket_propose"]


@needs_pg
def test_rejet_et_brouillon_de_secours(repo):
    w = wf(repo)                                     # LLM en panne : la demande est reprise telle quelle
    i = w.demander("Ouvre un ticket pour PC-920, elle fuit", TECH)["ticket_id"]
    assert "elle fuit" in repo.ticket(i)["description"]
    assert w.decider(i, False, CHEF, "doublon")["statut"] == "rejete"


@needs_pg
def test_decisions_simultanees(repo):
    i = repo.proposer_ticket("PC-920", "t", "d", "basse", "x", "mcp")["id"]

    def f(ok):
        try:
            return repo.decider(i, ok, CHEF)["statut"]
        except ErreurMetier:
            return None
    with ThreadPoolExecutor(8) as ex:
        res = [x for x in ex.map(f, [True, False] * 4) if x]
    assert len(res) == 1


@needs_pg
def test_reprise_apres_redemarrage(repo):
    from langgraph.checkpoint.postgres import PostgresSaver

    from maintidoc.config import settings
    url = f"postgresql://{settings.pg_user}:{settings.pg_password}@{settings.pg_host}:{settings.pg_port}/{settings.pg_database}?options=-csearch_path%3D{repo.schema}"
    with PostgresSaver.from_conn_string(url) as s:
        s.setup()
        i = MaintenanceWorkflow(FauxAgent(), repo, FauxLLM(Brouillon=B), s).demander("Crée un ticket PC-920", TECH)["ticket_id"]
    with PostgresSaver.from_conn_string(url) as s:   # nouveau processus simulé
        w = MaintenanceWorkflow(FauxAgent(), repo, FauxLLM(), s)
        fil = {"configurable": {"thread_id": repo.ticket(i)["fil"]}}
        assert w.graph.get_state(fil).next == ("approbation",)
        assert w.decider(i, True, CHEF)["statut"] == "ouvert"
        assert w.graph.get_state(fil).next == ()


@needs_pg
def test_validation(repo):
    for kw in ({"priorite": "urgent"}, {"titre": " "}, {"code": "ZZ-999"}):
        base = {"code": "PC-920", "titre": "t", "description": "d", "priorite": "basse", "demandeur": "x", "origine": "web"}
        with pytest.raises(ErreurMetier):
            repo.proposer_ticket(**{**base, **kw})


@needs_pg
def test_serveur_mcp_reel(repo):
    """Lance le vrai serveur en stdio et l'interroge avec un client MCP."""
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters, stdio_client

    env = {**os.environ, "PGOPTIONS": f"-csearch_path={repo.schema}", "MCP_UTILISATEUR": "test"}
    params = StdioServerParameters(command=sys.executable, args=["-m", "maintidoc.mcp_server.server"], env=env,
                                   cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    async def scenario():
        async with Client(stdio_client(params)) as c:
            outils = {t.name for t in (await c.list_tools()).tools}
            h = await c.call_tool("historique_equipement", {"code": "PC-920"})
            t = await c.call_tool("proposer_ticket", {"code": "PC-920", "titre": "Fuite", "description": "Fuite visible"})
            ko = await c.call_tool("historique_equipement", {"code": "ZZ-999"})
            return outils, h, t, ko
    outils, h, t, ko = asyncio.run(scenario())
    assert outils == {"rechercher_documentation", "lister_equipements", "historique_equipement", "proposer_ticket", "consulter_ticket"}
    assert "Graissage" in str(h.content)
    ticket = json.loads(t.content[0].text)
    assert ticket["statut"] == "en_attente" and ticket["demandeur"] == "mcp:test"
    assert ko.is_error


def test_repli_rag_si_agent_sans_source():
    """Si l'agent ne cite rien (petit LLM sans appel d'outil), on repasse par le RAG classique."""
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from maintidoc.agent.agent import MaintiDocAgent
    from maintidoc.rag.retriever import Hit

    class R:
        def search(self, q, k=None, doc_id=None, use_images=True):
            return [Hit(content="E52 : débit insuffisant", score=1.0, page=3, element_type="text", element_id="t1", doc_name="manuel.pdf", doc_id="d1")]

    class LLM(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kw):
            return self

    llm = LLM(responses=[AIMessage("Je ne trouve pas cette information dans les documents indexés."),
                         AIMessage("E52 signifie débit insuffisant [S1].")])
    r = MaintiDocAgent(retriever=R(), llm=llm).run("Que signifie E52 ?")
    assert r.cited == [1] and r.sources[0].page == 3
    assert r.trace[-1]["tool"] == "repli_rag_classique"

"""Interface Streamlit : connexion, onglets et décision sur un ticket (sans navigateur)."""
import pytest
from conftest import pg_available
from streamlit.testing.v1 import AppTest
from test_etape3 import B, TECH, repo, wf  # noqa: F401

from maintidoc.security import creer_cle

pytestmark = pytest.mark.skipif(not pg_available(), reason="PostgreSQL indisponible")


@pytest.fixture
def app(repo, monkeypatch):  # noqa: F811
    from maintidoc import config
    from maintidoc.maintenance import repository
    from maintidoc.workflow import graph

    cles = {r: creer_cle(r, r) for r in ("technicien", "responsable")}
    object.__setattr__(config.settings, "api_keys", ",".join(e for _, e in cles.values()))
    w = wf(repo, Brouillon=B)
    monkeypatch.setattr(repository, "get_repository", lambda: repo)
    monkeypatch.setattr(graph, "get_workflow", lambda: w)
    w.demander("Crée un ticket pour PC-920", TECH)
    yield lambda role: ouvrir(cles[role][0] if role else "md_faux")
    object.__setattr__(config.settings, "api_keys", "")


def ouvrir(cle):
    at = AppTest.from_file("../app.py", default_timeout=60).run()
    assert not at.exception and not at.tabs           # rien avant la connexion
    at.text_input[0].input(cle)
    return at.button[0].click().run()


def test_mauvaise_cle(app):
    at = app(None)
    assert at.error[0].value == "Clé invalide" and not at.tabs


def test_technicien_ne_peut_pas_approuver(app):
    at = app("technicien")
    assert not at.exception and [t.label for t in at.tabs] == ["Assistant", "Photo", "Historique", "Tickets"]
    assert not [b for b in at.button if b.label == "Approuver"]


def test_responsable_approuve(app, repo):  # noqa: F811
    at = app("responsable")
    next(b for b in at.button if b.label == "Approuver").click().run()
    assert not at.exception and "approuvé" in at.success[0].value
    assert repo.tickets()[0]["statut"] == "ouvert"


def test_chat(app):
    at = app("technicien")
    at.chat_input[0].set_value("historique de PC-920").run()
    assert not at.exception and any("Graissage" in m.value for m in at.markdown)

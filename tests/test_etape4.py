"""Étape 4 : sécurité, API et bot Telegram."""
import asyncio
import io
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from conftest import pg_available
from fastapi.testclient import TestClient
from PIL import Image
from test_etape3 import B, repo, wf  # noqa: F401

from maintidoc.api import main as api
from maintidoc.bot.telegram_bot import Bot, ClientAPI, lire_utilisateurs, mettre_en_forme
from maintidoc.security import LimiteurDebit, creer_cle, identifier, lire_cles

needs_pg = pytest.mark.skipif(not pg_available(), reason="PostgreSQL indisponible")
TECH, E1 = creer_cle("tech", "technicien")
CHEF, E2 = creer_cle("chef", "responsable")


def h(cle):
    return {"X-API-Key": cle}


@pytest.fixture
def client(repo, monkeypatch):  # noqa: F811
    monkeypatch.setattr(api, "identifier", lambda c: identifier(c, f"{E1},{E2}"))
    monkeypatch.setattr(api, "limiteur", LimiteurDebit(1000))
    monkeypatch.setattr(api, "limiteur_echecs", LimiteurDebit(1000))
    monkeypatch.setattr(api, "get_repository", lambda: repo)
    w = wf(repo, Brouillon=B)
    monkeypatch.setattr(api, "workflow", lambda: w)
    return TestClient(api.app)


def test_cles():
    assert identifier(TECH, f"{E1},{E2}").role == "technicien"
    assert identifier("md_faux", E1) is None and identifier("", E1) is None and identifier(TECH, "") is None
    assert TECH not in E1
    for mauvais in ("abc", "a:admin:" + "0" * 64, "a:technicien:123"):
        with pytest.raises(ValueError):
            lire_cles(mauvais)
    with pytest.raises(ValueError):
        creer_cle("a:b", "technicien")


def test_limiteur():
    lim = LimiteurDebit(2, 0.2)
    assert [bool(lim.attente("a")) for _ in range(3)] == [False, False, True] and not lim.attente("b")
    import time
    time.sleep(0.25)
    assert not lim.attente("a")


@needs_pg
def test_acces(client):
    assert client.get("/sante").status_code == 200
    protegees = [("GET", p) for p in ("/moi", "/equipements", "/equipements/PC-920/historique", "/tickets", "/journal", "/documents")]
    protegees += [("POST", p) for p in ("/questions", "/photos", "/documents", "/tickets/1/decision")]
    for m, p in protegees:
        assert client.request(m, p, content=b"" if m == "POST" else None).status_code == 401, p
        assert client.request(m, p, headers=h("faux"), content=b"" if m == "POST" else None).status_code == 401, p
    assert client.get("/journal", headers=h(TECH)).status_code == 403
    r = client.get("/moi", headers=h(CHEF))
    assert r.json() == {"nom": "chef", "role": "responsable"} and r.headers["X-Content-Type-Options"] == "nosniff"


@needs_pg
def test_parcours_ticket(client):
    r = client.post("/questions", headers=h(TECH), json={"question": "Crée un ticket pour PC-920 : fuite"}).json()
    url = f"/tickets/{r['ticket_id']}/decision"
    assert client.post(url, headers=h(TECH), json={"approuve": True}).status_code == 403
    assert client.get("/tickets", headers=h(TECH)).json()[0]["statut"] == "en_attente"
    assert client.post(url, headers=h(CHEF), json={"approuve": True}).json()["statut"] == "ouvert"
    assert client.post(url, headers=h(CHEF), json={"approuve": False}).status_code == 409
    client.post("/questions", headers=h(CHEF), json={"question": "Crée un ticket pour PC-920 : bruit"})
    assert len(client.get("/tickets", headers=h(TECH)).json()) == 1     # le technicien ne voit que les siens
    assert len(client.get("/tickets", headers=h(CHEF)).json()) == 2
    assert client.get("/equipements/ZZ-999/historique", headers=h(TECH)).status_code == 409


@needs_pg
def test_entrees_refusees(client, monkeypatch):
    p = lambda **k: client.post("/questions", headers=h(TECH), json=k).status_code
    assert p(question="a") == 422 and p(question="x" * 2001) == 422 and p(question="valide ?", doc_id="'; DROP") == 422
    assert client.post("/documents", headers=h(TECH), files={"fichier": ("a.pdf", b"%PDF-1")}).status_code == 403
    assert client.post("/documents", headers=h(CHEF), files={"fichier": ("a.pdf", b"MZ")}).status_code == 422
    monkeypatch.setattr(api, "PHOTO_MAX", 10)
    assert client.post("/photos", headers=h(TECH), files={"photo": ("a.jpg", b"0" * 11)}).status_code == 413
    assert client.post("/questions", headers=h(TECH) | {"Content-Length": "999999999"}, content=b"{}").status_code == 413
    monkeypatch.setattr(api, "limiteur", LimiteurDebit(1))
    assert client.get("/moi", headers=h(TECH)).status_code == 200
    r = client.get("/moi", headers=h(TECH))
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0


@needs_pg
def test_nom_de_fichier_et_panne(client, monkeypatch):
    import maintidoc.indexing.indexer as ix
    vus = []
    monkeypatch.setattr(ix, "ingest_pdf", lambda p: vus.append(p.name) or {"doc_id": "x"})
    assert client.post("/documents", headers=h(CHEF), files={"fichier": ("../../etc/pas swd", b"%PDF-1")}).status_code == 201
    assert vus == ["pas_swd.pdf"]

    def panne(*a, **k):
        raise RuntimeError("mot de passe secret")
    monkeypatch.setattr(api, "workflow", lambda: SimpleNamespace(demander=panne))
    r = client.post("/questions", headers=h(TECH), json={"question": "Quelle graisse ?"})
    assert r.status_code == 503 and "secret" not in r.text


@needs_pg
def test_photo_api(client, monkeypatch):
    from test_etape2 import ANALYSE

    from maintidoc.rag.pipeline import PhotoAnswer
    from maintidoc.rag.retriever import Hit
    from maintidoc.vision.photo import AnalysePhoto, preparer_image

    class A:
        def answer(self, contenu, question):
            preparer_image(contenu)
            return PhotoAnswer("ok [S1]", [Hit("t", 1, 2, "image", "e", "m.pdf", "d", "/chemin/interne.png")], [1], analyse=AnalysePhoto(**ANALYSE))
    monkeypatch.setattr(api, "assistant_photo", A)
    b = io.BytesIO()
    Image.new("RGB", (50, 50)).save(b, "JPEG")
    r = client.post("/photos", headers=h(TECH), files={"photo": ("a.jpg", b.getvalue())}, data={"question": "?"})
    assert r.json()["analyse"]["equipement"] == "pompe centrifuge" and "/chemin/interne" not in r.text
    assert client.post("/photos", headers=h(TECH), files={"photo": ("a.jpg", b"pas une image")}).status_code == 422


# --- bot ---
def maj(user_id=1, **k):
    m = SimpleNamespace(reply_text=AsyncMock(), text=k.get("text"), caption=None, photo=k.get("photo"))
    return SimpleNamespace(effective_user=SimpleNamespace(id=user_id), effective_message=m,
                           effective_chat=SimpleNamespace(send_action=AsyncMock()), callback_query=k.get("cb"))


def test_bot_refuse_les_inconnus():
    api_ = SimpleNamespace(appeler=AsyncMock())
    bot = Bot({1: "k"}, api_)
    photo = SimpleNamespace(get_file=AsyncMock())
    for f, kw in ((bot.question, {"text": "salut"}), (bot.tickets, {}), (bot.photo, {"photo": [photo]}),
                  (bot.decision, {"cb": SimpleNamespace(answer=AsyncMock(), data="ok:1", edit_message_text=AsyncMock())})):
        u = maj(99, **kw)
        asyncio.run(f(u, None))
        assert "non autorisé" in u.effective_message.reply_text.call_args[0][0]
    api_.appeler.assert_not_called()
    photo.get_file.assert_not_called()
    assert lire_utilisateurs("12=md_a=b, 3=c") == {12: "md_a=b", 3: "c"}
    with pytest.raises(ValueError):
        lire_utilisateurs("abc=1")


@needs_pg
def test_bot_avec_la_vraie_api(client, repo):  # noqa: F811
    async def scenario():
        bot = Bot({1: TECH, 2: CHEF}, ClientAPI("http://t", httpx.ASGITransport(app=api.app)))
        u = maj(1, text="Crée un ticket pour PC-920 : fuite")
        await bot.question(u, None)
        assert "attend l'approbation" in u.effective_message.reply_text.call_args[0][0]
        i = repo.tickets()[0]["id"]
        t, c = maj(1), maj(2)
        await bot.tickets(t, None)
        await bot.tickets(c, None)
        assert t.effective_message.reply_text.call_args[1]["reply_markup"] is None
        assert c.effective_message.reply_text.call_args[1]["reply_markup"] is not None
        for qui, attendu in ((1, "Réservé"), (2, "ouvert par chef"), (2, "déjà traité")):
            cb = SimpleNamespace(answer=AsyncMock(), data=f"ok:{i}", edit_message_text=AsyncMock())
            await bot.decision(maj(qui, cb=cb), None)
            assert attendu in cb.edit_message_text.call_args[0][0]
    asyncio.run(scenario())
    assert repo.tickets()[0]["origine"] == "telegram"


def test_mise_en_forme():
    r = {"reponse": "x" * 9000, "rag": {"citees": [1], "sources": [{"n": 1, "document": "m.pdf", "page": 3}, {"n": 2, "document": "n", "page": 1}]}}
    t = mettre_en_forme(r)
    assert len(t) <= 4000 and t.endswith("[S1] m.pdf, p. 3")
    Bot({}, None).application("1:x")

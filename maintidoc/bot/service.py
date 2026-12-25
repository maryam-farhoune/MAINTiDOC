"""Logique du bot, indépendante de Telegram (testable sans réseau).

Commandes : /start, /ask, /analyze (photo), /history, /tickets, /create_ticket, /approve,
/cancel, /help. Toutes les actions passent par l'API FastAPI avec l'identité liée :
les droits sont donc vérifiés côté serveur, jamais par le bot.
"""
from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field

from .linking import AccountRegistry, verify_link_code

HELP = (
    "MaintiDoc, assistant documentaire de maintenance.\n\n"
    "/ask <question> : question sur les manuels\n"
    "Photo + légende : analyse de la photo (ou /analyze en légende)\n"
    "/history <repère> : historique d'un équipement (ex. /history P-101)\n"
    "/tickets <repère> : tickets ouverts\n"
    "/create_ticket <repère> <description> : préparer un ticket\n"
    "/approve : approuver le brouillon affiché\n"
    "/cancel : annuler l'action en attente\n\n"
    "Aide documentaire uniquement : MaintiDoc ne pilote aucun équipement."
)
NOT_LINKED = ("Ce compte n'est pas lié. Dans l'interface web MaintiDoc, ouvrez « Lier une "
              "messagerie », puis envoyez ici /start <code>.")
EQ_RE = re.compile(r"\b([PC])\s*-?\s*(\d{3})\b", re.I)


@dataclass
class Reply:
    text: str
    buttons: list[tuple[str, str]] = field(default_factory=list)   # (libellé, données de rappel)


class ApiClient:
    """Client HTTP minimal de l'API FastAPI."""

    def __init__(self, base_url: str = "http://localhost:8000", timeout: float = 180, http=None):
        import httpx

        self.http = http or httpx.Client(base_url=base_url, timeout=timeout)

    def _req(self, method: str, path: str, user_id: str, **kw) -> dict | list:
        r = self.http.request(method, path, headers={"X-User-Id": user_id}, **kw)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail")
            except Exception:  # noqa: BLE001
                detail = r.text
            raise RuntimeError(str(detail))
        return r.json()

    def ask(self, user_id, question):
        return self._req("POST", "/api/ask", user_id, json={"question": question, "mode": "agent"})

    def analyze(self, user_id, photo: bytes, question: str):
        return self._req("POST", "/api/analyze", user_id, data={"question": question},
                         files={"photo": ("photo.jpg", photo, "image/jpeg")})

    def history(self, user_id, eq):
        return self._req("GET", f"/api/equipment/{eq}/history", user_id)

    def tickets(self, user_id, eq):
        return self._req("GET", f"/api/equipment/{eq}/tickets", user_id)

    def workflow(self, user_id, message):
        return self._req("POST", "/api/workflow", user_id, json={"message": message})

    def resume(self, user_id, thread_id, decision):
        return self._req("POST", f"/api/workflow/{thread_id}/resume", user_id, json={"decision": decision})


def format_answer(a: dict) -> str:
    text = a.get("answer", "").strip()
    if a.get("observations"):
        o = a["observations"]
        text = f"Sur la photo : {o.get('summary') or o.get('equipment') or '?'}\n\n{text}"
    if a.get("clarification_question"):
        text += f"\n\n❓ {a['clarification_question']}"
    refs = [f"[S{c['index']}] {c['doc_name']}, p. {c['page']}" for c in a.get("citations", [])]
    if refs:
        text += "\n\nSources :\n" + "\n".join(refs)
    for u in a.get("uncertainties", []):
        text += f"\n⚠️ {u}"
    return text[:4000] or "Je ne trouve pas cette information dans les documents indexés."


def format_draft(d: dict) -> str:
    return (f"Brouillon de ticket, à valider :\n\nÉquipement : {d['equipment_id']}\n"
            f"Titre : {d['title']}\nPriorité : {d['priority']}\n\n{d['description'][:2500]}\n\n"
            "Rien n'est créé sans votre approbation. Toute modification annule l'approbation.")


class BotService:
    def __init__(self, api: ApiClient, accounts: AccountRegistry, rate_limit: int = 10,
                 window_s: int = 60):
        self.api = api
        self.accounts = accounts
        self.pending: dict[str, str] = {}               # chat_user_id -> thread_id en attente
        self.rate_limit, self.window_s = rate_limit, window_s
        self._calls: dict[str, deque] = defaultdict(deque)

    # -------------------------------------------------------------- garde-fous
    def _limited(self, chat_user: str) -> bool:
        q, now = self._calls[chat_user], time.monotonic()
        while q and now - q[0] > self.window_s:
            q.popleft()
        if len(q) >= self.rate_limit:
            return True
        q.append(now)
        return False

    def _identity(self, chat_user) -> str | None:
        return self.accounts.get(chat_user)

    # -------------------------------------------------------------- commandes
    def handle(self, chat_user: int | str, text: str, photo: bytes | None = None) -> Reply:
        chat_user = str(chat_user)
        text = (text or "").strip()
        cmd, _, arg = text.partition(" ")
        cmd = cmd.split("@")[0].lower() if cmd.startswith("/") else ""
        arg = arg.strip() if cmd else text

        if cmd == "/start":
            return self.start(chat_user, arg)
        if cmd == "/help":
            return Reply(HELP)
        user = self._identity(chat_user)
        if user is None:
            return Reply(NOT_LINKED)
        if self._limited(chat_user):
            return Reply("Trop de demandes : réessayez dans une minute.")
        try:
            if photo is not None:
                return Reply(format_answer(self.api.analyze(user, photo, re.sub(r"^/analyze\s*", "", text))))
            if cmd in ("/ask", ""):
                if not arg:
                    return Reply("Posez votre question après /ask.")
                return Reply(format_answer(self.api.ask(user, arg)))
            if cmd == "/analyze":
                return Reply("Envoyez une photo avec /analyze et votre question en légende.")
            if cmd in ("/history", "/tickets"):
                eq = self._eq(arg)
                if not eq:
                    return Reply(f"Indiquez le repère : {cmd} P-101")
                return Reply(self._history(user, eq) if cmd == "/history" else self._tickets(user, eq))
            if cmd == "/create_ticket":
                if not self._eq(arg):
                    return Reply("Format : /create_ticket P-101 description du problème")
                return self._create(chat_user, user, arg)
            if cmd in ("/approve", "/cancel"):
                return self.decide(chat_user, "approve" if cmd == "/approve" else "cancel")
            return Reply("Commande inconnue.\n\n" + HELP)
        except RuntimeError as exc:
            return Reply(f"Action refusée : {exc}")

    def start(self, chat_user: str, code: str) -> Reply:
        if not code:
            user = self._identity(chat_user)
            return Reply(f"Compte lié à {user}.\n\n{HELP}" if user else NOT_LINKED)
        user = verify_link_code(code)
        if user is None:
            return Reply("Code invalide ou expiré. Générez-en un nouveau dans l'interface web.")
        self.accounts.link(chat_user, user)
        return Reply(f"Compte lié à {user}.\n\n{HELP}")

    def decide(self, chat_user: str, decision: str) -> Reply:
        user = self._identity(str(chat_user))
        if user is None:
            return Reply(NOT_LINKED)
        thread = self.pending.pop(str(chat_user), None)
        if not thread:
            return Reply("Aucune action en attente.")
        try:
            out = self.api.resume(user, thread, decision)
        except RuntimeError as exc:
            return Reply(f"Action refusée : {exc}")
        if out.get("status") == "cancelled":
            return Reply("Brouillon annulé : aucun ticket créé.")
        t = out.get("ticket") or {}
        if out.get("duplicate"):
            return Reply(f"Un ticket identique existe déjà (#{t.get('id')}) : aucun doublon créé.")
        if out.get("status") == "done":
            return Reply(f"Ticket #{t.get('id')} créé pour {t.get('equipment_id')} : {t.get('title')}")
        return Reply(f"Échec : {out.get('error') or out.get('status')}")

    # -------------------------------------------------------------- aides
    @staticmethod
    def _eq(arg: str) -> str | None:
        m = EQ_RE.search(arg or "")
        return f"{m.group(1).upper()}-{m.group(2)}" if m else None

    def _history(self, user: str, eq: str) -> str:
        h = self.api.history(user, eq)
        lines = [f"{h['equipment']['name']} ({h['equipment']['status']})"]
        lines += [f"• {i['date']} {i['type']} : {i['summary']}" for i in h["interventions"][:8]]
        return "\n".join(lines) if h["interventions"] else lines[0] + "\nAucune intervention."

    def _tickets(self, user: str, eq: str) -> str:
        ts = self.api.tickets(user, eq)
        if not ts:
            return f"Aucun ticket ouvert pour {eq}."
        return "\n".join(f"#{t['id']} [{t['priority']}] {t['title']}" for t in ts)

    def _create(self, chat_user: str, user: str, arg: str) -> Reply:
        out = self.api.workflow(user, f"Créer un ticket pour {arg}")
        if out.get("status") == "awaiting_approval":
            self.pending[chat_user] = out["thread_id"]
            return Reply(format_draft(out["draft"]),
                         [("✅ Approuver", "approve"), ("✖ Annuler", "cancel")])
        if out.get("status") == "needs_clarification":
            return Reply(out.get("clarification") or "Précisez l'équipement.")
        return Reply(f"Action refusée : {out.get('error') or out.get('status')}")

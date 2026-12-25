"""Workflow agentique LangGraph de MaintiDoc (livrable L3.1).

    START → router ─┬─ question ─────────────────────────────→ documentation → END
                    ├─ historique → identifier → consulter ───────────────────→ END
                    └─ ticket ────→ identifier → consulter → documentation
                                     │                         → rédiger_brouillon
                                     └─ (repère absent) → clarifier → END     → approbation ⏸
                                                                                 ├ approuver → créer_ticket → END
                                                                                 ├ modifier  → rédiger_brouillon (≤ 3 fois)
                                                                                 └ annuler   → END

- `approbation` appelle `interrupt()` : le graphe s'arrête, l'état est sauvegardé par le
  checkpointer, et la décision humaine est injectée par `Command(resume=...)`.
- Le jeton d'approbation est signé sur le contenu exact du brouillon ; toute modification
  repasse par `rédiger_brouillon` et produit un nouveau jeton.
- Le routage est déterministe (règles), pour rester testable et ne jamais laisser le LLM
  décider seul d'une action sensible.
"""
from __future__ import annotations

import re
import uuid
from typing import Any, Callable, Literal, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from ..maintenance.service import ApprovalError, AuthorizationError, NotFoundError
from .gateway import MaintenanceGateway, ServiceGateway

MAX_REVISIONS = 3
EQUIPMENT_RE = re.compile(r"\b([PC])\s*-?\s*(\d{3})\b", re.I)

# Repère du parc -> modèle documenté dans le corpus (données de démonstration)
EQUIPMENT_MODEL = {"P-101": "PCN-65", "P-102": "PCN-80", "C-201": "CVS-22", "C-202": "CVS-37"}

TICKET_WORDS = ("créer un ticket", "creer un ticket", "ouvrir un ticket", "ouvre un ticket",
                "crée un ticket", "cree un ticket", "nouveau ticket", "déclarer", "signaler",
                "/create_ticket", "prépare un ticket", "prepare un ticket")
HISTORY_WORDS = ("historique", "interventions", "tickets ouverts", "ticket ouvert", "/history",
                 "/tickets", "dernières interventions")

Intent = Literal["question", "history", "ticket"]


class WorkflowState(TypedDict, total=False):
    user_id: str
    message: str
    intent: Intent
    equipment_id: str | None
    model: str | None
    history: dict | None
    open_tickets: list[dict]
    answer: dict | None
    draft: dict | None
    revisions: int
    decision: str | None
    decision_edits: dict | None   # modifications demandées à l'approbation
    ticket: dict | None
    duplicate: bool
    status: str          # done | awaiting_approval | needs_clarification | cancelled | error
    clarification: str | None
    error: str | None
    steps: list[str]


def classify(message: str) -> Intent:
    m = message.lower()
    if any(w in m for w in TICKET_WORDS):
        return "ticket"
    if any(w in m for w in HISTORY_WORDS):
        return "history"
    return "question"


def find_equipment(message: str) -> str | None:
    m = EQUIPMENT_RE.search(message)
    return f"{m.group(1).upper()}-{m.group(2)}" if m else None


def _step(state: WorkflowState, name: str) -> list[str]:
    return [*state.get("steps", []), name]


def build_workflow(gateway: MaintenanceGateway | None = None,
                   answer_fn: Callable[[str], dict] | None = None,
                   checkpointer=None):
    """`answer_fn(question) -> dict` : réponse documentaire sourcée (StructuredAnswer.model_dump()).
    Par défaut : pipeline RAG de l'application, chargé à la demande."""
    gw = gateway or ServiceGateway()

    def default_answer(question: str) -> dict:
        from ..rag.pipeline import RAGPipeline
        from ..schemas import to_structured
        return to_structured(RAGPipeline().answer(question)).model_dump()

    answer = answer_fn or default_answer

    # ------------------------------------------------------------- nœuds
    def router(state: WorkflowState) -> dict:
        return {"intent": classify(state["message"]), "equipment_id": find_equipment(state["message"]),
                "revisions": 0, "steps": _step(state, "router")}

    def identify(state: WorkflowState) -> dict:
        eq = state.get("equipment_id")
        if not eq:
            return {"status": "needs_clarification", "steps": _step(state, "identifier"),
                    "clarification": "De quel équipement s'agit-il ? Indiquez son repère "
                                     "(par exemple P-101 ou C-202)."}
        return {"model": EQUIPMENT_MODEL.get(eq), "steps": _step(state, "identifier")}

    def consult(state: WorkflowState) -> dict:
        try:
            hist = gw.history(state["user_id"], state["equipment_id"])
            tickets = gw.open_tickets(state["user_id"], state["equipment_id"])
        except NotFoundError as exc:
            return {"status": "needs_clarification", "clarification": str(exc),
                    "steps": _step(state, "consulter")}
        except AuthorizationError as exc:
            return {"status": "error", "error": str(exc), "steps": _step(state, "consulter")}
        out = {"history": hist, "open_tickets": tickets, "steps": _step(state, "consulter")}
        if state["intent"] == "history":
            out["status"] = "done"
        return out

    def documentation(state: WorkflowState) -> dict:
        q = state["message"]
        if state.get("model") and state["model"] not in q:
            q = f"{q} (équipement {state['equipment_id']}, modèle {state['model']})"
        try:
            ans = answer(q)
        except Exception as exc:  # noqa: BLE001 — la doc indisponible ne bloque pas un ticket
            ans = {"status": "not_found", "answer": f"Documentation indisponible ({type(exc).__name__}).",
                   "citations": [], "sources": [], "uncertainties": []}
        out = {"answer": ans, "steps": _step(state, "documentation")}
        if state["intent"] == "question":
            out["status"] = "done"
        return out

    def draft_ticket(state: WorkflowState) -> dict:
        prev = state.get("draft") or {}
        edits = state.get("decision_edits") or {}
        title = edits.get("title") or prev.get("title") or _title(state)
        description = edits.get("description") or prev.get("description") or _description(state)
        priority = edits.get("priority") or prev.get("priority") or _priority(state)
        try:
            d = gw.draft(state["user_id"], state["equipment_id"], title, description, priority)
        except (AuthorizationError, ValueError) as exc:
            return {"status": "error", "error": str(exc), "steps": _step(state, "rediger_brouillon")}
        return {"draft": d, "decision_edits": None, "steps": _step(state, "rediger_brouillon")}

    def approval(state: WorkflowState) -> Command:
        decision = interrupt({"type": "approval", "draft": state["draft"],
                              "open_tickets": state.get("open_tickets", [])})
        if isinstance(decision, str):
            decision = {"decision": decision}
        choice = decision.get("decision")
        steps = _step(state, f"approbation:{choice}")
        if choice == "approve":
            return Command(goto="create_ticket", update={"decision": "approve", "steps": steps})
        if choice == "edit" and state.get("revisions", 0) < MAX_REVISIONS:
            edits = {k: decision[k] for k in ("title", "description", "priority") if decision.get(k)}
            return Command(goto="draft_ticket", update={"decision": "edit", "decision_edits": edits,
                                                        "revisions": state.get("revisions", 0) + 1,
                                                        "steps": steps})
        return Command(goto=END, update={"decision": "cancel", "status": "cancelled", "draft": None,
                                         "steps": steps})

    def create_ticket(state: WorkflowState) -> dict:
        # idempotence côté workflow : un ticket ouvert de même titre n'est pas recréé
        d = state["draft"]
        try:
            same = [t for t in gw.open_tickets(state["user_id"], d["equipment_id"])
                    if t["title"].strip().lower() == d["title"].strip().lower()]
        except Exception:  # noqa: BLE001
            same = []
        if same:
            return {"ticket": same[0], "duplicate": True, "status": "done",
                    "steps": _step(state, "creer_ticket:doublon")}
        try:
            r = gw.create(state["user_id"], state["draft"])
        except (ApprovalError, AuthorizationError) as exc:
            return {"status": "error", "error": str(exc), "steps": _step(state, "creer_ticket")}
        return {"ticket": r["ticket"], "duplicate": r["duplicate"], "status": "done",
                "steps": _step(state, "creer_ticket")}

    # ------------------------------------------------------------- arêtes
    def after_router(state: WorkflowState) -> str:
        return "documentation" if state["intent"] == "question" else "identify"

    def after_identify(state: WorkflowState) -> str:
        return END if state.get("status") == "needs_clarification" else "consult"

    def after_consult(state: WorkflowState) -> str:
        if state.get("status") in ("done", "needs_clarification", "error"):
            return END
        return "documentation"

    def after_doc(state: WorkflowState) -> str:
        return END if state["intent"] == "question" else "draft_ticket"

    def after_draft(state: WorkflowState) -> str:
        return END if state.get("status") == "error" else "approval"

    g = StateGraph(WorkflowState)
    for name, fn in [("router", router), ("identify", identify), ("consult", consult),
                     ("documentation", documentation), ("draft_ticket", draft_ticket),
                     ("create_ticket", create_ticket)]:
        g.add_node(name, fn)
    g.add_node("approval", approval, destinations=("create_ticket", "draft_ticket", END))
    g.add_edge(START, "router")
    g.add_conditional_edges("router", after_router, ["documentation", "identify"])
    g.add_conditional_edges("identify", after_identify, ["consult", END])
    g.add_conditional_edges("consult", after_consult, ["documentation", END])
    g.add_conditional_edges("documentation", after_doc, ["draft_ticket", END])
    g.add_conditional_edges("draft_ticket", after_draft, ["approval", END])
    g.add_edge("create_ticket", END)
    return g.compile(checkpointer=checkpointer or MemorySaver())


# ------------------------------------------------------------------ rédaction
def _title(state: WorkflowState) -> str:
    msg = re.sub(r"/create_ticket\s*", "", state["message"]).strip()
    msg = re.sub(EQUIPMENT_RE, "", msg).strip(" :-,.")
    for w in TICKET_WORDS:
        msg = re.sub(re.escape(w), "", msg, flags=re.I)
    msg = re.sub(r"^\s*(pour|sur|concernant)\s+(la|le|l')?\s*", "", msg.strip(" :-,."), flags=re.I)
    msg = msg.strip(" :-,.") or "Intervention à planifier"
    title = f"{state['equipment_id']} : {msg[0].upper()}{msg[1:]}"
    return title[:120]


def _description(state: WorkflowState) -> str:
    lines = [f"Demande : {state['message'].strip()}"]
    hist = (state.get("history") or {}).get("interventions") or []
    if hist:
        last = hist[0]
        lines.append(f"Dernière intervention : {last['date']} ({last['type']}) : {last['summary']}")
    ans = state.get("answer") or {}
    if ans.get("status") == "answered" and ans.get("answer"):
        text = re.sub(r"\s*\[S\d+\]", "", ans["answer"]).strip()
        lines.append(f"Documentation : {text[:600]}")
        refs = [f"{c['doc_name']}, p. {c['page']}" for c in ans.get("citations", [])]
        if refs:
            lines.append("Références : " + " ; ".join(refs))
    if state.get("open_tickets"):
        lines.append("Tickets déjà ouverts : " + " ; ".join(f"#{t['id']} {t['title']}"
                                                         for t in state["open_tickets"]))
    return "\n".join(lines)[:3900]


def _priority(state: WorkflowState) -> str:
    m = state["message"].lower()
    if any(w in m for w in ("urgent", "arrêt", "arret", "fuite importante", "critique", "danger")):
        return "haute"
    return "normale"


# ------------------------------------------------------------------ façade
class MaintenanceWorkflow:
    """Façade utilisée par l'API et le bot : démarrer, reprendre, état d'un fil."""

    def __init__(self, graph=None, **kwargs):
        self.graph = graph or build_workflow(**kwargs)

    def _view(self, thread_id: str) -> dict[str, Any]:
        snap = self.graph.get_state({"configurable": {"thread_id": thread_id}})
        v = dict(snap.values)
        v.pop("decision_edits", None)
        pending = [i.value for t in snap.tasks for i in t.interrupts]
        if pending:
            v["status"] = "awaiting_approval"
            v["draft"] = pending[0]["draft"]
        v["thread_id"] = thread_id
        return v

    def owner(self, thread_id: str) -> str | None:
        snap = self.graph.get_state({"configurable": {"thread_id": thread_id}})
        return (snap.values or {}).get("user_id")

    def start(self, user_id: str, message: str, thread_id: str | None = None) -> dict:
        thread_id = thread_id or uuid.uuid4().hex
        self.graph.invoke({"user_id": user_id, "message": message, "steps": [], "status": "running"},
                          {"configurable": {"thread_id": thread_id}, "recursion_limit": 25})
        return self._view(thread_id)

    def resume(self, thread_id: str, decision: dict | str) -> dict:
        view = self._view(thread_id)
        if view.get("status") != "awaiting_approval":
            raise ValueError("Aucune approbation en attente pour ce fil.")
        self.graph.invoke(Command(resume=decision),
                          {"configurable": {"thread_id": thread_id}, "recursion_limit": 25})
        return self._view(thread_id)

    def mermaid(self) -> str:
        return self.graph.get_graph().draw_mermaid()

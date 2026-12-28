"""Workflow LangGraph : orientation -> documentation / historique / ticket avec approbation humaine.

    START -> orienter -+-> documentation -------------------------> END
                       +-> historique ----------------------------> END
                       +-> rediger -> proposer -> approbation ~~> conclure -> END
                                                     (interrupt)

L'exécution s'arrête réellement sur `approbation` : l'état est conservé par le checkpointer
(PostgreSQL) et reprend quand un responsable décide, même après un redémarrage.
"""
from __future__ import annotations

import logging
import re
import uuid
from typing import Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from ..maintenance.repository import (DroitInsuffisant, ErreurMetier, MaintenanceRepository, Utilisateur,
                                      get_repository)
from ..models import get_chat_llm
from ..rag.pipeline import RAGAnswer, load_prompt

log = logging.getLogger(__name__)
CODE_RE = re.compile(r"\b([A-Z]{2})[-\s]?(\d{3})\b", re.I)


class Orientation(BaseModel):
    """Choix de la branche à exécuter."""
    intention: Literal["documentation", "historique", "ticket"]


class Brouillon(BaseModel):
    """Ticket rédigé à partir de la demande et de la documentation."""
    titre: str = Field(max_length=200)
    description: str = Field(max_length=4000)
    priorite: Literal["basse", "normale", "haute", "critique"]


class Etat(TypedDict, total=False):
    question: str
    demandeur: str
    canal: str
    fil: str
    historique_chat: list
    doc_id: str | None
    equipement: str | None
    intention: str
    reponse: str
    rag: dict
    lignes: list
    brouillon: dict
    sources: list
    ticket_id: int
    decision: dict


def trouver_code(question: str) -> str | None:
    m = CODE_RE.search(question)
    return f"{m.group(1).upper()}-{m.group(2)}" if m else None


def orienter_par_regles(question: str) -> str | None:
    """Cas évidents, sans appel au LLM (rapide et prévisible)."""
    q = question.lower()
    if re.search(r"\b(cr[ée]e[rz]?|ouvr(?:e|ir|ez)|fai(?:s|re|tes)|propose[rz]?)\b.{0,25}\b(ticket|bon de travail|demande d'intervention)", q):
        return "ticket"
    if re.search(r"\bhistorique\b|derni[èe]res? (interventions?|r[ée]parations?|pannes?)|d[ée]j[àa] (r[ée]par|intervenu)", q):
        return "historique"
    return None


class MaintenanceWorkflow:
    def __init__(self, agent=None, repo: MaintenanceRepository | None = None, llm=None, checkpointer=None):
        self.repo = repo or get_repository()
        self._agent, self._llm = agent, llm
        self.prompt = load_prompt("workflow_v1")
        if checkpointer is None:
            from langgraph.checkpoint.memory import InMemorySaver

            checkpointer = InMemorySaver()
        g = StateGraph(Etat)
        for nom in ("orienter", "documentation", "historique", "rediger", "proposer", "approbation", "conclure"):
            g.add_node(nom, getattr(self, f"_{nom}"))
        g.add_edge(START, "orienter")
        g.add_conditional_edges("orienter", lambda e: e["intention"],
                                {"documentation": "documentation", "historique": "historique", "ticket": "rediger", "fin": END})
        g.add_edge("documentation", END)
        g.add_edge("historique", END)
        g.add_edge("rediger", "proposer")
        g.add_edge("proposer", "approbation")
        g.add_edge("approbation", "conclure")
        g.add_edge("conclure", END)
        self.graph = g.compile(checkpointer=checkpointer)

    @property
    def agent(self):
        if self._agent is None:
            from ..agent.agent import MaintiDocAgent

            self._agent = MaintiDocAgent()
        return self._agent

    @property
    def llm(self):
        self._llm = self._llm or get_chat_llm()
        return self._llm

    # --- nœuds ---
    def _orienter(self, e: Etat) -> dict:
        code = trouver_code(e["question"])
        intention = orienter_par_regles(e["question"])
        if intention is None:
            try:
                intention = self.llm.with_structured_output(Orientation).invoke(
                    [SystemMessage(self.prompt["orienter"]), HumanMessage(e["question"])]).intention
            except Exception as exc:  # noqa: BLE001  (sortie invalide : on répond avec la documentation)
                log.warning("Orientation par défaut : %s", exc)
                intention = "documentation"
        if intention == "documentation":
            return {"intention": intention, "equipement": code}
        if code is None:
            return {"intention": "fin", "reponse": "Précise le code de l'équipement (ex. PC-920)."}
        try:
            self.repo.equipement(code)
        except ErreurMetier as exc:
            return {"intention": "fin", "reponse": f"{exc}."}
        return {"intention": intention, "equipement": code}

    def _documentation(self, e: Etat) -> dict:
        ans: RAGAnswer = self.agent.run(e["question"], history=e.get("historique_chat"), doc_id=e.get("doc_id"))
        return {"reponse": ans.answer, "rag": rag_en_dict(ans)}

    def _historique(self, e: Etat) -> dict:
        lignes = [{**l, "date": l["date"].isoformat()} for l in self.repo.historique(e["equipement"])]
        if not lignes:
            return {"reponse": f"Aucune intervention enregistrée pour {e['equipement']}.", "lignes": []}
        texte = "\n".join(f"- {l['date']} — {l['type']} : {l['description']} ({l['technicien']})" for l in lignes)
        return {"reponse": f"Dernières interventions sur {e['equipement']} :\n{texte}", "lignes": lignes}

    def _rediger(self, e: Etat) -> dict:
        hits = []
        try:
            hits = self.agent.retriever.search(e["question"], k=3, use_images=False)
        except Exception as exc:  # noqa: BLE001  (un ticket reste possible sans documentation)
            log.warning("Recherche indisponible pour le ticket : %s", exc)
        passes = self.repo.historique(e["equipement"], 5)
        contexte = "\n".join([f"- [{h.ref}] {h.content[:500]}" for h in hits]
                             + [f"- [intervention {p['date']}] {p['description']}" for p in passes]) or "aucun"
        try:
            b = self.llm.with_structured_output(Brouillon).invoke([
                SystemMessage(self.prompt["rediger"]),
                HumanMessage(f"Équipement : {e['equipement']}\nContexte :\n{contexte}\n\nDemande : {e['question']}")])
            if not isinstance(b, Brouillon):
                raise ValueError("brouillon vide")
            brouillon = b.model_dump()
        except Exception as exc:  # noqa: BLE001  (repli : la demande telle quelle, le responsable tranche)
            log.warning("Brouillon par défaut : %s", exc)
            brouillon = {"titre": f"Demande sur {e['equipement']}", "description": e["question"], "priorite": "normale"}
        return {"brouillon": brouillon, "sources": [h.ref for h in hits]}

    def _proposer(self, e: Etat) -> dict:
        t = self.repo.proposer_ticket(e["equipement"], demandeur=e["demandeur"], origine=e.get("canal", "workflow"),
                                      fil=e["fil"], sources=e.get("sources"), **e["brouillon"])
        return {"ticket_id": t["id"], "reponse": f"Ticket #{t['id']} proposé. Il attend l'approbation d'un responsable."}

    def _approbation(self, e: Etat) -> dict:
        # rien avant interrupt() : le nœud est rejoué depuis le début à la reprise
        return {"decision": interrupt({"ticket_id": e["ticket_id"], **e["brouillon"]})}

    def _conclure(self, e: Etat) -> dict:
        d = e["decision"]
        t = self.repo.decider(e["ticket_id"], d["approuve"], Utilisateur(d["nom"], d["role"]), d.get("commentaire", ""))
        verbe = "approuvé et ouvert" if t["statut"] == "ouvert" else "rejeté"
        return {"reponse": f"Ticket #{t['id']} {verbe} par {t['decide_par']}."}

    # --- utilisation ---
    def demander(self, question: str, utilisateur: Utilisateur, canal: str = "web", doc_id: str | None = None,
                 historique_chat: list | None = None) -> dict:
        fil = uuid.uuid4().hex
        etat = self.graph.invoke({"question": question, "demandeur": utilisateur.nom, "canal": canal, "fil": fil,
                                  "doc_id": doc_id, "historique_chat": historique_chat or []},
                                 config={"configurable": {"thread_id": fil}, "recursion_limit": 12})
        return {k: etat.get(k) for k in ("reponse", "intention", "equipement", "ticket_id", "rag", "lignes")}

    def decider(self, ticket_id: int, approuve: bool, utilisateur: Utilisateur, commentaire: str = "") -> dict:
        """Point d'entrée unique des décisions : reprend le graphe en pause, ou décide
        directement pour un ticket proposé par le serveur MCP."""
        if not utilisateur.peut_decider:
            raise DroitInsuffisant("Seul un responsable peut approuver ou rejeter un ticket")
        t = self.repo.ticket(ticket_id)
        if t["statut"] != "en_attente":
            raise ErreurMetier(f"Ticket #{ticket_id} déjà traité ({t['statut']})")
        config = {"configurable": {"thread_id": t["fil"] or "-"}}
        if t["fil"] and self.graph.get_state(config).next == ("approbation",):
            self.graph.invoke(Command(resume={"approuve": approuve, "nom": utilisateur.nom, "role": utilisateur.role,
                                              "commentaire": commentaire}), config=config)
            return self.repo.ticket(ticket_id)
        return self.repo.decider(ticket_id, approuve, utilisateur, commentaire)


def rag_en_dict(ans: RAGAnswer) -> dict:
    return {"prompt": ans.prompt_version, "citees": ans.cited, "outils": ans.trace,
            "sources": [{"n": i, "document": h.doc_name, "doc_id": h.doc_id, "page": h.page, "type": h.element_type,
                         "element": h.element_id, "extrait": h.content[:1500], "image": h.image_path}
                        for i, h in enumerate(ans.sources, 1)]}


_pool = None


def get_workflow() -> MaintenanceWorkflow:
    """Workflow de production, avec état persistant dans PostgreSQL."""
    global _pool
    from ..config import settings

    if _pool is None:
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        pool = ConnectionPool(kwargs={"host": settings.pg_host, "port": settings.pg_port, "user": settings.pg_user,
                                      "password": settings.pg_password, "dbname": settings.pg_database,
                                      "autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
                              min_size=1, max_size=5, open=True)
        saver = PostgresSaver(pool)
        saver.setup()
        _pool = MaintenanceWorkflow(checkpointer=saver)
    return _pool

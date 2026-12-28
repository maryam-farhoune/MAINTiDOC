"""Historique des interventions et tickets de maintenance (PostgreSQL).

Règle centrale : un ticket naît toujours « en_attente ». Seule `decider()` peut l'ouvrir ou le
rejeter, une seule fois, et uniquement pour un utilisateur ayant le rôle « responsable ».
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from ..config import settings

PRIORITES = ("basse", "normale", "haute", "critique")
STATUTS = ("en_attente", "ouvert", "rejete")

SCHEMA = """
CREATE TABLE IF NOT EXISTS equipements (
    code TEXT PRIMARY KEY, nom TEXT NOT NULL, localisation TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS interventions (
    id SERIAL PRIMARY KEY, equipement TEXT NOT NULL REFERENCES equipements(code),
    date DATE NOT NULL, type TEXT NOT NULL, description TEXT NOT NULL, technicien TEXT NOT NULL, duree_h REAL);
CREATE INDEX IF NOT EXISTS idx_interventions ON interventions (equipement, date DESC);
CREATE TABLE IF NOT EXISTS tickets (
    id SERIAL PRIMARY KEY, equipement TEXT NOT NULL REFERENCES equipements(code), titre TEXT NOT NULL,
    description TEXT NOT NULL, priorite TEXT NOT NULL CHECK (priorite IN ('basse','normale','haute','critique')),
    statut TEXT NOT NULL DEFAULT 'en_attente' CHECK (statut IN ('en_attente','ouvert','rejete')),
    demandeur TEXT NOT NULL, origine TEXT NOT NULL, fil TEXT, sources JSONB NOT NULL DEFAULT '[]',
    cree_le TIMESTAMPTZ NOT NULL DEFAULT now(), decide_par TEXT, decide_le TIMESTAMPTZ, commentaire TEXT);
CREATE TABLE IF NOT EXISTS journal (
    id SERIAL PRIMARY KEY, quand TIMESTAMPTZ NOT NULL DEFAULT now(), acteur TEXT NOT NULL,
    action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '');
"""


@dataclass(frozen=True)
class Utilisateur:
    nom: str
    role: str   # "technicien" | "responsable"

    @property
    def peut_decider(self) -> bool:
        return self.role == "responsable"


class ErreurMetier(ValueError):
    """Demande refusée (équipement inconnu, ticket déjà traité…)."""


class DroitInsuffisant(PermissionError):
    """L'utilisateur n'a pas le rôle nécessaire."""


class MaintenanceRepository:
    def __init__(self, engine: Engine | None = None):
        self.engine = engine or create_engine(settings.sqlalchemy_url, pool_pre_ping=True)
        with self.engine.begin() as c:
            # verrou : l'API, l'interface et le serveur MCP peuvent démarrer en même temps
            c.execute(text("SELECT pg_advisory_xact_lock(742001)"))
            for ordre in SCHEMA.split(";"):
                if ordre.strip():
                    c.execute(text(ordre))

    # --- lecture ---
    def _lignes(self, sql: str, **p) -> list[dict]:
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(text(sql), p).mappings()]

    def equipements(self) -> list[dict]:
        return self._lignes("SELECT * FROM equipements ORDER BY code")

    def equipement(self, code: str) -> dict:
        r = self._lignes("SELECT * FROM equipements WHERE code = :c", c=code.strip().upper())
        if not r:
            raise ErreurMetier(f"Équipement inconnu : {code}")
        return r[0]

    def historique(self, code: str, limite: int = 10) -> list[dict]:
        eq = self.equipement(code)
        return self._lignes("SELECT id, date, type, description, technicien, duree_h FROM interventions "
                            "WHERE equipement = :c ORDER BY date DESC, id DESC LIMIT :n", c=eq["code"], n=max(1, min(limite, 50)))

    def tickets(self, statut: str | None = None, demandeur: str | None = None, limite: int = 50) -> list[dict]:
        if statut and statut not in STATUTS:
            raise ErreurMetier(f"Statut inconnu : {statut}")
        return self._lignes("SELECT * FROM tickets WHERE (CAST(:s AS TEXT) IS NULL OR statut = :s) "
                            "AND (CAST(:d AS TEXT) IS NULL OR demandeur = :d) ORDER BY id DESC LIMIT :n",
                            s=statut, d=demandeur, n=max(1, min(limite, 200)))

    def ticket(self, ticket_id: int) -> dict:
        r = self._lignes("SELECT * FROM tickets WHERE id = :i", i=ticket_id)
        if not r:
            raise ErreurMetier(f"Ticket introuvable : {ticket_id}")
        return r[0]

    def journal(self, limite: int = 50) -> list[dict]:
        return self._lignes("SELECT * FROM journal ORDER BY id DESC LIMIT :n", n=max(1, min(limite, 500)))

    # --- écriture ---
    def tracer(self, acteur: str, action: str, detail: str = "") -> None:
        with self.engine.begin() as c:
            self._tracer(c, acteur, action, detail)

    @staticmethod
    def _tracer(c, acteur: str, action: str, detail: str) -> None:
        c.execute(text("INSERT INTO journal (acteur, action, detail) VALUES (:a, :b, :d)"),
                  {"a": acteur, "b": action, "d": detail[:500]})

    def ajouter_equipement(self, code: str, nom: str, localisation: str = "") -> None:
        with self.engine.begin() as c:
            c.execute(text("INSERT INTO equipements VALUES (:c, :n, :l) ON CONFLICT (code) DO UPDATE "
                           "SET nom = excluded.nom, localisation = excluded.localisation"),
                      {"c": code.strip().upper(), "n": nom, "l": localisation})

    def ajouter_intervention(self, code: str, jour: date, type_: str, description: str, technicien: str,
                             duree_h: float | None = None) -> int:
        eq = self.equipement(code)
        with self.engine.begin() as c:
            return c.execute(text("INSERT INTO interventions (equipement, date, type, description, technicien, duree_h) "
                                  "VALUES (:c, :j, :t, :d, :te, :h) RETURNING id"),
                             {"c": eq["code"], "j": jour, "t": type_, "d": description, "te": technicien, "h": duree_h}).scalar_one()

    def proposer_ticket(self, code: str, titre: str, description: str, priorite: str, demandeur: str,
                        origine: str, fil: str | None = None, sources: list[str] | None = None) -> dict:
        import json

        eq = self.equipement(code)
        titre, description = titre.strip(), description.strip()
        if priorite not in PRIORITES:
            raise ErreurMetier(f"Priorité inconnue : {priorite}")
        if not titre or not description or len(titre) > 200 or len(description) > 4000:
            raise ErreurMetier("Titre (200 caractères max) et description (4000 max) obligatoires")
        with self.engine.begin() as c:
            i = c.execute(text("INSERT INTO tickets (equipement, titre, description, priorite, demandeur, origine, fil, sources) "
                               "VALUES (:c, :t, :d, :p, :de, :o, :f, CAST(:s AS JSONB)) RETURNING id"),
                          {"c": eq["code"], "t": titre, "d": description, "p": priorite, "de": demandeur, "o": origine,
                           "f": fil, "s": json.dumps(sources or [], ensure_ascii=False)}).scalar_one()
            self._tracer(c, demandeur, "ticket_propose", f"#{i} {eq['code']} via {origine}")
        return self.ticket(i)

    def decider(self, ticket_id: int, approuve: bool, utilisateur: Utilisateur, commentaire: str = "") -> dict:
        """Approuve ou rejette UNE fois (mise à jour conditionnelle : pas de double décision)."""
        if not utilisateur.peut_decider:
            raise DroitInsuffisant("Seul un responsable peut approuver ou rejeter un ticket")
        statut = "ouvert" if approuve else "rejete"
        with self.engine.begin() as c:
            n = c.execute(text("UPDATE tickets SET statut = :s, decide_par = :u, decide_le = now(), commentaire = :k "
                               "WHERE id = :i AND statut = 'en_attente'"),
                          {"s": statut, "u": utilisateur.nom, "k": commentaire[:1000], "i": ticket_id}).rowcount
            if n:
                self._tracer(c, utilisateur.nom, f"ticket_{statut}", f"#{ticket_id}")
        t = self.ticket(ticket_id)
        if not n:
            raise ErreurMetier(f"Ticket #{ticket_id} déjà traité ({t['statut']})")
        return t


@lru_cache(maxsize=1)
def get_repository() -> MaintenanceRepository:
    return MaintenanceRepository()

"""Service de maintenance de DÉMONSTRATION (données fictives) — étape 3.

Expose l'historique des interventions, les tickets ouverts et la création de ticket.
La création est une action sensible :
  1. `draft_ticket` prépare un brouillon et renvoie un jeton d'approbation signé (HMAC)
     lié à l'utilisateur ET au contenu exact (équipement, titre, description, priorité) ;
  2. l'utilisateur visualise le brouillon et l'approuve explicitement ;
  3. `create_ticket` vérifie le rôle, la signature et la durée de validité du jeton.
     Toute modification du contenu invalide le jeton (nouvelle validation obligatoire).
Une clé d'idempotence (hash du contenu) empêche les créations en double.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..config import ROOT_DIR, settings

PRIORITIES = ("basse", "normale", "haute", "critique")


@dataclass(frozen=True)
class User:
    id: str
    name: str
    role: str            # technicien | responsable | lecteur

    @property
    def can_create_ticket(self) -> bool:
        return self.role in ("technicien", "responsable")


# Utilisateurs fictifs (identités applicatives). En étape 4 : liaison compte Telegram/Discord.
USERS: dict[str, User] = {u.id: u for u in [
    User("tech.amine", "Amine B. (technicien)", "technicien"),
    User("resp.salma", "Salma K. (responsable)", "responsable"),
    User("stagiaire", "Stagiaire (lecture seule)", "lecteur"),
]}


class AuthorizationError(PermissionError):
    pass


class ApprovalError(ValueError):
    pass


class NotFoundError(LookupError):
    pass


def get_user(user_id: str | None) -> User:
    user = USERS.get(user_id or "")
    if user is None:
        raise AuthorizationError(f"Utilisateur inconnu : {user_id!r}")
    return user


@dataclass
class TicketDraft:
    equipment_id: str
    title: str
    description: str
    priority: str
    requested_by: str
    approval_token: str
    expires_at: int


_SEED_EQUIPMENT = [
    ("P-101", "Pompe centrifuge P-101", "pompe", "Station de pompage A", "en service"),
    ("P-102", "Pompe centrifuge P-102", "pompe", "Station de pompage A", "surveillance"),
    ("C-201", "Compresseur à vis C-201", "compresseur", "Salle des compresseurs", "en service"),
    ("C-202", "Compresseur à vis C-202", "compresseur", "Salle des compresseurs", "à l'arrêt"),
]
_SEED_INTERVENTIONS = [
    ("P-101", "2026-09-14", "préventive", "tech.amine", "Remplacement de la garniture mécanique, contrôle de l'alignement."),
    ("P-101", "2026-11-02", "inspection", "tech.amine", "Vibrations légèrement élevées côté palier accouplement (4,1 mm/s)."),
    ("P-102", "2026-10-21", "corrective", "resp.salma", "Voyant orange « température palier » : graissage du palier, retour à la normale."),
    ("P-102", "2026-12-03", "inspection", "tech.amine", "Fuite goutte-à-goutte au presse-étoupe, à surveiller."),
    ("C-201", "2026-08-30", "préventive", "tech.amine", "Vidange huile et remplacement du filtre séparateur."),
    ("C-201", "2026-11-18", "inspection", "resp.salma", "Pression de refoulement stable (7,8 bar)."),
    ("C-202", "2026-12-08", "corrective", "resp.salma", "Arrêt sur alarme haute température huile ; ventilateur du refroidisseur à contrôler."),
]
_SEED_TICKETS = [
    ("P-102", "Surveiller la fuite au presse-étoupe", "Fuite goutte-à-goutte constatée le 03/12, contrôle hebdomadaire.", "normale", "tech.amine"),
    ("C-202", "Contrôler le ventilateur du refroidisseur d'huile", "Arrêt sur alarme haute température huile le 08/12.", "haute", "resp.salma"),
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class MaintenanceService:
    def __init__(self, db_path: str | Path | None = None, secret: str | None = None,
                 approval_ttl: int = 900):
        db = str(db_path or settings.maintenance_db)
        if db != ":memory:" and not Path(db).is_absolute():
            db = str(ROOT_DIR / db)
        self.db_path = db
        self._secret = (secret or settings.approval_secret).encode()
        self.approval_ttl = approval_ttl
        self._lock = threading.Lock()
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_db()

    # ------------------------------------------------------------------ base
    def _init_db(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript("""
                CREATE TABLE IF NOT EXISTS equipment (
                    id TEXT PRIMARY KEY, name TEXT, family TEXT, location TEXT, status TEXT);
                CREATE TABLE IF NOT EXISTS interventions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, equipment_id TEXT, date TEXT,
                    type TEXT, technician TEXT, summary TEXT);
                CREATE TABLE IF NOT EXISTS tickets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, equipment_id TEXT, title TEXT,
                    description TEXT, priority TEXT, status TEXT, created_by TEXT,
                    approved_by TEXT, created_at TEXT, idempotency_key TEXT UNIQUE);
                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, user_id TEXT,
                    action TEXT, target TEXT, outcome TEXT);
            """)
            if self._conn.execute("SELECT count(*) FROM equipment").fetchone()[0] == 0:
                self._conn.executemany("INSERT INTO equipment VALUES (?,?,?,?,?)", _SEED_EQUIPMENT)
                self._conn.executemany(
                    "INSERT INTO interventions (equipment_id,date,type,technician,summary) "
                    "VALUES (?,?,?,?,?)", _SEED_INTERVENTIONS)
                for eq, title, desc, prio, user in _SEED_TICKETS:
                    self._conn.execute(
                        "INSERT INTO tickets (equipment_id,title,description,priority,status,"
                        "created_by,approved_by,created_at,idempotency_key) VALUES (?,?,?,?,?,?,?,?,?)",
                        (eq, title, desc, prio, "ouvert", user, user, "2026-12-08T09:00:00+00:00",
                         self._content_key(eq, title, desc, prio)))

    def _audit(self, user_id: str, action: str, target: str, outcome: str) -> None:
        """Journalisation minimale : métadonnées uniquement, jamais le contenu brut."""
        with self._lock, self._conn:
            self._conn.execute("INSERT INTO audit (at,user_id,action,target,outcome) VALUES (?,?,?,?,?)",
                               (_now_iso(), user_id, action, target, outcome))

    def _rows(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def _require_equipment(self, equipment_id: str) -> dict:
        rows = self._rows("SELECT * FROM equipment WHERE id = ?", (equipment_id,))
        if not rows:
            raise NotFoundError(f"Équipement inconnu : {equipment_id}")
        return rows[0]

    # --------------------------------------------------------------- lecture
    def list_equipment(self, user_id: str) -> list[dict]:
        get_user(user_id)
        eqs = self._rows("SELECT * FROM equipment ORDER BY id")
        open_counts = {r["equipment_id"]: r["n"] for r in self._rows(
            "SELECT equipment_id, count(*) AS n FROM tickets WHERE status='ouvert' GROUP BY 1")}
        for e in eqs:
            e["open_tickets"] = open_counts.get(e["id"], 0)
        return eqs

    def get_equipment_history(self, user_id: str, equipment_id: str) -> dict:
        get_user(user_id)
        eq = self._require_equipment(equipment_id)
        hist = self._rows("SELECT date,type,technician,summary FROM interventions "
                          "WHERE equipment_id = ? ORDER BY date DESC", (equipment_id,))
        self._audit(user_id, "get_equipment_history", equipment_id, "ok")
        return {"equipment": eq, "interventions": hist}

    def get_open_tickets(self, user_id: str, equipment_id: str) -> list[dict]:
        get_user(user_id)
        self._require_equipment(equipment_id)
        self._audit(user_id, "get_open_tickets", equipment_id, "ok")
        return self._rows("SELECT id,equipment_id,title,description,priority,status,created_by,"
                          "created_at FROM tickets WHERE equipment_id = ? AND status='ouvert' "
                          "ORDER BY id DESC", (equipment_id,))

    # ------------------------------------------------------------ approbation
    @staticmethod
    def _content_key(equipment_id: str, title: str, description: str, priority: str) -> str:
        payload = json.dumps([equipment_id, title.strip(), description.strip(), priority],
                             ensure_ascii=False)
        return hashlib.sha256(payload.encode()).hexdigest()

    def _sign(self, user_id: str, content_key: str, expires_at: int) -> str:
        msg = f"{user_id}|{content_key}|{expires_at}".encode()
        return hmac.new(self._secret, msg, hashlib.sha256).hexdigest()

    def draft_ticket(self, user_id: str, equipment_id: str, title: str, description: str,
                     priority: str = "normale") -> TicketDraft:
        user = get_user(user_id)
        if not user.can_create_ticket:
            self._audit(user_id, "draft_ticket", equipment_id, "refusé")
            raise AuthorizationError(f"Le rôle « {user.role} » ne peut pas créer de ticket.")
        self._require_equipment(equipment_id)
        title, description = title.strip(), description.strip()
        if not title or not description:
            raise ValueError("Titre et description sont obligatoires.")
        if priority not in PRIORITIES:
            raise ValueError(f"Priorité invalide : {priority}")
        expires_at = int(time.time()) + self.approval_ttl
        key = self._content_key(equipment_id, title, description, priority)
        token = f"{expires_at}.{self._sign(user.id, key, expires_at)}"
        return TicketDraft(equipment_id, title, description, priority, user.id, token, expires_at)

    def create_ticket(self, user_id: str, equipment_id: str, title: str, description: str,
                      approval_token: str, priority: str = "normale") -> dict:
        """Crée le ticket si et seulement si le jeton correspond à CE contenu et à CET utilisateur."""
        user = get_user(user_id)
        if not user.can_create_ticket:
            self._audit(user_id, "create_ticket", equipment_id, "refusé")
            raise AuthorizationError(f"Le rôle « {user.role} » ne peut pas créer de ticket.")
        self._require_equipment(equipment_id)
        title, description = title.strip(), description.strip()
        key = self._content_key(equipment_id, title, description, priority)
        try:
            exp_str, sig = (approval_token or "").split(".", 1)
            expires_at = int(exp_str)
        except ValueError:
            self._audit(user_id, "create_ticket", equipment_id, "jeton invalide")
            raise ApprovalError("Jeton d'approbation absent ou mal formé.") from None
        if not hmac.compare_digest(sig, self._sign(user.id, key, expires_at)):
            self._audit(user_id, "create_ticket", equipment_id, "jeton invalide")
            raise ApprovalError("L'approbation ne correspond pas à ce contenu ou à cet utilisateur : "
                                "une nouvelle validation est nécessaire.")
        if time.time() > expires_at:
            self._audit(user_id, "create_ticket", equipment_id, "jeton expiré")
            raise ApprovalError("Approbation expirée : merci de valider à nouveau le brouillon.")

        with self._lock, self._conn:
            existing = self._conn.execute("SELECT * FROM tickets WHERE idempotency_key = ?",
                                          (key,)).fetchone()
            if existing:
                ticket, duplicate = dict(existing), True
            else:
                cur = self._conn.execute(
                    "INSERT INTO tickets (equipment_id,title,description,priority,status,created_by,"
                    "approved_by,created_at,idempotency_key) VALUES (?,?,?,?,?,?,?,?,?)",
                    (equipment_id, title, description, priority, "ouvert", user.id, user.id,
                     _now_iso(), key))
                ticket = dict(self._conn.execute("SELECT * FROM tickets WHERE id = ?",
                                                 (cur.lastrowid,)).fetchone())
                duplicate = False
        self._audit(user_id, "create_ticket", equipment_id, "doublon" if duplicate else "créé")
        ticket.pop("idempotency_key", None)
        return {"ticket": ticket, "duplicate": duplicate}

    def audit_log(self, limit: int = 50) -> list[dict]:
        return self._rows("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))


def draft_to_dict(d: TicketDraft) -> dict:
    return asdict(d)

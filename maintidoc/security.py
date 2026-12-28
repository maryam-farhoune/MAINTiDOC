"""Authentification par clé d'API, rôles et limitation de débit.

`API_KEYS` contient seulement l'empreinte des clés : `nom:role:sha256,nom:role:sha256`.
Créer une clé :  python scripts/create_key.py amina responsable
Sans clé configurée, l'API refuse tout (fermé par défaut).
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque

from .config import settings
from .maintenance.repository import Utilisateur

ROLES = ("technicien", "responsable")


def empreinte(cle: str) -> str:
    return hashlib.sha256(cle.encode()).hexdigest()


def creer_cle(nom: str, role: str) -> tuple[str, str]:
    """Retourne (clé à transmettre une seule fois, entrée à mettre dans API_KEYS)."""
    if role not in ROLES or not nom or any(c in nom for c in ":,= \n"):
        raise ValueError("rôle : technicien ou responsable ; nom sans espace ni « : , = »")
    cle = "md_" + secrets.token_urlsafe(32)   # 256 bits : un simple SHA-256 suffit
    return cle, f"{nom}:{role}:{empreinte(cle)}"


def lire_cles(brut: str) -> dict[str, Utilisateur]:
    cles = {}
    for entree in filter(None, (x.strip() for x in brut.split(","))):
        try:
            nom, role, h = entree.split(":")
        except ValueError:
            raise ValueError("API_KEYS : format attendu nom:role:sha256") from None
        if role not in ROLES or len(h) != 64 or not nom:
            raise ValueError(f"API_KEYS : entrée invalide pour « {nom} »")
        cles[h.lower()] = Utilisateur(nom, role)
    return cles


def identifier(cle: str | None, brut: str | None = None) -> Utilisateur | None:
    if not cle:
        return None
    h, trouve = empreinte(cle), None
    for connue, u in lire_cles(settings.api_keys if brut is None else brut).items():
        if hmac.compare_digest(h, connue):
            trouve = u
    return trouve


class LimiteurDebit:
    """Fenêtre glissante en mémoire, par utilisateur (suffisant pour un seul processus)."""

    def __init__(self, maximum: int, fenetre_s: float = 60.0):
        self.maximum, self.fenetre = maximum, fenetre_s
        self._appels: dict[str, deque] = defaultdict(deque)
        self._verrou = threading.Lock()

    def attente(self, qui: str) -> float:
        """0 si l'appel est accepté, sinon le nombre de secondes à attendre."""
        t = time.monotonic()
        with self._verrou:
            q = self._appels[qui]
            while q and t - q[0] >= self.fenetre:
                q.popleft()
            if len(q) >= self.maximum:
                return self.fenetre - (t - q[0])
            q.append(t)
            return 0.0

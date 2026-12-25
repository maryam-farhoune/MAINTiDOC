"""Liaison d'un compte de messagerie à une identité applicative (étape 4).

1. Dans l'interface web, l'utilisateur connecté demande un code (API `/api/messaging/link-code`).
2. Il envoie `/start <code>` au bot. Le code est signé (HMAC) sur l'identité et une échéance
   de 10 minutes : le bot le vérifie sans faire confiance à ce que l'utilisateur affirme.
3. Le bot enregistre « identifiant Telegram -> identité » dans un fichier côté serveur.
Un compte Telegram non lié ne peut rien faire d'autre que /start.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import time
from pathlib import Path

from ..config import ROOT_DIR, settings
from ..maintenance.service import USERS

CODE_TTL = 600


def _sign(payload: str) -> str:
    mac = hmac.new(settings.approval_secret.encode(), f"link|{payload}".encode(), hashlib.sha256)
    return base64.urlsafe_b64encode(mac.digest()[:9]).decode()


def make_link_code(user_id: str, now: float | None = None) -> str:
    if user_id not in USERS:
        raise ValueError("Identité inconnue.")
    exp = int((time.time() if now is None else now) + CODE_TTL)
    payload = f"{user_id}.{exp}"
    return f"{payload}.{_sign(payload)}"


def verify_link_code(code: str, now: float | None = None) -> str | None:
    try:
        user_id, exp, sig = code.strip().rsplit(".", 2)
        exp_i = int(exp)
    except ValueError:
        return None
    if not hmac.compare_digest(sig, _sign(f"{user_id}.{exp}")):
        return None
    if (time.time() if now is None else now) > exp_i or user_id not in USERS:
        return None
    return user_id


class AccountRegistry:
    """Correspondance messagerie -> identité, persistée en JSON."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or ROOT_DIR / "data" / "bot_accounts.json")
        self._lock = threading.Lock()
        self._data: dict[str, str] = json.loads(self.path.read_text()) if self.path.exists() else {}

    def get(self, chat_user_id: int | str) -> str | None:
        return self._data.get(str(chat_user_id))

    def link(self, chat_user_id: int | str, user_id: str) -> None:
        with self._lock:
            self._data[str(chat_user_id)] = user_id
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._data, indent=2))

    def unlink(self, chat_user_id: int | str) -> None:
        with self._lock:
            self._data.pop(str(chat_user_id), None)
            self.path.write_text(json.dumps(self._data, indent=2))

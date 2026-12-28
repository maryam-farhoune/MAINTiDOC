"""Bot Telegram : questions, photos, historique et approbation des tickets.

Le bot n'a aucun droit propre : chaque compte Telegram autorisé est relié à SA clé d'API
(`TELEGRAM_UTILISATEURS=123456=md_xxx,987654=md_yyy`), donc l'API applique le bon rôle.

Lancer :  python -m maintidoc.bot.telegram_bot
"""
from __future__ import annotations

import logging

import httpx
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

from ..config import settings

log = logging.getLogger(__name__)
LIMITE = 4000   # Telegram : 4096 caractères par message
AIDE = ("Je suis MaintiDoc.\n• Pose une question sur un manuel.\n• Envoie une photo d'équipement (avec une légende si tu veux).\n"
        "• /historique PC-920 : dernières interventions.\n• « Crée un ticket pour PC-920 : … »\n• /tickets : tickets en attente.\n\n"
        "Aide documentaire uniquement : respecte toujours les consignes de sécurité du site.")


def lire_utilisateurs(brut: str) -> dict[int, str]:
    out = {}
    for e in filter(None, (x.strip() for x in brut.split(","))):
        ident, _, cle = e.partition("=")
        if not ident.strip().isdigit() or not cle.strip():
            raise ValueError("TELEGRAM_UTILISATEURS : format attendu identifiant=clé")
        out[int(ident)] = cle.strip()
    return out


class ErreurAPI(Exception):
    """Message affichable à l'utilisateur."""


class ClientAPI:
    def __init__(self, url: str = settings.api_url, transport: httpx.AsyncBaseTransport | None = None):
        self.http = httpx.AsyncClient(base_url=url, timeout=300, transport=transport)

    async def appeler(self, methode: str, chemin: str, cle: str, **k):
        try:
            r = await self.http.request(methode, chemin, headers={"X-API-Key": cle}, **k)
        except httpx.HTTPError as exc:
            log.warning("API injoignable : %s", type(exc).__name__)
            raise ErreurAPI("Service momentanément indisponible.") from exc
        if r.is_success:
            return r.json()
        detail = r.json().get("detail") if "json" in r.headers.get("content-type", "") else None
        raise ErreurAPI(detail if isinstance(detail, str) else f"Erreur {r.status_code}.")


def mettre_en_forme(r: dict) -> str:
    t = r.get("reponse") or "Pas de réponse."
    rag = r.get("rag") or {}
    cites = [s for s in rag.get("sources", []) if s["n"] in rag.get("citees", [])]
    if cites:
        t = t[:LIMITE - 800] + "\n\nSources :\n" + "\n".join(f"[S{s['n']}] {s['document']}, p. {s['page']}" for s in cites[:8])
    return t[:LIMITE]


class Bot:
    def __init__(self, utilisateurs: dict[int, str], api: ClientAPI):
        self.utilisateurs, self.api = utilisateurs, api

    async def _cle(self, update: Update) -> str | None:
        u = update.effective_user
        cle = self.utilisateurs.get(u.id) if u else None
        if cle is None and update.effective_message:
            await update.effective_message.reply_text(
                f"Compte non autorisé. Donne cet identifiant à ton responsable : {u.id if u else '?'}")
        return cle

    async def _repondre(self, update: Update, methode: str, chemin: str, forme, **k) -> None:
        cle = await self._cle(update)
        if cle is None:
            return
        await update.effective_chat.send_action(ChatAction.TYPING)
        try:
            texte = forme(await self.api.appeler(methode, chemin, cle, **k))
        except ErreurAPI as exc:
            texte = f"⚠️ {exc}"
        await update.effective_message.reply_text(texte)

    async def aide(self, update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        if await self._cle(update):
            await update.effective_message.reply_text(AIDE)

    async def question(self, update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        await self._repondre(update, "POST", "/questions", mettre_en_forme,
                             json={"question": update.effective_message.text[:2000], "canal": "telegram"})

    async def photo(self, update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        if await self._cle(update) is None:    # ne rien télécharger pour un inconnu
            return
        m = update.effective_message
        contenu = bytes(await (await m.photo[-1].get_file()).download_as_bytearray())

        def forme(r):
            a = r.get("analyse") or {}
            vu = f"📷 {a.get('equipement', '?')}" + (f" — {', '.join(a['anomalies'])}" if a.get("anomalies") else "")
            return f"{vu}\n\n{mettre_en_forme(r)}"[:LIMITE]
        await self._repondre(update, "POST", "/photos", forme, files={"photo": ("photo.jpg", contenu, "image/jpeg")},
                             data={"question": (m.caption or "")[:2000]})

    async def historique(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        code = (ctx.args or [""])[0]
        if not code.replace("-", "").isalnum() or len(code) > 20:
            await update.effective_message.reply_text("Exemple : /historique PC-920")
            return
        await self._repondre(update, "GET", f"/equipements/{code}/historique", lambda ls: "\n".join(
            f"{l['date']} — {l['type']} : {l['description']}" for l in ls)[:LIMITE] or "Aucune intervention enregistrée.")

    async def tickets(self, update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        cle = await self._cle(update)
        if cle is None:
            return
        m = update.effective_message
        try:
            moi = await self.api.appeler("GET", "/moi", cle)
            liste = await self.api.appeler("GET", "/tickets", cle, params={"statut": "en_attente"})
        except ErreurAPI as exc:
            await m.reply_text(f"⚠️ {exc}")
            return
        if not liste:
            await m.reply_text("Aucun ticket en attente.")
        for t in liste[:10]:
            clavier = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Approuver", callback_data=f"ok:{t['id']}"),
                                             InlineKeyboardButton("❌ Rejeter", callback_data=f"non:{t['id']}")]])
            await m.reply_text(f"#{t['id']} {t['equipement']} — {t['titre']}\nPriorité : {t['priorite']} · par {t['demandeur']}\n\n{t['description']}"[:LIMITE],
                               reply_markup=clavier if moi["role"] == "responsable" else None)

    async def decision(self, update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        q = update.callback_query
        await q.answer()
        cle = await self._cle(update)
        if cle is None:
            return
        choix, _, ident = (q.data or "").partition(":")
        if choix not in {"ok", "non"} or not ident.isdigit():
            return
        try:
            t = await self.api.appeler("POST", f"/tickets/{ident}/decision", cle, json={"approuve": choix == "ok"})
            texte = f"Ticket #{t['id']} : {'✅ ouvert' if t['statut'] == 'ouvert' else '❌ rejeté'} par {t['decide_par']}."
        except ErreurAPI as exc:
            texte = f"⚠️ {exc}"
        await q.edit_message_text(texte)

    def application(self, jeton: str) -> Application:
        app = Application.builder().token(jeton).build()
        prive = filters.ChatType.PRIVATE       # jamais dans un groupe
        app.add_handler(CommandHandler(["start", "aide", "help"], self.aide, prive))
        app.add_handler(CommandHandler("historique", self.historique, prive))
        app.add_handler(CommandHandler("tickets", self.tickets, prive))
        app.add_handler(MessageHandler(prive & filters.PHOTO, self.photo))
        app.add_handler(MessageHandler(prive & filters.TEXT & ~filters.COMMAND, self.question))
        app.add_handler(CallbackQueryHandler(self.decision))
        return app


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)   # l'URL Telegram contient le jeton
    if not settings.telegram_token:
        raise SystemExit("TELEGRAM_TOKEN manquant (à créer avec @BotFather)")
    utilisateurs = lire_utilisateurs(settings.telegram_utilisateurs)
    if not utilisateurs:
        log.warning("Aucun compte autorisé : le bot donnera seulement leur identifiant aux utilisateurs")
    Bot(utilisateurs, ClientAPI()).application(settings.telegram_token).run_polling()


if __name__ == "__main__":
    main()

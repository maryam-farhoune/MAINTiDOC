"""Bot Telegram MaintiDoc (python-telegram-bot), relié à l'API FastAPI (livrable L4.1).

Lancer :  TELEGRAM_BOT_TOKEN=... MAINTIDOC_API_URL=http://localhost:8000 \\
          python -m maintidoc.bot.telegram_bot
Le jeton du bot vient de @BotFather et reste dans .env (jamais dans le code).
"""
from __future__ import annotations

import asyncio
import logging
import os

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes,
                          MessageHandler, filters)

from .linking import AccountRegistry
from .service import ApiClient, BotService, Reply

log = logging.getLogger("maintidoc.bot")
COMMANDS = ["start", "help", "ask", "analyze", "history", "tickets", "create_ticket", "approve", "cancel"]


def _markup(reply: Reply):
    if not reply.buttons:
        return None
    return InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data=data)
                                  for label, data in reply.buttons]])


def build_application(token: str, service: BotService) -> Application:
    async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        msg = update.effective_message
        reply = await asyncio.to_thread(service.handle, update.effective_user.id, msg.text or "")
        await msg.reply_text(reply.text, reply_markup=_markup(reply))

    async def on_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        msg = update.effective_message
        f = await msg.photo[-1].get_file()          # plus grande résolution
        data = bytes(await f.download_as_bytearray())
        await msg.reply_text("Analyse de la photo en cours…")
        reply = await asyncio.to_thread(service.handle, update.effective_user.id, msg.caption or "", data)
        await msg.reply_text(reply.text, reply_markup=_markup(reply))

    async def on_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        await q.answer()
        reply = await asyncio.to_thread(service.decide, update.effective_user.id, q.data)
        await q.edit_message_reply_markup(None)     # un brouillon ne s'approuve qu'une fois
        await q.message.reply_text(reply.text)

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler(COMMANDS, on_text))
    app.add_handler(MessageHandler(filters.PHOTO, on_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(CallbackQueryHandler(on_button, pattern="^(approve|cancel)$"))
    return app


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN manquant (voir .env.example).")
    service = BotService(ApiClient(os.environ.get("MAINTIDOC_API_URL", "http://localhost:8000")),
                         AccountRegistry())
    build_application(token, service).run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()

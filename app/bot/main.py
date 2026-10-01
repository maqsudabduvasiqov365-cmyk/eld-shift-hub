import asyncio
import logging

from sqlalchemy import select
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters

from app.config import settings
from app.database import SessionLocal, init_db
from app.models import Member
from app.bot.handlers import (
    active_cases_command,
    callback_handler,
    personal_callback_handler,
    personal_fallback,
    personal_my_cases,
    personal_start,
    personal_summary,
    quick_case,
    start,
    whoami,
)

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
logger = logging.getLogger(__name__)


def build_shared_app() -> Application:
    app = Application.builder().token(settings.telegram_bot_token).build()
    app.add_handler(CommandHandler('start', start))
    app.add_handler(CommandHandler('whoami', whoami))
    app.add_handler(CommandHandler('active', active_cases_command))
    app.add_handler(CallbackQueryHandler(callback_handler))
    app.add_handler(MessageHandler((filters.TEXT & ~filters.COMMAND) | filters.VOICE | filters.PHOTO | filters.Document.ALL, quick_case))
    return app


def build_personal_app(member_id: int, token: str) -> Application:
    app = Application.builder().token(token).build()
    app.bot_data['member_id'] = member_id
    app.add_handler(CommandHandler('start', personal_start))
    app.add_handler(CommandHandler('mycases', personal_my_cases))
    app.add_handler(CommandHandler('summary', personal_summary))
    app.add_handler(CallbackQueryHandler(personal_callback_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, personal_fallback))
    return app


async def run_all():
    init_db()
    if not settings.telegram_bot_token:
        raise RuntimeError('TELEGRAM_BOT_TOKEN is missing. Copy .env.example to .env and add your BotFather token.')

    with SessionLocal() as db:
        members = list(db.execute(select(Member).where(Member.active.is_(True), Member.bot_token != '')).scalars())

    apps: list[Application] = [build_shared_app()]
    apps += [build_personal_app(m.id, m.bot_token) for m in members]

    running: list[Application] = []
    for app in apps:
        try:
            await app.initialize()
            await app.start()
            await app.updater.start_polling(allowed_updates=['message', 'callback_query'])
            running.append(app)
        except Exception:
            logger.exception('Failed to start a bot — check its token.')

    logger.info('Shared Shift Hub bot + %d personal bot(s) running.', len(running) - 1)

    try:
        await asyncio.Event().wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        for app in running:
            await app.updater.stop()
            await app.stop()
            await app.shutdown()


def main():
    asyncio.run(run_all())


if __name__ == '__main__':
    main()

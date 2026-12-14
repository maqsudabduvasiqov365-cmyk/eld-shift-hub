import asyncio
import logging

from sqlalchemy import select
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters

from app.config import settings
from app.database import SessionLocal, init_db
from app.models import Member
from telegram import BotCommand

from app.bot.handlers import (
    active_cases_command,
    callback_handler,
    create_case_command,
    personal_callback_handler,
    personal_fallback,
    personal_my_cases,
    personal_start,
    personal_summary,
    quick_case,
    send_open_case_reminders,
    start,
    whoami,
)

REMINDER_INTERVAL_SECONDS = 3600

SHARED_COMMANDS = [
    BotCommand('create', 'Create a case'),
    BotCommand('active', 'View active cases'),
    BotCommand('start', 'Main menu'),
]

PERSONAL_COMMANDS = [
    BotCommand('mycases', 'My cases'),
    BotCommand('summary', 'Summary'),
    BotCommand('start', 'Main menu'),
]

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
logger = logging.getLogger(__name__)


def build_shared_app() -> Application:
    app = Application.builder().token(settings.telegram_bot_token).build()
    app.add_handler(CommandHandler('start', start))
    app.add_handler(CommandHandler('whoami', whoami))
    app.add_handler(CommandHandler('active', active_cases_command))
    app.add_handler(CommandHandler('create', create_case_command))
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


async def hourly_reminder_loop():
    while True:
        await asyncio.sleep(REMINDER_INTERVAL_SECONDS)
        try:
            await send_open_case_reminders()
        except Exception:
            logger.exception('Hourly case reminder loop failed')


async def run_all():
    init_db()
    if not settings.telegram_bot_token:
        raise RuntimeError('TELEGRAM_BOT_TOKEN is missing. Copy .env.example to .env and add your BotFather token.')

    with SessionLocal() as db:
        members = list(db.execute(select(Member).where(Member.active.is_(True), Member.bot_token != '')).scalars())

    shared_app = build_shared_app()
    personal_apps = [build_personal_app(m.id, m.bot_token) for m in members]
    apps: list[tuple[Application, list[BotCommand]]] = [(shared_app, SHARED_COMMANDS)]
    apps += [(app, PERSONAL_COMMANDS) for app in personal_apps]

    running: list[Application] = []
    for app, commands in apps:
        try:
            await app.initialize()
            await app.bot.set_my_commands(commands)
            await app.start()
            await app.updater.start_polling(allowed_updates=['message', 'callback_query'])
            running.append(app)
        except Exception:
            logger.exception('Failed to start a bot — check its token.')

    logger.info('Shared Shift Hub bot + %d personal bot(s) running.', len(running) - 1)

    reminder_task = asyncio.create_task(hourly_reminder_loop())

    try:
        await asyncio.Event().wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        reminder_task.cancel()
        for app in running:
            await app.updater.stop()
            await app.stop()
            await app.shutdown()


def main():
    asyncio.run(run_all())


if __name__ == '__main__':
    main()

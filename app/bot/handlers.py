import html
import logging
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from telegram import Bot, ReplyKeyboardRemove, Update
from telegram.ext import ContextTypes

from app.config import settings
from app.database import SessionLocal
from app.models import CaseStatus, Member
from app.services.ai import ai_service
from app.services.cases import (
    create_quick_case,
    get_case,
    get_or_create_work_session,
    handover_case,
    list_cases,
    next_shift_name,
    update_case,
)
from app.bot.keyboards import active_cases_type_keyboard, back_keyboard, case_actions, confirm_keyboard, main_menu_keyboard, personal_case_actions, personal_menu_keyboard, shift_keyboard


logger = logging.getLogger(__name__)


def is_work_chat(chat_id: int) -> bool:
    return settings.shared_work_chat_id is not None and chat_id == settings.shared_work_chat_id


STATUS_UZ = {
    'open': 'Ochiq',
    'in_progress': 'Jarayonda',
    'waiting': 'Kutilmoqda',
    'handover': 'Topshirildi',
    'escalated': 'Kuchaytirildi',
    'done': 'Bajarildi',
}
PRIORITY_UZ = {'low': 'Past', 'medium': "O'rta", 'high': 'Yuqori'}
SHIFT_UZ = {'DAY SHIFT': 'Kunduzgi', 'MAIN SHIFT': 'Asosiy', 'NIGHT SHIFT': 'Tungi'}
KIND_UZ = {'violation': '🚨 Buzilishlar', 'announcement': "📢 E'lonlar", 'all': "📋 Barcha case'lar"}


def case_line(case) -> str:
    owner = case.owner.name if case.owner else 'Biriktirilmagan'
    driver = html.escape(case.driver_name) if case.driver_name else '—'
    company = html.escape(case.company_name) if case.company_name else '—'
    truck = html.escape(case.truck_number) if case.truck_number else '—'
    risky = case.priority == 'high' and case.status != CaseStatus.DONE.value
    marker = '🔴' if risky else ('📢' if case.entry_type == 'announcement' else '🚨')
    status_uz = STATUS_UZ.get(case.status, case.status)
    priority_uz = PRIORITY_UZ.get(case.priority, case.priority)
    shift_uz = SHIFT_UZ.get(case.shift_name, case.shift_name)
    now = datetime.now(timezone.utc)
    when = case.created_at.strftime('%H:%M')
    when = f'bugun {when}' if case.created_at.date() == now.date() else case.created_at.strftime('%d.%m %H:%M')
    return (
        f'{marker} <b>{case.public_id}</b> • {status_uz} • {priority_uz}\n'
        f'👤 {driver}   🏢 {company}   🚚 {truck}\n'
        f'📋 {html.escape(case.summary)}\n'
        f'🕒 {shift_uz} smena • {html.escape(owner)} • {when}'
    )


def pending_preview_text(parsed: dict) -> str:
    marker = '📢' if parsed.get('entry_type') == 'announcement' else '🚨'
    truck = html.escape(parsed['truck_number']) if parsed.get('truck_number') else '—'
    driver = html.escape(parsed['driver_name']) if parsed.get('driver_name') else '—'
    priority_uz = PRIORITY_UZ.get(parsed.get('priority'), parsed.get('priority'))
    return (
        f"{marker} <b>{html.escape(parsed.get('issue_type') or 'General')}</b> • {priority_uz}\n"
        f'👤 {driver}   🚚 {truck}\n'
        f"📋 {html.escape(parsed.get('summary') or '')}\n\n"
        "Hammasi to'g'rimi?"
    )


# ---------- Shared work account (Shift Hub) ----------
# Two things you can do: check Active Cases, or just describe an issue to Create a Case.
# Reporter name comes from the Telegram profile that confirms the case; only shift is asked at save time.

WELCOME_TEXT = (
    '🚛💼 <b>ELD Work Mode</b> 🛠️\n\n'
    '👋 Got a problem? Just tell me about it — 📝 text, 🎙️ voice note, or 📸 screenshot — '
    'and I\'ll dig in 🔍, help you sort it out 🤝, and log it ✅.'
)


async def send_main_menu(context: ContextTypes.DEFAULT_TYPE, chat_id: int, text: str | None = None):
    await context.bot.send_message(chat_id=chat_id, text=text or WELCOME_TEXT, parse_mode='HTML', reply_markup=main_menu_keyboard())


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not chat or not update.message:
        return
    if is_work_chat(chat.id):
        context.chat_data.pop('awaiting', None)
        context.chat_data.pop('pending_finalize', None)
        ai_service.clear_history(chat.id)
        await update.message.reply_text('Menu updated.', reply_markup=ReplyKeyboardRemove())
        with SessionLocal() as db:
            await refresh_all_pins(db)
        await update.message.reply_text(WELCOME_TEXT, parse_mode='HTML', reply_markup=main_menu_keyboard())
        return
    await update.message.reply_text(
        'This is the shared work bot — use it from the shared work Telegram account during a shift.\nAsk your manager for your own personal bot to check your cases individually.',
    )


async def create_case_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not chat or not update.message or not is_work_chat(chat.id):
        return
    await update.message.reply_text("Muammoni yozing — matn, ovozli xabar yoki skrinshot yuboring.", reply_markup=back_keyboard())


async def whoami(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    chat = update.effective_chat
    if update.message and user and chat:
        await update.message.reply_text(f'User ID: {user.id}\nChat ID: {chat.id}')


async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return
    data = query.data or ''
    chat_id = query.message.chat.id if query.message else 0

    await query.answer()
    with SessionLocal() as db:
        if data == 'menu:main':
            await query.edit_message_text(WELCOME_TEXT, parse_mode='HTML', reply_markup=main_menu_keyboard())
            return

        if data == 'menu:create':
            if not is_work_chat(chat_id):
                return
            await query.edit_message_text("Muammoni yozing — matn, ovozli xabar yoki skrinshot yuboring.", reply_markup=back_keyboard())
            return

        if data == 'menu:active':
            if not is_work_chat(chat_id):
                return
            await query.edit_message_text('Turini tanlang:', reply_markup=active_cases_type_keyboard())
            return

        if data == 'confirm:edit':
            if not is_work_chat(chat_id):
                return
            context.chat_data.pop('pending_confirm', None)
            await query.edit_message_text("Muammoni qayta yozing — tuzatilgan matnni yuboring.", reply_markup=back_keyboard())
            return

        if data == 'confirm:good':
            if not is_work_chat(chat_id):
                return
            pending = context.chat_data.pop('pending_confirm', None)
            if not pending:
                await query.edit_message_text(WELCOME_TEXT, parse_mode='HTML', reply_markup=main_menu_keyboard())
                return
            reporter_name = (query.from_user.full_name if query.from_user else '') or 'Unknown'
            pending['reporter_name'] = reporter_name
            context.chat_data['pending_finalize'] = pending
            context.chat_data['awaiting'] = 'shift'
            await query.edit_message_text(f'Thanks, {html.escape(reporter_name)}. Which shift?', reply_markup=shift_keyboard())
            return

        if data.startswith('activecases:'):
            if not is_work_chat(chat_id):
                return
            kind = data.split(':', 1)[1]
            cases = list_cases(db, entry_type=None if kind == 'all' else kind, active_only=True, limit=40)
            title = KIND_UZ.get(kind, kind)
            if not cases:
                await query.edit_message_text(f"❌ {title} topilmadi.", reply_markup=active_cases_type_keyboard())
                return
            await query.edit_message_text(f'<b>{title}</b>', parse_mode='HTML')
            for c in cases:
                await context.bot.send_message(chat_id=chat_id, text=case_line(c), parse_mode='HTML', reply_markup=case_actions(c.id))
            await send_main_menu(context, chat_id)
            return

        if data.startswith('shift:'):
            if not is_work_chat(chat_id):
                return
            shift_name = data.split(':', 1)[1]
            await finalize_case(context, chat_id, db, shift_name)
            return

        if data.startswith('backcase:'):
            case_id = int(data.split(':', 1)[1])
            case = get_case(db, case_id)
            if not case:
                await query.edit_message_text('Case not found.')
                return
            await query.edit_message_text(case_line(case), parse_mode='HTML', reply_markup=case_actions(case.id))
            return

        if data.startswith(('done:', 'handover:', 'view:')):
            case_id = int(data.split(':', 1)[1])
            case = get_case(db, case_id)
            if not case:
                await query.edit_message_text('Case not found.')
                return
            if data.startswith('done:'):
                update_case(db, case, status=CaseStatus.DONE.value, note='Marked finished from Telegram.')
                await query.edit_message_text(f'✅ {case.public_id} marked Finished.')
                await refresh_all_pins(db)
            elif data.startswith('handover:'):
                target = next_shift_name(case.shift_name)
                case = handover_case(db, case, actor_id=None, next_shift=target, note='Sent from Telegram.')
                await query.edit_message_text(f'🔄 {case.public_id} handed over to {target}.')
                await notify_shift(db, target, f'🔔 <b>New handover case</b>\n\n{case_line(case)}')
                await refresh_all_pins(db)
            else:
                events = '\n'.join(f'• {e.created_at:%m/%d %H:%M} — {html.escape(e.note[:180])}' for e in case.events[-6:])
                await query.edit_message_text(
                    f'{case_line(case)}\n\n<b>Recent history</b>\n{events or "No history"}',
                    parse_mode='HTML',
                    reply_markup=back_keyboard(f'backcase:{case.id}'),
                )


async def save_telegram_file(context, file_id: str, suffix: str) -> str:
    tg_file = await context.bot.get_file(file_id)
    path = settings.uploads_dir / f'{uuid4().hex}{suffix}'
    await tg_file.download_to_drive(custom_path=str(path))
    return str(path)


async def run_case_query(context: ContextTypes.DEFAULT_TYPE, chat_id: int, db, scope: str | None, value: str | None):
    if scope == 'driver' and value:
        cases = list_cases(db, driver_name=value, active_only=True, limit=20)
        title = f"{value} uchun case'lar"
    elif scope == 'truck' and value:
        cases = list_cases(db, truck_number=value, active_only=True, limit=20)
        title = f"🚚{value} uchun case'lar"
    elif scope == 'done':
        cases = list_cases(db, status=CaseStatus.DONE.value, limit=20)
        title = "Bajarilgan case'lar"
    elif scope == 'announcements':
        cases = list_cases(db, entry_type='announcement', active_only=True, limit=20)
        title = "📢 E'lonlar"
    else:
        cases = list_cases(db, active_only=True, limit=40)
        title = "Faol case'lar"

    if not cases:
        await context.bot.send_message(chat_id=chat_id, text=f'❌ {title} topilmadi.', reply_markup=main_menu_keyboard())
        return
    await context.bot.send_message(chat_id=chat_id, text=f'<b>{html.escape(title)}</b>', parse_mode='HTML', reply_markup=main_menu_keyboard())
    if scope in (None, 'active'):
        violations = [c for c in cases if c.entry_type != 'announcement']
        announcements = [c for c in cases if c.entry_type == 'announcement']
        if violations:
            await context.bot.send_message(chat_id=chat_id, text='🚨 <b>Buzilishlar</b>', parse_mode='HTML')
            for c in violations:
                await context.bot.send_message(chat_id=chat_id, text=case_line(c), parse_mode='HTML', reply_markup=case_actions(c.id))
        if announcements:
            await context.bot.send_message(chat_id=chat_id, text="📢 <b>E'lonlar</b>", parse_mode='HTML')
            for c in announcements:
                await context.bot.send_message(chat_id=chat_id, text=case_line(c), parse_mode='HTML', reply_markup=case_actions(c.id))
    else:
        for c in cases:
            await context.bot.send_message(chat_id=chat_id, text=case_line(c), parse_mode='HTML', reply_markup=case_actions(c.id))


def build_active_cases_text(db) -> str:
    cases = list_cases(db, active_only=True, limit=40)
    violations = [c for c in cases if c.entry_type != 'announcement']
    announcements = [c for c in cases if c.entry_type == 'announcement']

    lines = ['📌 <b>Active Cases</b>']
    if not cases:
        lines.append("\n✅ Hozircha active case yo'q.")
    else:
        if violations:
            lines.append("\n🚨 <b>Buzilishlar</b>")
            for c in violations:
                lines.append(f'• <b>{c.public_id}</b> ({PRIORITY_UZ.get(c.priority, c.priority)}) — {html.escape(c.summary[:70])}')
        if announcements:
            lines.append("\n📢 <b>E'lonlar</b>")
            for c in announcements:
                lines.append(f'• <b>{c.public_id}</b> — {html.escape(c.summary[:70])}')
    lines.append('\n🗂️ To\'liq ro\'yxat va amallar uchun "Active Cases" tugmasini bosing.')
    return '\n'.join(lines)


async def _pin_summary(bot: Bot, chat_id: int, text: str, existing_message_id: int | None, save_message_id) -> None:
    if existing_message_id:
        try:
            await bot.edit_message_text(chat_id=chat_id, message_id=existing_message_id, text=text, parse_mode='HTML')
            return
        except Exception:
            pass
    try:
        msg = await bot.send_message(chat_id=chat_id, text=text, parse_mode='HTML')
        await bot.pin_chat_message(chat_id=chat_id, message_id=msg.message_id, disable_notification=True)
        save_message_id(msg.message_id)
    except Exception:
        pass


async def refresh_all_pins(db) -> None:
    text = build_active_cases_text(db)

    if settings.telegram_bot_token and settings.shared_work_chat_id:
        work = get_or_create_work_session(db, settings.shared_work_chat_id)
        shared_bot = Bot(token=settings.telegram_bot_token)

        def save_work_pin(message_id: int, work=work):
            work.pinned_message_id = message_id
            db.add(work)
            db.commit()

        await _pin_summary(shared_bot, settings.shared_work_chat_id, text, work.pinned_message_id, save_work_pin)

    members = list(db.execute(
        select(Member).where(Member.active.is_(True), Member.bot_token != '', Member.personal_chat_id.is_not(None))
    ).scalars())
    for member in members:
        member_bot = Bot(token=member.bot_token)

        def save_member_pin(message_id: int, member=member):
            member.pinned_message_id = message_id
            db.add(member)
            db.commit()

        await _pin_summary(member_bot, member.personal_chat_id, text, member.pinned_message_id, save_member_pin)


REMINDER_HEADER = "⏰ <b>Eslatma</b> — bu case hali ham ochiq, tekshiring: tuzatilgan bo'lsa ✅ Finished bosing."


async def send_open_case_reminders() -> None:
    with SessionLocal() as db:
        cases = list_cases(db, active_only=True, limit=50)
        if not cases:
            return

        if settings.telegram_bot_token and settings.shared_work_chat_id:
            shared_bot = Bot(token=settings.telegram_bot_token)
            try:
                await shared_bot.send_message(chat_id=settings.shared_work_chat_id, text=REMINDER_HEADER, parse_mode='HTML')
                for c in cases:
                    await shared_bot.send_message(chat_id=settings.shared_work_chat_id, text=case_line(c), parse_mode='HTML', reply_markup=case_actions(c.id))
            except Exception:
                logger.exception('Failed to send hourly reminder to shared chat')

        members = list(db.execute(
            select(Member).where(Member.active.is_(True), Member.bot_token != '', Member.personal_chat_id.is_not(None))
        ).scalars())
        for member in members:
            try:
                member_bot = Bot(token=member.bot_token)
                await member_bot.send_message(chat_id=member.personal_chat_id, text=REMINDER_HEADER, parse_mode='HTML')
                for c in cases:
                    await member_bot.send_message(chat_id=member.personal_chat_id, text=case_line(c), parse_mode='HTML', reply_markup=personal_case_actions(c.id))
            except Exception:
                logger.exception('Failed to send hourly reminder to member %s', member.id)


async def finalize_case(context: ContextTypes.DEFAULT_TYPE, chat_id: int, db, shift_name: str):
    pending = context.chat_data.pop('pending_finalize', None)
    context.chat_data.pop('awaiting', None)
    if not pending:
        await send_main_menu(context, chat_id)
        return

    reporter_name = pending['reporter_name']
    member = db.execute(select(Member).where(Member.name.ilike(reporter_name))).scalar_one_or_none()

    case = create_quick_case(
        db,
        raw_input=pending.get('transcript') or pending['text'],
        owner=member,
        shift_name=shift_name,
        attachment_path=pending.get('attachment_path'),
        parsed=pending['parsed'],
    )
    await context.bot.send_message(
        chat_id=chat_id,
        text=f'✅ <b>{case.public_id} saqlandi</b>\n{case_line(case)}',
        parse_mode='HTML',
        reply_markup=case_actions(case.id),
    )
    exclude_id = member.id if member else None
    delivered = await notify_team(db, f"🆕 <b>{html.escape(reporter_name)} yangi case qo'shdi</b>\n\n{case_line(case)}", exclude_member_id=exclude_id)
    if member and member.bot_token and member.personal_chat_id:
        confirm = f"✅ <b>{case.public_id} saqlandi</b> — {delivered} ta hamkasbga yetkazildi.\n\n{case_line(case)}"
        await _send_to_members([member], confirm)
    await refresh_all_pins(db)
    ai_service.clear_history(chat_id)
    await send_main_menu(context, chat_id)


async def quick_case(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    msg = update.message
    if not chat or not msg or not is_work_chat(chat.id):
        return

    awaiting = context.chat_data.get('awaiting')
    if awaiting == 'shift':
        await msg.reply_text('Please tap a shift button above to finish saving.')
        return

    text = msg.text or msg.caption or ''

    attachment_path = None
    is_image = False
    is_document = False

    if msg.voice:
        attachment_path = await save_telegram_file(context, msg.voice.file_id, '.ogg')
        transcript = ai_service.transcribe(attachment_path)
        text = transcript or 'Voice note received; transcription unavailable.'
    elif msg.photo:
        photo = msg.photo[-1]
        attachment_path = await save_telegram_file(context, photo.file_id, '.jpg')
        text = text or 'Screenshot/photo received for ELD support review.'
        is_image = True
    elif msg.document:
        suffix = Path(msg.document.file_name or 'file.bin').suffix or '.bin'
        attachment_path = await save_telegram_file(context, msg.document.file_id, suffix)
        text = text or f'Attachment received: {msg.document.file_name or "document"}'
        is_document = True

    with SessionLocal() as db:
        if is_document:
            parsed = ai_service.parse_case(text, attachment_path if attachment_path.lower().endswith(('.png', '.jpg', '.jpeg', '.webp')) else None)
            context.chat_data['pending_confirm'] = {'text': text, 'attachment_path': attachment_path, 'parsed': parsed}
            await msg.reply_text(pending_preview_text(parsed), parse_mode='HTML', reply_markup=confirm_keyboard())
            return

        result = ai_service.chat_turn(chat.id, text, image_path=attachment_path if is_image else None)

        if result.get('intent') == 'query':
            await msg.reply_text(result['reply'], reply_markup=main_menu_keyboard())
            await run_case_query(context, chat.id, db, result.get('query_scope'), result.get('query_value'))
            return

        if result.get('ready_to_log'):
            context.chat_data['pending_confirm'] = {
                'text': text,
                'transcript': result.get('transcript'),
                'attachment_path': attachment_path,
                'parsed': result,
            }
            await msg.reply_text(pending_preview_text(result), parse_mode='HTML', reply_markup=confirm_keyboard())
            return

        await msg.reply_text(result['reply'], reply_markup=main_menu_keyboard())


async def active_cases_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not chat or not update.message or not is_work_chat(chat.id):
        return
    with SessionLocal() as db:
        cases = list_cases(db, active_only=True, limit=40)
        if not cases:
            await update.message.reply_text('✅ No active cases.', reply_markup=main_menu_keyboard())
            return
        violations = [c for c in cases if c.entry_type != 'announcement']
        announcements = [c for c in cases if c.entry_type == 'announcement']
        await update.message.reply_text('<b>Active cases</b>', parse_mode='HTML', reply_markup=main_menu_keyboard())
        if violations:
            await update.message.reply_text('🚨 <b>Violations</b>', parse_mode='HTML')
            for c in violations:
                await update.message.reply_text(case_line(c), parse_mode='HTML', reply_markup=case_actions(c.id))
        if announcements:
            await update.message.reply_text('📢 <b>Announcements</b>', parse_mode='HTML')
            for c in announcements:
                await update.message.reply_text(case_line(c), parse_mode='HTML', reply_markup=case_actions(c.id))


async def notify_shift(db, shift_name: str, message: str, exclude_member_id: int | None = None) -> int:
    members = list(db.execute(
        select(Member).where(Member.shift_name == shift_name, Member.active.is_(True), Member.bot_token != '', Member.personal_chat_id.is_not(None))
    ).scalars())
    return await _send_to_members(members, message, exclude_member_id)


async def notify_team(db, message: str, exclude_member_id: int | None = None) -> int:
    members = list(db.execute(
        select(Member).where(Member.active.is_(True), Member.bot_token != '', Member.personal_chat_id.is_not(None))
    ).scalars())
    return await _send_to_members(members, message, exclude_member_id)


async def _send_to_members(members: list[Member], message: str, exclude_member_id: int | None = None) -> int:
    sent = 0
    for member in members:
        if member.id == exclude_member_id:
            continue
        try:
            await Bot(token=member.bot_token).send_message(chat_id=member.personal_chat_id, text=message, parse_mode='HTML')
            sent += 1
        except Exception:
            pass
    return sent


# ---------- Personal bots (one per member) ----------
# Menu: My Cases, Active Cases (everyone's, split Violation/Announcement), Summary.

def personal_member(context: ContextTypes.DEFAULT_TYPE, db) -> Member | None:
    member_id = context.application.bot_data.get('member_id')
    return db.get(Member, member_id) if member_id else None


async def send_personal_menu(context: ContextTypes.DEFAULT_TYPE, chat_id: int, member_name: str, text: str | None = None):
    default_text = f'👋 Hi {html.escape(member_name)}! Check your cases or browse the team\'s active cases anytime.'
    await context.bot.send_message(chat_id=chat_id, text=text or default_text, parse_mode='HTML', reply_markup=personal_menu_keyboard())


async def personal_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not chat or not update.message:
        return
    with SessionLocal() as db:
        member = personal_member(context, db)
        if not member:
            await update.message.reply_text('This bot is not linked to a member profile yet.')
            return
        member.personal_chat_id = chat.id
        db.add(member)
        db.commit()
        await update.message.reply_text('Menu updated.', reply_markup=ReplyKeyboardRemove())
        await refresh_all_pins(db)
        await send_personal_menu(context, chat.id, member.name)


async def personal_my_cases_list(context: ContextTypes.DEFAULT_TYPE, chat_id: int, db, member: Member):
    cases = list_cases(db, owner_id=member.id, active_only=True, limit=20)
    if not cases:
        await context.bot.send_message(chat_id=chat_id, text='✅ No active cases.', reply_markup=personal_menu_keyboard())
        return
    await context.bot.send_message(chat_id=chat_id, text='<b>My Active Cases</b>', parse_mode='HTML')
    for c in cases:
        await context.bot.send_message(chat_id=chat_id, text=case_line(c), parse_mode='HTML', reply_markup=personal_case_actions(c.id))
    await send_personal_menu(context, chat_id, member.name)


async def personal_summary_text(db, member: Member) -> str:
    cases = list_cases(db, owner_id=member.id, limit=200)
    active = [c for c in cases if c.status != CaseStatus.DONE.value]
    done = [c for c in cases if c.status == CaseStatus.DONE.value]
    return f'📊 <b>{html.escape(member.name)} Summary</b>\nOpen: {len(active)}\nDone: {len(done)}'


async def personal_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return
    chat_id = query.message.chat.id if query.message else 0
    data = query.data or ''
    await query.answer()
    with SessionLocal() as db:
        member = personal_member(context, db)
        if not member:
            await query.edit_message_text('This bot is not linked to a member profile yet.')
            return

        if data == 'pmenu:main':
            await query.edit_message_text(f'👋 Hi {html.escape(member.name)}!', reply_markup=personal_menu_keyboard())
            return

        if data == 'pmenu:mycases':
            await query.edit_message_text('<b>My Active Cases</b>', parse_mode='HTML')
            await personal_my_cases_list(context, chat_id, db, member)
            return

        if data == 'pmenu:summary':
            await query.edit_message_text(await personal_summary_text(db, member), parse_mode='HTML', reply_markup=personal_menu_keyboard())
            return

        if data == 'pmenu:active':
            await query.edit_message_text('Choose a category:', reply_markup=active_cases_type_keyboard(back_callback='pmenu:main'))
            return

        if data.startswith('activecases:'):
            kind = data.split(':', 1)[1]
            cases = list_cases(db, entry_type=None if kind == 'all' else kind, active_only=True, limit=40)
            title = KIND_UZ.get(kind, kind)
            if not cases:
                await query.edit_message_text(f'❌ {title} topilmadi.', reply_markup=active_cases_type_keyboard(back_callback='pmenu:main'))
                return
            await query.edit_message_text(f'<b>{title}</b>', parse_mode='HTML')
            for c in cases:
                await context.bot.send_message(chat_id=chat_id, text=case_line(c), parse_mode='HTML', reply_markup=personal_case_actions(c.id))
            await send_personal_menu(context, chat_id, member.name)
            return

        if data.startswith('backcase:'):
            case_id = int(data.split(':', 1)[1])
            case = get_case(db, case_id)
            if not case:
                await query.edit_message_text('Case not found.')
                return
            await query.edit_message_text(case_line(case), parse_mode='HTML', reply_markup=personal_case_actions(case.id))
            return

        if data.startswith(('done:', 'view:')):
            case_id = int(data.split(':', 1)[1])
            case = get_case(db, case_id)
            if not case:
                await query.edit_message_text('Case not found.')
                return
            if data.startswith('done:'):
                case = update_case(db, case, actor_id=member.id, status=CaseStatus.DONE.value, note='Marked done from personal bot.')
                await query.edit_message_text(f'✅ {case.public_id} marked Done.')
                await refresh_all_pins(db)
            else:
                events = '\n'.join(f'• {e.created_at:%m/%d %H:%M} — {html.escape(e.note[:180])}' for e in case.events[-6:])
                await query.edit_message_text(
                    f'{case_line(case)}\n\n<b>Recent history</b>\n{events or "No history"}',
                    parse_mode='HTML',
                    reply_markup=back_keyboard(f'backcase:{case.id}'),
                )


async def personal_my_cases(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not chat or not update.message:
        return
    with SessionLocal() as db:
        member = personal_member(context, db)
        if not member:
            await update.message.reply_text('This bot is not linked to a member profile yet.')
            return
        await personal_my_cases_list(context, chat.id, db, member)


async def personal_fallback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await update.message.reply_text(
        'This personal bot is for checking your own cases — it doesn\'t create new ones.\n'
        'To report a new issue, use the shared Shift Hub bot during your shift.',
    )


async def personal_summary(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not chat or not update.message:
        return
    with SessionLocal() as db:
        member = personal_member(context, db)
        if not member:
            await update.message.reply_text('This bot is not linked to a member profile yet.')
            return
        await update.message.reply_text(await personal_summary_text(db, member), parse_mode='HTML')

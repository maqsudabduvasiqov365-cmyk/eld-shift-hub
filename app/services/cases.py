from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models import Case, CaseEvent, CaseStatus, EventType, Member, WorkSession
from app.services.ai import ai_service


def _public_id(db: Session, case: Case) -> str:
    db.flush()
    case.public_id = f'CASE-{1000 + case.id}'
    return case.public_id


def create_quick_case(
    db: Session,
    *,
    raw_input: str,
    owner: Member | None,
    shift_name: str,
    attachment_path: str | None = None,
    parsed: dict | None = None,
) -> Case:
    if parsed is None:
        parsed = ai_service.parse_case(raw_input, attachment_path if attachment_path and attachment_path.lower().endswith(('.png', '.jpg', '.jpeg', '.webp')) else None)
    entry_type = parsed.get('entry_type')
    if entry_type not in ('violation', 'announcement'):
        entry_type = 'violation'
    case = Case(
        public_id=f'temp-{uuid4().hex[:20]}',
        entry_type=entry_type,
        summary=parsed['summary'] or 'Quick case received',
        raw_input=raw_input,
        issue_type=parsed['issue_type'] or 'General',
        truck_number=parsed.get('truck_number'),
        driver_name=parsed.get('driver_name'),
        company_name=parsed.get('company_name'),
        priority=parsed.get('priority') or 'medium',
        status=CaseStatus.OPEN.value,
        source='telegram',
        shift_name=shift_name,
        owner_id=owner.id if owner else None,
        created_by_member_id=owner.id if owner else None,
        attachment_path=attachment_path,
    )
    db.add(case)
    _public_id(db, case)
    db.add(CaseEvent(
        case_id=case.id,
        event_type=EventType.CREATED.value,
        note=f'Quick case created from: {raw_input[:500]}',
        actor_member_id=owner.id if owner else None,
    ))
    db.commit()
    return get_case(db, case.id)


def get_case(db: Session, case_id: int) -> Case | None:
    return db.execute(
        select(Case).options(joinedload(Case.owner), joinedload(Case.events).joinedload(CaseEvent.actor)).where(Case.id == case_id)
    ).unique().scalar_one_or_none()


def get_case_by_public_id(db: Session, public_id: str) -> Case | None:
    normalized = public_id.strip().upper()
    if normalized.isdigit():
        normalized = f'CASE-{normalized}'
    return db.execute(select(Case).options(joinedload(Case.owner)).where(Case.public_id == normalized)).scalar_one_or_none()


def list_cases(db: Session, *, status: str | None = None, owner_id: int | None = None, shift_name: str | None = None, driver_name: str | None = None, truck_number: str | None = None, entry_type: str | None = None, active_only: bool = False, limit: int = 100) -> list[Case]:
    stmt = select(Case).options(joinedload(Case.owner)).order_by(Case.created_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(Case.status == status)
    if owner_id:
        stmt = stmt.where(Case.owner_id == owner_id)
    if shift_name:
        stmt = stmt.where(Case.shift_name == shift_name)
    if driver_name:
        stmt = stmt.where(Case.driver_name.ilike(f'%{driver_name}%'))
    if truck_number:
        stmt = stmt.where(Case.truck_number.ilike(f'%{truck_number}%'))
    if entry_type:
        stmt = stmt.where(Case.entry_type == entry_type)
    if active_only:
        stmt = stmt.where(Case.status != CaseStatus.DONE.value)
    return list(db.execute(stmt).scalars().unique())


def update_case(db: Session, case: Case, *, actor_id: int | None = None, status: str | None = None, priority: str | None = None, owner_id: int | None = None, summary: str | None = None, truck_number: str | None = None, note: str | None = None) -> Case:
    changes: list[str] = []
    if status is not None and status != case.status:
        changes.append(f'Status: {case.status} → {status}')
        case.status = status
        if status == CaseStatus.DONE.value:
            case.closed_at = datetime.now(timezone.utc)
    if priority is not None and priority != case.priority:
        changes.append(f'Priority: {case.priority} → {priority}')
        case.priority = priority
    if owner_id is not None and owner_id != case.owner_id:
        changes.append(f'Owner changed to member #{owner_id}')
        case.owner_id = owner_id
    if summary is not None:
        case.summary = summary
    if truck_number is not None:
        case.truck_number = truck_number or None
    if note or changes:
        db.add(CaseEvent(
            case_id=case.id,
            event_type=EventType.DONE.value if status == CaseStatus.DONE.value else EventType.UPDATE.value,
            note='; '.join(changes + ([note] if note else [])),
            actor_member_id=actor_id,
        ))
    db.add(case)
    db.commit()
    return get_case(db, case.id)


def handover_case(db: Session, case: Case, *, actor_id: int | None, next_shift: str, next_owner_id: int | None = None, note: str = '') -> Case:
    old_shift = case.shift_name
    case.status = CaseStatus.HANDOVER.value
    case.shift_name = next_shift
    if next_owner_id:
        case.owner_id = next_owner_id
    db.add(CaseEvent(
        case_id=case.id,
        event_type=EventType.HANDOVER.value,
        note=f'Handover {old_shift} → {next_shift}. {note}'.strip(),
        actor_member_id=actor_id,
    ))
    db.commit()
    return get_case(db, case.id)


def get_or_create_work_session(db: Session, chat_id: int) -> WorkSession:
    session = db.execute(select(WorkSession).where(WorkSession.chat_id == chat_id)).scalar_one_or_none()
    if not session:
        session = WorkSession(chat_id=chat_id, shift_name='DAY SHIFT')
        db.add(session)
        db.commit()
        db.refresh(session)
    return session


def activate_member(db: Session, chat_id: int, member_id: int, shift_name: str | None = None) -> WorkSession:
    work = get_or_create_work_session(db, chat_id)
    member = db.get(Member, member_id)
    if not member:
        raise ValueError('Member not found')
    work.active_member_id = member.id
    work.shift_name = shift_name or member.shift_name
    work.started_at = datetime.now(timezone.utc)
    db.add(work)
    db.commit()
    db.refresh(work)
    return work


def next_shift_name(current: str) -> str:
    order = ['DAY SHIFT', 'MAIN SHIFT', 'NIGHT SHIFT']
    try:
        return order[(order.index(current) + 1) % len(order)]
    except ValueError:
        return 'DAY SHIFT'


def stats(db: Session) -> dict[str, int]:
    rows = dict(db.execute(select(Case.status, func.count(Case.id)).group_by(Case.status)).all())
    today = datetime.now(timezone.utc).date()
    done_today = db.execute(
        select(func.count(Case.id)).where(Case.status == CaseStatus.DONE.value, func.date(Case.closed_at) == str(today))
    ).scalar_one()
    return {
        'total': sum(rows.values()),
        'open': rows.get(CaseStatus.OPEN.value, 0),
        'in_progress': rows.get(CaseStatus.IN_PROGRESS.value, 0),
        'waiting': rows.get(CaseStatus.WAITING.value, 0),
        'handover': rows.get(CaseStatus.HANDOVER.value, 0),
        'escalated': rows.get(CaseStatus.ESCALATED.value, 0),
        'done_today': int(done_today or 0),
    }

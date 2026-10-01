from datetime import datetime, timezone
from enum import Enum

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CaseStatus(str, Enum):
    OPEN = 'open'
    IN_PROGRESS = 'in_progress'
    WAITING = 'waiting'
    HANDOVER = 'handover'
    ESCALATED = 'escalated'
    DONE = 'done'


class Priority(str, Enum):
    LOW = 'low'
    MEDIUM = 'medium'
    HIGH = 'high'


class EventType(str, Enum):
    CREATED = 'created'
    UPDATE = 'update'
    STATUS = 'status'
    HANDOVER = 'handover'
    ASSIGNED = 'assigned'
    DONE = 'done'


class Member(Base):
    __tablename__ = 'members'

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    shift_name: Mapped[str] = mapped_column(String(50), default='DAY SHIFT')
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    bot_username: Mapped[str] = mapped_column(String(100), default='')
    bot_token: Mapped[str] = mapped_column(String(200), default='')
    personal_chat_id: Mapped[int | None] = mapped_column(Integer, unique=True, nullable=True)
    pinned_message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    cases: Mapped[list['Case']] = relationship(back_populates='owner', foreign_keys='Case.owner_id')


class WorkSession(Base):
    __tablename__ = 'work_sessions'

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chat_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    active_member_id: Mapped[int | None] = mapped_column(ForeignKey('members.id'), nullable=True)
    shift_name: Mapped[str] = mapped_column(String(50), default='DAY SHIFT')
    pinned_message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    active_member: Mapped[Member | None] = relationship()


class Case(Base):
    __tablename__ = 'cases'

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    entry_type: Mapped[str] = mapped_column(String(20), default='violation', index=True)
    summary: Mapped[str] = mapped_column(String(250), index=True)
    raw_input: Mapped[str] = mapped_column(Text, default='')
    issue_type: Mapped[str] = mapped_column(String(100), default='General')
    truck_number: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    driver_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    company_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    priority: Mapped[str] = mapped_column(String(20), default=Priority.MEDIUM.value)
    status: Mapped[str] = mapped_column(String(30), default=CaseStatus.OPEN.value, index=True)
    source: Mapped[str] = mapped_column(String(50), default='telegram')
    shift_name: Mapped[str] = mapped_column(String(50), default='DAY SHIFT')
    owner_id: Mapped[int | None] = mapped_column(ForeignKey('members.id'), nullable=True, index=True)
    created_by_member_id: Mapped[int | None] = mapped_column(ForeignKey('members.id'), nullable=True)
    attachment_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    owner: Mapped[Member | None] = relationship(back_populates='cases', foreign_keys=[owner_id])
    created_by: Mapped[Member | None] = relationship(foreign_keys=[created_by_member_id])
    events: Mapped[list['CaseEvent']] = relationship(back_populates='case', cascade='all, delete-orphan', order_by='CaseEvent.created_at')


class CaseEvent(Base):
    __tablename__ = 'case_events'

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey('cases.id'), index=True)
    event_type: Mapped[str] = mapped_column(String(30), default=EventType.UPDATE.value)
    note: Mapped[str] = mapped_column(Text, default='')
    actor_member_id: Mapped[int | None] = mapped_column(ForeignKey('members.id'), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    case: Mapped[Case] = relationship(back_populates='events')
    actor: Mapped[Member | None] = relationship()

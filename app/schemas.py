from datetime import datetime
from pydantic import BaseModel, Field


class MemberCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    shift_name: str = 'DAY SHIFT'
    bot_username: str = Field(default='', max_length=100)
    bot_token: str = Field(default='', max_length=200)


class MemberUpdate(BaseModel):
    name: str | None = None
    shift_name: str | None = None
    bot_username: str | None = None
    bot_token: str | None = None
    active: bool | None = None


class CaseUpdate(BaseModel):
    status: str | None = None
    priority: str | None = None
    owner_id: int | None = None
    summary: str | None = None
    truck_number: str | None = None
    note: str | None = None


class ActivateShiftRequest(BaseModel):
    member_id: int
    shift_name: str


class DashboardStats(BaseModel):
    total: int
    open: int
    in_progress: int
    handover: int
    waiting: int
    escalated: int
    done_today: int

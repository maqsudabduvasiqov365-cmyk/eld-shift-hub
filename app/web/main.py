import secrets
import time
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db, init_db
from app.models import Case, CaseStatus, Member, WorkSession
from app.schemas import ActivateShiftRequest, CaseUpdate, MemberCreate, MemberUpdate
from app.services.cases import activate_member, get_case, list_cases, stats, update_case

BASE = Path(__file__).resolve().parent
app = FastAPI(title=settings.app_name)
app.mount('/static', StaticFiles(directory=str(BASE / 'static')), name='static')
templates = Jinja2Templates(directory=str(BASE / 'templates'))
security = HTTPBasic()
STATIC_VERSION = str(int(time.time()))


def require_admin(credentials: HTTPBasicCredentials = Depends(security)):
    ok_user = secrets.compare_digest(credentials.username, settings.admin_username)
    ok_pass = secrets.compare_digest(credentials.password, settings.admin_password)
    if not (ok_user and ok_pass):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail='Invalid credentials',
            headers={'WWW-Authenticate': 'Basic'},
        )
    return credentials.username


@app.on_event('startup')
def startup():
    init_db()


def serialize_member(m: Member):
    return {
        'id': m.id,
        'name': m.name,
        'shift_name': m.shift_name,
        'active': m.active,
        'bot_username': m.bot_username,
        'bot_token': m.bot_token,
        'personal_chat_id': m.personal_chat_id,
        'created_at': m.created_at.isoformat(),
    }


def serialize_case(c: Case, include_events: bool = False):
    data = {
        'id': c.id,
        'public_id': c.public_id,
        'entry_type': c.entry_type,
        'summary': c.summary,
        'raw_input': c.raw_input,
        'issue_type': c.issue_type,
        'truck_number': c.truck_number,
        'driver_name': c.driver_name,
        'company_name': c.company_name,
        'priority': c.priority,
        'status': c.status,
        'shift_name': c.shift_name,
        'owner_id': c.owner_id,
        'owner_name': c.owner.name if c.owner else None,
        'attachment_path': c.attachment_path,
        'created_at': c.created_at.isoformat(),
        'updated_at': c.updated_at.isoformat(),
        'closed_at': c.closed_at.isoformat() if c.closed_at else None,
    }
    if include_events:
        data['events'] = [
            {
                'id': e.id,
                'event_type': e.event_type,
                'note': e.note,
                'actor': e.actor.name if e.actor else None,
                'created_at': e.created_at.isoformat(),
            }
            for e in c.events
        ]
    return data


@app.get('/', response_class=HTMLResponse)
def dashboard(request: Request, _: str = Depends(require_admin)):
    return templates.TemplateResponse(request, 'dashboard.html', {'app_name': settings.app_name, 'static_version': STATIC_VERSION})


@app.get('/health')
def health():
    return {'ok': True, 'service': settings.app_name}


@app.get('/api/stats')
def api_stats(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    return stats(db)


@app.get('/api/members')
def api_members(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    members = list(db.execute(select(Member).order_by(Member.active.desc(), Member.name)).scalars())
    return [serialize_member(m) for m in members]


@app.post('/api/members')
def api_create_member(payload: MemberCreate, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    if db.execute(select(Member).where(Member.name == payload.name)).scalar_one_or_none():
        raise HTTPException(409, 'Member name already exists')
    member = Member(**payload.model_dump())
    db.add(member)
    db.commit()
    db.refresh(member)
    return serialize_member(member)


@app.patch('/api/members/{member_id}')
def api_update_member(member_id: int, payload: MemberUpdate, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    member = db.get(Member, member_id)
    if not member:
        raise HTTPException(404, 'Member not found')
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(member, key, value)
    db.add(member)
    db.commit()
    db.refresh(member)
    return serialize_member(member)


@app.delete('/api/members/{member_id}')
def api_delete_member(member_id: int, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    member = db.get(Member, member_id)
    if not member:
        raise HTTPException(404, 'Member not found')
    db.delete(member)
    db.commit()
    return {'ok': True}


@app.get('/api/cases')
def api_cases(
    status_filter: str | None = Query(None, alias='status'),
    shift: str | None = None,
    owner_id: int | None = None,
    active_only: bool = False,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return [serialize_case(c) for c in list_cases(db, status=status_filter, shift_name=shift, owner_id=owner_id, active_only=active_only, limit=500)]


@app.get('/api/cases/{case_id}')
def api_case(case_id: int, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    case = get_case(db, case_id)
    if not case:
        raise HTTPException(404, 'Case not found')
    return serialize_case(case, include_events=True)


@app.patch('/api/cases/{case_id}')
def api_update_case(case_id: int, payload: CaseUpdate, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    case = get_case(db, case_id)
    if not case:
        raise HTTPException(404, 'Case not found')
    if payload.status and payload.status not in {x.value for x in CaseStatus}:
        raise HTTPException(400, 'Invalid status')
    case = update_case(db, case, **payload.model_dump(exclude_unset=True))
    return serialize_case(case, include_events=True)


@app.get('/api/work-session')
def api_work_session(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    if settings.shared_work_chat_id is None:
        return {'configured': False, 'message': 'Set SHARED_WORK_CHAT_ID in .env'}
    work = db.execute(select(WorkSession).where(WorkSession.chat_id == settings.shared_work_chat_id)).scalar_one_or_none()
    if not work:
        return {'configured': True, 'active_member_id': None, 'shift_name': None}
    member = db.get(Member, work.active_member_id) if work.active_member_id else None
    return {
        'configured': True,
        'chat_id': work.chat_id,
        'active_member_id': work.active_member_id,
        'active_member_name': member.name if member else None,
        'shift_name': work.shift_name,
        'started_at': work.started_at.isoformat(),
    }


@app.post('/api/work-session/activate')
def api_activate_work_session(payload: ActivateShiftRequest, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    if settings.shared_work_chat_id is None:
        raise HTTPException(400, 'SHARED_WORK_CHAT_ID is not configured')
    work = activate_member(db, settings.shared_work_chat_id, payload.member_id, payload.shift_name)
    return {'ok': True, 'member_id': work.active_member_id, 'shift_name': work.shift_name}


def main():
    import os
    import uvicorn
    port = int(os.environ.get('PORT', 8000))
    uvicorn.run('app.web.main:app', host='0.0.0.0', port=port, reload=settings.environment == 'development')


if __name__ == '__main__':
    main()

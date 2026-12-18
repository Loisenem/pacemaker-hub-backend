from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from .core import (get_db, current_user_any, current_user, require, hash_password, verify_password, make_token,
                   utcnow, today_local, to_local)
from .models import *

router = APIRouter()
vol = require("volunteer")

def user_out(u: User):
    return {"id": u.id, "name": u.name, "email": u.email, "phone": u.phone, "role": u.role, "school_id": u.school_id,
            "cohort": u.cohort, "must_change_password": u.must_change_password}

# ---------- auth (V2, V3, C1, S1) ----------
class LoginIn(BaseModel):
    email: str
    password: str

@router.post("/auth/login", tags=["auth"])
def login(body: LoginIn, db: Session = Depends(get_db)):
    u = db.scalar(select(User).where(func.lower(User.email) == body.email.strip().lower()))
    if not u or not verify_password(body.password, u.password_hash): raise HTTPException(401, "invalid_credentials")
    if not u.is_active: raise HTTPException(403, "account_deactivated")
    return {"token": make_token(u.id), "user": user_out(u)}      # app routes by user.role; V3 if must_change_password

class ChangePwIn(BaseModel):
    new_password: str = Field(min_length=8)
    confirm_password: str

@router.post("/auth/change-password", tags=["auth"])
def change_password(body: ChangePwIn, u: User = Depends(current_user_any), db: Session = Depends(get_db)):
    if body.new_password != body.confirm_password: raise HTTPException(422, "passwords_do_not_match")
    u.password_hash, u.must_change_password = hash_password(body.new_password), False
    db.commit()
    return user_out(u)

@router.get("/me", tags=["auth"])
def me(u: User = Depends(current_user_any), db: Session = Depends(get_db)):
    out = user_out(u)
    school = db.get(School, u.school_id) if u.school_id else None
    out.update(school=school.name if school else None, classes_supported=u.classes_supported,
               subjects_supported=u.subjects_supported,
               school_boys=school.boys if school else None, school_girls=school.girls if school else None)
    return out

# ---------- profile (V10) ----------
class ProfileIn(BaseModel):
    phone: str | None = None
    email: EmailStr | None = None
    classes_supported: str | None = None
    subjects_supported: str | None = None
    school_boys: int | None = Field(None, ge=0)
    school_girls: int | None = Field(None, ge=0)

@router.put("/me/profile", tags=["volunteer"])
def save_profile(b: ProfileIn, u: User = Depends(vol), db: Session = Depends(get_db)):
    if b.email and b.email != u.email:
        if db.scalar(select(User).where(User.email == b.email, User.id != u.id)): raise HTTPException(409, "email_taken")
        u.email = b.email
    for f in ("phone", "classes_supported", "subjects_supported"):
        if getattr(b, f) is not None: setattr(u, f, getattr(b, f))
    school = db.get(School, u.school_id) if u.school_id else None
    if school:                                            # one set per school; latest save wins
        if b.school_boys is not None: school.boys = b.school_boys
        if b.school_girls is not None: school.girls = b.school_girls
    db.commit()
    return {"ok": True}

# ---------- attendance (V4) ----------
def _att_out(a: Attendance | None):
    if not a: return {"date": today_local().isoformat(), "status": "not_checked_in", "check_in": None, "check_out": None, "total_minutes": 0}
    mins = int((a.check_out - a.check_in).total_seconds() // 60) if a.check_out else 0
    return {"date": a.day.isoformat(), "status": "checked_out" if a.check_out else "checked_in",
            "check_in": to_local(a.check_in).isoformat(), "check_out": to_local(a.check_out).isoformat() if a.check_out else None,
            "total_minutes": mins, "less_than_a_minute": bool(a.check_out) and mins < 1}

def _today(db, u):
    return db.scalar(select(Attendance).where(Attendance.volunteer_id == u.id, Attendance.day == today_local()))

@router.get("/attendance/today", tags=["volunteer"])
def att_today(u: User = Depends(vol), db: Session = Depends(get_db)):
    return _att_out(_today(db, u))

@router.post("/attendance/check-in", tags=["volunteer"])
def check_in(u: User = Depends(vol), db: Session = Depends(get_db)):
    if _today(db, u): raise HTTPException(409, "already_checked_in")
    a = Attendance(volunteer_id=u.id, day=today_local(), check_in=utcnow())
    db.add(a); db.commit()
    return _att_out(a)

@router.post("/attendance/check-out", tags=["volunteer"])
def check_out(u: User = Depends(vol), db: Session = Depends(get_db)):
    a = _today(db, u)
    if not a: raise HTTPException(409, "not_checked_in")
    if a.check_out: raise HTTPException(409, "already_checked_out")
    a.check_out = utcnow(); db.commit()
    return _att_out(a)

# ---------- TaRL (V5-V8) ----------
@router.get("/tarl/home", tags=["volunteer"])
def tarl_home(u: User = Depends(vol), db: Session = Depends(get_db)):
    s = db.get(School, u.school_id) if u.school_id else None
    return {"school": s.name if s else None}

class LearnerIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    gender: str
    baseline_level: str

class LearnersIn(BaseModel):
    learners: list[LearnerIn] = Field(min_length=1)

@router.post("/tarl/learners", tags=["volunteer"])
def register_learners(b: LearnersIn, u: User = Depends(vol), db: Session = Depends(get_db)):
    if not u.school_id: raise HTTPException(409, "no_school_assigned")
    for l in b.learners:                                  # all-or-nothing, like the SAVE button
        if l.gender not in ("boy", "girl"): raise HTTPException(422, "gender_must_be_boy_or_girl")
        if l.baseline_level not in LEVELS: raise HTTPException(422, "invalid_baseline_level")
    rows = [Learner(name=l.name.strip(), gender=l.gender, baseline_level=l.baseline_level, school_id=u.school_id, volunteer_id=u.id) for l in b.learners]
    db.add_all(rows); db.commit()
    return {"created": len(rows), "ids": [r.id for r in rows]}

@router.get("/tarl/levels", tags=["volunteer"])
def levels(): return LEVELS

def _sessions_table(db, u):
    learners = db.scalars(select(Learner).where(Learner.volunteer_id == u.id).order_by(Learner.name)).all()
    sessions = db.scalars(select(TarlSession).where(TarlSession.volunteer_id == u.id).order_by(TarlSession.number)).all()
    recs = {(r.session_id, r.learner_id): r for r in db.scalars(select(SessionRecord).where(SessionRecord.session_id.in_([s.id for s in sessions] or [0])))}
    return {"sessions": [{"id": s.id, "number": s.number, "date": s.day.isoformat()} for s in sessions],
            "learners": [{"id": l.id, "name": l.name, "records": {str(s.id): ({"present": r.present, "progress": r.progress, "note": r.note} if (r := recs.get((s.id, l.id))) else None) for s in sessions}} for l in learners]}

@router.get("/tarl/sessions", tags=["volunteer"])
def sessions(u: User = Depends(vol), db: Session = Depends(get_db)):
    return _sessions_table(db, u)

@router.post("/tarl/sessions", tags=["volunteer"])
def start_session(u: User = Depends(vol), db: Session = Depends(get_db)):
    if not u.school_id: raise HTTPException(409, "no_school_assigned")
    n = (db.scalar(select(func.max(TarlSession.number)).where(TarlSession.volunteer_id == u.id)) or 0) + 1
    db.add(TarlSession(volunteer_id=u.id, school_id=u.school_id, number=n, day=today_local())); db.commit()
    return _sessions_table(db, u)

class RecordIn(BaseModel):
    learner_id: int
    present: bool | None = None
    progress: str | None = None
    note: str | None = Field(None, max_length=200)

class RecordsIn(BaseModel):
    records: list[RecordIn]

@router.put("/tarl/sessions/{session_id}/records", tags=["volunteer"])
def save_records(session_id: int, b: RecordsIn, u: User = Depends(vol), db: Session = Depends(get_db)):
    s = db.get(TarlSession, session_id)
    if not s or s.volunteer_id != u.id: raise HTTPException(404, "session_not_found")
    mine = set(db.scalars(select(Learner.id).where(Learner.volunteer_id == u.id)))
    for r in b.records:
        if r.learner_id not in mine: raise HTTPException(422, "unknown_learner")
        if r.progress is not None and r.progress not in PROGRESS: raise HTTPException(422, "invalid_progress")
    for r in b.records:
        row = db.scalar(select(SessionRecord).where(SessionRecord.session_id == s.id, SessionRecord.learner_id == r.learner_id))
        if not row: row = SessionRecord(session_id=s.id, learner_id=r.learner_id); db.add(row)
        row.present, row.progress, row.note = r.present, r.progress, r.note
    db.commit()
    return _sessions_table(db, u)

# ---------- inbox (V9) — any role (coordinators get app notices too) ----------
@router.get("/inbox", tags=["inbox"])
def inbox(u: User = Depends(current_user), db: Session = Depends(get_db)):
    q = (select(Announcement, AnnouncementRead).join(AnnouncementRead, AnnouncementRead.announcement_id == Announcement.id)
         .where(AnnouncementRead.user_id == u.id).order_by(Announcement.sent_at.desc()))
    items = [{"id": a.id, "text": a.text, "kind": a.kind, "sent_at": to_local(a.sent_at).isoformat(), "unread": not r.is_read} for a, r in db.execute(q)]
    return {"unread_count": sum(i["unread"] for i in items), "items": items}

@router.get("/inbox/unread-count", tags=["inbox"])
def unread(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"unread_count": db.scalar(select(func.count()).select_from(AnnouncementRead).where(AnnouncementRead.user_id == u.id, AnnouncementRead.is_read == False))}  # noqa: E712

@router.post("/inbox/mark-read", tags=["inbox"])
def mark_read(u: User = Depends(current_user), db: Session = Depends(get_db)):
    for r in db.scalars(select(AnnouncementRead).where(AnnouncementRead.user_id == u.id, AnnouncementRead.is_read == False)):  # noqa: E712
        r.is_read = True
    db.commit()
    return {"unread_count": 0}

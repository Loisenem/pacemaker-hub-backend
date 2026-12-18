from datetime import datetime, date
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from .core import get_db, require, hash_password, utcnow, today_local, week_monday, fmt_minutes, TZ, to_local
from .models import *
from .services import deliver, week_breakdown

router = APIRouter()
coord = require("coordinator", "super")      # super coordinator can see everything coordinators see
admin = require("super")

# ================= Coordinator =================
class NewVolunteerIn(BaseModel):
    name: str = Field(min_length=1)
    email: EmailStr
    phone: str | None = None
    school_id: int
    cohort: int = Field(ge=1, le=2)
    temporary_password: str = Field(min_length=6)

def _create_account(db, role, b, **extra):
    if db.scalar(select(User).where(func.lower(User.email) == b.email.lower())): raise HTTPException(409, "email_taken")
    u = User(name=b.name.strip(), email=b.email, phone=b.phone, role=role, password_hash=hash_password(b.temporary_password),
             must_change_password=True, **extra)
    db.add(u); db.commit()
    return {"id": u.id, "name": u.name, "email": u.email, "role": u.role}

@router.post("/coord/volunteers", tags=["coordinator"])
def new_volunteer(b: NewVolunteerIn, _=Depends(coord), db: Session = Depends(get_db)):
    if not db.get(School, b.school_id): raise HTTPException(422, "unknown_school")
    return _create_account(db, "volunteer", b, school_id=b.school_id, cohort=b.cohort)

class ResetIn(BaseModel):
    temporary_password: str = Field(min_length=6)

def _reset(db, u, pw):
    u.password_hash, u.must_change_password = hash_password(pw), True    # forces V3 on next login
    db.commit()
    return {"ok": True}

@router.post("/coord/volunteers/{vid}/reset-password", tags=["coordinator"])
def reset_volunteer_password(vid: int, b: ResetIn, _=Depends(coord), db: Session = Depends(get_db)):
    u = db.get(User, vid)
    if not u or u.role != "volunteer": raise HTTPException(404, "not_found")
    return _reset(db, u, b.temporary_password)

def _vol_row(db, u, monday):
    s = db.get(School, u.school_id) if u.school_id else None
    wk = week_breakdown(db, u.id, monday)
    return {"id": u.id, "name": u.name, "cohort": u.cohort, "school": s.name if s else None, "phone": u.phone,
            "classes_supported": u.classes_supported, "subjects_supported": u.subjects_supported,
            "active": u.is_active, "hours_this_week": wk["total_label"], "hours_this_week_minutes": wk["total_minutes"]}

@router.get("/coord/volunteers", tags=["coordinator"])
def list_volunteers(cohort: int | None = Query(None, ge=1, le=2), q: str | None = None, _=Depends(coord), db: Session = Depends(get_db)):
    base = select(User).where(User.role == "volunteer", User.is_active == True)  # noqa: E712
    all_v = db.scalars(base).all()
    stmt = base
    if cohort: stmt = stmt.where(User.cohort == cohort)
    if q: stmt = stmt.where(User.name.ilike(f"%{q}%"))
    rows = db.scalars(stmt.order_by(func.lower(User.name))).all()
    monday = week_monday(today_local())
    return {"banner": {"volunteers": len(all_v), "schools": len({v.school_id for v in all_v if v.school_id})},  # counted, not typed
            "items": [_vol_row(db, u, monday) for u in rows]}

@router.get("/coord/volunteers/{vid}/week", tags=["coordinator"])
def volunteer_week(vid: int, week_start: date | None = None, _=Depends(coord), db: Session = Depends(get_db)):
    u = db.get(User, vid)
    if not u or u.role != "volunteer": raise HTTPException(404, "not_found")
    monday = week_monday(week_start or today_local())
    return {"volunteer": {"id": u.id, "name": u.name, "cohort": u.cohort}, **week_breakdown(db, u.id, monday)}

@router.get("/coord/tarl/schools", tags=["coordinator"])
def tarl_schools(_=Depends(coord), db: Session = Depends(get_db)):
    counts = dict(db.execute(select(Learner.school_id, func.count()).group_by(Learner.school_id)).all())
    return [{"id": s.id, "name": s.name, "tarl_learners": counts.get(s.id, 0)} for s in db.scalars(select(School).order_by(School.name))]

@router.get("/coord/tarl/schools/{sid}/learners", tags=["coordinator"])
def tarl_school_learners(sid: int, _=Depends(coord), db: Session = Depends(get_db)):
    s = db.get(School, sid)
    if not s: raise HTTPException(404, "not_found")
    ls = db.scalars(select(Learner).where(Learner.school_id == sid).order_by(Learner.name)).all()
    boys = sum(l.gender == "boy" for l in ls)
    return {"school": s.name, "total": len(ls), "boys": boys, "girls": len(ls) - boys,    # TaRL-camp counts only
            "learners": [{"id": l.id, "name": l.name} for l in ls]}

@router.get("/coord/tarl/learners/{lid}", tags=["coordinator"])
def learner_progress(lid: int, _=Depends(coord), db: Session = Depends(get_db)):
    l = db.get(Learner, lid)
    if not l: raise HTTPException(404, "not_found")
    v = db.get(User, l.volunteer_id)
    sess = db.scalars(select(TarlSession).where(TarlSession.volunteer_id == l.volunteer_id).order_by(TarlSession.number)).all()
    recs = {r.session_id: r for r in db.scalars(select(SessionRecord).where(SessionRecord.learner_id == lid))}
    return {"name": l.name, "baseline_level": l.baseline_level, "volunteer": v.name,
            "sessions": [{"number": s.number, "date": s.day.isoformat(),
                          "present": (r.present if (r := recs.get(s.id)) else None),
                          "progress": r.progress if r else None, "note": r.note if r else None} for s in sess]}

class AnnounceIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    audience: str
    schedule_at: datetime | None = None      # naive => Nairobi time; aware => converted

@router.post("/coord/announcements", tags=["coordinator"])
def create_announcement(b: AnnounceIn, u: User = Depends(coord), db: Session = Depends(get_db)):
    if not b.text.strip(): raise HTTPException(422, "empty_message")
    if b.audience not in ("cohort1", "cohort2", "everyone"): raise HTTPException(422, "invalid_audience")
    a = Announcement(kind="coordinator", text=b.text.strip(), audience=b.audience, sender_id=u.id, status="scheduled")
    if b.schedule_at:
        t = b.schedule_at if b.schedule_at.tzinfo else b.schedule_at.replace(tzinfo=TZ)
        utc = t.astimezone(__import__("datetime").timezone.utc).replace(tzinfo=None)
        if utc <= utcnow(): raise HTTPException(422, "schedule_in_past")
        a.scheduled_at = utc
        db.add(a); db.commit()                              # delivered later by the scheduler job
    else:
        db.add(a); db.flush(); deliver(db, a); db.commit()
    return _ann_out(a)

def _ann_out(a):
    return {"id": a.id, "kind": a.kind, "text": a.text, "audience": a.audience, "status": a.status,
            "sent_at": to_local(a.sent_at).isoformat() if a.sent_at else None,
            "scheduled_at": to_local(a.scheduled_at).isoformat() if a.status == "scheduled" and a.scheduled_at else None}

@router.get("/coord/announcements", tags=["coordinator"])
def recent_announcements(u: User = Depends(coord), db: Session = Depends(get_db)):
    q = select(Announcement).where(Announcement.kind == "coordinator", Announcement.sender_id == u.id)
    rows = db.scalars(q).all()
    rows.sort(key=lambda a: a.sent_at or a.scheduled_at, reverse=True)
    return [_ann_out(a) for a in rows]

def _school_row(db, s):
    nb, ng = s.boys, s.girls
    return {"id": s.id, "name": s.name, "boys": nb, "girls": ng, "total": (nb or 0) + (ng or 0) if (nb is not None or ng is not None) else None}

@router.get("/coord/schools", tags=["coordinator"])
def coord_schools(_=Depends(coord), db: Session = Depends(get_db)):
    ss = db.scalars(select(School).order_by(School.name)).all()
    with_vols = {r for r in db.scalars(select(User.school_id).where(User.role == "volunteer", User.is_active == True)) if r}  # noqa: E712
    return {"schools_with_volunteers": len(with_vols), "items": [_school_row(db, s) for s in ss]}

# ================= Super coordinator =================
class NewStaffIn(BaseModel):
    name: str = Field(min_length=1)
    email: EmailStr
    phone: str | None = None
    temporary_password: str = Field(min_length=6)

@router.post("/admin/coordinators", tags=["super"])
def add_coordinator(b: NewStaffIn, _=Depends(admin), db: Session = Depends(get_db)):
    return _create_account(db, "coordinator", b)

@router.get("/admin/coordinators", tags=["super"])
def list_coordinators(q: str | None = None, _=Depends(admin), db: Session = Depends(get_db)):
    stmt = select(User).where(User.role == "coordinator")
    if q: stmt = stmt.where(User.name.ilike(f"%{q}%"))
    return [{"id": u.id, "name": u.name, "email": u.email, "phone": u.phone, "active": u.is_active} for u in db.scalars(stmt.order_by(func.lower(User.name)))]

@router.post("/admin/coordinators/{cid}/reset-password", tags=["super"])
def reset_coordinator_password(cid: int, b: ResetIn, _=Depends(admin), db: Session = Depends(get_db)):
    u = db.get(User, cid)
    if not u or u.role != "coordinator": raise HTTPException(404, "not_found")
    return _reset(db, u, b.temporary_password)

@router.get("/admin/volunteers", tags=["super"])
def admin_volunteers(q: str | None = None, _=Depends(admin), db: Session = Depends(get_db)):
    stmt = select(User).where(User.role == "volunteer")
    if q: stmt = stmt.where(User.name.ilike(f"%{q}%"))
    rows = db.scalars(stmt.order_by(func.lower(User.name))).all()
    return {"total": len(rows), "items": [{"id": u.id, "name": u.name, "active": u.is_active} for u in rows]}

def _vol(db, vid):
    u = db.get(User, vid)
    if not u or u.role != "volunteer": raise HTTPException(404, "not_found")
    return u

@router.get("/admin/volunteers/{vid}", tags=["super"])
def admin_volunteer(vid: int, _=Depends(admin), db: Session = Depends(get_db)):
    u = _vol(db, vid); s = db.get(School, u.school_id) if u.school_id else None
    return {"id": u.id, "name": u.name, "email": u.email, "phone": u.phone, "school": s.name if s else None, "cohort": u.cohort, "active": u.is_active}

class ChangeSchoolIn(BaseModel):
    school_id: int

@router.post("/admin/volunteers/{vid}/change-school", tags=["super"])
def change_school(vid: int, b: ChangeSchoolIn, _=Depends(admin), db: Session = Depends(get_db)):
    u = _vol(db, vid)
    if not db.get(School, b.school_id): raise HTTPException(422, "unknown_school")
    u.school_id = b.school_id; db.commit()     # past learners/sessions keep their original school_id
    return {"ok": True}

@router.post("/admin/volunteers/{vid}/deactivate", tags=["super"])
def deactivate(vid: int, _=Depends(admin), db: Session = Depends(get_db)):
    _vol(db, vid).is_active = False; db.commit()   # nothing deleted
    return {"ok": True}

@router.post("/admin/volunteers/{vid}/reactivate", tags=["super"])
def reactivate(vid: int, _=Depends(admin), db: Session = Depends(get_db)):
    _vol(db, vid).is_active = True; db.commit()
    return {"ok": True}

class SchoolIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)

@router.get("/admin/schools", tags=["super"])
def admin_schools(q: str | None = None, _=Depends(admin), db: Session = Depends(get_db)):
    stmt = select(School)
    if q: stmt = stmt.where(School.name.ilike(f"%{q}%"))
    rows = db.scalars(stmt.order_by(School.name)).all()
    return {"total": len(rows), "items": [{"id": s.id, "name": s.name} for s in rows]}

@router.post("/admin/schools", tags=["super"])
def add_school(b: SchoolIn, _=Depends(admin), db: Session = Depends(get_db)):
    if db.scalar(select(School).where(func.lower(School.name) == b.name.strip().lower())): raise HTTPException(409, "school_exists")
    s = School(name=b.name.strip()); db.add(s); db.commit()
    return {"id": s.id, "name": s.name}

# Schools dropdown for the New Volunteer form (C11) — any staff role
@router.get("/schools", tags=["shared"])
def schools_dropdown(_=Depends(coord), db: Session = Depends(get_db)):
    return [{"id": s.id, "name": s.name} for s in db.scalars(select(School).order_by(School.name))]

class AppNoticeIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)

@router.post("/admin/app-announcements", tags=["super"])
def app_notice(b: AppNoticeIn, u: User = Depends(admin), db: Session = Depends(get_db)):
    a = Announcement(kind="app", text=b.text.strip(), audience="everyone", sender_id=u.id, status="scheduled")
    db.add(a); db.flush(); deliver(db, a); db.commit()
    return _ann_out(a)

@router.get("/admin/app-announcements", tags=["super"])
def app_notices(_=Depends(admin), db: Session = Depends(get_db)):
    return [_ann_out(a) for a in db.scalars(select(Announcement).where(Announcement.kind == "app").order_by(Announcement.sent_at.desc()))]

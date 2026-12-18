from datetime import datetime
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from .core import utcnow, fmt_minutes, week_monday, to_local
from .models import User, Announcement, AnnouncementRead, Attendance

def recipients(db: Session, a: Announcement):
    q = select(User).where(User.is_active == True)  # noqa: E712
    if a.kind == "app":                                   # S8: every coordinator and volunteer
        q = q.where(User.role.in_(["volunteer", "coordinator"]))
    else:
        q = q.where(User.role == "volunteer")
        if a.audience == "cohort1": q = q.where(User.cohort == 1)
        elif a.audience == "cohort2": q = q.where(User.cohort == 2)
    return db.scalars(q).all()

def deliver(db: Session, a: Announcement):
    """Fan out one unread receipt per recipient. Idempotent via status check."""
    if a.status == "sent": return
    for u in recipients(db, a):
        db.add(AnnouncementRead(announcement_id=a.id, user_id=u.id, is_read=False))
    a.status, a.sent_at = "sent", utcnow()

def send_due(db: Session) -> int:
    due = db.scalars(select(Announcement).where(Announcement.status == "scheduled", Announcement.scheduled_at <= utcnow())).all()
    for a in due: deliver(db, a)
    db.commit()
    return len(due)

def day_minutes(att: Attendance) -> int:
    if not att.check_out: return 0   # open day: counts 0 until checked out (see DESIGN.md open question)
    return int((att.check_out - att.check_in).total_seconds() // 60)

def week_breakdown(db: Session, volunteer_id: int, monday):
    days = []
    for i in range(5):                                    # Monday..Friday only
        d = monday.fromordinal(monday.toordinal() + i)
        att = db.scalar(select(Attendance).where(Attendance.volunteer_id == volunteer_id, Attendance.day == d))
        m = day_minutes(att) if att else 0
        incomplete = bool(att and not att.check_out)
        days.append({"date": d.isoformat(), "weekday": d.strftime("%A"), "minutes": m, "incomplete": incomplete,
                     "label": "No check-out" if incomplete else fmt_minutes(m),
                     "check_in": to_local(att.check_in).strftime("%I:%M %p") if att else None,
                     "check_out": to_local(att.check_out).strftime("%I:%M %p") if att and att.check_out else None})
    total = sum(x["minutes"] for x in days)
    return {"week_start": monday.isoformat(), "days": days, "has_incomplete_days": any(x["incomplete"] for x in days), "total_minutes": total, "total_label": fmt_minutes(total)}

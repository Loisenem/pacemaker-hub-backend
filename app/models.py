from datetime import datetime, date
from sqlalchemy import String, Integer, Boolean, DateTime, Date, ForeignKey, JSON, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from .core import Base, utcnow

LEVELS = ["Beginner", "Letter level", "Word level", "Paragraph", "Story"]
PROGRESS = ["improving", "no_change", "not_improving"]

class School(Base):
    __tablename__ = "schools"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    boys: Mapped[int | None] = mapped_column(Integer, nullable=True)    # whole-school, one set per school (V10/C12)
    girls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    role: Mapped[str] = mapped_column(String(20))            # volunteer | coordinator | super
    password_hash: Mapped[str] = mapped_column(String(300))
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    school_id: Mapped[int | None] = mapped_column(ForeignKey("schools.id"), nullable=True)
    cohort: Mapped[int | None] = mapped_column(Integer, nullable=True)   # 1 or 2, volunteers only
    classes_supported: Mapped[str | None] = mapped_column(String(300), nullable=True)
    subjects_supported: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

class Attendance(Base):
    __tablename__ = "attendance"
    __table_args__ = (UniqueConstraint("volunteer_id", "day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    volunteer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    day: Mapped[date] = mapped_column(Date)                  # Nairobi local date
    check_in: Mapped[datetime] = mapped_column(DateTime)     # naive UTC, server clock
    check_out: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

class Learner(Base):
    __tablename__ = "learners"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    gender: Mapped[str] = mapped_column(String(10))          # boy | girl
    baseline_level: Mapped[str] = mapped_column(String(30))
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"), index=True)  # stays fixed if volunteer moves
    volunteer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

class TarlSession(Base):
    __tablename__ = "tarl_sessions"
    __table_args__ = (UniqueConstraint("volunteer_id", "number"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    volunteer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"))
    number: Mapped[int] = mapped_column(Integer)
    day: Mapped[date] = mapped_column(Date)

class SessionRecord(Base):
    __tablename__ = "session_records"
    __table_args__ = (UniqueConstraint("session_id", "learner_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("tarl_sessions.id"), index=True)
    learner_id: Mapped[int] = mapped_column(ForeignKey("learners.id"), index=True)
    present: Mapped[bool | None] = mapped_column(Boolean, nullable=True)   # None = not marked
    progress: Mapped[str | None] = mapped_column(String(20), nullable=True)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)

class Announcement(Base):
    __tablename__ = "announcements"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))            # coordinator | app
    text: Mapped[str] = mapped_column(String(500))
    audience: Mapped[str] = mapped_column(String(20))        # cohort1 | cohort2 | everyone
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20))          # scheduled | sent
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # UTC
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)        # UTC
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

class AnnouncementRead(Base):
    __tablename__ = "announcement_reads"
    __table_args__ = (UniqueConstraint("announcement_id", "user_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    announcement_id: Mapped[int] = mapped_column(ForeignKey("announcements.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)

class AiPlan(Base):
    __tablename__ = "ai_plans"
    id: Mapped[int] = mapped_column(primary_key=True)
    volunteer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    week_start: Mapped[date] = mapped_column(Date)
    type: Mapped[str] = mapped_column(String(20))            # tarl | classroom
    content: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

import os, hmac, hashlib, secrets
from datetime import datetime, timedelta, timezone, date
from zoneinfo import ZoneInfo
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase, Session

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./pacemaker.db")
ENV = os.getenv("APP_ENV", "dev")
JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me")
if ENV == "production" and JWT_SECRET == "dev-secret-change-me":
    raise RuntimeError("Set a strong JWT_SECRET when APP_ENV=production")
TZ = ZoneInfo("Africa/Nairobi")

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

class Base(DeclarativeBase):
    pass

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# ---- time: DB stores naive UTC; "today" and weeks are Nairobi local ----
def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)

def to_local(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc).astimezone(TZ)

def today_local() -> date:
    return datetime.now(TZ).date()

def week_monday(d: date) -> date:
    return d - timedelta(days=d.weekday())

def fmt_minutes(m: int) -> str:
    if m <= 0: return "–"
    h, mm = divmod(m, 60)
    return f"{h} hr {mm} min" if h else f"{mm} min"

# ---- passwords (stdlib PBKDF2; swap for argon2 if you prefer) ----
def hash_password(pw: str) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex()
    return f"{salt}${h}"

def verify_password(pw: str, stored: str) -> bool:
    salt, h = stored.split("$")
    return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex(), h)

# ---- auth ----
bearer = HTTPBearer(auto_error=False)

def make_token(user_id: int) -> str:
    return jwt.encode({"sub": str(user_id), "exp": datetime.now(timezone.utc) + timedelta(days=30)}, JWT_SECRET, "HS256")

def _user(creds: HTTPAuthorizationCredentials | None, db: Session):
    from .models import User
    if not creds: raise HTTPException(401, "not_authenticated")
    try:
        uid = int(jwt.decode(creds.credentials, JWT_SECRET, ["HS256"])["sub"])
    except Exception:
        raise HTTPException(401, "invalid_token")
    u = db.get(User, uid)
    if not u: raise HTTPException(401, "invalid_token")
    if not u.is_active: raise HTTPException(403, "account_deactivated")
    return u

def current_user_any(creds=Depends(bearer), db: Session = Depends(get_db)):
    """Allowed even while the temporary password is still active (V3 screen)."""
    return _user(creds, db)

def current_user(u=Depends(current_user_any)):
    if u.must_change_password: raise HTTPException(403, "password_change_required")
    return u

def require(*roles):
    def dep(u=Depends(current_user)):
        if u.role not in roles: raise HTTPException(403, "forbidden")
        return u
    return dep

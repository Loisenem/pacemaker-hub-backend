"""Run after `alembic upgrade head`:
python -m app.seed admin@pacemaker.org 'TempPass123' 'Admin'  -> creates a super coordinator (no screen exists for this)."""
import sys
from .core import SessionLocal, hash_password
from .models import User
email, pw, name = (sys.argv[1:] + ["admin@pacemaker.org", "ChangeMe123", "Admin"])[:3]
with SessionLocal() as db:
    db.add(User(name=name, email=email, role="super", password_hash=hash_password(pw), must_change_password=True)); db.commit()
print("created", email)

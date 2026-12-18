from contextlib import asynccontextmanager
import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from apscheduler.schedulers.background import BackgroundScheduler
from .core import Base, engine, SessionLocal
from . import volunteer, staff, ai
from .services import send_due

def _tick():
    with SessionLocal() as db: send_due(db)

@asynccontextmanager
async def lifespan(app):
    if os.getenv("AUTO_CREATE_TABLES") == "1":      # dev convenience only; production uses `alembic upgrade head`
        Base.metadata.create_all(engine)
    sched = BackgroundScheduler(timezone="UTC")
    sched.add_job(_tick, "interval", seconds=30, id="send_due", max_instances=1)   # run ONE instance of the API, or move to a worker
    sched.start()
    yield
    sched.shutdown()

app = FastAPI(title="Pacemaker Hub API", lifespan=lifespan)
_origins = [o for o in os.getenv("CORS_ORIGINS", "").split(",") if o]   # only needed for the Flutter web build
if _origins:
    app.add_middleware(CORSMiddleware, allow_origins=_origins, allow_methods=["*"], allow_headers=["*"])

@app.get("/health", tags=["ops"])
def health(): return {"status": "ok"}

for r in (volunteer.router, staff.router, ai.router): app.include_router(r)

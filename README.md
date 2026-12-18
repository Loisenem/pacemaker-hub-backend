# Pacemaker Hub – Backend API

REST API for the Pacemaker Hub Flutter app (Pacemaker International): volunteer attendance, TaRL learner
tracking, announcements, and an AI teaching assistant. Built from the *Backend Handover Guide* (22 Nov 2026).

**Stack:** FastAPI · SQLAlchemy 2 · PostgreSQL (SQLite for dev) · Alembic · JWT · APScheduler

## Quick start (local)
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then export the variables, or set them in your shell
alembic upgrade head            # create tables
python -m app.seed admin@pacemaker.org 'TempPass123' 'Admin'   # first super coordinator
uvicorn app.main:app --reload   # interactive docs: http://localhost:8000/docs
pytest
```

## Docker (Postgres + API)
```bash
JWT_SECRET=$(openssl rand -hex 32) docker compose up --build
docker compose exec api python -m app.seed admin@pacemaker.org 'TempPass123' 'Admin'
```

## Roles
`volunteer`, `coordinator`, `super`. Accounts are created by the role above them; the first super coordinator is
seeded. New accounts must change their temporary password on first login.

## Project layout
```
app/        core.py (config, auth, time) · models.py · volunteer.py · staff.py · ai.py · services.py · main.py
migrations/ Alembic migrations
tests/      end-to-end test of the main business rules
docs/       DESIGN.md – stack, schema, endpoints per screen, open questions
```

## Key rules implemented
Server-side check-in/out times (Nairobi day) · one attendance record per volunteer per day · counts computed from data ·
scheduled announcements sent by a background job (Nairobi time, past dates rejected) · deactivation keeps all records ·
AI key stays on the server.

## Configuration
See `.env.example`. In production set `APP_ENV=production` and a strong `JWT_SECRET`.
Run a **single** API process (the announcement scheduler lives in it) or move `send_due` to a separate worker.

## Open questions
See section 4 of [docs/DESIGN.md](docs/DESIGN.md).

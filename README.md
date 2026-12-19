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

## Testing status
- Automated test (`pytest`) and database migrations were run on SQLite.
- The Docker and PostgreSQL setup (`Dockerfile`, `docker-compose.yml`) is provided for deployment but was not run during development.

## Assumptions and decisions
The handover guide leaves some behaviour open, so these decisions were taken (full table with reasons in
[docs/DESIGN.md](docs/DESIGN.md), section 4):
- A day with a check-in but no check-out counts as 0 hours and is flagged, not guessed.
- Weekend check-ins are stored but not counted in weekly totals (the guide defines a week as Monday to Friday).
- A coordinator sees the announcements they sent; the super coordinator can use all coordinator endpoints.
- Deactivated volunteers keep all their records, cannot log in, and are left out of active counts.
- School boys/girls counts are stored once per school; the latest save wins and a blank field never overwrites.
- Lost passwords: a higher role issues a new temporary password (`reset-password` endpoints, an addition to the guide).
- Times are stored in UTC; days, weeks and scheduled announcements use Nairobi time.

## Limitations
Single API process (the announcement scheduler is inside it) · no login rate limiting · push notifications not included ·
Flutter screens are outside this repository.

## Author
Loise

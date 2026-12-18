# Pacemaker Hub – Backend Design

Source: *Backend Handover Guide* (Glory, 22 Nov 2026). Screen codes (V1…, C1…, S1…) refer to that guide.

## 1. Stack decision
| Choice | Why |
|---|---|
| **FastAPI (Python)** | Fits the team's Python skills, auto-generates OpenAPI docs the Flutter dev can read, simple validation with Pydantic. |
| **PostgreSQL** (SQLite for local dev) | Relational data with strong integrity rules (one check-in per day, unique session numbers). Same SQLAlchemy code runs on both. |
| **JWT bearer tokens** | One login for all roles; role is read from the account, never chosen by the client. |
| **APScheduler job (every 30 s)** | Sends scheduled announcements even when the coordinator's app is closed (C9). Run one API instance, or move it to a worker. |
| **AI proxy endpoint** | Key stays on the server (`ANTHROPIC_API_KEY`); app never sees it (V11). |
| *Alternative* | Firebase (Auth + Firestore + Cloud Functions) is faster to start for Flutter, but the guide's rules (server times, counts from data, scheduled jobs, role views) are easier to enforce and report on in SQL. |

## 2. Data model
`schools(id, name*, boys, girls)` – whole-school counts, one set per school
`users(id, name, email*, phone, role, password_hash, must_change_password, is_active, school_id, cohort, classes_supported, subjects_supported)`
`attendance(volunteer_id, day, check_in, check_out)` – unique (volunteer, day); times set by server; stored UTC, day = Nairobi date
`learners(name, gender, baseline_level, school_id, volunteer_id)` – school fixed at registration
`tarl_sessions(volunteer_id, school_id, number, day)` – unique (volunteer, number)
`session_records(session_id, learner_id, present?, progress?, note≤200)`
`announcements(kind coordinator|app, text≤500, audience, sender_id, status, scheduled_at, sent_at)`
`announcement_reads(announcement_id, user_id, is_read)` – one row per recipient, created on delivery; drives the Inbox badge
`ai_plans(volunteer_id, week_start, type tarl|classroom, content JSON)`

## 3. API by screen
| Screen | Endpoint |
|---|---|
| V2/C1/S1 Login | `POST /auth/login` → token + user (app routes by `user.role`) |
| V3 First password | `POST /auth/change-password` (min 8, must match). All other endpoints return 403 `password_change_required` until done |
| V4 Home | `GET /attendance/today`, `POST /attendance/check-in`, `POST /attendance/check-out` |
| V5 TaRL | `GET /tarl/home` |
| V6 Register | `GET /tarl/levels`, `POST /tarl/learners` (all-or-nothing) |
| V7/V8 Sessions | `GET /tarl/sessions`, `POST /tarl/sessions` (start next), `PUT /tarl/sessions/{id}/records` |
| V9 Inbox | `GET /inbox`, `GET /inbox/unread-count`, `POST /inbox/mark-read` (all roles) |
| V10 Profile | `GET /me`, `PUT /me/profile` (incl. school boys/girls) |
| V11 Assistant | `GET /ai/greeting`, `POST /ai/chat {action, prompt}` |
| C3 Volunteers | `GET /coord/volunteers?cohort=&q=` (banner counts computed) |
| C4 Hours | `GET /coord/volunteers/{id}/week?week_start=` (Mon–Fri) |
| C5–C7 TaRL | `GET /coord/tarl/schools`, `/schools/{id}/learners`, `/learners/{id}` |
| C9/C10 Announce | `POST /coord/announcements`, `GET /coord/announcements` |
| C11 New volunteer | `GET /schools`, `POST /coord/volunteers` |
| C12 Schools | `GET /coord/schools` |
| S3/S4 | `GET/POST /admin/coordinators` |
| S5/S6 | `GET /admin/volunteers`, `GET /admin/volunteers/{id}`, `POST …/change-school`, `…/deactivate`, `…/reactivate` |
| S7 | `GET/POST /admin/schools` |
| S8 | `GET/POST /admin/app-announcements` |

Super coordinator accounts: `python -m app.seed email password name` (no screen exists).

## 4. Gaps and questions for Glory
1. **Check-in without check-out.** What should happen to a day where the volunteer forgets to check out? Scaffold counts it as 0 minutes. Options: auto-close at a set time, or let coordinators fix it.
2. **Weekend check-ins.** "This week" is Mon–Fri. Are Sat/Sun check-ins ignored or should they count?
3. **C5 TaRL school list.** Should it show all schools or only schools that have a TaRL camp (learners registered)? Screenshot shows 6 schools; the text says "with a TaRL camp".
4. **C10 Recent announcements.** Does a coordinator see only their own announcements or everyone's? Scaffold: own only.
5. **Super coordinator Home/Volunteers** only show names; do they also need hours/learner data? (Scaffold exposes coordinator endpoints to super too.)
6. **Sessions with two volunteers at one school.** Sessions belong to a volunteer; learners belong to the volunteer who registered them. Is that right, or should a school have shared sessions?
7. **Deactivation** keeps all data (recommended in guide). Should deactivated volunteers still count in the C3 banner? Scaffold: no.
8. **School counts rule.** Latest save wins per school; an unchanged blank field doesn't overwrite. Confirm.
9. **C12 title** says 4 schools but 6 listed; scaffold returns `schools_with_volunteers` for the title (counted).
10. **Temporary password** min is 6 but the new password is 8: confirm intentional.
11. **Password reset / forgot password** is not in the guide. Who resets a lost password? (Suggest: coordinator/super triggers a new temporary password.)
12. **Push notifications.** Guide only describes the in-app Inbox. Is push (FCM) wanted?
13. **Reading levels over time.** Only the baseline is stored. Is there a re-assessment later?
14. **Missing screens:** Add School form, Change School, Deactivate confirmation, AI step screens.

## 5. Suggested build order
1. Auth + seed + roles → 2. Schools/users → 3. Attendance → 4. Learners/sessions → 5. Coordinator views → 6. Announcements + scheduler → 7. AI proxy → 8. Deploy (Postgres, HTTPS, env secrets, Alembic migrations).

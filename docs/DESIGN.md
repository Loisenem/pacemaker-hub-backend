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
| C11 New volunteer | `GET /schools`, `POST /coord/volunteers`, `POST /coord/volunteers/{id}/reset-password` |
| C12 Schools | `GET /coord/schools` |
| S3/S4 | `GET/POST /admin/coordinators`, `POST /admin/coordinators/{id}/reset-password` |
| S5/S6 | `GET /admin/volunteers`, `GET /admin/volunteers/{id}`, `POST …/change-school`, `…/deactivate`, `…/reactivate` |
| S7 | `GET/POST /admin/schools` |
| S8 | `GET/POST /admin/app-announcements` |

Super coordinator accounts: `python -m app.seed email password name` (no screen exists).

## 4. Design decisions and assumptions
The guide leaves some behaviour open. These are the decisions taken, with the reason for each.

| # | Topic | Decision | Reason |
|---|---|---|---|
| D1 | Check-in with no check-out | The day counts as 0 minutes and is flagged `incomplete` ("No check-out" in the weekly breakdown, plus `has_incomplete_days`). | The server cannot know when the volunteer really left. Guessing an end time would put false hours in reports, and the guide stresses accurate records. |
| D2 | Weekends | Weekend check-ins are stored but excluded from weekly totals. | The guide defines "this week" as Monday to Friday (V4). |
| D3 | C5 TaRL school list | Lists every school with its TaRL learner count. | The guide says the list comes from the schools in the database, not a typed list. |
| D4 | C10 Recent announcements | A coordinator sees the announcements they sent. | The guide describes "the coordinator's announcements". |
| D5 | Super coordinator access | The super coordinator can use every coordinator endpoint. | The guide says they can see everything. |
| D6 | Who owns sessions and learners | A learner and each session belong to the volunteer who created them; school reports group by the learner's `school_id`. | C7 shows the volunteer who registered the learner, and sessions are recorded by one volunteer. |
| D7 | Deactivated volunteers | Cannot log in, are not counted in the coordinator banner, still appear in the super coordinator list with an `active` flag, and all their records are kept. | Follows the guide's recommendation that nothing is deleted. |
| D8 | School boys/girls counts | One set per school; the latest save replaces the earlier one; a blank field never overwrites a saved number. | V10 says counts are stored once per school. Blank-safe saving stops a volunteer wiping figures by saving only their phone number. |
| D9 | C12 title count | "Schools with volunteers" is counted from active volunteers' schools. | The guide says the title number must be counted from the data (the screenshot shows 4 while 6 are listed). |
| D10 | Lost passwords | Not in the guide. Added `POST /coord/volunteers/{id}/reset-password` and `POST /admin/coordinators/{id}/reset-password`: they set a new temporary password and switch "must change password" back on. | Nobody can self-register or self-reset, so a higher role has to issue a new temporary password. |
| D11 | Notifications | The Inbox is read by the app through `/inbox` and `/inbox/unread-count`. Push notifications are out of scope. | The guide only describes the in-app Inbox. |
| D12 | Reading levels over time | Only the baseline level is stored. | The guide defines only the baseline assessment. |
| D13 | Screens not yet designed | Endpoints for Add School, Change School and Deactivate follow the text descriptions. The confirmation dialog for Deactivate is assumed to be handled in the app. | The guide marks these screenshots as "to come". |
| D14 | Time zones | Times are stored in UTC. Days, weeks and scheduled announcements use Nairobi time (East Africa Time). | The guide says coordinators pick Nairobi time, and server times must not depend on the phone clock. |
| D15 | Passwords | Temporary passwords need at least 6 characters; a chosen password needs at least 8. Passwords are hashed with PBKDF2-SHA256. | Matches the lengths in S4/C11 and V3. |

### Limitations and future work
- Announcement scheduling runs inside the API process, so the API must run as one instance. For several instances, move `send_due` to a separate worker or a task queue.
- No rate limiting on login. A production version should add it.
- Scheduled announcements cannot be edited or cancelled (as stated in the guide).
- The AI assistant returns structured JSON. The Flutter screens that display the plans are not part of this backend.
- Only one automated test file exists; it covers the main business rules end to end. Unit tests per module would be the next step.

## 5. Suggested build order
1. Auth + seed + roles → 2. Schools/users → 3. Attendance → 4. Learners/sessions → 5. Coordinator views → 6. Announcements + scheduler → 7. AI proxy → 8. Deploy (Postgres, HTTPS, env secrets, Alembic migrations).

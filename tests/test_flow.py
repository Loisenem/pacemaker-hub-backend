import os, tempfile
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/t.db"
from datetime import datetime, timedelta
from fastapi.testclient import TestClient
from app.main import app
from app.core import Base, engine, SessionLocal, hash_password, utcnow
from app.models import User, Announcement
from app import ai
from app.services import send_due

Base.metadata.create_all(engine)
c = TestClient(app)

def H(t): return {"Authorization": f"Bearer {t}"}
def login(email, pw):
    r = c.post("/auth/login", json={"email": email, "password": pw}); return r
def ready(email, temp, new="newpass123"):
    t = login(email, temp).json()["token"]
    assert c.post("/auth/change-password", headers=H(t), json={"new_password": new, "confirm_password": new}).status_code == 200
    return login(email, new).json()["token"]

def test_full_flow():
    with SessionLocal() as db:
        db.add(User(name="Admin", email="admin@x.org", role="super", password_hash=hash_password("temp1234"))); db.commit()
    sa = ready("admin@x.org", "temp1234")
    s1 = c.post("/admin/schools", headers=H(sa), json={"name": "St. Paul's Gachororo"}).json()["id"]
    assert c.post("/admin/schools", headers=H(sa), json={"name": "st. paul's gachororo"}).status_code == 409
    c.post("/admin/coordinators", headers=H(sa), json={"name": "Judy", "email": "judy@x.org", "temporary_password": "temp12"})

    # first login blocks everything until password changed (V3)
    tj = login("judy@x.org", "temp12").json()["token"]
    assert c.get("/coord/volunteers", headers=H(tj)).json()["detail"] == "password_change_required"
    tj = ready("judy@x.org", "temp12")
    assert c.post("/coord/volunteers", headers=H(tj), json={"name": "Gift", "email": "gift@x.org", "school_id": s1, "cohort": 1, "temporary_password": "temp12"}).status_code == 200
    c.post("/coord/volunteers", headers=H(tj), json={"name": "Abby", "email": "abby@x.org", "school_id": s1, "cohort": 2, "temporary_password": "temp12"})
    tg = ready("gift@x.org", "temp12"); ta = ready("abby@x.org", "temp12")

    # volunteer cannot hit coordinator endpoints
    assert c.get("/coord/volunteers", headers=H(tg)).status_code == 403

    # attendance rules (V4)
    assert c.post("/attendance/check-out", headers=H(tg)).status_code == 409
    assert c.post("/attendance/check-in", headers=H(tg)).json()["status"] == "checked_in"
    assert c.post("/attendance/check-in", headers=H(tg)).status_code == 409
    assert c.post("/attendance/check-out", headers=H(tg)).json()["less_than_a_minute"] is True
    assert c.get("/attendance/today", headers=H(tg)).json()["status"] == "checked_out"

    # profile + school counts stored once per school (V10)
    c.put("/me/profile", headers=H(tg), json={"phone": "0712", "classes_supported": "Grade 3", "school_boys": 100, "school_girls": 90})
    c.put("/me/profile", headers=H(ta), json={"school_boys": 110, "school_girls": 95})
    sc = c.get("/coord/schools", headers=H(tj)).json()["items"][0]
    assert (sc["boys"], sc["girls"], sc["total"]) == (110, 95, 205)

    # learners + sessions (V6-V8)
    r = c.post("/tarl/learners", headers=H(tg), json={"learners": [{"name": "Daniel", "gender": "boy", "baseline_level": "Paragraph"}, {"name": "Ann", "gender": "girl", "baseline_level": "Story"}]})
    assert r.json()["created"] == 2
    assert c.post("/tarl/learners", headers=H(tg), json={"learners": [{"name": "X", "gender": "boy", "baseline_level": "Nope"}]}).status_code == 422
    t = c.post("/tarl/sessions", headers=H(tg)).json()
    sid, lid = t["sessions"][0]["id"], t["learners"][0]["id"]
    c.put(f"/tarl/sessions/{sid}/records", headers=H(tg), json={"records": [{"learner_id": lid, "present": True, "progress": "improving", "note": "read 8 words"}]})
    lst = c.get(f"/coord/tarl/schools/{s1}/learners", headers=H(tj)).json()
    assert (lst["total"], lst["boys"], lst["girls"]) == (2, 1, 1)
    prog = c.get(f"/coord/tarl/learners/{lid}", headers=H(tj)).json()
    assert prog["volunteer"] == "Gift" and prog["sessions"][0]["progress"] == "improving"

    # coordinator hours + banner counted from data (C3/C4)
    v = c.get("/coord/volunteers", headers=H(tj)).json()
    assert v["banner"] == {"volunteers": 2, "schools": 1} and [x["name"] for x in v["items"]] == ["Abby", "Gift"]
    wk = c.get(f"/coord/volunteers/{v['items'][1]['id']}/week", headers=H(tj)).json()
    assert len(wk["days"]) == 5

    # announcements (C9, V9, S8)
    assert c.post("/coord/announcements", headers=H(tj), json={"text": "Training Friday", "audience": "cohort1"}).json()["status"] == "sent"
    assert c.get("/inbox/unread-count", headers=H(tg)).json()["unread_count"] == 1
    assert c.get("/inbox/unread-count", headers=H(ta)).json()["unread_count"] == 0     # cohort 2 not targeted
    past = (datetime.now() - timedelta(hours=1)).isoformat()
    assert c.post("/coord/announcements", headers=H(tj), json={"text": "x", "audience": "everyone", "schedule_at": past}).status_code == 422
    fut = (datetime.now() + timedelta(days=1)).isoformat()
    a = c.post("/coord/announcements", headers=H(tj), json={"text": "Later", "audience": "everyone", "schedule_at": fut}).json()
    assert a["status"] == "scheduled"
    with SessionLocal() as db:                               # simulate time passing
        db.get(Announcement, a["id"]).scheduled_at = utcnow() - timedelta(seconds=1); db.commit()
        assert send_due(db) == 1
    assert c.get("/inbox/unread-count", headers=H(ta)).json()["unread_count"] == 1
    c.post("/admin/app-announcements", headers=H(sa), json={"text": "App update"})
    assert c.get("/inbox", headers=H(tj)).json()["unread_count"] == 1                   # coordinators get app notices too
    c.post("/inbox/mark-read", headers=H(tg))
    assert c.get("/inbox/unread-count", headers=H(tg)).json()["unread_count"] == 0

    # AI proxy (V11) — fake the model call
    ai.call_ai = lambda s, u: {"title": "Week plan", "days": [{"day": datetime.now().strftime("%A"), "activities": ["Read"]}]}
    assert c.post("/ai/chat", headers=H(tg), json={"action": "classroom_plan", "prompt": "Grade 3 English"}).json()["saved_id"]
    assert c.post("/ai/chat", headers=H(tg), json={"action": "todays_lesson"}).json()["lesson"] is not None
    ai.call_ai = lambda s, u: (_ for _ in ()).throw(RuntimeError("down"))
    assert c.post("/ai/chat", headers=H(tg), json={"action": "quiz"}).status_code == 503

    # lost password: coordinator issues a new temporary password, volunteer must change it again (decision D10)
    aid = [x for x in c.get("/admin/volunteers", headers=H(sa)).json()["items"] if x["name"] == "Abby"][0]["id"]
    assert c.post(f"/coord/volunteers/{aid}/reset-password", headers=H(tj), json={"temporary_password": "reset12"}).status_code == 200
    assert login("abby@x.org", "newpass123").status_code == 401
    assert login("abby@x.org", "reset12").json()["user"]["must_change_password"] is True
    assert c.post(f"/coord/volunteers/{aid}/reset-password", headers=H(tg), json={"temporary_password": "reset12"}).status_code == 403

    # forgotten check-out is flagged, not guessed (decision D1)
    ta2 = ready("abby@x.org", "reset12")
    c.post("/attendance/check-in", headers=H(ta2))
    wk = c.get(f"/coord/volunteers/{aid}/week", headers=H(tj)).json()
    from app.core import today_local
    if today_local().weekday() < 5:
        assert wk["has_incomplete_days"] is True and wk["total_minutes"] == 0

    # change school keeps history; deactivate blocks login but keeps data (S6)
    s2 = c.post("/admin/schools", headers=H(sa), json={"name": "Maua Primary"}).json()["id"]
    gid = c.get("/admin/volunteers", headers=H(sa)).json()["items"][1]["id"]
    c.post(f"/admin/volunteers/{gid}/change-school", headers=H(sa), json={"school_id": s2})
    assert c.get(f"/coord/tarl/schools/{s1}/learners", headers=H(tj)).json()["total"] == 2
    c.post(f"/admin/volunteers/{gid}/deactivate", headers=H(sa))
    assert login("gift@x.org", "newpass123").status_code == 403
    assert c.get("/me", headers=H(tg)).status_code == 403
    assert c.get(f"/coord/tarl/learners/{lid}", headers=H(tj)).status_code == 200

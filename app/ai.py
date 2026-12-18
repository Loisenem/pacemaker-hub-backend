import os, json
import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from .core import get_db, require, today_local, week_monday
from .models import *

router = APIRouter(prefix="/ai", tags=["ai"])
vol = require("volunteer")
AI_MODEL = os.getenv("AI_MODEL", "claude-sonnet-5-5")

STRUCTURE = ('Reply with JSON only, no markdown: {"title": str, "days": [{"day": "Monday", "activities": [str]}]}. '
             'For short replies (ideas, games, quiz) use a single day entry named "Today".')

def call_ai(system: str, user: str) -> dict:
    """Server-side AI call. The key lives in ANTHROPIC_API_KEY on the server only."""
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key: raise RuntimeError("no key configured")
    r = httpx.post("https://api.anthropic.com/v1/messages", timeout=40,
                   headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                   json={"model": AI_MODEL, "max_tokens": 1500, "system": system, "messages": [{"role": "user", "content": user}]})
    r.raise_for_status()
    text = "".join(b.get("text", "") for b in r.json()["content"])
    return json.loads(text.strip().removeprefix("```json").removesuffix("```").strip())

def context(db, u):
    school = db.get(School, u.school_id) if u.school_id else None
    levels = dict(db.execute(select(Learner.baseline_level, func.count()).where(Learner.volunteer_id == u.id).group_by(Learner.baseline_level)).all())
    return {"name": u.name, "school": school.name if school else None, "classes": u.classes_supported,
            "subjects": u.subjects_supported, "week_start": week_monday(today_local()).isoformat(), "learner_levels": levels}

def latest(db, u, typ):
    return db.scalar(select(AiPlan).where(AiPlan.volunteer_id == u.id, AiPlan.type == typ, AiPlan.week_start == week_monday(today_local())).order_by(AiPlan.id.desc()))

@router.get("/greeting")
def greeting(u: User = Depends(vol), db: Session = Depends(get_db)):
    today = today_local().strftime("%A")
    cp = latest(db, u, "classroom")
    lesson = next((d for d in cp.content.get("days", []) if d["day"] == today), None) if cp else None
    return {"name": u.name, "has_tarl_plan": latest(db, u, "tarl") is not None, "has_lesson_today": lesson is not None}

class ChatIn(BaseModel):
    action: str       # tarl_plan | new_tarl_plan | classroom_plan | my_plans | todays_lesson | teaching_ideas | games | quiz
    prompt: str | None = None

@router.post("/chat")
def chat(b: ChatIn, u: User = Depends(vol), db: Session = Depends(get_db)):
    if b.action == "my_plans":
        rows = db.scalars(select(AiPlan).where(AiPlan.volunteer_id == u.id, AiPlan.type == "classroom").order_by(AiPlan.id.desc())).all()
        return {"plans": [{"id": p.id, "week_start": p.week_start.isoformat(), "content": p.content} for p in rows]}
    if b.action == "todays_lesson":
        cp = latest(db, u, "classroom"); today = today_local().strftime("%A")
        lesson = next((d for d in cp.content.get("days", []) if d["day"] == today), None) if cp else None
        return {"lesson": lesson}                      # null => app offers a game or ideas
    prompts = {
        "tarl_plan": "Make this week's TaRL plan for my reading sessions, grouped by learner reading level.",
        "new_tarl_plan": "Make a fresh TaRL plan for this week, grouped by learner reading level.",
        "classroom_plan": f"Make a weekly classroom plan following the Kenyan KICD curriculum, day by day. Request: {b.prompt}",
        "teaching_ideas": "Give 5 short teaching ideas for my grade and subjects.",
        "games": "Give 3 short classroom games for my grade and subjects.",
        "quiz": "Make a 5-question quiz for my grade and subjects."}
    if b.action not in prompts: raise HTTPException(422, "unknown_action")
    if b.action == "tarl_plan" and (p := latest(db, u, "tarl")): return {"plan": p.content, "saved_id": p.id}
    system = "You are a teaching assistant for volunteers in Kenyan primary schools. " + STRUCTURE
    try:
        content = call_ai(system, f"Volunteer context: {json.dumps(context(db, u))}\n\n{prompts[b.action]}")
    except Exception:
        raise HTTPException(503, "The teaching assistant is busy right now. Please try again in a moment.")
    saved = None
    if b.action in ("tarl_plan", "new_tarl_plan", "classroom_plan"):
        p = AiPlan(volunteer_id=u.id, week_start=week_monday(today_local()), type="tarl" if "tarl" in b.action else "classroom", content=content)
        db.add(p); db.commit(); saved = p.id
    return {"plan": content, "saved_id": saved}

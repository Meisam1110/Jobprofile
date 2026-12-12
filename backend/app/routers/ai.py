"""AI assistant endpoints (Module 15)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..security import CurrentUser, get_current_user, write_allowed
from ..services import access
from ..services import ai as ai_service
from ..services.similarity import INDEX
from ..services.versioning import audit

router = APIRouter(prefix="/api/ai", tags=["ai"], dependencies=[Depends(get_current_user)])


@router.get("/tasks")
def list_tasks():
    return {"tasks": ai_service.TASKS, "generative_provider_configured": ai_service.anthropic_available()}


@router.post("", response_model=schemas.AIResponse)
def run_ai(payload: schemas.AIRequest, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    write_allowed(user)
    if not user.at_least("hr"):  # the corpus the AI works from is the whole library, drafts included
        raise HTTPException(403, "AI assistance is available to HR authors")
    if payload.task not in ai_service.TASKS:
        raise HTTPException(400, f"Unknown task. Available: {', '.join(ai_service.TASKS)}")
    profile = None
    if payload.profile_id:
        profile = db.get(models.JobProfile, payload.profile_id)
        if not profile or not access.can_view_working(db, user, profile):  # the AI only gets context the user may see
            raise HTTPException(404, "Job profile not found")
    if payload.task in {"find_successors", "match_employees", "capability_gap"} and not user.at_least("manager"):
        raise HTTPException(403, "Talent insights require role 'manager' or higher")
    if payload.task in {"find_successors", "match_employees", "capability_gap", "executive_summary", "suggest_career_path",
                        "suggest_learning", "find_missing_skills", "capability_gap", "future_skills"} and not profile and not payload.job_title:
        raise HTTPException(422, "This task needs a profile (profile_id) or a job title")
    provider, result, warning = ai_service.run_task(
        db, payload.task, profile=profile, job_title=payload.job_title, text=payload.text,
        question=payload.question, target_language=payload.target_language)
    audit(db, user.username, f"ai:{payload.task}", "profile", payload.profile_id or "", {"provider": provider})
    db.commit()
    return {"task": payload.task, "provider": provider, "result": result, "warning": warning}


@router.get("/similar/{profile_id}")
def similar(profile_id: int, top: int = 10, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    prof = db.get(models.JobProfile, profile_id)
    if not user.at_least("hr") or not prof or not access.can_view_working(db, user, prof):
        raise HTTPException(404, "Job profile not found")
    results = []
    for pid, score in INDEX.similar(db, profile_id=profile_id, top=top):
        p = db.get(models.JobProfile, pid)
        results.append({"id": pid, "job_title": p.job_title, "grade": p.grade.code if p.grade else "",
                        "division": p.division.name if p.division else "", "similarity": score})
    return results

"""Key indicators for managers, HR business partners and HR, always limited to what the signed-in person may see, with drill-down lists."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from .. import models
from ..database import get_db
from ..security import CurrentUser, require_role
from ..services import access, translations, wfengine
from ..services import workflow as wf

router = APIRouter(prefix="/api/indicators", tags=["indicators"])


def _scope_positions(db: Session, user: CurrentUser) -> list[models.Position]:
    """Active positions in the user's scope: the denominator of the coverage indicator."""
    query = db.query(models.Position).filter(models.Position.status != "frozen")
    if not access.is_privileged(user):
        emp_ids = access.scope_employee_ids(db, user) or []
        pos_ids = {a.position_id for a in access.valid_assignments(db, emp_ids)}
        units = access.covered_units(db, user)
        cond = models.Position.id.in_(pos_ids or {-1})
        query = query.filter(or_(cond, models.Position.org_unit_id.in_(units)) if units else cond)
    return query.all()


def _profiles(db: Session, user: CurrentUser) -> list[models.JobProfile]:
    ids = access.visible_profile_ids(db, user)
    q = db.query(models.JobProfile).filter(models.JobProfile.is_active.is_(True), models.JobProfile.is_template.is_(False))
    if ids is not None:
        q = q.filter(models.JobProfile.id.in_(ids or {-1}))
    return q.all()


def compute(db: Session, user: CurrentUser) -> dict:
    now = models.utcnow()
    profiles = _profiles(db, user)
    pid = {p.id for p in profiles}
    positions = _scope_positions(db, user)
    covered = [p for p in positions if p.profile_id and access.current_published_version(db, p.profile_id) is not None]
    uncovered = [p for p in positions if p not in covered]
    items: dict[str, list[dict]] = {}
    prof_item = lambda p, detail="": {"profile_id": p.id, "job_title": p.job_title, "job_code": p.job_code, "detail": detail}

    items["positions_without_current_version"] = [{"position_code": p.position_code, "title": p.title, "profile_id": p.profile_id,
                                                  "detail": "no job linked" if not p.profile_id else "job has no current published version"} for p in uncovered]
    no_owner = [p for p in profiles if not (p.owner or p.created_by)]
    items["profiles_without_owner"] = [prof_item(p) for p in no_owner]
    overdue_tasks = [t for t in db.query(models.ReviewTask).filter(models.ReviewTask.status == "open", models.ReviewTask.due_date < now).all() if t.profile_id in pid]
    items["overdue_reviews"] = [prof_item(db.get(models.JobProfile, t.profile_id), f"due {t.due_date:%Y-%m-%d}, owner {t.owner or '-'}") for t in overdue_tasks]
    items["overdue_review_dates"] = [prof_item(p, f"review date {p.next_review_date:%Y-%m-%d}") for p in profiles
                                     if p.status == "Published" and p.next_review_date and p.next_review_date < now]
    # approval time: configurable workflow requests, plus the events of the linear workflow
    hours = [(r.finished_at - r.created_at).total_seconds() / 3600 for r in db.query(models.WorkflowRequest).filter_by(status="approved").all() if r.finished_at and r.profile_id in pid]
    if not hours:
        for p in profiles:
            evs = db.query(models.WorkflowEvent).filter_by(profile_id=p.id).order_by(models.WorkflowEvent.created_at).all()
            start = next((e for e in evs if e.from_state == "Draft" and e.to_state not in ("Draft", "Published", "Archived")), None)
            end = next((e for e in reversed(evs) if e.to_state == "Published"), None)
            if start and end and end.created_at >= start.created_at:
                hours.append((end.created_at - start.created_at).total_seconds() / 3600)
    delayed = [(req, t) for req, t in ((t.request, t) for t in db.query(models.WorkflowTask).filter(models.WorkflowTask.status == "pending", models.WorkflowTask.due_at.isnot(None), models.WorkflowTask.due_at < now).all())
               if req.status == "open" and req.profile_id in pid or access.is_privileged(user) and req.status == "open"]
    items["delayed_steps"] = [prof_item(db.get(models.JobProfile, req.profile_id), f"{t.step_name}: due {t.due_at:%Y-%m-%d}") for req, t in delayed]
    cfg = wf.get_setting if False else None
    tr = {"approved": 0, "needs_review": 0, "missing": 0, "draft": 0}
    items["translation_incomplete"] = []
    for p in profiles:
        summ = translations.status_summary(p, translations.get_row(db, p, "en", create=False))
        for k, v in summ["counts"].items():
            if k in tr:
                tr[k] += v
        if not summ["complete"]:
            items["translation_incomplete"].append(prof_item(p, ", ".join(f"{k}={v}" for k, v in summ["counts"].items() if k != "approved")))
    with_comp = [p for p in profiles if any(pc.competency and pc.competency.code for pc in p.profile_competencies)]
    items["profiles_without_library_competency"] = [prof_item(p) for p in profiles if p not in with_comp]
    total_resp = sum(len(p.responsibilities) for p in profiles)
    linked = sum(len({int(r) for pc in p.profile_competencies for r in (pc.responsibility_refs or []) if str(r).isdigit()}) for p in profiles)
    pct = lambda a, b: round(100 * a / b, 1) if b else None
    metrics = {
        "position_coverage": {"value": pct(len(covered), len(positions)), "numerator": len(covered), "denominator": len(positions), "drill": "positions_without_current_version",
                              "note": "active positions in your scope with a current published version"},
        "profiles_without_owner": {"value": len(no_owner), "drill": "profiles_without_owner"},
        "overdue_reviews": {"value": len(overdue_tasks), "drill": "overdue_reviews"},
        "overdue_review_dates": {"value": len(items["overdue_review_dates"]), "drill": "overdue_review_dates"},
        "avg_approval_hours": {"value": round(sum(hours) / len(hours), 1) if hours else None, "sample": len(hours), "drill": None},
        "delayed_steps": {"value": len(delayed), "drill": "delayed_steps"},
        "translation": {"value": tr, "drill": "translation_incomplete"},
        "competency_coverage": {"value": pct(len(with_comp), len(profiles)), "responsibilities_linked_percent": pct(linked, total_resp), "drill": "profiles_without_library_competency"},
    }
    return {"scope_profiles": len(profiles), "scope_positions": len(positions), "metrics": metrics, "_items": items}


@router.get("")
def indicators(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("manager"))):
    out = compute(db, user)
    out.pop("_items")
    return out


@router.get("/items")
def drill(metric: str, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("manager"))):
    """The list behind an indicator (same scope, same rules)."""
    items = compute(db, user)["_items"]
    if metric not in items:
        raise HTTPException(404, f"Unknown indicator list. Use one of: {', '.join(items)}")
    return {"metric": metric, "items": items[metric][:500], "total": len(items[metric])}

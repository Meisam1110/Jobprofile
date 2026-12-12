"""Work queue (approvals awaiting me), notifications and change-request triage."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from .. import models, schemas
from ..database import get_db
from ..security import CurrentUser, get_current_user, require_role, write_allowed
from ..services import notifications as notif
from ..services import workflow as wf
from ..services.settingsvc import get_setting
from ..services.versioning import audit

router = APIRouter(prefix="/api", tags=["inbox"], dependencies=[Depends(get_current_user)])


@router.get("/tasks")
def my_tasks(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """Profiles waiting for the current user's action, plus their own drafts."""
    cfg = get_setting(db, "workflow")
    actionable = [s for s in wf.all_stages(cfg) if wf.may_act(cfg, user.role, *wf.stage_actor_role(cfg, s))]
    waiting = []
    if actionable:
        rows = (db.query(models.JobProfile).options(joinedload(models.JobProfile.grade), joinedload(models.JobProfile.division))
                .filter(models.JobProfile.status.in_(actionable)).order_by(models.JobProfile.updated_at).limit(200).all())
        for p in rows:
            last = db.query(func.max(models.WorkflowEvent.created_at)).filter_by(profile_id=p.id).scalar()
            waiting.append({"id": p.id, "job_title": p.job_title, "job_code": p.job_code, "status": p.status,
                            "grade": p.grade.code if p.grade else "", "division": p.division.name if p.division else "",
                            "waiting_since": last or p.updated_at, "created_by": p.created_by})
    from ..services import wfengine

    for req, t in wfengine.pending_for(db, user):
        prof = db.get(models.JobProfile, req.profile_id)
        waiting.append({"id": prof.id, "job_title": prof.job_title, "job_code": prof.job_code, "status": t.step_name, "grade": prof.grade.code if prof.grade else "",
                        "division": prof.division.name if prof.division else "", "waiting_since": t.created_at, "created_by": prof.created_by})
    drafts = []
    if user.at_least("hr"):
        for p in (db.query(models.JobProfile).filter(models.JobProfile.status == "Draft", models.JobProfile.is_active.is_(True),
                                                      models.JobProfile.created_by == user.username).order_by(models.JobProfile.updated_at.desc()).limit(20).all()):
            drafts.append({"id": p.id, "job_title": p.job_title, "job_code": p.job_code, "updated_at": p.updated_at})
    open_requests = db.query(func.count(models.ChangeRequest.id)).filter_by(status="open").scalar() if user.at_least("hr") else 0
    return {"awaiting_my_action": waiting, "my_drafts": drafts, "open_change_requests": open_requests}


# ----------------------------------------------------------- notifications
@router.get("/notifications", response_model=list[schemas.NotificationOut])
def notifications(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user), unread: bool = False, limit: int = 50):
    query = db.query(models.Notification).filter_by(username=user.username)
    if unread:
        query = query.filter_by(is_read=False)
    return query.order_by(models.Notification.id.desc()).limit(min(limit, 200)).all()


@router.get("/notifications/unread-count")
def unread_count(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return {"count": db.query(func.count(models.Notification.id)).filter_by(username=user.username, is_read=False).scalar()}


@router.post("/notifications/{notif_id}/read")
def mark_read(notif_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    row = db.get(models.Notification, notif_id)
    if row and row.username == user.username:
        row.is_read = True
        db.commit()
    return {"ok": True}


@router.post("/notifications/read-all")
def mark_all_read(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    db.query(models.Notification).filter_by(username=user.username, is_read=False).update({"is_read": True})
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------- change requests
@router.get("/change-requests")
def list_change_requests(status: str = "", db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    query = db.query(models.ChangeRequest).options(joinedload(models.ChangeRequest.profile))
    if status:
        query = query.filter_by(status=status)
    return [{**schemas.ChangeRequestOut.model_validate(r).model_dump(), "profile_title": r.profile.job_title if r.profile else ""}
            for r in query.order_by(models.ChangeRequest.id.desc()).limit(300).all()]


class Resolution(BaseModel):
    status: str  # accepted | rejected
    note: str = ""


@router.post("/change-requests/{request_id}/resolve", response_model=schemas.ChangeRequestOut)
def resolve_change_request(request_id: int, payload: Resolution, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    req = db.get(models.ChangeRequest, request_id)
    if not req:
        raise HTTPException(404, "Change request not found")
    if req.status != "open":
        raise HTTPException(409, "This request was already resolved")
    if payload.status not in ("accepted", "rejected"):
        raise HTTPException(422, "Status must be 'accepted' or 'rejected'")
    req.status, req.resolution_note, req.resolved_by, req.resolved_at = payload.status, payload.note, user.username, models.utcnow()
    title = req.profile.job_title if req.profile else "a profile"
    if db.query(models.User.id).filter_by(username=req.requested_by).first():
        notif.notify(db, [req.requested_by], "change_resolved", f"Your suggestion for '{title}' was {payload.status}" + (f": {payload.note}" if payload.note else ""), req.profile_id)
    notif.emit_event(db, "change_request.resolved", f"Change request on '{title}' {payload.status} by {user.username}", {"id": req.id})
    audit(db, user.username, f"change_request:{payload.status}", "change_request", req.id)
    db.commit()
    return req

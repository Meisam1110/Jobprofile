"""Periodic review: policies, review tasks, campaigns and acknowledgements."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import models
from ..database import get_db
from ..security import CurrentUser, get_current_user, require_role, write_allowed
from ..services import access, periodic
from ..services import notifications as notif
from ..services.settingsvc import get_setting, set_setting
from ..services.versioning import audit
from .org import _parse_dt

router = APIRouter(prefix="/api", tags=["periodic-review"], dependencies=[Depends(get_current_user)])


def _task_out(db: Session, t: models.ReviewTask) -> dict:
    p = db.get(models.JobProfile, t.profile_id)
    return {"id": t.id, "profile_id": t.profile_id, "job_title": p.job_title if p else "", "job_code": p.job_code if p else "", "owner": t.owner, "due_date": t.due_date,
            "status": t.status, "overdue": t.status == "open" and t.due_date < models.utcnow(), "campaign_id": t.campaign_id, "decision_note": t.decision_note,
            "decided_by": t.decided_by, "decided_at": t.decided_at}


# ---------------------------------------------------------------- settings
@router.get("/review-settings")
def get_review_settings(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    policies = [{"id": p.id, "scope": p.scope, "scope_id": p.scope_id, "interval_months": p.interval_months, "reapproval_on_keep": p.reapproval_on_keep}
                for p in db.query(models.ReviewPolicy).order_by(models.ReviewPolicy.scope, models.ReviewPolicy.scope_id).all()]
    return {"settings": periodic.settings_of(db), "default_interval_months": int(get_setting(db, "workflow").get("review_cycle_months", 24)), "policies": policies}


@router.put("/review-settings")
def put_review_settings(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    cur = periodic.settings_of(db)
    new = {"lead_days": int(payload.get("lead_days", cur["lead_days"])), "remind_days": int(payload.get("remind_days", cur["remind_days"])),
           "ack_enabled": bool(payload.get("ack_enabled", cur["ack_enabled"]))}
    if not (0 <= new["lead_days"] <= 365 and 0 <= new["remind_days"] <= 90):
        raise HTTPException(422, "lead_days must be 0-365 and remind_days 0-90")
    set_setting(db, "review", new)
    audit(db, user.username, "review_settings", "settings", "review", new)
    db.commit()
    return new


@router.put("/review-policies")
def put_policy(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """Review interval for the organisation (scope org), a job family (family + id) or one job (job + id). The most specific wins."""
    scope, sid = payload.get("scope"), int(payload.get("scope_id") or 0)
    months = int(payload.get("interval_months") or 0)
    if scope not in ("org", "family", "job") or not 1 <= months <= 120 or (scope != "org" and not sid):
        raise HTTPException(422, "scope must be org, family or job (with scope_id) and interval_months between 1 and 120")
    if scope == "family" and not db.get(models.JobFamily, sid) or scope == "job" and not db.get(models.JobProfile, sid):
        raise HTTPException(404, "The family or job was not found")
    row = db.query(models.ReviewPolicy).filter_by(scope=scope, scope_id=sid if scope != "org" else 0).first()
    if row is None:
        row = models.ReviewPolicy(scope=scope, scope_id=sid if scope != "org" else 0)
        db.add(row)
    row.interval_months, row.reapproval_on_keep = months, bool(payload.get("reapproval_on_keep", False))
    audit(db, user.username, "review_policy", "settings", f"{scope}:{sid}", {"months": months})
    for prof in db.query(models.JobProfile).filter(models.JobProfile.approved_date.isnot(None)).all():  # next due dates follow the policy
        periodic.refresh_next_review(db, prof)
    db.commit()
    return {"scope": scope, "scope_id": row.scope_id, "interval_months": months, "reapproval_on_keep": row.reapproval_on_keep}


@router.delete("/review-policies/{policy_id}", status_code=204)
def delete_policy(policy_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    row = db.get(models.ReviewPolicy, policy_id)
    if row:
        db.delete(row)
        audit(db, user.username, "review_policy_delete", "settings", policy_id)
        db.commit()


@router.post("/review-run")
def run_now(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """Create due review tasks and send reminders / escalations now (also done by the daily background scan; repeating it is harmless)."""
    result = periodic.run(db)
    db.commit()
    return result


# -------------------------------------------------------------------- tasks
@router.get("/review-tasks")
def list_tasks(status: str = "", mine: bool = False, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    query = db.query(models.ReviewTask)
    if mine or not user.at_least("hrbp"):
        query = query.filter(models.ReviewTask.owner == user.username)
    if status:
        query = query.filter(models.ReviewTask.status == status)
    rows = query.order_by(models.ReviewTask.due_date).limit(500).all()
    if user.role == "hrbp" and not mine:
        scope = access.scope_profile_ids(db, user) or set()
        rows = [t for t in rows if t.profile_id in scope or t.owner == user.username]
    return [_task_out(db, t) for t in rows]


def _own_task(db: Session, task_id: int, user: CurrentUser) -> models.ReviewTask:
    t = db.get(models.ReviewTask, task_id)
    if not t or not (t.owner == user.username or user.at_least("hr")):
        raise HTTPException(404, "Review task not found")
    return t


@router.post("/review-tasks/{task_id}/keep-valid")
def keep_valid(task_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """The owner confirms, with a reason, that the current version is still valid. Depending on the policy the final approver has to confirm the decision."""
    write_allowed(user)
    t = _own_task(db, task_id, user)
    reason = str(payload.get("reason", "")).strip()
    if t.status != "open":
        raise HTTPException(409, "This review is already closed")
    if not reason:
        raise HTTPException(422, "A reason is required")
    prof = db.get(models.JobProfile, t.profile_id)
    t.decision_note, t.decided_by = reason, user.username
    if periodic.interval_months(db, prof)[1]:
        t.status = "awaiting_confirmation"
        notif.notify_role(db, "oa", "approval_pending", f"Review decision of '{prof.job_title}' waits for your confirmation (kept valid: {reason[:80]})", prof.id, exact=True)
    else:
        t.status, t.decided_at = "kept_valid", models.utcnow()
        periodic.refresh_next_review(db, prof)
    audit(db, user.username, "review_keep_valid", "profile", prof.id, {"task": t.id, "status": t.status})
    db.commit()
    return _task_out(db, t)


@router.post("/review-tasks/{task_id}/confirm")
def confirm(task_id: int, payload: dict = Body(default={}), db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """The final approver confirms (or sends back) a 'keep valid' decision when the policy requires re-approval."""
    write_allowed(user)
    t = db.get(models.ReviewTask, task_id)
    if not t or t.status != "awaiting_confirmation":
        raise HTTPException(404, "No decision is waiting for confirmation")
    from ..services import workflow as wf

    cfg = get_setting(db, "workflow")
    if not wf.may_act(cfg, user.role, wf.final_role(cfg), True):
        raise HTTPException(403, "Only the final approver confirms a review decision")
    if payload.get("approve", True):
        t.status, t.decided_at = "kept_valid", models.utcnow()
        periodic.refresh_next_review(db, db.get(models.JobProfile, t.profile_id))
    else:
        t.status, t.decision_note = "open", (t.decision_note + " | returned: " + str(payload.get("comment", ""))).strip()
    audit(db, user.username, "review_confirm", "profile", t.profile_id, {"task": t.id, "approved": bool(payload.get("approve", True))})
    db.commit()
    return _task_out(db, t)


@router.post("/review-tasks/{task_id}/propose-change")
def propose_change(task_id: int, payload: dict = Body(default={}), db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    write_allowed(user)
    t = _own_task(db, task_id, user)
    if t.status != "open":
        raise HTTPException(409, "This review is already closed")
    prof = db.get(models.JobProfile, t.profile_id)
    t.status, t.decided_by, t.decided_at, t.decision_note = "change_proposed", user.username, models.utcnow(), str(payload.get("note", ""))
    notif.notify_role(db, "hr", "review_task", f"A change to '{prof.job_title}' was proposed during its review by {user.username}", prof.id, exclude=user.username)
    audit(db, user.username, "review_propose_change", "profile", prof.id, {"task": t.id})
    db.commit()
    return _task_out(db, t)


@router.post("/review-tasks/{task_id}/reassign")
def reassign(task_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    t = db.get(models.ReviewTask, task_id)
    to = str(payload.get("owner", "")).strip()
    if not t or not db.query(models.User.id).filter_by(username=to, is_active=True).first():
        raise HTTPException(404, "Task or user not found")
    t.owner = to
    notif.notify(db, [to], "review_task", f"Review task reassigned to you: '{db.get(models.JobProfile, t.profile_id).job_title}'", t.profile_id)
    audit(db, user.username, "review_reassign", "profile", t.profile_id, {"to": to})
    db.commit()
    return _task_out(db, t)


# ---------------------------------------------------------------- campaigns
@router.post("/review-campaigns", status_code=201)
def create_campaign(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    name = str(payload.get("name", "")).strip()
    due = _parse_dt(payload.get("due_date"), "due_date")
    if not name or due is None:
        raise HTTPException(422, "A name and a due date are required")
    filters = {"unit_ids": [int(u) for u in payload.get("unit_ids", [])], "family_ids": [int(f) for f in payload.get("family_ids", [])]}
    c = models.ReviewCampaign(name=name, filters=filters, due_date=due, created_by=user.username)
    db.add(c)
    db.flush()
    created = _fill(db, c)
    audit(db, user.username, "review_campaign", "campaign", c.id, {"tasks": created})
    db.commit()
    return {"id": c.id, "name": c.name, "tasks_created": created, **periodic.campaign_progress(db, c)}


def _fill(db: Session, c: models.ReviewCampaign) -> int:
    created = 0
    for p in periodic.campaign_profiles(db, c.filters):
        if periodic._create(db, p, f"campaign:{c.id}", c.due_date, c.id):
            created += 1
    return created


@router.get("/review-campaigns")
def list_campaigns(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hrbp"))):
    return [{"id": c.id, "name": c.name, "due_date": c.due_date, "status": c.status, "created_by": c.created_by, **periodic.campaign_progress(db, c)}
            for c in db.query(models.ReviewCampaign).order_by(models.ReviewCampaign.id.desc()).all()]


@router.get("/review-campaigns/{campaign_id}")
def get_campaign(campaign_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hrbp"))):
    c = db.get(models.ReviewCampaign, campaign_id)
    if not c:
        raise HTTPException(404, "Campaign not found")
    tasks = db.query(models.ReviewTask).filter_by(campaign_id=c.id).order_by(models.ReviewTask.due_date).all()
    return {"id": c.id, "name": c.name, "due_date": c.due_date, "status": c.status, "filters": c.filters, **periodic.campaign_progress(db, c), "tasks": [_task_out(db, t) for t in tasks]}


@router.post("/review-campaigns/{campaign_id}/{action}")
def campaign_action(campaign_id: int, action: str, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """rerun (add tasks for newly matching jobs, never duplicates) | remind (once a day per task) | escalate (overdue -> HR, once) | close"""
    c = db.get(models.ReviewCampaign, campaign_id)
    if not c:
        raise HTTPException(404, "Campaign not found")
    now, result = models.utcnow(), {}
    if action == "rerun":
        result["tasks_created"] = _fill(db, c)
    elif action == "remind":
        n = 0
        for t in db.query(models.ReviewTask).filter_by(campaign_id=c.id, status="open").all():
            if t.last_reminder_at is None or t.last_reminder_at < now - timedelta_1d():
                periodic._to_owner(db, t, db.get(models.JobProfile, t.profile_id), "review_reminder", f"Reminder: review of '{db.get(models.JobProfile, t.profile_id).job_title}' ({c.name}) is due {t.due_date:%Y-%m-%d}")
                t.last_reminder_at = now
                n += 1
        result["reminded"] = n
    elif action == "escalate":
        n = 0
        for t in db.query(models.ReviewTask).filter_by(campaign_id=c.id, status="open").all():
            if t.due_date < now and t.escalated_at is None:
                notif.notify_role(db, "hr", "review_overdue", f"Overdue ({c.name}): '{db.get(models.JobProfile, t.profile_id).job_title}' - owner {t.owner or 'none'}", t.profile_id)
                t.escalated_at = now
                n += 1
        result["escalated"] = n
    elif action == "close":
        c.status = "closed"
        for t in db.query(models.ReviewTask).filter_by(campaign_id=c.id, status="open").all():
            t.status = "cancelled"
    else:
        raise HTTPException(404, "Unknown action")
    audit(db, user.username, f"review_campaign_{action}", "campaign", c.id, result)
    db.commit()
    return {**result, **periodic.campaign_progress(db, c)}


def timedelta_1d():
    from datetime import timedelta

    return timedelta(days=1)


# ----------------------------------------------------------- acknowledgement
@router.post("/me/profile/{profile_id}/acknowledge")
def acknowledge(profile_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """The employee confirms they received the current published version. This is not an approval."""
    if not periodic.settings_of(db)["ack_enabled"]:
        raise HTTPException(409, "Acknowledgement is not enabled")
    snap = access.can_view_published(db, user, profile_id)
    if snap is None or user.via == "api_key":
        raise HTTPException(404, "Job profile not found")
    if not db.query(models.ProfileAck.id).filter_by(profile_id=profile_id, version_no=snap.version_no, username=user.username).first():
        db.add(models.ProfileAck(profile_id=profile_id, version_no=snap.version_no, username=user.username))
        audit(db, user.username, "acknowledge", "profile", profile_id, {"version": snap.version_no})
        db.commit()
    return {"profile_id": profile_id, "version_no": snap.version_no, "acknowledged": True}


@router.get("/profiles/{profile_id}/acknowledgements")
def list_acknowledgements(profile_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hrbp"))):
    snap = access.current_published_version(db, profile_id)
    if snap is None or (access.scope_profile_ids(db, user) is not None and profile_id not in access.scope_profile_ids(db, user)):
        raise HTTPException(404, "Job profile not found")
    done = {a.username for a in db.query(models.ProfileAck).filter_by(profile_id=profile_id, version_no=snap.version_no).all()}
    rows = []
    for emp in periodic.holders(db, profile_id):
        users = db.query(models.User).filter_by(employee_id=emp.id).all()
        rows.append({"employee": emp.full_name, "employee_no": emp.employee_no, "acknowledged": any(u.username in done for u in users), "has_account": bool(users)})
    return {"version_no": snap.version_no, "holders": len(rows), "acknowledged": sum(r["acknowledged"] for r in rows), "items": rows}

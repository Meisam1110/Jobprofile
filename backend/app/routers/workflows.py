"""Configurable approval workflows: definitions (versioned), validation, preview, requests, my tasks, delegations, engine switch."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models
from ..database import get_db
from ..security import CurrentUser, get_current_user, require_role, write_allowed
from ..services import rbac, wfengine
from ..services import workflow as wf
from ..services.settingsvc import get_setting, set_setting
from ..services.versioning import audit

router = APIRouter(prefix="/api", tags=["workflows"], dependencies=[Depends(get_current_user)])


def _def_out(d: models.WorkflowDefinition, full: bool = False) -> dict:
    out = {"id": d.id, "name": d.name, "version": d.version, "is_active": d.is_active, "created_by": d.created_by, "created_at": d.created_at,
           "steps": len(d.definition.get("steps", []))}
    if full:
        out["definition"] = d.definition
    return out


def _final_role(db: Session) -> str:
    return wf.final_role(get_setting(db, "workflow"))


def _custom(db: Session) -> list[str]:
    return [r.key for r in db.query(models.Role).all()]


@router.get("/workflows")
def list_definitions(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    rows = db.query(models.WorkflowDefinition).order_by(models.WorkflowDefinition.name, models.WorkflowDefinition.version.desc()).all()
    return {"engine": get_setting(db, "workflow").get("engine", "linear"), "final_approval_role": _final_role(db), "items": [_def_out(d) for d in rows]}


@router.get("/workflows/{def_id}")
def get_definition(def_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    d = db.get(models.WorkflowDefinition, def_id)
    if not d:
        raise HTTPException(404, "Workflow not found")
    return _def_out(d, full=True)


@router.post("/workflows/validate")
def validate_definition(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    errors = wfengine.validate(payload.get("definition") or {}, _final_role(db), _custom(db))
    return {"valid": not errors, "errors": errors}


@router.post("/workflows/preview")
def preview_definition(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """Dry run for a sample job: which steps apply and who would have to approve."""
    defn = payload.get("definition")
    if payload.get("definition_id"):
        d = db.get(models.WorkflowDefinition, int(payload["definition_id"]))
        defn = d.definition if d else None
    if not defn:
        raise HTTPException(422, "Provide a definition or definition_id")
    errors = wfengine.validate(defn, _final_role(db), _custom(db))
    profile = db.get(models.JobProfile, int(payload["profile_id"])) if payload.get("profile_id") else None
    if payload.get("profile_id") and profile is None:
        raise HTTPException(404, "Job profile not found")
    return {"valid": not errors, "errors": errors, "steps": wfengine.preview(db, defn, profile, str(payload.get("submitter") or user.username)) if profile else
            wfengine.preview(db, defn, None, user.username)}


@router.post("/workflows", status_code=201)
def create_definition(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("admin", "manage_workflow"))):
    """Save a new, immutable version of a workflow (not active until it is activated)."""
    write_allowed(user)
    name = str(payload.get("name", "")).strip()
    defn = payload.get("definition") or {}
    errors = wfengine.validate(defn, _final_role(db), _custom(db))
    if not name:
        errors.append("A name is required")
    if errors:
        raise HTTPException(422, {"message": "The workflow is not valid", "issues": errors})
    version = (db.query(func.max(models.WorkflowDefinition.version)).filter_by(name=name).scalar() or 0) + 1
    d = models.WorkflowDefinition(name=name, version=version, definition=defn, created_by=user.username)
    db.add(d)
    audit(db, user.username, "workflow_create", "workflow", f"{name} v{version}")
    db.commit()
    return _def_out(d, full=True)


@router.post("/workflows/{def_id}/activate")
def activate_definition(def_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("admin", "manage_workflow"))):
    """Make this version the one new submissions use. Requests that are already open keep the version they were submitted with."""
    d = db.get(models.WorkflowDefinition, def_id)
    if not d:
        raise HTTPException(404, "Workflow not found")
    errors = wfengine.validate(d.definition, _final_role(db), _custom(db))
    if errors:
        raise HTTPException(422, {"message": "The workflow is not valid", "issues": errors})
    db.query(models.WorkflowDefinition).update({"is_active": False})
    d.is_active = True
    audit(db, user.username, "workflow_activate", "workflow", f"{d.name} v{d.version}")
    db.commit()
    return _def_out(d)


@router.post("/workflows/seed-default", status_code=201)
def seed_default(db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("admin", "manage_workflow"))):
    """Create the sample chain (manager -> HRBP + organisation structure in parallel -> final approval) and activate it."""
    import copy

    version = (db.query(func.max(models.WorkflowDefinition.version)).filter_by(name="Default").scalar() or 0) + 1
    defn = copy.deepcopy(wfengine.DEFAULT_DEFINITION)
    errors = wfengine.validate(defn, _final_role(db), _custom(db))
    if errors:
        raise HTTPException(422, {"message": "The sample workflow does not fit the configured final approver", "issues": errors})
    db.query(models.WorkflowDefinition).update({"is_active": False})
    d = models.WorkflowDefinition(name="Default", version=version, definition=defn, is_active=True, created_by=user.username)
    db.add(d)
    audit(db, user.username, "workflow_seed", "workflow", f"Default v{version}")
    db.commit()
    return _def_out(d, full=True)


@router.put("/workflows-engine")
def set_engine(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("admin", "manage_workflow"))):
    engine = payload.get("engine")
    if engine not in ("linear", "definitions"):
        raise HTTPException(422, "engine must be 'linear' or 'definitions'")
    if engine == "definitions" and wfengine.active_definition(db) is None:
        raise HTTPException(409, "Activate a workflow definition first")
    busy = db.query(models.JobProfile).filter(models.JobProfile.status.in_(wf.all_stages(get_setting(db, "workflow")) + [wfengine.IN_APPROVAL])).all()
    if busy and not payload.get("return_in_flight_to_draft"):
        raise HTTPException(409, {"message": "Some profiles are in the middle of an approval; finish or withdraw them first, or pass return_in_flight_to_draft=true",
                                  "profiles": [p.id for p in busy][:50]})
    for prof in busy:  # their approval restarts under the new workflow
        open_req = wfengine.open_request(db, prof.id)
        if open_req is not None:
            wfengine.cancel_for_edit(db, prof, user)
        db.add(models.WorkflowEvent(profile_id=prof.id, event_type="transition", from_state=prof.status, to_state="Draft", actor=user.username, actor_role=user.role,
                                    comment="Returned to Draft: the approval workflow was switched"))
        prof.status = "Draft"
    cfg = get_setting(db, "workflow")
    set_setting(db, "workflow", {**cfg, "engine": engine})
    audit(db, user.username, "workflow_engine", "settings", engine)
    db.commit()
    return {"engine": engine}


@router.get("/workflow-requests")
def list_requests(profile_id: int | None = None, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    query = db.query(models.WorkflowRequest)
    if profile_id:
        query = query.filter_by(profile_id=profile_id)
    out = []
    for r in query.order_by(models.WorkflowRequest.id.desc()).limit(200).all():
        out.append({"id": r.id, "profile_id": r.profile_id, "status": r.status, "submitted_by": r.submitted_by, "workflow": f"{r.definition.name} v{r.definition.version}",
                    "created_at": r.created_at, "finished_at": r.finished_at,
                    "tasks": [{"id": t.id, "step": t.step_name, "status": t.status, "assignee_role": t.assignee_role, "assignee_user": t.assignee_user, "decided_by": t.decided_by,
                               "comment": t.comment, "due_at": t.due_at} for t in r.tasks]})
    return out


@router.get("/workflow-tasks")
def my_workflow_tasks(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return [{"task_id": t.id, "request_id": req.id, "profile_id": req.profile_id, "profile": db.get(models.JobProfile, req.profile_id).job_title, "step": t.step_name,
             "due_at": t.due_at, "overdue": bool(t.due_at and t.due_at < models.utcnow())} for req, t in wfengine.pending_for(db, user)]


@router.post("/workflows-deadlines")
def process_deadlines(db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("admin", "manage_workflow"))):
    result = wfengine.process_deadlines(db)
    db.commit()
    return result


# -------------------------------------------------------------- delegations
@router.get("/delegations")
def list_delegations(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    query = db.query(models.Delegation)
    if not user.at_least("admin"):
        query = query.filter((models.Delegation.from_user == user.username) | (models.Delegation.to_user == user.username))
    return [{"id": d.id, "from_user": d.from_user, "to_user": d.to_user, "start_date": d.start_date, "end_date": d.end_date} for d in query.order_by(models.Delegation.id.desc()).all()]


@router.post("/delegations", status_code=201)
def create_delegation(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """Name a temporary substitute for your approval tasks (an administrator can do it for anyone)."""
    from ..routers.org import _parse_dt

    write_allowed(user)
    if user.via == "api_key" or not user.at_least("manager"):
        raise HTTPException(403, "Only managers and above delegate approvals")
    frm = str(payload.get("from_user") or user.username)
    if frm != user.username and not user.at_least("admin"):
        raise HTTPException(403, "You can only delegate your own tasks")
    to = str(payload.get("to_user", "")).strip()
    if not to or to == frm or not db.query(models.User.id).filter_by(username=to, is_active=True).first():
        raise HTTPException(422, "Choose an active user other than yourself")
    start, end = _parse_dt(payload.get("start_date"), "start_date") or models.utcnow(), _parse_dt(payload.get("end_date"), "end_date")
    if end is not None and end < start:
        raise HTTPException(422, "The end date is before the start date")
    d = models.Delegation(from_user=frm, to_user=to, start_date=start, end_date=end, created_by=user.username)
    db.add(d)
    audit(db, user.username, "delegation_create", "delegation", f"{frm}->{to}")
    db.commit()
    return {"id": d.id, "from_user": frm, "to_user": to, "start_date": start, "end_date": end}


@router.delete("/delegations/{delegation_id}", status_code=204)
def delete_delegation(delegation_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    d = db.get(models.Delegation, delegation_id)
    if d and (user.at_least("admin") or d.from_user == user.username):
        db.delete(d)
        audit(db, user.username, "delegation_delete", "delegation", delegation_id)
        db.commit()

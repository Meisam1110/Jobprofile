"""Configurable approval workflow engine.

A *definition* is an immutable, versioned list of steps. Steps that share a ``group`` run in parallel; every other step is its own
stage. Each step names its approvers (a role, a hierarchy level or explicit users), how many must approve (all / any / quorum), an
optional entry condition (grades / job families), a deadline with reminder and escalation, and whether it is the final approval.
A request stays bound to the definition version it was submitted with, whatever is activated later.
"""
from __future__ import annotations

from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from .. import models
from ..security import ROLE_RANK, CurrentUser
from . import notifications as notif
from . import workflow as wf
from .settingsvc import get_setting

IN_APPROVAL = "In Approval"
RULES = ("all", "any", "quorum")
APPROVER_TYPES = ("role", "hierarchy", "users")
ASSIGNABLE_ROLES = [r for r in ROLE_RANK if r not in ("employee", "auditor")]

DEFAULT_DEFINITION = {
    "steps": [
        {"key": "manager", "name": "بررسی مدیر مستقیم / Direct manager review", "approvers": {"type": "hierarchy", "levels": 1, "fallback_role": "manager"},
         "rule": "any", "due_days": 3, "remind_days": 1, "escalate_to": "hr"},
        {"key": "hrbp", "name": "بررسی HRBP / HRBP review", "group": "reviews", "approvers": {"type": "role", "role": "hrbp"}, "rule": "any", "due_days": 3, "remind_days": 1, "escalate_to": "hr"},
        {"key": "structure", "name": "بررسی ساختار سازمانی / Organisation structure review", "group": "reviews", "approvers": {"type": "role", "role": "hr"}, "rule": "any",
         "due_days": 5, "remind_days": 2, "escalate_to": "oa"},
        {"key": "final", "name": "تأیید نهایی کارشناس ساختار سازمانی / Final approval", "approvers": {"type": "role", "role": "oa"}, "rule": "any", "final": True,
         "due_days": 5, "remind_days": 2, "escalate_to": "admin"},
    ],
    "options": {"allow_author_approval": False, "resubmit": "from_returning_step", "require_signature_on_final": True},
}


def notify_role(db: Session, role: str, kind: str, message: str, profile_id: int | None, exclude: str | None = None, exact: bool = False) -> None:
    """Notify the holders of a built-in role, or of a custom role key."""
    if role in ROLE_RANK:
        notif.notify_role(db, role, kind, message, profile_id, exclude=exclude, exact=exact)
        return
    from . import rbac

    names = [u.username for u in db.query(models.User).filter_by(is_active=True).all() if any(ur.role_key == role for ur in rbac.active_roles(db, u.id)) and u.username != exclude]
    if names:
        notif.notify(db, names, kind, message, profile_id)


# ------------------------------------------------------------------ structure
def stages(defn: dict) -> list[list[dict]]:
    out: list[list[dict]] = []
    for step in defn.get("steps", []):
        g = step.get("group") or ""
        if g and out and out[-1][0].get("group") == g:
            out[-1].append(step)
        else:
            out.append([step])
    return out


def step_by_key(defn: dict, key: str) -> dict | None:
    return next((s for s in defn.get("steps", []) if s.get("key") == key), None)


def validate(defn: dict, final_role: str = "oa", custom_roles: list[str] | None = None) -> list[str]:
    """Problems that stop a workflow from being activated (empty list = valid)."""
    errors: list[str] = []
    steps = defn.get("steps") if isinstance(defn, dict) else None
    if not steps or not isinstance(steps, list):
        return ["The workflow has no steps"]
    keys, groups_seen, last_group = set(), set(), None
    for i, s in enumerate(steps):
        k = str(s.get("key", "")).strip()
        if not k or k in keys:
            errors.append(f"Step {i + 1}: the key is missing or duplicated")
        keys.add(k)
        g = s.get("group") or ""
        if g:
            if g in groups_seen and last_group != g:
                errors.append(f"Parallel group '{g}' must be made of consecutive steps")
            groups_seen.add(g)
        last_group = g
        ap = s.get("approvers") or {}
        t = ap.get("type")
        if t not in APPROVER_TYPES:
            errors.append(f"Step '{k}': approvers.type must be one of {', '.join(APPROVER_TYPES)}")
        elif t == "role" and ap.get("role") not in ASSIGNABLE_ROLES and ap.get("role") not in (custom_roles or []):
            errors.append(f"Step '{k}': role must be one of {', '.join(ASSIGNABLE_ROLES + list(custom_roles or []))}")
        elif t == "users" and not ap.get("users"):
            errors.append(f"Step '{k}': name at least one user")
        elif t == "hierarchy" and not (1 <= int(ap.get("levels", 1) or 0) <= 5):
            errors.append(f"Step '{k}': levels must be between 1 and 5")
        rule = s.get("rule", "any")
        if rule not in RULES:
            errors.append(f"Step '{k}': rule must be all, any or quorum")
        if rule == "quorum":
            n = int(s.get("quorum", 0) or 0)
            pool = len(ap.get("users", [])) if t == "users" else 99
            if n < 1 or n > pool:
                errors.append(f"Step '{k}': quorum must be between 1 and the number of approvers")
        if t == "role" and rule == "all":
            errors.append(f"Step '{k}': 'all' needs explicit users; use quorum for a role")
        if int(s.get("due_days", 0) or 0) < 0 or int(s.get("remind_days", 0) or 0) < 0:
            errors.append(f"Step '{k}': deadlines cannot be negative")
        if s.get("escalate_to") and s["escalate_to"] not in ASSIGNABLE_ROLES:
            errors.append(f"Step '{k}': escalate_to must be a role")
    final = [s for s in steps if s.get("final")]
    last = stages(defn)[-1] if steps else []
    if len(final) != 1 or final[0] not in last or len(last) != 1:
        errors.append("Exactly one step must be the final approval, and it must be the last stage on its own")
    else:
        ap = final[0].get("approvers") or {}
        if ap.get("type") != "role" or ap.get("role") != final_role or final[0].get("rule", "any") != "any":
            errors.append(f"The final approval must be given by the '{final_role}' role (one approver of that role is enough)")
    if (defn.get("options") or {}).get("resubmit", "all") not in ("all", "from_returning_step"):
        errors.append("options.resubmit must be 'all' or 'from_returning_step'")
    return errors


def applies(step: dict, profile: models.JobProfile) -> bool:
    cond = step.get("condition") or {}
    if cond.get("grades") and (profile.grade.code if profile.grade else "") not in cond["grades"]:
        return False
    if cond.get("families") and profile.job_family_id not in cond["families"]:
        return False
    return True


# ------------------------------------------------------------------ approvers
def _user_for_employee(db: Session, employee_id: int | None) -> models.User | None:
    return db.query(models.User).filter_by(employee_id=employee_id, is_active=True).first() if employee_id else None


def resolve(db: Session, step: dict, profile: models.JobProfile, submitter: str) -> dict:
    """Who has to decide this step: {"role": r|None, "users": [...], "needs": n, "note": str}."""
    ap, rule = step.get("approvers", {}), step.get("rule", "any")
    t = ap.get("type")
    if t == "role":
        n = int(step.get("quorum", 1)) if rule == "quorum" else 1
        return {"role": ap["role"], "users": [], "needs": n, "note": ""}
    users: list[str] = []
    note = ""
    if t == "users":
        users = [u for u in ap.get("users", []) if db.query(models.User.id).filter_by(username=u, is_active=True).first()]
    else:  # hierarchy: the manager chain above the profile's owner (or the submitter)
        start = db.query(models.User).filter_by(username=profile.owner or submitter).first() or db.query(models.User).filter_by(username=submitter).first()
        emp = db.get(models.Employee, start.employee_id) if start and start.employee_id else None
        for _ in range(int(ap.get("levels", 1))):
            emp = db.get(models.Employee, emp.manager_id) if emp and emp.manager_id else None
        mgr = _user_for_employee(db, emp.id) if emp else None
        if mgr:
            users = [mgr.username]
        elif ap.get("fallback_role"):
            note = "no manager found in the organisation chart: falls back to the role"
            return {"role": ap["fallback_role"], "users": [], "needs": 1, "note": note}
    needs = len(users) if rule == "all" else (int(step.get("quorum", 1)) if rule == "quorum" else 1)
    return {"role": None, "users": users, "needs": max(1, min(needs, max(len(users), 1))), "note": note}


def preview(db: Session, defn: dict, profile: models.JobProfile | None, submitter: str) -> list[dict]:
    out = []
    for si, stage in enumerate(stages(defn)):
        for step in stage:
            ok = applies(step, profile) if profile else True
            r = resolve(db, step, profile, submitter) if (profile and ok) else {"role": (step.get("approvers") or {}).get("role"), "users": (step.get("approvers") or {}).get("users", []), "needs": 1, "note": ""}
            out.append({"stage": si + 1, "parallel": len(stage) > 1, "key": step["key"], "name": step.get("name", step["key"]), "applies": ok, "rule": step.get("rule", "any"),
                        "role": r["role"], "users": r["users"], "needs": r["needs"], "due_days": step.get("due_days", 0), "final": bool(step.get("final")), "note": r["note"]})
    return out


# ------------------------------------------------------------------- lifecycle
def active_definition(db: Session) -> models.WorkflowDefinition | None:
    return db.query(models.WorkflowDefinition).filter_by(is_active=True).order_by(models.WorkflowDefinition.id.desc()).first()


def enabled(db: Session) -> bool:
    return get_setting(db, "workflow").get("engine") == "definitions" and active_definition(db) is not None


def open_request(db: Session, profile_id: int) -> models.WorkflowRequest | None:
    return db.query(models.WorkflowRequest).filter_by(profile_id=profile_id, status="open").first()


def _event(db: Session, profile: models.JobProfile, user: str, role: str, kind: str, to: str, comment: str, frm: str = "", signature: str = "") -> None:
    db.add(models.WorkflowEvent(profile_id=profile.id, event_type=kind, from_state=frm, to_state=to, actor=user, actor_role=role, comment=comment, signature=signature))


def _stage_index(defn: dict, key: str) -> int:
    for i, st in enumerate(stages(defn)):
        if any(s["key"] == key for s in st):
            return i
    return -1


def _activate(db: Session, req: models.WorkflowRequest, profile: models.JobProfile, idx: int) -> None:
    """Create the tasks of stage ``idx`` (skipping steps whose condition does not apply); finish when no stage is left."""
    defn = req.definition.definition
    st = stages(defn)
    while idx < len(st):
        created = False
        for step in st[idx]:
            if not applies(step, profile):
                continue
            if db.query(models.WorkflowTask).filter_by(request_id=req.id, step_key=step["key"]).first():
                created = True  # carried over from an earlier request
                continue
            r = resolve(db, step, profile, req.submitted_by)
            due = models.utcnow() + timedelta(days=int(step["due_days"])) if step.get("due_days") else None
            targets = [("user", u) for u in r["users"]] if r["users"] else [("role", r["role"])] * r["needs"]
            for kind, who in targets:
                db.add(models.WorkflowTask(request_id=req.id, step_key=step["key"], step_name=step.get("name", step["key"]), group_key=step.get("group", ""),
                                           assignee_role=who if kind == "role" else "", assignee_user=who if kind == "user" else "", due_at=due))
            created = True
            if r["role"]:
                notify_role(db, r["role"], "approval_pending", f"'{profile.job_title}' is waiting for your review at '{step.get('name', step['key'])}'", profile.id,
                            exclude=req.submitted_by, exact=bool(step.get("final")))
            else:
                notif.notify(db, r["users"], "approval_pending", f"'{profile.job_title}' is waiting for your review at '{step.get('name', step['key'])}'", profile.id)
        db.flush()
        if created and db.query(models.WorkflowTask).filter(models.WorkflowTask.request_id == req.id, models.WorkflowTask.status == "pending").first():
            return
        idx += 1
    # no stage left: handled by the caller (all approved)


def _step_done(db: Session, req: models.WorkflowRequest, step: dict) -> bool:
    tasks = [t for t in req.tasks if t.step_key == step["key"] and t.status != "skipped"]
    if not tasks:
        return True
    approved = sum(1 for t in tasks if t.status == "approved")
    rule = step.get("rule", "any")
    if rule == "any":
        return approved >= 1
    if rule == "quorum":
        return approved >= min(int(step.get("quorum", 1)), len(tasks))
    return approved == len(tasks)


def _current_stage(req: models.WorkflowRequest) -> int:
    """Index of the first stage that still has an undecided step; when every stage that has tasks is complete, the index after the last of them."""
    defn = req.definition.definition
    last = -1
    for i, st in enumerate(stages(defn)):
        steps = [s for s in st if any(t.step_key == s["key"] for t in req.tasks)]
        if steps:
            last = i
            if not all(_step_done_simple(req, s) for s in steps):
                return i
    return last + 1


def _step_done_simple(req, step) -> bool:
    tasks = [t for t in req.tasks if t.step_key == step["key"] and t.status != "skipped"]
    approved = sum(1 for t in tasks if t.status == "approved")
    rule = step.get("rule", "any")
    return (approved >= 1) if rule == "any" else (approved >= min(int(step.get("quorum", 1)), len(tasks)) if rule == "quorum" else approved == len(tasks))


# --------------------------------------------------------------- eligibility
def _delegators(db: Session, username: str) -> list[str]:
    now = models.utcnow()
    return [d.from_user for d in db.query(models.Delegation).filter(models.Delegation.to_user == username, models.Delegation.start_date <= now)
            if d.end_date is None or d.end_date >= now]


def _qualifies(db: Session, who: str, role: str, user_role: str, final: bool, cfg: dict) -> bool:
    """A step addressed to a role is decided by people who HAVE that role (not by anyone ranked above it); the final step follows the final-approval rule."""
    return wf.may_act(cfg, user_role, role, True) if final else user_role == role


def eligible(db: Session, user: CurrentUser, task: models.WorkflowTask, step: dict | None, cfg: dict) -> bool:
    final = bool(step and step.get("final"))
    names = [user.username] + _delegators(db, user.username)
    for name in names:
        row = db.query(models.User).filter_by(username=name, is_active=True).first() if name != user.username else None
        role = user.role if name == user.username else (row.role if row else "")
        if task.assignee_user and task.assignee_user == name:
            return True
        if task.assignee_role and role and _qualifies(db, name, task.assignee_role, role, final, cfg):
            return True
        if task.assignee_role and task.assignee_role not in ROLE_RANK:  # a custom role key
            from . import rbac

            holder = user if name == user.username else None
            uid = user.user_id if holder else (row.id if row else None)
            if any(ur.role_key == task.assignee_role for ur in rbac.active_roles(db, uid)):
                return True
    return False


def pending_for(db: Session, user: CurrentUser) -> list[tuple[models.WorkflowRequest, models.WorkflowTask]]:
    cfg = get_setting(db, "workflow")
    out = []
    for t in db.query(models.WorkflowTask).join(models.WorkflowRequest).filter(models.WorkflowTask.status == "pending", models.WorkflowRequest.status == "open").limit(500).all():
        req = t.request
        step = step_by_key(req.definition.definition, t.step_key)
        if eligible(db, user, t, step, cfg):
            out.append((req, t))
    return out


# ------------------------------------------------------------------- actions
def submit(db: Session, profile: models.JobProfile, user: CurrentUser) -> None:
    if profile.status != "Draft":
        raise HTTPException(400, f"Action 'submit' is not allowed while the profile is '{profile.status}'")
    if not user.at_least("manager"):
        raise HTTPException(403, "'submit' requires role 'manager' or higher")
    definition = active_definition(db)
    previous = (db.query(models.WorkflowRequest).filter_by(profile_id=profile.id, definition_id=definition.id).order_by(models.WorkflowRequest.id.desc()).first())
    req = models.WorkflowRequest(profile_id=profile.id, definition_id=definition.id, submitted_by=user.username, content_version=profile.version)
    db.add(req)
    db.flush()
    start = 0
    opts = definition.definition.get("options", {})
    if opts.get("resubmit") == "from_returning_step" and previous is not None and previous.status == "returned":
        returned = next((t for t in previous.tasks if t.status == "returned"), None)
        cut = _stage_index(definition.definition, returned.step_key) if returned else 0
        for t in previous.tasks:  # approvals given before the step that sent it back are kept
            if t.status == "approved" and _stage_index(definition.definition, t.step_key) < cut:
                db.add(models.WorkflowTask(request_id=req.id, step_key=t.step_key, step_name=t.step_name, group_key=t.group_key, assignee_role=t.assignee_role,
                                           assignee_user=t.assignee_user, status="approved", decided_by=t.decided_by, decided_at=t.decided_at,
                                           comment=f"carried over from request #{previous.id}"))
        start = cut
    profile.status = IN_APPROVAL
    _event(db, profile, user.username, user.role, "transition", IN_APPROVAL, f"workflow '{definition.name}' v{definition.version}", frm="Draft")
    db.flush()
    db.refresh(req)
    _activate(db, req, profile, start)
    _maybe_finish(db, req, profile, user)


def _maybe_finish(db: Session, req: models.WorkflowRequest, profile: models.JobProfile, user: CurrentUser) -> None:
    """Advance to the next stage when the current one is complete (nothing to do while tasks are pending)."""
    db.flush()
    db.refresh(req)
    if db.query(models.WorkflowTask).filter(models.WorkflowTask.request_id == req.id, models.WorkflowTask.status == "pending").first():
        return
    defn = req.definition.definition
    st = stages(defn)
    done_stage = _current_stage(req)
    if done_stage >= len(st):
        return  # the final approval publishes in decide()
    _activate(db, req, profile, done_stage)


def decide(db: Session, profile: models.JobProfile, user: CurrentUser, action: str, comment: str, password: str, effective_date=None) -> None:
    from ..security import verify_password
    from .publishing import publish
    from .versioning import content_hash

    req = open_request(db, profile.id)
    if profile.status != IN_APPROVAL or req is None:
        raise HTTPException(400, f"Action '{action}' is not allowed while the profile is '{profile.status}'")
    cfg = get_setting(db, "workflow")
    defn = req.definition.definition
    opts = defn.get("options", {})
    mine = [(t, step_by_key(defn, t.step_key)) for t in req.tasks if t.status == "pending"]
    mine = [(t, s) for t, s in mine if eligible(db, user, t, s, cfg)]
    if not mine:
        raise HTTPException(403, "There is no approval waiting for you on this profile")
    if not opts.get("allow_author_approval", False) and user.username in (req.submitted_by, profile.created_by, profile.owner):
        raise HTTPException(403, "The author / owner of a profile cannot approve it")
    # one decision per person per step: a user who already decided a step cannot take another of its tasks
    decided = {(t.step_key) for t in req.tasks if t.decided_by == user.username and t.status != "pending"}
    mine = [(t, s) for t, s in mine if t.step_key not in decided]
    if not mine:
        raise HTTPException(409, "You have already decided this step")
    task, step = mine[0]
    final = bool(step and step.get("final"))
    if action in ("return", "reject") and not comment.strip():
        raise HTTPException(422, "A comment is required for this action")
    signature = ""
    if final and action == "approve" and opts.get("require_signature_on_final", True):
        row = db.get(models.User, user.user_id) if user.user_id else None
        if row is not None and row.password_hash:
            if not password or not verify_password(password, row.password_hash):
                raise HTTPException(403, "Digital signature failed: re-enter your password to sign")
        elif row is not None and row.auth_source == "ldap":
            from . import ldapauth

            try:
                ok = bool(password) and ldapauth.authenticate(row.username, password) is not None
            except ldapauth.LdapUnavailable:
                raise HTTPException(503, "The directory is not reachable, so the signature cannot be verified right now")
            if not ok:
                raise HTTPException(403, "Digital signature failed: re-enter your domain password to sign")
        signature = content_hash(profile)
    task.status = {"approve": "approved", "return": "returned", "reject": "rejected"}[action]
    task.decided_by, task.decided_at, task.comment = user.username, models.utcnow(), comment
    for_step = next((s for s in defn["steps"] if s["key"] == task.step_key), {})
    _event(db, profile, user.username, user.role, "signature" if signature else "transition", f"{IN_APPROVAL}: {task.step_name} - {action}", comment, frm=IN_APPROVAL, signature=signature)
    if action in ("return", "reject"):
        req.status, req.finished_at = ("returned" if action == "return" else "rejected"), models.utcnow()
        for t in req.tasks:
            if t.status == "pending":
                t.status = "cancelled"
        profile.status = "Draft"
        _event(db, profile, user.username, user.role, "transition", "Draft", comment, frm=IN_APPROVAL)
        if profile.created_by and profile.created_by != user.username:
            notif.notify(db, [profile.created_by], "profile_rejected", f"'{profile.job_title}' was {'returned for changes' if action == 'return' else 'rejected'} by {user.username}: {comment}", profile.id)
        return
    if _step_done(db, req, for_step):
        for t in req.tasks:
            if t.step_key == task.step_key and t.status == "pending":
                t.status = "skipped"
    db.flush()
    db.refresh(req)
    if final and _step_done(db, req, for_step):
        req.status, req.finished_at = "approved", models.utcnow()
        publish(db, profile, user.username, comment, effective_date)
        return
    _maybe_finish(db, req, profile, user)


def cancel(db: Session, profile: models.JobProfile, user: CurrentUser, comment: str) -> None:
    req = open_request(db, profile.id)
    if profile.status != IN_APPROVAL or req is None:
        raise HTTPException(400, f"Action 'withdraw' is not allowed while the profile is '{profile.status}'")
    if not (user.at_least("hr") or req.submitted_by == user.username):
        raise HTTPException(403, "Only the submitter or HR can withdraw a profile from approval")
    req.status, req.finished_at = "cancelled", models.utcnow()
    for t in req.tasks:
        if t.status == "pending":
            t.status = "cancelled"
    profile.status = "Draft"
    _event(db, profile, user.username, user.role, "transition", "Draft", comment or "withdrawn", frm=IN_APPROVAL)


def cancel_for_edit(db: Session, profile: models.JobProfile, user: CurrentUser) -> None:
    """Editing a profile that is being approved withdraws the request: the approvers saw different content."""
    req = open_request(db, profile.id)
    if req is not None:
        req.status, req.finished_at = "cancelled", models.utcnow()
        for t in req.tasks:
            if t.status == "pending":
                t.status = "cancelled"


def options_for(db: Session, profile: models.JobProfile, user: CurrentUser) -> list[dict]:
    acts = []
    if profile.status == "Draft" and user.at_least("manager"):
        acts.append({"action": "submit", "target": IN_APPROVAL, "needs_signature": False})
    if profile.status == IN_APPROVAL:
        req = open_request(db, profile.id)
        if req is not None:
            cfg = get_setting(db, "workflow")
            defn = req.definition.definition
            if not defn.get("options", {}).get("allow_author_approval", False) and user.username in (req.submitted_by, profile.created_by, profile.owner):
                pass
            else:
                for t in req.tasks:
                    step = step_by_key(defn, t.step_key)
                    if t.status == "pending" and eligible(db, user, t, step, cfg):
                        sig = bool(step and step.get("final") and defn.get("options", {}).get("require_signature_on_final", True))
                        acts += [{"action": "approve", "target": "next", "needs_signature": sig}, {"action": "return", "target": "Draft", "needs_signature": False},
                                 {"action": "reject", "target": "Draft", "needs_signature": False}]
                        break
            if user.at_least("hr") or req.submitted_by == user.username:
                acts.append({"action": "withdraw", "target": "Draft", "needs_signature": False})
    if profile.status in ("Published", "Draft") and user.at_least("hr"):
        acts.append({"action": "archive", "target": "Archived", "needs_signature": False})
    if profile.status == "Archived" and user.at_least("hr"):
        acts.append({"action": "restore", "target": "Draft", "needs_signature": False})
    return acts


# ------------------------------------------------------- deadlines (scheduled)
def process_deadlines(db: Session) -> dict:
    """Reminders and escalations for pending tasks. Idempotent: each is sent once per task."""
    now = models.utcnow()
    reminded = escalated = 0
    for t in db.query(models.WorkflowTask).join(models.WorkflowRequest).filter(models.WorkflowTask.status == "pending", models.WorkflowRequest.status == "open",
                                                                                models.WorkflowTask.due_at.isnot(None)).all():
        step = step_by_key(t.request.definition.definition, t.step_key) or {}
        profile = db.get(models.JobProfile, t.request.profile_id)
        remind_at = t.due_at - timedelta(days=int(step.get("remind_days", 0) or 0))
        label = f"'{profile.job_title}' at '{t.step_name}'"
        if t.reminded_at is None and now >= remind_at and now <= t.due_at:
            (notify_role(db, t.assignee_role, "approval_pending", f"Reminder: {label} is due {t.due_at:%Y-%m-%d}", profile.id, exact=bool(step.get("final")))
             if t.assignee_role else notif.notify(db, [t.assignee_user], "approval_pending", f"Reminder: {label} is due {t.due_at:%Y-%m-%d}", profile.id))
            t.reminded_at = now
            reminded += 1
        if t.escalated_at is None and now > t.due_at and step.get("escalate_to"):
            notif.notify_role(db, step["escalate_to"], "approval_pending", f"Overdue: {label} (due {t.due_at:%Y-%m-%d})", profile.id)
            t.escalated_at = now
            escalated += 1
    return {"reminded": reminded, "escalated": escalated}

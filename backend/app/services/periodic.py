"""Periodic review: interval policies, idempotent review tasks for owners, campaigns, reminders, escalation, acknowledgements."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from .. import models
from . import access
from . import notifications as notif
from .settingsvc import get_setting

DAY = timedelta(days=1)


def settings_of(db: Session) -> dict:
    return {"lead_days": 30, "remind_days": 7, "ack_enabled": False, **(get_setting(db, "review") or {})}


def interval_months(db: Session, profile: models.JobProfile) -> tuple[int, bool]:
    """(months, reapproval_on_keep). The most specific policy wins: job > job family > organisation > workflow default."""
    policies = {(p.scope, p.scope_id): p for p in db.query(models.ReviewPolicy).all()}
    for key in (("job", profile.id), ("family", profile.job_family_id or -1), ("org", 0)):
        if key in policies:
            return policies[key].interval_months, policies[key].reapproval_on_keep
    return int(get_setting(db, "workflow").get("review_cycle_months", 24)), False


def last_valid(db: Session, profile: models.JobProfile) -> datetime | None:
    kept = (db.query(models.ReviewTask.decided_at).filter(models.ReviewTask.profile_id == profile.id, models.ReviewTask.status == "kept_valid")
            .order_by(models.ReviewTask.decided_at.desc()).first())
    dates = [d for d in (profile.approved_date, kept[0] if kept else None) if d]
    return max(dates) if dates else None


def due_date(db: Session, profile: models.JobProfile) -> datetime | None:
    last = last_valid(db, profile)
    return last + timedelta(days=30 * interval_months(db, profile)[0]) if last else None


def refresh_next_review(db: Session, profile: models.JobProfile) -> None:
    db.flush()  # pending policy / decision rows must be visible to the queries below (autoflush is off)
    profile.next_review_date = due_date(db, profile)


def owner_of(profile: models.JobProfile) -> str:
    return profile.owner or profile.created_by or ""


def _create(db: Session, profile: models.JobProfile, period_key: str, due: datetime, campaign_id: int | None = None) -> models.ReviewTask | None:
    if db.query(models.ReviewTask.id).filter_by(profile_id=profile.id, period_key=period_key).first():
        return None  # already exists: running the scan again never duplicates
    task = models.ReviewTask(profile_id=profile.id, campaign_id=campaign_id, period_key=period_key, owner=owner_of(profile), due_date=due)
    db.add(task)
    db.flush()
    label = f"'{profile.job_title}' (due {due:%Y-%m-%d})"
    if task.owner and db.query(models.User.id).filter_by(username=task.owner).first():
        notif.notify(db, [task.owner], "review_task", f"Review task: {label}", profile.id)
    else:  # no owner: HR has to assign one
        notif.notify_role(db, "hr", "review_task", f"Review task without an owner: {label}", profile.id)
    return task


def generate_tasks(db: Session) -> int:
    """Create the review task of every published job whose period starts within ``lead_days``; one per (job, due date)."""
    cfg, now, created = settings_of(db), models.utcnow(), 0
    horizon = now + cfg["lead_days"] * DAY
    for p in db.query(models.JobProfile).filter(models.JobProfile.is_active.is_(True), models.JobProfile.is_template.is_(False)).all():
        if access.current_published_version(db, p.id) is None:
            continue
        due = due_date(db, p)
        if due is not None and due <= horizon and _create(db, p, due.strftime("%Y-%m-%d"), due):
            created += 1
    return created


def chase(db: Session) -> dict:
    """Reminders (once) when a task is close to its date; once-only escalation to HR when it is overdue."""
    cfg, now = settings_of(db), models.utcnow()
    reminded = escalated = 0
    for t in db.query(models.ReviewTask).filter(models.ReviewTask.status.in_(["open"])).all():
        prof = db.get(models.JobProfile, t.profile_id)
        label = f"'{prof.job_title}'"
        if t.last_reminder_at is None and t.due_date - cfg["remind_days"] * DAY <= now <= t.due_date:
            _to_owner(db, t, prof, "review_reminder", f"Review of {label} is due {t.due_date:%Y-%m-%d}")
            t.last_reminder_at = now
            reminded += 1
        if t.escalated_at is None and now > t.due_date:
            _to_owner(db, t, prof, "review_overdue", f"Review of {label} is overdue (was due {t.due_date:%Y-%m-%d})")
            notif.notify_role(db, "hr", "review_overdue", f"Overdue review: {label} (owner: {t.owner or 'none'})", prof.id)
            t.escalated_at = now
            escalated += 1
    return {"review_tasks_reminded": reminded, "review_tasks_escalated": escalated}


def _to_owner(db: Session, task: models.ReviewTask, prof: models.JobProfile, kind: str, message: str) -> None:
    if task.owner and db.query(models.User.id).filter_by(username=task.owner).first():
        notif.notify(db, [task.owner], kind, message, prof.id)


def run(db: Session) -> dict:
    created = generate_tasks(db)
    return {"review_tasks_created": created, **chase(db)}


# --------------------------------------------------------------- campaigns
def campaign_profiles(db: Session, filters: dict) -> list[models.JobProfile]:
    units = access.unit_subtree(db, [int(u) for u in filters.get("unit_ids", [])]) if filters.get("unit_ids") else set()
    fams = {int(f) for f in filters.get("family_ids", [])}
    out = []
    for p in db.query(models.JobProfile).filter(models.JobProfile.is_active.is_(True), models.JobProfile.is_template.is_(False)).all():
        if access.current_published_version(db, p.id) is None:
            continue
        if units and p.division_id not in units and p.department_id not in units:
            continue
        if fams and p.job_family_id not in fams:
            continue
        out.append(p)
    return out


def campaign_progress(db: Session, campaign: models.ReviewCampaign) -> dict:
    tasks = db.query(models.ReviewTask).filter_by(campaign_id=campaign.id).all()
    now = models.utcnow()
    by: dict[str, int] = {}
    for t in tasks:
        by[t.status] = by.get(t.status, 0) + 1
    overdue = sum(1 for t in tasks if t.status == "open" and t.due_date < now)
    done = sum(v for k, v in by.items() if k != "open" and k != "cancelled")
    return {"total": len(tasks), "by_status": by, "overdue": overdue, "percent_done": round(100 * done / len(tasks), 1) if tasks else 0.0}


# ------------------------------------------------------- acknowledgements
def holders(db: Session, profile_id: int) -> list[models.Employee]:
    pos_ids = [r[0] for r in db.query(models.Position.id).filter_by(profile_id=profile_id).all()]
    emp_ids = {a.employee_id for a in access.valid_assignments(db, [r[0] for r in db.query(models.Assignment.employee_id).filter(models.Assignment.position_id.in_(pos_ids or [-1])).all()])
               if a.position_id in pos_ids}
    return db.query(models.Employee).filter(models.Employee.id.in_(emp_ids or {-1})).all()


def notify_holders(db: Session, profile: models.JobProfile, version_no: int) -> None:
    for emp in holders(db, profile.id):
        for u in db.query(models.User).filter_by(employee_id=emp.id, is_active=True).all():
            notif.notify(db, [u.username], "version_published", f"A new version of your job profile '{profile.job_title}' was published", profile.id)

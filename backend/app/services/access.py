"""Record-level visibility: who may see which profile (UI, API, search, export, AI context).

* Working copy (drafts, proposals, profiles in review): HR and above, the author, and approvers whose role can act
  at the profile's current stage.
* Published version: only the *current* published version (newest one whose effective date has arrived) is shown to
  everyone else, and only for profiles inside their scope:
    employee  - the jobs of their own valid assignments
    manager   - their own plus those of everyone who reports to them (directly or indirectly)
    hrbp      - jobs of positions / employees in the org units they cover (sub-tree included)
    hr, oa, admin - everything
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import or_
from sqlalchemy.orm import Session

from .. import models
from ..security import CurrentUser
from . import workflow as wf
from .settingsvc import get_setting

PRIVILEGED = "hr"  # hr and above see every profile


def now() -> datetime:
    return models.utcnow()


# ------------------------------------------------------ published versions
def current_published_version(db: Session, profile_id: int, at: datetime | None = None) -> models.ProfileVersion | None:
    at = at or now()
    return (db.query(models.ProfileVersion)
            .filter(models.ProfileVersion.profile_id == profile_id, models.ProfileVersion.is_published.is_(True),
                    or_(models.ProfileVersion.effective_date.is_(None), models.ProfileVersion.effective_date <= at))
            .order_by(models.ProfileVersion.effective_date.desc(), models.ProfileVersion.version_no.desc()).first())


def pending_published_versions(db: Session, profile_id: int, at: datetime | None = None) -> list[models.ProfileVersion]:
    at = at or now()
    return (db.query(models.ProfileVersion)
            .filter(models.ProfileVersion.profile_id == profile_id, models.ProfileVersion.is_published.is_(True),
                    models.ProfileVersion.effective_date > at).order_by(models.ProfileVersion.effective_date).all())


# ------------------------------------------------------------- assignments
def valid_assignments(db: Session, employee_ids: list[int], at: datetime | None = None) -> list[models.Assignment]:
    at = at or now()
    if not employee_ids:
        return []
    return (db.query(models.Assignment)
            .filter(models.Assignment.employee_id.in_(employee_ids), models.Assignment.start_date <= at,
                    or_(models.Assignment.end_date.is_(None), models.Assignment.end_date >= at)).all())


def profile_ids_of_employees(db: Session, employee_ids: list[int], at: datetime | None = None) -> set[int]:
    ids: set[int] = set()
    for a in valid_assignments(db, employee_ids, at):
        if a.position and a.position.profile_id:
            ids.add(a.position.profile_id)
    return ids


def reports_tree(db: Session, employee_id: int) -> list[int]:
    """Everyone who reports to this employee, directly or indirectly."""
    seen: set[int] = set()
    frontier = [employee_id]
    while frontier:
        rows = db.query(models.Employee.id).filter(models.Employee.manager_id.in_(frontier), models.Employee.status == "active").all()
        frontier = [r[0] for r in rows if r[0] not in seen and r[0] != employee_id]
        seen.update(frontier)
    return list(seen)


def unit_subtree(db: Session, unit_ids: list[int]) -> set[int]:
    seen: set[int] = set(unit_ids)
    frontier = list(unit_ids)
    while frontier:
        rows = db.query(models.OrgUnit.id).filter(models.OrgUnit.parent_id.in_(frontier)).all()
        frontier = [r[0] for r in rows if r[0] not in seen]
        seen.update(frontier)
    return seen


def covered_units(db: Session, user: CurrentUser) -> set[int]:
    if not user.user_id:
        return set()
    ids = [r[0] for r in db.query(models.UserScope.unit_id).filter_by(user_id=user.user_id).all()]
    return unit_subtree(db, ids) if ids else set()


# ------------------------------------------------------------------- scope
def is_privileged(user: CurrentUser) -> bool:
    return user.at_least(PRIVILEGED)


def scope_employee_ids(db: Session, user: CurrentUser) -> list[int] | None:
    """Employees this user may see (None = everyone)."""
    if is_privileged(user):
        return None
    ids: set[int] = set()
    if user.employee_id:
        ids.add(user.employee_id)
        if user.at_least("manager"):
            ids.update(reports_tree(db, user.employee_id))
    if user.role == "hrbp":
        units = covered_units(db, user)
        if units:
            ids.update(r[0] for r in db.query(models.Employee.id).filter(models.Employee.org_unit_id.in_(units)).all())
    return sorted(ids)


def scope_profile_ids(db: Session, user: CurrentUser) -> set[int] | None:
    """Profiles inside the user's scope (None = all). Says nothing about drafts: see ``visible_profile_ids``."""
    if is_privileged(user):
        return None
    from . import rbac

    if user.role == "auditor":  # read-only auditors see every published profile
        return {r[0] for r in db.query(models.JobProfile.id).all()}
    emp_ids = scope_employee_ids(db, user) or []
    ids = profile_ids_of_employees(db, emp_ids)
    ids |= rbac.custom_profile_scope(db, user)  # custom roles: view / view_draft for their scopes
    if emp_ids:  # legacy link on the employee record: only for people who have no assignment records at all
        with_assignments = {r[0] for r in db.query(models.Assignment.employee_id).filter(models.Assignment.employee_id.in_(emp_ids)).distinct().all()}
        legacy = [e for e in emp_ids if e not in with_assignments]
        if legacy:
            ids.update(r[0] for r in db.query(models.Employee.profile_id).filter(models.Employee.id.in_(legacy), models.Employee.profile_id.isnot(None)).all())
    if user.role == "hrbp":
        units = covered_units(db, user)
        if units:
            ids.update(r[0] for r in db.query(models.Position.profile_id).filter(models.Position.org_unit_id.in_(units), models.Position.profile_id.isnot(None)).all())
            ids.update(r[0] for r in db.query(models.JobProfile.id).filter(or_(models.JobProfile.division_id.in_(units), models.JobProfile.department_id.in_(units))).all())
    return ids


def visible_profile_ids(db: Session, user: CurrentUser) -> set[int] | None:
    """Profiles whose *published* version this user may read (None = all). Excludes profiles that were never published."""
    scope = scope_profile_ids(db, user)
    published = {r[0] for r in db.query(models.ProfileVersion.profile_id).filter(models.ProfileVersion.is_published.is_(True)).distinct().all()}
    if scope is None:
        return None
    return {pid for pid in scope if pid in published} | _working_ids_for(db, user)


def _working_ids_for(db: Session, user: CurrentUser) -> set[int]:
    return set()  # working copies are checked per record by can_view_working (not part of the published listing)


def can_view_working(db: Session, user: CurrentUser, profile: models.JobProfile) -> bool:
    """May this user open the working copy (draft / proposal / in review)?"""
    if is_privileged(user):
        return True
    from . import rbac

    if profile.id in rbac.custom_profile_scope(db, user, ("view_draft",)):  # 'view drafts' is its own permission, separate from approving
        return True
    if user.at_least("manager") and profile.created_by == user.username:
        return True
    if profile.status == "In Approval":  # configurable workflow: the people who have a task on it, plus whoever submitted it
        from . import wfengine

        req = wfengine.open_request(db, profile.id)
        return bool(req and (req.submitted_by == user.username or any(r.profile_id == profile.id for r, _t in wfengine.pending_for(db, user))))
    cfg = get_setting(db, "workflow")
    if profile.status in wf.all_stages(cfg):
        role, final = wf.stage_actor_role(cfg, profile.status)
        if wf.may_act(cfg, user.role, role, final):
            sp = scope_profile_ids(db, user)
            return sp is None or profile.id in sp or user.role != "employee"
    return False


def can_view_published(db: Session, user: CurrentUser, profile_id: int) -> models.ProfileVersion | None:
    """The current published version of a profile if this user may read it, else None."""
    sp = scope_profile_ids(db, user)
    if sp is not None and profile_id not in sp:
        return None
    return current_published_version(db, profile_id)

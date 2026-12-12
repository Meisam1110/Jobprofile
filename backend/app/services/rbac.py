"""Permissions and scopes: built-in role baselines, custom roles, temporary and scoped role assignments, effective access.

Permissions and scopes are separate. A custom role is a set of permissions; it is given to a user *for a scope* and optionally for a period.
"""
from __future__ import annotations

from sqlalchemy import or_
from sqlalchemy.orm import Session

from .. import models
from ..security import ROLE_RANK, CurrentUser

PERMISSIONS = ["view", "view_draft", "create", "edit", "submit", "approve", "publish", "export", "manage_library", "manage_workflow", "manage_access", "view_audit"]
SCOPES = ["self", "reports_direct", "reports_all", "unit", "unit_tree", "job_family", "org"]
RESERVED = set(ROLE_RANK)

BASELINE: dict[str, dict[str, list[str]]] = {
    "employee": {"view": ["self"]},
    "auditor": {"view": ["org"], "view_audit": ["org"], "export": ["org"]},
    "manager": {"view": ["reports_all"], "submit": ["reports_all"]},
    "hrbp": {"view": ["unit_tree"], "approve": ["unit_tree"]},
    "hr": {"view": ["org"], "view_draft": ["org"], "create": ["org"], "edit": ["org"], "submit": ["org"], "export": ["org"], "manage_library": ["org"]},
    "oa": {"view": ["org"], "view_draft": ["org"], "create": ["org"], "edit": ["org"], "submit": ["org"], "approve": ["org"], "publish": ["org"], "export": ["org"], "manage_library": ["org"]},
    "admin": {"view": ["org"], "view_draft": ["org"], "export": ["org"], "manage_access": ["org"], "manage_workflow": ["org"], "view_audit": ["org"], "manage_library": ["org"]},
}


def active_roles(db: Session, user_id: int | None) -> list[models.UserRole]:
    if not user_id:
        return []
    now = models.utcnow()
    return [ur for ur in db.query(models.UserRole).filter_by(user_id=user_id).all()
            if (ur.valid_from is None or ur.valid_from <= now) and (ur.valid_to is None or ur.valid_to >= now)]


def custom_permissions(db: Session, user_id: int | None) -> dict[str, list[tuple[str, int | None]]]:
    perms: dict[str, list[tuple[str, int | None]]] = {}
    roles = {r.key: r for r in db.query(models.Role).all()}
    for ur in active_roles(db, user_id):
        role = roles.get(ur.role_key)
        for p in (role.permissions if role else []):
            perms.setdefault(p, []).append((ur.scope_type, ur.scope_value))
    return perms


def has_perm(db: Session, user: CurrentUser, perm: str) -> bool:
    """Does the user hold the permission (any scope) through a built-in role or an active custom role?"""
    if perm in BASELINE.get(user.role, {}):
        return True
    return perm in custom_permissions(db, user.user_id)


def holds_role_key(db: Session, user: CurrentUser, key: str) -> bool:
    """Used by the workflow engine for steps addressed to a custom role."""
    return any(ur.role_key == key for ur in active_roles(db, user.user_id))


def profiles_in_scope(db: Session, user: CurrentUser, scope_type: str, scope_value: int | None) -> set[int]:
    """Profile ids a (scope_type, scope_value) pair covers, from the point of view of this user."""
    from . import access

    ids: set[int] = set()
    if scope_type == "org":
        return {r[0] for r in db.query(models.JobProfile.id).all()}
    if scope_type == "self":
        return access.profile_ids_of_employees(db, [user.employee_id] if user.employee_id else [])
    if scope_type in ("reports_direct", "reports_all") and user.employee_id:
        if scope_type == "reports_direct":
            emps = [r[0] for r in db.query(models.Employee.id).filter_by(manager_id=user.employee_id, status="active").all()]
        else:
            emps = access.reports_tree(db, user.employee_id)
        return access.profile_ids_of_employees(db, emps)
    if scope_type in ("unit", "unit_tree") and scope_value:
        units = access.unit_subtree(db, [scope_value]) if scope_type == "unit_tree" else {scope_value}
        ids.update(r[0] for r in db.query(models.Position.profile_id).filter(models.Position.org_unit_id.in_(units), models.Position.profile_id.isnot(None)).all())
        ids.update(r[0] for r in db.query(models.JobProfile.id).filter(or_(models.JobProfile.division_id.in_(units), models.JobProfile.department_id.in_(units))).all())
    if scope_type == "job_family" and scope_value:
        ids.update(r[0] for r in db.query(models.JobProfile.id).filter_by(job_family_id=scope_value).all())
    return ids


def custom_profile_scope(db: Session, user: CurrentUser, perms: tuple[str, ...] = ("view", "view_draft")) -> set[int]:
    out: set[int] = set()
    cp = custom_permissions(db, user.user_id)
    for perm in perms:
        for st, sv in cp.get(perm, []):
            out |= profiles_in_scope(db, user, st, sv)
    return out


def effective_access(db: Session, target: models.User) -> dict:
    """Everything that decides what this person can do, in one place (for the administrator's 'effective access' page)."""
    from . import access

    me = CurrentUser(target.username, target.role, target.id, target.full_name, target.employee_id)
    roles = {r.key: r for r in db.query(models.Role).all()}
    now = models.utcnow()
    assignments = []
    for ur in db.query(models.UserRole).filter_by(user_id=target.id).all():
        r = roles.get(ur.role_key)
        active = (ur.valid_from is None or ur.valid_from <= now) and (ur.valid_to is None or ur.valid_to >= now)
        assignments.append({"id": ur.id, "role_key": ur.role_key, "role_name": (r.name_en or r.key) if r else ur.role_key, "permissions": r.permissions if r else [],
                            "scope_type": ur.scope_type, "scope_value": ur.scope_value, "valid_from": ur.valid_from, "valid_to": ur.valid_to, "active": active, "temporary": ur.valid_to is not None})
    merged: dict[str, list[dict]] = {}
    for perm, scopes in BASELINE.get(target.role, {}).items():
        merged.setdefault(perm, []).extend({"source": f"role:{target.role}", "scope": s} for s in scopes)
    for perm, scopes in custom_permissions(db, target.id).items():
        merged.setdefault(perm, []).extend({"source": "custom", "scope": f"{st}{':' + str(sv) if sv else ''}"} for st, sv in scopes)
    visible = access.visible_profile_ids(db, me)
    published = {r[0] for r in db.query(models.ProfileVersion.profile_id).filter(models.ProfileVersion.is_published.is_(True)).distinct().all()}
    units = [u.name for u in db.query(models.OrgUnit).join(models.UserScope, models.UserScope.unit_id == models.OrgUnit.id).filter(models.UserScope.user_id == target.id).all()]
    return {"user": {"id": target.id, "username": target.username, "role": target.role, "auth_source": target.auth_source, "active": target.is_active, "employee_id": target.employee_id},
            "covered_units": units, "custom_roles": assignments, "permissions": merged, "can_view_published": len(published) if visible is None else len(visible),
            "can_view_drafts": access.is_privileged(me) or bool(custom_profile_scope(db, me, ("view_draft",)))}


def require(min_role: str, perm: str):
    """FastAPI dependency: the built-in role (or higher) OR a custom role / baseline that holds the permission."""
    from fastapi import Depends, HTTPException

    from ..database import get_db
    from ..security import get_current_user

    def dep(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> CurrentUser:
        if user.at_least(min_role) or has_perm(db, user, perm):
            return user
        raise HTTPException(403, f"Requires role '{min_role}' or the permission '{perm}'")

    return dep

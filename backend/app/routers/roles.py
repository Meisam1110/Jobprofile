"""Custom roles (named sets of permissions), scoped / temporary role assignments and the effective-access view."""
from __future__ import annotations

import re

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import models
from ..database import get_db
from ..security import CurrentUser, get_current_user, require_role, write_allowed
from ..services import rbac
from ..services.versioning import audit
from .org import _parse_dt

router = APIRouter(prefix="/api", tags=["roles"], dependencies=[Depends(get_current_user)])


def _role_out(db: Session, r: models.Role) -> dict:
    return {"id": r.id, "key": r.key, "name_fa": r.name_fa, "name_en": r.name_en, "permissions": r.permissions,
            "assigned": db.query(models.UserRole).filter_by(role_key=r.key).count()}


@router.get("/permissions")
def catalog(user: CurrentUser = Depends(require_role("hr"))):
    return {"permissions": rbac.PERMISSIONS, "scopes": rbac.SCOPES, "builtin": rbac.BASELINE}


@router.get("/roles")
def list_roles(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    return [_role_out(db, r) for r in db.query(models.Role).order_by(models.Role.key).all()]


def _clean(payload: dict) -> tuple[str, list[str]]:
    perms = [p for p in payload.get("permissions", []) if p in rbac.PERMISSIONS]
    if len(perms) != len(set(payload.get("permissions", []))):
        raise HTTPException(422, f"Unknown permission. Use: {', '.join(rbac.PERMISSIONS)}")
    key = str(payload.get("key", "")).strip().lower()
    if not re.fullmatch(r"[a-z0-9_-]{3,48}", key) or key in rbac.RESERVED:
        raise HTTPException(422, "The key must be 3-48 letters/digits/-/_ and must not be a built-in role name")
    return key, perms


@router.post("/roles", status_code=201)
def create_role(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("admin", "manage_access"))):
    write_allowed(user)
    key, perms = _clean(payload)
    if not perms:
        raise HTTPException(422, "Choose at least one permission")
    if db.query(models.Role).filter_by(key=key).first():
        raise HTTPException(409, "That role key exists")
    r = models.Role(key=key, name_fa=str(payload.get("name_fa", "")), name_en=str(payload.get("name_en", "")), permissions=perms, created_by=user.username)
    db.add(r)
    audit(db, user.username, "role_create", "role", key, {"permissions": perms})
    db.commit()
    return _role_out(db, r)


@router.put("/roles/{role_id}")
def update_role(role_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("admin", "manage_access"))):
    r = db.get(models.Role, role_id)
    if not r:
        raise HTTPException(404, "Role not found")
    _, perms = _clean({**payload, "key": r.key})
    r.permissions, r.name_fa, r.name_en = perms or r.permissions, str(payload.get("name_fa", r.name_fa)), str(payload.get("name_en", r.name_en))
    audit(db, user.username, "role_update", "role", r.key, {"permissions": r.permissions})
    db.commit()
    return _role_out(db, r)


@router.delete("/roles/{role_id}", status_code=204)
def delete_role(role_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("admin", "manage_access"))):
    r = db.get(models.Role, role_id)
    if r:
        if db.query(models.UserRole).filter_by(role_key=r.key).first():
            raise HTTPException(409, "The role is still assigned to users")
        db.delete(r)
        audit(db, user.username, "role_delete", "role", r.key)
        db.commit()


@router.post("/users/{user_id}/roles", status_code=201)
def assign_role(user_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("admin", "manage_access"))):
    """Give a custom role for a scope and, optionally, a period (a temporary assignment). Several roles can be combined."""
    write_allowed(user)
    target = db.get(models.User, user_id)
    role = db.query(models.Role).filter_by(key=str(payload.get("role_key", ""))).first()
    if not target or not role:
        raise HTTPException(404, "User or role not found")
    st, sv = str(payload.get("scope_type", "org")), payload.get("scope_value")
    if st not in rbac.SCOPES:
        raise HTTPException(422, f"scope_type must be one of {', '.join(rbac.SCOPES)}")
    if st in ("unit", "unit_tree") and not db.get(models.OrgUnit, int(sv or 0)) or st == "job_family" and not db.get(models.JobFamily, int(sv or 0)):
        raise HTTPException(422, "scope_value must be an existing org unit / job family")
    start, end = _parse_dt(payload.get("valid_from"), "valid_from"), _parse_dt(payload.get("valid_to"), "valid_to")
    if start and end and end < start:
        raise HTTPException(422, "valid_to is before valid_from")
    ur = models.UserRole(user_id=user_id, role_key=role.key, scope_type=st, scope_value=int(sv) if sv else None, valid_from=start, valid_to=end, created_by=user.username)
    db.add(ur)
    audit(db, user.username, "role_assign", "user", target.username, {"role": role.key, "scope": st, "value": sv, "to": str(end)})
    db.commit()
    return {"id": ur.id}


@router.delete("/users/{user_id}/roles/{assignment_id}", status_code=204)
def unassign_role(user_id: int, assignment_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("admin", "manage_access"))):
    ur = db.get(models.UserRole, assignment_id)
    if ur and ur.user_id == user_id:
        db.delete(ur)
        audit(db, user.username, "role_unassign", "user", user_id, {"role": ur.role_key})
        db.commit()


@router.get("/users/{user_id}/effective-access")
def effective_access(user_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    if not (user.at_least("hr") or user.user_id == user_id):
        raise HTTPException(403, "You can only see your own access")
    target = db.get(models.User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    return rbac.effective_access(db, target)

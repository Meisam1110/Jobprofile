"""First-run setup, sign-in, account self-service, user management and API keys."""
from __future__ import annotations

import json
import logging
import secrets

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models, schemas
from ..config import settings
from ..database import get_db
from ..security import (
    ROLES,
    CurrentUser,
    check_login_allowed,
    clear_login_failures,
    get_current_user,
    hash_api_key,
    hash_password,
    make_token,
    record_login_failure,
    require_role,
    validate_password_strength,
    verify_password,
)
from ..services import ai as ai_service
from ..services import captcha, ldapauth
from ..services.settingsvc import get_setting
from ..services.versioning import audit

router = APIRouter(prefix="/api", tags=["auth"])


@router.get("/auth/status")
def status(db: Session = Depends(get_db)):
    """Public: tells the UI whether the first-run setup is still needed."""
    return {
        "initialized": db.query(models.User).count() > 0,
        "app_name": settings.app_name,
        "org_name": get_setting(db, "branding").get("org_name", ""),
        "sso_enabled": bool(settings.oidc_issuer),
        "ldap_enabled": ldapauth.enabled(),
        "captcha_enabled": settings.captcha_enabled,
        "ai_configured": ai_service.anthropic_available(),
    }


@router.get("/auth/captcha")
def get_captcha():
    """A fresh CAPTCHA challenge (image + signed id) for the sign-in form."""
    return captcha.new_challenge()


@router.post("/auth/setup", response_model=schemas.LoginResponse, status_code=201)
def first_run_setup(payload: schemas.SetupRequest, db: Session = Depends(get_db)):
    """Create the first administrator. Only possible while no account exists."""
    if db.query(models.User).count() > 0:
        raise HTTPException(409, "The system is already set up")
    error = validate_password_strength(payload.password)
    if error:
        raise HTTPException(422, error)
    user = models.User(username=payload.username, full_name=payload.full_name or payload.username,
                       email=payload.email, role="admin", password_hash=hash_password(payload.password))
    db.add(user)
    audit(db, payload.username, "first_run_setup", "user", payload.username)
    db.commit()
    return {"token": make_token(user.username), "user": user}


def _provision_directory_user(db: Session, found: "ldapauth.DirectoryUser") -> models.User | None:
    """Match the directory identity to a local account, or create one when unmapped users are allowed.

    The account is matched on the STABLE directory id first (so a renamed user / changed e-mail keeps their account and
    never gets a second one), then on the user name. Unknown users are refused unless JPMS_LDAP_ALLOW_UNMAPPED is on."""
    log = logging.getLogger("jpms.ldap")
    existing = None
    if found.external_id:
        existing = db.query(models.User).filter(models.User.external_id == found.external_id, models.User.auth_source == "ldap").first()
    if existing is None:
        existing = db.query(models.User).filter(func.lower(models.User.username) == found.username.lower()).first()
    if existing is not None and existing.auth_source != "ldap":
        log.warning("Directory user %s matches a local account; refusing (local accounts use local passwords)", found.username)
        return None
    if existing is None and not settings.ldap_allow_unmapped:
        log.warning("Directory user %s is not mapped to an account and JPMS_LDAP_ALLOW_UNMAPPED is off", found.username)
        return None
    employee = None
    if found.employee_no:
        employee = db.query(models.Employee).filter_by(employee_no=found.employee_no).first()
    if employee is None and found.email:
        employee = db.query(models.Employee).filter(func.lower(models.Employee.email) == found.email.lower()).first()
    group_driven = bool(json.loads(settings.ldap_group_map or "{}"))
    if existing is None:
        existing = models.User(username=found.username, full_name=found.full_name, email=found.email, role=found.role, password_hash="", auth_source="ldap",
                               external_id=found.external_id, is_active=True, employee_id=employee.id if employee else None)
        db.add(existing)
        audit(db, found.username, "ldap_user_created", "user", found.username, {"role": found.role})
    else:
        if existing.username.lower() != found.username.lower():  # renamed in the directory
            clash = db.query(models.User).filter(func.lower(models.User.username) == found.username.lower(), models.User.id != existing.id).first()
            if clash is not None:
                log.warning("Directory user %s was renamed to a name that is already taken", found.username)
                return None
            audit(db, found.username, "ldap_user_renamed", "user", existing.id, {"from": existing.username, "to": found.username})
            existing.username = found.username
        if found.external_id and not existing.external_id:
            existing.external_id = found.external_id
        existing.full_name = found.full_name or existing.full_name
        existing.email = found.email or existing.email
        if group_driven and existing.role != found.role:  # the directory is the source of truth for roles
            audit(db, found.username, "ldap_role_changed", "user", existing.id, {"from": existing.role, "to": found.role})
            existing.role = found.role
        if employee is not None and existing.employee_id is None:
            existing.employee_id = employee.id
    return existing


@router.post("/auth/login", response_model=schemas.LoginResponse)
def login(payload: schemas.LoginRequest, request: Request, db: Session = Depends(get_db)):
    key = f"{payload.username.lower()}|{request.client.host if request.client else ''}"
    check_login_allowed(db, key)
    if settings.captcha_enabled and not captcha.verify(db, payload.captcha_id, payload.captcha_answer):
        record_login_failure(db, key)
        raise HTTPException(400, {"code": "captcha_invalid", "message": "The security code is wrong or expired. Try the new one."})
    user = db.query(models.User).filter(models.User.username == payload.username).first()
    authenticated = None
    if user is not None and user.password_hash:  # local account (e.g. the break-glass administrator)
        if user.is_active and verify_password(payload.password, user.password_hash):
            authenticated = user
    elif ldapauth.enabled() and (user is None or user.auth_source == "ldap"):
        try:
            found = ldapauth.authenticate(payload.username, payload.password)
        except ldapauth.LdapUnavailable as exc:
            logging.getLogger("jpms.ldap").error("Directory sign-in failed: %s", exc)
            raise HTTPException(503, "The directory (Active Directory) is not reachable right now. Ask an administrator, or use a local account.")
        if found is not None:
            row = _provision_directory_user(db, found)
            if row is not None and row.is_active:
                authenticated = row
    if authenticated is None:
        record_login_failure(db, key)
        audit(db, payload.username, "login_failed", "user", payload.username)
        db.commit()
        raise HTTPException(401, "Invalid username or password")
    user = authenticated
    clear_login_failures(db, key)
    user.last_login = models.utcnow()
    audit(db, user.username, "login", "user", user.id, {"via": user.auth_source})
    db.commit()
    return {"token": make_token(user.username), "user": user}


@router.get("/auth/me")
def me(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    employee = db.get(models.Employee, user.employee_id) if user.employee_id else None
    return {
        "username": user.username, "full_name": user.full_name, "role": user.role, "user_id": user.user_id,
        "employee": {"id": employee.id, "full_name": employee.full_name, "job_title": employee.job_title,
                     "profile_id": employee.profile_id, "aspiration_profile_id": employee.aspiration_profile_id} if employee else None,
    }


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


@router.post("/auth/change-password")
def change_password(payload: PasswordChange, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(models.User, user.user_id) if user.user_id else None
    if row is None or not row.password_hash:
        raise HTTPException(400, "This account does not use a local password")
    if not verify_password(payload.current_password, row.password_hash):
        raise HTTPException(403, "Current password is incorrect")
    error = validate_password_strength(payload.new_password)
    if error:
        raise HTTPException(422, error)
    row.password_hash = hash_password(payload.new_password)
    row.must_change_password = False
    audit(db, user.username, "change_password", "user", row.id)
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------- users
def _active_admins(db: Session) -> int:
    return db.query(models.User).filter_by(role="admin", is_active=True).count()


@router.get("/users", response_model=list[schemas.UserOut])
def list_users(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    return db.query(models.User).order_by(models.User.username).all()


@router.post("/users", response_model=schemas.UserOut, status_code=201)
def create_user(payload: schemas.UserCreate, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    if payload.role not in ROLES:
        raise HTTPException(422, f"Role must be one of {', '.join(ROLES)}")
    if payload.auth_source not in ("local", "ldap"):
        raise HTTPException(422, "auth_source must be 'local' or 'ldap'")
    if db.query(models.User).filter(models.User.username == payload.username).first():
        raise HTTPException(409, "That username already exists")
    if payload.auth_source == "ldap":  # a mapped directory account: no local password, signs in with the domain password
        if payload.external_id and db.query(models.User).filter(models.User.external_id == payload.external_id).first():
            raise HTTPException(409, "That directory identity is already mapped to an account")
        password_hash = ""
    else:
        error = validate_password_strength(payload.password)
        if error:
            raise HTTPException(422, error)
        password_hash = hash_password(payload.password)
    new = models.User(username=payload.username, full_name=payload.full_name or payload.username, email=payload.email, role=payload.role,
                      password_hash=password_hash, auth_source=payload.auth_source, external_id=payload.external_id.strip(), employee_id=payload.employee_id, is_active=True)
    db.add(new)
    audit(db, user.username, "create_user", "user", payload.username, {"role": payload.role, "auth_source": payload.auth_source})
    db.commit()
    return new


@router.patch("/users/{user_id}", response_model=schemas.UserOut)
def update_user(user_id: int, payload: schemas.UserUpdate, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    row = db.get(models.User, user_id)
    if not row:
        raise HTTPException(404, "User not found")
    data = payload.model_dump(exclude_unset=True)
    demoting = (data.get("role") and data["role"] != "admin") or data.get("is_active") is False
    if row.role == "admin" and row.is_active and demoting and _active_admins(db) <= 1:
        raise HTTPException(409, "At least one active administrator must remain")
    if "role" in data:
        if data["role"] not in ROLES:
            raise HTTPException(422, f"Role must be one of {', '.join(ROLES)}")
        row.role = data["role"]
    for field in ("full_name", "email", "is_active", "employee_id", "external_id"):
        if field in data:
            setattr(row, field, data[field])
    if data.get("password"):
        error = validate_password_strength(data["password"])
        if error:
            raise HTTPException(422, error)
        row.password_hash = hash_password(data["password"])
        row.must_change_password = True
    audit(db, user.username, "update_user", "user", row.id, {k: v for k, v in data.items() if k != "password"})
    db.commit()
    return row


@router.get("/users/{user_id}/scope")
def get_user_scope(user_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """Org units (with their sub-trees) a user covers, e.g. the units of an HR business partner."""
    rows = db.query(models.OrgUnit).join(models.UserScope, models.UserScope.unit_id == models.OrgUnit.id).filter(models.UserScope.user_id == user_id).all()
    return {"unit_ids": [u.id for u in rows], "units": [{"id": u.id, "name": u.name, "unit_type": u.unit_type} for u in rows]}


@router.put("/users/{user_id}/scope")
def set_user_scope(user_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    row = db.get(models.User, user_id)
    if not row:
        raise HTTPException(404, "User not found")
    ids = sorted({int(i) for i in payload.get("unit_ids", [])})
    found = {u.id for u in db.query(models.OrgUnit.id).filter(models.OrgUnit.id.in_(ids or [-1])).all()}
    if set(ids) - found:
        raise HTTPException(422, "Unknown org unit in the list")
    db.query(models.UserScope).filter_by(user_id=user_id).delete()
    for uid in ids:
        db.add(models.UserScope(user_id=user_id, unit_id=uid))
    audit(db, user.username, "set_user_scope", "user", user_id, {"unit_ids": ids})
    db.commit()
    return {"unit_ids": ids}


# ---------------------------------------------------------------- API keys
class ApiKeyCreate(BaseModel):
    name: str
    role: str = "employee"  # employee = read-only


@router.get("/api-keys")
def list_keys(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    return [{"id": k.id, "name": k.name, "prefix": k.prefix, "role": k.role, "is_active": k.is_active,
             "created_at": k.created_at, "last_used": k.last_used, "created_by": k.created_by}
            for k in db.query(models.ApiKey).order_by(models.ApiKey.id.desc())]


@router.post("/api-keys", status_code=201)
def create_key(payload: ApiKeyCreate, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    if payload.role not in ROLES or payload.role == "admin":
        raise HTTPException(422, "API keys may have the role employee (read-only), manager or hr")
    raw = "jpms_" + secrets.token_urlsafe(32)
    db.add(models.ApiKey(name=payload.name.strip() or "integration", prefix=raw[:10], key_hash=hash_api_key(raw),
                         role=payload.role, created_by=user.username))
    audit(db, user.username, "create_api_key", "api_key", payload.name, {"role": payload.role})
    db.commit()
    return {"key": raw, "note": "Copy this key now - it cannot be shown again."}


@router.delete("/api-keys/{key_id}", status_code=204)
def revoke_key(key_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    row = db.get(models.ApiKey, key_id)
    if not row:
        raise HTTPException(404, "API key not found")
    row.is_active = False
    audit(db, user.username, "revoke_api_key", "api_key", row.name)
    db.commit()

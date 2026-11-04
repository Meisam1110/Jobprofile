"""First-run setup, sign-in, account self-service, user management and API keys."""
from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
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
        "ai_configured": ai_service.anthropic_available(),
    }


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


@router.post("/auth/login", response_model=schemas.LoginResponse)
def login(payload: schemas.LoginRequest, request: Request, db: Session = Depends(get_db)):
    key = f"{payload.username.lower()}|{request.client.host if request.client else ''}"
    check_login_allowed(key)
    user = db.query(models.User).filter(models.User.username == payload.username).first()
    if not user or not user.is_active or not user.password_hash or not verify_password(payload.password, user.password_hash):
        record_login_failure(key)
        audit(db, payload.username, "login_failed", "user", payload.username)
        db.commit()
        raise HTTPException(401, "Invalid username or password")
    clear_login_failures(key)
    user.last_login = models.utcnow()
    audit(db, user.username, "login", "user", user.id)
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
    if db.query(models.User).filter(models.User.username == payload.username).first():
        raise HTTPException(409, "That username already exists")
    error = validate_password_strength(payload.password)
    if error:
        raise HTTPException(422, error)
    new = models.User(username=payload.username, full_name=payload.full_name or payload.username, email=payload.email,
                      role=payload.role, password_hash=hash_password(payload.password), employee_id=payload.employee_id)
    db.add(new)
    audit(db, user.username, "create_user", "user", payload.username, {"role": payload.role})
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
    for field in ("full_name", "email", "is_active", "employee_id"):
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

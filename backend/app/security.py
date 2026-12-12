"""Authentication & authorization.

* Local accounts: PBKDF2-SHA256 password hashes, HMAC-signed bearer tokens with expiry.
* API keys (``X-API-Key``) for integrations, stored hashed, with a role (read-only by default).
* Optional SSO: validate OIDC access tokens (Microsoft Entra ID etc.) when
  ``JPMS_OIDC_ISSUER`` is set — requires ``PyJWT[crypto]``.
* Roles are ordered: employee < manager < hrbp (HR business partner) < hr < oa (OA specialist) < admin. Enforced server-side.
  The final approval of a profile is reserved for one role (default "oa"), see services/workflow.py.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

from fastapi import Depends, HTTPException, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models
from .config import settings
from .database import SessionLocal, get_db

ROLE_RANK = {"employee": 0, "auditor": 0, "manager": 1, "hrbp": 2, "hr": 3, "oa": 4, "admin": 5}
ROLES = list(ROLE_RANK)
PBKDF2_ITERATIONS = 240_000


# ---------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ITERATIONS).hex()
    return f"pbkdf2${PBKDF2_ITERATIONS}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt, digest = stored.split("$")
        if scheme != "pbkdf2":
            return False
        candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iterations)).hex()
        return hmac.compare_digest(candidate, digest)
    except (ValueError, AttributeError):
        return False


def validate_password_strength(password: str) -> str | None:
    """Return an error message, or None if the password is acceptable."""
    if len(password) < 8:
        return "Password must be at least 8 characters long."
    if password.lower() in {"password", "12345678", "123456789", "qwertyui", "demo1234"}:
        return "That password is too common."
    return None


# ------------------------------------------------------------------- tokens
_secret_cache: str | None = None


def get_secret() -> str:
    """Signing secret: env var if set, else a random one persisted in the database."""
    global _secret_cache
    if settings.auth_secret:
        return settings.auth_secret
    if _secret_cache:
        return _secret_cache
    db = SessionLocal()
    try:
        row = db.get(models.Setting, "auth_secret")
        if row is None or not row.value.get("v"):
            # several worker processes may start together: the primary key makes exactly one insert win
            try:
                db.add(models.Setting(key="auth_secret", value={"v": secrets.token_hex(32)}))
                db.commit()
            except IntegrityError:
                db.rollback()
        db.expire_all()
        _secret_cache = db.get(models.Setting, "auth_secret").value["v"]
    finally:
        db.close()
    return _secret_cache


def reset_secret_cache() -> None:
    global _secret_cache
    _secret_cache = None


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make_token(username: str, hours: int | None = None) -> str:
    payload = _b64(json.dumps({"sub": username, "exp": int(time.time() + 3600 * (hours or settings.token_hours))}).encode())
    sig = hmac.new(get_secret().encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def parse_token(token: str) -> str | None:
    """Return the username for a valid, unexpired local token."""
    try:
        payload, sig = token.rsplit(".", 1)
        expected = hmac.new(get_secret().encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(_unb64(payload))
        if data["exp"] < time.time():
            return None
        return data["sub"]
    except (ValueError, KeyError, json.JSONDecodeError):
        return None


# ------------------------------------------------------------ rate limiting
# Stored in the database (not in memory) so every worker process sees the same count.
MAX_FAILURES = 5
WINDOW_SECONDS = 300


def check_login_allowed(db: Session, key: str) -> None:
    """Uses the caller's session on purpose: opening a second connection inside a request can exhaust the pool
    (every request holding one connection while waiting for another) when many people sign in at once."""
    from datetime import timedelta

    cutoff = models.utcnow() - timedelta(seconds=WINDOW_SECONDS)
    db.query(models.LoginFailure).filter(models.LoginFailure.at < cutoff).delete()
    recent = db.query(models.LoginFailure).filter(models.LoginFailure.key == key, models.LoginFailure.at >= cutoff).count()
    db.commit()
    if recent >= MAX_FAILURES:
        raise HTTPException(429, "Too many failed sign-in attempts. Try again in a few minutes.")


def record_login_failure(db: Session, key: str) -> None:
    db.add(models.LoginFailure(key=key))
    db.commit()


def clear_login_failures(db: Session, key: str) -> None:
    db.query(models.LoginFailure).filter(models.LoginFailure.key == key).delete()


# ------------------------------------------------------------- current user
class CurrentUser:
    def __init__(self, username: str, role: str, user_id: int | None = None, full_name: str = "", employee_id: int | None = None, via: str = "token"):
        self.username = username
        self.role = role
        self.user_id = user_id
        self.full_name = full_name or username
        self.employee_id = employee_id
        self.via = via  # token | api_key | oidc

    @property
    def rank(self) -> int:
        return ROLE_RANK.get(self.role, -1)

    def at_least(self, role: str) -> bool:
        return self.rank >= ROLE_RANK[role]


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _oidc_user(token: str, db: Session) -> CurrentUser | None:
    if not settings.oidc_issuer:
        return None
    from .services.oidc import validate_token  # imported lazily: needs PyJWT

    claims = validate_token(token)
    if not claims:
        return None
    username = claims.get("preferred_username") or claims.get("upn") or claims.get("email") or claims.get("sub")
    role_map = json.loads(settings.oidc_role_map or "{}")
    claim_value = claims.get(settings.oidc_role_claim, [])
    values = [claim_value] if isinstance(claim_value, str) else list(claim_value or [])
    role = "employee"
    for value in values:
        mapped = role_map.get(value)
        if mapped in ROLE_RANK and ROLE_RANK[mapped] > ROLE_RANK[role]:
            role = mapped
    user = db.query(models.User).filter_by(username=username).first()
    if user is None:
        user = models.User(username=username, full_name=claims.get("name", username), email=claims.get("email", ""), role=role)
        db.add(user)
        db.commit()
    elif user.role != role and (values or role_map):  # a configured role map makes the IdP authoritative
        user.role = role
        db.commit()
    if not user.is_active:
        return None
    return CurrentUser(user.username, user.role, user.id, user.full_name, user.employee_id, via="oidc")


def get_current_user(request: Request, db: Session = Depends(get_db)) -> CurrentUser:
    api_key = request.headers.get("x-api-key")
    if api_key:
        row = db.query(models.ApiKey).filter_by(key_hash=hash_api_key(api_key), is_active=True).first()
        if row is None:
            raise HTTPException(401, "Invalid API key")
        row.last_used = models.utcnow()
        db.commit()
        return CurrentUser(f"api:{row.name}", row.role, via="api_key")

    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
        username = parse_token(token)
        if username:
            user = db.query(models.User).filter_by(username=username).first()
            if user and user.is_active:
                return CurrentUser(user.username, user.role, user.id, user.full_name, user.employee_id)
        else:
            oidc = _oidc_user(token, db)
            if oidc:
                return oidc
    raise HTTPException(401, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})


def require_role(minimum: str):
    def checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not user.at_least(minimum):
            raise HTTPException(403, f"Requires role '{minimum}' or higher")
        return user

    return checker


def write_allowed(user: CurrentUser) -> None:
    """API keys with the default 'employee' role are read-only; everyone else writes per role."""
    if user.via == "api_key" and user.role == "employee":
        raise HTTPException(403, "This API key is read-only")

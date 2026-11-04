"""Notifications: in-app records, optional SMTP e-mail and outbound webhooks."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import smtplib
import threading
from email.message import EmailMessage

import httpx
from sqlalchemy.orm import Session

from .. import models
from ..config import settings
from ..database import SessionLocal
from ..security import ROLE_RANK

log = logging.getLogger("jpms.notifications")

EVENTS = [
    "profile.created", "profile.updated", "profile.submitted", "profile.approved", "profile.rejected",
    "profile.published", "profile.archived", "change_request.created", "change_request.resolved",
]


def users_with_role(db: Session, minimum_role: str, exact: bool = False) -> list[models.User]:
    rank = ROLE_RANK[minimum_role]
    users = db.query(models.User).filter(models.User.is_active.is_(True)).all()
    return [u for u in users if (ROLE_RANK.get(u.role, -1) == rank if exact else ROLE_RANK.get(u.role, -1) >= rank)]


def notify(db: Session, usernames: list[str], notif_type: str, message: str, profile_id: int | None = None, email_subject: str | None = None) -> None:
    emails = []
    for username in dict.fromkeys(usernames):
        db.add(models.Notification(username=username, notif_type=notif_type, message=message, profile_id=profile_id))
    if settings.smtp_host and usernames:
        for user in db.query(models.User).filter(models.User.username.in_(usernames)).all():
            if user.email:
                emails.append(user.email)
        if emails:
            link = f"\n\n{settings.public_url}/profiles/{profile_id}" if settings.public_url and profile_id else ""
            threading.Thread(target=_send_email, args=(emails, email_subject or notif_type.replace("_", " ").title(), message + link), daemon=True).start()


def notify_role(db: Session, minimum_role: str, notif_type: str, message: str, profile_id: int | None = None, exclude: str | None = None, exact: bool = False) -> None:
    names = [u.username for u in users_with_role(db, minimum_role, exact) if u.username != exclude]
    if names:
        notify(db, names, notif_type, message, profile_id)


def _send_email(recipients: list[str], subject: str, body: str) -> None:
    try:
        msg = EmailMessage()
        msg["Subject"] = f"[{settings.app_name}] {subject}"
        msg["From"] = settings.smtp_from or settings.smtp_user
        msg["To"] = ", ".join(recipients)
        msg.set_content(body)
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            if settings.smtp_tls:
                smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
    except Exception as exc:  # never let e-mail problems break a request
        log.warning("E-mail send failed: %s", exc)


def emit_event(db: Session, event: str, text: str, data: dict | None = None) -> None:
    """Queue outbound webhooks for an event (delivered in background threads)."""
    hooks = db.query(models.Webhook).filter_by(is_active=True).all()
    for hook in hooks:
        if hook.events and event not in hook.events:
            continue
        threading.Thread(target=_post_webhook, args=(hook.id, hook.url, hook.secret, event, text, data or {}), daemon=True).start()


def _post_webhook(hook_id: int, url: str, secret: str, event: str, text: str, data: dict) -> None:
    body = json.dumps({"event": event, "text": text, "data": data}, default=str)
    headers = {"content-type": "application/json"}
    if secret:
        headers["X-JPMS-Signature"] = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    status = ""
    try:
        status = str(httpx.post(url, content=body, headers=headers, timeout=10).status_code)
    except Exception as exc:
        status = f"error: {type(exc).__name__}"
    db = SessionLocal()
    try:
        hook = db.get(models.Webhook, hook_id)
        if hook:
            hook.last_status = status
            hook.last_attempt = models.utcnow()
            db.commit()
    finally:
        db.close()

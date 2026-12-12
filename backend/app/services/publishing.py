"""Shared 'publish a profile' step (used by the configurable workflow engine)."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from .. import models
from . import notifications as notif
from . import periodic, translations
from .settingsvc import get_setting
from .versioning import snapshot


def publish(db: Session, profile: models.JobProfile, username: str, comment: str = "", effective_date: datetime | None = None) -> models.ProfileVersion:
    """Mark the profile Published and store an immutable published version (with the approved translations) that takes effect on ``effective_date``."""
    cfg = get_setting(db, "workflow")
    profile.status, profile.is_active = "Published", True
    profile.approved_date = models.utcnow()
    profile.next_review_date = models.utcnow() + timedelta(days=30 * periodic.interval_months(db, profile)[0])
    db.flush()
    snap = snapshot(db, profile, username, f"Published{(': ' + comment) if comment else ''}")
    snap.is_published, snap.published_by, snap.effective_date = True, username, effective_date or models.utcnow()
    approved: dict = {}
    for row in db.query(models.ProfileTranslation).filter_by(profile_id=profile.id).all():
        ok = {k: v for k, v in (row.fields or {}).items() if translations.field_status(profile, row, k) == "approved"}
        if ok:
            approved[row.language] = ok
    snap.snapshot = {**snap.snapshot, "_translations": approved}
    if profile.created_by and db.query(models.User.id).filter_by(username=profile.created_by).first() and profile.created_by != username:
        notif.notify(db, [profile.created_by], "profile_published", f"'{profile.job_title}' was published", profile.id)
    effective = snap.effective_date or models.utcnow()
    if effective <= models.utcnow():
        periodic.notify_holders(db, profile, snap.version_no)
    notif.emit_event(db, "profile.published", f"'{profile.job_title}' published by {username}", {"id": profile.id})
    return snap

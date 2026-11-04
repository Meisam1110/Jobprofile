"""Version snapshots and audit logging."""
from __future__ import annotations

import hashlib
import json

from sqlalchemy.orm import Session

from .. import models
from .profilesvc import serialize_profile


def snapshot(db: Session, profile: models.JobProfile, actor: str, note: str = "") -> models.ProfileVersion:
    """Store the current state as a new immutable version and bump the revision counter."""
    # Foreign keys may have been reassigned without the relationship objects being
    # refreshed; flush and expire them so the snapshot reflects the saved state.
    db.flush()
    db.expire(profile, ["grade", "role_family", "job_family", "division", "department"])
    profile.version = (profile.version or 0) + 1
    snap = models.ProfileVersion(
        profile_id=profile.id,
        version_no=profile.version,
        snapshot=serialize_profile(profile),
        change_note=note,
        changed_by=actor,
    )
    db.add(snap)
    return snap


def content_hash(profile: models.JobProfile) -> str:
    """Integrity hash of the profile content — what a digital signature covers."""
    blob = json.dumps(serialize_profile(profile), sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def audit(db: Session, actor: str, action: str, entity: str = "", entity_id="", detail: dict | None = None) -> None:
    db.add(models.AuditLog(actor=actor, action=action, entity=entity, entity_id=str(entity_id), detail=detail or {}))

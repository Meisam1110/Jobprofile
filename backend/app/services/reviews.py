"""Periodic review scan: raises 'review due' and 'profile expired' notifications."""
from __future__ import annotations

import logging
import threading
import time
from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import models
from ..config import settings
from ..database import SessionLocal
from . import notifications as notif
from .settingsvc import get_setting

log = logging.getLogger("jpms.reviews")


def _already_notified(db: Session, notif_type: str, profile_id: int) -> bool:
    return db.query(models.Notification.id).filter_by(notif_type=notif_type, profile_id=profile_id, is_read=False).first() is not None


def run_review_scan(db: Session) -> dict:
    """Published profiles past their review date -> 'review_due'; long past -> 'profile_expired'.
    Notifications are not repeated while an earlier one is still unread."""
    if db.get_bind().dialect.name == "postgresql":
        # several worker processes run this on a timer: only one may do the scan at a time
        if not db.execute(text("SELECT pg_try_advisory_xact_lock(7305001)")).scalar():
            return {"review_due": 0, "expired": 0, "checked": 0, "skipped": "another worker is scanning"}
    now = models.utcnow()
    cfg = get_setting(db, "workflow")
    cycle = timedelta(days=30 * int(cfg.get("review_cycle_months", 24)))
    due = expired = 0
    profiles = db.query(models.JobProfile).filter(models.JobProfile.status == "Published", models.JobProfile.is_active.is_(True)).all()
    for p in profiles:
        review_date = p.next_review_date or (p.approved_date + cycle if p.approved_date else None)
        if not review_date or review_date > now:
            continue
        overdue_by = now - review_date
        kind = "profile_expired" if overdue_by > cycle else "review_due"
        if _already_notified(db, kind, p.id):
            continue
        owners = {p.created_by} if p.created_by and db.query(models.User.id).filter_by(username=p.created_by).first() else set()
        names = {u.username for u in notif.users_with_role(db, "hr")} | owners
        label = "has not been reviewed for over two review cycles" if kind == "profile_expired" else "is due for review"
        notif.notify(db, sorted(names), kind, f"'{p.job_title}' {label} (review date {review_date:%Y-%m-%d})", p.id)
        due += kind == "review_due"
        expired += kind == "profile_expired"
    from . import wfengine

    from . import periodic

    deadlines = wfengine.process_deadlines(db)
    review = periodic.run(db)
    from . import ifs as ifs_service

    sync = ifs_service.scheduled(db)
    db.commit()
    return {"review_due": due, "expired": expired, "checked": len(profiles), **deadlines, **review, **sync}


_started = False
last_run: dict = {"at": None, "result": None}


def start_scheduler() -> None:
    """Background thread: scan shortly after start-up, then every scan_interval_hours."""
    global _started
    if _started or settings.scan_interval_hours <= 0:
        return
    _started = True

    def loop():
        time.sleep(30)
        while True:
            db = SessionLocal()
            try:
                last_run["result"] = run_review_scan(db)
                last_run["at"] = models.utcnow().isoformat()
            except Exception as exc:
                log.warning("Review scan failed: %s", exc)
            finally:
                db.close()
            time.sleep(settings.scan_interval_hours * 3600)

    threading.Thread(target=loop, daemon=True, name="review-scan").start()

"""IFS synchronisation: status, manual / scheduled runs, run history with discrepancy report, mock data control."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import models
from ..config import settings
from ..database import get_db
from ..security import CurrentUser, get_current_user, require_role, write_allowed
from ..services import ifs
from ..services.settingsvc import set_setting
from ..services.similarity import INDEX
from ..services.versioning import audit

router = APIRouter(prefix="/api/ifs", tags=["ifs"], dependencies=[Depends(get_current_user)])


@router.get("/status")
def status(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    return ifs.status(db)


@router.post("/sync")
def sync(payload: dict = Body(default={}), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    """Run a full or incremental synchronisation now (data flows from IFS to this system only)."""
    write_allowed(user)
    mode = payload.get("mode", "incremental")
    if mode not in ("full", "incremental"):
        raise HTTPException(422, "mode must be full or incremental")
    run = ifs.run_sync(db, mode, "manual", user.username)
    audit(db, user.username, "ifs_sync", "sync", run.id, {"status": run.status, "mode": mode})
    db.commit()
    INDEX.dirty = True
    return _out(run, full=True)


def _out(r: models.SyncRun, full: bool = False) -> dict:
    out = {"id": r.id, "adapter": r.adapter, "mode": r.mode, "trigger": r.trigger, "status": r.status, "counts": r.counts, "error": r.error,
           "started_at": r.started_at, "finished_at": r.finished_at, "discrepancy_count": len(r.discrepancies or [])}
    if full:
        out["discrepancies"] = r.discrepancies or []
    return out


@router.get("/runs")
def runs(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    return [_out(r) for r in db.query(models.SyncRun).order_by(models.SyncRun.id.desc()).limit(50).all()]


@router.get("/runs/{run_id}")
def run_detail(run_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    r = db.get(models.SyncRun, run_id)
    if not r:
        raise HTTPException(404, "Run not found")
    return _out(r, full=True)


@router.put("/schedule")
def schedule(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    hours = int(payload.get("interval_hours", 24))
    if not 1 <= hours <= 168:
        raise HTTPException(422, "interval_hours must be 1-168")
    set_setting(db, "ifs_schedule", {"enabled": bool(payload.get("enabled")), "interval_hours": hours})
    audit(db, user.username, "ifs_schedule", "settings", "ifs", {"enabled": bool(payload.get("enabled")), "hours": hours})
    db.commit()
    return ifs.status(db)["schedule"]


@router.post("/mock/mutate")
def mutate_mock(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    """Change the mock IFS data like the real system would (demo / test aid; refused when the real adapter is configured)."""
    if settings.ifs_adapter == "http":
        raise HTTPException(409, "The mock is not in use")
    ifs.mock_mutate(db, payload)
    db.commit()
    return {"ok": True}


@router.post("/push")
def push(user: CurrentUser = Depends(require_role("admin"))):
    """Sending data back to IFS is not available: it needs a confirmed contract and an explicit permission."""
    if not settings.ifs_write_enabled:
        raise HTTPException(403, "Write-back to IFS is disabled. The direction of synchronisation is from IFS into this system.")
    raise HTTPException(501, "Write-back to IFS is not implemented until the API contract is confirmed")

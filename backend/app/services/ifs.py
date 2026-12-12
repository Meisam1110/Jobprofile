"""IFS adapter and synchronisation (direction: FROM IFS into this system).

Until the real API contract is confirmed, the ``mock`` adapter serves a small fictional organisation so every sync scenario can run without
IFS. The ``http`` adapter is a configurable skeleton: it refuses to run unless JPMS_IFS_CONTRACT_CONFIRMED is set, because its endpoint
paths and field names are placeholders that must be replaced by the real contract. Nothing is ever written back to IFS.
"""
from __future__ import annotations

import time
from datetime import datetime

from sqlalchemy.orm import Session

from .. import models
from ..config import settings
from . import notifications as notif
from .settingsvc import get_setting, set_setting

ENTITIES = ("units", "positions", "employees", "assignments")

MOCK_DEFAULT = {
    "units": [
        {"external_id": "U-1", "name": "Mock Network Division", "unit_type": "division", "parent": "", "active": True, "updated": 1},
        {"external_id": "U-2", "name": "Mock Planning Dept", "unit_type": "department", "parent": "U-1", "active": True, "updated": 1},
        {"external_id": "U-3", "name": "Mock Finance Division", "unit_type": "division", "parent": "", "active": True, "updated": 1},
    ],
    "positions": [
        {"external_id": "P-1", "code": "MOCK-P1", "title": "Planner", "unit": "U-2", "updated": 1},
        {"external_id": "P-2", "code": "MOCK-P2", "title": "Senior Planner", "unit": "U-2", "updated": 1},
        {"external_id": "P-3", "code": "MOCK-P3", "title": "Accountant", "unit": "U-3", "updated": 1},
    ],
    "employees": [
        {"external_id": "E-1", "employee_no": "MOCK-E1", "name": "Mock Manager", "email": "m1@example.test", "unit": "U-2", "manager": "", "status": "active", "updated": 1},
        {"external_id": "E-2", "employee_no": "MOCK-E2", "name": "Mock Planner", "email": "m2@example.test", "unit": "U-2", "manager": "E-1", "status": "active", "updated": 1},
        {"external_id": "E-3", "employee_no": "MOCK-E3", "name": "Mock Accountant", "email": "m3@example.test", "unit": "U-3", "manager": "", "status": "active", "updated": 1},
    ],
    "assignments": [
        {"external_id": "A-1", "employee": "E-1", "position": "P-2", "start": "2025-01-01", "end": "", "primary": True, "updated": 1},
        {"external_id": "A-2", "employee": "E-2", "position": "P-1", "start": "2025-06-01", "end": "", "primary": True, "updated": 1},
        {"external_id": "A-3", "employee": "E-3", "position": "P-3", "start": "2025-03-01", "end": "", "primary": True, "updated": 1},
    ],
    "version": 1,
}


class MockClient:
    name = "mock"

    def __init__(self, db: Session):
        self.db = db
        self.data = get_setting(db, "ifs_mock", MOCK_DEFAULT)

    def fetch(self, entity: str, since: int | None = None) -> list[dict]:
        return [r for r in self.data.get(entity, []) if since is None or r.get("updated", 0) > since]

    def version(self) -> int:
        return int(self.data.get("version", 1))


class HttpClient:
    """Skeleton for the real IFS API. The paths and field names below are PLACEHOLDERS until the contract is confirmed."""

    name = "http"

    def __init__(self, db: Session):
        if not settings.ifs_contract_confirmed:
            raise RuntimeError("The IFS API contract is not confirmed (JPMS_IFS_CONTRACT_CONFIRMED=false): only the mock adapter may run")
        if not settings.ifs_base_url:
            raise RuntimeError("JPMS_IFS_BASE_URL is not set")

    def fetch(self, entity: str, since: int | None = None) -> list[dict]:
        import httpx

        last: Exception | None = None
        for attempt in range(3):  # retries with a growing pause
            try:
                r = httpx.get(f"{settings.ifs_base_url.rstrip('/')}/{entity}", params={"updated_since": since} if since else None,
                              headers={"Authorization": f"Bearer {settings.ifs_token}"}, timeout=30)
                r.raise_for_status()
                return r.json()
            except Exception as exc:
                last = exc
                time.sleep(0.5 * (attempt + 1))
        raise RuntimeError(f"IFS request for '{entity}' failed after 3 attempts: {type(last).__name__}")

    def version(self) -> int:
        return int(time.time())


def client_for(db: Session):
    return HttpClient(db) if settings.ifs_adapter == "http" else MockClient(db)


def mock_mutate(db: Session, change: dict) -> dict:
    """Change the mock data the way IFS would (for demos and tests): rename / move / deactivate / add rows."""
    data = get_setting(db, "ifs_mock", MOCK_DEFAULT)
    data["version"] = int(data.get("version", 1)) + 1
    v = data["version"]
    for entity, rows in (change or {}).items():
        if entity not in ENTITIES:
            continue
        existing = {r["external_id"]: r for r in data[entity]}
        for row in rows:
            cur = existing.get(row["external_id"])
            if cur is None:
                data[entity].append({**row, "updated": v})
            else:
                cur.update({**row, "updated": v})
    set_setting(db, "ifs_mock", data)
    return data


def _d(v) -> datetime | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def run_sync(db: Session, mode: str, trigger: str, actor: str) -> models.SyncRun:
    run = models.SyncRun(source="ifs", mode=mode, trigger=trigger, adapter=settings.ifs_adapter if settings.ifs_adapter in ("mock", "http") else "mock", counts={}, discrepancies=[])
    db.add(run)
    db.flush()
    state = get_setting(db, "ifs_state", {"since": 0})
    since = int(state.get("since", 0)) if mode == "incremental" else None
    counts = {e: {"created": 0, "updated": 0, "unchanged": 0} for e in ENTITIES}
    disc: list[dict] = []
    try:
        client = client_for(db)
        src = {e: client.fetch(e, since) for e in ENTITIES}
        unit_ids: dict[str, models.OrgUnit] = {u.external_id: u for u in db.query(models.OrgUnit).filter(models.OrgUnit.external_id != "").all()}
        # ---- units (parents first)
        pending = list(src["units"])
        for _ in range(5):
            rest = []
            for r in pending:
                if r.get("parent") and r["parent"] not in unit_ids:
                    rest.append(r)
                    continue
                u = unit_ids.get(r["external_id"])
                new = u is None
                if new:
                    u = db.query(models.OrgUnit).filter_by(name=r["name"], unit_type=r.get("unit_type", "department")).first() or models.OrgUnit(name=r["name"], unit_type=r.get("unit_type", "department"))
                    u.external_id = r["external_id"]
                    db.add(u)
                before = (u.name, u.parent_id, u.valid_to)
                u.name, u.parent_id = r["name"], (unit_ids[r["parent"]].id if r.get("parent") else None)
                db.flush()
                if r.get("active", True) is False and u.valid_to is None:
                    has = db.query(models.Employee).filter_by(org_unit_id=u.id, status="active").count()
                    if has:
                        disc.append({"entity": "units", "id": r["external_id"], "issue": "cannot_close_unit", "detail": f"{has} active employee(s) are still in this unit"})
                    else:
                        u.valid_to = models.utcnow()
                unit_ids[r["external_id"]] = u
                _count(counts["units"], new, before != (u.name, u.parent_id, u.valid_to))
            pending = rest
            if not pending:
                break
        for r in pending:
            disc.append({"entity": "units", "id": r["external_id"], "issue": "dangling_reference", "detail": f"parent {r.get('parent')} is unknown"})
        # ---- positions
        pos_ids: dict[str, models.Position] = {p.external_id: p for p in db.query(models.Position).filter(models.Position.external_id != "").all()}
        for r in src["positions"]:
            p = pos_ids.get(r["external_id"]) or db.query(models.Position).filter_by(position_code=r["code"]).first()
            new = p is None
            if new:
                p = models.Position(position_code=r["code"], status="approved")
                db.add(p)
            before = (p.title, p.org_unit_id)
            p.external_id, p.title = r["external_id"], r.get("title", "")
            unit = unit_ids.get(r.get("unit"))
            if r.get("unit") and unit is None:
                disc.append({"entity": "positions", "id": r["external_id"], "issue": "dangling_reference", "detail": f"unit {r.get('unit')} is unknown"})
            p.org_unit_id = unit.id if unit else p.org_unit_id
            db.flush()
            pos_ids[r["external_id"]] = p
            _count(counts["positions"], new, before != (p.title, p.org_unit_id))
        # ---- employees (managers resolved in a second pass)
        emp_ids: dict[str, models.Employee] = {e.external_id: e for e in db.query(models.Employee).filter(models.Employee.external_id != "").all()}
        for r in src["employees"]:
            e = emp_ids.get(r["external_id"])
            if e is None:
                clash = db.query(models.Employee).filter_by(employee_no=r["employee_no"]).first()
                if clash is not None and clash.external_id and clash.external_id != r["external_id"]:
                    disc.append({"entity": "employees", "id": r["external_id"], "issue": "duplicate_employee_no", "detail": f"{r['employee_no']} belongs to {clash.external_id}"})
                    continue
                e = clash
            new = e is None
            if new:
                e = models.Employee(employee_no=r["employee_no"], full_name=r["name"])
                db.add(e)
            before = (e.full_name, e.email, e.org_unit_id, e.status)
            e.external_id, e.full_name, e.email, e.status = r["external_id"], r["name"], r.get("email", ""), r.get("status", "active")
            unit = unit_ids.get(r.get("unit"))
            if r.get("unit") and unit is None:
                disc.append({"entity": "employees", "id": r["external_id"], "issue": "dangling_reference", "detail": f"unit {r.get('unit')} is unknown"})
            old_unit = e.org_unit_id
            e.org_unit_id = unit.id if unit else e.org_unit_id
            db.flush()
            if not new and old_unit != e.org_unit_id:
                from ..routers.org import access_review_hook

                access_review_hook(db, e, "org unit (IFS sync)", actor)
            emp_ids[r["external_id"]] = e
            _count(counts["employees"], new, before != (e.full_name, e.email, e.org_unit_id, e.status))
        for r in src["employees"]:
            e = emp_ids.get(r["external_id"])
            if e is None:
                continue
            mgr = emp_ids.get(r.get("manager")) if r.get("manager") else None
            if r.get("manager") and mgr is None:
                disc.append({"entity": "employees", "id": r["external_id"], "issue": "dangling_reference", "detail": f"manager {r.get('manager')} is unknown"})
            if (mgr.id if mgr else None) != e.manager_id and (mgr or not r.get("manager")):
                e.manager_id = mgr.id if mgr else None
                counts["employees"]["updated"] += 1 if counts["employees"]["unchanged"] > 0 else 0
        # ---- assignments
        from ..routers.org import sync_employee, sync_position

        for r in src["assignments"]:
            e, p = emp_ids.get(r.get("employee")), pos_ids.get(r.get("position"))
            if e is None or p is None:
                disc.append({"entity": "assignments", "id": r["external_id"], "issue": "dangling_reference", "detail": "employee or position is unknown"})
                continue
            start, end = _d(r.get("start")) or models.utcnow(), _d(r.get("end"))
            a = db.query(models.Assignment).filter_by(employee_id=e.id, position_id=p.id, start_date=start).first()
            new = a is None
            if new:
                a = models.Assignment(employee_id=e.id, position_id=p.id, start_date=start, created_by=f"ifs:{actor}")
                db.add(a)
            before = (a.end_date, a.is_primary)
            a.end_date, a.is_primary = end, bool(r.get("primary", True))
            db.flush()
            _count(counts["assignments"], new, before != (a.end_date, a.is_primary))
            sync_position(db, p.id)
            sync_employee(db, e.id)
        # ---- local records that IFS no longer lists (only on a full run)
        if mode == "full":
            for model, key, ent in ((models.Employee, "employees", "employees"), (models.Position, "positions", "positions"), (models.OrgUnit, "units", "units")):
                present = {r["external_id"] for r in src[key]}
                for row in db.query(model).filter(model.external_id != "").all():
                    if row.external_id not in present:
                        disc.append({"entity": ent, "id": row.external_id, "issue": "missing_in_source", "detail": "exists here, not listed by IFS any more"})
        run.status = "ok"
        set_setting(db, "ifs_state", {"since": client.version()})
    except Exception as exc:
        run.status, run.error = "failed", f"{type(exc).__name__}: {exc}"[:500]
    run.counts, run.discrepancies, run.finished_at = counts, disc[:500], models.utcnow()
    if run.status == "failed":
        notif.notify_role(db, "admin", "sync_failed", f"IFS synchronisation failed: {run.error[:120]}", None)
    return run


def _count(c: dict, new: bool, changed: bool) -> None:
    c["created" if new else ("updated" if changed else "unchanged")] += 1


def status(db: Session) -> dict:
    last = db.query(models.SyncRun).order_by(models.SyncRun.id.desc()).first()
    adapter = "http" if settings.ifs_adapter == "http" else "mock"
    label = "Mock (fictional test data, not connected to IFS)" if adapter == "mock" else ("IFS HTTP adapter" if settings.ifs_contract_confirmed else "IFS HTTP adapter - API contract NOT confirmed, will not run")
    return {"adapter": adapter, "label": label, "base_url_set": bool(settings.ifs_base_url), "token_set": bool(settings.ifs_token), "contract_confirmed": settings.ifs_contract_confirmed,
            "write_enabled": settings.ifs_write_enabled, "direction": "from_ifs", "schedule": get_setting(db, "ifs_schedule", {"enabled": False, "interval_hours": 24}),
            "last_run": {"id": last.id, "status": last.status, "mode": last.mode, "finished_at": last.finished_at, "counts": last.counts, "error": last.error} if last else None}


def scheduled(db: Session) -> dict:
    """Called by the background scan: run an incremental sync when it is enabled and due."""
    sch = get_setting(db, "ifs_schedule", {"enabled": False, "interval_hours": 24})
    if not sch.get("enabled"):
        return {}
    last = db.query(models.SyncRun).filter_by(trigger="scheduled").order_by(models.SyncRun.id.desc()).first()
    if last and last.started_at and (models.utcnow() - last.started_at).total_seconds() < int(sch.get("interval_hours", 24)) * 3600:
        return {}
    run = run_sync(db, "incremental", "scheduled", "scheduler")
    return {"ifs_sync": run.status}

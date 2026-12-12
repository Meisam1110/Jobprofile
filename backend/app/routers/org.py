"""Organization integration: org units & chart, employees, positions/vacancies,
succession planning, talent matching, skill gaps and employee self-service."""
from __future__ import annotations

import csv
import io
import re

import openpyxl
from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from .. import models
from ..config import settings
from ..database import get_db
from ..security import CurrentUser, get_current_user, require_role, write_allowed
from ..services import access, periodic, talent
from ..services import notifications as notif
from ..services.importer import clean, norm_header, parse_date
from ..services.versioning import audit

router = APIRouter(prefix="/api", tags=["organization"], dependencies=[Depends(get_current_user)])


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# --------------------------------------------------------------- org units
@router.get("/org/tree")
def org_tree(at: str = "", db: Session = Depends(get_db)):
    """Org chart: nested units with profile / headcount / position / vacancy counts. ``at`` (a date) shows the structure as it was / will be then."""
    when = _parse_dt(at, "at") if at else models.utcnow()
    JP, E, P = models.JobProfile, models.Employee, models.Position
    profiles = {}
    for col in (JP.division_id, JP.department_id):
        for uid, n in db.query(col, func.count()).filter(col.isnot(None), JP.is_active.is_(True)).group_by(col).all():
            profiles[uid] = profiles.get(uid, 0) + n
    employees = dict(db.query(E.org_unit_id, func.count()).filter(E.org_unit_id.isnot(None), E.status == "active").group_by(E.org_unit_id).all())
    positions = dict(db.query(P.org_unit_id, func.count()).filter(P.org_unit_id.isnot(None)).group_by(P.org_unit_id).all())
    vacancies = dict(db.query(P.org_unit_id, func.count()).filter(P.org_unit_id.isnot(None), P.is_vacant.is_(True)).group_by(P.org_unit_id).all())
    units = [u for u in db.query(models.OrgUnit).order_by(models.OrgUnit.name).all()
             if (u.valid_from is None or u.valid_from <= when) and (u.valid_to is None or u.valid_to >= when)]
    nodes = {u.id: {"id": u.id, "name": u.name, "code": u.code, "unit_type": u.unit_type, "parent_id": u.parent_id, "valid_from": u.valid_from, "valid_to": u.valid_to,
                    "profiles": profiles.get(u.id, 0), "employees": employees.get(u.id, 0), "positions": positions.get(u.id, 0),
                    "vacancies": vacancies.get(u.id, 0), "children": []} for u in units}
    roots = []
    for node in nodes.values():
        parent = nodes.get(node["parent_id"])
        (parent["children"] if parent else roots).append(node)
    return roots


def _deactivate_check(db: Session, unit: models.OrgUnit) -> None:
    """A unit can only be closed when nobody and nothing still belongs to it (move them first)."""
    people = db.query(models.Employee).filter_by(org_unit_id=unit.id, status="active").count()
    positions = db.query(models.Position).filter(models.Position.org_unit_id == unit.id, models.Position.status != "frozen").count()
    children = db.query(models.OrgUnit).filter(models.OrgUnit.parent_id == unit.id, (models.OrgUnit.valid_to.is_(None)) | (models.OrgUnit.valid_to > models.utcnow())).count()
    if people or positions or children:
        raise HTTPException(409, f"The unit still has {people} employee(s), {positions} position(s) and {children} active sub-unit(s): move them first")


@router.post("/org/units", status_code=201)
def create_unit(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    name = str(payload.get("name", "")).strip()
    unit_type = payload.get("unit_type", "department")
    if not name:
        raise HTTPException(422, "Name is required")
    if unit_type not in ("division", "department", "team"):
        raise HTTPException(422, "unit_type must be division, department or team")
    if db.query(models.OrgUnit).filter_by(name=name, unit_type=unit_type).first():
        raise HTTPException(409, f"A {unit_type} named '{name}' already exists")
    unit = models.OrgUnit(name=name, unit_type=unit_type, code=str(payload.get("code", "")), parent_id=payload.get("parent_id"))
    db.add(unit)
    audit(db, user.username, "create_org_unit", "org_unit", name)
    db.commit()
    return {"id": unit.id, "name": unit.name}


@router.put("/org/units/{unit_id}")
def update_unit(unit_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    unit = db.get(models.OrgUnit, unit_id)
    if not unit:
        raise HTTPException(404, "Org unit not found")
    if "name" in payload and str(payload["name"]).strip():
        clash = db.query(models.OrgUnit).filter(models.OrgUnit.name == str(payload["name"]).strip(), models.OrgUnit.unit_type == unit.unit_type, models.OrgUnit.id != unit_id).first()
        if clash:
            raise HTTPException(409, "Another unit of this type already has that name")
        unit.name = str(payload["name"]).strip()
    if "code" in payload:
        unit.code = str(payload["code"])
    if "parent_id" in payload:
        parent_id = payload["parent_id"]
        cursor = parent_id
        while cursor:  # refuse cycles
            if cursor == unit_id:
                raise HTTPException(422, "A unit cannot be placed under itself")
            cursor = getattr(db.get(models.OrgUnit, cursor), "parent_id", None)
        unit.parent_id = parent_id
    if "valid_from" in payload:
        unit.valid_from = _parse_dt(payload["valid_from"], "valid_from")
    if "valid_to" in payload:
        end = _parse_dt(payload["valid_to"], "valid_to")
        if end is not None and end <= models.utcnow():
            _deactivate_check(db, unit)  # closing a unit with people in it is refused
        unit.valid_to = end
    if unit.valid_from and unit.valid_to and unit.valid_to < unit.valid_from:
        raise HTTPException(422, "valid_to is before valid_from")
    audit(db, user.username, "update_org_unit", "org_unit", unit_id)
    db.commit()
    return {"ok": True}


@router.delete("/org/units/{unit_id}", status_code=204)
def delete_unit(unit_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    unit = db.get(models.OrgUnit, unit_id)
    if not unit:
        raise HTTPException(404, "Org unit not found")
    used = (db.query(models.JobProfile.id).filter(or_(models.JobProfile.division_id == unit_id, models.JobProfile.department_id == unit_id)).first()
            or db.query(models.Employee.id).filter_by(org_unit_id=unit_id).first()
            or db.query(models.Position.id).filter_by(org_unit_id=unit_id).first()
            or db.query(models.OrgUnit.id).filter_by(parent_id=unit_id).first())
    if used:
        raise HTTPException(409, "This unit is still used by profiles, people, positions or sub-units")
    db.delete(unit)
    audit(db, user.username, "delete_org_unit", "org_unit", unit_id)
    db.commit()


# ---------------------------------------------------------- table imports
def _read_table(filename: str, content: bytes) -> list[tuple]:
    if filename.lower().endswith((".xlsx", ".xlsm")):
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        return [tuple(r) for r in wb[wb.sheetnames[0]].iter_rows(values_only=True)]
    text = content.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return [tuple(r) for r in csv.reader(io.StringIO(text), dialect)]


def _records(rows: list[tuple], aliases: dict[str, list[str]], required: str) -> list[dict]:
    lookup = {a: k for k, v in aliases.items() for a in v}
    for idx, row in enumerate(rows[:30]):
        mapping = {}
        for col, value in enumerate(row):
            key = lookup.get(norm_header(value))
            if key and key not in mapping.values():
                mapping[col] = key
        if required in mapping.values() and len(mapping) >= 2:
            out = []
            for r in rows[idx + 1:]:
                rec = {key: r[col] if col < len(r) else None for col, key in mapping.items()}
                if any(clean(v) for v in rec.values()):
                    out.append(rec)
            return out
    raise HTTPException(422, f"Could not find a header row with a '{required}' column")


async def _upload(file: UploadFile) -> bytes:
    content = await file.read()
    if len(content) > settings.max_upload_mb * 1_048_576:
        raise HTTPException(413, f"File is larger than {settings.max_upload_mb} MB")
    return content


def _parse_skills(raw) -> list[dict]:
    skills = []
    for part in re.split(r"[;,\n]+", clean(raw)):
        part = part.strip()
        if not part:
            continue
        name, _, level = part.rpartition(":")
        if not name:
            name, level = part, "3"
        try:
            lvl = max(1, min(5, int(float(level))))
        except ValueError:
            name, lvl = part, 3
        skills.append({"name": name.strip(), "level": lvl})
    return skills


def _find_profile(db: Session, ref: str) -> models.JobProfile | None:
    ref = clean(ref)
    if not ref:
        return None
    return (db.query(models.JobProfile).filter(models.JobProfile.job_code == ref).first()
            or db.query(models.JobProfile).filter(func.lower(models.JobProfile.job_title) == ref.lower(), models.JobProfile.is_active.is_(True)).first())


def _org_unit(db: Session, name: str) -> models.OrgUnit | None:
    name = clean(name)
    if not name:
        return None
    unit = db.query(models.OrgUnit).filter(func.lower(models.OrgUnit.name) == name.lower()).first()
    if unit is None:
        unit = models.OrgUnit(name=name[:250], unit_type="department")
        db.add(unit)
        db.flush()
    return unit


# --------------------------------------------------------------- employees
EMPLOYEE_ALIASES = {
    "employee_no": ["employee no", "employee number", "employee id", "personnel number", "staff id", "id"],
    "full_name": ["full name", "name", "employee name"],
    "email": ["email", "e-mail", "email address"],
    "job_title": ["job title", "title", "position"],
    "org_unit": ["department", "org unit", "unit", "division"],
    "manager": ["manager", "manager employee no", "reports to", "manager id"],
    "profile": ["job code", "profile code", "profile", "profile title", "job profile"],
    "skills": ["skills"],
    "hire_date": ["hire date", "start date"],
    "status": ["status"],
}


def employee_out(e: models.Employee) -> dict:
    return {"id": e.id, "employee_no": e.employee_no, "full_name": e.full_name, "email": e.email, "job_title": e.job_title,
            "status": e.status, "hire_date": e.hire_date, "org_unit_id": e.org_unit_id, "org_unit": e.org_unit.name if e.org_unit else "",
            "profile_id": e.profile_id, "profile_title": e.profile.job_title if e.profile else "",
            "aspiration_profile_id": e.aspiration_profile_id, "manager_id": e.manager_id, "manager": e.manager.full_name if e.manager else "",
            "skills": e.skills or []}


@router.get("/employees")
def list_employees(q: str = "", org_unit_id: int | None = None, profile_id: int | None = None, status: str = "active",
                   page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
                   db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("manager"))):
    query = db.query(models.Employee).options(joinedload(models.Employee.org_unit), joinedload(models.Employee.profile), joinedload(models.Employee.manager))
    allowed = access.scope_employee_ids(db, user)  # managers: their reporting tree; HR business partners: their units; HR+: everyone
    if allowed is not None:
        query = query.filter(models.Employee.id.in_(allowed or [-1]))
    if q:
        like = _like(q)
        query = query.filter(or_(models.Employee.full_name.ilike(like, escape="\\"), models.Employee.employee_no.ilike(like, escape="\\"), models.Employee.job_title.ilike(like, escape="\\")))
    if org_unit_id:
        query = query.filter(models.Employee.org_unit_id == org_unit_id)
    if profile_id:
        query = query.filter(models.Employee.profile_id == profile_id)
    if status:
        query = query.filter(models.Employee.status == status)
    total = query.count()
    rows = query.order_by(models.Employee.full_name).offset((page - 1) * page_size).limit(page_size).all()
    return {"total": total, "page": page, "page_size": page_size, "items": [employee_out(e) for e in rows]}


def access_review_hook(db: Session, emp: models.Employee, what: str, actor: str) -> None:
    """A move / new manager changes what the person's role scope covers: record it and ask an administrator to review their access."""
    audit(db, actor, "employee_move", "employee", emp.employee_no, {"change": what})
    for u in db.query(models.User).filter_by(employee_id=emp.id).all():
        scoped = db.query(models.UserScope).filter_by(user_id=u.id).first() or db.query(models.UserRole).filter_by(user_id=u.id).first() or u.role != "employee"
        if scoped:
            notif.notify_role(db, "admin", "access_review", f"Review the access of {u.username}: {emp.full_name} changed ({what})", None)


def _apply_employee(db: Session, emp: models.Employee, p: dict) -> None:
    for field in ("full_name", "email", "job_title", "status"):
        if field in p and p[field] is not None:
            setattr(emp, field, str(p[field]))
    if "org_unit_id" in p:
        emp.org_unit_id = p["org_unit_id"] or None
    if "profile_id" in p:
        emp.profile_id = p["profile_id"] or None
    if "aspiration_profile_id" in p:
        emp.aspiration_profile_id = p["aspiration_profile_id"] or None
    if "manager_id" in p:
        if p["manager_id"] and emp.id and p["manager_id"] == emp.id:
            raise HTTPException(422, "An employee cannot be their own manager")
        emp.manager_id = p["manager_id"] or None
    if "skills" in p:
        emp.skills = _parse_skills(p["skills"]) if isinstance(p["skills"], str) else [
            {"name": str(s["name"]).strip(), "level": max(1, min(5, int(s.get("level", 3))))} for s in p["skills"] if str(s.get("name", "")).strip()]
    if p.get("hire_date"):
        emp.hire_date = parse_date(p["hire_date"])


@router.post("/employees", status_code=201)
def create_employee(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    number = str(payload.get("employee_no", "")).strip()
    if not number or not str(payload.get("full_name", "")).strip():
        raise HTTPException(422, "Employee number and full name are required")
    if db.query(models.Employee).filter_by(employee_no=number).first():
        raise HTTPException(409, f"Employee number '{number}' already exists")
    emp = models.Employee(employee_no=number, full_name="")
    db.add(emp)
    _apply_employee(db, emp, payload)
    audit(db, user.username, "create_employee", "employee", number)
    db.commit()
    return employee_out(emp)


@router.get("/employees/{employee_id}")
def get_employee(employee_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("manager"))):
    emp = db.get(models.Employee, employee_id)
    allowed = access.scope_employee_ids(db, user)
    if not emp or (allowed is not None and emp.id not in allowed):
        raise HTTPException(404, "Employee not found")
    out = employee_out(emp)
    out["gap_current"] = talent.gap_analysis(emp, emp.profile) if emp.profile else None
    out["gap_aspiration"] = talent.gap_analysis(emp, emp.aspiration_profile) if emp.aspiration_profile else None
    return out


@router.put("/employees/{employee_id}")
def update_employee(employee_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    emp = db.get(models.Employee, employee_id)
    if not emp:
        raise HTTPException(404, "Employee not found")
    before = (emp.org_unit_id, emp.manager_id, emp.status)
    _apply_employee(db, emp, payload)
    if before != (emp.org_unit_id, emp.manager_id, emp.status):
        what = ", ".join(n for n, a, b in (("org unit", before[0], emp.org_unit_id), ("manager", before[1], emp.manager_id), ("status", before[2], emp.status)) if a != b)
        access_review_hook(db, emp, what, user.username)
    audit(db, user.username, "update_employee", "employee", employee_id)
    db.commit()
    return employee_out(emp)


@router.delete("/employees/{employee_id}", status_code=204)
def deactivate_employee(employee_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    emp = db.get(models.Employee, employee_id)
    if not emp:
        raise HTTPException(404, "Employee not found")
    emp.status = "inactive"
    audit(db, user.username, "deactivate_employee", "employee", employee_id)
    db.commit()


@router.get("/employees/{employee_id}/gap")
def employee_gap(employee_id: int, profile_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("manager"))):
    emp, profile = db.get(models.Employee, employee_id), db.get(models.JobProfile, profile_id)
    allowed = access.scope_employee_ids(db, user)
    if not emp or not profile or (allowed is not None and emp.id not in allowed):
        raise HTTPException(404, "Employee or profile not found")
    if not access.can_view_working(db, user, profile) and access.can_view_published(db, user, profile_id) is None:
        raise HTTPException(404, "Employee or profile not found")
    return talent.gap_analysis(emp, profile)


@router.post("/employees/import")
async def import_employees(file: UploadFile = File(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """CSV / Excel: employee no, name, email, job title, department, manager (employee no), job code or title, skills ('Python:4; SQL:3')."""
    write_allowed(user)
    records = _records(_read_table(file.filename or "", await _upload(file)), EMPLOYEE_ALIASES, "employee_no")
    created = updated = 0
    errors: list[dict] = []
    by_no = {e.employee_no: e for e in db.query(models.Employee).all()}
    pending_managers: list[tuple[models.Employee, str]] = []
    for i, rec in enumerate(records, start=2):
        number, name = clean(rec.get("employee_no")), clean(rec.get("full_name"))
        if not number or not name:
            errors.append({"row": i, "error": "Employee number and name are required"})
            continue
        emp = by_no.get(number)
        is_new = emp is None
        if is_new:
            emp = models.Employee(employee_no=number, full_name=name)
            db.add(emp)
            by_no[number] = emp
        emp.full_name = name
        emp.email = clean(rec.get("email")) or emp.email
        emp.job_title = clean(rec.get("job_title")) or emp.job_title
        emp.status = clean(rec.get("status")).lower() or emp.status or "active"
        unit = _org_unit(db, clean(rec.get("org_unit")))
        if unit:
            emp.org_unit_id = unit.id
        profile = _find_profile(db, clean(rec.get("profile"))) or _find_profile(db, emp.job_title)
        if profile:
            emp.profile_id = profile.id
        if rec.get("skills"):
            emp.skills = _parse_skills(rec.get("skills"))
        if rec.get("hire_date"):
            emp.hire_date = parse_date(rec.get("hire_date"))
        if clean(rec.get("manager")):
            pending_managers.append((emp, clean(rec.get("manager"))))
        created += is_new
        updated += not is_new
    db.flush()
    for emp, mgr_no in pending_managers:
        manager = by_no.get(mgr_no)
        if manager and manager is not emp:
            emp.manager_id = manager.id
    audit(db, user.username, "import_employees", "employee", "", {"created": created, "updated": updated})
    db.commit()
    return {"created": created, "updated": updated, "errors": errors[:50]}


# --------------------------------------------------------------- positions
POSITION_ALIASES = {
    "position_code": ["position code", "position id", "position", "code"],
    "title": ["title", "position title", "job title"],
    "profile": ["job code", "profile code", "profile", "profile title", "job profile"],
    "org_unit": ["department", "org unit", "unit"],
    "incumbent": ["employee no", "incumbent", "employee number", "employee id"],
    "vacant": ["vacant", "is vacant", "vacancy"],
    "status": ["status"],
}


def position_out(p: models.Position) -> dict:
    return {"id": p.id, "position_code": p.position_code, "title": p.title, "profile_id": p.profile_id,
            "profile_title": p.profile.job_title if p.profile else "", "org_unit_id": p.org_unit_id,
            "org_unit": p.org_unit.name if p.org_unit else "", "incumbent_id": p.incumbent_id,
            "incumbent": p.incumbent.full_name if p.incumbent else "", "is_vacant": p.is_vacant, "status": p.status}


@router.get("/positions")
def list_positions(q: str = "", vacant: bool | None = None, no_profile: bool = False, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
                   db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("manager"))):
    query = db.query(models.Position).options(joinedload(models.Position.profile), joinedload(models.Position.org_unit), joinedload(models.Position.incumbent))
    if not access.is_privileged(user):
        emp_ids = access.scope_employee_ids(db, user) or []
        pos_ids = {a.position_id for a in access.valid_assignments(db, emp_ids)} | {r[0] for r in db.query(models.Position.id).filter(models.Position.incumbent_id.in_(emp_ids or [-1])).all()}
        units = access.covered_units(db, user)
        cond = models.Position.id.in_(pos_ids or {-1})
        query = query.filter(or_(cond, models.Position.org_unit_id.in_(units)) if units else cond)
    if q:
        like = _like(q)
        query = query.filter(or_(models.Position.position_code.ilike(like, escape="\\"), models.Position.title.ilike(like, escape="\\")))
    if vacant is not None:
        query = query.filter(models.Position.is_vacant.is_(vacant))
    if no_profile:
        query = query.filter(models.Position.profile_id.is_(None))
    total = query.count()
    rows = query.order_by(models.Position.position_code).offset((page - 1) * page_size).limit(page_size).all()
    return {"total": total, "page": page, "page_size": page_size, "items": [position_out(p) for p in rows]}


def _apply_position(pos: models.Position, p: dict) -> None:
    for field in ("title", "status"):
        if field in p and p[field] is not None:
            setattr(pos, field, str(p[field]))
    for field in ("profile_id", "org_unit_id", "incumbent_id"):
        if field in p:
            setattr(pos, field, p[field] or None)
    if "is_vacant" in p:
        pos.is_vacant = bool(p["is_vacant"])
    if pos.incumbent_id:
        pos.is_vacant = False


@router.post("/positions", status_code=201)
def create_position(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    code = str(payload.get("position_code", "")).strip()
    if not code:
        raise HTTPException(422, "Position code is required")
    if db.query(models.Position).filter_by(position_code=code).first():
        raise HTTPException(409, f"Position '{code}' already exists")
    pos = models.Position(position_code=code)
    db.add(pos)
    _apply_position(pos, payload)
    audit(db, user.username, "create_position", "position", code)
    db.commit()
    return position_out(pos)


@router.put("/positions/{position_id}")
def update_position(position_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    pos = db.get(models.Position, position_id)
    if not pos:
        raise HTTPException(404, "Position not found")
    _apply_position(pos, payload)
    audit(db, user.username, "update_position", "position", position_id)
    db.commit()
    return position_out(pos)


@router.delete("/positions/{position_id}", status_code=204)
def delete_position(position_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    pos = db.get(models.Position, position_id)
    if pos:
        db.delete(pos)
        audit(db, user.username, "delete_position", "position", position_id)
        db.commit()


@router.post("/positions/import")
async def import_positions(file: UploadFile = File(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    records = _records(_read_table(file.filename or "", await _upload(file)), POSITION_ALIASES, "position_code")
    created = updated = 0
    errors: list[dict] = []
    for i, rec in enumerate(records, start=2):
        code = clean(rec.get("position_code"))
        if not code:
            errors.append({"row": i, "error": "Position code is required"})
            continue
        pos = db.query(models.Position).filter_by(position_code=code).first()
        is_new = pos is None
        if is_new:
            pos = models.Position(position_code=code)
            db.add(pos)
        pos.title = clean(rec.get("title")) or pos.title
        profile = _find_profile(db, clean(rec.get("profile"))) or _find_profile(db, pos.title)
        if profile:
            pos.profile_id = profile.id
        unit = _org_unit(db, clean(rec.get("org_unit")))
        if unit:
            pos.org_unit_id = unit.id
        emp = db.query(models.Employee).filter_by(employee_no=clean(rec.get("incumbent"))).first() if clean(rec.get("incumbent")) else None
        if emp:
            db.flush()
            ensure_assignment(db, emp, pos, user.username)
            pos.incumbent_id, pos.is_vacant = emp.id, False
        elif clean(rec.get("vacant")):
            pos.is_vacant = clean(rec.get("vacant")).lower() in ("1", "true", "yes", "y", "vacant")
        created += is_new
        updated += not is_new
    audit(db, user.username, "import_positions", "position", "", {"created": created, "updated": updated})
    db.commit()
    return {"created": created, "updated": updated, "errors": errors[:50]}


# ------------------------------------------------------- succession & talent
@router.get("/profiles/{profile_id}/succession")
def get_succession(profile_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hrbp"))):
    profile = db.get(models.JobProfile, profile_id)
    if not profile:
        raise HTTPException(404, "Job profile not found")
    entries = db.query(models.SuccessionEntry).options(joinedload(models.SuccessionEntry.employee)).filter_by(profile_id=profile_id).all()
    chosen = {e.employee_id for e in entries}
    suggested = [m for m in talent.match_employees(db, profile, top=15, exclude_incumbents=True) if m["employee_id"] not in chosen][:8]
    incumbents = db.query(models.Employee).filter_by(profile_id=profile_id, status="active").all()
    return {
        "incumbents": [{"id": e.id, "full_name": e.full_name, "employee_no": e.employee_no} for e in incumbents],
        "entries": [{"id": s.id, "employee_id": s.employee_id, "full_name": s.employee.full_name, "employee_no": s.employee.employee_no,
                     "readiness": s.readiness, "notes": s.notes, "coverage": talent.gap_analysis(s.employee, profile)["coverage"]} for s in entries],
        "suggested": suggested,
    }


@router.post("/profiles/{profile_id}/succession", status_code=201)
def add_successor(profile_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    if not db.get(models.JobProfile, profile_id) or not db.get(models.Employee, payload.get("employee_id")):
        raise HTTPException(404, "Profile or employee not found")
    if payload.get("readiness", "1-2 years") not in ("Ready now", "1-2 years", "3+ years"):
        raise HTTPException(422, "readiness must be 'Ready now', '1-2 years' or '3+ years'")
    if db.query(models.SuccessionEntry).filter_by(profile_id=profile_id, employee_id=payload["employee_id"]).first():
        raise HTTPException(409, "That employee is already a successor for this role")
    db.add(models.SuccessionEntry(profile_id=profile_id, employee_id=payload["employee_id"], readiness=payload.get("readiness", "1-2 years"),
                                  notes=str(payload.get("notes", "")), added_by=user.username))
    audit(db, user.username, "add_successor", "profile", profile_id, {"employee": payload["employee_id"]})
    db.commit()
    return {"ok": True}


@router.delete("/succession/{entry_id}", status_code=204)
def remove_successor(entry_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    row = db.get(models.SuccessionEntry, entry_id)
    if row:
        db.delete(row)
        audit(db, user.username, "remove_successor", "profile", row.profile_id)
        db.commit()


@router.get("/profiles/{profile_id}/matches")
def profile_matches(profile_id: int, top: int = Query(20, le=100), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hrbp"))):
    """Which employees match this profile best ('What employees match this profile?')."""
    profile = db.get(models.JobProfile, profile_id)
    if not profile:
        raise HTTPException(404, "Job profile not found")
    return talent.match_employees(db, profile, top=top)


# ------------------------------------------------------------ self-service
def _linked_employee(db: Session, user: CurrentUser) -> models.Employee | None:
    return db.get(models.Employee, user.employee_id) if user.employee_id else None


def _brief(p: models.JobProfile | None) -> dict | None:
    return {"id": p.id, "job_title": p.job_title, "grade": p.grade.code if p.grade else ""} if p else None


@router.get("/me/career")
def my_career(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """Employee self-service: my role, skill gaps and next steps."""
    emp = _linked_employee(db, user)
    if not emp:
        return {"linked": False}
    next_roles = []
    if emp.profile:
        for edge in db.query(models.CareerPath).filter_by(from_profile_id=emp.profile.id).all():
            gap = talent.gap_analysis(emp, edge.to_profile)
            next_roles.append({**_brief(edge.to_profile), "path_type": edge.path_type, "readiness_level": edge.readiness_level,
                               "promotion_criteria": edge.promotion_criteria, "coverage": gap["coverage"], "gap_count": len(gap["gaps"])})
    return {
        "linked": True, "employee": {"id": emp.id, "full_name": emp.full_name, "job_title": emp.job_title, "skills": emp.skills or []},
        "current_profile": _brief(emp.profile), "aspiration": _brief(emp.aspiration_profile),
        "gap_current": talent.gap_analysis(emp, emp.profile) if emp.profile else None,
        "gap_aspiration": talent.gap_analysis(emp, emp.aspiration_profile) if emp.aspiration_profile else None,
        "next_roles": next_roles,
    }


@router.get("/me/gap")
def my_gap(profile_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """Compare myself with any target role."""
    emp = _linked_employee(db, user)
    profile = db.get(models.JobProfile, profile_id)
    if not emp:
        raise HTTPException(409, "Your account is not linked to an employee record - ask HR")
    if not profile:
        raise HTTPException(404, "Job profile not found")
    return talent.gap_analysis(emp, profile)


@router.put("/me/aspiration")
def set_aspiration(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    write_allowed(user)
    emp = _linked_employee(db, user)
    if not emp:
        raise HTTPException(409, "Your account is not linked to an employee record - ask HR")
    pid = payload.get("profile_id")
    if pid and not db.get(models.JobProfile, pid):
        raise HTTPException(404, "Job profile not found")
    emp.aspiration_profile_id = pid or None
    db.commit()
    return {"ok": True}


@router.put("/me/skills")
def set_my_skills(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    write_allowed(user)
    emp = _linked_employee(db, user)
    if not emp:
        raise HTTPException(409, "Your account is not linked to an employee record - ask HR")
    emp.skills = [{"name": str(s["name"]).strip(), "level": max(1, min(5, int(s.get("level", 3))))}
                  for s in payload.get("skills", []) if str(s.get("name", "")).strip()]
    db.commit()
    return {"skills": emp.skills}


# ------------------------------------------------------------- assignments
def assignment_out(a: models.Assignment) -> dict:
    return {"id": a.id, "employee_id": a.employee_id, "employee": a.employee.full_name if a.employee else "", "employee_no": a.employee.employee_no if a.employee else "",
            "position_id": a.position_id, "position_code": a.position.position_code if a.position else "", "position_title": a.position.title if a.position else "",
            "profile_id": a.position.profile_id if a.position else None, "start_date": a.start_date, "end_date": a.end_date, "is_primary": a.is_primary,
            "is_current": _is_current(a)}


def _is_current(a: models.Assignment) -> bool:
    now = models.utcnow()
    return a.start_date <= now and (a.end_date is None or a.end_date >= now)


def sync_employee(db: Session, employee_id: int) -> None:
    """The employee's job link follows their primary valid assignment (cleared when they hold nothing)."""
    emp = db.get(models.Employee, employee_id)
    if emp is None:
        return
    current = [a for a in access.valid_assignments(db, [employee_id])]
    current.sort(key=lambda a: (not a.is_primary, a.start_date))
    emp.profile_id = next((a.position.profile_id for a in current if a.position and a.position.profile_id), None)


def sync_position(db: Session, position_id: int) -> None:
    """Keep the position's incumbent / vacancy flag and the employee's job link in step with the valid assignments."""
    pos = db.get(models.Position, position_id)
    if pos is None:
        return
    current = [a for a in access.valid_assignments(db, [r[0] for r in db.query(models.Assignment.employee_id).filter_by(position_id=position_id).all()]) if a.position_id == position_id]
    current.sort(key=lambda a: (not a.is_primary, a.start_date))
    pos.incumbent_id = current[0].employee_id if current else None
    pos.is_vacant = not current
    for emp_id in {r[0] for r in db.query(models.Assignment.employee_id).filter_by(position_id=position_id).all()}:
        sync_employee(db, emp_id)


def ensure_assignment(db: Session, emp: models.Employee, pos: models.Position, actor: str = "import") -> None:
    """Create a current assignment for an employee imported as the holder of a position (idempotent)."""
    if any(a.position_id == pos.id for a in access.valid_assignments(db, [emp.id])):
        return
    db.add(models.Assignment(employee_id=emp.id, position_id=pos.id, start_date=emp.hire_date or models.utcnow(), is_primary=True, created_by=actor))


def _parse_dt(value, field: str):
    if value in (None, ""):
        return None
    try:
        return parse_date(value) or (_ for _ in ()).throw(ValueError())
    except Exception:
        raise HTTPException(422, f"{field} is not a valid date")


@router.get("/assignments")
def list_assignments(employee_id: int | None = None, position_id: int | None = None, current_only: bool = False, db: Session = Depends(get_db),
                     user: CurrentUser = Depends(require_role("manager"))):
    query = db.query(models.Assignment).options(joinedload(models.Assignment.employee), joinedload(models.Assignment.position))
    allowed = access.scope_employee_ids(db, user)
    if allowed is not None:
        query = query.filter(models.Assignment.employee_id.in_(allowed or [-1]))
    if employee_id:
        query = query.filter(models.Assignment.employee_id == employee_id)
    if position_id:
        query = query.filter(models.Assignment.position_id == position_id)
    rows = query.order_by(models.Assignment.start_date.desc()).limit(500).all()
    out = []
    for a in rows:
        d = assignment_out(a)
        d["is_current"] = _is_current(a)
        if current_only and not d["is_current"]:
            continue
        out.append(d)
    return out


@router.post("/assignments", status_code=201)
def create_assignment(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    emp, pos = db.get(models.Employee, payload.get("employee_id")), db.get(models.Position, payload.get("position_id"))
    if not emp or not pos:
        raise HTTPException(404, "Employee or position not found")
    start = _parse_dt(payload.get("start_date"), "start_date") or models.utcnow()
    end = _parse_dt(payload.get("end_date"), "end_date")
    if end is not None and end < start:
        raise HTTPException(422, "The end date is before the start date")
    primary = bool(payload.get("is_primary", True))
    for other in db.query(models.Assignment).filter_by(employee_id=emp.id).all():
        overlaps = other.start_date <= (end or other.start_date.replace(year=9999)) and (other.end_date is None or other.end_date >= start)
        if overlaps and other.position_id == pos.id:
            raise HTTPException(409, "This employee already holds this position in that period")
        if overlaps and primary and other.is_primary:
            raise HTTPException(409, "The employee already has a primary assignment in that period; end it first or make this one secondary")
    a = models.Assignment(employee_id=emp.id, position_id=pos.id, start_date=start, end_date=end, is_primary=primary, created_by=user.username)
    db.add(a)
    db.flush()
    sync_position(db, pos.id)
    audit(db, user.username, "create_assignment", "assignment", a.id, {"employee": emp.employee_no, "position": pos.position_code})
    db.commit()
    return assignment_out(a) | {"is_current": _is_current(a)}


@router.put("/assignments/{assignment_id}")
def update_assignment(assignment_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    a = db.get(models.Assignment, assignment_id)
    if not a:
        raise HTTPException(404, "Assignment not found")
    if "start_date" in payload:
        a.start_date = _parse_dt(payload["start_date"], "start_date") or a.start_date
    if "end_date" in payload:
        a.end_date = _parse_dt(payload["end_date"], "end_date")
    if "is_primary" in payload:
        a.is_primary = bool(payload["is_primary"])
    if a.end_date is not None and a.end_date < a.start_date:
        raise HTTPException(422, "The end date is before the start date")
    db.flush()
    sync_position(db, a.position_id)
    audit(db, user.username, "update_assignment", "assignment", a.id, {k: str(v) for k, v in payload.items()})
    db.commit()
    return assignment_out(a) | {"is_current": _is_current(a)}


@router.delete("/assignments/{assignment_id}", status_code=204)
def delete_assignment(assignment_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    a = db.get(models.Assignment, assignment_id)
    if a:
        pid = a.position_id
        db.delete(a)
        db.flush()
        sync_position(db, pid)
        audit(db, user.username, "delete_assignment", "assignment", assignment_id)
        db.commit()


# ---------------------------------------------------------- "my profile"
@router.get("/me/profile")
def my_profile(db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """The published profile(s) of the signed-in person's valid assignment(s): the current published version only, read-only."""
    from .profiles import published_view

    if not user.employee_id:
        return {"linked": False, "items": []}
    items = []
    seen: set[int] = set()
    for a in access.valid_assignments(db, [user.employee_id]):
        pos = a.position
        profile = db.get(models.JobProfile, pos.profile_id) if pos and pos.profile_id else None
        snap = access.current_published_version(db, profile.id) if profile else None
        if profile:
            seen.add(profile.id)
        items.append({"assignment_id": a.id, "is_primary": a.is_primary, "start_date": a.start_date, "end_date": a.end_date,
                      "position": {"code": pos.position_code, "title": pos.title}, "profile": published_view(db, profile, snap, user.role) if (profile and snap) else None,
                      "note": "" if snap else ("no_profile" if not profile else "not_published")})
    emp = db.get(models.Employee, user.employee_id)
    if emp and emp.profile_id and emp.profile_id not in seen:  # legacy link without an assignment record
        profile = db.get(models.JobProfile, emp.profile_id)
        snap = access.current_published_version(db, emp.profile_id)
        if profile and snap:
            items.append({"assignment_id": None, "is_primary": True, "start_date": emp.hire_date, "end_date": None, "position": {"code": "", "title": emp.job_title},
                          "profile": published_view(db, profile, snap, user.role), "note": "legacy_link"})
    ack_on = periodic.settings_of(db)["ack_enabled"]
    for it in items:
        pv = it["profile"]
        if pv:
            it["ack"] = {"required": ack_on, "done": bool(db.query(models.ProfileAck.id).filter_by(profile_id=pv["id"], version_no=pv["version_no"], username=user.username).first())}
    return {"linked": True, "items": items}

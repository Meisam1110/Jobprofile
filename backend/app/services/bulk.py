"""Three-file bulk import: FA.csv (Persian job descriptions), EN.csv (English) and Job ID.csv (employee -> job).

The real column layouts are not known, so every file is analysed, columns are suggested by name and the user can correct the mapping.
Nothing is written until the preview has been confirmed; applying creates DRAFT profiles (or drafts of changes), never published ones.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
import secrets

from fastapi import HTTPException
from sqlalchemy.orm import Session

from .. import models, schemas
from ..routers.org import _read_table
from . import fa, translations
from .importer import clean
from .profilesvc import apply_children, apply_scalars, resolve_taxonomy, serialize_profile
from .versioning import audit, snapshot

TARGETS = {
    "fa": ["job_code", "title", "mission", "context", "responsibilities", "education", "experience", "grade", "division", "department", "job_family", "reports_to", "owner"],
    "en": ["job_code", "title", "mission", "context", "education", "experience"],
    "jobid": ["employee_no", "job_code", "position_code", "start_date"],
}
REQUIRED = {"fa": ["job_code", "title"], "en": ["job_code"], "jobid": ["employee_no", "job_code"]}
ALIASES = {
    "job_code": ["job code", "job id", "jobid", "code", "کد شغل", "شناسه شغل", "کد", "شناسه"],
    "title": ["title", "job title", "position title", "name", "عنوان", "عنوان شغل", "نام شغل"],
    "mission": ["mission", "purpose", "job purpose", "summary", "هدف", "هدف شغل", "ماموریت", "مأموریت"],
    "context": ["context", "زمینه", "زمینه شغل", "شرح"],
    "responsibilities": ["responsibilities", "roles & responsibilities", "r&r", "duties", "وظایف", "وظایف و مسئولیت ها", "وظایف و مسئولیت‌ها", "مسئولیت ها", "مسئولیت‌ها"],
    "education": ["education", "تحصیلات", "سطح تحصیلات"],
    "experience": ["experience", "تجربه", "سابقه"],
    "grade": ["grade", "level", "رده", "سطح", "گرید"],
    "division": ["division", "بخش", "معاونت"],
    "department": ["department", "unit", "واحد", "اداره"],
    "job_family": ["job family", "family", "خانواده شغلی", "خانواده"],
    "reports_to": ["reports to", "manager", "گزارش دهی به", "گزارش‌دهی به", "مدیر مستقیم"],
    "owner": ["owner", "مالک", "مالک محتوا"],
    "employee_no": ["employee no", "employee id", "personnel number", "username", "user", "شماره پرسنلی", "کد پرسنلی", "نام کاربری", "کاربر"],
    "position_code": ["position code", "position", "کد پست", "پست"],
    "start_date": ["start date", "from", "تاریخ شروع", "از تاریخ"],
}
def _hdr(v) -> str:
    return re.sub(r"[\W_]+", " ", fa.norm(str(v or ""))).strip()


_LOOKUP = {_hdr(a): k for k, v in ALIASES.items() for a in v}


def read_file(name: str, content: bytes) -> tuple[list[str], list[tuple]]:
    """(header row, data rows). The header is the first non-empty row; encodings: UTF-8 (with BOM) or Windows-1256 for CSV."""
    if name.lower().endswith(".csv"):
        try:
            content.decode("utf-8-sig")
        except UnicodeDecodeError:
            content = content.decode("cp1256", errors="replace").encode("utf-8")
    rows = [r for r in _read_table(name, content) if any(clean(c) for c in r)]
    if not rows:
        raise HTTPException(422, {"message": "The file is empty"})
    return [str(c or "").strip() for c in rows[0]], rows[1:]


def suggest_mapping(kind: str, headers: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for h in headers:
        key = _LOOKUP.get(_hdr(h))
        if key in TARGETS[kind] and key not in out:
            out[key] = h
    return out


def analyze(files: dict[str, tuple[str, bytes]]) -> dict:
    out = {}
    for kind, (name, content) in files.items():
        headers, rows = read_file(name, content)
        out[kind] = {"filename": name, "sha256": hashlib.sha256(content).hexdigest(), "rows": len(rows), "headers": headers, "sample": [list(map(str, r[:len(headers)])) for r in rows[:3]],
                     "suggested_mapping": suggest_mapping(kind, headers), "targets": TARGETS[kind], "required": REQUIRED[kind]}
    return out


def _records(kind: str, headers: list[str], rows: list[tuple], mapping: dict[str, str]) -> list[dict]:
    idx = {t: headers.index(c) for t, c in mapping.items() if c in headers and t in TARGETS[kind]}
    recs = []
    for n, r in enumerate(rows, start=2):  # row 1 is the header
        rec = {t: clean(r[i]) if i < len(r) else "" for t, i in idx.items()}
        rec["_row"] = n
        recs.append(rec)
    return recs


def _msg(kind: str, **kw) -> dict:
    texts = {
        "missing_required": ("A required value is empty: {col}", "مقدار الزامی خالی است: {col}"),
        "duplicate": ("Duplicate {key} in the same file (first row {first})", "تکراری بودن {key} در همین فایل (ردیف اول {first})"),
        "unmatched_en": ("English row has no Persian job with this code", "برای این کد در فایل فارسی/سامانه شغلی پیدا نشد"),
        "unmapped_employee": ("Employee not found: {key}", "کارمند پیدا نشد: {key}"),
        "unmapped_job": ("Job code not found in the files or the system: {key}", "کد شغل در فایل‌ها و سامانه پیدا نشد: {key}"),
        "bad_date": ("Invalid date: {key}", "تاریخ نامعتبر: {key}"),
        "unknown_grade": ("Unknown grade: {key}", "رده ناشناخته: {key}"),
        "missing_column": ("The mapping has no column for the required field: {col}", "برای فیلد الزامی ستونی نگاشت نشده است: {col}"),
    }
    en, fa_ = texts[kind]
    return {"en": en.format(**kw), "fa": fa_.format(**kw)}


def preview(db: Session, files: dict[str, tuple[str, bytes]], mapping: dict[str, dict[str, str]]) -> dict:
    """Validate the files and their relations; nothing is saved here besides the batch record the apply step uses."""
    issues: list[dict] = []
    parsed: dict[str, list[dict]] = {}
    for kind, (name, content) in files.items():
        headers, rows = read_file(name, content)
        m = mapping.get(kind) or suggest_mapping(kind, headers)
        for req in REQUIRED[kind]:
            if req not in m:
                issues.append({"file": kind, "row": 0, "column": req, "code": "missing_column", **_msg("missing_column", col=req)})
        parsed[kind] = _records(kind, headers, rows, m) if all(r in m for r in REQUIRED[kind]) else []
        mapping[kind] = m
    grades = {g.code for g in db.query(models.Grade).all()}
    codes_fa, seen = {}, {}
    plan = {"create": 0, "update": 0, "unchanged": 0, "duplicates": 0, "incomplete": 0, "translations": 0, "assignments": 0, "unmapped": 0}
    fa_ok = []
    for rec in parsed.get("fa", []):
        code = rec.get("job_code", "")
        problems = [c for c in REQUIRED["fa"] if not rec.get(c)]
        if problems:
            plan["incomplete"] += 1
            issues += [{"file": "fa", "row": rec["_row"], "column": c, "code": "missing_required", **_msg("missing_required", col=c)} for c in problems]
            continue
        if code in seen:
            plan["duplicates"] += 1
            issues.append({"file": "fa", "row": rec["_row"], "column": "job_code", "code": "duplicate", **_msg("duplicate", key=code, first=seen[code])})
            continue
        seen[code] = rec["_row"]
        if rec.get("grade") and rec["grade"] not in grades:
            issues.append({"file": "fa", "row": rec["_row"], "column": "grade", "code": "unknown_grade", **_msg("unknown_grade", key=rec["grade"])})
            rec["grade"] = ""
        codes_fa[code] = rec
        existing = db.query(models.JobProfile).filter_by(job_code=code).first()
        if existing is None:
            plan["create"] += 1
        elif _changed(db, existing, rec):
            plan["update"] += 1
        else:
            plan["unchanged"] += 1
        fa_ok.append(rec)
    known_codes = set(codes_fa) | {c for (c,) in db.query(models.JobProfile.job_code).all()}
    seen_en = set()
    for rec in parsed.get("en", []):
        code = rec.get("job_code", "")
        if not code:
            plan["incomplete"] += 1
            issues.append({"file": "en", "row": rec["_row"], "column": "job_code", "code": "missing_required", **_msg("missing_required", col="job_code")})
        elif code not in known_codes:
            plan["unmapped"] += 1
            issues.append({"file": "en", "row": rec["_row"], "column": "job_code", "code": "unmatched_en", **_msg("unmatched_en")})
        elif code in seen_en:
            plan["duplicates"] += 1
            issues.append({"file": "en", "row": rec["_row"], "column": "job_code", "code": "duplicate", **_msg("duplicate", key=code, first="?")})
        else:
            seen_en.add(code)
            plan["translations"] += 1
    emps = {e.employee_no for e in db.query(models.Employee.employee_no).all()} | {u.username for u in db.query(models.User.username).all()}
    for rec in parsed.get("jobid", []):
        if not rec.get("employee_no") or not rec.get("job_code"):
            plan["incomplete"] += 1
            issues += [{"file": "jobid", "row": rec["_row"], "column": c, "code": "missing_required", **_msg("missing_required", col=c)} for c in REQUIRED["jobid"] if not rec.get(c)]
        elif rec["employee_no"] not in {e.employee_no for e in db.query(models.Employee.employee_no).all()}:
            plan["unmapped"] += 1
            issues.append({"file": "jobid", "row": rec["_row"], "column": "employee_no", "code": "unmapped_employee", **_msg("unmapped_employee", key=rec["employee_no"])})
        elif rec["job_code"] not in known_codes:
            plan["unmapped"] += 1
            issues.append({"file": "jobid", "row": rec["_row"], "column": "job_code", "code": "unmapped_job", **_msg("unmapped_job", key=rec["job_code"])})
        else:
            plan["assignments"] += 1
    return {"plan": plan, "issues": issues, "records": {"fa": fa_ok, "en": [r for r in parsed.get("en", []) if r.get("job_code") in seen_en],
                                                         "jobid": [r for r in parsed.get("jobid", []) if r.get("employee_no") and r.get("job_code") and r["job_code"] in known_codes]}}


def _split_lines(text: str) -> list[str]:
    parts = [re.sub(r"^\s*(?:\d+|[-•*·])[\.\-\)\s]+", "", p).strip() for p in re.split(r"[\n;؛]+", text)]
    return [p for p in parts if p]


def _data(rec: dict, before: dict | None = None) -> dict:
    d = {"job_title": rec["title"][:255], "language": "fa"}
    for src, dst in (("mission", "mission"), ("context", "context"), ("education", "education_text"), ("experience", "experience_text"), ("division", "division"),
                     ("department", "department"), ("job_family", "job_family"), ("reports_to", "reports_to"), ("grade", "grade_code"), ("owner", "owner")):
        if rec.get(src):
            d[dst] = rec[src]
    if rec.get("responsibilities"):
        d["responsibilities"] = [{"text": t, "sort_order": i} for i, t in enumerate(_split_lines(rec["responsibilities"]))]
    return d


def _changed(db: Session, profile: models.JobProfile, rec: dict) -> bool:
    before = serialize_profile(profile)
    merged = {**before, **_data(rec)}
    a = schemas.ProfileCreate.model_validate(before).model_dump(mode="json")
    b = schemas.ProfileCreate.model_validate(merged).model_dump(mode="json")
    return a != b


def apply(db: Session, user: str, records: dict) -> dict:
    """Create / update draft profiles, save English drafts and create assignments. Re-running with the same data changes nothing."""
    from ..routers.org import ensure_assignment, sync_position
    from .profilesvc import generate_job_code

    out = {"created": 0, "updated": 0, "unchanged": 0, "translations": 0, "assignments": 0, "failed": []}
    by_code: dict[str, models.JobProfile] = {}
    for rec in records.get("fa", []):
        try:
            sp = db.begin_nested()
            profile = db.query(models.JobProfile).filter_by(job_code=rec["job_code"]).first()
            if profile is None:
                data = schemas.ProfileCreate.model_validate(_data(rec))
                profile = models.JobProfile(job_title=data.job_title, created_by=user, updated_by=user, owner=data.owner or user, version=0, status="Draft", job_code=rec["job_code"])
                db.add(profile)
                apply_scalars(profile, data)
                resolve_taxonomy(db, profile, data)
                profile.job_code = rec["job_code"]
                db.flush()
                apply_children(db, profile, data)
                db.flush()
                snapshot(db, profile, user, "Bulk import (FA)")
                out["created"] += 1
            elif _changed(db, profile, rec):
                before = serialize_profile(profile)
                data = schemas.ProfileCreate.model_validate({**before, **_data(rec)})
                apply_scalars(profile, data)
                resolve_taxonomy(db, profile, data)
                if rec.get("responsibilities"):
                    apply_children(db, profile, data)
                profile.updated_by = user
                if profile.status in ("Published", "Under Review") or profile.status == "In Approval":
                    db.add(models.WorkflowEvent(profile_id=profile.id, event_type="edit", from_state=profile.status, to_state="Draft", actor=user, actor_role="import",
                                                comment="Changed by bulk import - approval required"))
                    profile.status = "Draft"
                db.flush()
                snapshot(db, profile, user, "Bulk import (FA)")
                out["updated"] += 1
            else:
                out["unchanged"] += 1
            by_code[rec["job_code"]] = profile
            sp.commit()
        except Exception as exc:  # a bad row never stops the rest
            sp.rollback()
            out["failed"].append({"row": rec["_row"], "file": "fa", "error": str(exc)[:200]})
    for rec in records.get("en", []):
        profile = by_code.get(rec["job_code"]) or db.query(models.JobProfile).filter_by(job_code=rec["job_code"]).first()
        if profile is None:
            continue
        values = {k: rec[s] for s, k in (("title", "job_title"), ("mission", "mission"), ("context", "context"), ("education", "education_text"), ("experience", "experience_text")) if rec.get(s)}
        row = translations.get_row(db, profile, "en")
        keep = {k: v for k, v in values.items() if (row.fields or {}).get(k) != v and not ((row.meta or {}).get(k, {}).get("manual"))}  # a person's edit is never replaced
        if keep:
            translations.save_fields(profile, row, keep, user, "draft", manual=False)
            out["translations"] += 1
    for rec in records.get("jobid", []):
        emp = db.query(models.Employee).filter_by(employee_no=rec["employee_no"]).first()
        profile = by_code.get(rec["job_code"]) or db.query(models.JobProfile).filter_by(job_code=rec["job_code"]).first()
        if emp is None or profile is None:
            continue
        code = rec.get("position_code") or f"POS-{profile.job_code}"
        pos = db.query(models.Position).filter_by(position_code=code).first()
        if pos is None:
            pos = models.Position(position_code=code, title=profile.job_title, profile_id=profile.id, status="approved")
            db.add(pos)
            db.flush()
        elif pos.profile_id != profile.id:
            pos.profile_id = profile.id
        before = len([a for a in db.query(models.Assignment).filter_by(employee_id=emp.id, position_id=pos.id)])
        ensure_assignment(db, emp, pos, user)
        db.flush()
        sync_position(db, pos.id)
        out["assignments"] += 0 if before else 1
    return out


def errors_csv(issues: list[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["file", "row", "column", "code", "message_fa", "message_en"])
    for i in issues:
        w.writerow([i["file"], i["row"], i["column"], i["code"], i["fa"], i["en"]])
    return ("﻿" + buf.getvalue()).encode("utf-8")


def template_csv(kind: str) -> bytes:
    sample = {"fa": ["JOB-001", "کارشناس برنامه‌ریزی", "هدف شغل", "زمینهٔ شغل", "تحلیل ترافیک\nتهیهٔ طرح توسعه", "کارشناسی", "۳ سال", "3", "شبکه", "برنامه‌ریزی", "برنامه‌ریزی", "مدیر برنامه‌ریزی", ""],
              "en": ["JOB-001", "Planning Specialist", "Job purpose", "Job context", "Bachelor", "3 years"],
              "jobid": ["E-1001", "JOB-001", "", "2026-01-01"]}[kind]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(TARGETS[kind])
    w.writerow(sample)
    return ("﻿" + buf.getvalue()).encode("utf-8")


def new_trace() -> str:
    return secrets.token_hex(4)

"""Bulk import of job profiles from Excel / CSV.

* Columns are matched by header *name* (with aliases); the header row is
  auto-detected, so the app's own template, exports and other workbooks work.
* Technical competencies may be a flattened "Name Type Level" stream
  (General Business / Functional / Specialized Knowledge at Basic..Expert).
* Re-importing updates matching profiles in place (match: file name / job
  code / title+location) and never overwrites profiles edited inside the app
  unless ``overwrite`` is set. Each row is isolated: a bad row is reported,
  the rest still import.
"""
from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Iterable

import openpyxl
from sqlalchemy.orm import Session

from .. import models
from .profilesvc import serialize_profile

COMP_TYPES = ["General Business Knowledge", "Functional Knowledge", "Specialized Knowledge"]
COMP_LEVELS = ["Basic", "Intermediate", "Advanced", "Advance", "Expert", "Foundational"]

HEADER_ALIASES: dict[str, list[str]] = {
    "title": ["title of position", "job title", "position title", "title", "role title"],
    "job_code": ["job code", "code"],
    "file_name": ["file name", "filename", "source file"],
    "location": ["location of the job", "location", "department", "org unit", "unit"],
    "reports_to": ["reports to", "reporting to", "manager"],
    "subordinates": ["number of subordinates", "subordinates", "direct reports count", "number of direct reports"],
    "level": ["level", "grade", "job level"],
    "mission": ["mission", "position summary", "purpose"],
    "context": ["context"],
    "responsibilities": ["roles & responsibilities", "roles and responsibilities", "responsibilities", "key responsibilities"],
    "collaboration": ["collaboration", "relationships"],
    "authorities": ["authorities", "authority"],
    "education": ["education"],
    "experience": ["experience"],
    "technical": ["technical competencies", "technical competency"],
    "behavioral": ["behavioral competencies", "behavioural competencies", "behavioral competency"],
    "trainings": ["trainings", "training"],
    "working_condition": ["general working condition", "general working conditions", "working conditions", "working condition"],
    "performance": ["performance standards", "performance standard"],
    "signoff": ["signoff", "sign off"],
    "division_approval": ["division approval by"],
    "hr_approval": ["hr approval by"],
    "doc_version": ["document version", "version"],
    "approved_date": ["approved date", "approval date"],
    "division": ["division", "div", "division code", "business unit"],
    "job_family": ["job family"],
    "role_family": ["role family"],
}
_ALIAS_TO_KEY = {alias: key for key, aliases in HEADER_ALIASES.items() for alias in aliases}


def norm_header(value) -> str:
    return re.sub(r"[^a-z0-9& ]+", "", str(value or "").lower()).strip()


# -------------------------------------------------------------- text helpers
def clean(value) -> str:
    if value is None:
        return ""
    text = str(value)
    text = text.replace("_x000B_", "\n").replace("_x000C_", "\n").replace("\x0b", "\n").replace("\x0c", "\n")
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def normalize_grade(raw) -> str | None:
    text = re.sub(r"\s+", "", clean(raw).upper())
    if text.startswith("L") and text[1:] in {"1", "2", "2H", "3", "3H", "4", "5"}:
        text = text[1:]
    return text if text in {"1", "2", "2H", "3", "3H", "4", "5"} else None


def parse_int(raw) -> int:
    match = re.search(r"\d+", clean(raw))
    return int(match.group()) if match else 0


def parse_date(raw) -> datetime | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        return raw
    if isinstance(raw, (int, float)) and 20000 < raw < 80000:  # Excel serial date
        return datetime(1899, 12, 30) + timedelta(days=float(raw))
    text = clean(raw)
    for fmt in ("%m/%d/%Y", "%d/%m/%Y", "%Y/%m/%d", "%Y-%m-%d", "%d-%m-%Y", "%m/%d/%y"):
        try:
            parsed = datetime.strptime(text, fmt)
            if 1990 <= parsed.year <= 2100:
                return parsed
        except ValueError:
            continue
    return None


def parse_technical_competencies(raw: str) -> list[dict]:
    """Split a flattened 'Title Type Level' stream into structured rows."""
    text = clean(raw)
    if not text:
        return []
    text = re.sub(
        r"^(Competency Name Competency Type Competency Level|Title Type Level|Item Type Level|Row Title Type Level)\s*",
        "", text, flags=re.I)
    type_pattern = "|".join(re.escape(t) for t in COMP_TYPES)
    level_pattern = "|".join(re.escape(lv) for lv in COMP_LEVELS)
    results = []
    for match in re.finditer(rf"(.+?)\s+({type_pattern})\s+({level_pattern})d?\b", text, flags=re.I):
        title = re.sub(r"^\d+\s+", "", match.group(1).strip(" .,;:-•"))
        if len(title) > 120:
            title = title[-120:].strip()
        if title:
            level = match.group(3).capitalize()
            results.append({"name": title, "category": match.group(2).title(),
                            "required_level": "Advanced" if level == "Advance" else level})
    return results


def parse_behavioral_competencies(raw: str) -> list[str]:
    text = clean(raw)
    if not text:
        return []
    items = [p.strip(" .,-") for p in re.split(r"[\n•]+", text)]
    items = [i for i in items if 2 < len(i) <= 60]
    seen: set[str] = set()
    return [i for i in items if not (i.lower() in seen or seen.add(i.lower()))]


def parse_collaboration(raw: str) -> dict:
    text = clean(raw)
    result = {"direct_reports": "", "matrix_reports": "", "key_customers": "", "key_suppliers": "", "relations": ""}
    if not text:
        return result
    anchors = [
        ("direct_reports", r"Direct Reports?\s*:"), ("matrix_reports", r"Matrix Reports?( to)?\s*:"),
        ("key_customers", r"Key Customers?\s*:"), ("key_suppliers", r"Key Suppliers?\s*:"),
        ("relations", r"Relations?[ ,]*(etc\.?)?\s*:"),
    ]
    positions = []
    for key, pattern in anchors:
        match = re.search(pattern, text, flags=re.I)
        if match:
            positions.append((match.start(), match.end(), key))
    positions.sort()
    for i, (_s, end, key) in enumerate(positions):
        stop = positions[i + 1][0] if i + 1 < len(positions) else len(text)
        result[key] = text[end:stop].strip(" .,;")
    if not positions:
        result["relations"] = text
    return result


def split_sentences(raw: str) -> list[str]:
    text = clean(raw)
    if not text:
        return []
    parts = re.split(r"(?:\n+|(?<=[.;])\s+(?=[A-Z“\"'؀-ۿ]))", text)
    return [p.strip(" .;•-") for p in parts if len(p.strip()) > 8]


def resolve_title(title_cell: str, source_file: str) -> str:
    """Titles are sometimes cut off mid-word when documents were flattened; the
    source file name then carries the full title."""
    title = re.sub(r"\s+", " ", clean(title_cell).replace("\n", " / ")).strip()
    stem = re.sub(r"\s+", " ", re.sub(r"\.docx?$", "", clean(source_file), flags=re.I)).strip()
    if not title:
        return stem
    if not stem:
        return title
    t, s = title.lower().rstrip(" ."), stem.lower()
    if s.startswith(t) and len(title) < len(stem) - 2:
        return stem
    if len(title) < 0.6 * len(stem) and t.split(" ")[0] == s.split(" ")[0]:
        return stem
    return title


def infer_job_family(title: str) -> str:
    """Functional stem of a title, e.g. 'Access Transmission' from 'Access Transmission Senior Specialist'."""
    t = re.sub(r"\s*\(.*?\)\s*", " ", clean(title))
    stop = (r"General Manager|Senior Manager|Senior Specialist|Lead Specialist|Senior Engineer|Team Leader|Team Lead|"
            r"Manager|Specialist|Engineer|Analyst|Expert|Administrator|Coordinator|Supervisor|Advisor|Officer|Agent|Lead|Head")
    match = re.search(rf"^(.*?)\s*(?:{stop})\b", t, flags=re.I)
    stem = (match.group(1) if match else t).strip(" -–:&,")
    return stem if len(stem) >= 3 else t


LADDER = [
    ("engineer|analyst|coordinator|agent|officer|administrator|assistant", 0),
    ("specialist", 1),
    ("senior specialist|lead specialist|team leader|team lead|supervisor|senior engineer", 2),
    ("manager", 3),
    ("senior manager", 4),
    ("general manager|head|director", 5),
]


def ladder_rank(title: str) -> int:
    t = title.lower()
    best = -1
    for pattern, rank in LADDER:
        if re.search(rf"\b(?:{pattern})\b", t):
            best = max(best, rank)
    return best


def build_career_paths(db: Session) -> int:
    """(Re)derive the career ladder inside each job family. Hand-curated edges are untouched."""
    db.query(models.CareerPath).filter(models.CareerPath.auto.is_(True)).delete()
    db.flush()
    curated = {(c.from_profile_id, c.to_profile_id, c.path_type) for c in db.query(models.CareerPath).all()}
    by_family: dict[int, list] = defaultdict(list)
    for p in db.query(models.JobProfile).filter(models.JobProfile.job_family_id.isnot(None), models.JobProfile.is_active.is_(True)).all():
        by_family[p.job_family_id].append(p)
    created = 0
    for members in by_family.values():
        ranked = sorted(((ladder_rank(p.job_title), p) for p in members if ladder_rank(p.job_title) >= 0), key=lambda x: x[0])
        for idx, (rank_a, prof_a) in enumerate(ranked[:-1]):
            for rank_b, prof_b in ranked[idx + 1:]:
                if rank_b > rank_a:
                    if (prof_a.id, prof_b.id, "next") not in curated:
                        db.add(models.CareerPath(from_profile_id=prof_a.id, to_profile_id=prof_b.id, path_type="next",
                                                 promotion_criteria="Meets performance standards and the required competencies at the target level",
                                                 readiness_level="Ready in 1-2 years", auto=True))
                        created += 1
                    break
    return created


# ------------------------------------------------------------ file -> records
def _detect_header(rows: list[tuple]) -> tuple[int, dict[int, str]] | None:
    for idx, row in enumerate(rows[:40]):
        mapping: dict[int, str] = {}
        for col, value in enumerate(row):
            key = _ALIAS_TO_KEY.get(norm_header(value))
            if key and key not in mapping.values():
                mapping[col] = key
        if "title" in mapping.values() and len(mapping) >= 3:
            return idx, mapping
    return None


def _rows_to_records(rows: list[tuple]) -> list[dict]:
    found = _detect_header(rows)
    if not found:
        raise ValueError("No header row found. The sheet needs a 'Title of Position' (or 'Job Title') column.")
    header_idx, mapping = found
    header_titles = {norm_header(rows[header_idx][c]) for c in mapping}
    records = []
    for row_no, row in enumerate(rows[header_idx + 1:], start=header_idx + 2):
        rec: dict = {"_row": row_no}
        for col, key in mapping.items():
            rec[key] = row[col] if col < len(row) else None
        title_val = norm_header(rec.get("title"))
        file_val = clean(rec.get("file_name"))
        if not title_val and not file_val:
            continue
        if title_val in header_titles:  # repeated header row
            continue
        if rec.get("approved_date") in (None, ""):
            # Some workbooks keep the date under an unnamed column: take the first date-like unmapped cell.
            for col, value in enumerate(row):
                if col in mapping or value in (None, ""):
                    continue
                if isinstance(value, (int, float)) and not 36000 <= value <= 60000:
                    continue
                if parse_date(value):
                    rec["approved_date"] = value
                    break
        records.append(rec)
    return records


def records_from_xlsx(content: bytes) -> list[dict]:
    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    sheets = sorted(wb.sheetnames, key=lambda n: (n.lower() != "job_profile_data", wb.sheetnames.index(n)))
    last_error = "The workbook has no sheets."
    for name in sheets:
        rows = [tuple(r) for r in wb[name].iter_rows(values_only=True)]
        try:
            return _rows_to_records(rows)
        except ValueError as exc:
            last_error = str(exc)
    raise ValueError(last_error)


def records_from_csv(content: bytes) -> list[dict]:
    text = content.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = [tuple(r) for r in csv.reader(io.StringIO(text), dialect)]
    return _rows_to_records(rows)


# ------------------------------------------------------------------ import
class _Cache:
    """In-memory lookups so large imports avoid a query per cell."""

    def __init__(self, db: Session):
        self.db = db
        self.competencies = {(c.name.lower(), c.comp_type): c for c in db.query(models.Competency).all()}
        self.org = {(o.name.lower(), o.unit_type): o for o in db.query(models.OrgUnit).all()}
        self.role_families = {r.name.lower(): r for r in db.query(models.RoleFamily).all()}
        self.job_families = {j.name.lower(): j for j in db.query(models.JobFamily).all()}
        self.grades = {g.code: g for g in db.query(models.Grade).all()}
        self.codes: dict[str, int] = defaultdict(lambda: 1000)
        for (code,) in db.query(models.JobProfile.job_code).filter(models.JobProfile.job_code != "").all():
            prefix, _, tail = code.rpartition("-")
            if tail.isdigit():
                self.codes[prefix] = max(self.codes[prefix], int(tail))
        self.used_codes = {c for (c,) in db.query(models.JobProfile.job_code).filter(models.JobProfile.job_code != "").all()}

    def competency(self, name: str, comp_type: str, category: str = "") -> models.Competency:
        key = (name.lower(), comp_type)
        if key not in self.competencies:
            comp = models.Competency(name=name[:250], comp_type=comp_type, category=category)
            self.db.add(comp)
            self.db.flush()
            self.competencies[key] = comp
        return self.competencies[key]

    def org_unit(self, name: str, unit_type: str, code: str = "", parent_id: int | None = None) -> models.OrgUnit:
        key = (name.lower(), unit_type)
        if key not in self.org:
            unit = models.OrgUnit(name=name[:250], unit_type=unit_type, code=code, parent_id=parent_id)
            self.db.add(unit)
            self.db.flush()
            self.org[key] = unit
        return self.org[key]

    def role_family(self, name: str) -> models.RoleFamily:
        if name.lower() not in self.role_families:
            rf = models.RoleFamily(name=name[:250])
            self.db.add(rf)
            self.db.flush()
            self.role_families[name.lower()] = rf
        return self.role_families[name.lower()]

    def job_family(self, name: str, role_family_id: int | None) -> models.JobFamily:
        if name.lower() not in self.job_families:
            jf = models.JobFamily(name=name[:250], role_family_id=role_family_id)
            self.db.add(jf)
            self.db.flush()
            self.job_families[name.lower()] = jf
        return self.job_families[name.lower()]

    def next_code(self, division_code: str) -> str:
        prefix = f"JP-{division_code or 'GEN'}"
        while True:
            self.codes[prefix] += 1
            code = f"{prefix}-{self.codes[prefix]}"
            if code not in self.used_codes:
                self.used_codes.add(code)
                return code


def _source_key(rec: dict, title: str) -> str:
    file_name = clean(rec.get("file_name"))
    return file_name or f"title:{title.lower()}|{clean(rec.get('location')).lower()}"


def import_records(db: Session, records: Iterable[dict], overwrite: bool = False,
                   division_map: dict[str, str] | None = None, actor: str = "import") -> dict:
    division_map = {k.strip().upper(): v for k, v in (division_map or {}).items()}
    cache = _Cache(db)
    stats = {"created": 0, "updated": 0, "skipped": 0, "skipped_modified": 0, "competencies": 0, "errors": []}
    existing = {p.source_file: p for p in db.query(models.JobProfile).filter(models.JobProfile.source_file != "").all()}
    by_code = {p.job_code: p for p in db.query(models.JobProfile).filter(models.JobProfile.job_code != "").all()}

    for rec in records:
        savepoint = db.begin_nested()
        try:
            result = _import_one(db, cache, rec, existing, by_code, overwrite, division_map, actor, stats)
            savepoint.commit()
            stats[result] += 1
        except Exception as exc:  # isolate bad rows
            savepoint.rollback()
            stats["errors"].append({"row": rec.get("_row"), "title": clean(rec.get("title"))[:80], "error": str(exc)[:200]})
        if (stats["created"] + stats["updated"]) % 200 == 0:
            db.commit()
    db.commit()
    stats["career_edges"] = build_career_paths(db)
    db.commit()
    stats["errors"] = stats["errors"][:50]
    return stats


def _import_one(db, cache: _Cache, rec: dict, existing: dict, by_code: dict, overwrite: bool,
                division_map: dict, actor: str, stats: dict) -> str:
    title = resolve_title(clean(rec.get("title")), clean(rec.get("file_name")))
    if len(title) < 3:
        return "skipped"
    key = _source_key(rec, title)
    code_in = clean(rec.get("job_code"))
    profile = existing.get(key) or (by_code.get(code_in) if code_in else None)
    if profile is not None and profile.updated_by not in ("import", "system") and not overwrite:
        return "skipped_modified"  # edited inside the app since it was imported

    div_raw = clean(rec.get("division")).replace("#N/A", "").strip()
    div_name = division_map.get(div_raw.upper(), div_raw)
    division = cache.org_unit(div_name, "division", code=div_raw if div_raw.upper() == div_raw else "") if div_name else None
    dept_name = clean(rec.get("location"))
    department = cache.org_unit(dept_name[:250], "department", code=division.code if division else "", parent_id=division.id if division else None) if dept_name else None
    role_name = clean(rec.get("role_family")) or (div_name or "")
    role_family = cache.role_family(role_name) if role_name else None
    job_family = cache.job_family(clean(rec.get("job_family")) or infer_job_family(title), role_family.id if role_family else None)
    grade = cache.grades.get(normalize_grade(rec.get("level")) or "")

    creating = profile is None
    if creating:
        profile = models.JobProfile(job_title=title[:250], source_file=key, created_by=actor, version=0)
        db.add(profile)
    profile.job_title = title[:250]
    profile.updated_by = "import"
    profile.location = dept_name[:250]
    profile.reports_to = clean(rec.get("reports_to"))[:250]
    profile.direct_reports = parse_int(rec.get("subordinates"))
    profile.org_level = clean(rec.get("level"))[:60]
    profile.grade_id = grade.id if grade else None
    profile.band = grade.band if grade else ""
    profile.role_family_id = role_family.id if role_family else None
    profile.job_family_id = job_family.id
    profile.division_id = division.id if division else None
    profile.department_id = department.id if department else None
    profile.mission = clean(rec.get("mission"))
    profile.context = clean(rec.get("context"))
    profile.responsibilities_text = clean(rec.get("responsibilities"))
    profile.collaboration_text = clean(rec.get("collaboration"))
    profile.collaboration = parse_collaboration(clean(rec.get("collaboration")))
    profile.authorities_text = clean(rec.get("authorities"))
    profile.education_text = clean(rec.get("education"))
    profile.experience_text = clean(rec.get("experience"))
    profile.trainings_text = clean(rec.get("trainings"))
    profile.behavioral_text = clean(rec.get("behavioral"))
    profile.working_conditions = clean(rec.get("working_condition"))
    profile.performance_standards = clean(rec.get("performance"))
    profile.signoff = {k: clean(rec.get(k)) for k in ("signoff", "division_approval", "hr_approval") if clean(rec.get(k))}
    profile.document_version = clean(rec.get("doc_version"))[:30] or "1.0"
    approved = parse_date(rec.get("approved_date"))
    profile.approved_date = approved
    profile.next_review_date = approved + timedelta(days=730) if approved else None
    profile.status = "Published" if approved else "Draft"
    profile.is_active = True
    profile.job_category = "Managerial" if re.search(r"\b(manager|head|director)\b", title, re.I) else "Professional"
    if code_in and (creating or not profile.job_code):
        if code_in in cache.used_codes and (profile.job_code != code_in):
            code_in = ""
        else:
            cache.used_codes.add(code_in)
    if creating or not profile.job_code:
        profile.job_code = code_in or cache.next_code((division.code or "")[:5].upper() if division else "")
    db.flush()

    if not creating:
        profile.responsibilities, profile.profile_competencies, profile.qualifications = [], [], []
        db.flush()
    profile.responsibilities = [
        models.Responsibility(text=s, sort_order=i) for i, s in enumerate(split_sentences(clean(rec.get("responsibilities")))[:40])
    ]
    comps = []
    seen: set[tuple] = set()
    for c in parse_technical_competencies(clean(rec.get("technical"))):
        comp = cache.competency(c["name"], "Technical", c["category"])
        if (comp.id) in seen:
            continue
        seen.add(comp.id)
        comps.append(models.ProfileCompetency(competency_id=comp.id, required_level=c["required_level"], assessment_method="Interview / Technical Assessment"))
        stats["competencies"] += 1
    for name in parse_behavioral_competencies(clean(rec.get("behavioral"))):
        comp = cache.competency(name[:250], "Behavioral")
        if comp.id in seen:
            continue
        seen.add(comp.id)
        comps.append(models.ProfileCompetency(competency_id=comp.id, required_level="Expected", assessment_method="Behavioral Interview"))
    profile.profile_competencies = comps
    quals = []
    for qtype, field in (("education", "education"), ("experience", "experience"), ("training", "trainings")):
        if clean(rec.get(field)):
            quals.append(models.Qualification(qual_type=qtype, text=clean(rec.get(field))))
    profile.qualifications = quals
    db.flush()
    from .versioning import snapshot

    snapshot(db, profile, actor, "Imported" if creating else "Re-imported")
    existing[key] = profile
    if profile.job_code:
        by_code[profile.job_code] = profile
    return "created" if creating else "updated"

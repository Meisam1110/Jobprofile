"""Shared profile logic: serialization (versions/restore/diff), taxonomy and
child-list handling, job-code generation, custom-field validation and the
completeness check that gates submission for approval."""
from __future__ import annotations

from datetime import date

from fastapi import HTTPException
from sqlalchemy.orm import Session

from .. import models, schemas

SCALAR_FIELDS = [
    "job_title", "job_title_en", "owner", "job_code", "position_code", "sub_family", "band", "org_level", "location",
    "employment_type", "reports_to", "direct_reports", "job_category", "flsa_status", "language",
    "document_version", "is_template", "mission", "context", "business_value", "success_definition",
    "responsibilities_text", "collaboration_text", "authorities_text", "education_text",
    "experience_text", "trainings_text", "behavioral_text", "working_conditions",
    "performance_standards", "collaboration", "authority_matrix", "success_profile",
    "work_conditions", "signoff", "custom_fields", "evaluation",
]
TEXT_FIELDS = [
    "mission", "context", "business_value", "success_definition", "responsibilities_text",
    "collaboration_text", "authorities_text", "education_text", "experience_text",
    "trainings_text", "behavioral_text", "working_conditions", "performance_standards",
]


def get_or_create(db: Session, model, defaults: dict | None = None, **kwargs):
    instance = db.query(model).filter_by(**kwargs).first()
    if instance:
        return instance
    instance = model(**kwargs, **(defaults or {}))
    db.add(instance)
    db.flush()
    return instance


# ------------------------------------------------------------ serialization
def serialize_profile(p: models.JobProfile) -> dict:
    """Full-fidelity dict (same shape as ProfileCreate) — used for snapshots,
    restore, diff and merged partial updates."""
    data = {field: getattr(p, field) for field in SCALAR_FIELDS}
    data.update(
        grade_code=p.grade.code if p.grade else None,
        role_family=p.role_family.name if p.role_family else None,
        job_family=p.job_family.name if p.job_family else None,
        division=p.division.name if p.division else None,
        department=p.department.name if p.department else None,
        responsibilities=[
            {"title": r.title, "text": r.text, "pct_time": r.pct_time, "frequency": r.frequency, "key_tasks": r.key_tasks,
             "deliverables": r.deliverables, "decision_authority": r.decision_authority, "sort_order": r.sort_order}
            for r in p.responsibilities
        ],
        kpis=[
            {"name": k.name, "kpi_type": k.kpi_type, "weight": k.weight, "owner": k.owner,
             "formula": k.formula, "measurement_method": k.measurement_method}
            for k in p.kpis
        ],
        competencies=[
            {"name": c.competency.name, "code": c.competency.code, "reason": c.reason, "responsibilities": c.responsibility_refs or [], "comp_type": c.competency.comp_type, "category": c.competency.category,
             "required_level": c.required_level, "desired_level": c.desired_level,
             "importance": c.importance, "assessment_method": c.assessment_method}
            for c in p.profile_competencies if c.competency
        ],
        skills=[
            {"name": s.skill.name, "requirement": s.requirement, "level": s.level, "category": s.skill.category}
            for s in p.profile_skills if s.skill
        ],
        qualifications=[{"qual_type": q.qual_type, "text": q.text, "mandatory": q.mandatory} for q in p.qualifications],
        learning=[{"item_type": l.item_type, "title": l.title, "description": l.description} for l in p.learning_items],
    )
    return data


# ----------------------------------------------------------------- taxonomy
def resolve_taxonomy(db: Session, profile: models.JobProfile, data: schemas.ProfileCreate) -> None:
    """Point the profile at its grade / families / org units (creating missing families and units)."""
    if data.grade_code:
        grade = db.query(models.Grade).filter_by(code=data.grade_code).first()
        if grade is None:
            raise HTTPException(422, f"Unknown grade '{data.grade_code}'")
        profile.grade_id = grade.id
        profile.band = grade.band or profile.band
    else:
        profile.grade_id = None
    profile.role_family_id = get_or_create(db, models.RoleFamily, name=data.role_family.strip()).id if data.role_family else None
    profile.job_family_id = (
        get_or_create(db, models.JobFamily, defaults={"role_family_id": profile.role_family_id}, name=data.job_family.strip()).id
        if data.job_family else None
    )
    division = get_or_create(db, models.OrgUnit, defaults={"code": ""}, name=data.division.strip(), unit_type="division") if data.division else None
    profile.division_id = division.id if division else None
    profile.department_id = (
        get_or_create(db, models.OrgUnit, defaults={"code": division.code if division else "", "parent_id": division.id if division else None},
                      name=data.department.strip(), unit_type="department").id
        if data.department else None
    )


def apply_scalars(profile: models.JobProfile, data: schemas.ProfileCreate) -> None:
    for field in SCALAR_FIELDS:
        if field == "job_code" and not data.job_code:
            continue  # keep / generate separately
        if field == "owner" and not data.owner:
            continue  # keep the current owner
        setattr(profile, field, getattr(data, field))


def apply_children(db: Session, profile: models.JobProfile, data: schemas.ProfileCreate) -> None:
    """Replace all child lists with the (merged, complete) payload."""
    profile.responsibilities = [
        models.Responsibility(title=r.title, text=r.text, pct_time=r.pct_time, frequency=r.frequency, key_tasks=r.key_tasks,
                              deliverables=r.deliverables, decision_authority=r.decision_authority,
                              sort_order=r.sort_order or i)
        for i, r in enumerate(data.responsibilities) if r.text.strip()
    ]
    profile.kpis = [models.ProfileKPI(**k.model_dump()) for k in data.kpis if k.name.strip()]
    competencies = []
    seen = set()
    already = {pc.competency_id for pc in profile.profile_competencies}  # competencies the profile has today (may stay even if later retired)
    for c in data.competencies:
        name = c.name.strip()
        comp = None
        if c.code.strip():  # the library code identifies the competency, whatever name it is shown under
            comp = db.query(models.Competency).filter_by(code=c.code.strip()).first()
            if comp is None:
                raise HTTPException(422, f"Unknown competency code '{c.code}'")
            name, c.comp_type = comp.name, comp.comp_type
            if comp.status != "active" and comp.id not in already:
                raise HTTPException(422, f"Competency {comp.code} is {comp.status}: only active library competencies can be added")
            defined = [l.level for l in comp.levels]
            if c.required_level and defined and c.required_level not in defined:
                raise HTTPException(422, f"'{c.required_level}' is not a defined level of {comp.code} ({', '.join(defined)})")
        if not name or (name.lower(), c.comp_type) in seen:
            continue
        seen.add((name.lower(), c.comp_type))
        comp = comp or get_or_create(db, models.Competency, defaults={"category": c.category}, name=name[:250], comp_type=c.comp_type)
        competencies.append(models.ProfileCompetency(
            competency_id=comp.id, required_level=c.required_level, desired_level=c.desired_level,
            importance=c.importance, assessment_method=c.assessment_method, reason=c.reason, responsibility_refs=c.responsibilities))
    profile.profile_competencies = competencies
    skills, seen_skill = [], set()
    for s in data.skills:
        name = s.name.strip()
        if not name or name.lower() in seen_skill:
            continue
        seen_skill.add(name.lower())
        skill = get_or_create(db, models.Skill, defaults={"category": s.category}, name=name[:250])
        skills.append(models.ProfileSkill(skill_id=skill.id, requirement=s.requirement, level=s.level))
    profile.profile_skills = skills
    profile.qualifications = [models.Qualification(**q.model_dump()) for q in data.qualifications if q.text.strip()]
    profile.learning_items = [models.LearningItem(**l.model_dump()) for l in data.learning if l.title.strip()]


def generate_job_code(db: Session, division_name: str | None) -> str:
    code = ""
    if division_name:
        unit = db.query(models.OrgUnit).filter_by(name=division_name, unit_type="division").first()
        code = (unit.code if unit and unit.code else "".join(w[0] for w in division_name.split() if w[:1].isalnum())).upper()[:5]
        if not (code.isascii() and code.isalnum()):  # codes stay ASCII even for Persian division names
            code = ""
    prefix = f"JP-{code or 'GEN'}"
    highest = 1000
    for (existing,) in db.query(models.JobProfile.job_code).filter(models.JobProfile.job_code.like(prefix + "-%")).all():
        tail = existing.rsplit("-", 1)[-1]
        if tail.isdigit():
            highest = max(highest, int(tail))
    return f"{prefix}-{highest + 1}"


def ensure_unique_job_code(db: Session, code: str, exclude_id: int | None = None) -> None:
    if not code:
        return
    query = db.query(models.JobProfile.id).filter(models.JobProfile.job_code == code)
    if exclude_id:
        query = query.filter(models.JobProfile.id != exclude_id)
    if query.first():
        raise HTTPException(409, f"Job code '{code}' is already used by another profile")


# ------------------------------------------------------------- custom fields
def validate_custom_fields(db: Session, values: dict) -> dict:
    """Type-check values against the admin-defined fields (required-ness is checked at submit)."""
    out = dict(values or {})
    for d in db.query(models.CustomFieldDef).all():
        v = out.get(d.name)
        if v in (None, ""):
            out.pop(d.name, None)
            continue
        try:
            if d.field_type == "number":
                out[d.name] = float(v)
            elif d.field_type == "boolean":
                out[d.name] = v if isinstance(v, bool) else str(v).lower() in ("true", "1", "yes")
            elif d.field_type == "date":
                out[d.name] = date.fromisoformat(str(v)[:10]).isoformat()
            elif d.field_type == "select" and v not in d.options:
                raise ValueError("not an allowed option")
        except ValueError as exc:
            raise HTTPException(422, f"Custom field '{d.label}': {exc}")
    return out


# --------------------------------------------------------------- completeness
def completeness(db: Session, p: models.JobProfile) -> dict:
    """Quality gate used before submitting a profile for approval."""
    blocking, warnings = [], []
    if not p.job_title.strip():
        blocking.append("Job title is empty")
    if not p.mission.strip():
        blocking.append("Mission is empty")
    if not p.responsibilities and not p.responsibilities_text.strip():
        blocking.append("No responsibilities are defined")
    if not p.grade_id:
        blocking.append("No grade / level is assigned")
    if not p.profile_competencies and not p.behavioral_text.strip():
        warnings.append("No competencies are defined")
    if not p.education_text.strip() and not any(q.qual_type == "education" for q in p.qualifications):
        warnings.append("No education requirement is defined")
    weights = [k.weight for k in p.kpis if k.weight is not None]
    if weights and abs(sum(weights) - 100) > 1:
        warnings.append(f"KPI weights add up to {sum(weights):g}%, not 100%")
    pct = [r.pct_time for r in p.responsibilities if r.pct_time is not None]
    if pct and abs(sum(pct) - 100) > 1:
        warnings.append(f"Responsibility time shares add up to {sum(pct):g}%, not 100%")
    now = models.utcnow()
    for d in db.query(models.CustomFieldDef).filter_by(required=True).all():
        if d.family_ids and p.job_family_id not in d.family_ids:
            continue  # the field does not apply to this job family
        # a field that became required later applies from the job's next review (or for a job that was never published), not retroactively
        applies = (d.required_since is None or p.approved_date is None or (p.next_review_date is not None and p.next_review_date <= now) or p.approved_date >= d.required_since)
        if applies and (p.custom_fields or {}).get(d.name) in (None, ""):
            blocking.append(f"Required field '{d.label}' is empty")
    return {"blocking": blocking, "warnings": warnings, "ok": not blocking}


# --------------------------------------------------------------------- diff
LIST_KEYS = {
    "responsibilities": "text", "kpis": "name", "competencies": "name", "skills": "name",
    "qualifications": "text", "learning": "title",
}


def diff_snapshots(a: dict, b: dict) -> dict:
    """Differences between two serialized profiles (a = older, b = newer)."""
    fields = []
    for key in SCALAR_FIELDS + ["grade_code", "role_family", "job_family", "division", "department"]:
        if a.get(key) != b.get(key):
            fields.append({"field": key, "a": a.get(key), "b": b.get(key)})
    lists = {}
    for key, ident in LIST_KEYS.items():
        left = {str(x.get(ident, "")).strip().lower(): x for x in a.get(key, [])}
        right = {str(x.get(ident, "")).strip().lower(): x for x in b.get(key, [])}
        changed = [{"item": right[k].get(ident), "a": left[k], "b": right[k]} for k in left.keys() & right.keys() if left[k] != right[k]]
        lists[key] = {
            "added": [right[k].get(ident) for k in right.keys() - left.keys()],
            "removed": [left[k].get(ident) for k in left.keys() - right.keys()],
            "changed": changed,
        }
    return {"fields": fields, "lists": lists}


def mask_custom_fields(db: Session, role: str, values: dict) -> dict:
    """Hide custom field values from people below the field's 'view' role."""
    from ..security import ROLE_RANK

    hidden = {d.name for d in db.query(models.CustomFieldDef).all() if ROLE_RANK.get(role, -1) < ROLE_RANK.get(d.view_role, 0)}
    return {k: v for k, v in (values or {}).items() if k not in hidden}


def check_custom_field_edit(db: Session, role: str, before: dict, after: dict) -> None:
    """Changing a field's value needs its 'edit' role."""
    from ..security import ROLE_RANK

    for d in db.query(models.CustomFieldDef).all():
        if (before or {}).get(d.name) != (after or {}).get(d.name) and ROLE_RANK.get(role, -1) < ROLE_RANK.get(d.edit_role, 0):
            raise HTTPException(403, f"Changing '{d.label}' requires the '{d.edit_role}' role")

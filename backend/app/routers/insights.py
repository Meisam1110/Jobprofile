"""Analytics dashboard, heat map, duplicate report and profile comparison."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from .. import models
from ..database import get_db
from ..security import CurrentUser, get_current_user, require_role
from ..services import access, talent
from ..services.settingsvc import get_setting
from ..services.similarity import INDEX, find_duplicates

router = APIRouter(prefix="/api", tags=["insights"], dependencies=[Depends(get_current_user)])


def dashboard_data(db: Session) -> dict:
    now = models.utcnow()
    JP = models.JobProfile
    cfg = get_setting(db, "workflow")
    cycle_days = 30 * int(cfg.get("review_cycle_months", 24))

    total = db.query(func.count(JP.id)).scalar() or 0
    active = db.query(func.count(JP.id)).filter(JP.is_active.is_(True)).scalar() or 0
    templates = db.query(func.count(JP.id)).filter(JP.is_template.is_(True), JP.is_active.is_(True)).scalar() or 0
    by_status = dict(db.query(JP.status, func.count()).group_by(JP.status).all())
    by_grade = dict(db.query(models.Grade.code, func.count()).join(JP, JP.grade_id == models.Grade.id).filter(JP.is_active.is_(True)).group_by(models.Grade.code).all())

    def grouped(model, fk, limit=15):
        rows = (db.query(model.name, func.count()).join(JP, fk == model.id).filter(JP.is_active.is_(True))
                .group_by(model.name).order_by(func.count().desc()).limit(limit).all())
        return [{"name": n, "count": c} for n, c in rows]

    divisions = (db.query(models.OrgUnit.name, func.count()).join(JP, JP.division_id == models.OrgUnit.id)
                 .filter(JP.is_active.is_(True)).group_by(models.OrgUnit.name).order_by(func.count().desc()).limit(20).all())
    departments = (db.query(models.OrgUnit.name, func.count()).join(JP, JP.department_id == models.OrgUnit.id)
                   .filter(JP.is_active.is_(True)).group_by(models.OrgUnit.name).order_by(func.count().desc()).limit(15).all())

    approved = [d for (d,) in db.query(JP.approved_date).filter(JP.approved_date.isnot(None), JP.is_active.is_(True)).all()]
    outdated = sum(1 for d in approved if d < now - timedelta(days=cycle_days))
    avg_age = round(sum((now - d).days for d in approved) / len(approved)) if approved else None
    awaiting = db.query(func.count(JP.id)).filter(JP.status.notin_(["Draft", "Published", "Archived"])).scalar() or 0

    published_ids = {i for (i,) in db.query(JP.id).filter(JP.status == "Published", JP.is_active.is_(True)).all()}
    with_career = {i for (i,) in db.query(models.CareerPath.from_profile_id).distinct().all()} & {i for (i,) in db.query(JP.id).filter(JP.is_active.is_(True)).all()}
    with_successor = {i for (i,) in db.query(models.SuccessionEntry.profile_id).distinct().all()} & published_ids

    competency_dist = dict(db.query(models.Competency.comp_type, func.count()).join(models.ProfileCompetency, models.ProfileCompetency.competency_id == models.Competency.id).group_by(models.Competency.comp_type).all())
    top_competencies = (db.query(models.Competency.name, func.count()).join(models.ProfileCompetency, models.ProfileCompetency.competency_id == models.Competency.id)
                        .filter(models.Competency.comp_type != "Behavioral").group_by(models.Competency.name).order_by(func.count().desc()).limit(15).all())

    headcount = db.query(func.count(models.Employee.id)).filter(models.Employee.status == "active").scalar() or 0
    vacancies = db.query(func.count(models.Position.id)).filter(models.Position.is_vacant.is_(True)).scalar() or 0
    positions_no_profile = db.query(func.count(models.Position.id)).filter(models.Position.profile_id.is_(None)).scalar() or 0
    employees_no_profile = db.query(func.count(models.Employee.id)).filter(models.Employee.profile_id.is_(None), models.Employee.status == "active").scalar() or 0

    return {
        "total_profiles": total, "active_profiles": active, "templates": templates,
        "by_status": by_status, "by_grade": by_grade,
        "by_division": [{"name": n, "count": c} for n, c in divisions],
        "by_department": [{"name": n, "count": c} for n, c in departments],
        "by_job_family": grouped(models.JobFamily, JP.job_family_id),
        "by_role_family": grouped(models.RoleFamily, JP.role_family_id),
        "competency_distribution": competency_dist,
        "top_competencies": [{"name": n, "count": c} for n, c in top_competencies],
        "outdated_profiles": outdated, "review_cycle_months": int(cfg.get("review_cycle_months", 24)),
        "awaiting_approval": awaiting, "avg_review_age_days": avg_age,
        "career_path_coverage": round(100 * len(with_career) / active, 1) if active else 0,
        "succession_coverage": round(100 * len(with_successor) / len(published_ids), 1) if published_ids else 0,
        "profiles_missing_grade": db.query(func.count(JP.id)).filter(JP.grade_id.is_(None), JP.is_active.is_(True)).scalar() or 0,
        "headcount": headcount, "vacancies": vacancies,
        "missing_profiles": {"positions_without_profile": positions_no_profile, "employees_without_profile": employees_no_profile},
        "open_change_requests": db.query(func.count(models.ChangeRequest.id)).filter(models.ChangeRequest.status == "open").scalar() or 0,
        "skill_gap_distribution": talent.skill_gap_distribution(db),
    }


@router.get("/analytics/dashboard")
def dashboard(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hrbp"))):
    """Organisation-wide counts: HR business partners and above (a scoped manager dashboard follows in a later phase)."""
    return dashboard_data(db)


@router.get("/analytics/duplicates")
def duplicates(db: Session = Depends(get_db), threshold: float = Query(0.82, ge=0.5, le=1.0), user: CurrentUser = Depends(require_role("hr"))):
    return find_duplicates(db, threshold=threshold)


@router.get("/analytics/heatmap")
def heatmap(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hrbp"))):
    """Job family x grade counts for the coverage heat map."""
    rows = (db.query(models.JobFamily.name, models.Grade.code, func.count())
            .join(models.JobProfile, models.JobProfile.job_family_id == models.JobFamily.id)
            .join(models.Grade, models.JobProfile.grade_id == models.Grade.id)
            .filter(models.JobProfile.is_active.is_(True)).group_by(models.JobFamily.name, models.Grade.code).all())
    families: dict[str, dict] = {}
    for family, grade, count in rows:
        entry = families.setdefault(family, {"family": family, "total": 0})
        entry[grade] = count
        entry["total"] += count
    grades = [g.code for g in db.query(models.Grade).order_by(models.Grade.rank)]
    return {"grades": grades, "rows": sorted(families.values(), key=lambda x: -x["total"])[:25]}


# --------------------------------------------------------------- comparison
COMPARE_FIELDS = ["job_title", "job_code", "location", "reports_to", "direct_reports", "mission", "context", "authorities_text",
                  "education_text", "experience_text", "trainings_text", "working_conditions", "performance_standards", "status"]


@router.get("/compare")
def compare(a: int, b: int, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    for pid in (a, b):  # comparing works on working copies, so it needs draft access to both
        prof = db.get(models.JobProfile, pid)
        if prof is not None and not access.can_view_working(db, user, prof):
            raise HTTPException(403, {"code": "use_published", "message": "You may only see the published version of this profile."})
    load = lambda i: (db.query(models.JobProfile).options(
        selectinload(models.JobProfile.profile_competencies).joinedload(models.ProfileCompetency.competency),
        selectinload(models.JobProfile.profile_skills).joinedload(models.ProfileSkill.skill),
        selectinload(models.JobProfile.responsibilities), selectinload(models.JobProfile.kpis),
        selectinload(models.JobProfile.qualifications)).filter_by(id=i).first())
    pa, pb = load(a), load(b)
    if not pa or not pb:
        raise HTTPException(404, "One or both profiles not found")

    def comp_map(p):
        return {pc.competency.name: pc.required_level for pc in p.profile_competencies if pc.competency}

    def skill_map(p):
        return {ps.skill.name: ps.level for ps in p.profile_skills if ps.skill}

    ca, cb, sa, sb = comp_map(pa), comp_map(pb), skill_map(pa), skill_map(pb)
    fields = {f: {"a": getattr(pa, f), "b": getattr(pb, f), "different": str(getattr(pa, f)).strip() != str(getattr(pb, f)).strip()} for f in COMPARE_FIELDS}
    ga, gb = (pa.grade.code if pa.grade else ""), (pb.grade.code if pb.grade else "")
    fields["grade"] = {"a": ga, "b": gb, "different": ga != gb}
    kpa = {k.name: k for k in pa.kpis}
    kpb = {k.name: k for k in pb.kpis}
    return {
        "a": {"id": pa.id, "job_title": pa.job_title}, "b": {"id": pb.id, "job_title": pb.job_title},
        "fields": fields,
        "competencies": {"only_a": sorted(set(ca) - set(cb)), "only_b": sorted(set(cb) - set(ca)),
                         "shared": [{"name": n, "a_level": ca[n], "b_level": cb[n], "different": ca[n] != cb[n]} for n in sorted(set(ca) & set(cb))]},
        "skills": {"only_a": sorted(set(sa) - set(sb)), "only_b": sorted(set(sb) - set(sa)),
                   "shared": [{"name": n, "a_level": sa[n], "b_level": sb[n], "different": sa[n] != sb[n]} for n in sorted(set(sa) & set(sb))]},
        "responsibilities": {"a": [r.text for r in pa.responsibilities], "b": [r.text for r in pb.responsibilities]},
        "kpis": {"only_a": sorted(set(kpa) - set(kpb)), "only_b": sorted(set(kpb) - set(kpa)), "shared": sorted(set(kpa) & set(kpb))},
        "qualifications": {"a": [{"type": q.qual_type, "text": q.text} for q in pa.qualifications], "b": [{"type": q.qual_type, "text": q.text} for q in pb.qualifications]},
    }

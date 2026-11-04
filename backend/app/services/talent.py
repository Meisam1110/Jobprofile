"""Talent matching and skill-gap analysis between employees and job profiles."""
from __future__ import annotations

from collections import Counter

from sqlalchemy.orm import Session, joinedload, selectinload

from .. import models

LEVEL_NUM = {"basic": 2, "intermediate": 3, "advanced": 4, "advance": 4, "expert": 5}


def profile_requirements(profile: models.JobProfile) -> dict[str, dict]:
    """Skills (1-5) plus technical competencies (mapped to 2-5) a profile requires."""
    reqs: dict[str, dict] = {}
    for pc in profile.profile_competencies:
        if pc.competency and pc.competency.comp_type != "Behavioral" and pc.required_level:
            level = LEVEL_NUM.get(pc.required_level.lower())
            if level:
                reqs[pc.competency.name.lower()] = {"name": pc.competency.name, "level": level, "kind": "competency", "requirement": "required"}
    for ps in profile.profile_skills:
        if ps.skill:
            reqs[ps.skill.name.lower()] = {"name": ps.skill.name, "level": ps.level, "kind": "skill", "requirement": ps.requirement}
    return reqs


def employee_skill_map(emp: models.Employee) -> dict[str, int]:
    out = {}
    for s in emp.skills or []:
        try:
            out[str(s.get("name", "")).strip().lower()] = int(s.get("level", 0))
        except (TypeError, ValueError):
            continue
    return out


def gap_analysis(emp: models.Employee, profile: models.JobProfile) -> dict:
    reqs = profile_requirements(profile)
    have = employee_skill_map(emp)
    gaps, met, future = [], [], []
    need_total = got_total = 0
    for key, r in reqs.items():
        current = have.get(key, 0)
        item = {"name": r["name"], "required": r["level"], "current": current, "gap": max(r["level"] - current, 0),
                "kind": r["kind"], "requirement": r["requirement"]}
        if r["requirement"] == "future":
            future.append(item)
            continue
        if r["requirement"] == "required":
            need_total += r["level"]
            got_total += min(current, r["level"])
        (gaps if item["gap"] > 0 else met).append(item)
    gaps.sort(key=lambda g: (-(g["requirement"] == "required"), -g["gap"]))
    coverage = round(100 * got_total / need_total, 1) if need_total else None
    extra = [k for k in have if k not in reqs]
    return {"coverage": coverage, "gaps": gaps, "met": met, "future": future, "extra_skills": extra,
            "has_requirements": bool(reqs)}


def match_employees(db: Session, profile: models.JobProfile, top: int = 20, exclude_incumbents: bool = False) -> list[dict]:
    """Rank active employees by how well their skills cover the profile."""
    query = db.query(models.Employee).options(joinedload(models.Employee.profile)).filter(models.Employee.status == "active")
    results = []
    for emp in query.all():
        if exclude_incumbents and emp.profile_id == profile.id:
            continue
        analysis = gap_analysis(emp, profile)
        if analysis["coverage"] is None:
            continue
        results.append({
            "employee_id": emp.id, "employee_no": emp.employee_no, "full_name": emp.full_name,
            "job_title": emp.job_title, "current_profile": emp.profile.job_title if emp.profile else "",
            "coverage": analysis["coverage"], "gap_count": len(analysis["gaps"]),
            "is_incumbent": emp.profile_id == profile.id,
        })
    results.sort(key=lambda r: -r["coverage"])
    return results[:top]


def skill_gap_distribution(db: Session, limit: int = 15) -> list[dict]:
    """Most common missing skills across employees measured against their current role."""
    counter: Counter = Counter()
    employees = (
        db.query(models.Employee)
        .options(
            selectinload(models.Employee.profile).selectinload(models.JobProfile.profile_competencies).joinedload(models.ProfileCompetency.competency),
            selectinload(models.Employee.profile).selectinload(models.JobProfile.profile_skills).joinedload(models.ProfileSkill.skill),
        )
        .filter(models.Employee.profile_id.isnot(None), models.Employee.status == "active")
        .all()
    )
    for emp in employees:
        if not emp.profile or not emp.skills:
            continue
        for g in gap_analysis(emp, emp.profile)["gaps"]:
            if g["requirement"] == "required":
                counter[g["name"]] += 1
    return [{"name": n, "count": c} for n, c in counter.most_common(limit)]

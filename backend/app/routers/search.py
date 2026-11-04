"""Enterprise search: full-text over every section, competency/skill names,
filters, natural-language queries ("level 3 finance managers") and autocomplete."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from .. import models
from ..database import get_db
from ..security import get_current_user
from ..services.similarity import INDEX

router = APIRouter(prefix="/api", tags=["search"], dependencies=[Depends(get_current_user)])

STATUS_WORDS = {
    "published": "Published", "draft": "Draft", "drafts": "Draft", "archived": "Archived",
    "approved": "Published", "pending": "Under Review",
}
TEXT_COLUMNS = ["job_title", "job_code", "mission", "context", "responsibilities_text", "education_text",
                "experience_text", "location", "reports_to", "trainings_text", "performance_standards"]


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def parse_query(db: Session, q: str) -> tuple[str, dict]:
    """Pull structured filters (grade, status, division) out of a natural-language query."""
    filters: dict = {}
    text = q
    match = re.search(r"\b(?:level|grade)\s*[:=]?\s*(\d[hH]?)\b", text, re.I)
    if match:
        filters["grade"] = match.group(1).upper()
        text = text.replace(match.group(0), " ")
    for word, status in STATUS_WORDS.items():
        pattern = re.compile(rf"\b{word}\b", re.I)
        if pattern.search(text):
            filters["status"] = status
            text = pattern.sub(" ", text)
            break
    for unit in db.query(models.OrgUnit).filter_by(unit_type="division").all():
        for name in {unit.name, unit.code}:
            if name and len(name) >= 2 and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.I):
                filters["division"] = unit.name
                text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " ", text, flags=re.I)
                break
        if "division" in filters:
            break
    text = re.sub(r"\b(roles?|jobs?|profiles?|positions?|in|at|for|the|with|of|all|show|me|find)\b", " ", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip(), filters


@router.get("/search")
def search(
    q: str = Query(..., min_length=1),
    limit: int = Query(25, le=100),
    semantic: bool = False,
    status: str = "",
    grade: str = "",
    division: str = "",
    include_archived: bool = False,
    db: Session = Depends(get_db),
):
    text, parsed = parse_query(db, q)
    status = status or parsed.get("status", "")
    grade = grade or parsed.get("grade", "")
    division = division or parsed.get("division", "")

    base = db.query(models.JobProfile).options(joinedload(models.JobProfile.grade), joinedload(models.JobProfile.division))
    if not include_archived:
        base = base.filter(models.JobProfile.is_active.is_(True))
    if status:
        base = base.filter(models.JobProfile.status == status)
    if grade:
        base = base.join(models.Grade, models.JobProfile.grade_id == models.Grade.id).filter(models.Grade.code == grade)
    if division:
        unit = db.query(models.OrgUnit).filter_by(name=division, unit_type="division").first()
        base = base.filter(models.JobProfile.division_id == (unit.id if unit else -1))

    hits: dict[int, dict] = {}

    def add(p: models.JobProfile, score: int, match: str):
        if p.id not in hits or hits[p.id]["score"] < score:
            hits[p.id] = {"id": p.id, "job_title": p.job_title, "job_code": p.job_code, "location": p.location, "status": p.status,
                          "grade": p.grade.code if p.grade else "", "division": p.division.name if p.division else "",
                          "match": match, "score": score}

    if text:
        like = _like(text)
        for p in base.filter(or_(*[getattr(models.JobProfile, c).ilike(like, escape="\\") for c in TEXT_COLUMNS])).limit(limit * 3).all():
            in_title = text.lower() in p.job_title.lower()
            add(p, 3 if in_title else (2 if text.lower() == (p.job_code or "").lower() else 1), "title" if in_title else "text")
        for p in (base.join(models.ProfileCompetency, models.ProfileCompetency.profile_id == models.JobProfile.id)
                  .join(models.Competency, models.Competency.id == models.ProfileCompetency.competency_id)
                  .filter(models.Competency.name.ilike(like, escape="\\")).limit(limit * 2).all()):
            add(p, 1, "competency")
        for p in (base.join(models.ProfileSkill, models.ProfileSkill.profile_id == models.JobProfile.id)
                  .join(models.Skill, models.Skill.id == models.ProfileSkill.skill_id)
                  .filter(models.Skill.name.ilike(like, escape="\\")).limit(limit * 2).all()):
            add(p, 1, "skill")
        if semantic or len(hits) < 5:
            for pid, score in INDEX.similar(db, text=text, top=limit):
                p = base.filter(models.JobProfile.id == pid).first()
                if p:
                    add(p, 0, f"semantic {score:.2f}")
    else:  # filters only ("level 3 published")
        for p in base.order_by(models.JobProfile.job_title).limit(limit).all():
            add(p, 1, "filter")
    results = sorted(hits.values(), key=lambda h: (-h["score"], h["job_title"]))[:limit]
    return {"query": q, "text": text, "parsed": parsed, "results": results}


@router.get("/search/autocomplete")
def autocomplete(q: str = Query(..., min_length=1), db: Session = Depends(get_db)):
    like = _like(q)
    rows = (
        db.query(models.JobProfile)
        .options(joinedload(models.JobProfile.grade))
        .filter(models.JobProfile.is_active.is_(True),
                or_(models.JobProfile.job_title.ilike(like, escape="\\"), models.JobProfile.job_code.ilike(like, escape="\\")))
        .order_by(models.JobProfile.job_title).limit(10).all()
    )
    return [{"id": p.id, "job_title": p.job_title, "job_code": p.job_code, "grade": p.grade.code if p.grade else ""} for p in rows]

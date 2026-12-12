"""Enterprise search: full-text over every section, competency/skill names,
filters, natural-language queries ("level 3 finance managers") and autocomplete."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from .. import models
from ..database import get_db
from ..security import CurrentUser, get_current_user
from ..services import access, fa
from ..services.similarity import INDEX

router = APIRouter(prefix="/api", tags=["search"], dependencies=[Depends(get_current_user)])

STATUS_WORDS = {
    "published": "Published", "draft": "Draft", "drafts": "Draft", "archived": "Archived",
    "approved": "Published", "pending": "Under Review",
}
TEXT_COLUMNS = ["job_title", "job_title_en", "job_code", "mission", "context", "responsibilities_text", "education_text",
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


def _scoped_search(db: Session, visible: set[int], q: str, text: str, parsed: dict, limit: int, status: str, grade: str, division: str) -> dict:
    """Search for people without draft access: matches the current PUBLISHED content only."""
    needle = fa.norm(text)
    hits = []
    for pid in visible:
        prof = db.get(models.JobProfile, pid)
        snap = access.current_published_version(db, pid) if prof and prof.is_active else None
        if snap is None:
            continue
        d = snap.snapshot
        if (status or parsed.get("status")) not in ("", "Published", None) or (grade or parsed.get("grade")) not in ("", None, d.get("grade_code")):
            continue
        if (division or parsed.get("division")) not in ("", None, d.get("division")):
            continue
        score, match = 1, "filter"
        if needle:
            title, code = fa.norm(d.get("job_title", "") + " " + d.get("job_title_en", "")), fa.norm(d.get("job_code") or "")
            blob = fa.norm(" ".join(str(d.get(f, "")) for f in TEXT_COLUMNS))
            names = fa.norm(" ".join([c["name"] for c in d.get("competencies", [])] + [s["name"] for s in d.get("skills", [])]))
            if needle in title:
                score, match = 3, "title"
            elif needle == code:
                score, match = 2, "code"
            elif needle in blob:
                score, match = 1, "text"
            elif needle in names:
                score, match = 1, "competency"
            else:
                continue
        hits.append({"id": pid, "job_title": d.get("job_title", ""), "job_code": d.get("job_code", ""), "location": d.get("location", ""), "status": "Published",
                     "grade": d.get("grade_code") or "", "division": d.get("division") or "", "match": match, "score": score})
    hits.sort(key=lambda h: (-h["score"], h["job_title"]))
    return {"query": q, "text": text, "parsed": parsed, "results": hits[:limit]}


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
    user: CurrentUser = Depends(get_current_user),
):
    text, parsed = parse_query(db, q)
    status = status or parsed.get("status", "")
    grade = grade or parsed.get("grade", "")
    division = division or parsed.get("division", "")

    visible = access.visible_profile_ids(db, user)  # None = everything; otherwise published profiles inside the user's scope
    if visible is not None:
        return _scoped_search(db, visible, q, text, parsed, limit, status, grade, division)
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
        likes = fa.like_variants(text)
        like = likes[0]
        needle_n = fa.norm(text)
        for p in base.filter(models.JobProfile.search_text.like("%" + needle_n.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", escape="\\")).limit(limit * 3).all():
            in_title = fa.norm(text) in fa.norm(p.job_title + " " + p.job_title_en)
            add(p, 3 if in_title else (2 if text.lower() == (p.job_code or "").lower() else 1), "title" if in_title else "text")
        for p in (base.join(models.ProfileCompetency, models.ProfileCompetency.profile_id == models.JobProfile.id)
                  .join(models.Competency, models.Competency.id == models.ProfileCompetency.competency_id)
                  .filter(or_(*[models.Competency.name.ilike(lk, escape="\\") for lk in likes])).limit(limit * 2).all()):
            add(p, 1, "competency")
        for p in (base.join(models.ProfileSkill, models.ProfileSkill.profile_id == models.JobProfile.id)
                  .join(models.Skill, models.Skill.id == models.ProfileSkill.skill_id)
                  .filter(or_(*[models.Skill.name.ilike(lk, escape="\\") for lk in likes])).limit(limit * 2).all()):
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
def autocomplete(q: str = Query(..., min_length=1), db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    like = _like(q)
    visible = access.visible_profile_ids(db, user)
    rows = (
        db.query(models.JobProfile)
        .options(joinedload(models.JobProfile.grade))
        .filter(models.JobProfile.is_active.is_(True),
                models.JobProfile.search_text.like("%" + fa.norm(q).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", escape="\\"))
        .order_by(models.JobProfile.job_title).limit(60 if visible is not None else 10).all()
    )
    if visible is not None:  # match on the published title / code, not on the working copy
        needle = fa.norm(q)
        out = []
        for pid in sorted(visible):
            snap = access.current_published_version(db, pid)
            d = snap.snapshot if snap else None
            if d and (needle in fa.norm(d.get("job_title", "") + " " + d.get("job_title_en", "")) or needle in fa.norm(d.get("job_code") or "")):
                out.append({"id": pid, "job_title": d.get("job_title", ""), "job_code": d.get("job_code", ""), "grade": d.get("grade_code") or ""})
        return sorted(out, key=lambda x: x["job_title"])[:10]
    return [{"id": p.id, "job_title": p.job_title, "job_code": p.job_code, "grade": p.grade.code if p.grade else ""} for p in rows]

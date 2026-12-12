"""Competency library: browse, maintenance workflow (propose -> review -> approve -> retire / replace), levels, templates."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from .. import models
from ..database import get_db
from ..security import CurrentUser, get_current_user, require_role, write_allowed
from ..services import fa, library, rbac
from ..services import notifications as notif
from ..services.versioning import audit

router = APIRouter(prefix="/api/library", tags=["library"], dependencies=[Depends(get_current_user)])


def _load(db: Session, comp_id: int) -> models.Competency:
    comp = db.query(models.Competency).options(joinedload(models.Competency.levels)).filter_by(id=comp_id).first()
    if not comp:
        raise HTTPException(404, "Competency not found")
    return comp


@router.get("/competencies")
def list_competencies(q: str = "", status: str = "active", comp_type: str = "", category: str = "", family_id: int | None = None, tag: str = "",
                      limit: int = Query(200, le=1000), db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """Search the library. People who author profiles see every state; everybody else only active competencies."""
    query = db.query(models.Competency).options(joinedload(models.Competency.levels)).filter(models.Competency.code != "")
    if not user.at_least("hr"):
        status = "active"
    if status and status != "all":
        query = query.filter(models.Competency.status == status)
    if comp_type:
        query = query.filter(models.Competency.comp_type == comp_type)
    if category:
        query = query.filter(models.Competency.category == category)
    rows = query.order_by(models.Competency.name).all()
    needle = fa.norm(q)
    if needle:
        rows = [c for c in rows if needle in fa.norm(" ".join([c.code, c.name, c.name_fa, c.name_en, c.definition_fa, c.definition_en, " ".join(c.tags or [])]))]
    if tag:
        rows = [c for c in rows if tag in (c.tags or [])]
    if family_id:  # competencies that appear in templates of this job family
        wanted = {i.get("code") for t in db.query(models.CompetencyTemplate).filter_by(job_family_id=family_id).all() for i in (t.items or [])}
        rows = [c for c in rows if c.code in wanted]
    used = library.usage_counts(db)
    return [library.competency_out(c) | {"used_in": used.get(c.id, 0)} for c in rows[:limit]]


@router.get("/competencies/{comp_id}")
def get_competency(comp_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    comp = _load(db, comp_id)
    if comp.status != "active" and not user.at_least("hr"):
        raise HTTPException(404, "Competency not found")
    return library.competency_out(comp, detail=True) | {"used_in": library.usage_counts(db).get(comp.id, 0)}


def _apply(db: Session, comp: models.Competency, p: dict) -> None:
    for field in ("name_fa", "name_en", "definition_fa", "definition_en", "category", "comp_type", "owner"):
        if field in p and p[field] is not None:
            setattr(comp, field, str(p[field]).strip())
    if "tags" in p:
        comp.tags = [str(t).strip() for t in (p["tags"] or []) if str(t).strip()]
    if p.get("name"):
        comp.name = str(p["name"]).strip()
    elif not comp.name:
        comp.name = comp.name_fa or comp.name_en
    if not comp.name:
        raise HTTPException(422, "A name (Persian or English) is required")
    if "levels" in p and p["levels"] is not None:
        try:
            library.set_levels(db, comp, p["levels"])
        except ValueError as exc:
            raise HTTPException(422, str(exc))


@router.post("/competencies", status_code=201)
def propose_competency(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("hr", "manage_library"))):
    write_allowed(user)
    code = str(payload.get("code") or "").strip() or library.next_code(db)
    if db.query(models.Competency).filter_by(code=code).first():
        raise HTTPException(409, f"Code '{code}' already exists")
    comp = models.Competency(code=code, name="", comp_type=str(payload.get("comp_type") or "Technical"), status="proposed", owner=user.username, version=1)
    _apply(db, comp, payload)
    if db.query(models.Competency).filter_by(name=comp.name, comp_type=comp.comp_type).first():
        raise HTTPException(409, "A competency with this name and type already exists")
    db.add(comp)
    audit(db, user.username, "competency_propose", "competency", code)
    db.commit()
    return library.competency_out(comp, detail=True)


@router.put("/competencies/{comp_id}")
def edit_competency(comp_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("hr", "manage_library"))):
    """Proposed / in-review competencies can be edited by authors. An ACTIVE one can only be changed by the final approver
    (OA specialist) or an administrator; that raises its version."""
    write_allowed(user)
    comp = _load(db, comp_id)
    if comp.status == "retired":
        raise HTTPException(409, "A retired competency cannot be edited; propose a replacement")
    if comp.status == "active":
        if not user.at_least("oa"):
            raise HTTPException(403, "Changing an active competency requires the OA specialist or an administrator")
        comp.version += 1
    _apply(db, comp, payload)
    audit(db, user.username, "competency_edit", "competency", comp.code, {"version": comp.version})
    db.commit()
    return library.competency_out(comp, detail=True)


@router.post("/competencies/{comp_id}/{action}")
def competency_action(comp_id: int, action: str, payload: dict = Body(default={}), db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """submit (author) | approve / reject / retire (OA specialist or admin). Retiring may name a replacement; nothing already saved changes."""
    write_allowed(user)
    comp = _load(db, comp_id)
    note = str(payload.get("comment") or "").strip()
    if action == "submit":
        if not user.at_least("hr"):
            raise HTTPException(403, "Requires HR")
        if comp.status != "proposed":
            raise HTTPException(409, "Only a proposed competency can be submitted for review")
        if not comp.levels:
            raise HTTPException(422, "Define at least one level (with its description) before submitting")
        comp.status = "in_review"
        notif.notify_role(db, "oa", "approval_pending", f"Competency '{comp.name}' ({comp.code}) is waiting for library review", None, exclude=user.username)
    elif action in ("approve", "reject", "retire"):
        if not user.at_least("oa"):
            raise HTTPException(403, "Requires the OA specialist or an administrator")
        if action == "approve":
            if comp.status != "in_review":
                raise HTTPException(409, "Only a competency in review can be approved")
            comp.status = "active"
        elif action == "reject":
            if comp.status != "in_review" or not note:
                raise HTTPException(409 if comp.status != "in_review" else 422, "Only a competency in review can be returned, with a reason")
            comp.status = "proposed"
        else:
            if comp.status != "active":
                raise HTTPException(409, "Only an active competency can be retired")
            repl = payload.get("replaced_by_id")
            if repl:
                target = db.get(models.Competency, int(repl))
                if not target or target.id == comp.id or target.status != "active":
                    raise HTTPException(422, "The replacement must be a different, active competency")
                comp.replaced_by_id = target.id
            comp.status = "retired"
    else:
        raise HTTPException(404, "Unknown action")
    audit(db, user.username, f"competency_{action}", "competency", comp.code, {"comment": note})
    db.commit()
    return library.competency_out(comp, detail=True)


@router.get("/competencies/{comp_id}/impact")
def competency_impact(comp_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("hr", "manage_library"))):
    """Profiles that use this competency: look at it before retiring, replacing or merging."""
    _load(db, comp_id)
    return library.impact(db, comp_id)


@router.get("/merge-impact")
def merge_impact(source_id: int, target_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("hr", "manage_library"))):
    _load(db, source_id), _load(db, target_id)
    both = {p["id"] for p in library.impact(db, source_id)["profiles"]} & {p["id"] for p in library.impact(db, target_id)["profiles"]}
    return {"source": library.impact(db, source_id), "target_count": library.impact(db, target_id)["count"], "profiles_with_both": sorted(both)}


@router.post("/seed-starter", status_code=201)
def seed_starter(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    """Load a small, generic starter library (8 competencies with level descriptions in Persian and English). Idempotent."""
    created = library.seed_starter(db, user.username)
    audit(db, user.username, "library_seed", "competency", "", {"created": created})
    db.commit()
    return {"created": created}


# ---------------------------------------------------------------- templates
def _template_out(db: Session, t: models.CompetencyTemplate) -> dict:
    fam = db.get(models.JobFamily, t.job_family_id) if t.job_family_id else None
    return {"id": t.id, "name": t.name, "job_family_id": t.job_family_id, "job_family": fam.name if fam else "", "grade_code": t.grade_code, "items": t.items or []}


@router.get("/templates")
def list_templates(job_family_id: int | None = None, grade_code: str = "", db: Session = Depends(get_db)):
    query = db.query(models.CompetencyTemplate)
    if job_family_id:
        query = query.filter(models.CompetencyTemplate.job_family_id == job_family_id)
    if grade_code:
        query = query.filter(or_(models.CompetencyTemplate.grade_code == grade_code, models.CompetencyTemplate.grade_code == ""))
    return [_template_out(db, t) for t in query.order_by(models.CompetencyTemplate.name).all()]


@router.post("/templates", status_code=201)
def create_template(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("hr", "manage_library"))):
    name = str(payload.get("name", "")).strip()
    if not name:
        raise HTTPException(422, "A name is required")
    if db.query(models.CompetencyTemplate).filter_by(name=name).first():
        raise HTTPException(409, "A template with this name exists")
    items = []
    for it in payload.get("items", []):
        comp = db.query(models.Competency).filter_by(code=str(it.get("code", ""))).first()
        if comp is None or comp.status != "active":
            raise HTTPException(422, f"Competency code '{it.get('code')}' is not an active library competency")
        level = it.get("level", "")
        if level and level not in [l.level for l in comp.levels]:
            raise HTTPException(422, f"'{level}' is not a defined level of {comp.code}")
        items.append({"code": comp.code, "level": level, "importance": it.get("importance", "essential")})
    t = models.CompetencyTemplate(name=name, job_family_id=payload.get("job_family_id") or None, grade_code=str(payload.get("grade_code", "")), items=items, created_by=user.username)
    db.add(t)
    audit(db, user.username, "competency_template", "template", name)
    db.commit()
    return _template_out(db, t)


@router.delete("/templates/{template_id}", status_code=204)
def delete_template(template_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("hr", "manage_library"))):
    t = db.get(models.CompetencyTemplate, template_id)
    if t:
        db.delete(t)
        db.commit()


@router.get("/templates/{template_id}/items")
def template_items(template_id: int, db: Session = Depends(get_db)):
    """The template resolved into profile competency rows (ready to merge into the editor and adjust for the specific job)."""
    t = db.get(models.CompetencyTemplate, template_id)
    if not t:
        raise HTTPException(404, "Template not found")
    out = []
    for it in t.items or []:
        comp = db.query(models.Competency).filter_by(code=it["code"]).first()
        if comp and comp.status == "active":
            out.append({"code": comp.code, "name": comp.name, "comp_type": comp.comp_type, "category": comp.category, "required_level": it.get("level", ""),
                        "importance": it.get("importance", ""), "reason": f"Template: {t.name}", "responsibilities": []})
    return out

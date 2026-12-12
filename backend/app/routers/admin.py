"""Administration: taxonomy & catalogs, custom fields, workflow & evaluation
configuration, webhooks, audit log, backup/restore, review scan, data reset."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from .. import models, schemas
from ..config import settings
from ..database import engine, get_db, migrate
from ..security import ROLES, CurrentUser, get_current_user, require_role, reset_secret_cache, write_allowed
from ..services import ai as ai_service
from ..services import ldapauth
from ..services import notifications as notif
from ..services import rbac, reviews
from ..services import workflow as wf
from ..services.settingsvc import get_setting, seed_reference_data, set_setting
from ..services.similarity import INDEX
from ..services.versioning import audit

APP_VERSION = "2.0.0"
router = APIRouter(prefix="/api", tags=["admin"], dependencies=[Depends(get_current_user)])
COMP_TYPES = ["Technical", "Behavioral", "Leadership", "Digital", "AI", "Future"]
COMP_LEVELS = ["Basic", "Intermediate", "Advanced", "Expert"]


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# ---------------------------------------------------------------- taxonomy
@router.get("/taxonomy")
def taxonomy(db: Session = Depends(get_db)):
    """Everything the UI needs for filters and pickers, in one call."""
    cfg = get_setting(db, "workflow")
    return {
        "grades": [schemas.GradeOut.model_validate(g) for g in db.query(models.Grade).order_by(models.Grade.rank)],
        "divisions": [schemas.OrgUnitOut.model_validate(o) for o in db.query(models.OrgUnit).filter_by(unit_type="division").order_by(models.OrgUnit.name)],
        "departments": [schemas.OrgUnitOut.model_validate(o) for o in db.query(models.OrgUnit).filter_by(unit_type="department").order_by(models.OrgUnit.name)],
        "role_families": [schemas.RoleFamilyOut.model_validate(r) for r in db.query(models.RoleFamily).order_by(models.RoleFamily.name)],
        "job_families": [schemas.JobFamilyOut.model_validate(j) for j in db.query(models.JobFamily).order_by(models.JobFamily.name)],
        "statuses": wf.all_states(cfg),
        "competency_types": COMP_TYPES,
        "competency_levels": COMP_LEVELS,
        "custom_fields": [{"id": c.id, "name": c.name, "label": c.label, "field_type": c.field_type, "options": c.options, "required": c.required,
                          "label_en": c.label_en, "help_fa": c.help_fa, "help_en": c.help_en, "family_ids": c.family_ids or [], "view_role": c.view_role, "edit_role": c.edit_role}
                          for c in db.query(models.CustomFieldDef).order_by(models.CustomFieldDef.sort_order, models.CustomFieldDef.id)],
        "workflow_stages": [s for s in cfg["stages"]],
    }


def _in_use(db: Session, *queries) -> bool:
    return any(q.first() is not None for q in queries)


@router.post("/admin/grades", status_code=201)
def create_grade(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    code = str(payload.get("code", "")).strip()
    if not code:
        raise HTTPException(422, "Grade code is required")
    if db.query(models.Grade).filter_by(code=code).first():
        raise HTTPException(409, "That grade already exists")
    rank = payload.get("rank") or (db.query(func.max(models.Grade.rank)).scalar() or 0) + 1
    db.add(models.Grade(code=code, band=str(payload.get("band", "")), rank=int(rank), description=str(payload.get("description", ""))))
    audit(db, user.username, "create_grade", "grade", code)
    db.commit()
    return {"ok": True}


@router.put("/admin/grades/{grade_id}")
def update_grade(grade_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    g = db.get(models.Grade, grade_id)
    if not g:
        raise HTTPException(404, "Grade not found")
    for field in ("band", "description"):
        if field in payload:
            setattr(g, field, str(payload[field]))
    if "rank" in payload:
        g.rank = int(payload["rank"])
    audit(db, user.username, "update_grade", "grade", g.code)
    db.commit()
    return {"ok": True}


@router.delete("/admin/grades/{grade_id}", status_code=204)
def delete_grade(grade_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    g = db.get(models.Grade, grade_id)
    if not g:
        raise HTTPException(404, "Grade not found")
    if _in_use(db, db.query(models.JobProfile.id).filter_by(grade_id=grade_id)):
        raise HTTPException(409, "Profiles still use this grade")
    db.delete(g)
    audit(db, user.username, "delete_grade", "grade", g.code)
    db.commit()


def _family_routes(path: str, model, label: str, usage_col):
    @router.post(f"/admin/{path}", status_code=201, name=f"create_{path}")
    def create(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
        write_allowed(user)
        name = str(payload.get("name", "")).strip()
        if not name:
            raise HTTPException(422, "Name is required")
        if db.query(model).filter(func.lower(model.name) == name.lower()).first():
            raise HTTPException(409, f"That {label} already exists")
        item = model(name=name)
        if model is models.JobFamily:
            item.role_family_id = payload.get("role_family_id")
        db.add(item)
        audit(db, user.username, f"create_{path}", path, name)
        db.commit()
        return {"id": item.id, "name": item.name}

    @router.put(f"/admin/{path}/{{item_id}}", name=f"update_{path}")
    def update(item_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
        write_allowed(user)
        item = db.get(model, item_id)
        if not item:
            raise HTTPException(404, f"{label.capitalize()} not found")
        if str(payload.get("name", "")).strip():
            clash = db.query(model).filter(func.lower(model.name) == str(payload["name"]).strip().lower(), model.id != item_id).first()
            if clash:
                raise HTTPException(409, f"Another {label} already has that name")
            item.name = str(payload["name"]).strip()
        if model is models.JobFamily and "role_family_id" in payload:
            item.role_family_id = payload["role_family_id"]
        audit(db, user.username, f"update_{path}", path, item_id)
        db.commit()
        INDEX.dirty = True
        return {"ok": True}

    @router.delete(f"/admin/{path}/{{item_id}}", status_code=204, name=f"delete_{path}")
    def delete(item_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
        write_allowed(user)
        item = db.get(model, item_id)
        if not item:
            raise HTTPException(404, f"{label.capitalize()} not found")
        if _in_use(db, db.query(models.JobProfile.id).filter(usage_col == item_id)):
            raise HTTPException(409, f"Profiles still use this {label}")
        if model is models.RoleFamily and _in_use(db, db.query(models.JobFamily.id).filter_by(role_family_id=item_id)):
            raise HTTPException(409, "Job families still belong to this role family")
        db.delete(item)
        audit(db, user.username, f"delete_{path}", path, item_id)
        db.commit()


_family_routes("role-families", models.RoleFamily, "role family", models.JobProfile.role_family_id)
_family_routes("job-families", models.JobFamily, "job family", models.JobProfile.job_family_id)


# ------------------------------------------------- competency / skill catalog
@router.get("/competencies")
def list_competencies(q: str = "", comp_type: str = "", limit: int = Query(50, le=500), page: int = Query(1, ge=1), db: Session = Depends(get_db)):
    query = db.query(models.Competency, func.count(models.ProfileCompetency.id)).outerjoin(models.ProfileCompetency, models.ProfileCompetency.competency_id == models.Competency.id)
    if q:
        query = query.filter(models.Competency.name.ilike(_like(q), escape="\\"))
    if comp_type:
        query = query.filter(models.Competency.comp_type == comp_type)
    total = query.group_by(models.Competency.id).count()
    rows = query.group_by(models.Competency.id).order_by(models.Competency.name).offset((page - 1) * limit).limit(limit).all()
    return {"total": total, "items": [{"id": c.id, "name": c.name, "comp_type": c.comp_type, "category": c.category, "description": c.description, "usage": n} for c, n in rows]}


@router.post("/admin/competencies", status_code=201)
def create_competency(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    name, ctype = str(payload.get("name", "")).strip(), payload.get("comp_type", "Technical")
    if not name:
        raise HTTPException(422, "Name is required")
    if ctype not in COMP_TYPES:
        raise HTTPException(422, f"comp_type must be one of {', '.join(COMP_TYPES)}")
    if db.query(models.Competency).filter(func.lower(models.Competency.name) == name.lower(), models.Competency.comp_type == ctype).first():
        raise HTTPException(409, "That competency already exists")
    c = models.Competency(name=name, comp_type=ctype, category=str(payload.get("category", "")), description=str(payload.get("description", "")))
    db.add(c)
    audit(db, user.username, "create_competency", "competency", name)
    db.commit()
    return {"id": c.id}


@router.put("/admin/competencies/{comp_id}")
def update_competency(comp_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    c = db.get(models.Competency, comp_id)
    if not c:
        raise HTTPException(404, "Competency not found")
    for field in ("name", "category", "description"):
        if field in payload and (field != "name" or str(payload[field]).strip()):
            setattr(c, field, str(payload[field]).strip())
    if "comp_type" in payload:
        if payload["comp_type"] not in COMP_TYPES:
            raise HTTPException(422, f"comp_type must be one of {', '.join(COMP_TYPES)}")
        c.comp_type = payload["comp_type"]
    audit(db, user.username, "update_competency", "competency", comp_id)
    db.commit()
    INDEX.dirty = True
    return {"ok": True}


@router.delete("/admin/competencies/{comp_id}", status_code=204)
def delete_competency(comp_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    c = db.get(models.Competency, comp_id)
    if not c:
        raise HTTPException(404, "Competency not found")
    if _in_use(db, db.query(models.ProfileCompetency.id).filter_by(competency_id=comp_id)):
        raise HTTPException(409, "Profiles still use this competency - merge it into another one instead")
    db.delete(c)
    audit(db, user.username, "delete_competency", "competency", comp_id)
    db.commit()


@router.post("/admin/competencies/merge")
def merge_competencies(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """Fold a duplicate competency into another one; profiles that have both keep the higher level."""
    write_allowed(user)
    src, dst = db.get(models.Competency, payload.get("from_id")), db.get(models.Competency, payload.get("to_id"))
    if not src or not dst or src.id == dst.id:
        raise HTTPException(422, "Choose two different existing competencies")
    order = {l: i for i, l in enumerate(["", "Expected", *COMP_LEVELS])}
    moved = 0
    for pc in db.query(models.ProfileCompetency).filter_by(competency_id=src.id).all():
        existing = db.query(models.ProfileCompetency).filter_by(profile_id=pc.profile_id, competency_id=dst.id).first()
        if existing:
            if order.get(pc.required_level, 0) > order.get(existing.required_level, 0):
                existing.required_level = pc.required_level
            db.delete(pc)
        else:
            pc.competency_id = dst.id
        moved += 1
    db.flush()
    db.delete(src)
    audit(db, user.username, "merge_competency", "competency", src.name, {"into": dst.name, "profiles": moved})
    db.commit()
    INDEX.dirty = True
    return {"merged_profiles": moved}


@router.get("/skills")
def list_skills(q: str = "", limit: int = Query(50, le=500), db: Session = Depends(get_db)):
    query = db.query(models.Skill, func.count(models.ProfileSkill.id)).outerjoin(models.ProfileSkill, models.ProfileSkill.skill_id == models.Skill.id)
    if q:
        query = query.filter(models.Skill.name.ilike(_like(q), escape="\\"))
    rows = query.group_by(models.Skill.id).order_by(models.Skill.name).limit(limit).all()
    return [{"id": s.id, "name": s.name, "category": s.category, "usage": n} for s, n in rows]


@router.post("/admin/skills", status_code=201)
def create_skill(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    name = str(payload.get("name", "")).strip()
    if not name:
        raise HTTPException(422, "Name is required")
    if db.query(models.Skill).filter(func.lower(models.Skill.name) == name.lower()).first():
        raise HTTPException(409, "That skill already exists")
    s = models.Skill(name=name, category=str(payload.get("category", "")))
    db.add(s)
    db.commit()
    return {"id": s.id}


@router.delete("/admin/skills/{skill_id}", status_code=204)
def delete_skill(skill_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    s = db.get(models.Skill, skill_id)
    if not s:
        raise HTTPException(404, "Skill not found")
    if _in_use(db, db.query(models.ProfileSkill.id).filter_by(skill_id=skill_id)):
        raise HTTPException(409, "Profiles still use this skill")
    db.delete(s)
    db.commit()


# ------------------------------------------------------------ custom fields
def _field_extras(db: Session, payload: dict) -> dict:
    """Persian / English labels and help, the job families it applies to, who sees it and who edits it."""
    out: dict = {}
    for k in ("label_en", "help_fa", "help_en"):
        if k in payload:
            out[k] = str(payload[k] or "")[:255]
    if "family_ids" in payload:
        ids = [int(i) for i in (payload["family_ids"] or [])]
        if ids and db.query(models.JobFamily).filter(models.JobFamily.id.in_(ids)).count() != len(set(ids)):
            raise HTTPException(422, "Unknown job family in family_ids")
        out["family_ids"] = ids
    for k in ("view_role", "edit_role"):
        if k in payload:
            if payload[k] not in ROLES:
                raise HTTPException(422, f"{k} must be one of {', '.join(ROLES)}")
            out[k] = payload[k]
    return out


@router.post("/admin/custom-fields", status_code=201)
def create_custom_field(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    import re

    label = str(payload.get("label", "")).strip()
    name = str(payload.get("name") or re.sub(r"[^a-z0-9]+", "_", label.lower())).strip("_")
    ftype = payload.get("field_type", "text")
    if not label or not name:
        raise HTTPException(422, "Label is required")
    if ftype not in ("text", "number", "date", "select", "boolean"):
        raise HTTPException(422, "field_type must be text, number, date, select or boolean")
    if ftype == "select" and not payload.get("options"):
        raise HTTPException(422, "A select field needs at least one option")
    if db.query(models.CustomFieldDef).filter_by(name=name).first():
        raise HTTPException(409, "A field with that key already exists")
    extra = _field_extras(db, payload)
    db.add(models.CustomFieldDef(name=name, label=label, field_type=ftype, options=list(payload.get("options") or []),
                                 required=bool(payload.get("required")), sort_order=int(payload.get("sort_order") or 0),
                                 required_since=models.utcnow() if payload.get("required") else None, **extra))
    audit(db, user.username, "create_custom_field", "custom_field", name)
    db.commit()
    return {"name": name}


@router.put("/admin/custom-fields/{field_id}")
def update_custom_field(field_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    d = db.get(models.CustomFieldDef, field_id)
    if not d:
        raise HTTPException(404, "Field not found")
    if "required" in payload and bool(payload["required"]) and not d.required:
        d.required_since = models.utcnow()  # becoming required applies from each job's next review, not retroactively to published versions
    for field in ("label", "required", "sort_order"):
        if field in payload:
            setattr(d, field, payload[field])
    for k, v in _field_extras(db, payload).items():
        setattr(d, k, v)
    if "options" in payload:
        d.options = list(payload["options"] or [])
    audit(db, user.username, "update_custom_field", "custom_field", d.name)
    db.commit()
    return {"ok": True}


@router.delete("/admin/custom-fields/{field_id}", status_code=204)
def delete_custom_field(field_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    d = db.get(models.CustomFieldDef, field_id)
    if d:
        db.delete(d)  # values already stored on profiles are kept in their JSON
        audit(db, user.username, "delete_custom_field", "custom_field", d.name)
        db.commit()


# --------------------------------------------------- workflow / evaluation
@router.get("/admin/workflow")
def get_workflow(db: Session = Depends(get_db)):
    return get_setting(db, "workflow")


@router.put("/admin/workflow")
def put_workflow(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    current = get_setting(db, "workflow")
    names = [s["name"] for s in current["stages"]]
    stages = []
    for stage in payload.get("stages", []):
        if stage.get("name") not in names:
            raise HTTPException(422, f"Unknown stage '{stage.get('name')}'")
        if stage.get("role") not in ROLES:
            raise HTTPException(422, f"Role for '{stage['name']}' must be one of {', '.join(ROLES)}")
        stages.append({"name": stage["name"], "enabled": bool(stage.get("enabled", True)), "role": stage["role"]})
    if sorted(s["name"] for s in stages) != sorted(names):
        raise HTTPException(422, "All stages must be present (stage names and order are fixed)")
    stages.sort(key=lambda s: names.index(s["name"]))
    months = int(payload.get("review_cycle_months", current.get("review_cycle_months", 24)))
    if not 1 <= months <= 120:
        raise HTTPException(422, "Review cycle must be between 1 and 120 months")
    busy = db.query(models.JobProfile.status).filter(models.JobProfile.status.in_([s["name"] for s in stages if not s["enabled"]])).first()
    translation_policy = payload.get("translation_policy", current.get("translation_policy", "optional"))
    if translation_policy not in ("optional", "required"):
        raise HTTPException(422, "translation_policy must be 'optional' or 'required'")
    final_role = payload.get("final_approval_role", current.get("final_approval_role", "oa"))
    if final_role not in wf.FINAL_ROLES:
        raise HTTPException(422, f"Final approval role must be one of {', '.join(wf.FINAL_ROLES)}")
    cfg = {"stages": stages, "review_cycle_months": months,
           "require_signature_on_publish": bool(payload.get("require_signature_on_publish", True)),
           "translation_policy": translation_policy, "final_approval_role": final_role,
           "final_approval_strict": bool(payload.get("final_approval_strict", current.get("final_approval_strict", True)))}
    set_setting(db, "workflow", cfg)
    audit(db, user.username, "update_workflow", "settings", "workflow")
    db.commit()
    return {**cfg, "warning": "Some profiles are waiting in a stage you disabled; they can still be approved or rejected." if busy else None}


@router.get("/admin/evaluation")
def get_evaluation_scale(db: Session = Depends(get_db)):
    return get_setting(db, "evaluation")


@router.put("/admin/evaluation")
def put_evaluation_scale(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    factors, bands = payload.get("factors", []), payload.get("bands", [])
    if not factors or any(not f.get("key") or float(f.get("weight", 0)) <= 0 for f in factors):
        raise HTTPException(422, "Each factor needs a key and a positive weight")
    grades = {g.code for g in db.query(models.Grade)}
    if not bands or any(b.get("grade") not in grades for b in bands):
        raise HTTPException(422, "Every band must map to an existing grade")
    set_setting(db, "evaluation", {"factors": [{"key": f["key"], "label": f.get("label", f["key"]), "weight": float(f["weight"])} for f in factors],
                                   "bands": sorted(({"max": float(b["max"]), "grade": b["grade"]} for b in bands), key=lambda b: b["max"])})
    audit(db, user.username, "update_evaluation_scale", "settings", "evaluation")
    db.commit()
    return get_setting(db, "evaluation")


@router.get("/admin/branding")
def get_branding(db: Session = Depends(get_db)):
    return get_setting(db, "branding")


@router.put("/admin/branding")
def put_branding(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    set_setting(db, "branding", {"org_name": str(payload.get("org_name", "")).strip()[:80]})
    audit(db, user.username, "update_branding", "settings", "branding")
    db.commit()
    return get_setting(db, "branding")


# ---------------------------------------------------------------- webhooks
def _hook_out(h: models.Webhook) -> dict:
    return {"id": h.id, "name": h.name, "url": h.url, "events": h.events, "is_active": h.is_active, "has_secret": bool(h.secret),
            "last_status": h.last_status, "last_attempt": h.last_attempt}


@router.get("/admin/webhooks")
def list_webhooks(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    return {"events": notif.EVENTS, "items": [_hook_out(h) for h in db.query(models.Webhook).order_by(models.Webhook.id)]}


@router.post("/admin/webhooks", status_code=201)
def create_webhook(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    url = str(payload.get("url", "")).strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(422, "The URL must start with http:// or https://")
    events = [e for e in payload.get("events", []) if e in notif.EVENTS]
    h = models.Webhook(name=str(payload.get("name") or url)[:128], url=url, events=events, secret=str(payload.get("secret", "")))
    db.add(h)
    audit(db, user.username, "create_webhook", "webhook", h.name)
    db.commit()
    return _hook_out(h)


@router.delete("/admin/webhooks/{hook_id}", status_code=204)
def delete_webhook(hook_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    h = db.get(models.Webhook, hook_id)
    if h:
        db.delete(h)
        audit(db, user.username, "delete_webhook", "webhook", h.name)
        db.commit()


@router.post("/admin/webhooks/{hook_id}/test")
def test_webhook(hook_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    h = db.get(models.Webhook, hook_id)
    if not h:
        raise HTTPException(404, "Webhook not found")
    notif._post_webhook(h.id, h.url, h.secret, "test", f"Test message from {settings.app_name}", {"by": user.username})
    db.refresh(h)
    return _hook_out(h)


# ------------------------------------------------------------------- audit
@router.get("/admin/audit")
def audit_logs(actor: str = "", action: str = "", q: str = "", page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
               db: Session = Depends(get_db), user: CurrentUser = Depends(rbac.require("admin", "view_audit"))):
    query = db.query(models.AuditLog)
    if actor:
        query = query.filter(models.AuditLog.actor == actor)
    if action:
        query = query.filter(models.AuditLog.action.ilike(_like(action), escape="\\"))
    if q:
        query = query.filter(or_(models.AuditLog.entity.ilike(_like(q), escape="\\"), models.AuditLog.entity_id == q))
    total = query.count()
    rows = query.order_by(models.AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return {"total": total, "items": [{"id": r.id, "actor": r.actor, "action": r.action, "entity": r.entity, "entity_id": r.entity_id,
                                       "detail": r.detail, "created_at": r.created_at} for r in rows]}


# --------------------------------------------------------- housekeeping
@router.post("/admin/review-scan")
def review_scan(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    result = reviews.run_review_scan(db)
    audit(db, user.username, "review_scan", "system", "", result)
    db.commit()
    return result


@router.post("/admin/ldap/test")
def ldap_test(payload: dict = Body(default={}), user: CurrentUser = Depends(require_role("admin"))):
    """Check the Active Directory connection; optionally show the role a given user would receive."""
    return ldapauth.diagnose(str(payload.get("username", "")).strip())


@router.get("/admin/system")
def system_info(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    count = lambda m: db.query(func.count(m.id)).scalar()
    return {
        "version": APP_VERSION, "database": settings.database_url.split(":", 1)[0].split("+")[0],
        "ai_configured": ai_service.anthropic_available(), "ai_model": settings.anthropic_model if ai_service.anthropic_available() else None,
        "smtp_configured": bool(settings.smtp_host), "sso_enabled": bool(settings.oidc_issuer),
        "ldap_enabled": ldapauth.enabled(), "ldap_server": settings.ldap_url.split("://", 1)[-1] if settings.ldap_url else "",
        "ldap_default_role": settings.ldap_default_role, "ldap_group_mappings": len(json.loads(settings.ldap_group_map or "{}")),
        "scan_interval_hours": settings.scan_interval_hours, "last_scan": reviews.last_run,
        "counts": {"profiles": count(models.JobProfile), "employees": count(models.Employee), "positions": count(models.Position),
                   "users": count(models.User), "competencies": count(models.Competency), "audit_entries": count(models.AuditLog)},
    }


# -------------------------------------------------------- backup / restore
def _sqlite_file() -> Path:
    if not settings.database_url.startswith("sqlite:///"):
        raise HTTPException(400, "Backup/restore through the app supports SQLite. For PostgreSQL use pg_dump / pg_restore.")
    return Path(settings.database_url.replace("sqlite:///", "", 1))


@router.get("/admin/backup")
def backup(user: CurrentUser = Depends(require_role("admin")), db: Session = Depends(get_db)):
    """A consistent copy of the whole database (profiles, people, users, settings)."""
    path = _sqlite_file()
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    try:
        src, dst = sqlite3.connect(path), sqlite3.connect(tmp.name)
        src.backup(dst)
        src.close()
        dst.close()
        data = Path(tmp.name).read_bytes()
    finally:
        os.unlink(tmp.name)
    audit(db, user.username, "backup", "system", "")
    db.commit()
    stamp = models.utcnow().strftime("%Y%m%d-%H%M")
    return Response(data, media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="jobprofile-backup-{stamp}.db"'})


@router.post("/admin/restore")
async def restore(file: UploadFile = File(...), user: CurrentUser = Depends(require_role("admin")), db: Session = Depends(get_db)):
    """Replace the database with an uploaded backup. The current database is saved first."""
    path = _sqlite_file()
    content = await file.read()
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.write(content)
    tmp.close()
    try:
        try:
            check = sqlite3.connect(tmp.name)
            ok = check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            tables = {r[0] for r in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            check.close()
        except sqlite3.DatabaseError:
            raise HTTPException(422, "That file is not a valid SQLite database")
        if not ok or not {"job_profiles", "users", "settings"} <= tables:
            raise HTTPException(422, "That file is not a Job Profile backup")
        keep_dir = path.parent / "backups"
        keep_dir.mkdir(exist_ok=True)
        pre = keep_dir / f"pre-restore-{models.utcnow():%Y%m%d-%H%M%S}.db"
        db.close()
        engine.dispose()
        src, dst = sqlite3.connect(path), sqlite3.connect(pre)
        src.backup(dst)
        src.close()
        dst.close()
        restored, live = sqlite3.connect(tmp.name), sqlite3.connect(path)
        restored.backup(live)
        restored.close()
        live.close()
    finally:
        os.unlink(tmp.name)
    engine.dispose()
    reset_secret_cache()
    migrate()
    INDEX.dirty = True
    from ..database import SessionLocal

    session = SessionLocal()
    try:
        audit(session, user.username, "restore", "system", file.filename or "")
        session.commit()
    finally:
        session.close()
    return {"restored": True, "previous_database_saved_as": str(pre)}


# ------------------------------------------------------------- data reset
RESET_PHRASE = "DELETE ALL DATA"


@router.post("/admin/reset-data")
def reset_data(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("admin"))):
    """Remove every profile, employee, position, org unit, competency and skill.

    Kept: user accounts, API keys, settings, grades, custom-field definitions, webhooks and the audit log."""
    if payload.get("confirm") != RESET_PHRASE:
        raise HTTPException(422, f"Type {RESET_PHRASE} to confirm")
    M = models
    for model in (M.ProfilePresence, M.Assignment, M.SuccessionEntry, M.Position, M.ChangeRequest, M.WorkflowEvent, M.ProfileVersion, M.Attachment, M.ProfileTranslation,
                  M.LearningItem, M.Qualification, M.ProfileSkill, M.ProfileCompetency, M.ProfileKPI, M.Responsibility, M.CareerPath):
        db.query(model).delete()
    db.query(M.User).update({"employee_id": None})
    db.query(M.Employee).update({"manager_id": None, "profile_id": None, "aspiration_profile_id": None})
    db.query(M.Employee).delete()
    db.query(M.Notification).delete()
    db.query(M.JobProfile).delete()
    for model in (M.Competency, M.Skill, M.JobFamily, M.RoleFamily):
        db.query(model).delete()
    db.query(M.OrgUnit).update({"parent_id": None})
    db.query(M.OrgUnit).delete()
    audit(db, user.username, "reset_data", "system", "", {"confirmed": True})
    db.commit()
    INDEX.dirty = True
    return {"reset": True}


# ----------------------------------------------------------------- glossary
@router.get("/glossary")
def list_glossary(q: str = "", db: Session = Depends(get_db)):
    query = db.query(models.GlossaryTerm)
    if q:
        like = f"%{q}%"
        query = query.filter(or_(models.GlossaryTerm.fa.ilike(like), models.GlossaryTerm.en.ilike(like)))
    return [{"id": g.id, "fa": g.fa, "en": g.en, "kind": g.kind, "note": g.note} for g in query.order_by(models.GlossaryTerm.fa).limit(500).all()]


@router.post("/glossary", status_code=201)
def add_glossary(payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    fa, en = str(payload.get("fa", "")).strip(), str(payload.get("en", "")).strip()
    if not fa or not en:
        raise HTTPException(422, "Both the Persian and the English term are required")
    if db.query(models.GlossaryTerm).filter_by(fa=fa, en=en).first():
        raise HTTPException(409, "That pair already exists")
    kind = payload.get("kind", "term") if payload.get("kind") in ("job_title", "term", "competency") else "term"
    g = models.GlossaryTerm(fa=fa, en=en, kind=kind, note=str(payload.get("note", ""))[:255])
    db.add(g)
    audit(db, user.username, "glossary_add", "glossary", fa)
    db.commit()
    return {"id": g.id, "fa": g.fa, "en": g.en, "kind": g.kind, "note": g.note}


@router.delete("/glossary/{term_id}", status_code=204)
def delete_glossary(term_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    g = db.get(models.GlossaryTerm, term_id)
    if g:
        db.delete(g)
        audit(db, user.username, "glossary_delete", "glossary", term_id)
        db.commit()


@router.get("/admin/ai-usage")
def ai_usage(username: str = "", operation: str = "", page: int = Query(1, ge=1), page_size: int = Query(50, le=200), db: Session = Depends(get_db),
             user: CurrentUser = Depends(get_current_user)):
    """Who used which AI operation, with which model and when. Contains no prompts or personal text."""
    if not (user.at_least("admin") or user.role == "auditor"):
        raise HTTPException(403, "Requires an administrator or auditor")
    query = db.query(models.AIUsage)
    if username:
        query = query.filter(models.AIUsage.username == username)
    if operation:
        query = query.filter(models.AIUsage.operation.like(f"{operation}%"))
    total = query.count()
    rows = query.order_by(models.AIUsage.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return {"total": total, "items": [{"id": r.id, "username": r.username, "operation": r.operation, "provider": r.provider, "model": r.model, "profile_id": r.profile_id,
                                       "input_chars": r.input_chars, "output_chars": r.output_chars, "created_at": r.created_at} for r in rows]}

"""Job profile CRUD, quality gate, versions, bulk actions, career paths,
translations, change requests, job evaluation and the approval workflow."""
from __future__ import annotations

import json
from datetime import timedelta

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import or_, text
from sqlalchemy.orm import Session, joinedload, selectinload

from .. import models, schemas
from ..database import get_db
from ..security import CurrentUser, get_current_user, require_role, write_allowed
from ..services import access, fa, translations
from ..services import periodic, wfengine
from ..services import ai as ai_service
from ..services import notifications as notif
from ..services import workflow as wf
from ..services.profilesvc import (
    SCALAR_FIELDS,
    TEXT_FIELDS,
    apply_children,
    check_custom_field_edit,
    apply_scalars,
    completeness,
    diff_snapshots,
    ensure_unique_job_code,
    generate_job_code,
    mask_custom_fields,
    resolve_taxonomy,
    serialize_profile,
    validate_custom_fields,
)
from ..services.merge import changed_paths, merge3
from ..services.settingsvc import get_setting
from ..services.similarity import INDEX, check_title
from ..services.versioning import audit, content_hash, snapshot

router = APIRouter(prefix="/api/profiles", tags=["profiles"], dependencies=[Depends(get_current_user)])

LIST_OPTIONS = [
    joinedload(models.JobProfile.grade),
    joinedload(models.JobProfile.role_family),
    joinedload(models.JobProfile.job_family),
    joinedload(models.JobProfile.division),
    joinedload(models.JobProfile.department),
]
DETAIL_OPTIONS = LIST_OPTIONS + [
    selectinload(models.JobProfile.responsibilities),
    selectinload(models.JobProfile.kpis),
    selectinload(models.JobProfile.profile_competencies).joinedload(models.ProfileCompetency.competency),
    selectinload(models.JobProfile.profile_skills).joinedload(models.ProfileSkill.skill),
    selectinload(models.JobProfile.qualifications),
    selectinload(models.JobProfile.learning_items),
    selectinload(models.JobProfile.translations),
    selectinload(models.JobProfile.workflow_events),
]


def lock_profile(db: Session, profile_id: int) -> None:
    """Serialise concurrent writers of one profile.

    PostgreSQL: a row lock (SELECT ... FOR UPDATE). SQLite has one writer at a time, but a transaction that first READS and
    later tries to WRITE fails with "database is locked" if somebody committed in between; so end the read snapshot that
    authentication started and take the write lock right away (waiting up to the busy timeout for the other writer).
    Without this, two simultaneous saves could both pass the version check and the second would overwrite the first."""
    if db.get_bind().dialect.name == "sqlite":
        db.commit()
        db.execute(text("UPDATE job_profiles SET id = id WHERE id = :i"), {"i": profile_id})
    else:
        db.query(models.JobProfile.id).filter(models.JobProfile.id == profile_id).with_for_update().first()


def load_profile(db: Session, profile_id: int) -> models.JobProfile:
    profile = db.query(models.JobProfile).options(*DETAIL_OPTIONS).filter(models.JobProfile.id == profile_id).first()
    if not profile:
        raise HTTPException(404, "Job profile not found")
    return profile


def detail(profile: models.JobProfile) -> schemas.ProfileDetail:
    out = schemas.ProfileDetail.model_validate(profile)
    out.languages = sorted(t.language for t in profile.translations)
    return out


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _validate(data: dict) -> schemas.ProfileCreate:
    try:
        return schemas.ProfileCreate.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(422, json.loads(exc.json()))


def _user_exists(db: Session, username: str) -> bool:
    return db.query(models.User.id).filter_by(username=username).first() is not None


def _notify_owner(db: Session, profile: models.JobProfile, notif_type: str, message: str, exclude: str | None = None) -> None:
    if profile.created_by and profile.created_by != exclude and _user_exists(db, profile.created_by):
        notif.notify(db, [profile.created_by], notif_type, message, profile.id)


# --------------------------------------------------------- record-level access
def require_working(db: Session, user: CurrentUser, profile: models.JobProfile) -> None:
    """Drafts, proposals and profiles in review are visible to HR and above, the author and the approvers of the current stage."""
    if not access.can_view_working(db, user, profile):
        raise HTTPException(403, {"code": "use_published", "message": "You may only see the published version of this profile."})


def _lookup(db: Session, model, name):
    return db.query(model).filter_by(name=name).first() if name else None


def summary_from_snapshot(db: Session, profile: models.JobProfile, snap: models.ProfileVersion) -> schemas.ProfileSummary:
    """Summary of the CURRENT PUBLISHED version (what people without draft access may see), never the working copy."""
    d = snap.snapshot
    grade = db.query(models.Grade).filter_by(code=d.get("grade_code")).first() if d.get("grade_code") else None
    division = db.query(models.OrgUnit).filter_by(name=d.get("division"), unit_type="division").first() if d.get("division") else None
    department = db.query(models.OrgUnit).filter_by(name=d.get("department"), unit_type="department").first() if d.get("department") else None
    return schemas.ProfileSummary(
        id=profile.id, job_title=d.get("job_title", ""), job_code=d.get("job_code", ""), location=d.get("location", ""),
        reports_to=d.get("reports_to", ""), direct_reports=d.get("direct_reports") or 0, status="Published", is_active=profile.is_active,
        is_template=False, version=snap.version_no, updated_at=snap.effective_date or snap.created_at, approved_date=snap.effective_date,
        grade=grade, role_family=_lookup(db, models.RoleFamily, d.get("role_family")), job_family=_lookup(db, models.JobFamily, d.get("job_family")),
        division=division, department=department)


def published_view(db: Session, profile: models.JobProfile, snap: models.ProfileVersion, user_role: str = "employee") -> dict:
    content = {k: v for k, v in snap.snapshot.items() if k != "_translations"}
    content["custom_fields"] = mask_custom_fields(db, user_role, content.get("custom_fields") or {})
    return {"id": profile.id, "version_no": snap.version_no, "effective_date": snap.effective_date, "published_by": snap.published_by,
            "status": "Published", "content": content, "translations": snap.snapshot.get("_translations", {}),
            "pending_versions": [{"version_no": v.version_no, "effective_date": v.effective_date}
                                 for v in access.pending_published_versions(db, profile.id)]}


def guard_working(profile_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)) -> None:
    profile = db.get(models.JobProfile, profile_id)
    if profile is None:
        raise HTTPException(404, "Job profile not found")
    require_working(db, user, profile)


def guard_visible(profile_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)) -> None:
    """Working copy OR the current published version: enough to suggest a change."""
    profile = db.get(models.JobProfile, profile_id)
    if profile is None or not (access.can_view_working(db, user, profile) or access.can_view_published(db, user, profile_id)):
        raise HTTPException(404, "Job profile not found")


def _scoped_list(db, user, visible, q, status, grade, division, department, role_family, job_family, sort, desc, page, page_size) -> dict:
    """Listing for people without draft access: filters, search and sorting run on the CURRENT PUBLISHED content,
    never on the working copy (otherwise searching for an unapproved word would reveal it)."""
    rows = db.query(models.JobProfile).options(*LIST_OPTIONS).filter(models.JobProfile.id.in_(visible or {-1}), models.JobProfile.is_active.is_(True)).all()
    needle = fa.norm((q or "").strip())
    out = []
    for prof in rows:
        snap = access.current_published_version(db, prof.id)
        if snap is None:
            continue
        d = snap.snapshot
        if status and status != "Published":
            continue
        if grade and d.get("grade_code") != grade or division and d.get("division") != division or department and d.get("department") != department:
            continue
        if role_family and d.get("role_family") != role_family or job_family and d.get("job_family") != job_family:
            continue
        if needle and not any(needle in fa.norm(str(d.get(f, ""))) for f in ("job_title", "job_title_en", "job_code", "mission", "location", "reports_to")):
            continue
        out.append(summary_from_snapshot(db, prof, snap))
    keys = {"job_title": lambda s: s.job_title.lower(), "job_code": lambda s: s.job_code, "updated_at": lambda s: s.updated_at, "version": lambda s: s.version,
            "approved_date": lambda s: s.approved_date or s.updated_at, "status": lambda s: s.status, "grade": lambda s: s.grade.code if s.grade else ""}
    out.sort(key=keys.get(sort, keys["job_title"]), reverse=desc)
    total = len(out)
    return {"total": total, "page": page, "page_size": page_size, "items": out[(page - 1) * page_size: page * page_size]}


# ------------------------------------------------------------------- list
@router.get("", response_model=schemas.PagedProfiles)
def list_profiles(
    db: Session = Depends(get_db),
    q: str = "",
    status: str = "",
    grade: str = "",
    division: str = "",
    department: str = "",
    role_family: str = "",
    job_family: str = "",
    active: bool | None = None,
    template: bool | None = None,
    owner: str = "",
    sort: str = "job_title",
    desc: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    user: CurrentUser = Depends(get_current_user),
):
    visible = access.visible_profile_ids(db, user)  # None = everything
    if visible is not None:
        return _scoped_list(db, user, visible, q, status, grade, division, department, role_family, job_family, sort, desc, page, page_size)
    query = db.query(models.JobProfile).options(*LIST_OPTIONS)
    if q:
        query = query.filter(models.JobProfile.search_text.like(f"%{_escape_like(fa.norm(q))}%", escape="\\"))
    if status:
        query = query.filter(models.JobProfile.status == status)
    if active is not None:
        query = query.filter(models.JobProfile.is_active.is_(active))
    if template is not None:
        query = query.filter(models.JobProfile.is_template.is_(template))
    if owner:
        query = query.filter(models.JobProfile.created_by == owner)
    if grade:
        query = query.join(models.Grade, models.JobProfile.grade_id == models.Grade.id).filter(models.Grade.code == grade)
    if division:
        unit = db.query(models.OrgUnit).filter_by(name=division, unit_type="division").first()
        query = query.filter(models.JobProfile.division_id == (unit.id if unit else -1))
    if department:
        unit = db.query(models.OrgUnit).filter_by(name=department, unit_type="department").first()
        query = query.filter(models.JobProfile.department_id == (unit.id if unit else -1))
    if role_family:
        rf = db.query(models.RoleFamily).filter_by(name=role_family).first()
        query = query.filter(models.JobProfile.role_family_id == (rf.id if rf else -1))
    if job_family:
        jf = db.query(models.JobFamily).filter_by(name=job_family).first()
        query = query.filter(models.JobProfile.job_family_id == (jf.id if jf else -1))
    total = query.count()
    columns = {"job_title": models.JobProfile.job_title, "job_code": models.JobProfile.job_code,
               "updated_at": models.JobProfile.updated_at, "status": models.JobProfile.status,
               "grade": models.JobProfile.grade_id, "version": models.JobProfile.version,
               "approved_date": models.JobProfile.approved_date}
    column = columns.get(sort, models.JobProfile.job_title)
    items = query.order_by(column.desc() if desc else column.asc(), models.JobProfile.id).offset((page - 1) * page_size).limit(page_size).all()
    return {"total": total, "page": page, "page_size": page_size, "items": items}


@router.get("/check-title")
def check_profile_title(title: str, exclude_id: int | None = None, db: Session = Depends(get_db)):
    """Duplicate guard: exact and near-duplicate titles already in the library."""
    return check_title(db, title, exclude_id)


# ------------------------------------------------------------------ create
@router.post("", response_model=schemas.ProfileDetail, status_code=201)
def create_profile(
    data: schemas.ProfileCreate,
    allow_duplicate: bool = False,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_role("hr")),
):
    write_allowed(user)
    dup = check_title(db, data.job_title)
    if dup["exact"] and not allow_duplicate:
        raise HTTPException(409, {"message": "A profile with this title already exists", "duplicates": dup["exact"]})
    profile = models.JobProfile(job_title=data.job_title, created_by=user.username, updated_by=user.username, owner=data.owner or user.username, version=0)
    db.add(profile)
    apply_scalars(profile, data)
    profile.custom_fields = validate_custom_fields(db, data.custom_fields)
    resolve_taxonomy(db, profile, data)
    if data.job_code:
        ensure_unique_job_code(db, data.job_code)
        profile.job_code = data.job_code
    else:
        profile.job_code = generate_job_code(db, data.division)
    db.flush()
    apply_children(db, profile, data)
    db.flush()
    snapshot(db, profile, user.username, "Created")
    audit(db, user.username, "create", "profile", profile.id, {"title": profile.job_title})
    notif.emit_event(db, "profile.created", f"'{profile.job_title}' was created by {user.username}", {"id": profile.id})
    db.commit()
    INDEX.dirty = True
    return detail(load_profile(db, profile.id))


@router.get("/{profile_id}", response_model=schemas.ProfileDetail)
def get_profile(profile_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    profile = load_profile(db, profile_id)
    require_working(db, user, profile)
    out = detail(profile)
    out.custom_fields = mask_custom_fields(db, user.role, out.custom_fields)
    return out


@router.get("/{profile_id}/published")
def get_published(profile_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """The current published version (read-only) - what employees, managers and HR business partners see."""
    profile = load_profile(db, profile_id)
    snap = access.can_view_published(db, user, profile_id)
    if snap is None:
        raise HTTPException(404, "Job profile not found")  # same answer for 'does not exist' and 'not yours' (no information leak)
    return published_view(db, profile, snap, user.role)


@router.get("/{profile_id}/validate", dependencies=[Depends(guard_working)])
def validate_profile(profile_id: int, db: Session = Depends(get_db)):
    """Quality gate: what blocks submission and what is only a warning."""
    return completeness(db, load_profile(db, profile_id))


# ------------------------------------------------------------------ update
@router.put("/{profile_id}", response_model=schemas.ProfileDetail)
def update_profile(
    profile_id: int,
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_role("hr")),
):
    """Partial update: keys that are omitted keep their current value; child
    lists (responsibilities, kpis, ...) are replaced only when provided."""
    write_allowed(user)
    lock_profile(db, profile_id)
    profile = load_profile(db, profile_id)
    if profile.status == "Archived":
        raise HTTPException(409, "Archived profiles cannot be edited - restore it first")
    before = serialize_profile(profile)
    note = str(payload.get("change_note") or "Updated")
    reapproval = bool(payload.get("reapproval", True))
    incoming = {k: v for k, v in payload.items() if k in schemas.ProfileCreate.model_fields}
    merge_info = None
    base_version = payload.get("base_version")
    if base_version is not None and int(base_version) < (profile.version or 0):
        # Somebody saved since this editor loaded the profile: 3-way merge instead of overwriting.
        base_row = db.query(models.ProfileVersion).filter_by(profile_id=profile.id, version_no=int(base_version)).first()
        if base_row is None:
            raise HTTPException(409, {"code": "stale", "message": "This profile was changed by someone else. Reload it and apply your changes again.",
                                      "current_version": profile.version})
        dump = lambda d: _validate(d).model_dump(mode="json")
        base_d, cur_d = dump(base_row.snapshot), dump(before)
        mine_d = dump({**base_d, **incoming})
        merged_d, conflicts = merge3(base_d, cur_d, mine_d)
        others = [r.changed_by for r in db.query(models.ProfileVersion).filter(models.ProfileVersion.profile_id == profile.id,
                  models.ProfileVersion.version_no > int(base_version)).order_by(models.ProfileVersion.version_no).all()]
        others = [o for o in dict.fromkeys(others) if o]
        names_by_user = {u.username: (u.full_name or u.username) for u in db.query(models.User).filter(models.User.username.in_(others)).all()} if others else {}
        other_names = [names_by_user.get(o, o) for o in others]
        if conflicts:
            raise HTTPException(409, {"code": "conflict", "current_version": profile.version, "changed_by": others, "changed_by_names": other_names,
                                      "message": f"{', '.join(other_names) or 'Someone'} changed the same fields while you were editing.",
                                      "conflicts": conflicts, "merged": merged_d})
        merge_info = {"from_version": int(base_version), "to_version": profile.version, "changed_by": others, "changed_by_names": other_names,
                      "their_fields": changed_paths(base_d, cur_d)}
        note = f"{note} (merged with changes by {', '.join(others) or 'a colleague'})"
        merged = {**before, **merged_d}
    else:
        merged = {**before, **incoming}
    data = _validate(merged)
    if data.job_code and data.job_code != profile.job_code:
        ensure_unique_job_code(db, data.job_code, exclude_id=profile.id)
    apply_scalars(profile, data)
    if data.job_code:
        profile.job_code = data.job_code
    check_custom_field_edit(db, user.role, before.get("custom_fields") or {}, data.custom_fields)
    profile.custom_fields = validate_custom_fields(db, data.custom_fields)
    resolve_taxonomy(db, profile, data)
    apply_children(db, profile, data)
    profile.updated_by = user.username

    stages = wf.all_stages(get_setting(db, "workflow"))
    restarted = None
    if profile.status == wfengine.IN_APPROVAL:
        wfengine.cancel_for_edit(db, profile, user)
        restarted = "Edited during approval - the approval request was withdrawn"
    elif profile.status in stages:
        restarted = f"Edited during review ('{profile.status}') - review restarted"
    elif profile.status == "Published" and reapproval:
        restarted = "Edited after publication - re-approval required"
    if restarted:
        db.add(models.WorkflowEvent(profile_id=profile.id, event_type="edit", from_state=profile.status, to_state="Draft",
                                    actor=user.username, actor_role=user.role, comment=restarted))
        profile.status = "Draft"
    db.flush()
    snapshot(db, profile, user.username, note)  # also refreshes relationship objects

    after = serialize_profile(profile)
    if before["grade_code"] != after["grade_code"]:
        msg = f"Grade of '{profile.job_title}' changed from {before['grade_code'] or 'none'} to {after['grade_code'] or 'none'} by {user.username}"
        notif.notify_role(db, "hr", "grade_changed", msg, profile.id, exclude=user.username)
        _notify_owner(db, profile, "grade_changed", msg, exclude=user.username)
    if {c["name"] for c in before["competencies"]} != {c["name"] for c in after["competencies"]}:
        msg = f"Competencies of '{profile.job_title}' were changed by {user.username}"
        notif.notify_role(db, "hr", "competency_changed", msg, profile.id, exclude=user.username)
    audit(db, user.username, "update", "profile", profile.id)
    notif.emit_event(db, "profile.updated", f"'{profile.job_title}' was updated by {user.username}", {"id": profile.id})
    db.commit()
    INDEX.dirty = True
    out = detail(load_profile(db, profile_id))
    out.merge_info = merge_info
    return out


@router.get("/{profile_id}/quality-check", dependencies=[Depends(guard_working)])
def quality_check(profile_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """Rule-based review for a human: overlapping or vague responsibilities, incomplete sections, responsibilities without a
    competency, and translation / bilingual inconsistencies."""
    from ..services import aisuggest

    return aisuggest.quality_check(db, load_profile(db, profile_id))


@router.post("/{profile_id}/duplicate", dependencies=[Depends(guard_working)], response_model=schemas.ProfileDetail, status_code=201)
def duplicate_profile(profile_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """Create a new Draft from an existing profile or template."""
    write_allowed(user)
    source = serialize_profile(load_profile(db, profile_id))
    source.update(job_title=f"{source['job_title']} (Copy)"[:255], job_code="", is_template=False, document_version="1.0", signoff={})
    data = _validate(source)
    clone = models.JobProfile(job_title=data.job_title, created_by=user.username, updated_by=user.username, owner=user.username, version=0, status="Draft")
    db.add(clone)
    apply_scalars(clone, data)
    clone.custom_fields = validate_custom_fields(db, data.custom_fields)
    resolve_taxonomy(db, clone, data)
    clone.job_code = generate_job_code(db, data.division)
    db.flush()
    apply_children(db, clone, data)
    db.flush()
    snapshot(db, clone, user.username, f"Duplicated from #{profile_id}")
    audit(db, user.username, "duplicate", "profile", clone.id, {"source": profile_id})
    db.commit()
    INDEX.dirty = True
    return detail(load_profile(db, clone.id))


@router.delete("/{profile_id}", status_code=204)
def archive_profile(profile_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """Soft delete: the profile is archived and hidden from active lists, history is kept."""
    write_allowed(user)
    profile = load_profile(db, profile_id)
    profile.is_active = False
    profile.status = "Archived"
    db.add(models.WorkflowEvent(profile_id=profile.id, event_type="transition", to_state="Archived", actor=user.username, actor_role=user.role, comment="Archived"))
    audit(db, user.username, "archive", "profile", profile.id)
    db.commit()
    INDEX.dirty = True


# -------------------------------------------------------------------- bulk
@router.post("/bulk")
def bulk_update(
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_role("hr")),
):
    """Bulk actions: archive, restore, set_template, unset_template, set_grade, set_division, set_job_family."""
    write_allowed(user)
    ids = [int(i) for i in payload.get("ids", [])]
    action = payload.get("action")
    value = payload.get("value")
    if not ids or len(ids) > 500:
        raise HTTPException(422, "Provide between 1 and 500 profile ids")
    updated = 0
    for pid in ids:
        profile = db.query(models.JobProfile).options(*DETAIL_OPTIONS).filter_by(id=pid).first()
        if not profile:
            continue
        if action == "archive":
            profile.is_active, profile.status = False, "Archived"
        elif action == "restore":
            if profile.status == "Archived":
                profile.is_active, profile.status = True, "Draft"
        elif action in ("set_template", "unset_template"):
            profile.is_template = action == "set_template"
        elif action in ("set_grade", "set_division", "set_job_family"):
            data = _validate(serialize_profile(profile))
            if action == "set_grade":
                data.grade_code = value or None
            elif action == "set_division":
                data.division = value or None
            else:
                data.job_family = value or None
            resolve_taxonomy(db, profile, data)
        else:
            raise HTTPException(422, f"Unknown bulk action '{action}'")
        profile.updated_by = user.username
        db.flush()
        snapshot(db, profile, user.username, f"Bulk: {action}" + (f" = {value}" if value else ""))
        updated += 1
    audit(db, user.username, f"bulk:{action}", "profile", "", {"count": updated, "value": value})
    db.commit()
    INDEX.dirty = True
    return {"updated": updated}


# ----------------------------------------------------------------- versions
@router.get("/{profile_id}/versions", dependencies=[Depends(guard_working)], response_model=list[schemas.VersionOut])
def list_versions(profile_id: int, db: Session = Depends(get_db)):
    load_profile(db, profile_id)
    return db.query(models.ProfileVersion).filter_by(profile_id=profile_id).order_by(models.ProfileVersion.version_no.desc()).all()


def _version(db: Session, profile_id: int, version_no: int) -> models.ProfileVersion:
    version = db.query(models.ProfileVersion).filter_by(profile_id=profile_id, version_no=version_no).first()
    if not version:
        raise HTTPException(404, f"Version {version_no} not found")
    return version


@router.get("/{profile_id}/versions/{version_no}", dependencies=[Depends(guard_working)])
def get_version(profile_id: int, version_no: int, db: Session = Depends(get_db)):
    v = _version(db, profile_id, version_no)
    return {"version_no": v.version_no, "change_note": v.change_note, "changed_by": v.changed_by, "created_at": v.created_at, "snapshot": v.snapshot}


@router.get("/{profile_id}/versions/{a}/diff/{b}", dependencies=[Depends(guard_working)])
def diff_versions(profile_id: int, a: int, b: int, db: Session = Depends(get_db)):
    """What changed between two versions (a = older, b = newer)."""
    return diff_snapshots(_version(db, profile_id, a).snapshot, _version(db, profile_id, b).snapshot)


@router.post("/{profile_id}/versions/{version_no}/restore", dependencies=[Depends(guard_working)], response_model=schemas.ProfileDetail)
def restore_version(profile_id: int, version_no: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    profile = load_profile(db, profile_id)
    snap = _version(db, profile_id, version_no).snapshot
    data = _validate({**snap, "job_code": profile.job_code})
    apply_scalars(profile, data)
    profile.custom_fields = validate_custom_fields(db, data.custom_fields)
    resolve_taxonomy(db, profile, data)
    apply_children(db, profile, data)
    profile.updated_by = user.username
    profile.status = "Draft" if profile.status != "Archived" else profile.status
    db.add(models.WorkflowEvent(profile_id=profile.id, event_type="edit", from_state=profile.status, to_state="Draft",
                                actor=user.username, actor_role=user.role, comment=f"Restored version {version_no}"))
    db.flush()
    snapshot(db, profile, user.username, f"Restored from version {version_no}")
    audit(db, user.username, "restore_version", "profile", profile.id, {"version": version_no})
    db.commit()
    INDEX.dirty = True
    return detail(load_profile(db, profile_id))


# -------------------------------------------------------------- career path
@router.get("/{profile_id}/career-path", dependencies=[Depends(guard_working)], response_model=list[schemas.CareerPathEdge])
def career_path(profile_id: int, db: Session = Depends(get_db)):
    load_profile(db, profile_id)
    edges = []
    for edge in db.query(models.CareerPath).filter_by(from_profile_id=profile_id).all():
        t = edge.to_profile
        edges.append(schemas.CareerPathEdge(id=edge.id, profile_id=t.id, title=t.job_title, grade=t.grade.code if t.grade else "",
                                            path_type=edge.path_type, direction="outgoing", promotion_criteria=edge.promotion_criteria,
                                            readiness_level=edge.readiness_level, auto=edge.auto))
    for edge in db.query(models.CareerPath).filter_by(to_profile_id=profile_id).all():
        s = edge.from_profile
        edges.append(schemas.CareerPathEdge(id=edge.id, profile_id=s.id, title=s.job_title, grade=s.grade.code if s.grade else "",
                                            path_type=edge.path_type, direction="incoming", promotion_criteria=edge.promotion_criteria,
                                            readiness_level=edge.readiness_level, auto=edge.auto))
    return edges


@router.post("/{profile_id}/career-path", dependencies=[Depends(guard_working)], status_code=201)
def add_career_edge(profile_id: int, payload: schemas.CareerPathIn, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    load_profile(db, profile_id)
    load_profile(db, payload.to_profile_id)
    if payload.to_profile_id == profile_id:
        raise HTTPException(422, "A role cannot lead to itself")
    if payload.path_type not in ("next", "lateral"):
        raise HTTPException(422, "path_type must be 'next' or 'lateral'")
    if db.query(models.CareerPath).filter_by(from_profile_id=profile_id, to_profile_id=payload.to_profile_id, path_type=payload.path_type).first():
        raise HTTPException(409, "That career step already exists")
    db.add(models.CareerPath(from_profile_id=profile_id, auto=False, **payload.model_dump()))
    audit(db, user.username, "career_edge", "profile", profile_id, {"to": payload.to_profile_id})
    db.commit()
    return {"ok": True}


@router.delete("/career-path/{edge_id}", status_code=204)
def delete_career_edge(edge_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    edge = db.get(models.CareerPath, edge_id)
    if not edge:
        raise HTTPException(404, "Career step not found")
    db.delete(edge)
    audit(db, user.username, "delete_career_edge", "profile", edge.from_profile_id)
    db.commit()


# ------------------------------------------------------------- translations
@router.get("/{profile_id}/translations", dependencies=[Depends(guard_working)])
def list_translations(profile_id: int, db: Session = Depends(get_db)):
    profile = load_profile(db, profile_id)
    rows = db.query(models.ProfileTranslation).filter_by(profile_id=profile_id).order_by(models.ProfileTranslation.language).all()
    return [{"language": t.language, "fields": t.fields, "meta": t.meta or {}, "updated_by": t.updated_by, "updated_at": t.updated_at,
             "summary": translations.status_summary(profile, t)} for t in rows]


@router.put("/{profile_id}/translations/{lang}", dependencies=[Depends(guard_working)])
def save_translation(profile_id: int, lang: str, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """Save (part of) a translation by hand. Each saved field records the source text it translates, so a later change of the
    source marks exactly that field 'needs review'. `status`: draft | approved (default approved when saved by a person)."""
    write_allowed(user)
    profile = load_profile(db, profile_id)
    lang = lang.lower()[:16]
    if lang == profile.language:
        raise HTTPException(422, "That is the profile's original language")
    status = str(payload.get("status") or "approved")
    if status not in ("draft", "approved"):
        raise HTTPException(422, "status must be draft or approved")
    row = translations.get_row(db, profile, lang)
    fields = translations.save_fields(profile, row, {k: str(v) for k, v in (payload.get("fields") or {}).items()}, user.username, status, manual=True,
                                      replace=bool(payload.get("replace", False)))
    audit(db, user.username, "translation", "profile", profile_id, {"lang": lang, "fields": sorted(fields)})
    db.commit()
    return {"language": lang, "fields": row.fields, "meta": row.meta, "summary": translations.status_summary(profile, row)}


@router.delete("/{profile_id}/translations/{lang}", dependencies=[Depends(guard_working)], status_code=204)
def delete_translation(profile_id: int, lang: str, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    write_allowed(user)
    row = db.query(models.ProfileTranslation).filter_by(profile_id=profile_id, language=lang.lower()).first()
    if row:
        db.delete(row)
        db.commit()


@router.post("/{profile_id}/translations/{lang}/auto", dependencies=[Depends(guard_working)])
def auto_translate(profile_id: int, lang: str, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """Machine translation of the source text. Fields nobody has edited are saved as drafts. A field that a person already
    translated or approved is NEVER overwritten: its new proposal is returned (with the current text) to accept or ignore."""
    write_allowed(user)
    profile = load_profile(db, profile_id)
    lang = lang.lower()[:16]
    if lang == profile.language:
        raise HTTPException(422, "That is the profile's original language")
    source = translations.source_fields(profile)
    proposed, provider = translations.machine_translate(db, source, profile.language, lang)
    row = translations.get_row(db, profile, lang)
    applied, proposals = [], []
    for field, text in proposed.items():
        current = (row.fields or {}).get(field, "")
        meta = (row.meta or {}).get(field, {})
        if current and (meta.get("manual") or meta.get("status") == "approved") and current.strip() != text.strip():
            proposals.append({"field": field, "current": current, "proposed": text})
        elif current.strip() != text.strip():
            translations.save_fields(profile, row, {field: text}, user.username, "draft", manual=False)
            applied.append(field)
    db.add(models.AIUsage(username=user.username, operation="translate", provider=provider, model=translations.model_name(provider), profile_id=profile_id,
                          input_chars=sum(len(v) for v in source.values()), output_chars=sum(len(v) for v in proposed.values())))
    audit(db, user.username, "translation_auto", "profile", profile_id, {"lang": lang, "applied": applied, "proposals": [x["field"] for x in proposals]})
    db.commit()
    return {"language": lang, "provider": provider, "applied": applied, "proposals": proposals, "summary": translations.status_summary(profile, row)}


@router.get("/{profile_id}/translations/{lang}/glossary-check", dependencies=[Depends(guard_working)])
def glossary_check(profile_id: int, lang: str, db: Session = Depends(get_db)):
    """Warn when a glossary term appears in the source text but its agreed equivalent is missing from the translation."""
    profile = load_profile(db, profile_id)
    row = translations.get_row(db, profile, lang.lower()[:16], create=False)
    return {"warnings": translations.glossary_warnings(db, profile, row)}


# ----------------------------------------------------------- change requests
@router.get("/{profile_id}/change-requests", dependencies=[Depends(guard_working)], response_model=list[schemas.ChangeRequestOut])
def profile_change_requests(profile_id: int, db: Session = Depends(get_db)):
    return db.query(models.ChangeRequest).filter_by(profile_id=profile_id).order_by(models.ChangeRequest.id.desc()).all()


@router.post("/{profile_id}/change-requests", dependencies=[Depends(guard_visible)], response_model=schemas.ChangeRequestOut, status_code=201)
def suggest_change(profile_id: int, payload: schemas.ChangeRequestIn, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """Any signed-in user can suggest a change; HR triages it."""
    write_allowed(user)
    profile = load_profile(db, profile_id)
    req = models.ChangeRequest(profile_id=profile_id, requested_by=user.username, section=payload.section,
                               proposed_text=payload.proposed_text, rationale=payload.rationale)
    db.add(req)
    notif.notify_role(db, "hr", "employee_request", f"{user.username} suggested a change to '{profile.job_title}'" + (f" ({payload.section})" if payload.section else ""), profile.id)
    notif.emit_event(db, "change_request.created", f"{user.username} suggested a change to '{profile.job_title}'", {"profile_id": profile_id})
    audit(db, user.username, "change_request", "profile", profile_id)
    db.commit()
    return req


# ------------------------------------------------------------- job evaluation
@router.get("/{profile_id}/evaluation", dependencies=[Depends(guard_working)])
def get_evaluation(profile_id: int, db: Session = Depends(get_db)):
    profile = load_profile(db, profile_id)
    return {"scale": get_setting(db, "evaluation"), "evaluation": profile.evaluation or {}}


@router.put("/{profile_id}/evaluation", dependencies=[Depends(guard_working)])
def save_evaluation(profile_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """Factor-based job evaluation: weighted score (1-5) -> suggested grade."""
    write_allowed(user)
    profile = load_profile(db, profile_id)
    scale = get_setting(db, "evaluation")
    scores = payload.get("scores") or {}
    weighted = 0.0
    clean_scores = {}
    for factor in scale["factors"]:
        try:
            value = float(scores.get(factor["key"]))
        except (TypeError, ValueError):
            raise HTTPException(422, f"Score for '{factor['label']}' is required (1-5)")
        if not 1 <= value <= 5:
            raise HTTPException(422, f"Score for '{factor['label']}' must be between 1 and 5")
        clean_scores[factor["key"]] = value
        weighted += value * factor["weight"]
    weighted = round(weighted / (sum(f["weight"] for f in scale["factors"]) or 1), 2)
    suggested = next((b["grade"] for b in scale["bands"] if weighted <= b["max"]), scale["bands"][-1]["grade"])
    profile.evaluation = {"scores": clean_scores, "weighted": weighted, "suggested_grade": suggested,
                          "notes": str(payload.get("notes", "")), "evaluated_by": user.username, "at": models.utcnow().isoformat()}
    audit(db, user.username, "evaluation", "profile", profile_id, {"weighted": weighted, "grade": suggested})
    db.commit()
    return profile.evaluation


# ---------------------------------------------------------------- presence
PRESENCE_SECONDS = 45


@router.post("/{profile_id}/presence")
def presence_heartbeat(profile_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """Called every ~20 s by the editor: records that this user is editing and returns who else is."""
    if user.via == "api_key":
        raise HTTPException(403, "Presence is for interactive users")
    load_profile(db, profile_id)
    now = models.utcnow()
    row = db.query(models.ProfilePresence).filter_by(profile_id=profile_id, username=user.username).first()
    if row is None:
        db.add(models.ProfilePresence(profile_id=profile_id, username=user.username, full_name=user.full_name, last_seen=now))
    else:
        row.last_seen = now
    db.query(models.ProfilePresence).filter(models.ProfilePresence.last_seen < now - timedelta(minutes=10)).delete()
    db.commit()
    return _others_editing(db, profile_id, user.username)


@router.get("/{profile_id}/presence")
def presence_list(profile_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return _others_editing(db, profile_id, user.username)


def _others_editing(db: Session, profile_id: int, me: str) -> dict:
    since = models.utcnow() - timedelta(seconds=PRESENCE_SECONDS)
    rows = db.query(models.ProfilePresence).filter(models.ProfilePresence.profile_id == profile_id,
                                                   models.ProfilePresence.username != me, models.ProfilePresence.last_seen >= since).all()
    return {"editing": [{"username": r.username, "full_name": r.full_name or r.username} for r in rows]}


# ----------------------------------------------------------------- workflow
@router.get("/{profile_id}/workflow", dependencies=[Depends(guard_working)], response_model=list[schemas.WorkflowEventOut])
def workflow_history(profile_id: int, db: Session = Depends(get_db)):
    load_profile(db, profile_id)
    return db.query(models.WorkflowEvent).filter_by(profile_id=profile_id).order_by(models.WorkflowEvent.created_at.desc(), models.WorkflowEvent.id.desc()).all()


@router.get("/{profile_id}/workflow/options", dependencies=[Depends(guard_working)])
def workflow_options(profile_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """Which actions the current user may take right now (drives the UI buttons)."""
    profile = load_profile(db, profile_id)
    cfg = get_setting(db, "workflow")
    if wfengine.enabled(db):
        return {"status": profile.status, "actions": wfengine.options_for(db, profile, user), "stages": [], "engine": "definitions",
                "final_approval_role": wf.final_role(cfg), "final_approval_strict": cfg.get("final_approval_strict", True)}
    actions = []
    for action in ("submit", "approve", "reject", "withdraw", "archive", "restore", "force_publish"):
        try:
            target, min_role, needs_sig, final = wf.plan(cfg, profile.status, action)
        except HTTPException:
            continue
        allowed = (user.at_least("hr") or profile.created_by == user.username) if action == "withdraw" else wf.may_act(cfg, user.role, min_role, final)
        if user.via == "api_key" and user.role == "employee":
            allowed = False
        if allowed:
            actions.append({"action": action, "target": target, "needs_signature": needs_sig})
    return {"status": profile.status, "actions": actions, "stages": [s for s in cfg["stages"]],
            "final_approval_role": wf.final_role(cfg), "final_approval_strict": cfg.get("final_approval_strict", True)}


def _engine_action(db: Session, user: CurrentUser, profile: models.JobProfile, action: str, comment: str, payload) -> schemas.ProfileDetail:
    """Actions while the configurable workflow engine is on (the linear stages are not used)."""
    if action == "force_publish":
        raise HTTPException(400, "'force_publish' is not available with the configurable workflow; the final approver gives the final approval")
    if action == "submit":
        check = completeness(db, profile)
        if not check["ok"]:
            raise HTTPException(422, {"message": "The profile is not ready for approval", "issues": check["blocking"]})
        wfengine.submit(db, profile, user)
    elif action == "withdraw":
        wfengine.cancel(db, profile, user, comment)
    else:
        wfengine.decide(db, profile, user, action, comment, payload.password, payload.effective_date)
    audit(db, user.username, f"workflow:{action}", "profile", profile.id, {"engine": True})
    db.commit()
    INDEX.dirty = True
    return detail(load_profile(db, profile.id))


@router.post("/{profile_id}/workflow", dependencies=[Depends(guard_working)], response_model=schemas.ProfileDetail)
def workflow_action(profile_id: int, payload: schemas.WorkflowAction, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    write_allowed(user)
    lock_profile(db, profile_id)
    profile = load_profile(db, profile_id)
    action = payload.action
    comment = payload.comment.strip()

    if action == "comment":
        if not comment:
            raise HTTPException(422, "Comment is empty")
        db.add(models.WorkflowEvent(profile_id=profile.id, event_type="comment", actor=user.username, actor_role=user.role, comment=comment))
        _notify_owner(db, profile, "workflow_comment", f"{user.username} commented on '{profile.job_title}'", exclude=user.username)
        db.commit()
        return detail(load_profile(db, profile_id))

    if payload.expected_status and payload.expected_status != profile.status:
        raise HTTPException(409, {"code": "stale_status", "current_status": profile.status,
                                  "message": f"The profile is now '{profile.status}' - someone else already acted on it. Reload to see the current state."})
    if wfengine.enabled(db) and action in ("submit", "approve", "return", "reject", "withdraw", "force_publish"):
        return _engine_action(db, user, profile, action, comment, payload)
    cfg = get_setting(db, "workflow")
    target, min_role, needs_sig, final = wf.plan(cfg, profile.status, action)
    if action == "withdraw":
        if not (user.at_least("hr") or profile.created_by == user.username):
            raise HTTPException(403, "Only the author or HR can withdraw a profile from review")
    elif not wf.may_act(cfg, user.role, min_role, final):
        needed = f"the '{min_role}' role" if final and cfg.get("final_approval_strict", True) else f"role '{min_role}' or higher"
        raise HTTPException(403, f"'{action}' at '{profile.status}' requires {needed}" + (" (final approval)" if final else ""))
    if action in ("reject", "force_publish") and not comment:
        raise HTTPException(422, "A comment is required for this action")
    if action == "submit":
        check = completeness(db, profile)
        if not check["ok"]:
            raise HTTPException(422, {"message": "The profile is not ready for approval", "issues": check["blocking"]})

    if target == "Published" and cfg.get("translation_policy", "optional") == "required" and not translations.translation_complete(db, profile, "en"):
        if not (payload.allow_untranslated and user.role in (wf.final_role(cfg), "admin")):
            raise HTTPException(422, {"code": "translation_incomplete", "message": "The English translation is not complete and approved. "
                                      "Finish it, or publish the Persian version first with 'allow_untranslated' (final approver only)."})
        comment = (comment + " " if comment else "") + "[published without an approved English translation]"
    signature = ""
    wants_signature = needs_sig or bool(payload.password)
    if wants_signature:
        if user.via == "api_key":
            raise HTTPException(403, "API keys cannot sign profiles")
        row = db.get(models.User, user.user_id) if user.user_id else None
        if row is not None and row.password_hash:
            from ..security import verify_password

            if not payload.password or not verify_password(payload.password, row.password_hash):
                raise HTTPException(403, "Digital signature failed: re-enter your password to sign")
        elif row is not None and row.auth_source == "ldap":
            from ..services import ldapauth

            try:
                ok = bool(payload.password) and ldapauth.authenticate(row.username, payload.password) is not None
            except ldapauth.LdapUnavailable:
                raise HTTPException(503, "The directory is not reachable, so the signature cannot be verified right now")
            if not ok:
                raise HTTPException(403, "Digital signature failed: re-enter your domain password to sign")
        signature = content_hash(profile)

    previous = profile.status
    db.add(models.WorkflowEvent(profile_id=profile.id, event_type="signature" if signature else "transition", from_state=previous,
                                to_state=target, actor=user.username, actor_role=user.role, comment=comment, signature=signature))
    profile.status = target
    if target == "Archived":
        profile.is_active = False
    elif action == "restore":
        profile.is_active = True
    if target == "Published":
        profile.is_active = True
        profile.approved_date = models.utcnow()
        profile.next_review_date = models.utcnow() + timedelta(days=30 * periodic.interval_months(db, profile)[0])
    db.flush()
    if target == "Published":
        snap = snapshot(db, profile, user.username, f"Published{(': ' + comment) if comment else ''}")
        snap.is_published = True
        snap.published_by = user.username
        snap.effective_date = payload.effective_date or models.utcnow()
        approved: dict = {}  # the published version carries the approved (and still current) translations as they are today
        for trow in db.query(models.ProfileTranslation).filter_by(profile_id=profile.id).all():
            ok = {k: v for k, v in (trow.fields or {}).items() if translations.field_status(profile, trow, k) == "approved"}
            if ok:
                approved[trow.language] = ok
        snap.snapshot = {**snap.snapshot, "_translations": approved}
        if snap.effective_date <= models.utcnow():
            periodic.notify_holders(db, profile, snap.version_no)

    title = profile.job_title
    if target in wf.all_stages(cfg):
        stage_min, stage_final = wf.stage_actor_role(cfg, target)
        kind = "manager_review" if stage_min == "manager" else "approval_pending"
        notif.notify_role(db, stage_min, kind, f"'{title}' is waiting for your review at '{target}'", profile.id, exclude=user.username,
                          exact=stage_final and cfg.get("final_approval_strict", True))
    if action == "reject":
        _notify_owner(db, profile, "profile_rejected", f"'{title}' was returned to Draft by {user.username}: {comment}", exclude=user.username)
    if target == "Published":
        _notify_owner(db, profile, "profile_published", f"'{title}' was published", exclude=user.username)
        notif.notify_role(db, "hr", "profile_published", f"'{title}' was published", profile.id, exclude=user.username)
    event_name = {"submit": "profile.submitted", "approve": "profile.approved", "reject": "profile.rejected", "archive": "profile.archived"}.get(action)
    if target == "Published":
        event_name = "profile.published"
    if event_name:
        notif.emit_event(db, event_name, f"'{title}': {previous} -> {target} ({user.username})", {"id": profile.id, "from": previous, "to": target})
    audit(db, user.username, f"workflow:{action}", "profile", profile.id, {"from": previous, "to": target})
    db.commit()
    INDEX.dirty = True
    return detail(load_profile(db, profile_id))

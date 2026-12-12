"""Import (Excel, CSV, Word, PDF/text -> draft) and export (Word, PDF, PowerPoint, JSON, Excel, CSV)."""
from __future__ import annotations

import json
import re
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session, selectinload

from .. import models
from ..config import settings
from ..database import get_db
from ..security import CurrentUser, get_current_user, require_role, write_allowed
from ..services import access
from ..services import ai as ai_service
from ..services import docimport, exporter
from ..services import importer
from ..services.profilesvc import serialize_profile
from ..services.similarity import INDEX
from ..services.versioning import audit
from .profiles import load_profile

router = APIRouter(prefix="/api", tags=["import-export"], dependencies=[Depends(get_current_user)])

MEDIA_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "json": "application/json",
    "csv": "text/csv; charset=utf-8",
}


def download(content: bytes, filename: str, fmt: str) -> Response:
    """Attachment response with an ASCII fallback name plus an RFC 5987 UTF-8 name (titles may be Persian etc.)."""
    ascii_name = re.sub(r"[^A-Za-z0-9._ -]+", "_", filename).strip() or f"download.{fmt}"
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
    return Response(content=content, media_type=MEDIA_TYPES[fmt], headers={"Content-Disposition": disposition})


async def read_upload(file: UploadFile) -> bytes:
    content = await file.read()
    if len(content) > settings.max_upload_mb * 1_048_576:
        raise HTTPException(413, f"File is larger than {settings.max_upload_mb} MB")
    if not content:
        raise HTTPException(422, "The uploaded file is empty")
    return content


def _title_for_file(profile: models.JobProfile) -> str:
    return re.sub(r"[\\/:*?\"<>|]+", " ", profile.job_title).strip()[:80] or f"profile-{profile.id}"


# ----------------------------------------------------------- single profile
@router.get("/profiles/{profile_id}/export")
def export_profile(profile_id: int, fmt: str = Query("pdf", pattern="^(pdf|docx|json|pptx)$"), lang: str | None = None, db: Session = Depends(get_db),
                   user: CurrentUser = Depends(get_current_user)):
    profile = load_profile(db, profile_id)
    if not access.can_view_working(db, user, profile):
        # people without draft access may only export a profile whose working copy IS the current published version
        if access.can_view_published(db, user, profile_id) is None:
            raise HTTPException(404, "Job profile not found")
        if profile.status != "Published":
            raise HTTPException(409, "A newer version is being prepared; the export of the current published version is not available yet")
    name = _title_for_file(profile)
    if fmt == "pdf":
        return download(exporter.to_pdf(profile, lang), f"{name}.pdf", "pdf")
    if fmt == "docx":
        return download(exporter.to_docx(profile, lang), f"{name}.docx", "docx")
    if fmt == "pptx":
        return download(exporter.to_pptx(profile, lang), f"{name}.pptx", "pptx")
    return download(exporter.to_json(profile), f"{name}.json", "json")


# ------------------------------------------------------------- bulk export
def _filtered(db: Session, status: str, division: str, template: bool | None, limit: int, user: CurrentUser | None = None):
    query = db.query(models.JobProfile).options(
        selectinload(models.JobProfile.profile_competencies).joinedload(models.ProfileCompetency.competency),
        selectinload(models.JobProfile.responsibilities), selectinload(models.JobProfile.kpis),
        selectinload(models.JobProfile.profile_skills).joinedload(models.ProfileSkill.skill),
        selectinload(models.JobProfile.qualifications), selectinload(models.JobProfile.learning_items),
        selectinload(models.JobProfile.workflow_events)).filter(models.JobProfile.is_active.is_(True))
    if status:
        query = query.filter(models.JobProfile.status == status)
    if template is not None:
        query = query.filter(models.JobProfile.is_template.is_(template))
    if division:
        unit = db.query(models.OrgUnit).filter_by(name=division, unit_type="division").first()
        query = query.filter(models.JobProfile.division_id == (unit.id if unit else -1))
    if user is not None and not access.is_privileged(user):  # bulk exports only contain what the user may see: published profiles in scope
        ids = access.visible_profile_ids(db, user) or {-1}
        query = query.filter(models.JobProfile.id.in_(ids), models.JobProfile.status == "Published")
    return query.order_by(models.JobProfile.job_title).limit(limit).all()


@router.get("/export/excel")
def export_excel(status: str = "", division: str = "", template: bool | None = None, limit: int = Query(5000, le=50000), db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return download(exporter.profiles_to_xlsx(_filtered(db, status, division, template, limit, user)), "job_profiles.xlsx", "xlsx")


@router.get("/export/csv")
def export_csv(status: str = "", division: str = "", template: bool | None = None, limit: int = Query(5000, le=50000), db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return download(exporter.profiles_to_csv(_filtered(db, status, division, template, limit, user)), "job_profiles.csv", "csv")


@router.get("/export/json")
def export_json(status: str = "", division: str = "", template: bool | None = None, limit: int = Query(5000, le=50000), db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """Full-fidelity JSON of every profile (for Power BI, data lakes, backups of content)."""
    items = [exporter.profile_to_dict(p) for p in _filtered(db, status, division, template, limit, user)]
    return download(json.dumps(items, indent=1, ensure_ascii=False, default=str).encode("utf-8"), "job_profiles.json", "json")


# ------------------------------------------------------------------ import
@router.get("/import/template")
def import_template():
    return download(exporter.import_template_xlsx(), "job_profile_import_template.xlsx", "xlsx")


@router.post("/import/excel")
async def import_excel(
    file: UploadFile = File(...),
    overwrite: bool = Form(False),
    division_map: str = Form(""),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_role("hr")),
):
    """Bulk import from .xlsx/.xlsm/.csv. Columns are matched by header name."""
    write_allowed(user)
    name = (file.filename or "").lower()
    content = await read_upload(file)
    try:
        mapping = json.loads(division_map) if division_map.strip() else {}
        if not isinstance(mapping, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(422, "division_map must be a JSON object such as {\"NWG\": \"Network Group\"}")
    try:
        if name.endswith((".xlsx", ".xlsm")):
            records = importer.records_from_xlsx(content)
        elif name.endswith((".csv", ".txt")):
            records = importer.records_from_csv(content)
        else:
            raise HTTPException(415, "Upload an .xlsx, .xlsm or .csv file")
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except Exception as exc:
        raise HTTPException(422, f"Could not read the file: {type(exc).__name__}")
    stats = importer.import_records(db, records, overwrite=overwrite, division_map=mapping, actor="import")
    INDEX.dirty = True
    audit(db, user.username, "import", "profile", file.filename or "", {k: v for k, v in stats.items() if k != "errors"})
    db.commit()
    return stats


@router.post("/import/document")
async def import_document(file: UploadFile = File(...), db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """Word (.docx, official template or free-form), PDF or text -> a DRAFT profile to review in the editor.

    Nothing is saved: the editor creates the profile when the user confirms."""
    name = (file.filename or "").lower()
    content = await read_upload(file)
    if name.endswith(".docx"):
        try:
            result = docimport.parse_docx(content)
        except Exception as exc:
            raise HTTPException(422, f"Could not read the Word document: {type(exc).__name__}")
        draft = result["draft"]
        if draft.get("_raw_text"):
            provider, ai_draft, _ = ai_service.run_task(db, "convert_jd", profile=None, job_title=draft.get("job_title"), text=draft["_raw_text"], question=None, target_language=None)
            if isinstance(ai_draft, dict):
                draft = {**ai_draft, **{k: v for k, v in draft.items() if v}}
        return {"draft": draft, "warnings": result["warnings"], "source": "docx"}
    if name.endswith((".pdf", ".txt", ".md")):
        try:
            text = docimport.extract_text(name, content)
        except Exception as exc:
            raise HTTPException(422, f"Could not read the file: {type(exc).__name__}")
        if len(text.strip()) < 20:
            raise HTTPException(422, "No readable text was found (scanned PDFs need OCR first)")
        provider, ai_draft, warning = ai_service.run_task(db, "convert_jd", profile=None, job_title=None, text=text[:12000], question=None, target_language=None)
        draft = ai_draft if isinstance(ai_draft, dict) else {"mission": str(ai_draft)}
        draft.setdefault("job_title", "")
        warnings = [warning] if warning else []
        if provider == "heuristic":
            warnings.append("Set JPMS_ANTHROPIC_API_KEY for AI-assisted extraction; the text was split into responsibilities only.")
        return {"draft": draft, "warnings": warnings, "source": "pdf" if name.endswith(".pdf") else "text", "provider": provider}
    raise HTTPException(415, "Upload a .docx, .pdf, .txt or .md file")

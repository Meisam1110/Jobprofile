"""Bulk import of the three files: FA.csv, EN.csv and Job ID.csv (analyse -> map columns -> preview -> apply -> history)."""
from __future__ import annotations

import hashlib
import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from sqlalchemy.orm import Session

from .. import models
from ..config import settings
from ..database import get_db
from ..security import CurrentUser, get_current_user, require_role, write_allowed
from ..services import bulk
from ..services.similarity import INDEX
from ..services.versioning import audit

router = APIRouter(prefix="/api/bulk", tags=["bulk-import"], dependencies=[Depends(get_current_user)])
KINDS = ("fa", "en", "jobid")


async def _files(fa: UploadFile | None, en: UploadFile | None, jobid: UploadFile | None) -> dict[str, tuple[str, bytes]]:
    out = {}
    for kind, f in (("fa", fa), ("en", en), ("jobid", jobid)):
        if f is not None and f.filename:
            data = await f.read()
            if len(data) > settings.max_upload_mb * 1_048_576:
                raise HTTPException(413, f"{f.filename} is larger than {settings.max_upload_mb} MB")
            out[kind] = (f.filename, data)
    if not out:
        raise HTTPException(422, "Upload at least one of FA, EN or Job ID")
    return out


@router.get("/template/{kind}")
def template(kind: str):
    if kind not in KINDS:
        raise HTTPException(404, "Unknown template")
    return Response(bulk.template_csv(kind), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{kind}-template.csv"'})


@router.post("/analyze")
async def analyze(fa: UploadFile | None = File(None), en: UploadFile | None = File(None), jobid: UploadFile | None = File(None), user: CurrentUser = Depends(require_role("hr"))):
    """Headers, a few sample rows and a suggested column mapping for each file."""
    write_allowed(user)
    return bulk.analyze(await _files(fa, en, jobid))


@router.post("/preview", status_code=201)
async def preview(fa: UploadFile | None = File(None), en: UploadFile | None = File(None), jobid: UploadFile | None = File(None), mapping: str = Form("{}"),
                  db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """Validate the files and the links between them. Shows what would be created / updated / skipped; saves nothing but the batch record."""
    write_allowed(user)
    files = await _files(fa, en, jobid)
    try:
        mp = json.loads(mapping or "{}")
    except ValueError:
        raise HTTPException(422, "mapping must be JSON like {\"fa\": {\"job_code\": \"Column name\"}}")
    result = bulk.preview(db, files, mp)
    sha = {k: {"name": n, "sha256": hashlib.sha256(c).hexdigest()} for k, (n, c) in files.items()}
    already = db.query(models.ImportBatch).filter(models.ImportBatch.status == "applied").all()
    dup = next((b for b in already if b.files and {k: v["sha256"] for k, v in b.files.items()} == {k: v["sha256"] for k, v in sha.items()}), None)
    batch = models.ImportBatch(kind="triple", files=sha, mapping=mp, uploaded_by=user.username, status="previewed", trace_id=bulk.new_trace(),
                               rows_ok=sum(result["plan"][k] for k in ("create", "update", "unchanged", "translations", "assignments")), rows_failed=len(result["issues"]),
                               report={"plan": result["plan"], "issues": result["issues"], "records": result["records"]})
    db.add(batch)
    audit(db, user.username, "bulk_preview", "import", batch.trace_id)
    db.commit()
    return {"batch_id": batch.id, "trace_id": batch.trace_id, "plan": result["plan"], "issues": result["issues"][:200], "issue_count": len(result["issues"]),
            "already_imported": bool(dup), "already_imported_batch": dup.id if dup else None, "mapping": mp}


@router.post("/{batch_id}/apply")
def apply(batch_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    """Create / update DRAFTS from a previewed batch. A batch can be applied once; the same files cannot be imported twice."""
    write_allowed(user)
    b = db.get(models.ImportBatch, batch_id)
    if not b:
        raise HTTPException(404, "Import not found")
    if b.status == "applied":
        raise HTTPException(409, {"message": "This import was already applied", "trace_id": b.trace_id})
    mine = {k: v["sha256"] for k, v in (b.files or {}).items()}
    for other in db.query(models.ImportBatch).filter(models.ImportBatch.status == "applied").all():
        if {k: v["sha256"] for k, v in (other.files or {}).items()} == mine:
            raise HTTPException(409, {"message": "These files were already imported", "batch": other.id, "trace_id": other.trace_id})
    try:
        result = bulk.apply(db, user.username, b.report.get("records", {}))
    except Exception as exc:
        db.rollback()
        b = db.get(models.ImportBatch, batch_id)
        b.status = "failed"
        db.commit()
        raise HTTPException(500, {"message": "The import failed and nothing was changed for the failing step", "trace_id": b.trace_id, "error": type(exc).__name__})
    b.status, b.applied_at = "applied", models.utcnow()
    b.rows_ok = result["created"] + result["updated"] + result["unchanged"] + result["translations"] + result["assignments"]
    b.rows_failed = len(result["failed"]) + len(b.report.get("issues", []))
    b.report = {**b.report, "result": result, "records": {}}  # the stored rows are no longer needed
    audit(db, user.username, "bulk_apply", "import", b.trace_id, {k: v for k, v in result.items() if k != "failed"})
    db.commit()
    INDEX.dirty = True
    return {"batch_id": b.id, "trace_id": b.trace_id, "result": result}


@router.get("/batches")
def history(db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    return [{"id": b.id, "trace_id": b.trace_id, "uploaded_by": b.uploaded_by, "created_at": b.created_at, "applied_at": b.applied_at, "status": b.status,
             "files": {k: v["name"] for k, v in (b.files or {}).items()}, "rows_ok": b.rows_ok, "rows_failed": b.rows_failed,
             "plan": (b.report or {}).get("plan"), "result": (b.report or {}).get("result")} for b in db.query(models.ImportBatch).order_by(models.ImportBatch.id.desc()).limit(100).all()]


@router.get("/{batch_id}/errors.csv")
def errors(batch_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_role("hr"))):
    b = db.get(models.ImportBatch, batch_id)
    if not b:
        raise HTTPException(404, "Import not found")
    issues = list((b.report or {}).get("issues", [])) + [{"file": f["file"], "row": f["row"], "column": "", "code": "apply_failed", "fa": f["error"], "en": f["error"]}
                                                          for f in (b.report or {}).get("result", {}).get("failed", [])]
    return Response(bulk.errors_csv(issues), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="import-{b.trace_id}-errors.csv"'})

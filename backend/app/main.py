"""Job Profile Management System — API entry point.

Run:  uvicorn app.main:app --reload   (from backend/)
Docs: http://localhost:8000/docs
"""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import settings
from .database import SessionLocal, migrate
from .routers import admin, ai, auth, importexport, inbox, insights, bulk, ifs as ifs_router, indicators, library, org, periodic, roles, profiles, reports, search, workflows
from .security import get_secret
from .services import reviews
from . import models
from .config import schema_changes_allowed
from .services.settingsvc import seed_reference_data
from .services.similarity import INDEX


@asynccontextmanager
async def lifespan(_app: FastAPI):
    migrate()
    if schema_changes_allowed():
        db = SessionLocal()
        try:
            seed_reference_data(db)  # grade scale only — the system starts with no profiles, people or accounts
            stale = db.query(models.JobProfile).filter(models.JobProfile.search_text == "").all()  # rows from before the search column existed
            for prof in stale:
                prof.search_text = models.compute_search_text(prof)
            db.commit()
        finally:
            db.close()
    get_secret()
    INDEX.dirty = True
    reviews.start_scheduler()
    yield


app = FastAPI(
    title=settings.app_name,
    version="2.0.0",
    description="Single source of truth for job profiles: job architecture, competencies, workflow, analytics and AI assistance.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,  # auth uses Authorization / X-API-Key headers, not cookies
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

for module in (auth, profiles, search, insights, inbox, org, importexport, reports, admin, ai, library, workflows, periodic, bulk, roles, ifs_router, indicators):
    app.include_router(module.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "app": settings.app_name}


class SPAStaticFiles(StaticFiles):
    """Serves the built frontend; unknown non-API paths fall back to index.html so
    deep links and page refreshes work with client-side routing."""

    async def get_response(self, path: str, scope):
        if path.startswith("api/"):
            raise StarletteHTTPException(status_code=404)
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404:
                raise
            return await super().get_response("index.html", scope)
        if response.status_code == 404:
            return await super().get_response("index.html", scope)
        return response


# Serve the built frontend when present (single-container deployment).
_frontend_dist = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if _frontend_dist.exists():
    app.mount("/", SPAStaticFiles(directory=_frontend_dist, html=True), name="frontend")

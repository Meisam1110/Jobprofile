# Enterprise Job Profile Management System (JPMS)

The **single source of truth** for job profiles — job architecture, competencies, a
configurable approval workflow with digital signatures, org-chart integration, talent
matching, analytics, comparison, reporting and AI assistance.

> **The software ships completely empty.** There are no profiles, people, accounts or
> company files in the repository or the installer. The first person to open it creates
> the administrator account, then loads their own data (Excel / CSV / Word) from the UI.
> *Administration → Data → Remove all data* empties it again at any time.

The layout of a profile follows the standard job-profile template: Mission, Context,
Roles & Responsibilities, Collaboration, Authorities, Education, Experience,
Technical/Behavioral Competencies, Trainings, General Working Condition, Performance
Standards, Signoff — plus custom sections you define yourself.

## Quick start

```bash
# 1. Backend (Python 3.11+)
cd backend && pip install -r requirements.txt && cd ..

# 2. Frontend (Node 20+)
cd frontend && npm install && npm run build && cd ..

# 3. Run
cd backend && uvicorn app.main:app --port 8000
# App:      http://localhost:8000   -> first visit: create the administrator
# API docs: http://localhost:8000/docs
```

Windows: double-click `run-local.bat`, or build the offline installer (below).
Frontend hot-reload: `npm run dev` in `frontend/` (proxies `/api` to :8000).

## Windows installer (no prerequisites)

```bash
python packaging/build_windows_bundle.py     # -> dist-windows/JobProfile-Windows-Setup.zip
```

On the Windows PC: unzip, run `Install.bat`, choose **Personal** (this PC only) or
**Server** (shared on your network, starts at boot, firewall rule). Python and every
library are bundled; no internet needed. See `packaging/windows/README.txt`.

## Features

| Area | Highlights |
|---|---|
| Repository | Filters, full-text + natural-language search ("published level 3 network"), autocomplete, duplicate-title guard, saved templates, bulk actions (submit/archive/export/tag), soft archive |
| Profile | All template sections + KPIs, skills matrix, qualifications, career paths, tags, custom sections and **custom fields** (admin-defined, typed, required/optional), translations (manual + AI), job evaluation score → suggested grade |
| Quality | Completeness score and a **quality gate** before submission; review cycle with due/overdue tracking and automatic notifications |
| Workflow | Draft → *configurable stages* (enable/disable, minimum role per stage) → Published. Return-for-changes with comments, **digital signature** (password re-entry + SHA-256 content hash), edit-after-publish returns to Draft, change requests from employees |
| Versioning | Every save/transition snapshot, version list, field-level diff between any two versions, restore |
| Org integration | Org-unit tree, employees (CSV/Excel import incl. skills), positions & vacancies, headcount per profile, succession planning, talent matching, skill-gap analysis |
| Employee self-service | "My Career": own role, skill self-assessment, gap vs. role, aspiration, suggested next roles, request a change |
| Analytics & reports | Executive dashboard, family × grade heat map, duplicate finder, 11 Excel reports + executive PowerPoint |
| Compare | Field-by-field diff, competency overlap, side-by-side lists |
| Import / Export | Excel/CSV bulk import (flexible headers, idempotent re-import), single Word document import, blank Excel template; Word / PDF (Unicode, RTL-aware, Persian verified) / PowerPoint / JSON per profile; Excel / CSV / JSON bulk export |
| Notifications | In-app inbox, optional SMTP e-mail, webhooks (Microsoft Teams-compatible JSON) |
| Security | First-run admin setup (no default accounts), PBKDF2 passwords, expiring signed tokens, login throttling, read-only **API keys**, **Active Directory (LDAP) sign-in** with group-to-role mapping, optional **OIDC / Microsoft Entra ID** sign-in, audit log of every change |
| Teamwork at scale | Many people edit the **same profile at the same time**: changes are merged automatically, real conflicts are resolved in a dialog; PostgreSQL + multiple server processes for hundreds of users (Docker compose included); final approval reserved for the **OA specialist** |
| Governance (v4) | Record-level access by assignment/reporting tree/HRBP units; **configurable versioned workflow engine** (parallel steps, quorum, deadlines, delegation); **periodic review** policies and campaigns; **competency library** (codes, levels, behavioral indicators, lifecycle); **per-section translations** with review status and glossary; **validated AI suggestions**; **bulk import** FA/EN/Job ID with column mapping and error report; **IFS** mock adapter + idempotent sync (read-only); effective-dated org tree; scoped key indicators |
| Administration | Users & roles, taxonomy (grades, families, competencies with merge, skills), custom fields, workflow, evaluation scale, integrations, backup / restore, audit log, branding, **Remove all data** |
| AI | Works offline in *corpus mode* (recommendations mined from your own profiles); set `JPMS_ANTHROPIC_API_KEY` for generative drafting, rewriting, JD conversion and translation |

Roles: **employee/auditor < manager < HRBP < HR < OA specialist < admin**, plus custom roles with scoped permissions. The OA specialist gives the **final approval**; the UI hides what a role cannot do and the API enforces it.

> **Spec v4 (Persian master spec):** see `docs/12-v4-spec-plan-and-coverage.md` for the plan, technical assumptions and an honest
> coverage table (what is done and tested, what is partial, what is not started).

## Configuration (environment variables, prefix `JPMS_`)

| Variable | Purpose |
|---|---|
| `SQLSERVER_CONNECTION`, `DB_SCHEMA`, `AUTO_MIGRATE` | SQL Server (ODBC-style connection string), schema (e.g. `JP`), and whether start-up may create tables (never automatic on SQL Server; use `scripts/generate_schema_sql.py`) |
| `CAPTCHA_ENABLED`, `TOKEN_HOURS` | sign-in CAPTCHA (default on) and session length (default 8 h) |
| `LDAP_ALLOW_UNMAPPED`, `LDAP_ID_ATTR` | directory users must be mapped beforehand (default); stable id attribute |
| `DATABASE_URL` | default SQLite file; set a PostgreSQL URL for many users (`postgresql+psycopg2://...`) |
| `LDAP_URL`, `LDAP_DOMAIN`, `LDAP_BASE_DN`, `LDAP_BIND_DN`, `LDAP_BIND_PASSWORD`, `LDAP_GROUP_MAP`, `LDAP_DEFAULT_ROLE`, … | Active Directory sign-in (see `docs/09-installation-guide.md`) |
| `AUTH_SECRET` | token-signing secret (generated and persisted automatically if unset) |
| `IFS_*` (via Administration → IFS) | IFS adapter settings; HTTP mode refuses to call until the API contract is confirmed |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | optional generative AI |
| `SMTP_HOST/PORT/USER/PASSWORD/FROM/TLS` | optional e-mail notifications |
| `OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_ROLE_CLAIM`, `OIDC_ROLE_MAP` | optional Entra ID / OIDC sign-in (accepts bearer tokens from the IdP; the IdP is the source of truth for role) |
| `PUBLIC_URL` | base URL used in e-mail / webhook links |
| `SCAN_INTERVAL_HOURS` | background review-due scan (default 24) |
| `MAX_UPLOAD_MB` | upload limit (default 50) |

## Repository layout

```
backend/    FastAPI app — models, routers, services, tests (pytest)
Dockerfile, docker-compose.yml, .env.example — server deployment with PostgreSQL
frontend/   React 18 + TypeScript + Tailwind (Vite)
packaging/  Offline Windows installer builder
scripts/    import_excel.py — optional CLI bulk import of your own workbook
docs/       Architecture, database, API, workflow & security, guides, roadmap
```

## Tests

```bash
cd backend && python -m pytest tests/ -q                       # SQLite
JPMS_TEST_DATABASE_URL=postgresql+psycopg2://... python -m pytest tests/ -q   # the same suite on PostgreSQL (wipes that database)
```

Upgrading from an earlier build: the database is migrated automatically on start.
Old built-in demo accounts no longer exist — on an upgraded database that already has
users, sign in with an existing account; on an empty one, create the administrator.

# Installation Guide

## Prerequisites
- Python 3.11+
- Node.js 20+
- (Production) PostgreSQL 14+; (optional) an Anthropic API key for generative AI

## Windows installer (recommended for end users)

Build the bundle once on any machine with Python 3.11+, Node 20+ and internet:

```bash
pip install -r backend/requirements.txt
python packaging/build_windows_bundle.py
```

This creates `dist-windows/JobProfile-Windows-Setup.zip` (~36 MB): embeddable Python 3.11
for Windows with every dependency pre-extracted, the built frontend, the backend and an
empty database is created on first start (the installer contains **no data**). Nothing needs to be installed on the
target PC and no internet is required there.

Install: unzip -> double-click `Install.bat` -> choose

| Mode | For | What it sets up |
|---|---|---|
| Personal | one user | `%LOCALAPPDATA%\JobProfile`; Desktop + Start menu icon; server auto-starts at sign-in (Startup folder); listens on 127.0.0.1 only |
| Server | shared team | `%ProgramData%\JobProfile` (asks for admin); Scheduled Task starts the server at boot as SYSTEM; Windows Firewall rule for TCP 8000 (Private/Domain profiles); listens on 0.0.0.0; no accounts are created — the first visitor sets up the administrator |

Both modes register in Settings > Apps and keep `userdata\jobprofile.db` and `config.bat` across
upgrades. Passwords travel over plain HTTP in server mode — use on a trusted network or behind an
HTTPS reverse proxy. **After installing, open the page and create the administrator account
immediately** (the first visitor gets it), then add users in Administration → Users.

## Local / demo install

```bash
git clone <repo> && cd Jobprofile

# Backend
cd backend
python -m venv .venv && source .venv/bin/activate     # recommended
pip install -r requirements.txt
cd ..

# Frontend
cd frontend
npm install
npm run build           # -> frontend/dist (served automatically by the API)
cd ..

# Run
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open http://localhost:8000 — the first visit asks you to create the administrator
(there are no default accounts and no data). Then load your profiles from
**Import / Export**, or from the command line: `python scripts/import_excel.py my.xlsx`.
API reference: http://localhost:8000/docs.

### Frontend development mode
`cd frontend && npm run dev` → http://localhost:5173 with hot reload
(`/api` proxied to :8000).

## Configuration (environment variables, prefix `JPMS_`)

| Variable | Default | Purpose |
|---|---|---|
| `JPMS_DATABASE_URL` | `sqlite:///backend/jobprofile.db` | e.g. `postgresql+psycopg2://user:pass@host/jpms` |
| `JPMS_AUTH_SECRET` | generated, stored in the DB | token-signing secret; set it explicitly when running several instances |
| `JPMS_TOKEN_HOURS` | `12` | session lifetime |
| `JPMS_ANTHROPIC_API_KEY` / `JPMS_ANTHROPIC_MODEL` | empty / `claude-sonnet-5-5` | optional generative AI |
| `JPMS_SMTP_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_FROM`, `_TLS` | empty | e-mail notifications (in-app inbox works without) |
| `JPMS_OIDC_ISSUER`, `_AUDIENCE`, `_ROLE_CLAIM`, `_ROLE_MAP` | empty | Microsoft Entra ID / OIDC bearer-token sign-in |
| `JPMS_PUBLIC_URL` | empty | base URL for links in e-mails/webhooks, e.g. `http://hr-server:8000` |
| `JPMS_SCAN_INTERVAL_HOURS` | `24` | background review-due scan |
| `JPMS_MAX_UPLOAD_MB` | `50` | import/restore upload limit |
| `JPMS_CORS_ORIGINS` | `["*"]` | restrict in production (auth uses headers, not cookies) |

## Production deployment

```bash
# PostgreSQL
export JPMS_DATABASE_URL=postgresql+psycopg2://jpms:***@db:5432/jpms
pip install psycopg2-binary
gunicorn -k uvicorn.workers.UvicornWorker -w 4 -b 0.0.0.0:8000 app.main:app
```

- Put the app behind a reverse proxy (nginx/Traefik) with TLS.
- The review-due scan runs automatically in the background (`JPMS_SCAN_INTERVAL_HOURS`); `POST /api/admin/review-scan` runs it on demand.
- Backups: `pg_dump` nightly; on SQLite use Administration → Data → Back up database (restore from the same page).
- Upgrades: just deploy the new version — the schema is migrated additively on start.
- SSO/Entra ID swap: see `docs/06-workflow-and-security.md`.

### Docker (optional pattern)

```dockerfile
FROM node:20 AS ui
WORKDIR /app/frontend
COPY frontend/package*.json ./ && RUN npm ci
COPY frontend .
RUN npm run build

FROM python:3.11-slim
WORKDIR /app
COPY backend/requirements.txt backend/
RUN pip install -r backend/requirements.txt
COPY backend backend
COPY scripts scripts
COPY --from=ui /app/frontend/dist frontend/dist
WORKDIR /app/backend
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

## Verification

```bash
cd backend && python -m pytest tests/ -q     # 70+ API tests: auth, RBAC, lifecycle, workflow,
                                             # versions, import/export, org, SSO, migration
curl -s localhost:8000/api/health            # {"status":"ok"}
curl -s localhost:8000/api/auth/status      # {"initialized":false,...} on a fresh install
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ModuleNotFoundError: _cffi_backend` (fpdf/cryptography) | `pip install --upgrade cffi cryptography` |
| Frontend 404 at `/` | Build the frontend (`npm run build`) or use dev mode on :5173 |
| Import says a column is missing | Headers are matched by name (title is required) — download the blank template from Import / Export |
| Forgot the admin password | Stop the server, then set a new one with `python -c "from app.database import SessionLocal; from app import models, security; db=SessionLocal(); u=db.query(models.User).filter_by(username='YOUR_NAME').one(); u.password_hash=security.hash_password('NewPassw0rd!'); db.commit()"` run from `backend/` |
| AI returns `provider: heuristic` | Expected without `JPMS_ANTHROPIC_API_KEY`; corpus mode is fully functional |

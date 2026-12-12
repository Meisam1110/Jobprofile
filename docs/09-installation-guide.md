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
| `JPMS_DB_POOL_SIZE`, `JPMS_DB_MAX_OVERFLOW` | `10`, `20` | PostgreSQL connections per server process |
| `JPMS_LDAP_URL`, `_DOMAIN`, `_BASE_DN`, `_BIND_DN`, `_BIND_PASSWORD`, `_USER_FILTER`, `_GROUP_MAP`, `_DEFAULT_ROLE`, `_NESTED_GROUPS`, `_START_TLS`, `_TLS_VERIFY`, `_CA_FILE`, `_EMPLOYEE_ATTR`, `_TIMEOUT` | empty | Active Directory sign-in (see below) |
| `JPMS_CORS_ORIGINS` | `["*"]` | restrict in production (auth uses headers, not cookies) |

## Many users: PostgreSQL + several server processes

SQLite with one server process (the default, and what the Windows installer sets up) handles a team of a few dozen
active users (about 25-50 requests per second measured on a small test machine). For more users, or if you want
the database on its own server with proper backups, use PostgreSQL 14+ and run several server processes.

```bash
export JPMS_DATABASE_URL=postgresql+psycopg2://jpms:***@dbhost:5432/jpms
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4      # or WORKERS=4 with Docker
```

What makes this safe with several processes (all verified by a stress test, see
`docs/11-testing-and-roadmap.md`):
- the schema is created/upgraded under a PostgreSQL advisory lock, so processes that start together do not clash;
- saving or approving a profile locks that profile's row; two simultaneous saves never overwrite each other;
- the nightly review scan takes an advisory lock, so only one process sends the notifications;
- the sign-in throttle and the "who is editing" markers live in the database, and the search index refreshes
  itself when another process changed a profile.

Size the pool: `workers × (JPMS_DB_POOL_SIZE + JPMS_DB_MAX_OVERFLOW)` must stay below PostgreSQL's
`max_connections` (default 100).

**Docker (Linux server).** `docker-compose.yml` starts PostgreSQL and the app:

```bash
cp .env.example .env        # set POSTGRES_PASSWORD (and the LDAP lines if you use Active Directory)
docker compose up -d --build
# open http://<server>:8000 and create the administrator
```
The compose file was syntax-checked, but the images were not built or started in the development
environment (no Docker daemon was available) - run it once in a test environment first.

**Windows installer with PostgreSQL.** Install PostgreSQL, create a database and user, then in
`config.bat` (Start menu > Job Profiles > Server settings) set
`JPMS_DATABASE_URL=postgresql+psycopg2://...` and `JP_WORKERS=4`, and restart the server.

**Reverse proxy / HTTPS.** Put nginx, Traefik or IIS (ARR) in front, terminate TLS there and forward to port 8000.
Passwords travel over plain HTTP otherwise.

**Backups.** PostgreSQL: `pg_dump` on a schedule (the in-app backup/restore buttons are SQLite-only).
The in-app review scan runs automatically (`JPMS_SCAN_INTERVAL_HOURS`).
**Upgrades.** Deploy the new version and restart: the schema is migrated additively on start.

## SQL Server (organisation database)

```bash
JPMS_SQLSERVER_CONNECTION="Server=<SQL_SERVER>;Database=Console;User ID=<SQL_USER>;Password=<SQL_PASSWORD>;Encrypt=True;TrustServerCertificate=True;"
JPMS_DB_SCHEMA=JP          # every table is created inside this schema only
```
- Needs the *ODBC Driver 18 for SQL Server* on the machine (`pyodbc` is bundled with the Windows installer). Take the connection string from your secret store /
  environment; it must not be committed or logged. Set `Encrypt=True` and a valid certificate in production (`TrustServerCertificate=True` is only for a test server).
- **The application never changes the SQL Server structure or data on its own.** Start-up does not create tables or seed data there
  (`JPMS_AUTO_MIGRATE=auto`). Generate the script, have it reviewed, apply it to the **development** database first, then to the target:
  `python scripts/generate_schema_sql.py --dialect mssql --schema JP > jp_schema.sql`
- Status: the script is generated and reviewed offline (34 tables, all text `NVARCHAR`, dates `DATETIME2`); it has **not** been run against a real SQL Server,
  and the real `Console` / `JP` structure (including `JP.AccessAudit`) has not been mapped yet - see `docs/12-v4-spec-plan-and-coverage.md`.

## Active Directory (LDAP) sign-in

People type their normal Windows/domain username and password into the sign-in form. The server checks them
against the domain controller and **never stores domain passwords**. A disabled or locked AD account cannot sign in.

```bash
JPMS_LDAP_URL=ldaps://dc1.corp.example.com:636,ldaps://dc2.corp.example.com:636   # several = fail-over
JPMS_LDAP_DOMAIN=corp.example.com                     # users bind as user@corp.example.com
JPMS_LDAP_BASE_DN=DC=corp,DC=example,DC=com
JPMS_LDAP_BIND_DN=CN=svc-jpms,OU=Service Accounts,DC=corp,DC=example,DC=com   # read-only service account (recommended)
JPMS_LDAP_BIND_PASSWORD=...
JPMS_LDAP_GROUP_MAP={"JPMS-Admins":"admin","JPMS-OA":"oa","JPMS-HR":"hr","JPMS-Managers":"manager"}
JPMS_LDAP_DEFAULT_ROLE=employee                       # role of domain users in no mapped group; "none" = refuse them
```

- **Groups -> roles.** Keys are a group name (its CN) or a full group DN; the highest matching role wins. When a group
  map is configured the directory is the source of truth: a role is recalculated at every sign-in, so removing someone
  from the AD group demotes them at their next sign-in.
- **Accounts** are created on first sign-in (marked "AD" in Administration > Users) with their display name, e-mail
  and - if `employeeID` matches a People record (`JPMS_LDAP_EMPLOYEE_ATTR`) or the e-mail matches - linked to that employee.
- **Local accounts keep working.** Keep at least one local administrator (the one created at first start) as a
  break-glass account for when the domain controller is unreachable. A domain account can never take over a local
  account of the same name. **Directory users must be mapped beforehand** (Administration > Users > add user with `auth_source` ldap, or set
  `JPMS_LDAP_ALLOW_UNMAPPED=true` to create accounts on first sign-in). The account is matched on the stable id attribute (`JPMS_LDAP_ID_ATTR`,
  default `employeeID`) so a renamed user or changed e-mail never creates a second account.
- **Signatures.** Approving with a digital signature re-checks the user's domain password against the directory.
- **Security.** Use `ldaps://` (or `JPMS_LDAP_START_TLS=true`); a plain `ldap://` bind sends the password unencrypted.
  Use `JPMS_LDAP_CA_FILE` for an internal CA. Nested groups: `JPMS_LDAP_NESTED_GROUPS=true` (AD matching rule in chain).
  A user disabled in AD keeps an already-issued session until it expires (`JPMS_TOKEN_HOURS`, default 12) - lower that
  value, or deactivate the user in Administration > Users, for immediate effect.
- **Windows `config.bat`:** write the JSON group map *without* surrounding quotes, e.g.
  `set JPMS_LDAP_GROUP_MAP={"JPMS-OA":"oa","JPMS-HR":"hr"}` (and avoid `& | < > ^ %` in values).
- **Test it.** Administration > Integrations > *Test connection* signs in with the service account and, if you type a
  username, shows which groups and role that person would get - without needing their password.

*Verification status:* the directory logic is covered by automated tests against ldap3's in-memory directory
(roles from groups, wrong/empty password, filter-injection attempts, outage handling, local accounts). It has **not**
been run against a real domain controller; do a pilot with a few accounts first.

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

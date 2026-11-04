# API Specification

Base URL `/api`, JSON everywhere. Interactive OpenAPI docs: **`/docs`** (always the
authoritative, current list — 100 operations).

## Authentication
- **Session token** — `POST /auth/login {username, password}` → `{token, role, full_name}`; send
  `Authorization: Bearer <token>`. Tokens are HMAC-signed and expire (`JPMS_TOKEN_HOURS`).
  Five failed logins per user/IP within five minutes are throttled (HTTP 429).
- **First run** — `GET /auth/status` reports `initialized`; while no user exists,
  `POST /auth/setup {username, full_name, password}` creates the administrator. After that the
  endpoint is closed. There are **no default accounts**.
- **API key** — `X-API-Key: jpms_…` (create under Administration → API keys; stored hashed, shown
  once). A key carries a role; the default `employee` makes it **read-only**.
- **Active Directory (LDAP)** — with `JPMS_LDAP_URL` set, `POST /auth/login` accepts domain credentials
  (`user`, `user@domain`, `DOMAIN\\user`); `GET /auth/status` reports `ldap_enabled`; `POST /admin/ldap/test`
  (admin) checks the connection and shows the role a user would receive. Unreachable directory = HTTP 503.
- **OIDC / Entra ID** — with `JPMS_OIDC_ISSUER` + `JPMS_OIDC_AUDIENCE` set, bearer JWTs issued
  by the IdP are validated (signature via JWKS, issuer, audience, expiry). The role comes from
  the configured claim/`OIDC_ROLE_MAP`; an unmapped user is an employee.

Roles: `employee < manager < hr < oa < admin` (`oa` = OA specialist, the final approver). Unless stated, **reads need any signed-in user,
profile/org/import/taxonomy writes need HR, the final approval needs the OA specialist, configuration, users, API
keys, webhooks, backup, restore and reset need admin.** Workflow actions have their own per-stage role gates.

## Endpoints (grouped)

| Group | Operations |
|---|---|
| **auth / users** | `GET /auth/status`, `POST /auth/setup`, `POST /auth/login`, `GET /auth/me`, `POST /auth/change-password`; `GET,POST /users`, `PATCH /users/{id}` (role, active, reset password) ; `GET,POST /api-keys`, `DELETE /api-keys/{id}` |
| **profiles** | `GET,POST /profiles` (filters: q, status, grade, division, family, tag, template, overdue…), `GET,PUT,DELETE /profiles/{id}`, `POST /profiles/{id}/duplicate`, `GET /profiles/check-title`, `GET /profiles/{id}/validate` (quality gate), `POST /profiles/bulk` (submit / archive / tag / delete) |
| **workflow** | `GET /profiles/{id}/workflow` (history), `GET /profiles/{id}/workflow/options` (actions this user may take), `POST /profiles/{id}/workflow` (`submit`, `approve`, `reject` (return for changes), `withdraw`, `archive`, `restore`, `force_publish` (final approver only); `comment`; `password` is required for the signing approval) |
| **concurrency** | `PUT /profiles/{id}` accepts `base_version` (the version the editor loaded): non-overlapping changes are merged and the response carries `merge_info`; overlapping changes return **409** `{code:"conflict", conflicts:[{path, base, theirs, mine}], merged, current_version, changed_by}`; an unknown base returns 409 `code:"stale"`. `POST /profiles/{id}/workflow` accepts `expected_status` (409 `stale_status`). `POST,GET /profiles/{id}/presence` shows who else is editing. |
| **versions** | `GET /profiles/{id}/versions`, `GET …/versions/{n}`, `GET …/versions/{a}/diff/{b}`, `POST …/versions/{n}/restore` |
| **career / succession** | `GET,POST /profiles/{id}/career-path`, `DELETE /profiles/career-path/{edge}`, `GET,POST /profiles/{id}/succession`, `DELETE /succession/{entry}`, `GET /profiles/{id}/matches` (talent matches) |
| **translations / evaluation** | `GET /profiles/{id}/translations`, `PUT,DELETE …/translations/{lang}`, `POST …/translations/{lang}/auto`; `GET,PUT /profiles/{id}/evaluation`, `GET,PUT /admin/evaluation` (scale) |
| **change requests** | `GET,POST /profiles/{id}/change-requests`, `GET /change-requests`, `POST /change-requests/{id}/resolve` |
| **search** | `GET /search` (natural-language: "published level 3 network"), `GET /search/autocomplete`, `GET /compare?ids=1,2,3` |
| **org** | `GET /org/tree`, `POST,PUT,DELETE /org/units`; `GET,POST /employees`, `GET,PUT,DELETE /employees/{id}`, `GET /employees/{id}/gap`, `POST /employees/import`; `GET,POST /positions`, `PUT,DELETE /positions/{id}`, `POST /positions/import` |
| **self-service** | `GET /me/career`, `GET /me/gap`, `PUT /me/skills`, `PUT /me/aspiration` |
| **analytics / reports** | `GET /analytics/dashboard`, `/analytics/heatmap`, `/analytics/duplicates`; `GET /reports`, `GET /reports/{key}` (Excel), `GET /reports/executive.pptx` |
| **inbox** | `GET /tasks`, `GET /notifications`, `GET /notifications/unread-count`, `POST /notifications/{id}/read`, `POST /notifications/read-all` |
| **import / export** | `POST /import/excel` (xlsx/xlsm/csv, flexible headers), `POST /import/document` (one .docx/.pdf/.txt job description → draft), `GET /import/template`; `GET /export/excel|csv|json`; `GET /profiles/{id}/export?format=docx|pdf|pptx|json` |
| **taxonomy** | `GET /taxonomy`, `GET /competencies`, `GET /skills`; admin CRUD: `/admin/grades`, `/admin/job-families`, `/admin/role-families`, `/admin/competencies` (+ `/merge`), `/admin/skills` |
| **admin** | `GET,PUT /admin/workflow`, `GET,POST,PUT,DELETE /admin/custom-fields`, `GET,PUT /admin/branding`, `GET,POST,DELETE /admin/webhooks` (+ `/test`), `GET /admin/audit`, `POST /admin/review-scan`, `GET /admin/system`, `GET /admin/backup`, `POST /admin/restore`, `POST /admin/reset-data` |
| **ai** | `POST /ai` (`task` + context; generate, convert JD, recommend competencies/KPIs/responsibilities, estimate grade, summarize, translate, rewrite, chat), `GET /ai/tasks`, `GET /ai/similar/{id}` |
| **health** | `GET /health` |

## Conventions
- Pagination: `page`, `page_size` → `{items, total, page, page_size}`.
- Errors: `{detail: "message"}` with 400/401/403/404/409/422/429; a duplicate title returns 409
  unless `allow_duplicate=true`.
- Updates are **partial**: omitted fields keep their stored value.
- Import responses: `{created, updated, skipped, errors:[{row,title,error}]}`; a bad row never
  aborts the rest.
- `POST /admin/reset-data {confirm: "DELETE ALL DATA"}` deletes all profiles, people, positions,
  org units, notifications and the audit log; user accounts and settings are kept.
- `POST /admin/restore` accepts a SQLite file produced by `GET /admin/backup` and replaces the
  database (SQLite deployments).

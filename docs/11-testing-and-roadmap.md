# Testing Strategy & Future Roadmap

## Testing strategy

### Implemented — `backend/tests/` (`cd backend && python -m pytest tests/ -q`, 70+ tests)
- **Auth**: first-run setup closes after use, throttling, password rules, tokens, API keys (read-only),
  role matrix per endpoint.
- **Profiles**: create/partial-update (no data loss), validation, duplicate-title guard, versions,
  diff and restore, templates, bulk actions, translations, custom fields, evaluation.
- **Workflow**: configurable stages, quality gate, rejection, signature with content hash,
  edit-after-publish returns to Draft, change requests, notifications.
- **Import/export**: flexible headers, junk rows, Excel serial dates, idempotent re-import, per-row
  errors, employees/positions import, Word import; Word/PDF/PPTX/JSON/Excel exports (incl. Persian PDF).
- **Org & talent**: unit tree, headcount/vacancies, succession, matching, skill gaps, self-service.
- **Admin**: taxonomy CRUD + competency merge, backup/restore, reset-data confirmation phrase, audit.
- **SSO & migration**: OIDC token validation with locally generated RSA keys (valid, expired,
  wrong audience/issuer, role demotion) and migration of a database created by the previous version.

### Browser E2E (Playwright, headless Chromium)
A 27-step walkthrough on an empty database: first-run setup, onboarding, Excel import with
junk rows, re-import, dashboard, natural-language search, editor, full approval chain with
signature, history diff, exports, compare, org import, skill gap, succession, reports,
role limits for employee/HR, notifications and *Remove all data*. All 27 steps pass with no
server errors. (The script lives outside the repository.)

### Not yet verified — please test in your environment
- **Windows installer**: built and its payload verified on Linux with pinned Windows wheels
  extracted, but not executed on a real Windows machine.
- **SSO against a real Entra ID tenant** (only local keys were used).
- **SMTP delivery and Teams webhooks** against live endpoints.
- **PostgreSQL** (models are dialect-neutral; backup/restore endpoints are SQLite-only).
- **Load**: ~1,500 profiles verified; 10k profiles / 100 users not load-tested.

### Recommended before enterprise rollout
1. CI pipeline running pytest + frontend build + the Playwright walkthrough.
2. Load tests (k6/locust) at 10k profiles, 100 concurrent users.
3. Dependency audit and a penetration test of the authentication paths.
4. An AI evaluation set (~50 title → expected grade/competency cases) to score provider changes.

## Future roadmap

**Phase 2 — Live integrations**
- Scheduled HRIS/ERP sync (today: CSV/Excel import of units, positions, employees)
- Group-to-role provisioning (SCIM) on top of the built-in OIDC sign-in
- Outlook calendar reminders for review dates

**Phase 3 — Talent processes**
- Recruitment: requisition generation into the ATS from published profiles
- Learning: push competency gaps to the LMS as learning-path assignments
- Calibration workshops for job evaluation with multiple evaluators

**Phase 4 — Intelligence at scale**
- OpenSearch/Elasticsearch for search + embeddings (semantic search beyond TF-IDF)
- Claude-powered batch quality review: flag stale language, inconsistent grading,
  missing sections across the whole library
- Future-skills prediction from industry taxonomies (ESCO/O*NET mapping)
- Compensation benchmarking integration (Mercer IPE / Korn Ferry leveling cross-walk)
- Persian (Farsi) full UI localization with RTL layout

**Platform hardening (continuous)**
- Redis caching for dashboard aggregates; background jobs (imports, scans) via a queue
- Attachment storage on S3-compatible object store; template versioning per document
- GraphQL read layer if downstream consumers need shaped queries

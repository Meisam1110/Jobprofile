# Testing Strategy & Future Roadmap

## Testing strategy

### Implemented — `backend/tests/` (`cd backend && python -m pytest tests/ -q`, 86 tests; the same suite also passes on PostgreSQL 16 with `JPMS_TEST_DATABASE_URL`)
- **Auth**: first-run setup closes after use, throttling, password rules, tokens, API keys (read-only),
  role matrix per endpoint.
- **Profiles**: create/partial-update (no data loss), validation, duplicate-title guard, versions,
  diff and restore, templates, bulk actions, translations, custom fields, evaluation.
- **Workflow**: configurable stages, quality gate, rejection, signature with content hash,
  edit-after-publish returns to Draft, change requests, notifications.
- **Import/export**: flexible headers, junk rows, Excel serial dates, idempotent re-import, per-row
  errors, employees/positions import, Word import; Word/PDF/PPTX/JSON/Excel exports (incl. Persian PDF).
- **Org & talent**: unit tree, headcount/vacancies, succession, matching, skill gaps, self-service.
- **Concurrency**: three-way merge of simultaneous edits (different fields, list items, same field = conflict), stale workflow actions, presence.
- **Final approval**: only the OA specialist can publish/sign; configurable final role; inbox/notifications follow it.
- **Active Directory**: group-mapped roles, role changes, wrong/empty password, filter-injection attempts, local-account protection, directory outage, signature re-check (against ldap3's in-memory directory).
- **Admin**: taxonomy CRUD + competency merge, backup/restore, reset-data confirmation phrase, audit.
- **SSO & migration**: OIDC token validation with locally generated RSA keys (valid, expired,
  wrong audience/issuer, role demotion) and migration of a database created by the previous version.

### Browser E2E (Playwright, headless Chromium)
A 29-step walkthrough on an empty database (including an OA specialist signing, and two browsers editing one profile): first-run setup, onboarding, Excel import with
junk rows, re-import, dashboard, natural-language search, editor, full approval chain with
signature, history diff, exports, compare, org import, skill gap, succession, reports,
role limits for employee/HR, notifications and *Remove all data*. All steps pass with no
server errors. (The script lives outside the repository.)

### Load and concurrency test (PostgreSQL 16, 4 server processes started together)
Run on a 4-core development container that also hosted the load generator and the database:
- 60 users signing in, 300 profiles created, 1,200 mixed read requests (list, search, detail, dashboard): 0 errors;
  a single request takes 9-23 ms when the machine is idle (p50 ~0.9 s only while 60 users hammered it at the same instant on shared CPU).
- 40 rounds in which two HR users saved **different fields of the same profile at the same instant**: all 40 kept both people's changes.
- 20 rounds of two people saving **the same field at the same instant**: always exactly one saved and one received a conflict.
- 20 rounds of two approvers clicking *Approve* at the same instant: the profile advanced exactly once.
- The same correctness checks on **SQLite with one server process** (the Windows installer default): no errors, every simultaneous
  edit kept, exactly one winner per same-field race, one approval per double click. Throughput of one SQLite process on the test
  machine: about 25-50 requests/s for list/search/detail calls (8-10 ms each when idle). That serves a team of a few dozen active
  users; for more, use PostgreSQL with several workers.
- Defects this testing found and fixed: a database-connection-pool deadlock when many people signed in at once, a first-start
  race that could give two worker processes different token-signing secrets, and lost updates when two saves arrived together.

This is not a substitute for a load test on your own hardware with your real data volume.

### Not yet verified — please test in your environment
- **Windows installer**: built and its payload verified on Linux with pinned Windows wheels
  extracted, but not executed on a real Windows machine.
- **Active Directory against a real domain controller** (only ldap3's in-memory directory was used) and **SSO against a real Entra ID tenant** (only local keys).
- **Docker images** (`Dockerfile`, `docker-compose.yml`): the compose file validates, but no Docker daemon was available to build or start them.
- **SMTP delivery and Teams webhooks** against live endpoints.
- **Windows server mode with PostgreSQL / several workers** (the Linux equivalent is tested).
- **Scale beyond the test above**: 10,000+ profiles or several hundred simultaneous users.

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

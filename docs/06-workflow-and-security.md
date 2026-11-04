# Workflow Design & Security Model

## Approval workflow

Digitizes the signoff chain printed on a profile as **configurable review stages**
(Administration → Workflow): each stage can be enabled/disabled and given a minimum role.
Default order: Under Review → HR Review → Business Review → Organization Design Review →
Compensation Review → Executive Approval → Published.

```
Draft ──submit──▶ stage 1 ──approve──▶ stage 2 ─ … ─▶ last stage ──approve + signature──▶ Published
   ▲                │  │                                                                   │
   │◀── reject ─────┘  └── withdraw (author)                          archive ◀───────────┘
   │                                                                     │
   └──────────────────────────── restore ◀── Archived ◀──────────────────┘
```

- **Quality gate** — `submit` is refused while required sections are incomplete
  (`GET /profiles/{id}/validate` lists what is missing).
- **approve** advances to the next *enabled* stage; **reject** returns to Draft with the comment
  recorded; **withdraw** lets the author pull a profile back; **force_publish** (admin) skips
  the chain and is audited.
- **Digital signature** — the approval that publishes requires the approver's password again.
  The event stores user, time and the SHA-256 hash of the exact content approved, so a later
  edit is provably different from what was signed. Signing can be switched off in the workflow
  settings.
- **Edit after publish** — saving changes to a Published or in-review profile returns it to
  Draft (re-approval) unless the editor explicitly passes `reapproval: false` (e.g. fixing a typo). Edits made while a profile is in review always restart the review.
- **Publishing** stamps `approved_date`, sets `next_review_date` from the configured review
  cycle (default 24 months) and snapshots an immutable version.
- Every transition, comment and change request is an append-only `WorkflowEvent`.

### Role gates (server-enforced)

| Action | Minimum role |
|---|---|
| submit, withdraw, suggest a change, comment | manager (suggest a change: employee) |
| approve / reject at a stage | the role configured for that stage |
| archive, restore | hr |
| force_publish, workflow/evaluation settings, users, API keys, webhooks, backup, restore, reset | admin |

### Notifications
Workflow moves notify the HR queue; the housekeeping scan
(`POST /api/admin/review-scan`) raises `review_due` (past `next_review_date`) and
`profile_expired` (> 2 years since approval) alerts — schedule it via cron.

## Security model

### Authentication
- **First run**: no accounts exist; the first visitor creates the administrator
  (`POST /auth/setup`, closed afterwards).
- **Passwords**: PBKDF2-HMAC-SHA256 with per-user salt; minimum 8 characters, common passwords rejected.
- **Sessions**: HMAC-signed expiring bearer tokens; the signing secret is `JPMS_AUTH_SECRET`
  or, when unset, generated once and stored in the database. Login attempts are throttled
  (5 failures / 5 minutes per user and IP).
- **API keys**: `X-API-Key`, stored hashed, shown once, role-scoped (default read-only).
- **SSO (Microsoft Entra ID / any OIDC provider)**: set `JPMS_OIDC_ISSUER` and
  `JPMS_OIDC_AUDIENCE`. Bearer JWTs are validated (RS256 signature via the issuer's JWKS,
  `iss`, `aud`, `exp`). The role is taken from `JPMS_OIDC_ROLE_CLAIM` (default `roles`) mapped by
  `JPMS_OIDC_ROLE_MAP` (JSON, e.g. `{"JPMS-HR":"hr","JPMS-Admin":"admin"}`); the IdP is the source of
  truth, so removing a user's group demotes them on their next request. Users are created on
  first sign-in. This path is covered by tests with locally generated keys; verify it once
  against your real tenant before relying on it.

### Authorization
Single ordered role model enforced in FastAPI dependencies (`require_role`), never in
the client. Workflow actions carry their own role gates.

### Data protection
- All writes audited (`audit_logs`: actor, action, entity, JSON detail, timestamp).
- Versions immutable; deletes are soft (`is_active=false`), preserving history.
- Secrets only via environment (`JPMS_ANTHROPIC_API_KEY`, `JPMS_AUTH_SECRET`,
  `JPMS_DATABASE_URL`); nothing sensitive in the repo.
- CORS configurable (`JPMS_CORS_ORIGINS`); credentials are never sent cross-origin (header auth only).
- SQL injection prevented by ORM-parameterized queries; uploads size-checked by the
  server and parsed with openpyxl only (`.xlsx/.xlsm`), never executed (VBA in `.xlsm`
  is ignored by openpyxl).

### Backup / restore
SQLite: Administration → Data → Back up database (consistent online copy) and Restore.
PostgreSQL: `pg_dump` schedule + PITR. Application-level: bulk Excel export and
per-profile JSON snapshots provide logical backups.

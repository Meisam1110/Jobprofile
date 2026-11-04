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

### Final approval by the OA specialist

The step that publishes a profile is the **final approval**. It is reserved for one role - the **OA specialist**
(`oa`, ranked between HR and administrator) - whatever role is configured for the individual stages
(Administration > Workflow > *Final approval*):

- only a user whose role is exactly `oa` can give the last approval, sign it, or use *publish immediately*;
  administrators and HR users cannot publish on their behalf (switch *Only this exact role* off to allow higher
  roles, or pick HR / administrator as the final approver if your organisation has no OA specialist);
- everyone with a lower role can still edit, submit and give the earlier approvals;
- the OA specialist's work queue (Approvals, notifications) shows exactly the profiles waiting for the final approval.

### Working on the same profile at the same time

Nobody has to wait for anybody: there are no locks. Every save carries the version the editor started from.
- Edits to **different** fields (or different items in a list such as responsibilities) are combined automatically;
  the version note records "merged with changes by ...".
- If two people changed the **same** field, the second saver gets a dialog showing both versions and chooses which to
  keep; nothing is overwritten silently (HTTP 409, `code: conflict`).
- The editor shows who else has the profile open ("also editing this profile").
- Approvals are guarded the same way: an action sent from a stale screen (`expected_status`) is refused, so two
  approvers clicking together cannot advance a profile twice.
- API clients that omit `base_version` get last-writer-wins; send it to get the protection.
- The changes are not *final* until the OA specialist approves: a profile edited after publication goes back to
  review (or stays Draft) and every earlier version, including the last approved one, remains in the history.

### Role gates (server-enforced)

| Action | Role needed |
|---|---|
| submit, withdraw, comment | manager and above (suggest a change: employee) |
| approve / reject at an intermediate stage | the role configured for that stage |
| **final approval, signing, publish immediately** | **OA specialist** (configurable; exact role by default) |
| archive, restore | HR |
| workflow/evaluation settings, users, API keys, webhooks, backup, restore, reset | administrator |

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
  (5 failures / 5 minutes per user and IP, counted in the database so it holds across server processes).
- **API keys**: `X-API-Key`, stored hashed, shown once, role-scoped (default read-only).
- **Active Directory (LDAP)**: domain username + password checked against the domain controller, roles from AD
  groups; see the installation guide. Local accounts remain available as break-glass.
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

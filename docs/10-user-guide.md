# User Guide

## First start (administrator)
The system contains **no data and no accounts**. Open the app; the first visitor is asked to
create the administrator (username, full name, password of at least 8 characters that is not a common one). Then follow the checklist on the empty dashboard:

1. **Load profiles** — Import / Export → upload an Excel/CSV workbook, or a single Word/PDF
   job description. Headers are matched by name (title is the only required column), so
   most existing files work as they are. Re-uploading the same file updates, never duplicates.
2. **…or write the first profile** — Job Profiles → New profile.
3. **Add people and positions** — Organization → People / Positions → Import CSV / Excel
   (skills as `Python:4; SQL:3`). This enables skill-gap analysis, succession and vacancies.
4. **Invite the team** — Administration → Users: employee, manager, HR, administrator.
   Set the approval stages under Administration → Workflow.

Roles: **employee** reads and self-services; **manager** reviews/approves early stages;
**HR** authors, imports, manages org data and taxonomy; **OA specialist** gives the **final approval** (only this
role publishes); **admin** configures everything (users, workflow, backup) but does not publish.
The UI hides what your role cannot do and the server enforces it.

## Finding profiles
- **Search box** (top bar): autocomplete by title, code or competency. Natural language works:
  *"published level 3 network"*, *"overdue finance"*.
- **Job Profiles**: filters (status, grade, division, family, tags, overdue), sort, saved
  templates, and bulk actions on selected rows (submit, archive, tag, export).

## Writing a profile
The editor follows the template sections with a side index and a live **readiness** score.
Add responsibilities, KPIs, competencies (with required level), skills, qualifications,
relationships/authority, learning items, working conditions and any **custom fields** your
admin defined. The editor warns about duplicate titles. Every save creates a version with
your change note. **✨ Suggest** buttons use AI (offline *corpus mode* works without a key).
Editing a published or in-review profile returns it to Draft so changes are re-approved.

## Approval workflow
Draft → enabled stages → Published. By default all six stages are on (Under Review, HR Review, Business Review, Organization Design Review, Compensation Review, Executive Approval); admins can switch stages off and set the minimum role per stage.
- Submit is blocked until the **quality gate** passes (required sections complete).
- Approvers *approve* or *return for changes* with a comment; **Approvals** lists your queue.
- The final approval belongs to the **OA specialist**. It is a **digital signature**: re-enter your password; the signature stores
  the user, time and a SHA-256 hash of the exact content approved.
- Publishing sets the next review date (review cycle is configurable). Overdue profiles show
  on the dashboard and trigger notifications (in-app, optional e-mail and webhooks).

## Several people, one profile
You can open and edit the same profile at the same time. A yellow note tells you who else is editing. When you save:
changes you made in different places than your colleague are combined automatically; if you both changed the same
field, a dialog shows both versions and you choose which to keep. Nothing is lost and nobody has to wait. Changes
only become official when the OA specialist gives the final approval.

## History, comparison, translations
- **History** tab: all versions, a field-level diff between any two, one-click restore.
- **Compare**: two or three profiles side by side with overlap/differences highlighted.
- **Translations** tab: add a language manually or with AI; exports can use it.
- **Evaluation** tab: score the job factors (1–5); the weighted score suggests a grade.

## Organization, succession, talent
- **Org chart** shows units, headcount and vacancies; **People** and **Positions** are
  searchable lists. Click a person to see their **skill gap** against their role.
- On a profile: **Succession** (named successors, readiness) and **Matches** (best-fit
  employees by skills) tabs.
- **My Career** (everyone): your role, rate your own skills, see the gap, set an
  aspiration, view next-role options, and **suggest a change** to your profile.

## Reports & analytics
Dashboard (health, grade/division/status charts, competencies, coverage KPIs), family ×
grade heat map, duplicate finder, and Reports → 11 Excel reports plus an executive
PowerPoint.

## Import / Export
Import Excel/CSV/Word, download a blank template; export one profile as **Word**, **PDF**
(Unicode and right-to-left text such as Persian are supported), **PowerPoint** or **JSON**;
export the whole library or a filtered set as Excel/CSV/JSON.

## Administration
Users & roles (accounts that sign in with Active Directory are marked "AD") · API keys (read-only by default) · Taxonomy (grades, families, competencies
with merge, skills) · Custom fields · Workflow & evaluation scale · Integrations (webhooks,
Teams-compatible) · **Data** (back up, restore, **Remove all data**) · Audit log of every
change · Organization name shown on sign-in and sidebar.

**Remove all data** deletes every profile, person, position, org unit, notification and the
audit log after you type `DELETE ALL DATA`. Accounts and settings are kept. Back up first.

# Job Profile Template Mapping & Excel Import

## Official template → system mapping

Every section of `data/job_profile_template.docx` (the official Irancell job profile)
maps 1:1 into the data model and back out through Word/PDF export:

| Template element | System field(s) | Notes |
|---|---|---|
| Header: "MTNIRANCELL · JOB PROFILE · Organization Architecture, HR" | export branding | reproduced in Word/PDF |
| Title of Position | `job_title` | title-repair logic fixes truncations from the workbook |
| Location of the Job | `location` + `department` link | department OrgUnit auto-created |
| Reports to | `reports_to` | |
| Number of subordinates | `direct_reports` | integer-parsed |
| Level | `org_level` (raw) + `grade_id` | normalized to 1/2/2H/3/3H/4/5 |
| Mission | `mission` | |
| Context | `context` | |
| Roles & Responsibilities | `responsibilities_text` (verbatim) + `Responsibility` rows | sentence-split, ordered |
| Collaboration | `collaboration_text` + parsed `collaboration` JSON | anchors: Direct Reports / Matrix Reports to / Key Customers / Key Suppliers / Relations |
| Authorities | `authorities_text` + `authority_matrix` | usually "As per Delegation of authority" |
| Job Requirements → Education | `education_text` + Qualification(education) | |
| Job Requirements → Experience | `experience_text` + Qualification(experience) | |
| Competencies → Technical | `ProfileCompetency` rows | "Title · Type · Level" triples parsed; Type ∈ General Business / Functional / Specialized Knowledge; Level ∈ Basic / Intermediate / Advanced / Expert |
| Competencies → Behavioral | `behavioral_text` + Behavioral `ProfileCompetency` rows | recognizes Live Y'ello values and the legacy vitals list |
| Trainings | `trainings_text` + Qualification(training) | |
| General Working Condition | `working_conditions` | |
| Performance Standards | `performance_standards` | |
| Signoff grid (Line Manager / Functional Manager / OA / HoD / CHRO / CEO-COO) | `signoff` JSON + workflow stages | export reproduces the grid; workflow digitizes the chain |
| Division Approval By / HR Approval By / Approved Date / Document Version | `signoff` + `approved_date` + `document_version` | approved profiles import as **Published** |

## Excel / CSV import

Any workbook with a header row works; columns are matched **by name** (case-, spacing- and
punctuation-insensitive, with aliases, e.g. "Title of Position" / "Job Title" / "Position").
Only the title is required. The header row is auto-detected (junk rows above it are ignored)
and the sheet `Job_Profile_Data` is tried first, then the others. Recognized columns: file
name, title, location, reports to, number of subordinates, level/grade, mission/purpose,
context, roles & responsibilities, collaboration, authorities, education, experience,
technical competencies, behavioral competencies, trainings, general working condition,
performance standards, signoff, division/HR approval, document version, approved date,
division code, job code, tags.

Import behavior (see `backend/app/services/importer.py`):

1. **Cleaning** — Word artifacts (`_x000B_`, `_x000C_`), NBSPs and whitespace runs removed;
   Excel serial dates and common date formats are parsed.
2. **Title repair** — when the title cell is a truncated prefix of the file name, the full
   title is recovered from the file name.
3. **Grade normalization** — `3h`→`3H`, `L3H`→`3H`; TBD/Contractor/#N/A → ungraded
   (surfaced on the dashboard as "missing grade").
4. **Division codes** map to divisions you define (optional `division_map`); unknown codes
   are kept as the division name. Role family = division; job family = functional stem of the title.
5. **Career ladders** are derived automatically within a job family by title seniority
   (Engineer → Specialist → Senior Specialist → Manager → Senior Manager → General Manager).
6. **Idempotency** — the match key is file name, then job code, then title + location:
   re-import updates in place, child rows are rebuilt, nothing duplicates. Profiles edited in
   the application since the last import are skipped unless *overwrite* is chosen.
7. Rows with approved dates arrive **Published**; others **Draft**.
8. **Error isolation** — a bad row is reported (`errors: [{row,title,error}]`) and never stops the rest.

Other importers: employees (`POST /employees/import`, skills as `Python:4; SQL:3`), positions
(`POST /positions/import`), and a single Word/PDF/text job description
(`POST /import/document`) that creates a draft from the detected sections.

## Bulk-upload Excel template

`GET /api/import/template` produces a simplified single-header workbook (same parser)
with an example row (a blank workbook — the system ships no data):

Title of Position · Location of the Job · Reports to · Number of Subordinates · Level ·
Mission · Context · Roles & Responsibilities · Collaboration · Authorities · Education ·
Experience · Technical Competencies ("Name Type Level" triples) · Behavioral
Competencies (one per line) · Trainings · General Working Condition · Performance
Standards · Division Code

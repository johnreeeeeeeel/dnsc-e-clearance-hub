# Team Decisions

## 1. Roles

| Member | Role | Requirements |
|---|---|---|
| Feby Johnrel Malbino | Project lead / architect | R3, R4 |
| Mike Ceazar Diongzon | API developer | R5, R6, R7 |
| Joviet Getalla | Data integration engineer | R1, R2, R9, R10 |
| Jason Bulay-og | Security engineer | R11-R16 |
| Jhon Rex Bucar | Front-end / QA developer | R8, R17 |

## 2. Decisions

| # | Topic | Decision | Reason |
|---|---|---|---|
| 1 | Track and team size | Track A, group of 5 | Starter kit provided |
| 2 | Stack | Python 3 + Flask + SQLite; HTML/CSS/JS frontend | Recommended stack in the guide |
| 3 | LOA students (e.g. 2025-81367 Ana Morales) | The Registrar office shows **HOLD**, reason "Student is on leave of absence; clearance not applicable until re-enrolled." The other offices are computed normally. | A student on leave is not enrolled this term |
| 4 | Emerging technology (group needs 2) | QR clearance slip + mobile-friendly responsive UI | Easy with plain HTML/JS; fits phone use |
| 5 | Offices | Registrar, Library, Accounting, Student Affairs | The group scope includes Student Affairs |
| 6 | User roles | student, staff (one office each), admin | Group needs 3 roles |
| 7 | Master record | The Registrar list. Names, program and year always come from it, never from the Library or Accounting file. A student not in it is rejected. | One source of truth |
| 8 | Overall status | CLEARED only if all 4 offices are CLEARED | Simple rule, easy to explain |
| 9 | Student with no record in an office | CLEARED, reason "No record in <office>". Student Affairs is CLEARED for everyone until staff add a hold. | Absence of a record means no obligation |
| 10 | Duplicate records in a file | The first valid record is kept, later ones are rejected (`DUPLICATE`) | Predictable and logged |
| 11 | Staff sign-off or hold | Saved as `MANUAL`. An import never overwrites it. Every action goes to the audit log. | Staff decisions beat nightly files; R16 |
| 12 | Rejected records | Logged with all reason codes, shown to admin; never change a clearance row | R9 |
| 13 | Refused import files | Moved to `archive/rejected/`; successful files to `archive/<timestamp>/`. A file with a missing manifest or missing key stays in `drop_folder/` (retry later). | Keeps evidence, avoids endless re-checks |
| 14 | Replay protection | The manifest nonce is stored only after a successful import | A tampered copy has the real file's nonce and must not block it |
| 15 | Manifest key | `STARTER_HMAC_KEY` in `.env`, set to the public demo key, for the starter files only. The Hub's own keys (`HUB_SECRET_KEY`) are different. | The starter files are signed with the demo key |
| 16 | Passwords and tokens | PBKDF2-SHA256 (600,000 rounds, per-user salt); tokens expire after 30 minutes; 5 failed logins in 10 minutes block a username | R12 |
| 17 | Clearance deadline | N working days (default **15**, set via `CLEARANCE_WORKING_DAYS` or settings table). The start date is not counted. If no start date is set, the first computation day is saved so the deadline stays fixed. Holidays from Nager.Date (cached); if unavailable, only weekends are skipped and `holidays_checked=false`. | R6; configurable |
| 18 | Holidays | Nager.Date for PH, cached in `holidays_cache`. On failure the cache is used when present; otherwise weekends only. | R5/R6 error handling |
| 19 | Slip | Valid 30 days; issued only when overall is CLEARED (else 409); verified by token or short code via **POST** `/slip/verify`; student must still be CLEARED at verify time. QR returned as SVG. | R15 |
| 20 | Registrar report | One row **per student** (offices as columns); masked IDs (`2024-***81`); no names or reasons. **Admin only**. Each download is audit logged. | R10, R16 |
| 21 | API shape | 12 endpoints under `/api/v1` (health, login, me/clearance, students/.../clearance, clearance list, signoff, hold, me/slip, slip/verify, reports, audit-log, imports/rejects). Errors are `{"error", "code"}`. No standalone `/deadline` endpoint — deadline is embedded in `/me/clearance`. | R7 |
| 22 | Frontend and API | Frontend calls only the Hub API. Served on port 5500 (CORS default); API on port 5000. | R8 |
| 23 | Showing text from the server | Clients use `textContent` / safe DOM builders (`h()`), never `innerHTML` | Prevents XSS (R11) |
| 24 | Demo accounts | `admin1`, `registrar1`, `librarian1`, `cashier1`, `osa1`, and one student account per student ID. Passwords from `.env` (`ADMIN_PASSWORD`, `REGISTRAR_PASSWORD`, …, `STUDENT_PASSWORD`). | Demo only; never committed |
| 25 | Secrets | Only in `.env`, never committed. `.env.example` has placeholders. | -10 points if a secret is in Git history |
| 26 | HTTPS | Required when deployed; local demo runs on HTTP | R13 |

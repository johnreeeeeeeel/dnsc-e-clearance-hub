# Team Decisions

Project: DNSC e-Clearance Hub (IT312 Final Project, Track A, group of 5)
Repository: https://github.com/johnreeeeeeeel/dnsc-e-clearance-hub
Last updated: 2026-11-28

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
| 4 | Emerging technology (group needs 2) | QR clearance slip + mobile-friendly PWA | Easy with plain HTML/JS; fits phone use |
| 5 | Offices | Registrar, Library, Accounting, Student Affairs | The group scope includes Student Affairs |
| 6 | User roles | student, staff (one office each), admin | Group needs 3 roles |
| 7 | Master record | The Registrar list. Names, program and year always come from it, never from the Library or Accounting file. A student not in it is rejected. | One source of truth |
| 8 | Overall status | CLEARED only if all 4 offices are CLEARED | Simple rule, easy to explain |
| 9 | Student with no record in an office | CLEARED, reason "No record in <office>". Student Affairs is CLEARED for everyone until staff add a hold. | Absence of a record means no obligation |
| 10 | Duplicate records in a file | The first valid record is kept, later ones are rejected (`DUPLICATE`) | Predictable and logged |
| 11 | Staff sign-off or hold | Saved as `MANUAL`. An import never overwrites it. Every action goes to the audit log. | Staff decisions beat nightly files; R16 |
| 12 | Rejected records | Logged with all reason codes, shown to admin; never change a clearance row | R9 |
| 13 | Refused import files | Moved to `quarantine/`; successful files to `archive/`. A file with a missing manifest stays in `drop_folder/` (the manifest may still arrive). | Keeps evidence, avoids endless re-checks |
| 14 | Replay protection | The manifest nonce is stored only after a successful import | A tampered copy has the real file's nonce and must not block it |
| 15 | Manifest key | `STARTER_HMAC_KEY` in `.env`, set to the public demo key, for the starter files only. The Hub's own keys (`HUB_HMAC_KEY`, `HUB_SECRET_KEY`) are different. | The starter files are signed with the demo key |
| 16 | Passwords and tokens | PBKDF2-SHA256 (600,000 rounds, per-user salt); tokens expire after 30 minutes; 5 failed logins in 10 minutes block a username | R12 |
| 17 | Clearance deadline | N = 5 working days. The start date is not counted. The start date is a setting (`python scripts/set_deadline.py 2026-11-27`) and defaults to today. | R6; admin controls the date |
| 18 | Holidays | Nager.Date for PH, saved for 24 hours. If the API is down, the saved copy is used. | R5/R6 error handling |
| 19 | Slip | Valid 30 days; verified by token or short code; the student must still be CLEARED | R15 |
| 20 | Registrar report | One row per student and office; masked IDs (`2024-***81`); no names or reasons. Admin and Registrar staff may download; each download is audit logged. | R10, R16 |
| 21 | API shape | 13 endpoints under `/api/v1`; errors are `{"error", "code"}` | R7 (group needs 8+) |
| 22 | Frontend and API | Frontend calls only the Hub API. Served on port 5500 (CORS default); API on port 5000. | R8 |
| 23 | Showing text from the server | Clients use `textContent`, never `innerHTML` | Prevents XSS (R11) |
| 24 | Demo accounts | `admin1`, `registrar1`, `librarian1`, `cashier1`, `osa1`, and one student account per student ID, all with the `DEMO_PASSWORD` from `.env` | Demo only; never committed |
| 25 | Secrets | Only in `.env`, never committed. `.env.example` has placeholders. | -10 points if a secret is in Git history |
| 26 | HTTPS | Required when deployed; local demo runs on HTTP | R13 |

## 3. Working agreements

- Each member works only on their own files and commits their own code (Git history is checked; a member with no commits in their role gets 0 for the individual score).
- One branch per person or task (for example `feature/api-slip`); merge with a pull request that another member reviews.
- Commit small and often, with clear messages such as `Add Registrar client retry on 503`.
- Never commit `.env`, a key, a password, `hub.db`, logs or archived files.
- All tests must pass before merging: `python -m unittest discover -s backend\tests -v`.
- Starter files are signed byte for byte. `.gitattributes` keeps them unchanged (no CRLF conversion).
- Weekly check-in led by the project lead until the code freeze in Week 17.

## 4. Open items

| Item | Owner | Due |
|---|---|---|
| Copy the original starter files to a separate test-data folder before the automation script starts moving files out of `drop_folder/` | Joviet | Before running the script on real files |
| Draw the real architecture diagram for the final PDF | Feby | Week 17 |
| Confirm the QR image is drawn on the server (`pip install qrcode`) or in the browser | Mike, Jhon Rex | Week 17 |
| Set the real clearance start date | Joviet | Before the demo |
| Split the 30 raters among members and start the rater list | All | Week 16 |
| Write `test_report.md` from the test results | Jhon Rex | Week 17 |
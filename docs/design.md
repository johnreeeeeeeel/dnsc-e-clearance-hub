# Solution Design (R3, R4)

Owner: Feby Johnrel Malbino (Project lead / architect)
Project: DNSC e-Clearance Hub, IT312 Final Project, Track A (group)
Last updated: 2026-11-28
Related: `mapping_spec.md` (R9), `api_spec.md` (R7), `decisions.md`, `test_report.md` (R17)

## 1. Problem

At the end of every semester, DNSC students need clearance before exams or graduation. Today a student carries a paper form to several offices for signatures, and each office checks its own records first.

- Lines are long in the last week.
- Offices close on holidays that students forget about.
- A lost form means starting over.
- The offices cannot share data, because each one runs a different system and stores data in a different format (JSON API, XML file, CSV file, manual entry).

## 2. Stakeholders

| Stakeholder | Need |
|---|---|
| Students | See one clearance status from a phone, know exactly what is holding them, know the deadline |
| Registrar | Master student list; downloads the clearance report |
| Library | Keeps its own system; its nightly XML export is read by the Hub |
| Accounting / Cashier | Keeps its own spreadsheet; its daily CSV export is read by the Hub |
| Student Affairs | Records organization memberships and unreturned equipment in the Hub form |
| Hub admin / IT | Manages users, imports, reports and the audit log |
| Instructors and raters | Evaluate the system |

## 3. Objectives, scope and limitations

Objectives:
1. Pull the official student list from the Registrar API (master record).
2. Import the Library XML and Accounting CSV automatically into one common schema, logging every rejected record with a reason.
3. Compute CLEARED or HOLD per office and overall.
4. Provide a secured REST API for students, office staff and the Registrar.
5. Give students a mobile-friendly client and a verifiable clearance slip.
6. Set the clearance deadline using the Nager.Date holidays API (weekends and Philippine holidays skipped).
7. Protect everything: hashed passwords, roles, parameterized queries, signed import files, masked IDs, audit log.

In scope: 4 offices (Registrar, Library, Accounting, Student Affairs), 3 roles (student, staff, admin).

Limitations:
- Synthetic data only; the Hub is not connected to real DNSC systems.
- The office systems stay as they are: the Hub only reads their exports.
- Student Affairs has no export; staff enter its holds by hand.
- No email or SMS notifications.
- Demo accounts share one demo password; real accounts would need individual passwords or single sign-on.

## 4. Architecture

```
 SOURCES (they stay as they are)
 +---------------+  +--------------+  +--------------+  +-------------------+
 | Registrar API |  | Library XML  |  | Accounting   |  | Nager.Date API    |
 | JSON, REST    |  | nightly file |  | CSV daily    |  | JSON, PH holidays |
 +-------+-------+  +------+-------+  +------+-------+  +---------+---------+
         |                 |                 |                    |
         |          +------v-----------------v------+             |
         |          | Automation scripts (R1, R2)   |             |
         |          | verify manifest, run importers|             |
         |          | log, archive / quarantine,    |             |
         |          | daily HOLD summary            |             |
         |          +---------------+---------------+             |
 +-------v--------------------------v-----------------------------v---------+
 | e-Clearance Hub  (Python Flask + SQLite)                                  |
 |  Registrar client   Importers + mappers   Deadline service                |
 |  (R5)               (R9)                  (R6)                            |
 |        \                  |                  /                            |
 |         +--------> Clearance database <-----+                             |
 |                    (parameterized queries)                                |
 |  Clearance logic   Slip service    Report builder                         |
 |  Security layer: PBKDF2 passwords, tokens, roles, HMAC checks, masking,   |
 |                  audit log                                                |
 |  Hub REST API  (13 endpoints, R7)                                         |
 +-----------+-----------------------+----------------------+----------------+
             |                       |                      |
     Student client          Staff client            Admin / Registrar client
     (QR slip, PWA)        (sign off / hold)        (reports, audit log)
          HTML + CSS + JS, calls ONLY the Hub REST API (R8)
```

Rule: office files reach the Hub only through the automation script and importers. Every client reaches data only through the Hub REST API, never the database.

Code map: `backend/` (app.py routes; db.py; config.py; security.py; registrar_client.py; holidays.py; clearance.py; slips.py; reports.py; importers/), `frontend/`, `scripts/`, `mock_registrar/`, `drop_folder/`, `archive/`, `quarantine/`, `logs/`.

## 5. Data flow

1. **Registrar sync.** The Hub calls the Registrar API page by page (size 20), retries on 503 (waits `Retry-After`), handles 401, 404, timeouts and bad JSON, validates each record, and saves the 40 students plus the REGISTRAR clearance rows (LOA gives HOLD). Nothing is saved unless every page arrived.
2. **Drop folder.** The scheduled script finds new `.xml` and `.csv` files in `drop_folder/`.
3. **Manifest check.** For each file: signature, SHA-256 hash of the raw bytes, source, replay (nonce) and record count. A failed check refuses the whole file before any record is read.
4. **Import.** The importer maps each record to the common schema, validates it against the Registrar list, writes valid rows to `clearance` and rejected records to `reject_log` with reason codes. The import is all or nothing.
5. **Archive and log.** A successful file moves to `archive/`; a refused one moves to `quarantine/`. A timestamped log is written to `logs/`, and the nonce is stored so the same file cannot be imported twice.
6. **Status.** Overall status is computed from the 4 office rows. An office with no row counts as CLEARED.
7. **Deadline.** The deadline service gets Philippine holidays from Nager.Date (saved for 24 hours, and used when the API is down) and counts N = 5 working days from the start date.
8. **Clients.** The student logs in and sees status, reasons and the deadline, and (when CLEARED) a QR slip. Office staff sign off or put a hold, and every action is audit logged. The Registrar and admin download masked reports (CSV, JSON, XML).
9. **Slip check.** Any office scans the QR code or types the short code; the Hub verifies the signature, the expiry and that the student is still CLEARED.
10. **Daily summary.** A scheduled script writes a "students on HOLD" summary for each office.

## 6. Data model (SQLite)

| Table | Main columns |
|---|---|
| users | id, username (unique), password_hash, salt, role, office, created_at |
| students | student_id (PK), last_name, first_name, middle_initial, program_code, program_name, year_level, email, status, synced_at |
| clearance | student_id, office, status, reason, source, source_file, updated_at, updated_by (primary key: student_id + office) |
| reject_log | id, source, source_file, position, student_id, reasons (JSON list), logged_at |
| import_log | id, source_file, source, nonce (unique, NULL for refused files), accepted, rejected, result, run_at |
| audit_log | id, when, who, action, student_id, office, detail |
| holidays_cache | date (PK), name, year |
| slips | code (PK), student_id, issued_at, expires_at (epoch seconds) |
| settings | key, value (clearance_start_date, working_days, holidays_fetched_<year>) |

Database rules: foreign keys are on, offices and statuses are limited by CHECK constraints, and every query uses `?` placeholders.

## 7. Emerging technology (R4: the group needs 2)

### 7.1 QR clearance slip
- **What:** when all 4 offices are CLEARED, the student gets a slip: a signed token (HMAC-SHA256 over student ID, a slip code, issue time and expiry), shown as a QR code and as a short code (`K7QM-2WXP-9DTA`).
- **Why it fits:** the paper form is the core problem. The slip replaces it, cannot be forged without the Hub's key, and any office can verify it in seconds through `GET /slip/verify`. The check also confirms the student is still CLEARED, so a hold added later cancels the slip.
- **How it is built:** the token is produced by the Hub; the QR image is drawn from the token (server side with the `qrcode` library as an SVG, or in the browser). Slips are valid for 30 days; asking again returns the same slip.
- **Risk and plan B:** if the QR image cannot be drawn, the short code works on its own.

### 7.2 Mobile-friendly PWA
- **What:** the student page has a web app manifest and a service worker, so it can be installed on a phone home screen and still shows the last status when the connection is poor.
- **Why it fits:** students check status from phones, often with weak connections at the end of the semester. No app store is needed, and it uses plain HTML, CSS and JavaScript.
- **Risk and plan B:** the service worker caches only the page shell and the last status; if it causes problems, the page still works as a normal responsive web page.

## 8. Digital transformation impact

| Before | After |
|---|---|
| Student walks to 3 or 4 offices with a paper form | Student checks one status on a phone |
| Each office checks its own records at the counter | The Hub collects all office records automatically |
| Students forget holidays and miss office days | The deadline is shown and skips weekends and Philippine holidays |
| A lost form means starting again | Status is stored in the Hub; the slip can be shown again any time |
| Staff sign by hand and there is no record | Every sign-off and hold is in an audit log (who, what, when) |
| The Registrar compiles lists by hand | The Registrar downloads CSV, JSON or XML with masked IDs |

Impact on offices: no change to their own systems. They keep exporting the same files, and staff only handle exceptions (holds and sign-offs).

## 9. Security design (R11 to R16)

| Control | How |
|---|---|
| Passwords (R12) | PBKDF2-HMAC-SHA256, 600,000 rounds, random 16-byte salt per user, constant-time compare, same answer and time for unknown users |
| Sessions (R12) | Signed tokens, 30-minute expiry, role read from the database on every call, login blocked after 5 failures in 10 minutes |
| Role-based access (R12) | student, staff (one office), admin; checked on every endpoint |
| Input validation (R11) | Allow-lists for every body field, query parameter and path value; unknown parameters refused; body limit 16 KB |
| Imported files (R11, R14) | HMAC-signed manifest, hash of raw bytes, nonce replay protection, 20 MB limit, strict CSV header, XML DOCTYPE/ENTITY banned |
| Database (R13) | Parameterized queries only, foreign keys and CHECK constraints |
| Secrets (R13) | Only in `.env` (never committed); `.env.example` has placeholders; HTTPS when deployed |
| Slips (R15) | HMAC-signed, expiring, verified by the API; a "slip:" prefix separates them from login tokens |
| Masking and audit (R16) | Reports show `2024-***81`; every sign-off, hold and report download is logged with who, what, when |
| Errors | JSON error bodies; a 500 never shows internals |
| Browser | `Cache-Control: no-store`, `nosniff`, CORS limited to the frontend origin; clients show server text with `textContent` |

## 10. Implementation status (update before each checkpoint)

| Part | Requirement | Status |
|---|---|---|
| Database, config | R13 | Done, tested |
| Registrar client | R5 | Done, tested |
| Accounting and library importers, reject log | R9 | Done, tested |
| Manifest check with replay protection | R14 | Done, tested |
| Clearance logic | core | Done, tested |
| Login, tokens, roles | R12 | Done, tested |
| Sign-off, hold, list, audit log, reject log endpoints | R7, R16 | Done, tested |
| Holidays and deadline endpoint | R6 | In progress |
| Slip token, QR and verify endpoint | R15 | Planned |
| Reports and masking | R10, R16 | Planned |
| Automation script and daily HOLD summary | R1, R2 | Planned |
| Frontend (login, student, staff, admin) | R8 | Not started |
| Test report, user guide, final PDF | R17, R18 | Not started |

## 11. Schedule and risks

| Week | Target |
|---|---|
| 15 | Design, mapping spec, API spec |
| 16 | Importers, Registrar client, 3+ endpoints |
| 17 | Security, client, automation, tests; start raters; code freeze at the end |
| 18 | Final demo |

| Risk | Plan B |
|---|---|
| Registrar API returns 503 or is down | Retry with backoff; keep the last synced students; show a message |
| Nager.Date is unreachable | Use the saved holidays from the last successful call |
| QR library missing on a machine | The short code works without it; the browser can draw the QR |
| Network failure on demo day | Backup demo video; everything runs locally (mock Registrar, SQLite) |
| A teammate falls behind | Pair review at each checkpoint; the lead tracks progress weekly |
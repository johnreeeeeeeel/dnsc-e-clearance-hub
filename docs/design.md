# Solution Design (R3, R4)

Owner: Feby Johnrel Malbino (Project lead / architect)
Project: DNSC e-Clearance Hub, IT312 Final Project, Track A (group)

## 1. Problem

At the end of every semester, DNSC students need clearance before exams or graduation. Today a student carries a paper form to several offices for signatures. Each office checks its own records first.

- Lines are long in the last week.
- Offices close on holidays that students forget about.
- A lost form means starting over.
- The offices cannot share data, because each runs a different system and stores data in a different format (JSON API, XML file, CSV file, manual entry).

## 2. Stakeholders

| Stakeholder | Need |
|---|---|
| Students | See one clearance status from a phone, know what is holding them, know the deadline |
| Registrar | Master student list; downloads the clearance report |
| Library | Keeps its own system; its nightly XML export is read by the Hub |
| Accounting / Cashier | Keeps its own spreadsheet; its daily CSV export is read by the Hub |
| Student Affairs | Records organization memberships and unreturned equipment in the Hub form |
| Hub admin / IT | Manages users, imports, reports and the audit log |
| Instructors / raters | Evaluate the system |

## 3. Objectives and scope

Objectives:
1. Pull the official student list from the Registrar API (master record).
2. Import the Library XML and Accounting CSV automatically into one common schema, logging every rejected record.
3. Compute CLEARED or HOLD per office and overall.
4. Provide a secured REST API for students, office staff and the Registrar.
5. Give students a mobile-friendly web client and a verifiable clearance slip.
6. Set the clearance deadline using the Nager.Date holidays API (weekends and PH holidays skipped).
7. Protect everything: hashed passwords, roles, parameterized queries, signed import files, masked IDs, audit log.

In scope: 4 offices (Registrar, Library, Accounting, Student Affairs), 3 roles (student, staff, admin).
Limitations: synthetic data only; the office systems stay as they are (the Hub only reads their exports); the Hub is not connected to real DNSC systems; no email or SMS notifications.

## 4. Architecture

```
 SOURCES (stay as they are)
 +---------------+  +--------------+  +--------------+  +-------------------+
 | Registrar API |  | Library XML  |  | Accounting   |  | Nager.Date API    |
 | JSON, REST    |  | nightly file |  | CSV daily    |  | JSON, PH holidays |
 +-------+-------+  +------+-------+  +------+-------+  +---------+---------+
         |                 |                 |                    |
         |          +------v-----------------v------+             |
         |          | Automation script (R1, R2)    |             |
         |          | verify manifest, run importers|             |
         |          | log, archive                  |             |
         |          +---------------+---------------+             |
 +-------v--------------------------v-----------------------------v---------+
 | e-Clearance Hub  (Python Flask + SQLite)                                  |
 |  Registrar client   Importers + mappers   Deadline service                |
 |  (R5)               (R9)                  (R6)                            |
 |        \                  |                  /                            |
 |         +--------> Clearance database <-----+                             |
 |                    (parameterized queries)                                |
 |  Security layer: hashed passwords, roles, tokens, HMAC, audit log         |
 |  Hub REST API (13 endpoints, R7)                                          |
 +-----------+-----------------------+----------------------+----------------+
             |                       |                      |
     Student client          Staff client            Admin client
     (QR slip, PWA)        (sign off / hold)     (reports, audit log)
          HTML + CSS + JS, calls ONLY the Hub REST API (R8)
```

Rule: office files reach the Hub only through the automation script and importers. Every client reaches data only through the Hub REST API.

## 5. Data flow

1. **Registrar sync.** The Hub calls the Registrar API page by page (size 20), retries on 503 (waits `Retry-After`), handles 401, 404, timeouts and bad JSON, and saves the 40 students plus the REGISTRAR clearance rows (LOA gives HOLD).
2. **Drop folder.** The automation script (scheduled daily) finds new files in `drop_folder/`.
3. **Manifest check.** For each file: signature, SHA-256 hash, record count and nonce. A failed check rejects the whole file.
4. **Import.** The importer maps each record to the common schema, validates against the Registrar list, writes valid rows to `clearance`, and rejects bad rows to `reject_log` with reasons.
5. **Archive and log.** The file moves to `archive/`; a timestamped log is written to `logs/`; `import_log` stores the nonce.
6. **Status.** Overall status is computed from the 4 office rows.
7. **Deadline.** The Deadline service gets PH holidays from Nager.Date (cached) and computes N = 5 working days.
8. **Clients.** The student logs in and sees status, deadline and (when CLEARED) a QR slip. Office staff sign off or put a hold (audit logged). Admin downloads masked reports (CSV, JSON, XML).
9. **Daily summary.** A scheduled script writes a "students on HOLD" summary per office.

## 6. Data model (SQLite)

| Table | Main columns |
|---|---|
| users | id, username, password_hash, salt, role, office, created_at |
| students | student_id (PK), last_name, first_name, middle_initial, program_code, year_level, email, status |
| clearance | student_id, office, status, reason, source, source_file, updated_at, updated_by (unique per student + office) |
| reject_log | id, source, source_file, position, student_id, reasons, logged_at |
| import_log | id, source_file, source, nonce (unique), accepted, rejected, result, run_at |
| audit_log | id, when, who, action, student_id, office, detail |
| holidays_cache | date, name, year |

## 7. Emerging technology (R4: the group needs 2)

### 7.1 QR clearance slip
- **What:** once all 4 offices are CLEARED, the student gets a slip with a signed token (HMAC-SHA256 over student ID, issue time and expiry), shown as a QR code and a short code.
- **Why it fits:** the paper form is the core problem. A QR slip replaces it, cannot be forged without the Hub key, and any office can verify it in seconds through `GET /slip/verify`, even on a phone camera.
- **How it is built:** `qrcode` library on the server, or a small JS QR library in the page; token verified by the Hub only.
- **Risk and plan B:** if the QR image fails to render, the same token is shown as a copyable short code.

### 7.2 Mobile-friendly PWA
- **What:** the student page has a web app manifest and a service worker so it can be installed on a phone home screen and opens its last status when the connection is poor.
- **Why it fits:** students check status from phones, often with weak connections near the end of the semester. No app store is needed, and it uses plain HTML, CSS and JS.
- **Risk and plan B:** if the service worker causes problems, the page still works as a normal responsive web page.

## 8. Digital transformation impact

| Before | After |
|---|---|
| Student walks to 3 or 4 offices with a paper form | Student checks one status on a phone |
| Each office checks its own records at the counter | Hub collects all office records automatically |
| Students forget holidays and miss office days | Deadline is shown and skips weekends and PH holidays |
| Lost form means starting again | Status is stored in the Hub; slip can be re-issued |
| Staff sign by hand, no record | Every sign-off and hold is in an audit log (who, what, when) |
| Registrar compiles lists by hand | Registrar downloads CSV, JSON or XML report with masked IDs |

Impact on offices: no change to their own systems; they keep exporting the same files. Staff only handle exceptions (holds and sign-offs).

## 9. Technology and security summary

- Backend: Python 3, Flask, SQLite. Frontend: HTML, CSS, JavaScript.
- Passwords: PBKDF2-HMAC-SHA256 with a per-user salt. Tokens expire after 30 minutes. Roles: student, staff, admin.
- Parameterized queries only. Secrets only in `.env`. HTTPS when deployed.
- Signed import files (HMAC) with replay protection (nonce). Slip tokens signed with the Hub key.
- Student IDs are masked in reports (`2024-***81`).

## 10. Schedule and risks

| Week | Target |
|---|---|
| 15 | This design, mapping spec, API spec |
| 16 | Importers, Registrar client, 3+ endpoints |
| 17 | Security, client, automation, tests; start raters |
| 18 | Demo |

| Risk | Plan B |
|---|---|
| Registrar API returns 503 or is down | Retry with backoff; use last synced students; show message |
| Nager.Date is unreachable | Use cached holidays from the last successful call |
| Team member behind on their role | Pair review at each checkpoint; lead shares QA |

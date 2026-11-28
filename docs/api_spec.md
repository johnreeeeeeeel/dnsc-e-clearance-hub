# Hub REST API Specification (R7)

Owner: Mike Ceazar Diongzon (API developer). Security: Jason Bulay-og.
Last updated: 2026-11-28
Base URL (dev): `http://127.0.0.1:5000/api/v1`. All bodies are JSON (`Content-Type: application/json`) except report downloads.
Code: `backend/app.py` (routes), `backend/clearance.py`, `backend/security.py`, `backend/holidays.py`, `backend/slips.py`, `backend/reports.py`.

## 1. Conventions

**Authentication.** `POST /auth/login` returns a signed token. Send it on every other call: `Authorization: Bearer <token>`. Tokens expire after 30 minutes. The user's **role is read from the database on every call**, not trusted from the token.

**Roles.** `student` (username is the student ID), `staff` (belongs to one office), `admin`.

**Offices.** `REGISTRAR`, `LIBRARY`, `ACCOUNTING`, `STUDENT_AFFAIRS`. **Statuses.** `CLEARED`, `HOLD`.

**Error body (every error):**
```json
{ "error": "Short message", "code": "MACHINE_CODE" }
```
A 500 never includes internal details.

**Status codes.**

| Code | Meaning |
|---|---|
| 200 | OK |
| 400 | Bad input: failed validation, unknown or repeated query parameter, unknown body field |
| 401 | No, invalid or expired token; wrong login |
| 403 | Logged in, but wrong role or wrong office |
| 404 | Student or record not found; unknown path |
| 405 | Wrong HTTP method |
| 409 | Conflict (sign-off on an office that is already CLEARED) |
| 413 | Request body larger than 16 KB |
| 422 | Valid request but a rule blocks it (slip while on HOLD) |
| 429 | Too many failed logins |
| 500 | Server error |
| 503 | A needed service is unavailable (holidays API with no saved copy; slip key not set) |

**Error codes.** `BAD_INPUT`, `NO_TOKEN`, `BAD_TOKEN`, `TOKEN_EXPIRED`, `BAD_LOGIN`, `FORBIDDEN`, `NOT_FOUND`, `METHOD_NOT_ALLOWED`, `CONFLICT`, `NOT_CLEARED`, `TOO_MANY_ATTEMPTS`, `TOO_LARGE`, `HOLIDAYS_UNAVAILABLE`, `SLIP_UNAVAILABLE`, `SERVER_ERROR`.

**Input validation (R11, allow-lists).**

| Input | Rule |
|---|---|
| `student_id` (path, query) | `^\d{4}-\d{5}$` |
| `office` | one of the 4 offices (exact, upper case) |
| `status` | CLEARED or HOLD |
| `page` | whole number >= 1 (default 1) |
| `size` | whole number 1 to 50 (default 20) |
| `format` | csv, json or xml |
| `username` | `^[A-Za-z0-9._-]{1,64}$` |
| `password` | text, 1 to 128 characters |
| `note`, `reason` | text up to 200 characters, no control characters (`reason` at least 3) |
| slip `token` | letters, digits, `.`, `_`, `-`, up to 600 characters |
| slip `code` | `XXXX-XXXX-XXXX` (A to Z and 2 to 7) |
| Query string | only the parameters an endpoint lists; any other or repeated parameter gives 400 |
| Request body | absent or a JSON object with only the documented fields; extra fields give 400 |

**Security headers on every response:** `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`. CORS only for the origins in `CORS_ORIGINS` (default `http://127.0.0.1:5500` and `http://localhost:5500`).

**Display rule for clients.** Text from files and staff (hold reasons, reject-log `student_id`) is returned as plain data. Clients must show it as text (`textContent`), never as HTML.

## 2. Endpoint summary

| # | Method | Path | Role | Purpose |
|---|---|---|---|---|
| 1 | GET | /health | public | Server alive |
| 2 | POST | /auth/login | public | Get a token |
| 3 | GET | /me/clearance | student | Own status per office and overall |
| 4 | GET | /students/{student_id}/clearance | staff, admin | One student's status, full detail |
| 5 | GET | /clearance | staff (own office), admin | List by office and status, paged |
| 6 | POST | /clearance/{student_id}/{office}/signoff | staff (own office), admin | Mark an office CLEARED |
| 7 | POST | /clearance/{student_id}/{office}/hold | staff (own office), admin | Put an office on HOLD |
| 8 | GET | /deadline | any logged in | Clearance deadline |
| 9 | GET | /me/slip | student | Get the signed clearance slip |
| 10 | GET | /slip/verify | staff, admin | Verify a slip token or short code |
| 11 | GET | /reports/clearance | admin, Registrar staff | Report as CSV, JSON or XML, masked IDs |
| 12 | GET | /audit-log | admin | Sign-offs, holds and report downloads |
| 13 | GET | /imports/rejects | admin | Reject log from the importers |

Status of the code: endpoints 1 to 7, 12 and 13 are built and tested; 8 to 11 are specified here and built in Phase 3.

## 3. Endpoints

### 1. GET /health
No auth. **200** `{"status": "ok"}`

### 2. POST /auth/login
Request: `{ "username": "2024-45481", "password": "********" }` (exactly these two fields)
**200**
```json
{ "token": "<signed token>", "role": "student", "office": null, "expires_in": 1800 }
```
Errors: **400** wrong fields, wrong types or bad format; **401** `BAD_LOGIN` (the same message for a wrong password and an unknown user); **429** `TOO_MANY_ATTEMPTS` after 5 failed attempts for a username within 10 minutes, with a `Retry-After` header. A successful login resets the counter.
Passwords are stored as PBKDF2-HMAC-SHA256 (600,000 rounds, random 16-byte salt per user).

### 3. GET /me/clearance
Role: student. No query parameters. **200**
```json
{
  "student_id": "2025-81367",
  "name": "Morales, Ana C.",
  "program": "EDMATH",
  "year_level": 2,
  "overall": "HOLD",
  "overall_reason": "On hold at: Registrar, Library",
  "offices": [
    { "office": "REGISTRAR", "label": "Registrar", "status": "HOLD", "reason": "Student is on leave of absence; clearance not applicable until re-enrolled.", "updated_at": "2026-11-27T09:00:00+08:00" },
    { "office": "LIBRARY", "label": "Library", "status": "HOLD", "reason": "1 unreturned book(s); unpaid fines PHP 40.50", "updated_at": "2026-11-27T09:00:01+08:00" },
    { "office": "ACCOUNTING", "label": "Accounting", "status": "CLEARED", "reason": "No balance", "updated_at": "2026-11-27T09:00:02+08:00" },
    { "office": "STUDENT_AFFAIRS", "label": "Student Affairs", "status": "CLEARED", "reason": "No record in Student Affairs", "updated_at": null }
  ],
  "deadline": "2026-12-07"
}
```
Offices are always listed in this order. A student sees only these fields (no staff names, no source). `deadline` comes from saved holidays only (no internet call) and is `null` if none are saved yet; use endpoint 8 for the full answer.
Errors: 401, 403 (not a student), 400 (query string present), 404.

### 4. GET /students/{student_id}/clearance
Roles: staff, admin. Same body as endpoint 3, plus `registrar_status` and, in each office, `source` (IMPORT, MANUAL or DEFAULT) and `updated_by`. Errors: 400 bad ID, 401, 403 (students cannot use it, even for themselves), 404.

### 5. GET /clearance
Roles: staff (their own office only), admin.
Query: `office` (optional for admin; staff always get their own office and receive 403 for another), `status`, `page`, `size`.
**200**
```json
{ "page": 1, "size": 20, "total": 15,
  "data": [ { "student_id": "2024-26826", "name": "Dela Cruz, Ramil M.", "office": "LIBRARY", "status": "HOLD",
              "reason": "1 unreturned book(s); unpaid fines PHP 25.00", "source": "IMPORT",
              "updated_at": "2026-11-27T09:00:01+08:00", "updated_by": "system" } ] }
```
Students with no record in an office are listed as CLEARED with `source` DEFAULT. Errors: 400, 401, 403.

### 6. POST /clearance/{student_id}/{office}/signoff
Roles: staff of that office, admin. Request: `{ "note": "Paid at cashier, receipt 1234" }`. `note` is optional and the body may be left out. Any other field gives 400.
**200** `{"student_id": "2024-26826", "office": "LIBRARY", "status": "CLEARED"}`
Saves the row as `MANUAL` (an import can never overwrite it) and writes an audit entry (who, SIGNOFF, student, office, note).
Errors: 400, 401, 403 (other office, student), 404, **409** (office already CLEARED).

### 7. POST /clearance/{student_id}/{office}/hold
Roles: staff of that office, admin. Request: `{ "reason": "Unreturned laboratory equipment" }` (required, 3 to 200 characters). Any other field gives 400.
**200** `{"student_id": "2023-25851", "office": "STUDENT_AFFAIRS", "status": "HOLD"}`
Putting a hold on an office that is already on HOLD replaces the reason. Writes an audit entry (HOLD). Errors: 400, 401, 403, 404.

### 8. GET /deadline
Any logged-in role. No query parameters. **200**
```json
{ "start_date": "2026-11-27", "working_days": 5, "deadline": "2026-12-07",
  "skipped": [ { "date": "2026-11-30", "reason": "Bonifacio Day" } ],
  "holidays_source": "api" }
```
Rule: the start date is **not counted**; day 1 is the next day that is not a Saturday, Sunday or Philippine public holiday. Example: start Fri 2026-11-27, Mon 11-30 is a holiday, so day 1 is Tue 12-01 and day 5 is Mon 12-07. `skipped` lists holidays that fell on weekdays.
Start date and N come from the settings table (`python scripts/set_deadline.py 2026-11-27 5`). If no start date is set, today's date (Philippine time) is used, so the deadline moves each day until an admin sets one. N defaults to 5.
Holidays come from `https://date.nager.at/api/v3/PublicHolidays/<year>/PH`, are saved in `holidays_cache`, and a saved copy younger than 24 hours is used without calling the API. A year is loaded only when the count reaches it (December starts need next year's January). `holidays_source` is `api` when fetched during this call and `cache` otherwise, including when the service is down.
Errors: 401, 400, **503** `HOLIDAYS_UNAVAILABLE` (service down and nothing saved for a needed year).

### 9. GET /me/slip
Role: student. No query parameters. Allowed only when the student's overall status is CLEARED. **200**
```json
{ "student_id": "2023-25851",
  "issued_at": "2026-11-27T10:00:00+08:00",
  "expires_at": "2026-12-27T10:00:00+08:00",
  "token": "<payload>.<signature>",
  "short_code": "K7QM-2WXP-9DTA",
  "qr_text": "<same as token>",
  "qr_image": "data:image/svg+xml;base64,..." }
```
Token: `base64url(JSON {sid, code, iat, exp}) + "." + base64url(HMAC-SHA256)`, signed with `HUB_HMAC_KEY` with a "slip:" prefix, so it cannot be confused with a login token. The slip is valid for 30 days. Calling again returns the same slip while it is still valid. `qr_image` is `null` if the server has no QR library; clients can draw a QR from `qr_text`.
Errors: 401, 403, **422** `NOT_CLEARED` with `"holds": ["Library", ...]`, 503 `SLIP_UNAVAILABLE` (`HUB_HMAC_KEY` missing).

### 10. GET /slip/verify
Roles: staff, admin (any office). Query: **exactly one** of `token` or `code`. **200**
```json
{ "valid": true, "student_id": "2023-***51", "name": "Morales, Paolo G.", "overall": "CLEARED",
  "expires_at": "2026-12-27T10:00:00+08:00" }
```
`valid` is `false` (still **200**) with a `"reason"`: `BAD_SIGNATURE` (token altered; no student details are returned), `EXPIRED`, `UNKNOWN_SLIP` (signature fine but no such slip stored), `NOT_FOUND` (unknown short code), or `NOT_CLEARED` (the student has a new hold since the slip was issued). The student ID is masked in the answer.
Errors: 400 (neither or both parameters, bad format), 401, 403.

### 11. GET /reports/clearance
Roles: admin, and staff whose office is REGISTRAR. Query: `format` (csv, json or xml; default json), `office`, `status`.
Returns a file with `Content-Type` `text/csv`, `application/json` or `application/xml` and `Content-Disposition: attachment; filename="clearance_report_2026-11-28.csv"`. One row per student and office: `student_id` (**masked** `2024-***81`), `program`, `year_level`, `office`, `status`, `overall`. No names, no real IDs, no reasons. See mapping spec section 9.
Every download is written to the audit log (action REPORT, detail `format=csv`).
Errors: 400, 401, 403 (other roles and other offices' staff).

### 12. GET /audit-log
Role: admin. Query: `page`, `size`. Newest first. **200**
```json
{ "page": 1, "size": 20, "total": 3,
  "data": [ { "when": "2026-11-27T10:15:00+08:00", "who": "librarian1", "action": "SIGNOFF",
              "student_id": "2024-26826", "office": "LIBRARY", "detail": "Book returned" } ] }
```
`action` is SIGNOFF, HOLD or REPORT. Failed attempts (400, 403, 409) write nothing.

### 13. GET /imports/rejects
Role: admin. Query: `source` (library, accounting or registrar), `page`, `size`. **200**
```json
{ "page": 1, "size": 20, "total": 4,
  "data": [ { "source": "library", "source_file": "library_export_2026-11-20.xml", "position": "LIB-0028",
              "student_id": "2024-99999", "reasons": ["NOT_IN_REGISTRAR", "UNKNOWN_PROGRAM", "BAD_DATE"],
              "logged_at": "2026-11-27T22:00:30+08:00" } ] }
```
`student_id` is shown exactly as it appeared in the file, so it can contain anything.

## 4. Roles at a glance

| Endpoint | student | staff (own office) | staff (other office) | admin |
|---|---|---|---|---|
| 3 /me/clearance | yes | 403 | 403 | 403 |
| 4 /students/{id}/clearance | 403 | yes | yes | yes |
| 5 /clearance | 403 | yes | 403 | yes |
| 6, 7 sign-off, hold | 403 | yes | 403 | yes |
| 8 /deadline | yes | yes | yes | yes |
| 9 /me/slip | yes | 403 | 403 | 403 |
| 10 /slip/verify | 403 | yes | yes | yes |
| 11 /reports/clearance | 403 | Registrar staff only | 403 | yes |
| 12, 13 audit, rejects | 403 | 403 | 403 | yes |

(Staff at "other office" means not Registrar for endpoint 11. Endpoints 4 and 10 are open to staff of any office.)

## 5. Security tests tied to this API (feed R17)

| Test | Expected |
|---|---|
| Call endpoints 3 to 13 with no token | 401 |
| Student calls endpoints 4, 5, 6, 7, 10, 11, 12, 13 | 403 |
| Library staff signs off an ACCOUNTING row | 403, no audit entry |
| Expired token | 401 `TOKEN_EXPIRED` |
| Token signed with another secret, or edited | 401 |
| Token claims admin but the database says student | 403 (role from the database) |
| `student_id` of `' OR 1=1 --` (path or body) | 400 |
| SQL text in a hold reason | stored as text; tables intact |
| Unknown body field or query parameter | 400 |
| 6 wrong passwords in a row | the 6th gives 429, even with the right password |
| Slip token with one character changed | `valid: false`, `BAD_SIGNATURE` |
| Slip while on HOLD | 422 |
| Report contains a real student ID or name | never (checked in tests) |
| Body larger than 16 KB | 413 |

## 6. Calls the Hub makes to other systems

| System | Used for | Error handling |
|---|---|---|
| Registrar mock API (`REGISTRAR_API_URL`, header `X-API-Key`) | Student master list, paged 20 at a time | 503 and 5xx retried (up to 4 tries, waits `Retry-After`, capped at 10 s), timeout 5 s, connection errors retried, 401 / 404 / 400 stop at once, bad JSON or wrong shape rejected, nothing saved if any page fails |
| Nager.Date `PublicHolidays/{year}/PH` | Holidays for the deadline | 3 tries with waits, 4xx stops, bad JSON rejected, saved copy used if the service is down |
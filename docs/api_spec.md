# Hub REST API Specification (R7)

Code: `backend/app.py` (routes), `backend/clearance.py`, `backend/security.py`, `backend/holidays.py`, `backend/slips.py`, `backend/reports.py`.

## 1. Conventions

**Authentication.** `POST /auth/login` returns a signed token. Send it on every other call: `Authorization: Bearer <token>`. Tokens expire after 30 minutes (`TOKEN_TTL = 1800`). The user's **role is read from the database on every call**, not trusted from the token.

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
| 400 | Bad input |
| 401 | No, invalid or expired token; wrong login |
| 403 | Logged in, but wrong role or wrong office |
| 404 | Student or record not found; unknown path |
| 405 | Wrong HTTP method |
| 409 | Conflict (sign-off on an office that is already CLEARED; slip while not fully cleared) |
| 413 | Request body larger than 16 KB |
| 429 | Too many failed logins |
| 500 | Server error |
| 503 | A needed service is unavailable (e.g. QR library missing) |

**Input validation (R11, allow-lists).**

| Input | Rule |
|---|---|
| `student_id` (path) | `^\d{4}-\d{5}$` |
| `office` | one of the 4 offices (exact, upper case) |
| `status` | CLEARED or HOLD |
| `page` | whole number >= 1 (default 1) |
| `size` | whole number 1 to 50 (default 20) |
| `format` | csv, json or xml |
| `username` | `^[A-Za-z0-9._-]{1,64}$` |
| `password` | text, 1 to 128 characters |
| `note`, `reason` | text up to 200 characters; reason at least 3 |
| slip `token` | string, 1 to 1024 characters |
| slip `code` | `XXXX-XXXX-XXXX` (A–Z and 2–7) |
| Query string | only the parameters an endpoint lists |
| Request body | absent or a JSON object with only the documented fields |

## 2. Endpoints

### 1. GET /health
No auth. **200** `{"status": "ok"}`

### 2. POST /auth/login
Request: `{ "username": "2024-45481", "password": "********" }` (exactly these two fields).
**200**
```json
{ "token": "<signed token>", "role": "student", "office": null, "expires_in": 1800 }
```
Errors: **400** wrong fields, wrong types or bad format; **401** `BAD_LOGIN` (same message for wrong password and unknown user); **429** `TOO_MANY_ATTEMPTS` after 5 failed attempts for a username within 10 minutes, with a `Retry-After` header. A successful login resets the counter.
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
  "deadline": {
    "deadline": "2026-12-07",
    "days_left": 5,
    "overdue": false,
    "holidays_checked": true
  },
  "offices": [
    { "office": "REGISTRAR", "label": "Registrar", "status": "HOLD", "reason": "Student is on leave of absence; clearance not applicable until re-enrolled.", "updated_at": "2026-11-27T09:00:00+08:00" },
    { "office": "LIBRARY", "label": "Library", "status": "HOLD", "reason": "1 unreturned book(s); unpaid fines PHP 40.50", "updated_at": "2026-11-27T09:00:01+08:00" },
    { "office": "ACCOUNTING", "label": "Accounting", "status": "CLEARED", "reason": "No balance", "updated_at": "2026-11-27T09:00:02+08:00" },
    { "office": "STUDENT_AFFAIRS", "label": "Student Affairs", "status": "CLEARED", "reason": "No record in Student Affairs", "updated_at": null }
  ]
}
```
Offices are always listed in fixed order. A student sees only these fields (no staff names, no `source`, no `updated_by`).  
`deadline` is computed by `holidays.deadline_info()`: N working days (default **15**, configurable via `CLEARANCE_WORKING_DAYS` or the settings table) after the start date, skipping weekends and Philippine holidays from Nager.Date (cached). If holidays for a needed year cannot be loaded, `holidays_checked` is `false` and only weekends are skipped. If no start date is set, the first computation day is saved so the deadline stays fixed.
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
Roles: staff of that office, admin. Request: `{ "note": "Paid at cashier, receipt 1234" }` (exactly the field `note`; optional content). Any other field gives 400.
**200** `{"student_id": "2024-26826", "office": "LIBRARY", "status": "CLEARED"}`
Saves the row as `MANUAL` (an import can never overwrite it) and writes an audit entry (who, SIGNOFF, student, office, note).
Errors: 400, 401, 403 (other office, student), 404, **409** (office already CLEARED).

### 7. POST /clearance/{student_id}/{office}/hold
Roles: staff of that office, admin. Request: `{ "reason": "Unreturned laboratory equipment" }` (required, 3 to 200 characters). Any other field gives 400.
**200** `{"student_id": "2023-25851", "office": "STUDENT_AFFAIRS", "status": "HOLD"}`
Putting a hold on an office that is already on HOLD replaces the reason. Writes an audit entry (HOLD). Errors: 400, 401, 403, 404.

### 8. GET /me/slip
Role: student. No query parameters. Allowed only when the student's overall status is CLEARED. **200**
```json
{
  "token": "<payload>.<signature>",
  "short_code": "K7QM-2WXP-9DTA",
  "qr_svg": "<svg ...>...</svg>",
  "expires_at": "2026-12-27T10:00:00+08:00",
  "expires_in": 2592000
}
```
Token is HMAC-SHA256 signed (`typ: "slip"`) so a login token can never be used as a slip. Valid for 30 days. Calling again returns the same slip while it is still valid. New issues are audit-logged as `SLIP_ISSUED`.
Errors: 401, 403, **409** `NOT_CLEARED` ("Your slip is available once all four offices have cleared you"), 503 `NO_QR_LIBRARY` if the `qrcode` package is missing.

### 9. POST /slip/verify
Roles: staff, admin (any office). Request body: **exactly one** of `{ "token": "..." }` or `{ "code": "XXXX-XXXX-XXXX" }`.
**200** (always; validity is inside the body)
```json
{ "valid": true, "student_id": "2023-25851", "name": "Morales, Paolo G.",
  "program": "EDMATH", "year_level": 4,
  "expires_at": "2026-12-27T10:00:00+08:00" }
```
or
```json
{ "valid": false, "reason": "BAD_SIGNATURE", "message": "This is not a valid slip" }
```
`reason` values: `BAD_SIGNATURE`, `EXPIRED`, `UNKNOWN_SLIP`, `NOT_FOUND`, `NOT_CLEARED` (a hold was placed after the slip was issued), `NOT_FOUND` (student missing). Errors: 400 (neither/both/extra fields, bad format), 401, 403.

### 10. GET /reports/clearance
Role: **admin only**. Query: `format` (csv, json or xml; default **csv**). No other query parameters.
Returns a file with the appropriate `Content-Type` and `Content-Disposition: attachment; filename="clearance_report.<fmt>"`.
One **row per student**. Columns: `student` (masked `2024-***81`), `program`, `year_level`, `overall`, then one column per office (`registrar`, `library`, `accounting`, `student_affairs`) with the status. No names, no real IDs, no reasons.
Every download is written to the audit log (action REPORT, detail = format).
Errors: 400, 401, 403.

### 11. GET /audit-log
Role: admin. Query: `page`, `size`. Newest first. **200**
```json
{ "page": 1, "size": 20, "total": 3,
  "data": [ { "when": "2026-11-27T10:15:00+08:00", "who": "librarian1", "action": "SIGNOFF",
              "student_id": "2024-26826", "office": "LIBRARY", "detail": "Book returned" } ] }
```
`action` is SIGNOFF, HOLD, REPORT or SLIP_ISSUED. Failed attempts (400, 403, 409) write nothing.

### 12. GET /imports/rejects
Role: admin. Query: `source` (library, accounting or registrar), `page`, `size`. **200**
```json
{ "page": 1, "size": 20, "total": 4,
  "data": [ { "source": "library", "source_file": "library_export_2026-11-20.xml", "position": "LIB-0028",
              "student_id": "2024-99999", "reasons": ["NOT_IN_REGISTRAR", "UNKNOWN_PROGRAM", "BAD_DATE"],
              "logged_at": "2026-11-27T22:00:30+08:00" } ] }
```
`student_id` is shown exactly as it appeared in the file.

## 3. Roles at a glance

| Endpoint | student | staff (own office) | staff (other office) | admin |
|---|---|---|---|---|
| 3 /me/clearance | yes | 403 | 403 | 403 |
| 4 /students/{id}/clearance | 403 | yes | yes | yes |
| 5 /clearance | 403 | yes | 403 | yes |
| 6, 7 sign-off, hold | 403 | yes | 403 | yes |
| 8 /me/slip | yes | 403 | 403 | 403 |
| 9 /slip/verify | 403 | yes | yes | yes |
| 10 /reports/clearance | 403 | 403 | 403 | yes |
| 11, 12 audit, rejects | 403 | 403 | 403 | yes |

## 4. Security tests tied to this API (feed R17)

| Test | Expected |
|---|---|
| Call endpoints 3–12 with no token | 401 |
| Student calls endpoints 4, 5, 6, 7, 9, 10, 11, 12 | 403 |
| Library staff signs off an ACCOUNTING row | 403, no audit entry |
| Expired token | 401 `TOKEN_EXPIRED` |
| Token signed with another secret, or edited | 401 |
| Token claims admin but the database says student | 403 (role from the database) |
| `student_id` of `' OR 1=1 --` (path) | 400 |
| SQL text in a hold reason | stored as text; tables intact |
| Unknown body field or query parameter | 400 |
| 6 wrong passwords in a row | the 6th gives 429, even with the right password |
| Slip token with one character changed | `valid: false`, `BAD_SIGNATURE` |
| Slip while on HOLD | 409 `NOT_CLEARED` |
| Report contains a real student ID or name | never (checked in tests) |
| Body larger than 16 KB | 413 |

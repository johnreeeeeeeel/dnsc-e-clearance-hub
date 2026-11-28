# Hub REST API Specification (R7)

Owner: Mike Ceazar Diongzon (API developer). Security: Jason Bulay-og.
Base URL (dev): `http://127.0.0.1:5000/api/v1`. All bodies are JSON (`Content-Type: application/json`), except report downloads.

## 1. Conventions

**Authentication:** `POST /auth/login` returns a signed token. Send it on every other call as `Authorization: Bearer <token>`. Tokens expire after 30 minutes.

**Roles:** `student`, `staff` (belongs to one office), `admin`.

**Offices:** `REGISTRAR`, `LIBRARY`, `ACCOUNTING`, `STUDENT_AFFAIRS`.

**Status values:** `CLEARED`, `HOLD`.

**Error body (every error):**
```json
{ "error": "Short message", "code": "MACHINE_CODE" }
```

**Status codes used:**

| Code | Meaning |
|---|---|
| 200 | OK |
| 201 | Created |
| 400 | Bad input (failed validation) |
| 401 | Missing, invalid or expired token; wrong login |
| 403 | Logged in but wrong role or wrong office |
| 404 | Student or record not found |
| 409 | Conflict (e.g. clearing a student already CLEARED) |
| 422 | Valid JSON but a rule is broken (e.g. slip requested while on HOLD) |
| 429 | Too many failed logins |
| 500 | Server error (no internal details in the body) |

**Validation (R11):** every body field and query parameter is checked against an allow-list (type, length, pattern). `student_id` must match `^\d{4}-\d{5}$`, `office` must be one of the 4 values, `format` one of csv, json, xml, `size` 1 to 50. Unknown fields are rejected with 400.

## 2. Endpoint summary

| # | Method | Path | Role | Purpose |
|---|---|---|---|---|
| 1 | GET | /health | public | Server alive |
| 2 | POST | /auth/login | public | Get a token |
| 3 | GET | /me/clearance | student | Own status per office and overall |
| 4 | GET | /students/{student_id}/clearance | staff, admin | One student's status |
| 5 | GET | /clearance | staff, admin | List by office and status (paged) |
| 6 | POST | /clearance/{student_id}/{office}/signoff | staff (own office), admin | Mark an office CLEARED |
| 7 | POST | /clearance/{student_id}/{office}/hold | staff (own office), admin | Put an office on HOLD |
| 8 | GET | /deadline | any logged in | Clearance deadline |
| 9 | GET | /me/slip | student | Get the signed clearance slip |
| 10 | GET | /slip/verify | staff, admin | Verify a slip token |
| 11 | GET | /reports/clearance | admin | Registrar report (CSV, JSON, XML), masked IDs |
| 12 | GET | /audit-log | admin | Sign-offs and holds (who, what, when) |
| 13 | GET | /imports/rejects | admin | Reject log from the importers |

## 3. Endpoints

### 1. GET /health
No auth. **200** `{"status": "ok"}`

### 2. POST /auth/login
Request:
```json
{ "username": "2024-45481", "password": "********" }
```
**200**
```json
{ "token": "<signed token>", "role": "student", "office": null, "expires_in": 1800 }
```
Errors: 400 missing or malformed fields; 401 wrong username or password (same message for both); 429 after 5 failed attempts in 10 minutes.
Student usernames are their student ID. Staff and admin usernames are set by the admin.

### 3. GET /me/clearance
Role: student. **200**
```json
{
  "student_id": "2024-45481",
  "name": "Dela Cruz, Mark C.",
  "program": "IS",
  "overall": "HOLD",
  "offices": [
    { "office": "REGISTRAR", "status": "CLEARED", "reason": "Enrolled", "updated_at": "2026-11-21T08:00:00+08:00" },
    { "office": "LIBRARY", "status": "HOLD", "reason": "1 unreturned book(s); unpaid fines PHP 40.50", "updated_at": "2026-11-21T08:00:00+08:00" }
  ],
  "deadline": "2026-12-07"
}
```
Errors: 401, 403 (not a student).

### 4. GET /students/{student_id}/clearance
Roles: staff, admin. Same body as endpoint 3. Errors: 400 bad ID format, 401, 403, 404.

### 5. GET /clearance
Roles: staff (their own office only), admin.
Query: `office` (optional for admin), `status` (CLEARED or HOLD), `page` (default 1), `size` (default 20, max 50).
**200**
```json
{ "page": 1, "size": 20, "total": 12, "data": [ { "student_id": "2024-45481", "office": "LIBRARY", "status": "HOLD", "reason": "..." } ] }
```
Errors: 400, 401, 403.

### 6. POST /clearance/{student_id}/{office}/signoff
Roles: staff of that office, admin. Request: `{ "note": "Paid at cashier, receipt 1234" }` (note optional, max 200 chars).
**200** `{"student_id": "...", "office": "ACCOUNTING", "status": "CLEARED"}`
Writes an audit log entry and sets `source = MANUAL`.
Errors: 400, 401, 403 (other office), 404, 409 (already CLEARED).

### 7. POST /clearance/{student_id}/{office}/hold
Roles: staff of that office, admin. Request: `{ "reason": "Unreturned laboratory equipment" }` (reason required, 3 to 200 chars).
**200** `{"student_id": "...", "office": "STUDENT_AFFAIRS", "status": "HOLD"}`
Errors: 400, 401, 403, 404.

### 8. GET /deadline
Any logged-in role. **200**
```json
{ "start_date": "2026-11-27", "working_days": 5, "deadline": "2026-12-07", "skipped": [ { "date": "2026-11-30", "reason": "Bonifacio Day" } ] }
```
Rule: the start date is not counted; day 1 is the next working day (not a Saturday, Sunday or PH holiday). Example: start Fri 2026-11-27, Mon 11-30 is a holiday, so day 1 is Tue 12-01 and day 5 is Mon 12-07. Holidays come from Nager.Date. If the holidays service is down, the last saved holidays are used and `"holidays_source": "cache"` is added. 500 only if there is neither.

### 9. GET /me/slip
Role: student. Only when overall is CLEARED.
**200**
```json
{
  "student_id": "2024-45481",
  "issued_at": "2026-11-27T10:00:00+08:00",
  "expires_at": "2026-12-27T10:00:00+08:00",
  "token": "<payload>.<hmac signature>",
  "qr_text": "<same token, for the QR code>"
}
```
Errors: 401, 403, 422 (student is on HOLD, response lists the offices).

### 10. GET /slip/verify?token=...
Roles: staff, admin. **200**
```json
{ "valid": true, "student_id": "2024-***81", "name": "Dela Cruz, Mark C.", "overall": "CLEARED", "expires_at": "2026-12-27T10:00:00+08:00" }
```
`valid` is false (still **200**) when the signature is wrong, the token expired, or the student is no longer CLEARED, with a `"reason"` field. Errors: 400 token missing or malformed, 401, 403.

### 11. GET /reports/clearance?format=csv|json|xml
Role: admin. Query: `format` (default json), `office` (optional), `status` (optional).
Returns the file with content type `text/csv`, `application/json` or `application/xml`. Student IDs are masked: `2024-45481` becomes `2024-***81`. Names are not included.
Errors: 400 invalid format, 401, 403.

### 12. GET /audit-log
Role: admin. Query: `page`, `size`. **200**
```json
{ "data": [ { "when": "2026-11-27T10:15:00+08:00", "who": "cashier1", "action": "SIGNOFF", "student_id": "2024-45481", "office": "ACCOUNTING", "detail": "Paid at cashier, receipt 1234" } ] }
```

### 13. GET /imports/rejects
Role: admin. Query: `source` (library or accounting), `page`, `size`. **200**
```json
{ "data": [ { "source": "library", "source_file": "library_export_2026-11-20.xml", "position": "LIB-0028", "student_id": "2024-99999", "reasons": ["NOT_IN_REGISTRAR", "UNKNOWN_PROGRAM", "BAD_DATE"], "logged_at": "2026-11-21T22:00:30+08:00" } ] }
```

## 4. Security tests tied to this API (feed R17)

| Test | Expected |
|---|---|
| Call endpoints 3 to 13 with no token | 401 |
| Student calls endpoint 5, 6, 11 | 403 |
| Library staff signs off an ACCOUNTING row | 403 |
| Expired token | 401 |
| `student_id` of `' OR 1=1 --` | 400 |
| Unknown field in a request body | 400 |
| 6 wrong passwords in a row | 429 |
| Slip token with one character changed | `valid: false` |

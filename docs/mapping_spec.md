# Mapping Specification (R9, R10)

Owner: Joviet Getalla (Data integration engineer)
Last updated: 2026-11-28
Sources: Registrar API (JSON), Library export (XML), Accounting export (CSV), Student Affairs (Hub form)
Code: `backend/registrar_client.py`, `backend/importers/library_xml.py`, `backend/importers/accounting_csv.py`, `backend/clearance.py`, `backend/reports.py`

## 1. Common clearance schema

One row per **student + office** in table `clearance` (primary key: student_id + office).

| Field | Type | Meaning |
|---|---|---|
| student_id | TEXT | `YYYY-NNNNN`, must exist in the Registrar list (foreign key) |
| office | TEXT | `REGISTRAR`, `LIBRARY`, `ACCOUNTING`, `STUDENT_AFFAIRS` |
| status | TEXT | `CLEARED` or `HOLD` |
| reason | TEXT | Why (always filled) |
| source | TEXT | `IMPORT` or `MANUAL` (a staff sign-off or hold) |
| source_file | TEXT | File that produced the row (`registrar-api` for the Registrar; NULL for MANUAL) |
| updated_at | TEXT | ISO 8601 with +08:00 |
| updated_by | TEXT | `system` or the staff username |

**Overall status per student:** CLEARED only if all 4 offices are CLEARED, otherwise HOLD with the offices on hold ("On hold at: Registrar, Library").

## 2. General rules (all sources)

1. The **Registrar student list is the master record**. A student_id that is not in it is rejected.
2. Names, program and year level shown anywhere come from the Registrar, never from the Library or Accounting file.
3. Student ID must match `^\d{4}-\d{5}$`.
4. Every rejected record is written to `reject_log`: source, source_file, position (card number, CSV line or record number), student_id as given (cut to 20 characters), reason codes (a list), time. **All failed rules are recorded** for a record, in a fixed order.
5. A rejected record never changes a clearance row.
6. A student with no record in an office has no row. The Hub treats that as **CLEARED, reason "No record in <office>"** (`source` DEFAULT, not stored). This is done in `clearance.py`.
7. `MANUAL` rows (staff sign-off or hold) are never overwritten by an import (enforced in the database upsert).
8. A re-run of a file never creates duplicate rows: rows are updated in place.
9. Before any record is read, the file's manifest must pass (section 6). The importer parses the same bytes it verified.
10. An import is **all or nothing**: if anything crashes midway, nothing from that file is saved.

## 3. Registrar (JSON) to schema

Endpoint `GET /students?page=&size=20`, all pages are fetched **before** anything is written. If any page fails, the database is left unchanged.

| Source field | Target | Rule | Reject condition (code) |
|---|---|---|---|
| student_id | students.student_id | Copy | Not `^\d{4}-\d{5}$` (`BAD_STUDENT_ID`); seen twice in one sync (`DUPLICATE`) |
| last_name, first_name | students.last_name, first_name | Copy | Empty or missing (`MISSING_NAME`) |
| middle_initial | students.middle_initial | Copy (optional) | - |
| program_code | students.program_code | Copy | Not one of AGRI, CRIM, EDMATH, IS, IT (`UNKNOWN_PROGRAM`) |
| program_name | students.program_name | Copy | - |
| year_level | students.year_level | Integer | Not a whole number 1 to 6 (`BAD_YEAR_LEVEL`) |
| email | students.email | Copy | Has no `@` (`BAD_EMAIL`) |
| any required field | - | - | Missing or empty (`MISSING_FIELD`) |
| status | clearance (REGISTRAR) | `ENROLLED` gives CLEARED "Enrolled". `LOA` gives HOLD "Student is on leave of absence; clearance not applicable until re-enrolled." Any other value gives HOLD "Unknown registrar status". | - |

Registrar API errors (401, 404, 400, 5xx, timeout, bad JSON) are handled in `registrar_client.py` (R5) and described in the API spec section 6.

## 4. Library XML to schema

File: `<borrowers>` containing `<borrower card="LIB-0001">` with `name, studentNo, program, yearLevel, email, lastBorrowed, unreturnedBooks, unpaidFines`.

| Source field | Target | Transformation | Reject condition (code) |
|---|---|---|---|
| @card | reject_log position | Identifies the record | Missing (`MISSING_CARD`; position becomes `borrower #N`) |
| name | not stored (validation only) | Must be `LAST, First M.` (last name in capitals, first name(s), one initial with a dot) | `BAD_NAME_FORMAT` |
| studentNo | clearance.student_id | Trim | Not `^\d{4}-\d{5}$` (`BAD_STUDENT_NO`); not in Registrar (`NOT_IN_REGISTRAR`); student already accepted earlier in this file (`DUPLICATE`) |
| program | validation only | BSA=AGRI, BSED-MATH=EDMATH, BSCRIM=CRIM, BSIT=IT, BSIS=IS | Not in the map (`UNKNOWN_PROGRAM`, e.g. BSHM); maps to a different code than the Registrar's (`PROGRAM_MISMATCH`) |
| lastBorrowed | not stored | Strict `MM/DD/YYYY`, must be a real date | `BAD_DATE` (e.g. 31/09/2026) |
| unreturnedBooks | clearance.reason | Whole number, 1 to 4 digits | `BAD_NUMBER` (text, negative, empty) |
| unpaidFines | clearance.reason | Decimal, up to 2 places, no thousands separator | `BAD_NUMBER` (not numeric); `NEGATIVE_FINE` |
| email, yearLevel | not stored | Ignored (Registrar is master) | - |

Reason order in the log: MISSING_CARD, BAD_NAME_FORMAT, BAD_STUDENT_NO or NOT_IN_REGISTRAR, DUPLICATE, UNKNOWN_PROGRAM or PROGRAM_MISMATCH, BAD_DATE, BAD_NUMBER, NEGATIVE_FINE.

**Status rule:** unreturnedBooks > 0 or unpaidFines > 0 gives HOLD, reason "1 unreturned book(s); unpaid fines PHP 40.50", "2 unreturned book(s)" or "Unpaid fines PHP 10.00" (only what applies). Otherwise CLEARED "No library obligations".

**Duplicate rule:** the first valid record for a student is kept; later records for the same student are rejected.

**XML safety (R11):** any `<!DOCTYPE` or `<!ENTITY` makes the whole file `BAD_FORMAT`. This blocks entity-expansion and external-entity attacks.

## 5. Accounting CSV to schema

Header (exactly): `StudentNo,Name,Term,Assessed,Paid,Balance,LastPaymentDate`. Line 1 is the header. The file is read with a real CSV parser (names contain commas inside quotes). UTF-8, with or without BOM.

| Source field | Target | Transformation | Reject condition (code) |
|---|---|---|---|
| (row) | - | Must have exactly 7 columns | `MALFORMED_ROW` |
| StudentNo | clearance.student_id | Trim | `BAD_STUDENT_NO`; `NOT_IN_REGISTRAR`; `DUPLICATE` (already accepted earlier in this file) |
| Name | not stored | Ignored | - |
| Term | clearance.reason | Copy, e.g. `1S 2026-2027` | Empty (`MISSING_TERM`); characters outside letters, digits, space, dot, hyphen (`BAD_TERM`) |
| Assessed, Paid, Balance | clearance.reason | Remove thousands separators (`10,450.50` becomes `10450.50`); Decimal with up to 2 places | Not a valid amount (`BAD_AMOUNT`); negative (`NEGATIVE_AMOUNT`); Assessed - Paid is not Balance (`BALANCE_MISMATCH`) |
| LastPaymentDate | not stored | `YYYY-MM-DD`. **Empty is allowed** (no payment yet) | Present but not a real date (`BAD_DATE`) |

Reason order: BAD_STUDENT_NO or NOT_IN_REGISTRAR, MISSING_TERM or BAD_TERM, BAD_AMOUNT or NEGATIVE_AMOUNT or BALANCE_MISMATCH, BAD_DATE, DUPLICATE. The position in the log is `line N` (header is line 1).

**Status rule:** Balance > 0 gives HOLD "Unpaid balance PHP 10,450.50 (1S 2026-2027)". Balance = 0 gives CLEARED "No balance".

## 6. Manifest and file-level refusals (R14)

Manifest `<file>.manifest.json` fields: `file, source, sha256, record_count, created_at, nonce, signature`. The signature is HMAC-SHA256 over the manifest without `signature` (keys sorted, separators `,` and `:`), with the key `STARTER_HMAC_KEY` from `.env` (the public demo key for the starter files only).

Checks run in this order. The first failure refuses the **whole file** before any record is read:

| Order | Check | Code |
|---|---|---|
| 0 | Key not set in `.env` | `NO_KEY` |
| 1 | Manifest missing, not JSON, or a field missing or the wrong type | `NO_MANIFEST` |
| 2 | HMAC signature does not match | `BAD_SIGNATURE` |
| 3 | File larger than 20 MB | `FILE_TOO_LARGE` |
| 3 | File cannot be read | `NO_FILE` |
| 3 | SHA-256 of the file's raw bytes differs from `sha256` | `HASH_MISMATCH` |
| 4 | `source` is not what this importer expects (library or accounting) | `WRONG_SOURCE` |
| 5 | `nonce` already stored in `import_log` (replay) | `REPLAYED_FILE` |
| 6 | Library XML: DOCTYPE or ENTITY present, malformed XML, or root is not `<borrowers>` | `BAD_FORMAT` |
| 6 | Accounting CSV: header differs, or the file is not UTF-8 | `BAD_FORMAT` |
| 7 | Number of records differs from `record_count` | `COUNT_MISMATCH` |

What happens next:
- Every refusal is written to `import_log` (result = the code) with **nonce NULL**. The nonce is stored **only after a successful import** (even if some rows were rejected). Reason: a tampered copy has the same manifest and nonce as the real file, so storing its nonce would make the real file look like a replay.
- The automation script moves a refused file and its manifest to `archive/rejected/<timestamp>/`, **except** `NO_MANIFEST` and `NO_KEY`, which stay in `drop_folder/` (retry later). A successfully imported file goes to `archive/<timestamp>/`.

## 7. Student Affairs (manual)

No file. Staff enter holds in the Hub (organization membership or unreturned equipment). Every student defaults to CLEARED "No record in Student Affairs". Holds and sign-offs are `MANUAL` rows with an audit log entry.

## 8. Expected results for the starter files (test oracles)

| Input | Records | Accepted | Rejected |
|---|---|---|---|
| Registrar API | 40 | 40 | 0 |
| library_export_2026-11-20.xml | 29 | 25 | 4 |
| accounting_balances_2026-11-20.csv | 42 | 40 | 2 |
| tamper_tests accounting file | - | 0 | whole file `HASH_MISMATCH` |
| Same file imported twice | - | - | second run `REPLAYED_FILE` |

| Source | Position | student_id | Reason codes |
|---|---|---|---|
| Library | LIB-0026 | 2025-77777 | BAD_NAME_FORMAT, NOT_IN_REGISTRAR |
| Library | LIB-0027 | 2026-1234 | BAD_STUDENT_NO |
| Library | LIB-0028 | 2024-99999 | NOT_IN_REGISTRAR, UNKNOWN_PROGRAM (BSHM), BAD_DATE (31/09/2026) |
| Library | LIB-0029 | 2023-59928 | DUPLICATE (of LIB-0001), NEGATIVE_FINE (-5.00) |
| Accounting | line 42 | 2023-55555 | NOT_IN_REGISTRAR |
| Accounting | line 43 | 2024-45481 | BAD_AMOUNT (Paid "abc", Balance "x"), BAD_DATE (2026-13-01), DUPLICATE |

Looks wrong but is **accepted**: empty LastPaymentDate (8 rows for Registrar students), amounts with thousands separators, and payment dates after the export date (2026-11-23 to 2026-11-26), because the Hub does not use payment dates for the status.

**Combined result after both imports and the Registrar sync:**

| Office | HOLD | CLEARED | Note |
|---|---|---|---|
| REGISTRAR | 1 | 39 | Ana Morales 2025-81367 (LOA) |
| LIBRARY | 15 | 25 | 15 of the CLEARED have no library record |
| ACCOUNTING | 21 | 19 | |
| STUDENT_AFFAIRS | 0 | 40 | All default |
| **Overall** | **29 students** | **11 students** | |

**LOA student:** 2025-81367 is HOLD at Registrar and also HOLD at Library (1 book and PHP 40.50). The other offices are computed normally.

## 9. Output mapping: Registrar report (R10, R16)

`GET /api/v1/reports/clearance?format=csv|json|xml` (admin only; default format is csv). **One row per student.** Names, real IDs and hold reasons are not included.

| Report field | Taken from | Rule |
|---|---|---|
| student | students.student_id | **Masked**: `2024-45481` becomes `2024-***81` (year and last 2 digits). Anything not matching the ID pattern becomes `****`. |
| program | students.program_code | Copy |
| year_level | students.year_level | Copy |
| overall | computed | Student's overall status (CLEARED or HOLD) |
| registrar | clearance (or DEFAULT) | Status for REGISTRAR |
| library | clearance (or DEFAULT) | Status for LIBRARY |
| accounting | clearance (or DEFAULT) | Status for ACCOUNTING |
| student_affairs | clearance (or DEFAULT) | Status for STUDENT_AFFAIRS |

Format rules (see `backend/reports.py`):
- **CSV:** header row (`student,program,year_level,overall,registrar,library,accounting,student_affairs`), UTF-8, one line per student.
- **JSON:** `{"generated_at", "count", "students": [...]}`.
- **XML:** `<clearance_report generated_at="..." count="..."><student>...</student></clearance_report>`, built with an XML library so special characters are escaped.
- Two different students can share one masked ID (same year and last 2 digits). That is accepted for a posted report.
- Every download is written to the audit log (action REPORT).
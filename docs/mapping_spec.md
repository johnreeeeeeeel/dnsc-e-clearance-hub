# Mapping Specification (R9)

Owner: Joviet Getalla (Data integration engineer)
Sources: Registrar API (JSON), Library export (XML), Accounting export (CSV), Student Affairs (Hub form)

## 1. Common clearance schema

One row per **student + office** in table `clearance`.

| Field | Type | Meaning |
|---|---|---|
| student_id | TEXT | `YYYY-NNNNN`, must exist in the Registrar list |
| office | TEXT | `REGISTRAR`, `LIBRARY`, `ACCOUNTING`, `STUDENT_AFFAIRS` |
| status | TEXT | `CLEARED` or `HOLD` |
| reason | TEXT | Why (always filled for HOLD, short note for CLEARED) |
| source | TEXT | `IMPORT` or `MANUAL` |
| source_file | TEXT | File name that produced the row (NULL for MANUAL) |
| updated_at | TEXT | ISO 8601 timestamp |
| updated_by | TEXT | `system` or the staff username |

Overall status per student: **CLEARED only if all 4 offices are CLEARED**, otherwise **HOLD** with the list of offices on hold.

## 2. General rules (all sources)

1. The **Registrar student list is the master record**. A student_id not in it is rejected.
2. Name, program and email shown anywhere in the Hub come from the Registrar, never from the Library or Accounting file.
3. Student ID must match `^\d{4}-\d{5}$`.
4. Every rejected record goes to `reject_log` with: source, source_file, record position (card number or CSV line), student_id (as given), reason code, detail, timestamp. **All failed rules are recorded**, joined with `;`.
5. A rejected record never changes a clearance row.
6. If a student has no record in an office file, that office is **CLEARED** with reason "No record in <office>".
7. `MANUAL` rows (staff sign-off or hold) are never overwritten by an import.
8. Before any record is read, the file's manifest must pass (signature, hash, nonce not used before). Otherwise the whole file is rejected (see section 6).

## 3. Registrar (JSON) to schema

| Source field | Target | Rule | Reject condition |
|---|---|---|---|
| student_id | students.student_id | Copy | Does not match `^\d{4}-\d{5}$` |
| last_name, first_name, middle_initial | students.name | Store as given | Missing last_name or first_name |
| program_code | students.program_code | Copy | Not one of AGRI, CRIM, EDMATH, IS, IT |
| program_name | students.program_name | Copy | - |
| year_level | students.year_level | Integer | Not 1 to 6 |
| email | students.email | Copy | No `@` |
| status | clearance (REGISTRAR) | ENROLLED gives CLEARED "Enrolled". LOA gives HOLD "Student is on leave of absence; clearance not applicable until re-enrolled." | Any other value is logged and treated as HOLD "Unknown registrar status" |

## 4. Library XML to schema

File structure: `<borrowers>` containing `<borrower card="LIB-0001">` with `name, studentNo, program, yearLevel, email, lastBorrowed, unreturnedBooks, unpaidFines`.

| Source field | Target | Transformation | Reject condition (reason code) |
|---|---|---|---|
| @card | reject_log position | Used to identify the record | Missing card |
| studentNo | clearance.student_id | Trim | Not `^\d{4}-\d{5}$` (`BAD_STUDENT_NO`); not in Registrar (`NOT_IN_REGISTRAR`); a second record for a student already accepted in this file (`DUPLICATE`) |
| name | not stored (validation only) | Must match `LAST, First M.` (last name in capitals, one middle initial with a dot) | `BAD_NAME_FORMAT` |
| program | validation only | Map: BSA=AGRI, BSED-MATH=EDMATH, BSCRIM=CRIM, BSIT=IT, BSIS=IS | Not in the map (`UNKNOWN_PROGRAM`, example BSHM); maps to a code different from the Registrar's (`PROGRAM_MISMATCH`) |
| lastBorrowed | not stored | Parse as `MM/DD/YYYY` | Not a real date (`BAD_DATE`, example 31/09/2026) |
| unreturnedBooks | clearance.reason | Integer | Not a whole number >= 0 (`BAD_NUMBER`) |
| unpaidFines | clearance.reason | Decimal with 2 places | Not numeric (`BAD_NUMBER`); negative (`NEGATIVE_FINE`) |
| email, yearLevel | not stored | Ignored (Registrar is master) | - |

**Status rule:** unreturnedBooks > 0 or unpaidFines > 0 gives HOLD, reason "N unreturned book(s); unpaid fines PHP X.XX" (only mention what applies). Otherwise CLEARED "No library obligations".

**Duplicate rule:** the first valid record for a student is kept; any later record for the same student is rejected.

## 5. Accounting CSV to schema

Header: `StudentNo,Name,Term,Assessed,Paid,Balance,LastPaymentDate`. Line 1 is the header; CSV is read with a real CSV parser (names and amounts contain commas inside quotes).

| Source field | Target | Transformation | Reject condition (reason code) |
|---|---|---|---|
| StudentNo | clearance.student_id | Trim | Not `^\d{4}-\d{5}$` (`BAD_STUDENT_NO`); not in Registrar (`NOT_IN_REGISTRAR`); already accepted earlier in this file (`DUPLICATE`) |
| Name | not stored | Ignored (Registrar is master) | - |
| Term | clearance.reason | Copy, e.g. `1S 2026-2027` | Empty (`MISSING_TERM`) |
| Assessed, Paid, Balance | clearance.reason | Remove thousands separators (`10,450.50` becomes `10450.50`), parse as Decimal | Not numeric (`BAD_AMOUNT`); negative (`NEGATIVE_AMOUNT`); Assessed - Paid is not equal to Balance (`BALANCE_MISMATCH`) |
| LastPaymentDate | not stored | Parse as `YYYY-MM-DD`. Empty is allowed (means no payment yet) | Present but not a real date (`BAD_DATE`, example 2026-13-01) |

**Status rule:** Balance > 0 gives HOLD, reason "Unpaid balance PHP X,XXX.XX (1S 2026-2027)". Balance = 0 gives CLEARED "No balance".

## 6. Manifest and file-level rejects (R14)

| Check | Reject reason |
|---|---|
| `<file>.manifest.json` missing or invalid JSON | `NO_MANIFEST` |
| HMAC-SHA256 signature does not match (key, sorted keys, separators `,` `:`) | `BAD_SIGNATURE` |
| SHA-256 of the file bytes (read as binary) differs from `sha256` | `HASH_MISMATCH` |
| `nonce` already stored in `import_log` | `REPLAYED_FILE` |
| Number of records differs from `record_count` | `COUNT_MISMATCH` |
| `source` does not match the importer (library, accounting) | `WRONG_SOURCE` |

A file-level reject stops the import before any record is read, moves nothing to `archive/`, and is written to `import_log` and the log file.

## 7. Student Affairs (manual)

No file. Staff enter holds in the Hub form (organization membership or unreturned equipment). Default for every student is CLEARED "No record in Student Affairs". These are `MANUAL` rows with an audit log entry.

## 8. Expected results for the starter files (use as test oracles)

| File | Records | Accepted | Rejected |
|---|---|---|---|
| library_export_2026-11-20.xml | 29 | 25 | 4 |
| accounting_balances_2026-11-20.csv | 42 | 40 | 2 |
| tamper_tests accounting file | - | 0 | whole file `HASH_MISMATCH` |

Expected rejects:

| Source | Position | student_id | Reason codes |
|---|---|---|---|
| Library | LIB-0026 | 2025-77777 | BAD_NAME_FORMAT; NOT_IN_REGISTRAR |
| Library | LIB-0027 | 2026-1234 | BAD_STUDENT_NO |
| Library | LIB-0028 | 2024-99999 | NOT_IN_REGISTRAR; UNKNOWN_PROGRAM (BSHM); BAD_DATE (31/09/2026) |
| Library | LIB-0029 | 2023-59928 | DUPLICATE (of LIB-0001); NEGATIVE_FINE (-5.00) |
| Accounting | CSV line 42 | 2023-55555 | NOT_IN_REGISTRAR |
| Accounting | CSV line 43 | 2024-45481 | BAD_AMOUNT (Paid "abc", Balance "x"); BAD_DATE (2026-13-01); DUPLICATE |

Things that look wrong but are **accepted**: empty LastPaymentDate (8 rows with a student in the Registrar), amounts with thousands separators, and payment dates after the export date (2026-11-23 to 2026-11-26) because the Hub does not use payment dates for the status.

**LOA student:** 2025-81367 (Ana Morales) is LOA in the Registrar. Registrar office = HOLD, and Library and Accounting are still computed normally.

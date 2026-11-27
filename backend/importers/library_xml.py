"""Library XML importer (R9). Maps the library's nightly export to the common clearance schema.

Rules: docs/mapping_spec.md section 4. Run by hand:
    python backend/importers/library_xml.py drop_folder/library_export_2026-11-20.xml
"""
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import db  # noqa: E402
import security  # noqa: E402

SOURCE = "library"
OFFICE = "LIBRARY"
STUDENT_ID_RE = re.compile(r"^\d{4}-\d{5}$")
# LAST, First M.  ->  last name in capitals, first name(s), ONE middle initial with a dot
NAME_RE = re.compile(r"^[A-Z][A-Z .'-]*, [A-Z][A-Za-z.'-]*(?: [A-Z][A-Za-z.'-]*)* [A-Z]\.$")
DATE_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")           # MM/DD/YYYY
BOOKS_RE = re.compile(r"^\d{1,4}$")
FINE_RE = re.compile(r"^-?\d{1,7}(\.\d{1,2})?$")
# Library program code -> Registrar program_code (mapping spec section 4)
PROGRAM_MAP = {"BSA": "AGRI", "BSED-MATH": "EDMATH", "BSCRIM": "CRIM", "BSIT": "IT", "BSIS": "IS"}


def _text(borrower, tag):
    el = borrower.find(tag)
    return (el.text or "").strip() if el is not None else ""


def check_borrower(b, index, registrar, accepted_ids):
    """Return (position, student_id_as_given, reasons, data). reasons == [] means valid.
    `registrar` maps student_id -> program_code."""
    reasons = []
    card = (b.get("card") or "").strip()
    position = card if card else f"borrower #{index}"
    if not card:
        reasons.append("MISSING_CARD")

    if not NAME_RE.match(_text(b, "name")):
        reasons.append("BAD_NAME_FORMAT")

    sid = _text(b, "studentNo")
    if not STUDENT_ID_RE.match(sid):
        reasons.append("BAD_STUDENT_NO")
    elif sid not in registrar:
        reasons.append("NOT_IN_REGISTRAR")
    if sid in accepted_ids:
        reasons.append("DUPLICATE")

    program = _text(b, "program")
    if program not in PROGRAM_MAP:
        reasons.append("UNKNOWN_PROGRAM")
    elif sid in registrar and PROGRAM_MAP[program] != registrar[sid]:
        reasons.append("PROGRAM_MISMATCH")

    borrowed = _text(b, "lastBorrowed")
    ok_date = bool(DATE_RE.match(borrowed))
    if ok_date:
        try:
            datetime.strptime(borrowed, "%m/%d/%Y")
        except ValueError:
            ok_date = False
    if not ok_date:
        reasons.append("BAD_DATE")

    books_text, fine_text = _text(b, "unreturnedBooks"), _text(b, "unpaidFines")
    books = int(books_text) if BOOKS_RE.match(books_text) else None
    fine = Decimal(fine_text) if FINE_RE.match(fine_text) else None
    if books is None or fine is None:
        reasons.append("BAD_NUMBER")
    if fine is not None and fine < 0:
        reasons.append("NEGATIVE_FINE")
    return position, sid[:20], reasons, {"student_id": sid, "books": books, "fine": fine}


def library_status(books, fine):
    parts = []
    if books > 0:
        parts.append(f"{books} unreturned book(s)")
    if fine > 0:
        parts.append(f"unpaid fines PHP {fine:,.2f}")
    if not parts:
        return "CLEARED", "No library obligations"
    text = "; ".join(parts)
    return "HOLD", text[0].upper() + text[1:]


def _refuse(conn, name, code, message):
    """Log a whole-file refusal. The nonce is NOT stored (a bad copy must not block the real file)."""
    db.add_import_log(conn, name, SOURCE, None, 0, 0, code)
    conn.commit()
    return {"file": name, "source": SOURCE, "status": "REJECTED", "code": code, "message": message,
            "records": 0, "accepted": 0, "rejected": 0}


def import_file(path, conn, key=None):
    """Verify, then import one library file. Returns a result dict; never raises for bad input."""
    name = os.path.basename(path)
    try:
        manifest, raw = security.verify_manifest(path, SOURCE, conn, key)
    except security.ManifestError as e:
        return _refuse(conn, name, e.code, e.message)

    # Allow-list rule (R11): a DOCTYPE/ENTITY has no place in this export. Refusing it up front
    # blocks entity-expansion ("billion laughs") and external-entity (XXE) tricks.
    head = raw.upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
        return _refuse(conn, name, "BAD_FORMAT", "DOCTYPE/ENTITY declarations are not allowed")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return _refuse(conn, name, "BAD_FORMAT", "File is not well-formed XML")
    if root.tag != "borrowers":
        return _refuse(conn, name, "BAD_FORMAT", "Root element must be <borrowers>")

    borrowers = root.findall("borrower")
    if len(borrowers) != manifest["record_count"]:
        return _refuse(conn, name, "COUNT_MISMATCH",
                       f"Manifest says {manifest['record_count']} records, file has {len(borrowers)}")

    registrar = {r["student_id"]: r["program_code"]
                 for r in conn.execute("SELECT student_id, program_code FROM students")}
    accepted_ids, accepted, rejected = set(), 0, 0
    try:
        for i, b in enumerate(borrowers, 1):
            position, given_id, reasons, data = check_borrower(b, i, registrar, accepted_ids)
            if reasons:
                db.add_reject(conn, SOURCE, name, position, given_id, reasons)
                rejected += 1
                continue
            accepted_ids.add(data["student_id"])
            status, reason = library_status(data["books"], data["fine"])
            db.upsert_clearance(conn, data["student_id"], OFFICE, status, reason, "IMPORT", "system", name)
            accepted += 1
        db.add_import_log(conn, name, SOURCE, manifest["nonce"], accepted, rejected, "IMPORTED")
        conn.commit()
    except Exception:
        conn.rollback()   # all or nothing
        raise
    return {"file": name, "source": SOURCE, "status": "IMPORTED", "code": None, "message": "OK",
            "records": len(borrowers), "accepted": accepted, "rejected": rejected}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python backend/importers/library_xml.py <file.xml>")
    db.init_db()
    c = db.get_conn()
    try:
        print(import_file(sys.argv[1], c))
    finally:
        c.close()
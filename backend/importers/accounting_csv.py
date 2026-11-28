"""Accounting CSV importer (R9). Maps the cashier's daily export to the common clearance schema.

Rules: docs/mapping_spec.md section 5. Run by hand:
    python backend/importers/accounting_csv.py drop_folder/accounting_balances_2026-11-20.csv
"""
import csv
import io
import os
import re
import sys
from datetime import datetime
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import db  # noqa: E402
import security  # noqa: E402

SOURCE = "accounting"
OFFICE = "ACCOUNTING"
HEADER = ["StudentNo", "Name", "Term", "Assessed", "Paid", "Balance", "LastPaymentDate"]
STUDENT_ID_RE = re.compile(r"^\d{4}-\d{5}$")
AMOUNT_RE = re.compile(r"^-?(\d{1,3}(,\d{3})+|\d+)(\.\d{1,2})?$")   # 10,450.50 or 9200.00
TERM_RE = re.compile(r"^[0-9A-Za-z .\-]{1,30}$")


def parse_amount(text):
    """'10,450.50' -> Decimal('10450.50'). Returns None if it is not a valid amount."""
    text = (text or "").strip()
    if not AMOUNT_RE.match(text):
        return None
    return Decimal(text.replace(",", ""))


def check_row(row, registrar_ids, accepted_ids):
    """Return (reasons, data). reasons == [] means the row is valid."""
    reasons = []
    sid = row[0].strip()
    if not STUDENT_ID_RE.match(sid):
        reasons.append("BAD_STUDENT_NO")
    elif sid not in registrar_ids:
        reasons.append("NOT_IN_REGISTRAR")

    term = row[2].strip()
    if not term:
        reasons.append("MISSING_TERM")
    elif not TERM_RE.match(term):
        reasons.append("BAD_TERM")

    amounts = [parse_amount(row[3]), parse_amount(row[4]), parse_amount(row[5])]
    if any(a is None for a in amounts):
        reasons.append("BAD_AMOUNT")
    else:
        if any(a < 0 for a in amounts):
            reasons.append("NEGATIVE_AMOUNT")
        elif amounts[0] - amounts[1] != amounts[2]:
            reasons.append("BALANCE_MISMATCH")

    paid_on = row[6].strip()
    if paid_on:   # empty means "no payment yet" and is allowed
        try:
            datetime.strptime(paid_on, "%Y-%m-%d")
        except ValueError:
            reasons.append("BAD_DATE")

    if sid in accepted_ids:
        reasons.append("DUPLICATE")
    return reasons, {"student_id": sid, "term": term, "balance": amounts[2]}


def balance_status(balance, term):
    if balance > 0:
        return "HOLD", f"Unpaid balance PHP {balance:,.2f} ({term})"
    return "CLEARED", "No balance"


def _refuse(conn, name, code, message):
    """Log a whole-file refusal. The nonce is NOT stored, so a tampered copy cannot block the real file."""
    db.add_import_log(conn, name, SOURCE, None, 0, 0, code)
    conn.commit()
    return {"file": name, "source": SOURCE, "status": "REJECTED", "code": code, "message": message,
            "records": 0, "accepted": 0, "rejected": 0}


def import_file(path, conn, key=None):
    """Verify, then import one accounting file. Returns a result dict; never raises for bad input."""
    name = os.path.basename(path)
    try:
        manifest, raw = security.verify_manifest(path, SOURCE, conn, key)
    except security.ManifestError as e:
        return _refuse(conn, name, e.code, e.message)

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return _refuse(conn, name, "BAD_FORMAT", "File is not valid UTF-8")
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        header = [h.strip() for h in next(reader)]
    except StopIteration:
        header = []
    if header != HEADER:
        return _refuse(conn, name, "BAD_FORMAT", "Unexpected CSV header")

    rows = [(reader.line_num, r) for r in reader if r]   # skip blank lines
    if len(rows) != manifest["record_count"]:
        return _refuse(conn, name, "COUNT_MISMATCH",
                       f"Manifest says {manifest['record_count']} records, file has {len(rows)}")

    registrar_ids = db.student_ids(conn)
    accepted_ids, accepted, rejected = set(), 0, 0
    try:
        for line_no, row in rows:
            if len(row) != len(HEADER):
                db.add_reject(conn, SOURCE, name, f"line {line_no}", None, ["MALFORMED_ROW"])
                rejected += 1
                continue
            reasons, data = check_row(row, registrar_ids, accepted_ids)
            if reasons:
                db.add_reject(conn, SOURCE, name, f"line {line_no}", row[0].strip()[:20], reasons)
                rejected += 1
                continue
            accepted_ids.add(data["student_id"])
            status, reason = balance_status(data["balance"], data["term"])
            db.upsert_clearance(conn, data["student_id"], OFFICE, status, reason, "IMPORT", "system", name)
            accepted += 1
        db.add_import_log(conn, name, SOURCE, manifest["nonce"], accepted, rejected, "IMPORTED")
        conn.commit()
    except Exception:
        conn.rollback()   # all or nothing: no half-imported file
        raise
    return {"file": name, "source": SOURCE, "status": "IMPORTED", "code": None, "message": "OK",
            "records": len(rows), "accepted": accepted, "rejected": rejected}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python backend/importers/accounting_csv.py <file.csv>")
    db.init_db()
    c = db.get_conn()
    try:
        print(import_file(sys.argv[1], c))
    finally:
        c.close()
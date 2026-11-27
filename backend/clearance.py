"""Clearance logic: status per office and overall, listings, and staff sign-off / hold.

Rules (docs/mapping_spec.md):
  * A student is CLEARED overall only if ALL 4 offices are CLEARED, otherwise HOLD.
  * An office with no row for a student counts as CLEARED, reason "No record in <office>".
  * Staff actions are saved as source MANUAL and written to the audit log (R16).
This file knows nothing about HTTP; app.py calls it.
"""
import db

OFFICES = db.OFFICES          # ("REGISTRAR", "LIBRARY", "ACCOUNTING", "STUDENT_AFFAIRS")
STATUSES = db.STATUSES
LABELS = {"REGISTRAR": "Registrar", "LIBRARY": "Library", "ACCOUNTING": "Accounting",
          "STUDENT_AFFAIRS": "Student Affairs"}
MAX_TEXT = 200


class ClearanceError(Exception):
    """code: NOT_FOUND (404), BAD_INPUT (400) or CONFLICT (409), so the API can pick the status."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def office_label(office):
    return LABELS.get(office, office)


def full_name(row):
    """'Dela Cruz, Mark C.' (middle initial only if there is one)."""
    name = f"{row['last_name']}, {row['first_name']}"
    mi = (row["middle_initial"] or "").strip()
    return f"{name} {mi}." if mi else name


def _default_row(office):
    return {"office": office, "label": office_label(office), "status": "CLEARED",
            "reason": f"No record in {office_label(office)}", "source": "DEFAULT",
            "updated_at": None, "updated_by": None}


def _row(r):
    return {"office": r["office"], "label": office_label(r["office"]), "status": r["status"],
            "reason": r["reason"], "source": r["source"], "updated_at": r["updated_at"],
            "updated_by": r["updated_by"]}


def overall_status(offices):
    """offices: list of dicts with 'office' and 'status'. Returns (overall, text)."""
    held = [o for o in offices if o["status"] == "HOLD"]
    if not held:
        return "CLEARED", "Cleared in all offices"
    return "HOLD", "On hold at: " + ", ".join(office_label(o["office"]) for o in held)


# ---------------------------------------------------------------- one student
def student_clearance(conn, student_id):
    """Full clearance picture for one student, or None if the student is not in the Registrar list."""
    s = db.get_student(conn, student_id)
    if s is None:
        return None
    stored = {r["office"]: _row(r) for r in db.get_clearance(conn, student_id)}
    offices = [stored.get(o) or _default_row(o) for o in OFFICES]
    overall, text = overall_status(offices)
    return {"student_id": s["student_id"], "name": full_name(s), "program": s["program_code"],
            "year_level": s["year_level"], "registrar_status": s["status"],
            "overall": overall, "overall_reason": text, "offices": offices}


# -------------------------------------------------------------------- listing
_OFFICE_VALUES = " UNION ALL ".join(f"SELECT '{o}' AS office, {i} AS pos" for i, o in enumerate(OFFICES))
_LIST_FROM = f"""
    FROM students s
    CROSS JOIN ({_OFFICE_VALUES}) o
    LEFT JOIN clearance c ON c.student_id = s.student_id AND c.office = o.office
    WHERE (? IS NULL OR o.office = ?)
      AND (? IS NULL OR COALESCE(c.status, 'CLEARED') = ?)"""   # constants only; user values use ?


def list_clearance(conn, office=None, status=None, page=1, size=20):
    """One row per student+office (missing rows appear as CLEARED). Returns (total, rows)."""
    if office is not None and office not in OFFICES:
        raise ValueError("unknown office")
    if status is not None and status not in STATUSES:
        raise ValueError("unknown status")
    if not (isinstance(page, int) and page >= 1 and isinstance(size, int) and 1 <= size <= 50):
        raise ValueError("bad paging")
    params = (office, office, status, status)
    total = conn.execute("SELECT COUNT(*) " + _LIST_FROM, params).fetchone()[0]
    cur = conn.execute(
        """SELECT s.student_id, o.office, COALESCE(c.status, 'CLEARED') AS status,
                  COALESCE(c.reason, 'No record in ' || o.office) AS reason,
                  COALESCE(c.source, 'DEFAULT') AS source, c.updated_at, c.updated_by """
        + _LIST_FROM + " ORDER BY s.student_id, o.pos LIMIT ? OFFSET ?",
        params + (size, (page - 1) * size))
    rows = []
    for r in cur:
        d = dict(r)
        if d["source"] == "DEFAULT":
            d["reason"] = f"No record in {office_label(d['office'])}"
        rows.append(d)
    return total, rows


def holds_by_office(conn):
    """For the daily 'students on HOLD' summary (R2): {office: [rows]} in office order."""
    out = {o: [] for o in OFFICES}
    q = """SELECT c.office, c.student_id, s.last_name, s.first_name, s.middle_initial, s.program_code,
                  c.reason, c.source, c.updated_at
           FROM clearance c JOIN students s ON s.student_id = c.student_id
           WHERE c.status = 'HOLD' ORDER BY c.student_id"""
    for r in conn.execute(q):
        out[r["office"]].append({"student_id": r["student_id"], "name": full_name(r),
                                 "program": r["program_code"], "reason": r["reason"],
                                 "source": r["source"], "updated_at": r["updated_at"]})
    return out


def summary(conn):
    """Counts for dashboards and reports."""
    held = {}
    for r in conn.execute("SELECT office, student_id FROM clearance WHERE status = 'HOLD'"):
        held.setdefault(r["student_id"], set()).add(r["office"])
    total = conn.execute("SELECT COUNT(*) FROM students").fetchone()[0]
    by_office = {o: {"HOLD": 0, "CLEARED": 0} for o in OFFICES}
    for offices in held.values():
        for o in offices:
            by_office[o]["HOLD"] += 1
    for o in OFFICES:
        by_office[o]["CLEARED"] = total - by_office[o]["HOLD"]
    return {"students": total, "hold": len(held), "cleared": total - len(held), "by_office": by_office}


# ------------------------------------------------------ staff actions (R16)
def _check_target(conn, student_id, office):
    if office not in OFFICES:
        raise ClearanceError("BAD_INPUT", "Unknown office")
    if db.get_student(conn, student_id) is None:
        raise ClearanceError("NOT_FOUND", "Student not found")


def _clean_text(text, minimum, required):
    text = (text or "").strip()
    if required and len(text) < minimum:
        raise ClearanceError("BAD_INPUT", f"Reason must be at least {minimum} characters")
    if len(text) > MAX_TEXT:
        raise ClearanceError("BAD_INPUT", f"Text must be at most {MAX_TEXT} characters")
    if any(ord(ch) < 32 for ch in text):
        raise ClearanceError("BAD_INPUT", "Text contains control characters")
    return text


def current_status(conn, student_id, office):
    rows = {r["office"]: r for r in db.get_clearance(conn, student_id)}
    return rows[office]["status"] if office in rows else "CLEARED"


def sign_off(conn, student_id, office, who, note=None):
    """Staff mark an office CLEARED. CONFLICT if it is already CLEARED."""
    _check_target(conn, student_id, office)
    note = _clean_text(note, 0, required=False)
    if current_status(conn, student_id, office) == "CLEARED":
        raise ClearanceError("CONFLICT", f"{office_label(office)} is already CLEARED for this student")
    reason = f"Signed off by {who}" + (f": {note}" if note else "")
    try:
        db.upsert_clearance(conn, student_id, office, "CLEARED", reason, "MANUAL", who)
        db.add_audit(conn, who, "SIGNOFF", student_id, office, note or None)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"student_id": student_id, "office": office, "status": "CLEARED"}


def put_hold(conn, student_id, office, who, reason):
    """Staff put an office on HOLD (reason required, 3 to 200 characters)."""
    _check_target(conn, student_id, office)
    reason = _clean_text(reason, 3, required=True)
    try:
        db.upsert_clearance(conn, student_id, office, "HOLD", reason, "MANUAL", who)
        db.add_audit(conn, who, "HOLD", student_id, office, reason)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"student_id": student_id, "office": office, "status": "HOLD"}
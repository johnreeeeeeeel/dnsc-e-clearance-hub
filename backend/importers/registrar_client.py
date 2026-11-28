"""Registrar API client (R5). Standard library only.

Handles: paging, timeouts, connection errors, 401/404/400 (no retry), 5xx incl. the mock's
503 + Retry-After (retried), and bad JSON / unexpected response shape.

Typical use:
    import db, registrar_client
    db.init_db()
    with db.get_conn() as conn:
        print(registrar_client.sync_students(conn))
"""
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

import config
import db

PROGRAM_CODES = {"AGRI", "CRIM", "EDMATH", "IS", "IT"}
STUDENT_ID_RE = re.compile(r"^\d{4}-\d{5}$")
LOA_REASON = "Student is on leave of absence; clearance not applicable until re-enrolled."
MAX_RETRY_WAIT = 10  # seconds; never wait longer than this, whatever Retry-After says


# ------------------------------------------------------------------ errors
class RegistrarError(Exception):
    """Base class for every Registrar client problem."""


class RegistrarAuthError(RegistrarError):
    """401: missing or wrong API key. Fix .env; retrying will not help."""


class RegistrarNotFound(RegistrarError):
    """404: unknown student or endpoint."""


class RegistrarBadRequest(RegistrarError):
    """400 (or another 4xx): our request was wrong."""


class RegistrarUnavailable(RegistrarError):
    """Timeout, connection failure or 5xx that did not recover after retries."""


class RegistrarBadResponse(RegistrarError):
    """The server answered but the body was not valid JSON or not the expected shape."""


# ------------------------------------------------------------------ client
class RegistrarClient:
    def __init__(self, base_url=None, api_key=None, timeout=5, max_attempts=4, sleep=time.sleep):
        self.base_url = (base_url or config.get("REGISTRAR_API_URL", "http://127.0.0.1:8001/api/v1")).rstrip("/")
        self.api_key = api_key if api_key is not None else config.get("REGISTRAR_API_KEY", "")
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.sleep = sleep
        if not self.api_key:
            raise RegistrarAuthError("REGISTRAR_API_KEY is not set (check your .env)")

    # one HTTP call, no retry
    def _once(self, path, params=None):
        url = self.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"X-API-Key": self.api_key, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers
        except (socket.timeout, TimeoutError) as e:
            raise RegistrarUnavailable("Registrar timed out") from e
        except urllib.error.URLError as e:
            if isinstance(e.reason, (socket.timeout, TimeoutError)):
                raise RegistrarUnavailable("Registrar timed out") from e
            raise RegistrarUnavailable(f"Cannot reach Registrar: {e.reason}") from e
        except OSError as e:
            raise RegistrarUnavailable(f"Network error: {e}") from e
        return 200, raw, {}

    def _wait_time(self, headers, attempt):
        retry_after = headers.get("Retry-After") if headers else None
        try:
            wait = float(retry_after) if retry_after is not None else 2 ** (attempt - 1)
        except ValueError:
            wait = 2 ** (attempt - 1)
        return max(0, min(wait, MAX_RETRY_WAIT))

    # one call with retries on timeouts, connection errors and 5xx
    def get_json(self, path, params=None):
        last = "unknown problem"
        for attempt in range(1, self.max_attempts + 1):
            headers = None
            try:
                status, raw, headers = self._once(path, params)
            except RegistrarUnavailable as e:
                last = str(e)
                status = None
            if status == 200:
                try:
                    return json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError) as e:
                    raise RegistrarBadResponse("Registrar sent invalid JSON") from e
            if status == 401:
                raise RegistrarAuthError("Registrar rejected the API key (401)")
            if status == 404:
                raise RegistrarNotFound("Not found in Registrar (404)")
            if status is not None and 400 <= status < 500:
                raise RegistrarBadRequest(f"Registrar refused the request ({status})")
            if status is not None:  # 5xx
                last = f"Registrar returned {status}"
            if attempt < self.max_attempts:
                self.sleep(self._wait_time(headers, attempt))
        raise RegistrarUnavailable(f"{last} (gave up after {self.max_attempts} attempts)")

    # ---------------------------------------------------------- endpoints
    def fetch_student(self, student_id):
        if not STUDENT_ID_RE.match(student_id or ""):
            raise RegistrarBadRequest("student_id must look like 2024-12345")
        data = self.get_json("/students/" + student_id)
        if not isinstance(data, dict) or "student_id" not in data:
            raise RegistrarBadResponse("Unexpected student record")
        return data

    def fetch_all_students(self, size=20):
        """Walk every page and return one list. Nothing is returned if any page fails."""
        students, page = [], 1
        while True:
            body = self.get_json("/students", {"page": page, "size": size})
            if (not isinstance(body, dict) or not isinstance(body.get("data"), list)
                    or not isinstance(body.get("has_next"), bool)):
                raise RegistrarBadResponse(f"Unexpected response on page {page}")
            students.extend(body["data"])
            if not body["has_next"]:
                return students
            page += 1
            if page > 1000:
                raise RegistrarBadResponse("Too many pages; stopping")


# -------------------------------------------------------------- validation
def validate_student(s):
    """Return a list of reason codes (empty list = valid). Follows mapping spec section 3."""
    if not isinstance(s, dict):
        return ["MISSING_FIELD"]
    reasons = []
    required = ("student_id", "last_name", "first_name", "program_code", "year_level", "email", "status")
    if any(k not in s or s[k] in (None, "") for k in required):
        if not s.get("last_name") or not s.get("first_name"):
            reasons.append("MISSING_NAME")
        if any(k not in s or s[k] in (None, "") for k in ("student_id", "program_code", "year_level", "email", "status")):
            reasons.append("MISSING_FIELD")
    sid = s.get("student_id")
    if not isinstance(sid, str) or not STUDENT_ID_RE.match(sid):
        reasons.append("BAD_STUDENT_ID")
    if s.get("program_code") and s["program_code"] not in PROGRAM_CODES:
        reasons.append("UNKNOWN_PROGRAM")
    yl = s.get("year_level")
    if yl not in (None, "") and (isinstance(yl, bool) or not isinstance(yl, int) or not 1 <= yl <= 6):
        reasons.append("BAD_YEAR_LEVEL")
    email = s.get("email")
    if email not in (None, "") and (not isinstance(email, str) or "@" not in email):
        reasons.append("BAD_EMAIL")
    return list(dict.fromkeys(reasons))


def registrar_office_status(student_status):
    """ENROLLED gives CLEARED; LOA gives HOLD (team rule in decisions.md); anything else HOLD."""
    if student_status == "ENROLLED":
        return "CLEARED", "Enrolled"
    if student_status == "LOA":
        return "HOLD", LOA_REASON
    return "HOLD", "Unknown registrar status"


# -------------------------------------------------------------------- sync
def sync_students(conn, client=None):
    """Pull the master list and save it. All pages are fetched BEFORE anything is written,
    so a failed sync leaves the database unchanged. Returns a summary dict."""
    client = client or RegistrarClient()
    records = client.fetch_all_students()
    saved = rejected = blocked = 0
    seen = set()
    for i, s in enumerate(records, 1):
        reasons = validate_student(s)
        sid = s.get("student_id") if isinstance(s, dict) else None
        if not reasons and sid in seen:
            reasons = ["DUPLICATE"]
        if reasons:
            db.add_reject(conn, "registrar", "registrar-api", f"record {i}", sid, reasons)
            rejected += 1
            continue
        seen.add(sid)
        db.upsert_student(conn, s)
        status, reason = registrar_office_status(s["status"])
        if db.upsert_clearance(conn, sid, "REGISTRAR", status, reason, "IMPORT", "system", "registrar-api"):
            saved += 1
        else:
            blocked += 1  # a staff member's manual decision is kept
    conn.commit()
    return {"received": len(records), "saved": saved, "rejected": rejected, "kept_manual": blocked}


if __name__ == "__main__":
    db.init_db()
    with db.get_conn() as c:
        try:
            print(sync_students(c))
        except RegistrarError as e:
            raise SystemExit(f"Sync failed: {e}")
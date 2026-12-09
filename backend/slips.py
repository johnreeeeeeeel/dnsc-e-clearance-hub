"""Clearance slips (R15): a signed token + a short code, both saved in the `slips` table.

The token is HMAC-SHA256 signed and has typ "slip", so a login token can never be used as a slip.
The database row is what makes a slip real: the token or the short code must match a stored slip.
Whether the student is STILL cleared is checked by the server when the slip is verified.
"""
import hashlib
import hmac
import io
import json
import re
import secrets
import sqlite3
import time

import security

SLIP_TTL = 30 * 24 * 3600                      # 30 days
ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"  # A to Z and 2 to 7
CODE_RE = re.compile(r"^[A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS slips (
    code       TEXT PRIMARY KEY,
    student_id TEXT NOT NULL REFERENCES students(student_id),
    issued_at  INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
)"""


def ensure_table(conn):
    """Create the slips table if it is missing (safe to call many times)."""
    conn.execute(SCHEMA)


def _new_code():
    raw = "".join(secrets.choice(ALPHABET) for _ in range(12))
    return "-".join(raw[i:i + 4] for i in (0, 4, 8))      # e.g. K7QM-2WXP-9DTA


def make_token(code, student_id, issued_at, expires_at, secret=None):
    payload = {"typ": "slip", "sub": student_id, "code": code, "iat": issued_at, "exp": expires_at}
    body = security._b64(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
    sig = hmac.new(security._secret(secret), body.encode("ascii"), hashlib.sha256).digest()
    return body + "." + security._b64(sig)


def issue_slip(conn, student_id, secret=None, now=None, ttl=SLIP_TTL):
    """Return the student's valid slip, or create and save a new one.
    Result: dict(code, token, issued_at, expires_at, new). The caller commits."""
    ensure_table(conn)
    now = int(now if now is not None else time.time())
    row = conn.execute(
        "SELECT code, issued_at, expires_at FROM slips WHERE student_id = ? AND expires_at > ? "
        "ORDER BY expires_at DESC LIMIT 1", (student_id, now)).fetchone()
    new = row is None
    if new:
        for _ in range(5):                                  # a clash on the random code is very unlikely
            code = _new_code()
            try:
                conn.execute("INSERT INTO slips (code, student_id, issued_at, expires_at) VALUES (?, ?, ?, ?)",
                             (code, student_id, now, now + ttl))
                break
            except sqlite3.IntegrityError:
                continue
        else:
            raise RuntimeError("Could not create a slip code")
        row = {"code": code, "issued_at": now, "expires_at": now + ttl}
    code, issued_at, expires_at = row["code"], row["issued_at"], row["expires_at"]
    return {"code": code, "token": make_token(code, student_id, issued_at, expires_at, secret),
            "issued_at": issued_at, "expires_at": expires_at, "new": new}


def verify_slip(conn, token=None, code=None, secret=None, now=None):
    """Check a token or a short code. Returns {student_id, code, expires_at} or raises security.TokenError."""
    ensure_table(conn)
    now = int(now if now is not None else time.time())

    if token is not None:
        try:
            body, sig = token.split(".")
            expected = hmac.new(security._secret(secret), body.encode("ascii"), hashlib.sha256).digest()
            if not hmac.compare_digest(expected, security._unb64(sig)):
                raise security.TokenError("BAD_SIGNATURE", "This is not a valid slip")
            payload = json.loads(security._unb64(body))
        except security.TokenError:
            raise
        except (ValueError, AttributeError, TypeError, UnicodeError):
            raise security.TokenError("BAD_SIGNATURE", "This is not a valid slip")
        if (not isinstance(payload, dict) or payload.get("typ") != "slip"
                or not isinstance(payload.get("exp"), int) or not isinstance(payload.get("sub"), str)
                or not isinstance(payload.get("code"), str)):
            raise security.TokenError("BAD_SIGNATURE", "This is not a valid slip")
        if now >= payload["exp"]:
            raise security.TokenError("EXPIRED", "This slip has expired")
        row = conn.execute("SELECT code, student_id, expires_at FROM slips WHERE code = ?",
                           (payload["code"],)).fetchone()
        if row is None or row["student_id"] != payload["sub"]:
            raise security.TokenError("UNKNOWN_SLIP", "This slip was not issued by the Hub")
    else:
        row = conn.execute("SELECT code, student_id, expires_at FROM slips WHERE code = ?", (code,)).fetchone()
        if row is None:
            raise security.TokenError("NOT_FOUND", "Unknown short code")
        if now >= row["expires_at"]:
            raise security.TokenError("EXPIRED", "This slip has expired")

    return {"student_id": row["student_id"], "code": row["code"], "expires_at": row["expires_at"]}


def qr_svg(text, caption=None):
    """SVG text of a QR code for `text`, with an optional caption (the short code) under it.
    Needs the 'qrcode' package (pip install qrcode)."""
    import html
    import qrcode
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=1, border=2)
    qr.add_data(text)
    qr.make(fit=True)
    matrix = qr.get_matrix()                       # includes the quiet border
    n = len(matrix)
    path = "".join(f"M{x},{y}h1v1h-1z"
                   for y, row in enumerate(matrix) for x, dark in enumerate(row) if dark)
    extra = round(n * 0.14) if caption else 0      # room for the caption line
    total_h = n + extra
    width = 320
    height = round(width * total_h / n)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {total_h}" '
        f'width="{width}" height="{height}">',
        f'<rect width="{n}" height="{total_h}" fill="#fff"/>',
        f'<path d="{path}" fill="#000"/>',
    ]
    if caption:
        size = round(n * 0.075, 2)
        parts.append(
            f'<text x="{n / 2}" y="{n + extra * 0.55}" text-anchor="middle" '
            f'font-family="monospace" font-weight="bold" font-size="{size}" fill="#000">'
            f'{html.escape(caption)}</text>')
    parts.append("</svg>")
    return "".join(parts)
"""Clearance slip tokens and QR codes (R12).

A slip token is signed like a login token (HMAC-SHA256) but has typ "slip", so a login token can
never be used as a slip and a slip can never be used to log in. It holds only the student ID.
Whether the student is STILL cleared is checked by the server when the slip is verified.
"""
import hashlib
import hmac
import io
import json
import time

import security

SLIP_TTL = 7 * 24 * 3600          # 7 days (student.js tells the student the same)


def create_slip(student_id, secret=None, ttl=SLIP_TTL, now=None):
    now = int(now if now is not None else time.time())
    payload = {"typ": "slip", "sub": student_id, "iat": now, "exp": now + ttl}
    body = security._b64(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
    sig = hmac.new(security._secret(secret), body.encode("ascii"), hashlib.sha256).digest()
    return body + "." + security._b64(sig), payload["exp"]


def verify_slip(token, secret=None, now=None):
    """Return the payload or raise security.TokenError."""
    try:
        body, sig = token.split(".")
        expected = hmac.new(security._secret(secret), body.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, security._unb64(sig)):
            raise security.TokenError("BAD_SLIP", "This is not a valid slip")
        payload = json.loads(security._unb64(body))
    except security.TokenError:
        raise
    except (ValueError, AttributeError, TypeError, UnicodeError):
        raise security.TokenError("BAD_SLIP", "This is not a valid slip")
    if (not isinstance(payload, dict) or payload.get("typ") != "slip"
            or not isinstance(payload.get("exp"), int) or not isinstance(payload.get("sub"), str)):
        raise security.TokenError("BAD_SLIP", "This is not a valid slip")
    if int(now if now is not None else time.time()) >= payload["exp"]:
        raise security.TokenError("SLIP_EXPIRED", "This slip has expired")
    return payload


def qr_svg(text):
    """SVG text of a QR code for `text`. Needs the 'qrcode' package (pip install qrcode)."""
    import qrcode
    import qrcode.image.svg
    img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode("utf-8")
"""Security helpers for the Hub (R11-R16).

PIECE 3 adds only verify_manifest() (R14), because both importers need it.
Jason (security engineer): add password hashing, tokens, roles, slip tokens and masking below.
"""
import hashlib
import hmac
import json
import os

import config
import db

MAX_FILE_BYTES = 20 * 1024 * 1024   # allow-list rule for imported files (R11)
REQUIRED_MANIFEST_FIELDS = {"file": str, "source": str, "sha256": str, "record_count": int,
                            "created_at": str, "nonce": str, "signature": str}


class ManifestError(Exception):
    """A whole import file is refused. `code` is one of the codes in docs/mapping_spec.md."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def verify_manifest(path, expected_source, conn=None, key=None):
    """Check a drop-folder file BEFORE any record is read. Returns (manifest, file_bytes).

    Order: manifest readable -> HMAC signature -> file hash -> source -> not replayed.
    The bytes that were hashed are returned, so the importer parses exactly what was verified.
    Raises ManifestError(code, message).
    """
    key = key if key is not None else config.get("STARTER_HMAC_KEY", "")
    if not key:
        raise ManifestError("NO_KEY", "STARTER_HMAC_KEY is not set in .env")
    key = key.encode() if isinstance(key, str) else key

    # 1. manifest must exist and be well-formed
    try:
        with open(path + ".manifest.json", encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        raise ManifestError("NO_MANIFEST", "Manifest missing or not valid JSON")
    if not isinstance(m, dict) or any(
            not isinstance(m.get(k), t) or isinstance(m.get(k), bool) for k, t in REQUIRED_MANIFEST_FIELDS.items()):
        raise ManifestError("NO_MANIFEST", "Manifest is missing required fields")

    # 2. signature over the manifest without "signature" (sorted keys, compact separators)
    body = json.dumps({k: v for k, v in m.items() if k != "signature"},
                      sort_keys=True, separators=(",", ":")).encode()
    expected = hmac.new(key, body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, m["signature"].lower()):
        raise ManifestError("BAD_SIGNATURE", "Manifest signature is invalid")

    # 3. the file itself, read as raw bytes
    try:
        if os.path.getsize(path) > MAX_FILE_BYTES:
            raise ManifestError("FILE_TOO_LARGE", "File is larger than 20 MB")
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        raise ManifestError("NO_FILE", "Import file cannot be read")
    if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), m["sha256"].lower()):
        raise ManifestError("HASH_MISMATCH", "File was altered after signing")

    # 4. right kind of file for this importer
    if m["source"] != expected_source:
        raise ManifestError("WRONG_SOURCE", f"Manifest source is '{m['source']}', expected '{expected_source}'")

    # 5. a nonce that was already imported means a replayed file
    if conn is not None and db.nonce_used(conn, m["nonce"]):
        raise ManifestError("REPLAYED_FILE", "This file was already imported (nonce reused)")
    return m, raw

# ---------------------------------------------------------------- authentication
# These helpers support Phase 2 item 6. The remaining security/features work
# described in Phase 3 is outside this patch.
import base64
import secrets
import time

PBKDF2_ITERATIONS = 310_000
ACCESS_TOKEN_SECONDS = 60 * 60  # 1 hour


class TokenError(Exception):
    """Raised when an access token is missing, invalid, or expired."""


def hash_password(password, iterations=PBKDF2_ITERATIONS):
    """Return (password_hash, salt) using PBKDF2-HMAC-SHA256."""
    if not isinstance(password, str) or not password:
        raise ValueError("password must be a non-empty string")
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations
    ).hex()
    return digest, salt


def verify_password(password, salt, expected_hash, iterations=PBKDF2_ITERATIONS):
    """Constant-time password verification."""
    if not all(isinstance(v, str) for v in (password, salt, expected_hash)):
        return False
    actual = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations
    ).hex()
    return hmac.compare_digest(actual, expected_hash)


def _b64url_encode(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(value):
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def create_access_token(username, role, expires_in=ACCESS_TOKEN_SECONDS):
    """Create a compact HMAC-SHA256 signed token. Returns (token, lifetime_seconds)."""
    secret = config.get("HUB_SECRET_KEY", "")
    if not secret:
        raise RuntimeError("HUB_SECRET_KEY is not configured")
    if role not in ("student", "staff", "admin"):
        raise ValueError("Invalid user role")
    now = int(time.time())
    payload = {
        "sub": username,
        "role": role,
        "iat": now,
        "exp": now + int(expires_in),
    }
    encoded = _b64url_encode(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
    signature = hmac.new(secret.encode(), encoded.encode("ascii"), hashlib.sha256).digest()
    return encoded + "." + _b64url_encode(signature), int(expires_in)


def decode_access_token(token):
    """Validate token signature and expiry; return its claims."""
    secret = config.get("HUB_SECRET_KEY", "")
    if not secret:
        raise TokenError("Authentication is not configured")
    try:
        encoded, supplied_signature = token.split(".", 1)
        expected_signature = _b64url_encode(
            hmac.new(secret.encode(), encoded.encode("ascii"), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(expected_signature, supplied_signature):
            raise TokenError("Invalid access token")
        payload = json.loads(_b64url_decode(encoded).decode("utf-8"))
        if not isinstance(payload, dict):
            raise TokenError("Invalid access token")
        if not isinstance(payload.get("sub"), str) or payload.get("role") not in ("student", "staff", "admin"):
            raise TokenError("Invalid access token")
        if not isinstance(payload.get("exp"), int) or payload["exp"] <= int(time.time()):
            raise TokenError("Access token has expired")
        return payload
    except TokenError:
        raise
    except (ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
        raise TokenError("Invalid access token")

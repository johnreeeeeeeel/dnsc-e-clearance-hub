"""Security helpers for the Hub (R11-R16).

PIECE 3 adds only verify_manifest() (R14), because both importers need it.
Jason (security engineer): add password hashing, tokens, roles, slip tokens and masking below.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time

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


# ======================================================================= passwords (R12)
ITERATIONS = 600_000          # PBKDF2-HMAC-SHA256 work factor; tests lower it to stay fast
MAX_PASSWORD_LENGTH = 128


def hash_password(password, iterations=None):
    """Return (password_hash, salt_hex). Format: pbkdf2_sha256$<iterations>$<hash_hex>.
    A new random 16-byte salt is made for every password."""
    iterations = iterations or ITERATIONS
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${digest.hex()}", salt.hex()


def verify_password(password, stored_hash, salt_hex):
    """True only if the password matches. Never raises on a damaged record."""
    try:
        algo, iterations, expected = stored_hash.split("$")
        if algo != "pbkdf2_sha256" or len(password) > MAX_PASSWORD_LENGTH:
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations))
        return hmac.compare_digest(digest.hex(), expected)
    except (ValueError, AttributeError, TypeError):
        return False


_DUMMY_HASH = None


def burn_time(password):
    """Do the same work as a real check, so an unknown username takes as long as a wrong password."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None or int(_DUMMY_HASH[0].split("$")[1]) != ITERATIONS:
        _DUMMY_HASH = hash_password("dummy-password")
    verify_password(password, _DUMMY_HASH[0], _DUMMY_HASH[1])


# ========================================================================= tokens (R12)
TOKEN_TTL = 1800              # 30 minutes (docs/api_spec.md)


class TokenError(Exception):
    """code is BAD_TOKEN or TOKEN_EXPIRED."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _secret(secret=None):
    secret = secret if secret is not None else config.get("HUB_SECRET_KEY", "")
    if len(secret) < 16:
        raise RuntimeError("HUB_SECRET_KEY is missing or shorter than 16 characters (check .env)")
    return secret.encode("utf-8")


def create_token(username, role, office=None, secret=None, ttl=TOKEN_TTL, now=None):
    """Signed token: base64url(json payload) + '.' + base64url(HMAC-SHA256). Holds no password."""
    now = int(now if now is not None else time.time())
    payload = {"sub": username, "role": role, "office": office, "iat": now, "exp": now + ttl}
    body = _b64(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
    sig = hmac.new(_secret(secret), body.encode("ascii"), hashlib.sha256).digest()
    return body + "." + _b64(sig)


def verify_token(token, secret=None, now=None):
    """Return the payload dict or raise TokenError."""
    try:
        body, sig = token.split(".")
        expected = hmac.new(_secret(secret), body.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(sig)):
            raise TokenError("BAD_TOKEN", "Invalid token")
        payload = json.loads(_unb64(body))
    except TokenError:
        raise
    except (ValueError, AttributeError, TypeError, UnicodeError):
        raise TokenError("BAD_TOKEN", "Invalid token")
    if not isinstance(payload, dict) or not isinstance(payload.get("exp"), int) or not isinstance(payload.get("sub"), str):
        raise TokenError("BAD_TOKEN", "Invalid token")
    if int(now if now is not None else time.time()) >= payload["exp"]:
        raise TokenError("TOKEN_EXPIRED", "Token expired, please log in again")
    return payload


# ============================================================================ throttle (R12)
class LoginThrottle:
    """Block a username after `max_failures` wrong passwords within `window` seconds (in memory)."""
    def __init__(self, max_failures=5, window=600):
        self.max_failures, self.window, self.failures = max_failures, window, {}

    def _recent(self, key, now):
        recent = [t for t in self.failures.get(key, []) if now - t < self.window]
        self.failures[key] = recent
        return recent

    def retry_after(self, key, now=None):
        """Seconds to wait if blocked, else 0."""
        now = now if now is not None else time.time()
        recent = self._recent(key.lower(), now)
        if len(recent) >= self.max_failures:
            return max(1, int(self.window - (now - recent[0])))
        return 0

    def record_failure(self, key, now=None):
        now = now if now is not None else time.time()
        self._recent(key.lower(), now).append(now)

    def reset(self, key):
        self.failures.pop(key.lower(), None)
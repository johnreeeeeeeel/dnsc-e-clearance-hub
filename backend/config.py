"""Settings, read from environment variables or the .env file (R13).
Standard library only. Real environment variables win over .env."""
import os
from datetime import datetime, timedelta, timezone

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BACKEND_DIR)


def _load_env_file(path):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file(os.path.join(ROOT, ".env"))


def get(name, default=None):
    return os.environ.get(name, default)


def database_path():
    path = get("DATABASE_PATH", "hub.db")
    return path if os.path.isabs(path) else os.path.join(ROOT, path)


PH_TZ = timezone(timedelta(hours=8))


def now_iso():
    """Current time in the Philippines, ISO 8601 (e.g. 2026-11-27T10:00:00+08:00)."""
    return datetime.now(PH_TZ).replace(microsecond=0).isoformat()
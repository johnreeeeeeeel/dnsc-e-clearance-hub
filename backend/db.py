"""SQLite database for the Hub (R13: parameterized queries ONLY).

Never build SQL with f-strings or + using user input. Always use ? placeholders.
"""
import json
import sqlite3

import config

OFFICES = ("REGISTRAR", "LIBRARY", "ACCOUNTING", "STUDENT_AFFAIRS")
STATUSES = ("CLEARED", "HOLD")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    salt          TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('student','staff','admin')),
    office        TEXT CHECK (office IS NULL OR office IN
                    ('REGISTRAR','LIBRARY','ACCOUNTING','STUDENT_AFFAIRS')),
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS students (
    student_id     TEXT PRIMARY KEY,
    last_name      TEXT NOT NULL,
    first_name     TEXT NOT NULL,
    middle_initial TEXT,
    program_code   TEXT NOT NULL,
    program_name   TEXT,
    year_level     INTEGER NOT NULL,
    email          TEXT,
    status         TEXT NOT NULL,
    synced_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS clearance (
    student_id  TEXT NOT NULL REFERENCES students(student_id),
    office      TEXT NOT NULL CHECK (office IN
                  ('REGISTRAR','LIBRARY','ACCOUNTING','STUDENT_AFFAIRS')),
    status      TEXT NOT NULL CHECK (status IN ('CLEARED','HOLD')),
    reason      TEXT NOT NULL,
    source      TEXT NOT NULL CHECK (source IN ('IMPORT','MANUAL')),
    source_file TEXT,
    updated_at  TEXT NOT NULL,
    updated_by  TEXT NOT NULL,
    PRIMARY KEY (student_id, office)
);

CREATE TABLE IF NOT EXISTS reject_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source      TEXT NOT NULL,
    source_file TEXT NOT NULL,
    position    TEXT NOT NULL,
    student_id  TEXT,
    reasons     TEXT NOT NULL,
    logged_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS import_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source_file TEXT NOT NULL,
    source      TEXT NOT NULL,
    nonce       TEXT UNIQUE,
    accepted    INTEGER NOT NULL DEFAULT 0,
    rejected    INTEGER NOT NULL DEFAULT 0,
    result      TEXT NOT NULL,
    run_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    "when"     TEXT NOT NULL,
    who        TEXT NOT NULL,
    action     TEXT NOT NULL,
    student_id TEXT,
    office     TEXT,
    detail     TEXT
);

CREATE TABLE IF NOT EXISTS holidays_cache (
    date TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    year INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_clearance_office_status ON clearance (office, status);
CREATE INDEX IF NOT EXISTS idx_reject_source ON reject_log (source);
"""


def get_conn(path=None):
    """Open a connection. Rows behave like dicts. Foreign keys are enforced."""
    conn = sqlite3.connect(path or config.database_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(path=None):
    """Create all tables (safe to call many times). Closes its connection (Windows keeps the
    file locked while a connection is open)."""
    conn = get_conn(path)
    try:
        conn.executescript(SCHEMA)  # constant SQL, no user input
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- students
def upsert_student(conn, s):
    """Insert or update one student from a Registrar JSON record."""
    conn.execute(
        """INSERT INTO students (student_id, last_name, first_name, middle_initial,
                                 program_code, program_name, year_level, email, status, synced_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(student_id) DO UPDATE SET
             last_name=excluded.last_name, first_name=excluded.first_name,
             middle_initial=excluded.middle_initial, program_code=excluded.program_code,
             program_name=excluded.program_name, year_level=excluded.year_level,
             email=excluded.email, status=excluded.status, synced_at=excluded.synced_at""",
        (s["student_id"], s["last_name"], s["first_name"], s.get("middle_initial"),
         s["program_code"], s.get("program_name"), s["year_level"], s.get("email"),
         s["status"], config.now_iso()),
    )


def get_student(conn, student_id):
    return conn.execute("SELECT * FROM students WHERE student_id = ?", (student_id,)).fetchone()


def student_ids(conn):
    return {r["student_id"] for r in conn.execute("SELECT student_id FROM students")}


# --------------------------------------------------------------- clearance
def upsert_clearance(conn, student_id, office, status, reason, source, updated_by,
                     source_file=None):
    """Write one office row. An IMPORT never overwrites a MANUAL row (mapping spec rule 7).
    Returns True if a row was written, False if it was blocked by a MANUAL row."""
    cur = conn.execute(
        """INSERT INTO clearance (student_id, office, status, reason, source, source_file,
                                  updated_at, updated_by)
           VALUES (?,?,?,?,?,?,?,?)
           ON CONFLICT(student_id, office) DO UPDATE SET
             status=excluded.status, reason=excluded.reason, source=excluded.source,
             source_file=excluded.source_file, updated_at=excluded.updated_at,
             updated_by=excluded.updated_by
           WHERE clearance.source <> 'MANUAL' OR excluded.source = 'MANUAL'""",
        (student_id, office, status, reason, source, source_file, config.now_iso(), updated_by),
    )
    return cur.rowcount == 1


def get_clearance(conn, student_id):
    """All office rows for a student, in a fixed office order."""
    rows = conn.execute("SELECT * FROM clearance WHERE student_id = ?", (student_id,)).fetchall()
    return sorted(rows, key=lambda r: OFFICES.index(r["office"]))


# ------------------------------------------------------------------- users
def create_user(conn, username, password_hash, salt, role, office=None):
    """Returns True if created, False if the username already exists."""
    cur = conn.execute(
        """INSERT OR IGNORE INTO users (username, password_hash, salt, role, office, created_at)
           VALUES (?,?,?,?,?,?)""",
        (username, password_hash, salt, role, office, config.now_iso()),
    )
    return cur.rowcount == 1


def get_user(conn, username):
    return conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


# ------------------------------------------------------------- import logs
def add_reject(conn, source, source_file, position, student_id, reasons):
    conn.execute(
        """INSERT INTO reject_log (source, source_file, position, student_id, reasons, logged_at)
           VALUES (?,?,?,?,?,?)""",
        (source, source_file, position, student_id, json.dumps(list(reasons)), config.now_iso()),
    )


def nonce_used(conn, nonce):
    return conn.execute("SELECT 1 FROM import_log WHERE nonce = ?", (nonce,)).fetchone() is not None


def add_import_log(conn, source_file, source, nonce, accepted, rejected, result):
    conn.execute(
        """INSERT INTO import_log (source_file, source, nonce, accepted, rejected, result, run_at)
           VALUES (?,?,?,?,?,?,?)""",
        (source_file, source, nonce, accepted, rejected, result, config.now_iso()),
    )


# ------------------------------------------------------------------- audit
def add_audit(conn, who, action, student_id=None, office=None, detail=None):
    conn.execute(
        """INSERT INTO audit_log ("when", who, action, student_id, office, detail)
           VALUES (?,?,?,?,?,?)""",
        (config.now_iso(), who, action, student_id, office, detail),
    )


if __name__ == "__main__":
    init_db()
    print("Database ready:", config.database_path())
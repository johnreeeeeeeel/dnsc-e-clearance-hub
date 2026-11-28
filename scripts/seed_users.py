# pyright: reportMissingImports=false
# (backend/ is added to sys.path below, which the editor cannot see)

"""Create demo accounts: 1 admin, 1 staff per office, and one student account per Registrar student.

Run from the project root, AFTER syncing students (python backend/registrar_client.py):
    python scripts/seed_users.py
Passwords come from .env (each 8+ characters), one per account type:
    ADMIN_PASSWORD, REGISTRAR_PASSWORD, LIBRARIAN_PASSWORD, CASHIER_PASSWORD, OSA_PASSWORD,
    STUDENT_PASSWORD (shared by all students)
A missing staff password falls back to STAFF_PASSWORD, then DEMO_PASSWORD. Never commit .env.
Safe to run twice (skips existing users, so a changed password needs the users table cleared first).
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))
import config  # noqa: E402
import db  # noqa: E402
import security  # noqa: E402

# (username, role, office, .env setting that holds this account's password)
STAFF = [("admin1", "admin", None, "ADMIN_PASSWORD"),
         ("registrar1", "staff", "REGISTRAR", "REGISTRAR_PASSWORD"),
         ("librarian1", "staff", "LIBRARY", "LIBRARIAN_PASSWORD"),
         ("cashier1", "staff", "ACCOUNTING", "CASHIER_PASSWORD"),
         ("osa1", "staff", "STUDENT_AFFAIRS", "OSA_PASSWORD")]
STUDENT_SETTING = "STUDENT_PASSWORD"


def password_for(setting, role):
    """The account's own setting, then the role-wide one, then DEMO_PASSWORD."""
    names = [setting] + (["STAFF_PASSWORD"] if role == "staff" else []) + ["DEMO_PASSWORD"]
    for name in names:
        value = config.get(name)
        if value:
            if len(value) < 8:
                sys.exit(f"{name} must be at least 8 characters.")
            return value
    sys.exit(f"Set {setting} (8+ characters) in .env first.")


def main():
    passwords = {u: password_for(s, r) for u, r, _o, s in STAFF}
    student_pw = password_for(STUDENT_SETTING, "student")
    db.init_db()
    conn = db.get_conn()
    try:
        ids = sorted(db.student_ids(conn))
        if not ids:
            print("Warning: no students in the database. Run: python backend/registrar_client.py")
        accounts = [(u, r, o, passwords[u]) for u, r, o, _s in STAFF] + [(sid, "student", None, student_pw) for sid in ids]
        created = 0
        for i, (username, role, office, pw) in enumerate(accounts, 1):
            if db.get_user(conn, username):
                continue
            pw_hash, salt = security.hash_password(pw)
            created += db.create_user(conn, username, pw_hash, salt, role, office)
            if i % 10 == 0:
                print(f"  ...{i}/{len(accounts)}")
        conn.commit()
        print(f"Created {created} new account(s); {len(accounts) - created} already existed.")
        print("Logins (password setting in brackets):")
        for u, _r, _o, s in STAFF:
            print(f"  {u:12} [{s}]")
        print(f"  <student ID>  [{STUDENT_SETTING}]")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
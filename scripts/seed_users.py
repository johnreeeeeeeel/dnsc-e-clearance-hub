# pyright: reportMissingImports=false
# (backend/ is added to sys.path below, which the editor cannot see)

"""Create demo accounts: 1 admin, 1 staff per office, and one student account per Registrar student.

Run from the project root, AFTER syncing students (python backend/registrar_client.py):
    python scripts/seed_users.py
Needs DEMO_PASSWORD in .env (8+ characters). Never commit .env. Safe to run twice (skips existing users).
For class demos only: all demo accounts share DEMO_PASSWORD. Real accounts need individual passwords.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))
import config  # noqa: E402
import db  # noqa: E402
import security  # noqa: E402

STAFF = [("admin1", "admin", None), ("registrar1", "staff", "REGISTRAR"), ("librarian1", "staff", "LIBRARY"),
         ("cashier1", "staff", "ACCOUNTING"), ("osa1", "staff", "STUDENT_AFFAIRS")]


def main():
    password = config.get("DEMO_PASSWORD", "")
    if len(password) < 8:
        sys.exit("Set DEMO_PASSWORD (8+ characters) in .env first.")
    db.init_db()
    conn = db.get_conn()
    try:
        ids = sorted(db.student_ids(conn))
        if not ids:
            print("Warning: no students in the database. Run: python backend/registrar_client.py")
        accounts = STAFF + [(sid, "student", None) for sid in ids]
        created = 0
        for i, (username, role, office) in enumerate(accounts, 1):
            if db.get_user(conn, username):
                continue
            pw_hash, salt = security.hash_password(password)
            created += db.create_user(conn, username, pw_hash, salt, role, office)
            if i % 10 == 0:
                print(f"  ...{i}/{len(accounts)}")
        conn.commit()
        print(f"Created {created} new account(s); {len(accounts) - created} already existed.")
        print("Staff logins: admin1, registrar1, librarian1, cashier1, osa1. Students log in with their student ID.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
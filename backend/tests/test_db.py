"""Tests for db.py. Run from the project root:  python -m unittest discover -s backend/tests -v"""
import gc
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import db  # noqa: E402

STUDENT = {"student_id": "2023-59928", "last_name": "Morales", "first_name": "Rhea",
           "middle_initial": "B", "program_code": "AGRI", "program_name": "BS Agriculture",
           "year_level": 4, "email": "rhea.morales@dnsc.edu.ph", "status": "ENROLLED"}


class DbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = os.path.join(self.tmp.name, "test.db")
        db.init_db(self.path)
        self.conn = db.get_conn(self.path)

    def tearDown(self):
        self.conn.close()
        gc.collect()          # release any leftover file handle (Windows)
        self.tmp.cleanup()

    def test_init_is_repeatable(self):
        db.init_db(self.path)
        db.init_db(self.path)

    def test_upsert_student_inserts_then_updates(self):
        db.upsert_student(self.conn, STUDENT)
        db.upsert_student(self.conn, dict(STUDENT, status="LOA"))
        self.assertEqual(db.get_student(self.conn, "2023-59928")["status"], "LOA")
        self.assertEqual(len(db.student_ids(self.conn)), 1)

    def test_clearance_needs_a_real_student(self):
        with self.assertRaises(sqlite3.IntegrityError):
            db.upsert_clearance(self.conn, "9999-99999", "LIBRARY", "HOLD", "x", "IMPORT", "system")

    def test_clearance_rejects_bad_office_and_status(self):
        db.upsert_student(self.conn, STUDENT)
        with self.assertRaises(sqlite3.IntegrityError):
            db.upsert_clearance(self.conn, "2023-59928", "CANTEEN", "HOLD", "x", "IMPORT", "system")
        with self.assertRaises(sqlite3.IntegrityError):
            db.upsert_clearance(self.conn, "2023-59928", "LIBRARY", "MAYBE", "x", "IMPORT", "system")

    def test_import_updates_import_row(self):
        db.upsert_student(self.conn, STUDENT)
        db.upsert_clearance(self.conn, "2023-59928", "LIBRARY", "HOLD", "fine", "IMPORT", "system")
        ok = db.upsert_clearance(self.conn, "2023-59928", "LIBRARY", "CLEARED", "paid", "IMPORT", "system")
        self.assertTrue(ok)
        self.assertEqual(db.get_clearance(self.conn, "2023-59928")[0]["status"], "CLEARED")

    def test_import_never_overwrites_manual(self):
        db.upsert_student(self.conn, STUDENT)
        db.upsert_clearance(self.conn, "2023-59928", "ACCOUNTING", "CLEARED", "receipt", "MANUAL", "cashier1")
        ok = db.upsert_clearance(self.conn, "2023-59928", "ACCOUNTING", "HOLD", "balance", "IMPORT", "system")
        self.assertFalse(ok)
        row = db.get_clearance(self.conn, "2023-59928")[0]
        self.assertEqual((row["status"], row["source"]), ("CLEARED", "MANUAL"))

    def test_manual_can_overwrite_import(self):
        db.upsert_student(self.conn, STUDENT)
        db.upsert_clearance(self.conn, "2023-59928", "ACCOUNTING", "HOLD", "balance", "IMPORT", "system")
        self.assertTrue(db.upsert_clearance(self.conn, "2023-59928", "ACCOUNTING", "CLEARED", "ok", "MANUAL", "cashier1"))

    def test_clearance_in_office_order(self):
        db.upsert_student(self.conn, STUDENT)
        for o in ("STUDENT_AFFAIRS", "LIBRARY", "REGISTRAR", "ACCOUNTING"):
            db.upsert_clearance(self.conn, "2023-59928", o, "CLEARED", "ok", "IMPORT", "system")
        self.assertEqual([r["office"] for r in db.get_clearance(self.conn, "2023-59928")], list(db.OFFICES))

    def test_sql_injection_text_is_just_data(self):
        evil = "2023-59928' OR '1'='1"
        self.assertIsNone(db.get_student(self.conn, evil))
        db.upsert_student(self.conn, STUDENT)
        self.assertIsNone(db.get_student(self.conn, evil))      # still nothing found
        self.assertEqual(len(db.student_ids(self.conn)), 1)     # table intact

    def test_nonce_replay_detection(self):
        self.assertFalse(db.nonce_used(self.conn, "abc"))
        db.add_import_log(self.conn, "f.csv", "accounting", "abc", 40, 2, "OK")
        self.assertTrue(db.nonce_used(self.conn, "abc"))
        with self.assertRaises(sqlite3.IntegrityError):          # same nonce cannot be stored twice
            db.add_import_log(self.conn, "f.csv", "accounting", "abc", 40, 2, "OK")

    def test_reject_and_audit_logs(self):
        db.add_reject(self.conn, "library", "f.xml", "LIB-0028", "2024-99999", ["NOT_IN_REGISTRAR", "BAD_DATE"])
        db.add_audit(self.conn, "cashier1", "SIGNOFF", "2023-59928", "ACCOUNTING", "receipt 1")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM reject_log").fetchone()[0], 1)
        self.assertEqual(self.conn.execute('SELECT who FROM audit_log').fetchone()[0], "cashier1")


if __name__ == "__main__":
    unittest.main()
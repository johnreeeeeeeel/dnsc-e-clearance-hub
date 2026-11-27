"""Tests for clearance.py. Run from the project root:  python -m unittest discover -s backend/tests -v"""
import gc
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import clearance as cl  # noqa: E402
import db  # noqa: E402
import registrar_client as rc  # noqa: E402
from importers import accounting_csv as acc  # noqa: E402
from importers import library_xml as lib  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
DEMO = "it312-starter-demo-key-change-me"
LIB_FILE = os.path.join(ROOT, "drop_folder", "library_export_2026-11-20.xml")
ACC_FILE = os.path.join(ROOT, "drop_folder", "accounting_balances_2026-11-20.csv")
STUDENTS = os.path.join(ROOT, "mock_registrar", "registrar_students.json")
HAVE_FILES = all(os.path.exists(p) for p in (LIB_FILE, ACC_FILE, STUDENTS))

LOA_STUDENT = "2025-81367"        # Ana Morales: LOA + 1 book + fine
ONE_HOLD = "2024-26826"           # Dela Cruz, Ramil M.: only a Library hold
ALL_CLEAR = "2023-25851"          # Morales, Paolo G.: nothing anywhere
NO_LIBRARY = "2026-45942"         # Aquino, Ana L.: not in the library file


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        path = os.path.join(self.tmp.name, "t.db")
        db.init_db(path)
        self.conn = db.get_conn(path)

    def tearDown(self):
        self.conn.close()
        gc.collect()
        self.tmp.cleanup()

    def load_students(self):
        with open(STUDENTS, encoding="utf-8") as f:
            for s in json.load(f)["students"]:
                db.upsert_student(self.conn, s)
                status, reason = rc.registrar_office_status(s["status"])
                db.upsert_clearance(self.conn, s["student_id"], "REGISTRAR", status, reason, "IMPORT", "system")
        self.conn.commit()

    def load_everything(self):
        self.load_students()
        self.assertEqual(lib.import_file(LIB_FILE, self.conn, DEMO)["status"], "IMPORTED")
        self.assertEqual(acc.import_file(ACC_FILE, self.conn, DEMO)["status"], "IMPORTED")


class SmallRuleTests(Base):
    STUDENT = {"student_id": "2023-59928", "last_name": "Morales", "first_name": "Rhea", "middle_initial": "B",
               "program_code": "AGRI", "program_name": "BS Agriculture", "year_level": 4,
               "email": "r@dnsc.edu.ph", "status": "ENROLLED"}

    def setUp(self):
        super().setUp()
        db.upsert_student(self.conn, self.STUDENT)
        self.conn.commit()

    def test_unknown_student_is_none(self):
        self.assertIsNone(cl.student_clearance(self.conn, "9999-99999"))

    def test_no_rows_at_all_means_cleared_everywhere(self):
        r = cl.student_clearance(self.conn, "2023-59928")
        self.assertEqual(r["overall"], "CLEARED")
        self.assertEqual([o["office"] for o in r["offices"]], list(cl.OFFICES))
        self.assertTrue(all(o["source"] == "DEFAULT" and o["updated_at"] is None for o in r["offices"]))
        self.assertEqual(r["offices"][1]["reason"], "No record in Library")
        self.assertEqual(r["offices"][3]["reason"], "No record in Student Affairs")

    def test_one_hold_makes_overall_hold_and_names_the_office(self):
        db.upsert_clearance(self.conn, "2023-59928", "ACCOUNTING", "HOLD", "Unpaid", "IMPORT", "system")
        r = cl.student_clearance(self.conn, "2023-59928")
        self.assertEqual((r["overall"], r["overall_reason"]), ("HOLD", "On hold at: Accounting"))

    def test_two_holds_are_both_listed_in_office_order(self):
        for o in ("ACCOUNTING", "REGISTRAR"):
            db.upsert_clearance(self.conn, "2023-59928", o, "HOLD", "x", "IMPORT", "system")
        self.assertEqual(cl.student_clearance(self.conn, "2023-59928")["overall_reason"],
                         "On hold at: Registrar, Accounting")

    def test_name_formatting(self):
        r = cl.student_clearance(self.conn, "2023-59928")
        self.assertEqual(r["name"], "Morales, Rhea B.")
        db.upsert_student(self.conn, dict(self.STUDENT, student_id="2023-11111", middle_initial=None))
        self.assertEqual(cl.student_clearance(self.conn, "2023-11111")["name"], "Morales, Rhea")

    def test_overall_status_function(self):
        self.assertEqual(cl.overall_status([{"office": "LIBRARY", "status": "CLEARED"}])[0], "CLEARED")
        self.assertEqual(cl.overall_status([{"office": "LIBRARY", "status": "HOLD"}])[0], "HOLD")


class SignOffAndHoldTests(Base):
    def setUp(self):
        super().setUp()
        self.load_students()
        db.upsert_clearance(self.conn, "2024-26826", "LIBRARY", "HOLD", "1 unreturned book(s)", "IMPORT", "system")
        self.conn.commit()

    def audit(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM audit_log ORDER BY id")]

    def test_signoff_clears_the_student_and_is_audited(self):
        self.assertEqual(cl.student_clearance(self.conn, "2024-26826")["overall"], "HOLD")
        out = cl.sign_off(self.conn, "2024-26826", "LIBRARY", "librarian1", "Book returned 11/21")
        self.assertEqual(out["status"], "CLEARED")
        r = cl.student_clearance(self.conn, "2024-26826")
        self.assertEqual(r["overall"], "CLEARED")
        lib_row = r["offices"][1]
        self.assertEqual((lib_row["source"], lib_row["updated_by"]), ("MANUAL", "librarian1"))
        self.assertEqual(lib_row["reason"], "Signed off by librarian1: Book returned 11/21")
        a = self.audit()
        self.assertEqual(len(a), 1)
        self.assertEqual((a[0]["who"], a[0]["action"], a[0]["student_id"], a[0]["office"], a[0]["detail"]),
                         ("librarian1", "SIGNOFF", "2024-26826", "LIBRARY", "Book returned 11/21"))
        self.assertTrue(a[0]["when"])

    def test_signoff_without_note(self):
        cl.sign_off(self.conn, "2024-26826", "LIBRARY", "librarian1")
        self.assertEqual(cl.student_clearance(self.conn, "2024-26826")["offices"][1]["reason"],
                         "Signed off by librarian1")

    def test_signoff_when_already_cleared_is_a_conflict(self):
        with self.assertRaises(cl.ClearanceError) as cm:
            cl.sign_off(self.conn, "2024-26826", "ACCOUNTING", "cashier1")   # no row = already CLEARED
        self.assertEqual(cm.exception.code, "CONFLICT")
        self.assertEqual(self.audit(), [])

    def test_hold_changes_overall_and_is_audited(self):
        cl.put_hold(self.conn, "2023-25851", "STUDENT_AFFAIRS", "osa1", "Unreturned laboratory equipment")
        r = cl.student_clearance(self.conn, "2023-25851")
        self.assertEqual((r["overall"], r["overall_reason"]), ("HOLD", "On hold at: Student Affairs"))
        a = self.audit()[0]
        self.assertEqual((a["action"], a["office"], a["detail"]), ("HOLD", "STUDENT_AFFAIRS", "Unreturned laboratory equipment"))

    def test_hold_then_signoff_round_trip(self):
        cl.put_hold(self.conn, "2023-25851", "ACCOUNTING", "cashier1", "Check bounced")
        cl.sign_off(self.conn, "2023-25851", "ACCOUNTING", "cashier1", "Paid cash")
        self.assertEqual(cl.student_clearance(self.conn, "2023-25851")["overall"], "CLEARED")
        self.assertEqual([a["action"] for a in self.audit()], ["HOLD", "SIGNOFF"])

    def test_bad_input_is_rejected_and_not_audited(self):
        bad = [("2023-25851", "CANTEEN", "abc"), ("2023-25851", "LIBRARY", "ab"), ("2023-25851", "LIBRARY", "   "),
               ("2023-25851", "LIBRARY", "x" * 201), ("2023-25851", "LIBRARY", "line\nbreak")]
        for sid, office, reason in bad:
            with self.assertRaises(cl.ClearanceError) as cm:
                cl.put_hold(self.conn, sid, office, "staff1", reason)
            self.assertEqual(cm.exception.code, "BAD_INPUT", (office, reason))
        self.assertEqual(self.audit(), [])

    def test_unknown_student_is_not_found(self):
        for fn in (lambda: cl.put_hold(self.conn, "9999-99999", "LIBRARY", "s", "reason"),
                   lambda: cl.sign_off(self.conn, "9999-99999", "LIBRARY", "s")):
            with self.assertRaises(cl.ClearanceError) as cm:
                fn()
            self.assertEqual(cm.exception.code, "NOT_FOUND")

    def test_sql_text_as_student_id_is_just_not_found(self):
        with self.assertRaises(cl.ClearanceError) as cm:
            cl.put_hold(self.conn, "2023-25851' OR '1'='1", "LIBRARY", "s", "reason")
        self.assertEqual(cm.exception.code, "NOT_FOUND")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM students").fetchone()[0], 40)

    def test_manual_hold_survives_a_later_import(self):
        cl.put_hold(self.conn, "2023-25851", "LIBRARY", "librarian1", "Lost book, assessing fine")
        db.upsert_clearance(self.conn, "2023-25851", "LIBRARY", "CLEARED", "No library obligations", "IMPORT", "system")
        self.assertEqual(cl.current_status(self.conn, "2023-25851", "LIBRARY"), "HOLD")


@unittest.skipUnless(HAVE_FILES, "starter files not found")
class RealDataTests(Base):
    def setUp(self):
        super().setUp()
        self.load_everything()

    def oracle_holds(self):
        """Students on HOLD, worked out straight from the table (independent of clearance.py)."""
        return {r[0] for r in self.conn.execute("SELECT DISTINCT student_id FROM clearance WHERE status='HOLD'")}

    def test_29_students_on_hold_11_cleared(self):
        s = cl.summary(self.conn)
        self.assertEqual((s["students"], s["hold"], s["cleared"]), (40, 29, 11))

    def test_every_student_has_four_offices_and_consistent_overall(self):
        held = self.oracle_holds()
        for sid in db.student_ids(self.conn):
            r = cl.student_clearance(self.conn, sid)
            self.assertEqual([o["office"] for o in r["offices"]], list(cl.OFFICES))
            self.assertEqual(r["overall"] == "HOLD", sid in held, sid)
            self.assertEqual(r["overall"] == "HOLD", any(o["status"] == "HOLD" for o in r["offices"]))

    def test_loa_student(self):
        r = cl.student_clearance(self.conn, LOA_STUDENT)
        self.assertEqual(r["name"], "Morales, Ana C.")
        self.assertEqual(r["registrar_status"], "LOA")
        self.assertEqual((r["overall"], r["overall_reason"]), ("HOLD", "On hold at: Registrar, Library"))
        self.assertEqual(r["offices"][0]["reason"], rc.LOA_REASON)

    def test_cleared_student(self):
        r = cl.student_clearance(self.conn, ALL_CLEAR)
        self.assertEqual((r["overall"], r["overall_reason"]), ("CLEARED", "Cleared in all offices"))

    def test_student_missing_from_library_file_is_cleared_there(self):
        o = cl.student_clearance(self.conn, NO_LIBRARY)["offices"][1]
        self.assertEqual((o["status"], o["reason"], o["source"]), ("CLEARED", "No record in Library", "DEFAULT"))

    def test_student_affairs_defaults_to_cleared_for_everyone(self):
        for sid in db.student_ids(self.conn):
            o = cl.student_clearance(self.conn, sid)["offices"][3]
            self.assertEqual((o["status"], o["source"]), ("CLEARED", "DEFAULT"))

    def test_listing_counts(self):
        self.assertEqual(cl.list_clearance(self.conn)[0], 160)                              # 40 x 4
        self.assertEqual(cl.list_clearance(self.conn, "LIBRARY", "HOLD")[0], 15)
        self.assertEqual(cl.list_clearance(self.conn, "LIBRARY", "CLEARED")[0], 25)       # incl. 15 with no record
        self.assertEqual(cl.list_clearance(self.conn, "ACCOUNTING", "HOLD")[0], 21)
        self.assertEqual(cl.list_clearance(self.conn, "REGISTRAR", "HOLD")[0], 1)
        self.assertEqual(cl.list_clearance(self.conn, "STUDENT_AFFAIRS", "HOLD")[0], 0)
        self.assertEqual(cl.list_clearance(self.conn, status="HOLD")[0], 15 + 21 + 1)

    def test_listing_rows_and_paging(self):
        total, page1 = cl.list_clearance(self.conn, "LIBRARY", "HOLD", page=1, size=10)
        _, page2 = cl.list_clearance(self.conn, "LIBRARY", "HOLD", page=2, size=10)
        _, page3 = cl.list_clearance(self.conn, "LIBRARY", "HOLD", page=3, size=10)
        self.assertEqual((total, len(page1), len(page2), len(page3)), (15, 10, 5, 0))
        ids = [r["student_id"] for r in page1 + page2]
        self.assertEqual(len(set(ids)), 15)
        self.assertEqual(ids, sorted(ids))
        self.assertTrue(all(r["office"] == "LIBRARY" and r["status"] == "HOLD" for r in page1 + page2))

    def test_listing_shows_default_rows_as_cleared(self):
        _, rows = cl.list_clearance(self.conn, "LIBRARY", "CLEARED", page=1, size=50)
        defaults = [r for r in rows if r["source"] == "DEFAULT"]
        self.assertEqual(len(defaults), 15)
        self.assertEqual(defaults[0]["reason"], "No record in Library")

    def test_listing_rejects_bad_arguments(self):
        for kw in ({"office": "LIBRARY' OR '1'='1"}, {"office": "CANTEEN"}, {"status": "MAYBE"},
                   {"page": 0}, {"size": 0}, {"size": 51}, {"page": "1"}):
            with self.assertRaises(ValueError, msg=str(kw)):
                cl.list_clearance(self.conn, **kw)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM students").fetchone()[0], 40)

    def test_holds_by_office_for_the_daily_summary(self):
        h = cl.holds_by_office(self.conn)
        self.assertEqual(list(h), list(cl.OFFICES))
        self.assertEqual([len(h[o]) for o in cl.OFFICES], [1, 15, 21, 0])
        self.assertEqual(h["REGISTRAR"][0]["student_id"], LOA_STUDENT)
        self.assertEqual(h["REGISTRAR"][0]["name"], "Morales, Ana C.")

    def test_summary_by_office(self):
        s = cl.summary(self.conn)["by_office"]
        self.assertEqual(s["LIBRARY"], {"HOLD": 15, "CLEARED": 25})
        self.assertEqual(s["ACCOUNTING"], {"HOLD": 21, "CLEARED": 19})

    def test_signoff_on_real_data_moves_the_numbers(self):
        cl.sign_off(self.conn, ONE_HOLD, "LIBRARY", "librarian1", "Returned")
        self.assertEqual(cl.summary(self.conn)["hold"], 28)
        self.assertEqual(cl.list_clearance(self.conn, "LIBRARY", "HOLD")[0], 14)


if __name__ == "__main__":
    unittest.main()

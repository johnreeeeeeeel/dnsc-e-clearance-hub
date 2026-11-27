"""Tests for importers/library_xml.py (R9, R14, R11).
Run from the project root:  python -m unittest discover -s backend/tests -v"""
import gc
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import db  # noqa: E402
from importers import accounting_csv as acc  # noqa: E402
from importers import library_xml as lib  # noqa: E402
from test_accounting_import import sign  # noqa: E402  (same signing helper as the starter kit)

ROOT = os.path.dirname(os.path.dirname(HERE))
DEMO = "it312-starter-demo-key-change-me"
LIB_FILE = os.path.join(ROOT, "drop_folder", "library_export_2026-11-20.xml")
ACC_FILE = os.path.join(ROOT, "drop_folder", "accounting_balances_2026-11-20.csv")
STUDENTS = os.path.join(ROOT, "mock_registrar", "registrar_students.json")
HAVE_FILES = os.path.exists(LIB_FILE) and os.path.exists(STUDENTS)


def borrower(card="LIB-0001", name="MORALES, Rhea B.", sid="2023-59928", program="BSA", borrowed="10/27/2026",
             books="0", fines="0.00"):
    return (f'<borrower card="{card}"><name>{name}</name><studentNo>{sid}</studentNo><program>{program}</program>'
            f'<yearLevel>4</yearLevel><email>x@dnsc.edu.ph</email><lastBorrowed>{borrowed}</lastBorrowed>'
            f'<unreturnedBooks>{books}</unreturnedBooks><unpaidFines>{fines}</unpaidFines></borrower>')


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.conn = db.get_conn(os.path.join(self.tmp.name, "t.db"))
        db.init_db(os.path.join(self.tmp.name, "t.db"))
        if os.path.exists(STUDENTS):
            with open(STUDENTS, encoding="utf-8") as f:
                students = json.load(f)["students"]
            for s in students:
                db.upsert_student(self.conn, s)
            self.conn.commit()

    def tearDown(self):
        self.conn.close()
        gc.collect()
        self.tmp.cleanup()

    def write_xml(self, body, name="lib.xml", raw_text=None, **sign_kw):
        path = os.path.join(self.tmp.name, name)
        text = raw_text if raw_text is not None else (
            '<?xml version="1.0" encoding="UTF-8"?>\n<borrowers exported="2026-11-20">\n' + body + "\n</borrowers>\n")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        sign_kw.setdefault("source", "library")
        sign_kw.setdefault("count", body.count("<borrower ") if raw_text is None else 1)
        sign(path, **sign_kw)
        return path

    def count(self, table):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # constant table names

    def reasons(self):
        return [(r["position"], json.loads(r["reasons"])) for r in self.conn.execute("SELECT * FROM reject_log ORDER BY id")]


@unittest.skipUnless(HAVE_FILES, "starter files not found")
class RealFileTests(Base):
    def test_starter_file_25_accepted_4_rejected(self):
        r = lib.import_file(LIB_FILE, self.conn, DEMO)
        self.assertEqual((r["status"], r["records"], r["accepted"], r["rejected"]), ("IMPORTED", 29, 25, 4))
        self.assertEqual(self.count("clearance"), 25)

    def test_rejects_match_the_mapping_spec(self):
        lib.import_file(LIB_FILE, self.conn, DEMO)
        self.assertEqual(self.reasons(), [
            ("LIB-0026", ["BAD_NAME_FORMAT", "NOT_IN_REGISTRAR"]),
            ("LIB-0027", ["BAD_STUDENT_NO"]),
            ("LIB-0028", ["NOT_IN_REGISTRAR", "UNKNOWN_PROGRAM", "BAD_DATE"]),
            ("LIB-0029", ["DUPLICATE", "NEGATIVE_FINE"]),
        ])

    def test_book_and_fine_becomes_hold(self):
        lib.import_file(LIB_FILE, self.conn, DEMO)
        row = db.get_clearance(self.conn, "2025-81367")[0]     # Ana Morales (LOA) has a book and a fine
        self.assertEqual((row["office"], row["status"], row["reason"]),
                         ("LIBRARY", "HOLD", "1 unreturned book(s); unpaid fines PHP 40.50"))

    def test_fine_only_becomes_hold(self):
        lib.import_file(LIB_FILE, self.conn, DEMO)
        row = db.get_clearance(self.conn, "2025-38684")[0]     # Villanueva, Kristine: fine 10.00, no books
        self.assertEqual((row["status"], row["reason"]), ("HOLD", "Unpaid fines PHP 10.00"))

    def test_clean_borrower_is_cleared_and_first_duplicate_kept(self):
        lib.import_file(LIB_FILE, self.conn, DEMO)
        row = db.get_clearance(self.conn, "2023-59928")[0]     # LIB-0001 kept; LIB-0029 (-5.00) rejected
        self.assertEqual((row["status"], row["reason"]), ("CLEARED", "No library obligations"))

    def test_students_without_library_record_get_no_row(self):
        lib.import_file(LIB_FILE, self.conn, DEMO)
        self.assertEqual(self.count("students") - self.count("clearance"), 15)

    def test_replay_is_rejected(self):
        first = lib.import_file(LIB_FILE, self.conn, DEMO)
        second = lib.import_file(LIB_FILE, self.conn, DEMO)
        self.assertEqual(first["status"], "IMPORTED")
        self.assertEqual((second["status"], second["code"]), ("REJECTED", "REPLAYED_FILE"))
        self.assertEqual(self.count("clearance"), 25)

    def test_altered_copy_is_rejected_and_does_not_block_the_real_file(self):
        copy = os.path.join(self.tmp.name, "library_export_2026-11-20.xml")
        shutil.copy(LIB_FILE, copy)
        shutil.copy(LIB_FILE + ".manifest.json", copy + ".manifest.json")
        with open(copy, "ab") as f:
            f.write(b"<!-- changed -->")
        r = lib.import_file(copy, self.conn, DEMO)
        self.assertEqual((r["status"], r["code"]), ("REJECTED", "HASH_MISMATCH"))
        self.assertEqual(self.count("clearance"), 0)
        self.assertEqual(lib.import_file(LIB_FILE, self.conn, DEMO)["status"], "IMPORTED")

    @unittest.skipUnless(os.path.exists(ACC_FILE), "accounting file not found")
    def test_accounting_file_is_refused_by_the_library_importer(self):
        r = lib.import_file(ACC_FILE, self.conn, DEMO)
        self.assertEqual((r["status"], r["code"]), ("REJECTED", "WRONG_SOURCE"))

    @unittest.skipUnless(os.path.exists(ACC_FILE), "accounting file not found")
    def test_both_importers_fill_their_own_office(self):
        lib.import_file(LIB_FILE, self.conn, DEMO)
        acc.import_file(ACC_FILE, self.conn, DEMO)
        offices = [r["office"] for r in db.get_clearance(self.conn, "2023-59928")]
        self.assertEqual(offices, ["LIBRARY", "ACCOUNTING"])

    def test_manual_library_decision_survives_import(self):
        db.upsert_clearance(self.conn, "2025-81367", "LIBRARY", "CLEARED", "Book returned", "MANUAL", "librarian1")
        self.conn.commit()
        lib.import_file(LIB_FILE, self.conn, DEMO)
        row = db.get_clearance(self.conn, "2025-81367")[0]
        self.assertEqual((row["status"], row["source"]), ("CLEARED", "MANUAL"))


@unittest.skipUnless(os.path.exists(STUDENTS), "registrar_students.json not found")
class RowRuleTests(Base):
    def run_one(self, **fields):
        self.n = getattr(self, "n", 0) + 1           # a fresh nonce per file, so none counts as a replay
        path = self.write_xml(borrower(**fields), name=f"lib{self.n}.xml", nonce=f"nonce-{self.n}")
        return lib.import_file(path, self.conn, DEMO)

    def test_valid_borrower(self):
        r = self.run_one()
        self.assertEqual(r["accepted"], 1)

    def test_program_mismatch(self):
        self.run_one(program="BSIT")                          # registrar says AGRI
        self.assertEqual(self.reasons(), [("LIB-0001", ["PROGRAM_MISMATCH"])])

    def test_bad_numbers(self):
        self.run_one(books="two", fines="1,000")
        self.assertEqual(self.reasons(), [("LIB-0001", ["BAD_NUMBER"])])

    def test_negative_books_is_bad_number(self):
        self.run_one(books="-1")
        self.assertEqual(self.reasons(), [("LIB-0001", ["BAD_NUMBER"])])

    def test_impossible_and_misformatted_dates(self):
        self.run_one(borrowed="31/09/2026")
        self.run_one(borrowed="2026-10-27")
        self.run_one(borrowed="02/30/2026")
        self.assertEqual([r[1] for r in self.reasons()], [["BAD_DATE"]] * 3)

    def test_missing_card_uses_position_number(self):
        path = self.write_xml(borrower().replace(' card="LIB-0001"', ""), count=1)
        lib.import_file(path, self.conn, DEMO)
        self.assertEqual(self.reasons(), [("borrower #1", ["MISSING_CARD"])])

    def test_sql_text_in_student_no_is_just_rejected(self):
        self.run_one(sid="' OR 1=1 --")
        self.assertEqual(self.reasons(), [("LIB-0001", ["BAD_STUDENT_NO"])])
        self.assertEqual(self.count("students"), 40)

    def test_missing_element_is_rejected_not_crashed(self):
        body = "<borrower card='LIB-0001'><studentNo>2023-59928</studentNo></borrower>"
        r = lib.import_file(self.write_xml(body, count=1), self.conn, DEMO)
        self.assertEqual((r["accepted"], r["rejected"]), (0, 1))

    def test_name_rule(self):
        ok = ["MORALES, Rhea B.", "DELA CRUZ, Ramil M.", "TORRES, John Lloyd M.", "O'BRIEN, Sean P."]
        bad = ["PASCUAL Ramil", "Morales, Rhea B.", "MORALES, Rhea", "MORALES, Rhea B", "", "MORALES,Rhea B."]
        for n in ok:
            self.assertTrue(lib.NAME_RE.match(n), n)
        for n in bad:
            self.assertFalse(lib.NAME_RE.match(n), n)

    def test_status_text(self):
        from decimal import Decimal as D
        self.assertEqual(lib.library_status(0, D("0.00")), ("CLEARED", "No library obligations"))
        self.assertEqual(lib.library_status(2, D("0")), ("HOLD", "2 unreturned book(s)"))
        self.assertEqual(lib.library_status(0, D("25")), ("HOLD", "Unpaid fines PHP 25.00"))


@unittest.skipUnless(os.path.exists(STUDENTS), "registrar_students.json not found")
class FileLevelTests(Base):
    def refused(self, path, code):
        r = lib.import_file(path, self.conn, DEMO)
        self.assertEqual((r["status"], r["code"]), ("REJECTED", code))
        self.assertEqual(self.count("clearance"), 0)

    def test_xxe_attempt_is_refused(self):
        text = ('<?xml version="1.0"?><!DOCTYPE b [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
                '<borrowers>' + borrower(name="&x;") + '</borrowers>')
        self.refused(self.write_xml("", raw_text=text), "BAD_FORMAT")

    def test_entity_expansion_bomb_is_refused(self):
        text = ('<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
                '<borrowers><borrower card="X"><name>&b;</name></borrower></borrowers>')
        self.refused(self.write_xml("", raw_text=text), "BAD_FORMAT")

    def test_lowercase_doctype_is_refused_too(self):
        text = '<?xml version="1.0"?><!doctype x><borrowers></borrowers>'
        self.refused(self.write_xml("", raw_text=text), "BAD_FORMAT")

    def test_malformed_xml(self):
        self.refused(self.write_xml("", raw_text="<borrowers><borrower>"), "BAD_FORMAT")

    def test_wrong_root_element(self):
        self.refused(self.write_xml("", raw_text="<students></students>"), "BAD_FORMAT")

    def test_count_mismatch(self):
        self.refused(self.write_xml(borrower(), count=7), "COUNT_MISMATCH")

    def test_missing_manifest(self):
        path = self.write_xml(borrower())
        os.remove(path + ".manifest.json")
        self.refused(path, "NO_MANIFEST")

    def test_wrong_key(self):
        path = self.write_xml(borrower(), key="not-the-key")
        self.refused(path, "BAD_SIGNATURE")


if __name__ == "__main__":
    unittest.main()
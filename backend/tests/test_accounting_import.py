"""Tests for security.verify_manifest (R14) and importers/accounting_csv.py (R9).
Run from the project root:  python -m unittest discover -s backend/tests -v"""
import csv
import gc
import hashlib
import hmac
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "importers"))
import db  # noqa: E402
import security  # noqa: E402
from importers import accounting_csv as acc  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
DEMO = "it312-starter-demo-key-change-me"
GOOD_FILE = os.path.join(ROOT, "drop_folder", "accounting_balances_2026-11-20.csv")
TAMPERED = os.path.join(ROOT, "tamper_tests", "accounting_balances_2026-11-20.csv")
LIB_FILE = os.path.join(ROOT, "drop_folder", "library_export_2026-11-20.xml")
STUDENTS = os.path.join(ROOT, "mock_registrar", "registrar_students.json")
HAVE_FILES = all(os.path.exists(p) for p in (GOOD_FILE, TAMPERED, STUDENTS))


def sign(path, source="accounting", key=DEMO, nonce="n-1", count=None, tamper=None):
    """Write <path>.manifest.json the same way the starter kit does."""
    with open(path, "rb") as f:
        raw = f.read()
    if count is None:
        count = max(0, raw.count(b"\n") - 1)
    m = {"file": os.path.basename(path), "source": source, "sha256": hashlib.sha256(raw).hexdigest(),
         "record_count": count, "created_at": "2026-11-20T22:00:00+08:00", "nonce": nonce}
    body = json.dumps(m, sort_keys=True, separators=(",", ":")).encode()
    m["signature"] = hmac.new(key.encode(), body, hashlib.sha256).hexdigest()
    if tamper:
        m[tamper[0]] = tamper[1]
    with open(path + ".manifest.json", "w", encoding="utf-8") as f:
        json.dump(m, f)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_path = os.path.join(self.tmp.name, "t.db")
        db.init_db(self.db_path)
        self.conn = db.get_conn(self.db_path)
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

    def write_csv(self, rows, header=None, name="acc.csv", **sign_kw):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header or acc.HEADER)
            w.writerows(rows)
        sign(path, **sign_kw)
        return path

    def rows_in(self, table="clearance"):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # table names are constants here


@unittest.skipUnless(HAVE_FILES, "starter files not found")
class ManifestTests(Base):
    def test_good_file_passes(self):
        m, raw = security.verify_manifest(GOOD_FILE, "accounting", self.conn, DEMO)
        self.assertEqual(m["record_count"], 42)
        self.assertTrue(raw)

    def test_tampered_file_is_rejected(self):
        with self.assertRaises(security.ManifestError) as cm:
            security.verify_manifest(TAMPERED, "accounting", self.conn, DEMO)
        self.assertEqual(cm.exception.code, "HASH_MISMATCH")

    def test_wrong_key_is_bad_signature(self):
        with self.assertRaises(security.ManifestError) as cm:
            security.verify_manifest(GOOD_FILE, "accounting", self.conn, "some-other-key")
        self.assertEqual(cm.exception.code, "BAD_SIGNATURE")

    def test_missing_key_is_refused(self):
        with self.assertRaises(security.ManifestError) as cm:
            security.verify_manifest(GOOD_FILE, "accounting", self.conn, "")
        self.assertEqual(cm.exception.code, "NO_KEY")

    def test_library_manifest_on_wrong_importer(self):
        if not os.path.exists(LIB_FILE):
            self.skipTest("library file not found")
        with self.assertRaises(security.ManifestError) as cm:
            security.verify_manifest(LIB_FILE, "accounting", self.conn, DEMO)
        self.assertEqual(cm.exception.code, "WRONG_SOURCE")


class ManifestEdgeCaseTests(Base):
    def test_missing_manifest(self):
        path = self.write_csv([])
        os.remove(path + ".manifest.json")
        with self.assertRaises(security.ManifestError) as cm:
            security.verify_manifest(path, "accounting", self.conn, DEMO)
        self.assertEqual(cm.exception.code, "NO_MANIFEST")

    def test_manifest_not_json(self):
        path = self.write_csv([])
        with open(path + ".manifest.json", "w") as f:
            f.write("{not json")
        with self.assertRaises(security.ManifestError) as cm:
            security.verify_manifest(path, "accounting", self.conn, DEMO)
        self.assertEqual(cm.exception.code, "NO_MANIFEST")

    def test_edited_manifest_breaks_signature(self):
        path = self.write_csv([], tamper=("record_count", 999))
        with self.assertRaises(security.ManifestError) as cm:
            security.verify_manifest(path, "accounting", self.conn, DEMO)
        self.assertEqual(cm.exception.code, "BAD_SIGNATURE")

    def test_manifest_missing_a_field(self):
        path = self.write_csv([])
        with open(path + ".manifest.json") as f:
            m = json.load(f)
        del m["nonce"]
        with open(path + ".manifest.json", "w") as f:
            json.dump(m, f)
        with self.assertRaises(security.ManifestError) as cm:
            security.verify_manifest(path, "accounting", self.conn, DEMO)
        self.assertEqual(cm.exception.code, "NO_MANIFEST")

    def test_file_changed_after_signing(self):
        path = self.write_csv([["2023-59928", "Morales, Rhea", "1S 2026-2027", "100.00", "100.00", "0.00", ""]])
        with open(path, "a") as f:
            f.write("2023-25851,x,1S,1.00,1.00,0.00,\n")
        r = acc.import_file(path, self.conn, DEMO)
        self.assertEqual((r["status"], r["code"]), ("REJECTED", "HASH_MISMATCH"))


@unittest.skipUnless(HAVE_FILES, "starter files not found")
class RealFileImportTests(Base):
    def test_starter_file_40_accepted_2_rejected(self):
        r = acc.import_file(GOOD_FILE, self.conn, DEMO)
        self.assertEqual((r["status"], r["records"], r["accepted"], r["rejected"]), ("IMPORTED", 42, 40, 2))
        self.assertEqual(self.rows_in("clearance"), 40)

    def test_rejects_match_the_mapping_spec(self):
        acc.import_file(GOOD_FILE, self.conn, DEMO)
        got = {r["position"]: (r["student_id"], json.loads(r["reasons"]))
               for r in self.conn.execute("SELECT * FROM reject_log")}
        self.assertEqual(got, {
            "line 42": ("2023-55555", ["NOT_IN_REGISTRAR"]),
            "line 43": ("2024-45481", ["BAD_AMOUNT", "BAD_DATE", "DUPLICATE"]),
        })

    def test_amount_with_thousands_separator_becomes_hold(self):
        acc.import_file(GOOD_FILE, self.conn, DEMO)
        row = db.get_clearance(self.conn, "2025-93355")[0]     # Flores, Nicole: 10,450.50, empty date
        self.assertEqual((row["office"], row["status"], row["reason"]),
                         ("ACCOUNTING", "HOLD", "Unpaid balance PHP 10,450.50 (1S 2026-2027)"))

    def test_zero_balance_is_cleared(self):
        acc.import_file(GOOD_FILE, self.conn, DEMO)
        row = db.get_clearance(self.conn, "2026-29417")[0]
        self.assertEqual((row["status"], row["reason"]), ("CLEARED", "No balance"))

    def test_hold_count_matches_the_csv(self):
        acc.import_file(GOOD_FILE, self.conn, DEMO)
        expected = set()
        with open(GOOD_FILE, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                b = acc.parse_amount(r["Balance"])
                if r["StudentNo"] != "2023-55555" and b is not None and b > 0 and r["Name"] != "dup row":
                    expected.add(r["StudentNo"])
        held = {r["student_id"] for r in self.conn.execute("SELECT student_id FROM clearance WHERE status='HOLD'")}
        self.assertEqual(held, expected)

    def test_unknown_student_gets_no_clearance_row(self):
        acc.import_file(GOOD_FILE, self.conn, DEMO)
        self.assertEqual(db.get_clearance(self.conn, "2023-55555"), [])

    def test_first_duplicate_row_is_kept(self):
        acc.import_file(GOOD_FILE, self.conn, DEMO)
        row = db.get_clearance(self.conn, "2024-45481")[0]      # the real row, not the corrupted "dup row"
        self.assertEqual(row["status"], "CLEARED")

    def test_replay_is_rejected(self):
        first = acc.import_file(GOOD_FILE, self.conn, DEMO)
        second = acc.import_file(GOOD_FILE, self.conn, DEMO)
        self.assertEqual(first["status"], "IMPORTED")
        self.assertEqual((second["status"], second["code"]), ("REJECTED", "REPLAYED_FILE"))
        self.assertEqual(self.rows_in("clearance"), 40)

    def test_tampered_file_imports_nothing(self):
        r = acc.import_file(TAMPERED, self.conn, DEMO)
        self.assertEqual((r["status"], r["code"]), ("REJECTED", "HASH_MISMATCH"))
        self.assertEqual(self.rows_in("clearance"), 0)
        self.assertEqual(self.rows_in("reject_log"), 0)

    def test_tampered_file_does_not_block_the_real_one(self):
        acc.import_file(TAMPERED, self.conn, DEMO)               # same manifest/nonce as the real file
        r = acc.import_file(GOOD_FILE, self.conn, DEMO)
        self.assertEqual(r["status"], "IMPORTED")

    def test_manual_accounting_decision_survives_import(self):
        db.upsert_clearance(self.conn, "2025-93355", "ACCOUNTING", "CLEARED", "Paid, receipt 55", "MANUAL", "cashier1")
        self.conn.commit()
        acc.import_file(GOOD_FILE, self.conn, DEMO)
        row = db.get_clearance(self.conn, "2025-93355")[0]
        self.assertEqual((row["status"], row["source"]), ("CLEARED", "MANUAL"))

    def test_import_is_logged(self):
        acc.import_file(GOOD_FILE, self.conn, DEMO)
        log = self.conn.execute("SELECT * FROM import_log").fetchone()
        self.assertEqual((log["source"], log["accepted"], log["rejected"], log["result"]), ("accounting", 40, 2, "IMPORTED"))


@unittest.skipUnless(os.path.exists(STUDENTS), "registrar_students.json not found")
class RowRuleTests(Base):
    OK = ["2023-59928", "Morales, Rhea", "1S 2026-2027", "1,000.00", "400.00", "600.00", "2026-10-01"]

    def run_rows(self, *rows, **kw):
        return acc.import_file(self.write_csv(list(rows), **kw), self.conn, DEMO)

    def reasons(self):
        return [json.loads(r["reasons"]) for r in self.conn.execute("SELECT reasons FROM reject_log ORDER BY id")]

    def test_valid_row_with_commas_and_balance(self):
        r = self.run_rows(self.OK)
        self.assertEqual(r["accepted"], 1)
        self.assertEqual(db.get_clearance(self.conn, "2023-59928")[0]["reason"], "Unpaid balance PHP 600.00 (1S 2026-2027)")

    def test_negative_amount(self):
        self.run_rows(self.OK[:3] + ["-100.00", "0.00", "-100.00", ""])
        self.assertEqual(self.reasons(), [["NEGATIVE_AMOUNT"]])

    def test_balance_mismatch(self):
        self.run_rows(self.OK[:5] + ["999.00", ""])
        self.assertEqual(self.reasons(), [["BALANCE_MISMATCH"]])

    def test_bad_student_numbers(self):
        self.run_rows(["2026-1234"] + self.OK[1:])
        self.assertEqual(self.reasons(), [["BAD_STUDENT_NO"]])

    def test_sql_text_in_student_no_is_just_rejected(self):
        self.run_rows(["' OR 1=1 --"] + self.OK[1:])
        self.assertEqual(self.reasons(), [["BAD_STUDENT_NO"]])
        self.assertEqual(self.rows_in("students"), 40)

    def test_missing_and_weird_term(self):
        self.run_rows(self.OK[:2] + [""] + self.OK[3:], name="a.csv", nonce="a")
        self.run_rows(self.OK[:2] + ["<script>"] + self.OK[3:], name="b.csv", nonce="b")
        self.assertEqual(self.reasons(), [["MISSING_TERM"], ["BAD_TERM"]])

    def test_bad_date_but_empty_date_ok(self):
        r = self.run_rows(self.OK[:6] + ["2026-13-01"], ["2023-25851", "Morales, Paolo", "1S 2026-2027", "0.00", "0.00", "0.00", ""])
        self.assertEqual((r["accepted"], r["rejected"]), (1, 1))
        self.assertEqual(self.reasons(), [["BAD_DATE"]])

    def test_wrong_number_of_columns(self):
        r = self.run_rows(["2023-59928", "only", "three"])
        self.assertEqual(r["rejected"], 1)
        self.assertEqual(self.reasons(), [["MALFORMED_ROW"]])

    def test_bad_header_refuses_the_whole_file(self):
        r = self.run_rows(self.OK, header=["Student", "Name", "Term", "A", "P", "B", "D"])
        self.assertEqual((r["status"], r["code"]), ("REJECTED", "BAD_FORMAT"))
        self.assertEqual(self.rows_in("clearance"), 0)

    def test_count_mismatch_refuses_the_whole_file(self):
        r = self.run_rows(self.OK, count=5)
        self.assertEqual((r["status"], r["code"]), ("REJECTED", "COUNT_MISMATCH"))
        self.assertEqual(self.rows_in("clearance"), 0)

    def test_parse_amount(self):
        P = acc.parse_amount
        self.assertEqual(str(P("10,450.50")), "10450.50")
        self.assertEqual(str(P("0.00")), "0.00")
        for bad in ("abc", "", "1,2", "1,000,00", "12.345", "1e5", None):
            self.assertIsNone(P(bad), bad)


if __name__ == "__main__":
    unittest.main()
"""Tests for registrar_client.py (R5). Run from the project root:
    python -m unittest discover -s backend/tests -v
Uses a tiny fake server for error cases and the real mock Registrar for the happy path."""
import gc
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import db  # noqa: E402
import registrar_client as rc  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class FakeServer:
    """Replies with scripted (status, body, headers, delay) tuples; the last one repeats."""
    def __init__(self, script):
        outer = self
        self.script, self.hits = list(script), 0

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                i = min(outer.hits, len(outer.script) - 1)
                outer.hits += 1
                status, body, headers, delay = outer.script[i]
                time.sleep(delay)
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                try:
                    self.send_response(status)
                    for k, v in headers.items():
                        self.send_header(k, v)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/api/v1"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def ok(body):
    return (200, body, {}, 0)


class ErrorHandlingTests(unittest.TestCase):
    def setUp(self):
        self.sleeps = []
        self.servers = []

    def tearDown(self):
        for s in self.servers:
            s.close()

    def client(self, script, **kw):
        srv = FakeServer(script)
        self.servers.append(srv)
        return srv, rc.RegistrarClient(srv.url, "k", sleep=self.sleeps.append, **kw)

    def test_missing_api_key_is_refused_early(self):
        with self.assertRaises(rc.RegistrarAuthError):
            rc.RegistrarClient("http://x", "")

    def test_401_not_retried(self):
        srv, c = self.client([(401, {"error": "bad key"}, {}, 0)])
        with self.assertRaises(rc.RegistrarAuthError):
            c.fetch_all_students()
        self.assertEqual(srv.hits, 1)

    def test_404_raises_not_found(self):
        srv, c = self.client([(404, {"error": "student not found"}, {}, 0)])
        with self.assertRaises(rc.RegistrarNotFound):
            c.fetch_student("9999-99999")
        self.assertEqual(srv.hits, 1)

    def test_400_raises_bad_request(self):
        srv, c = self.client([(400, {"error": "size"}, {}, 0)])
        with self.assertRaises(rc.RegistrarBadRequest):
            c.fetch_all_students()
        self.assertEqual(srv.hits, 1)

    def test_503_then_success_honours_retry_after(self):
        page = {"page": 1, "size": 20, "total": 1, "has_next": False, "data": [{"student_id": "2023-59928"}]}
        srv, c = self.client([(503, {"error": "busy"}, {"Retry-After": "2"}, 0), ok(page)])
        self.assertEqual(len(c.fetch_all_students()), 1)
        self.assertEqual(srv.hits, 2)
        self.assertEqual(self.sleeps, [2.0])

    def test_503_forever_gives_up(self):
        srv, c = self.client([(503, {"error": "busy"}, {"Retry-After": "1"}, 0)], max_attempts=3)
        with self.assertRaises(rc.RegistrarUnavailable):
            c.fetch_all_students()
        self.assertEqual(srv.hits, 3)
        self.assertEqual(len(self.sleeps), 2)

    def test_500_is_retried(self):
        srv, c = self.client([(500, {"error": "boom"}, {}, 0)], max_attempts=2)
        with self.assertRaises(rc.RegistrarUnavailable):
            c.fetch_all_students()
        self.assertEqual(srv.hits, 2)

    def test_retry_after_is_capped(self):
        srv, c = self.client([(503, {}, {"Retry-After": "9999"}, 0)], max_attempts=2)
        with self.assertRaises(rc.RegistrarUnavailable):
            c.fetch_all_students()
        self.assertEqual(self.sleeps, [rc.MAX_RETRY_WAIT])

    def test_bad_json_not_retried(self):
        srv, c = self.client([(200, b"<html>not json</html>", {}, 0)])
        with self.assertRaises(rc.RegistrarBadResponse):
            c.fetch_all_students()
        self.assertEqual(srv.hits, 1)

    def test_wrong_shape_is_bad_response(self):
        srv, c = self.client([ok({"data": "oops", "has_next": False})])
        with self.assertRaises(rc.RegistrarBadResponse):
            c.fetch_all_students()

    def test_timeout_is_unavailable(self):
        srv, c = self.client([(200, {"data": [], "has_next": False}, {}, 1.0)], timeout=0.2, max_attempts=2)
        with self.assertRaises(rc.RegistrarUnavailable):
            c.fetch_all_students()
        self.assertEqual(srv.hits, 2)

    def test_connection_refused_is_unavailable(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        c = rc.RegistrarClient(f"http://127.0.0.1:{port}/api/v1", "k", sleep=self.sleeps.append, max_attempts=2)
        with self.assertRaises(rc.RegistrarUnavailable):
            c.fetch_all_students()

    def test_bad_student_id_not_sent(self):
        srv, c = self.client([ok({})])
        with self.assertRaises(rc.RegistrarBadRequest):
            c.fetch_student("../../etc/passwd")
        self.assertEqual(srv.hits, 0)

    def test_multiple_pages_are_joined(self):
        p1 = {"page": 1, "has_next": True, "data": [{"student_id": "2023-00001"}]}
        p2 = {"page": 2, "has_next": False, "data": [{"student_id": "2023-00002"}]}
        srv, c = self.client([ok(p1), ok(p2)])
        self.assertEqual([s["student_id"] for s in c.fetch_all_students()], ["2023-00001", "2023-00002"])


GOOD = {"student_id": "2023-59928", "last_name": "Morales", "first_name": "Rhea", "middle_initial": "B",
        "program_code": "AGRI", "program_name": "BS Agriculture", "year_level": 4,
        "email": "rhea.morales@dnsc.edu.ph", "status": "ENROLLED"}


class ValidationTests(unittest.TestCase):
    def test_good_record(self):
        self.assertEqual(rc.validate_student(GOOD), [])

    def test_each_bad_field(self):
        self.assertEqual(rc.validate_student(dict(GOOD, student_id="2026-1234")), ["BAD_STUDENT_ID"])
        self.assertEqual(rc.validate_student(dict(GOOD, program_code="BSHM")), ["UNKNOWN_PROGRAM"])
        self.assertEqual(rc.validate_student(dict(GOOD, year_level=9)), ["BAD_YEAR_LEVEL"])
        self.assertEqual(rc.validate_student(dict(GOOD, email="nope")), ["BAD_EMAIL"])
        self.assertIn("MISSING_NAME", rc.validate_student(dict(GOOD, last_name="")))
        self.assertIn("MISSING_FIELD", rc.validate_student({"student_id": "2023-59928"}))
        self.assertEqual(rc.validate_student("junk"), ["MISSING_FIELD"])

    def test_office_status_rule(self):
        self.assertEqual(rc.registrar_office_status("ENROLLED")[0], "CLEARED")
        self.assertEqual(rc.registrar_office_status("LOA"), ("HOLD", rc.LOA_REASON))
        self.assertEqual(rc.registrar_office_status("DROPPED")[0], "HOLD")


class SyncWithFakeServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = os.path.join(self.tmp.name, "test.db")
        db.init_db(self.path)
        self.conn = db.get_conn(self.path)
        self.srv = None

    def tearDown(self):
        self.conn.close()
        gc.collect()
        self.tmp.cleanup()
        if self.srv:
            self.srv.close()

    def client_for(self, records):
        self.srv = FakeServer([ok({"page": 1, "has_next": False, "data": records})])
        return rc.RegistrarClient(self.srv.url, "k", sleep=lambda s: None)

    def test_invalid_and_duplicate_records_go_to_reject_log(self):
        bad = dict(GOOD, student_id="2026-1234")
        recs = [GOOD, bad, GOOD]
        summary = rc.sync_students(self.conn, self.client_for(recs))
        self.assertEqual((summary["saved"], summary["rejected"]), (1, 2))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM reject_log").fetchone()[0], 2)

    def test_failed_sync_changes_nothing(self):
        self.srv = FakeServer([(503, {}, {}, 0)])
        client = rc.RegistrarClient(self.srv.url, "k", max_attempts=2, sleep=lambda s: None)
        with self.assertRaises(rc.RegistrarUnavailable):
            rc.sync_students(self.conn, client)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM students").fetchone()[0], 0)

    def test_manual_registrar_decision_survives_resync(self):
        rc.sync_students(self.conn, self.client_for([GOOD]))
        db.upsert_clearance(self.conn, "2023-59928", "REGISTRAR", "HOLD", "Missing document", "MANUAL", "registrar1")
        summary = rc.sync_students(self.conn, self.client_for([GOOD]))
        self.assertEqual(summary["kept_manual"], 1)
        row = db.get_clearance(self.conn, "2023-59928")[0]
        self.assertEqual((row["status"], row["source"]), ("HOLD", "MANUAL"))


@unittest.skipUnless(os.path.exists(os.path.join(ROOT, "mock_registrar", "registrar_mock_api.py")),
                     "mock_registrar folder not found")
class RealMockRegistrarTests(unittest.TestCase):
    """Runs the real starter-kit mock server (it returns 503 on every 10th request)."""
    @classmethod
    def setUpClass(cls):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        cls.port = s.getsockname()[1]
        s.close()
        env = dict(os.environ, REGISTRAR_API_KEY="test-key", PORT=str(cls.port))
        cls.proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "mock_registrar", "registrar_mock_api.py")],
                                    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{cls.port}/api/v1/health", timeout=1)
                break
            except Exception:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait()

    def client(self, key="test-key"):
        return rc.RegistrarClient(f"http://127.0.0.1:{self.port}/api/v1", key, sleep=lambda s: None)

    def test_all_40_students_despite_503s(self):
        for _ in range(3):  # three full walks guarantee we cross several 10th requests
            students = self.client().fetch_all_students()
            self.assertEqual(len(students), 40)
            self.assertEqual(len({s["student_id"] for s in students}), 40)

    def test_wrong_key_gives_auth_error(self):
        # the 10th-request 503 can come first, so allow a few tries
        with self.assertRaises(rc.RegistrarAuthError):
            self.client("wrong").fetch_all_students()

    def test_unknown_student_404(self):
        with self.assertRaises(rc.RegistrarNotFound):
            self.client().fetch_student("9999-99999")

    def test_sync_saves_40_students_and_loa_hold(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        path = os.path.join(tmp.name, "test.db")
        conn = None
        try:
            db.init_db(path)
            conn = db.get_conn(path)
            summary = rc.sync_students(conn, self.client())
            self.assertEqual((summary["received"], summary["saved"], summary["rejected"]), (40, 40, 0))
            loa = db.get_clearance(conn, "2025-81367")[0]
            self.assertEqual((loa["office"], loa["status"], loa["reason"]), ("REGISTRAR", "HOLD", rc.LOA_REASON))
            held = conn.execute("SELECT COUNT(*) FROM clearance WHERE status='HOLD'").fetchone()[0]
            self.assertEqual(held, 1)
            again = rc.sync_students(conn, self.client())   # running twice must not duplicate
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM students").fetchone()[0], 40)
            self.assertEqual(again["saved"], 40)
        finally:
            if conn:
                conn.close()
            gc.collect()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
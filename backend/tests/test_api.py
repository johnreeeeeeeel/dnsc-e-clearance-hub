"""API tests for the first 4 endpoints (R7, R12, R17): status codes, roles, validation, tokens.
Run from the project root:  python -m unittest discover -s backend/tests -v"""
import gc
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import db  # noqa: E402
import registrar_client as rc  # noqa: E402
import security  # noqa: E402
from app import API, create_app  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
STUDENTS = os.path.join(ROOT, "mock_registrar", "registrar_students.json")
SECRET = "api-test-secret-0123456789"
PW = "demo-password-1"
LOA, CLEAN = "2025-81367", "2023-25851"
ORIGIN = "http://127.0.0.1:5500"


@unittest.skipUnless(os.path.exists(STUDENTS), "registrar_students.json not found")
class ApiTests(unittest.TestCase):
    def setUp(self):
        self._iters, security.ITERATIONS = security.ITERATIONS, 1000     # fast hashing in tests
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        path = os.path.join(self.tmp.name, "t.db")
        db.init_db(path)
        conn = db.get_conn(path)
        try:
            with open(STUDENTS, encoding="utf-8") as f:
                for s in json.load(f)["students"]:
                    db.upsert_student(conn, s)
                    st, reason = rc.registrar_office_status(s["status"])
                    db.upsert_clearance(conn, s["student_id"], "REGISTRAR", st, reason, "IMPORT", "system")
            db.upsert_clearance(conn, LOA, "LIBRARY", "HOLD", "1 unreturned book(s)", "IMPORT", "system", "lib.xml")
            for username, role, office in [(LOA, "student", None), (CLEAN, "student", None),
                                           ("librarian1", "staff", "LIBRARY"), ("admin1", "admin", None)]:
                h, salt = security.hash_password(PW)
                db.create_user(conn, username, h, salt, role, office)
            conn.commit()
        finally:
            conn.close()
        self.path = path
        self.app = create_app(path, SECRET, [ORIGIN])
        self.c = self.app.test_client()

    def tearDown(self):
        security.ITERATIONS = self._iters
        gc.collect()
        self.tmp.cleanup()

    # helpers
    def login(self, username, password=PW):
        return self.c.post(API + "/auth/login", json={"username": username, "password": password})

    def auth(self, username):
        token = self.login(username).get_json()["token"]
        return {"Authorization": "Bearer " + token}

    # ---------------------------------------------------------------- health
    def test_health_is_public(self):
        r = self.c.get(API + "/health")
        self.assertEqual((r.status_code, r.get_json()), (200, {"status": "ok"}))

    # ----------------------------------------------------------------- login
    def test_login_student(self):
        r = self.login(LOA)
        j = r.get_json()
        self.assertEqual(r.status_code, 200)
        self.assertEqual((j["role"], j["office"], j["expires_in"]), ("student", None, 1800))
        self.assertTrue(j["token"])
        self.assertNotIn("password", json.dumps(j))

    def test_login_staff_carries_office(self):
        j = self.login("librarian1").get_json()
        self.assertEqual((j["role"], j["office"]), ("staff", "LIBRARY"))

    def test_wrong_password_and_unknown_user_look_identical(self):
        a, b = self.login(LOA, "wrong-password"), self.login("nobody", "wrong-password")
        self.assertEqual((a.status_code, b.status_code), (401, 401))
        self.assertEqual(a.get_json(), b.get_json())
        self.assertEqual(a.get_json()["code"], "BAD_LOGIN")

    def test_login_bad_bodies_are_400(self):
        bodies = [{}, {"username": LOA}, {"password": PW}, {"username": LOA, "password": PW, "role": "admin"},
                  {"username": 5, "password": PW}, {"username": LOA, "password": None},
                  {"username": "", "password": PW}, {"username": LOA, "password": ""},
                  {"username": LOA, "password": "x" * 200}, {"username": "a b", "password": PW}]
        for b in bodies:
            self.assertEqual(self.c.post(API + "/auth/login", json=b).status_code, 400, b)
        for raw in ("not json", "[1,2]", "null", '"text"'):
            r = self.c.post(API + "/auth/login", data=raw, content_type="application/json")
            self.assertEqual(r.status_code, 400, raw)
        self.assertEqual(self.c.post(API + "/auth/login", data="a=b").status_code, 400)

    def test_sql_injection_in_login(self):
        for evil in ("' OR 1=1 --", "admin1' --", "x'; DROP TABLE users; --"):
            self.assertEqual(self.login(evil, "anything1").status_code, 400)
        r = self.login("admin1", "' OR '1'='1")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(self.login("admin1").status_code, 200)         # users table intact

    def test_six_wrong_passwords_then_429(self):
        codes = [self.login(LOA, "wrong-pass").status_code for _ in range(6)]
        self.assertEqual(codes, [401] * 5 + [429])
        r = self.login(LOA)                                              # even the right password is blocked
        self.assertEqual(r.status_code, 429)
        self.assertIn("Retry-After", r.headers)
        self.assertEqual(self.login(CLEAN).status_code, 200)             # other users unaffected

    def test_successful_login_resets_the_counter(self):
        for _ in range(4):
            self.login(LOA, "wrong-pass")
        self.assertEqual(self.login(LOA).status_code, 200)
        for _ in range(4):
            self.assertEqual(self.login(LOA, "wrong-pass").status_code, 401)

    def test_password_is_stored_hashed(self):
        conn = db.get_conn(self.path)
        try:
            row = db.get_user(conn, LOA)
        finally:
            conn.close()
        self.assertNotIn(PW, row["password_hash"])
        self.assertTrue(row["password_hash"].startswith("pbkdf2_sha256$"))
        self.assertTrue(row["salt"])

    def test_damaged_password_record_gives_401_not_500(self):
        conn = db.get_conn(self.path)
        conn.execute("UPDATE users SET password_hash = ? WHERE username = ?", ("junk", LOA))
        conn.commit()
        conn.close()
        self.assertEqual(self.login(LOA).status_code, 401)

    # ------------------------------------------------------- tokens on routes
    def test_no_token_is_401_on_every_protected_route(self):
        for path in ("/me/clearance", f"/students/{LOA}/clearance"):
            r = self.c.get(API + path)
            self.assertEqual((r.status_code, r.get_json()["code"]), (401, "NO_TOKEN"), path)
            self.assertEqual(r.headers.get("WWW-Authenticate"), "Bearer")

    def test_garbage_tokens_are_401(self):
        for h in ("Bearer", "Bearer ", "Bearer abc", "Basic abc", "abc.def", "Bearer a.b.c"):
            r = self.c.get(API + "/me/clearance", headers={"Authorization": h})
            self.assertEqual(r.status_code, 401, h)

    def test_expired_token_is_401(self):
        old = security.create_token(LOA, "student", None, SECRET, now=1000)
        r = self.c.get(API + "/me/clearance", headers={"Authorization": "Bearer " + old})
        self.assertEqual((r.status_code, r.get_json()["code"]), (401, "TOKEN_EXPIRED"))

    def test_token_signed_with_another_secret_is_401(self):
        forged = security.create_token("admin1", "admin", None, "attacker-secret-0123456789")
        r = self.c.get(API + f"/students/{LOA}/clearance", headers={"Authorization": "Bearer " + forged})
        self.assertEqual(r.status_code, 401)

    def test_edited_token_is_401(self):
        t = self.login(LOA).get_json()["token"]
        body, sig = t.split(".")
        forged = security._b64(json.dumps({"sub": "admin1", "role": "admin", "office": None, "iat": 0,
                                           "exp": 99999999999}).encode())
        r = self.c.get(API + f"/students/{LOA}/clearance", headers={"Authorization": f"Bearer {forged}.{sig}"})
        self.assertEqual(r.status_code, 401)

    def test_token_for_a_deleted_user_is_401(self):
        h = self.auth(CLEAN)
        conn = db.get_conn(self.path)
        conn.execute("DELETE FROM users WHERE username = ?", (CLEAN,))
        conn.commit()
        conn.close()
        self.assertEqual(self.c.get(API + "/me/clearance", headers=h).status_code, 401)

    def test_a_token_whose_role_claim_is_edited_does_not_help(self):
        # role is read from the database, not trusted from the token
        t = security.create_token(LOA, "admin", None, SECRET)
        r = self.c.get(API + f"/students/{CLEAN}/clearance", headers={"Authorization": "Bearer " + t})
        self.assertEqual(r.status_code, 403)

    # ---------------------------------------------------------- /me/clearance
    def test_student_sees_own_clearance(self):
        r = self.c.get(API + "/me/clearance", headers=self.auth(LOA))
        j = r.get_json()
        self.assertEqual(r.status_code, 200)
        self.assertEqual((j["student_id"], j["name"], j["program"]), (LOA, "Morales, Ana C.", "EDMATH"))
        self.assertEqual((j["overall"], j["overall_reason"]), ("HOLD", "On hold at: Registrar, Library"))
        self.assertEqual([o["office"] for o in j["offices"]], ["REGISTRAR", "LIBRARY", "ACCOUNTING", "STUDENT_AFFAIRS"])
        self.assertEqual(j["offices"][1]["reason"], "1 unreturned book(s)")

    def test_student_view_hides_staff_details(self):
        j = self.c.get(API + "/me/clearance", headers=self.auth(LOA)).get_json()
        for o in j["offices"]:
            self.assertEqual(set(o), {"office", "label", "status", "reason", "updated_at"})
        self.assertNotIn("registrar_status", j)

    def test_clean_student_is_cleared(self):
        j = self.c.get(API + "/me/clearance", headers=self.auth(CLEAN)).get_json()
        self.assertEqual((j["overall"], j["overall_reason"]), ("CLEARED", "Cleared in all offices"))

    def test_each_student_only_gets_their_own_data(self):
        a = self.c.get(API + "/me/clearance", headers=self.auth(LOA)).get_json()
        b = self.c.get(API + "/me/clearance", headers=self.auth(CLEAN)).get_json()
        self.assertNotEqual(a["student_id"], b["student_id"])

    def test_staff_and_admin_cannot_use_me_clearance(self):
        for u in ("librarian1", "admin1"):
            r = self.c.get(API + "/me/clearance", headers=self.auth(u))
            self.assertEqual((r.status_code, r.get_json()["code"]), (403, "FORBIDDEN"), u)

    def test_query_parameters_are_refused(self):
        r = self.c.get(API + "/me/clearance?student_id=" + CLEAN, headers=self.auth(LOA))
        self.assertEqual(r.status_code, 400)

    # --------------------------------------------- /students/<id>/clearance
    def test_staff_and_admin_can_read_any_student(self):
        for u in ("librarian1", "admin1"):
            r = self.c.get(API + f"/students/{LOA}/clearance", headers=self.auth(u))
            j = r.get_json()
            self.assertEqual(r.status_code, 200, u)
            self.assertEqual((j["student_id"], j["overall"], j["registrar_status"]), (LOA, "HOLD", "LOA"))
            self.assertIn("updated_by", j["offices"][1])               # staff see who/where it came from
            self.assertEqual(j["offices"][1]["source"], "IMPORT")

    def test_student_cannot_read_another_student(self):
        for sid in (LOA, CLEAN):
            r = self.c.get(API + f"/students/{sid}/clearance", headers=self.auth(CLEAN))
            self.assertEqual(r.status_code, 403, sid)

    def test_unknown_student_is_404(self):
        r = self.c.get(API + "/students/9999-99999/clearance", headers=self.auth("admin1"))
        self.assertEqual((r.status_code, r.get_json()["code"]), (404, "NOT_FOUND"))

    def test_bad_student_id_is_400(self):
        for sid in ("2026-1234", "abcd-12345", "2026-123456", "%27%20OR%201%3D1%20--", "2023-25851%27", "20230-2585"):
            r = self.c.get(API + f"/students/{sid}/clearance", headers=self.auth("admin1"))
            self.assertEqual(r.status_code, 400, sid)
        self.assertEqual(self.c.get(API + "/students/..%2F..%2Fetc/clearance", headers=self.auth("admin1")).status_code, 404)

    def test_sql_injection_in_path_leaves_data_intact(self):
        self.c.get(API + "/students/2023-25851%27%3B%20DROP%20TABLE%20students%3B--/clearance", headers=self.auth("admin1"))
        conn = db.get_conn(self.path)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM students").fetchone()[0], 40)
        finally:
            conn.close()

    # ------------------------------------------------------- general behaviour
    def test_errors_are_json_with_error_and_code(self):
        for r in (self.c.get(API + "/nope"), self.c.post(API + "/health"), self.c.get(API + "/auth/login")):
            self.assertIn(r.status_code, (404, 405))
            self.assertEqual(set(r.get_json()), {"error", "code"})

    def test_huge_body_is_413(self):
        r = self.c.post(API + "/auth/login", data="x" * 20000, content_type="application/json")
        self.assertEqual(r.status_code, 413)
        self.assertEqual(r.get_json()["code"], "TOO_LARGE")

    def test_server_errors_do_not_leak_details(self):
        def boom():
            raise RuntimeError("secret database path C:\\hub.db")
        self.app.add_url_rule(API + "/boom", "boom", boom)
        self.app.testing = False
        self.app.logger.disabled = True      # the error is expected; keep the test output clean
        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        r = self.c.get(API + "/boom")
        self.assertEqual(r.status_code, 500)
        self.assertNotIn("secret", r.get_data(as_text=True))

    def test_responses_are_not_cached(self):
        r = self.c.get(API + "/health")
        self.assertEqual((r.headers["Cache-Control"], r.headers["X-Content-Type-Options"]), ("no-store", "nosniff"))

    def test_cors_only_for_the_frontend_origin(self):
        ok = self.c.get(API + "/health", headers={"Origin": ORIGIN})
        self.assertEqual(ok.headers.get("Access-Control-Allow-Origin"), ORIGIN)
        bad = self.c.get(API + "/health", headers={"Origin": "http://evil.example"})
        self.assertNotIn("Access-Control-Allow-Origin", bad.headers)
        pre = self.c.options(API + "/auth/login", headers={"Origin": ORIGIN, "Access-Control-Request-Method": "POST"})
        self.assertIn("Authorization", pre.headers.get("Access-Control-Allow-Headers", ""))

    def test_app_refuses_to_start_without_a_secret(self):
        with self.assertRaises(RuntimeError):
            create_app(self.path, "short", [])


if __name__ == "__main__":
    unittest.main()
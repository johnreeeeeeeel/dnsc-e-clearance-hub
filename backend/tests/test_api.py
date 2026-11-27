"""Tests for the first three Hub API endpoints (Phase 2, item 6)."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)

os.environ["HUB_SECRET_KEY"] = "test-only-secret-key-change-this"

import app as hub_app
import db
import security


class HubApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "hub_test.db")
        db.init_db(self.db_path)
        hub_app.app.config.update(TESTING=True, DATABASE_PATH=self.db_path)
        self.client = hub_app.app.test_client()
        self.conn = db.get_conn(self.db_path)

        student = {
            "student_id": "2023-59928", "last_name": "Morales", "first_name": "Rhea",
            "middle_initial": "B", "program_code": "AGRI", "program_name": "BS Agriculture",
            "year_level": 4, "email": "rhea@example.test", "status": "ENROLLED",
        }
        db.upsert_student(self.conn, student)
        self._add_user("2023-59928", "student-pass", "student")
        self._add_user("staff1", "staff-pass", "staff", "LIBRARY")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def _add_user(self, username, password, role, office=None):
        password_hash, salt = security.hash_password(password)
        self.conn.execute(
            """INSERT INTO users (username, password_hash, salt, role, office, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (username, password_hash, salt, role, office, "2026-11-27T00:00:00+08:00"),
        )

    def _login(self, username="2023-59928", password="student-pass"):
        response = self.client.post("/api/v1/login", json={
            "username": username, "password": password,
        })
        self.assertEqual(response.status_code, 200, response.get_json())
        return response.get_json()["data"]["access_token"]

    def test_login_returns_bearer_access_token(self):
        response = self.client.post("/api/v1/login", json={
            "username": "2023-59928", "password": "student-pass",
        })
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertTrue(body["success"])
        self.assertEqual(body["data"]["token_type"], "Bearer")
        self.assertEqual(body["data"]["user"]["role"], "student")
        self.assertNotIn("password_hash", str(body))

    def test_login_rejects_wrong_password(self):
        response = self.client.post("/api/v1/login", json={
            "username": "2023-59928", "password": "wrong",
        })
        self.assertEqual(response.status_code, 401)

    def test_login_rejects_missing_fields(self):
        response = self.client.post("/api/v1/login", json={"username": "2023-59928"})
        self.assertEqual(response.status_code, 400)

    def test_my_status_requires_login(self):
        response = self.client.get("/api/v1/my-status")
        self.assertEqual(response.status_code, 401)

    def test_my_status_returns_own_clearance(self):
        token = self._login()
        response = self.client.get("/api/v1/my-status", headers={
            "Authorization": f"Bearer {token}",
        })
        self.assertEqual(response.status_code, 200)
        data = response.get_json()["data"]
        self.assertEqual(data["student_id"], "2023-59928")
        self.assertEqual(data["overall"], "CLEARED")
        self.assertEqual(len(data["offices"]), 4)

    def test_student_cannot_view_another_student(self):
        token = self._login()
        response = self.client.get("/api/v1/students/2024-12345/status", headers={
            "Authorization": f"Bearer {token}",
        })
        self.assertEqual(response.status_code, 403)

    def test_staff_can_view_a_student(self):
        token = self._login("staff1", "staff-pass")
        response = self.client.get("/api/v1/students/2023-59928/status", headers={
            "Authorization": f"Bearer {token}",
        })
        self.assertEqual(response.status_code, 200)

    def test_student_status_rejects_bad_id(self):
        token = self._login()
        response = self.client.get("/api/v1/students/not-an-id/status", headers={
            "Authorization": f"Bearer {token}",
        })
        self.assertEqual(response.status_code, 400)

    def test_unknown_student_returns_404_for_staff(self):
        token = self._login("staff1", "staff-pass")
        response = self.client.get("/api/v1/students/9999-99999/status", headers={
            "Authorization": f"Bearer {token}",
        })
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()

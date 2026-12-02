"""Focused tests for the initial authentication module."""

import tempfile
import unittest
from pathlib import Path

from control_center import create_app
from control_center.db import create_admin, get_db


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        root = Path(self.tempdir.name)
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(root / "test.sqlite3"),
                "SECRET_KEY": "test-secret-key-that-is-long-enough-for-tests",
                "SESSION_COOKIE_SECURE": False,
            }
        )
        self.client = self.app.test_client()
        with self.app.app_context():
            create_admin(get_db(), "admin", "correct horse battery staple")
            get_db().commit()

    def tearDown(self):
        self.tempdir.cleanup()

    def csrf_token(self):
        response = self.client.get("/login")
        self.assertEqual(response.status_code, 200)
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def test_dashboard_requires_login(self):
        response = self.client.get("/dashboard")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_login_requires_valid_csrf(self):
        response = self.client.post("/login", data={"username": "admin", "password": "correct horse battery staple"})
        self.assertEqual(response.status_code, 400)

    def test_login_and_logout(self):
        token = self.csrf_token()
        response = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "admin", "password": "correct horse battery staple"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("/dashboard", response.headers["Location"])
        response = self.client.get("/dashboard")
        self.assertEqual(response.status_code, 200)
        with self.client.session_transaction() as session:
            token = session["csrf_token"]
        response = self.client.post("/logout", data={"csrf_token": token})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_auth_check_requires_login(self):
        response = self.client.get("/auth/check")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()["error"], "autenticacion_requerida")

    def test_auth_check_with_login(self):
        token = self.csrf_token()
        self.client.post(
            "/login",
            data={"csrf_token": token, "username": "admin", "password": "correct horse battery staple"},
        )
        response = self.client.get("/auth/check")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["authenticated"])

    def test_unknown_account_does_not_authenticate(self):
        token = self.csrf_token()
        response = self.client.post(
            "/login", data={"csrf_token": token, "username": "not-admin", "password": "wrong"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("incorrectos", response.get_data(as_text=True))

    def test_rate_limit_after_five_failures(self):
        token = self.csrf_token()
        for _ in range(5):
            self.client.post(
                "/login", data={"csrf_token": token, "username": "admin", "password": "wrong"}
            )
        response = self.client.post(
            "/login", data={"csrf_token": token, "username": "admin", "password": "wrong"}
        )
        self.assertEqual(response.status_code, 429)


if __name__ == "__main__":
    unittest.main()

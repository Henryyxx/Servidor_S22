"""Safety and behavior tests for the restricted file browser."""

import io
import tempfile
import unittest
from pathlib import Path

from control_center import create_app
from control_center.db import create_admin, get_db


class FileBrowserTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        base = Path(self.tempdir.name)
        self.server_root = base / "server"
        self.shared_root = base / "shared"
        self.outside_root = base / "outside"
        self.server_root.mkdir()
        self.shared_root.mkdir()
        self.outside_root.mkdir()

        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(base / "files.sqlite3"),
                "SECRET_KEY": "test-secret-key-that-is-long-enough-for-tests",
                "SESSION_COOKIE_SECURE": False,
                "FILE_ROOTS": {"server": self.server_root, "shared": self.shared_root},
            }
        )
        self.client = self.app.test_client()
        with self.app.app_context():
            create_admin(get_db(), "admin", "correct horse battery staple")
            get_db().commit()
        self.client.get("/login")
        with self.client.session_transaction() as session:
            self.csrf = session["csrf_token"]
        login_response = self.client.post(
            "/login",
            data={"csrf_token": self.csrf, "username": "admin", "password": "correct horse battery staple"},
        )
        if login_response.status_code != 302:
            raise AssertionError("La sesión de prueba no inició correctamente.")
        with self.client.session_transaction() as session:
            self.csrf = session["csrf_token"]

    def tearDown(self):
        self.tempdir.cleanup()

    def post(self, endpoint, **fields):
        return self.client.post(endpoint, data={"csrf_token": self.csrf, **fields})

    def test_list_only_authorized_root_contents(self):
        (self.server_root / "visible.txt").write_text("ok", encoding="utf-8")
        response = self.client.get("/api/files?root=server")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual([entry["name"] for entry in data["entries"]], ["visible.txt"])
        self.assertNotIn(str(self.server_root), response.get_data(as_text=True))

    def test_control_center_data_is_excluded_from_browser(self):
        data_dir = self.server_root / "control-center-data"
        data_dir.mkdir()
        (data_dir / "secret_key").write_text("x" * 64, encoding="utf-8")
        (self.server_root / "visible.txt").write_text("ok", encoding="utf-8")
        response = self.client.get("/api/files?root=server")
        self.assertEqual(response.status_code, 200)
        names = [entry["name"] for entry in response.get_json()["entries"]]
        self.assertIn("visible.txt", names)
        self.assertNotIn("control-center-data", names)
        for path in ("control-center-data", "control-center-data/secret_key"):
            resp = self.client.get(f"/api/files?root=server&path={path}")
            self.assertIn(resp.status_code, (400, 403, 404))
            dl = self.client.get(f"/api/files/download?root=server&path={path}")
            self.assertIn(dl.status_code, (400, 403, 404))

    def test_traversal_and_unapproved_roots_are_rejected(self):
        response = self.client.get("/api/files?root=server&path=../outside")
        self.assertEqual(response.status_code, 400)
        response = self.client.get("/api/files?root=outside")
        self.assertEqual(response.status_code, 400)

    def test_symlink_navigation_is_blocked(self):
        (self.server_root / "escape").symlink_to(self.outside_root, target_is_directory=True)
        response = self.client.get("/api/files?root=server&path=escape")
        self.assertEqual(response.status_code, 403)

    def test_create_upload_download_rename_and_delete_file(self):
        response = self.post("/api/files/folder", root="server", path="", name="docs")
        self.assertEqual(response.status_code, 200)
        upload = self.client.post(
            "/api/files/upload",
            data={
                "csrf_token": self.csrf,
                "root": "server",
                "path": "docs",
                "file": (io.BytesIO(b"safe file data"), "note.txt"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(upload.status_code, 200)
        download = self.client.get("/api/files/download?root=server&path=docs/note.txt")
        try:
            self.assertEqual(download.status_code, 200)
            self.assertEqual(download.data, b"safe file data")
        finally:
            download.close()
        rename = self.post("/api/files/rename", root="server", path="docs/note.txt", new_name="renamed.txt")
        self.assertEqual(rename.status_code, 200)
        self.assertTrue((self.server_root / "docs" / "renamed.txt").exists())
        delete = self.post("/api/files/delete", root="server", path="docs/renamed.txt")
        self.assertEqual(delete.status_code, 200)
        self.assertFalse((self.server_root / "docs" / "renamed.txt").exists())

    def test_upload_does_not_overwrite_existing_file(self):
        (self.server_root / "same.txt").write_text("original", encoding="utf-8")
        response = self.client.post(
            "/api/files/upload",
            data={
                "csrf_token": self.csrf,
                "root": "server",
                "path": "",
                "file": (io.BytesIO(b"replacement"), "same.txt"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual((self.server_root / "same.txt").read_text(encoding="utf-8"), "original")

    def test_delete_of_nonempty_directory_is_refused(self):
        folder = self.server_root / "not-empty"
        folder.mkdir()
        (folder / "keep.txt").write_text("keep", encoding="utf-8")
        response = self.post("/api/files/delete", root="server", path="not-empty")
        self.assertEqual(response.status_code, 409)
        self.assertTrue((folder / "keep.txt").exists())

    def test_mutating_api_requires_csrf(self):
        response = self.client.post("/api/files/folder", data={"root": "server", "name": "no-token"})
        self.assertEqual(response.status_code, 400)
        self.assertFalse((self.server_root / "no-token").exists())


if __name__ == "__main__":
    unittest.main()

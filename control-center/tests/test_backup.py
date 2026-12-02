"""Tests for backup log history and the authenticated manual-run endpoint."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from control_center import create_app
from control_center.backup import _backup_worker, parse_backup_history
from control_center.db import create_admin, get_db


class BackupHistoryTests(unittest.TestCase):
    def test_log_parser_reports_success_error_and_incomplete_runs(self):
        log = "\n".join(
            [
                "[2026-11-14 10:00:00] Iniciando respaldo",
                "[2026-11-14 10:00:05] Respaldo completado correctamente",
                "[2026-11-14 11:00:00] Iniciando respaldo",
                "[2026-11-14 11:00:04] ERROR: Falló el respaldo de archivos",
                "[2026-11-14 12:00:00] Iniciando respaldo",
                "[2026-11-14 12:00:02] Respaldando: proyectos",
            ]
        )
        history = parse_backup_history(log)
        self.assertEqual([item["status"] for item in history], ["incomplete", "error", "success"])
        self.assertIn("ERROR", history[1]["errors"][0])


class BackupApiTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        root = Path(self.tempdir.name)
        self.script = root / "respaldo.sh"
        self.script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.script.chmod(0o700)
        self.log = root / "respaldo.log"
        self.log.write_text("[2026-11-14 10:00:00] Iniciando respaldo\n", encoding="utf-8")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(root / "backup.sqlite3"),
                "SECRET_KEY": "test-secret-key-that-is-long-enough-for-tests",
                "SESSION_COOKIE_SECURE": False,
                "BACKUP_SCRIPT_PATH": self.script,
                "BACKUP_LOG_PATH": self.log,
            }
        )
        self.client = self.app.test_client()
        with self.app.app_context():
            create_admin(get_db(), "admin", "correct horse battery staple")
            get_db().commit()
        self.client.get("/login")
        with self.client.session_transaction() as session:
            csrf = session["csrf_token"]
        self.client.post(
            "/login",
            data={"csrf_token": csrf, "username": "admin", "password": "correct horse battery staple"},
        )
        with self.client.session_transaction() as session:
            self.csrf = session["csrf_token"]

    def tearDown(self):
        self.tempdir.cleanup()

    def test_backup_history_requires_authentication(self):
        client = self.app.test_client()
        response = client.get("/api/backup/history")
        self.assertEqual(response.status_code, 401)

    def test_manual_run_uses_authenticated_csrf_protected_route(self):
        with patch("control_center.backup._backup_process_state", return_value="inactive"), patch(
            "control_center.backup._launch_worker"
        ) as launch:
            response = self.client.post("/api/backup/run", data={"csrf_token": self.csrf})
        self.assertEqual(response.status_code, 202)
        run_id = response.get_json()["run_id"]
        launch.assert_called_once()
        with self.app.app_context():
            row = get_db().execute("SELECT status, actor FROM backup_runs WHERE id = ?", (run_id,)).fetchone()
            self.assertEqual(row["status"], "running")
            self.assertEqual(row["actor"], "admin")

    def test_manual_run_refuses_missing_script(self):
        self.script.unlink()
        response = self.client.post("/api/backup/run", data={"csrf_token": self.csrf})
        self.assertEqual(response.status_code, 503)

    def test_manual_run_refuses_to_overlap_an_existing_rclone_process(self):
        with patch("control_center.backup._backup_process_state", return_value="active"):
            response = self.client.post("/api/backup/run", data={"csrf_token": self.csrf})
        self.assertEqual(response.status_code, 409)

    def test_worker_uses_fixed_script_path_without_shell(self):
        with self.app.app_context():
            db = get_db()
            cursor = db.execute(
                "INSERT INTO backup_runs (actor, started_at, status) VALUES (?, ?, 'running')",
                ("admin", int(time.time())),
            )
            run_id = cursor.lastrowid
            db.commit()
        process = Mock()
        process.wait.return_value = 0
        with patch("control_center.backup.subprocess.Popen", return_value=process) as popen:
            _backup_worker(self.app, run_id, "admin", self.script, self.log)
        args, kwargs = popen.call_args
        self.assertEqual(args[0], [str(self.script.resolve())])
        self.assertNotIn("shell", kwargs)
        with self.app.app_context():
            row = get_db().execute("SELECT status, exit_code FROM backup_runs WHERE id = ?", (run_id,)).fetchone()
            self.assertEqual((row["status"], row["exit_code"]), ("success", 0))


if __name__ == "__main__":
    unittest.main()

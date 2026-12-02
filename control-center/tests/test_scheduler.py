"""Tests for managed backup schedules and the narrow crond controls."""

import tempfile
import subprocess
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from control_center import create_app
from control_center.db import create_admin, get_db
from control_center.scheduler import SchedulerError, _read_crontab


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        root = Path(self.tempdir.name)
        self.script = root / "respaldo.sh"
        self.script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.script.chmod(0o700)
        self.original_line = f"0 0 * * 1 {self.script}"
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(root / "scheduler.sqlite3"),
                "SECRET_KEY": "test-secret-key-that-is-long-enough-for-tests",
                "SESSION_COOKIE_SECURE": False,
                "BACKUP_SCRIPT_PATH": self.script,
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

    def test_add_task_preserves_existing_crontab_and_marks_new_task(self):
        with patch("control_center.scheduler._read_crontab", return_value=([self.original_line], self.original_line + "\n")), patch(
            "control_center.scheduler._backup_crontab"
        ) as save_backup, patch("control_center.scheduler._install_crontab") as install:
            response = self.client.post(
                "/api/tasks",
                data={
                    "csrf_token": self.csrf,
                    "frequency": "weekly",
                    "weekday": "5",
                    "hour": "6",
                    "minute": "30",
                },
            )
        self.assertEqual(response.status_code, 201)
        save_backup.assert_called_once_with(self.original_line + "\n")
        updated = install.call_args.args[0]
        self.assertIn(self.original_line, updated)
        self.assertIn("30 6 * * 5", updated)
        self.assertIn("CONTROL_CENTER_ID=", updated)
        with self.app.app_context():
            row = get_db().execute("SELECT task_type, schedule FROM managed_tasks").fetchone()
            self.assertEqual(row["task_type"], "backup")
            self.assertEqual(row["schedule"], "30 6 * * 5")

    def test_duplicate_existing_backup_schedule_is_not_added(self):
        with patch("control_center.scheduler._read_crontab", return_value=([self.original_line], self.original_line + "\n")), patch(
            "control_center.scheduler._install_crontab"
        ) as install:
            response = self.client.post(
                "/api/tasks",
                data={
                    "csrf_token": self.csrf,
                    "frequency": "weekly",
                    "weekday": "1",
                    "hour": "0",
                    "minute": "0",
                },
            )
        self.assertEqual(response.status_code, 409)
        install.assert_not_called()

    def test_delete_removes_only_exact_managed_entry(self):
        task_id = str(uuid.uuid4())
        managed_line = f"30 6 * * 5 {self.script} # CONTROL_CENTER_ID={task_id}"
        with self.app.app_context():
            get_db().execute(
                "INSERT INTO managed_tasks (task_id, name, task_type, schedule, created_at, actor) VALUES (?, ?, ?, ?, ?, ?)",
                (task_id, "Respaldo del servidor", "backup", "30 6 * * 5", int(time.time()), "admin"),
            )
            get_db().commit()
        current = [self.original_line, managed_line]
        with patch("control_center.scheduler._read_crontab", return_value=(current, "\n".join(current) + "\n")), patch(
            "control_center.scheduler._backup_crontab"
        ), patch("control_center.scheduler._install_crontab") as install:
            response = self.client.post(f"/api/tasks/{task_id}/delete", data={"csrf_token": self.csrf})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(install.call_args.args[0], self.original_line + "\n")
        with self.app.app_context():
            self.assertIsNone(get_db().execute("SELECT 1 FROM managed_tasks WHERE task_id = ?", (task_id,)).fetchone())

    def test_invalid_custom_cron_input_is_rejected(self):
        response = self.client.post(
            "/api/tasks",
            data={"csrf_token": self.csrf, "frequency": "arbitrary", "hour": "0", "minute": "0"},
        )
        self.assertEqual(response.status_code, 400)

    def test_crontab_read_error_is_not_treated_as_an_empty_crontab(self):
        completed = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="permission denied")
        with patch("control_center.scheduler.shutil.which", return_value="/termux/bin/crontab"), patch(
            "control_center.scheduler.subprocess.run", return_value=completed
        ), self.assertRaises(SchedulerError):
            _read_crontab()

    def test_stopping_cron_is_blocked_while_backup_process_is_active(self):
        with patch("control_center.scheduler._process_state", return_value="active"), patch(
            "control_center.scheduler._backup_process_state", return_value="active"
        ), patch("control_center.scheduler._terminate_crond") as terminate:
            response = self.client.post("/api/services/crond/stop", data={"csrf_token": self.csrf})
        self.assertEqual(response.status_code, 409)
        terminate.assert_not_called()

    def test_start_cron_uses_runit_when_service_is_managed(self):
        with patch("control_center.scheduler._process_state", side_effect=["inactive", "active"]), patch(
            "control_center.scheduler._backup_process_state", return_value="inactive"
        ), patch("control_center.scheduler._crond_is_supervised", return_value=True), patch(
            "control_center.scheduler._runit_crond_action", return_value=True
        ) as runit_action:
            response = self.client.post("/api/services/crond/start", data={"csrf_token": self.csrf})
        self.assertEqual(response.status_code, 200)
        runit_action.assert_called_once_with("up")


if __name__ == "__main__":
    unittest.main()

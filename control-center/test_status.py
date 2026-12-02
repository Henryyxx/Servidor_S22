"""Unit tests for read-only metrics and status parsing."""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from control_center.status import _apps_status, _cron_next_run, _nginx_panel_status, _parse_proc_uptime, _read_memory, parse_backup_log


class StatusParsingTests(unittest.TestCase):
    def test_proc_uptime_parser(self):
        self.assertEqual(_parse_proc_uptime("123.50 50.00\n"), 123.5)
        self.assertIsNone(_parse_proc_uptime("unavailable"))

    def test_memory_parser_uses_reported_mem_available(self):
        with tempfile.TemporaryDirectory() as tempdir:
            meminfo = Path(tempdir) / "meminfo"
            meminfo.write_text("MemTotal:       1000 kB\nMemAvailable:    250 kB\n", encoding="ascii")
            self.assertEqual(
                _read_memory(meminfo),
                {"total_bytes": 1024000, "available_bytes": 256000, "used_bytes": 768000},
            )

    def test_backup_log_reports_latest_success(self):
        text = "\n".join(
            [
                "[2026-11-14 14:44:18] Iniciando respaldo",
                "[2026-11-14 14:44:20] Respaldo completado correctamente",
            ]
        )
        self.assertEqual(parse_backup_log(text)["state"], "success")

    def test_backup_log_reports_run_without_terminal_record(self):
        text = "\n".join(
            [
                "[2026-11-14 14:44:20] Respaldo completado correctamente",
                "[2026-11-14 15:39:33] Iniciando respaldo",
            ]
        )
        result = parse_backup_log(text)
        self.assertEqual(result["state"], "incomplete")
        self.assertIsNotNone(result["last_started"])

    def test_backup_log_reports_error(self):
        text = "\n".join(
            [
                "[2026-11-14 15:39:33] Iniciando respaldo",
                "[2026-11-14 15:39:34] ERROR: Falló el respaldo de archivos",
            ]
        )
        self.assertEqual(parse_backup_log(text)["state"], "error")

    def test_known_cron_schedule_next_run(self):
        saturday = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)
        result = _cron_next_run(["0", "0", "*", "*", "1"], saturday)
        self.assertEqual(result, "2026-11-16T00:00+00:00")

    def test_daily_cron_next_run(self):
        saturday = datetime(2026, 11, 14, 23, 0, tzinfo=timezone.utc)
        result = _cron_next_run(["0", "0", "*", "*", "*"], saturday)
        self.assertEqual(result, "2026-11-15T00:00+00:00")

    def test_sunday_cron_next_run(self):
        saturday = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)
        result = _cron_next_run(["30", "8", "*", "*", "0"], saturday)
        self.assertEqual(result, "2026-11-15T08:30+00:00")

    def test_apps_status_lists_app_with_index_and_http_ok(self):
        with tempfile.TemporaryDirectory() as tempdir:
            projects = Path(tempdir)
            (projects / "hola").mkdir()
            (projects / "hola" / "index.html").write_text("<h1>Hola</h1>", encoding="utf-8")
            (projects / "vacia").mkdir()
            with unittest.mock.patch(
                "control_center.status._http_check", return_value=(True, 200)
            ):
                result = _apps_status(projects)
        self.assertEqual([app["name"] for app in result], ["hola", "vacia"])
        self.assertEqual(result[0]["state"], "ok")
        self.assertEqual(result[0]["url"], "/apps/hola/")
        self.assertEqual(result[1]["state"], "sin_index")

    def test_apps_status_empty_when_no_projects_dir(self):
        with tempfile.TemporaryDirectory() as tempdir:
            self.assertEqual(_apps_status(Path(tempdir) / "no-existe"), [])

    def test_nginx_panel_status_active_when_http_responds(self):
        with unittest.mock.patch("control_center.status._process_state_any", return_value="active"), unittest.mock.patch(
            "control_center.status._http_check", return_value=(True, 302)
        ):
            result = _nginx_panel_status(True)
        self.assertEqual(result["state"], "active")
        self.assertEqual(result["http_code"], 302)

    def test_nginx_panel_status_inactive_when_no_process_no_http(self):
        with unittest.mock.patch("control_center.status._process_state_any", return_value="inactive"), unittest.mock.patch(
            "control_center.status._http_check", return_value=(False, None)
        ):
            result = _nginx_panel_status(True)
        self.assertEqual(result["state"], "inactive")

    def test_unknown_cron_schedule_is_not_guessed(self):
        self.assertIsNone(_cron_next_run(["*/10", "*", "*", "*", "*"], datetime.now(timezone.utc)))


class StatusApiTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        root = Path(self.tempdir.name)
        from control_center import create_app
        from control_center.db import create_admin, get_db

        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(root / "status.sqlite3"),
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

    def test_status_api_requires_authentication(self):
        response = self.client.get("/api/status")
        self.assertEqual(response.status_code, 401)

    def test_authenticated_status_api_returns_collected_data(self):
        self.client.get("/login")
        with self.client.session_transaction() as session:
            csrf = session["csrf_token"]
        self.client.post(
            "/login",
            data={"csrf_token": csrf, "username": "admin", "password": "correct horse battery staple"},
        )
        sample = {"services": [], "storage": [], "backup": {"state": "unknown"}, "cron": {"tasks": []}}
        with patch("control_center.collect_status", return_value=sample):
            response = self.client.get("/api/status")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), sample)


if __name__ == "__main__":
    unittest.main()

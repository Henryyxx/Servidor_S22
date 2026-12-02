"""Unit tests for read-only metrics and status parsing."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from control_center.status import (
    _apps_status,
    _build_health_warning,
    _cron_next_run,
    _nginx_panel_status,
    _parse_load_average,
    _parse_proc_uptime,
    _parse_temperature_millidegrees,
    _read_health_check,
    _read_load_average,
    _read_memory,
    _read_temperature,
    parse_backup_log,
)


class StatusParsingTests(unittest.TestCase):
    def test_proc_uptime_parser(self):
        self.assertEqual(_parse_proc_uptime("123.50 50.00\n"), 123.5)
        self.assertIsNone(_parse_proc_uptime("unavailable"))

    def test_load_average_parser(self):
        self.assertEqual(_parse_load_average("2.45 2.60 2.66 3/1234 5678\n"), [2.45, 2.6, 2.66])
        self.assertIsNone(_parse_load_average("no disponible"))
        self.assertIsNone(_parse_load_average(""))

    def test_load_average_reader(self):
        with tempfile.TemporaryDirectory() as tempdir:
            loadavg = Path(tempdir) / "loadavg"
            loadavg.write_text("1.00 0.80 0.60 2/900 1234\n", encoding="ascii")
            self.assertEqual(_read_load_average(loadavg), [1.0, 0.8, 0.6])

    def test_load_average_reader_falls_back_to_uptime(self):
        import subprocess as subprocess_module

        fake = subprocess_module.CompletedProcess(
            args=["uptime"],
            returncode=0,
            stdout="21:27:21 up 1 day, 15 min,  0 users,  load average: 2.48, 2.64, 2.64\n",
            stderr="",
        )
        with patch(
            "control_center.status.subprocess.run", return_value=fake
        ), patch("control_center.status.shutil.which", return_value="/usr/bin/uptime"):
            self.assertEqual(
                _read_load_average(Path("/no/existe/loadavg")),
                [2.48, 2.64, 2.64],
            )

    def test_load_average_reader_none_when_no_source(self):
        with patch(
            "control_center.status.subprocess.run",
            return_value=type("R", (), {"stdout": "sin carga aqui", "stderr": ""})(),
        ), patch("control_center.status.shutil.which", return_value="/usr/bin/uptime"):
            self.assertIsNone(_read_load_average(Path("/no/existe/loadavg")))

    def test_temperature_parser_ignores_sentinels(self):
        self.assertEqual(_parse_temperature_millidegrees("27780\n"), 27.78)
        self.assertIsNone(_parse_temperature_millidegrees("-40000\n"))
        self.assertIsNone(_parse_temperature_millidegrees("-273000\n"))
        self.assertIsNone(_parse_temperature_millidegrees("0\n"))
        self.assertIsNone(_parse_temperature_millidegrees("no numero"))

    def test_temperature_reader_takes_max_valid_zone(self):
        with tempfile.TemporaryDirectory() as tempdir:
            base = Path(tempdir)
            for name, value in [("thermal_zone0", "27780"), ("thermal_zone1", "-40000"), ("thermal_zone2", "31600")]:
                zone = base / name
                zone.mkdir()
                (zone / "temp").write_text(value + "\n", encoding="ascii")
            self.assertEqual(_read_temperature(base), {"celsius": 31.6, "sensors": 2})

    def test_temperature_reader_none_when_no_valid_zone(self):
        with tempfile.TemporaryDirectory() as tempdir:
            base = Path(tempdir)
            zone = base / "thermal_zone0"
            zone.mkdir()
            (zone / "temp").write_text("-40000\n", encoding="ascii")
            self.assertIsNone(_read_temperature(base))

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


class HealthCheckTests(unittest.TestCase):
    def _write_status(self, root, payload):
        (root / "apps_status.json").write_text(json.dumps(payload), encoding="utf-8")

    def test_missing_health_file_is_unavailable_and_stale(self):
        with tempfile.TemporaryDirectory() as tempdir:
            health = _read_health_check(Path(tempdir))
        self.assertFalse(health["available"])
        self.assertTrue(health["stale"])
        self.assertFalse(health["overall_ok"])
        self.assertIsNotNone(_build_health_warning(health))

    def test_fresh_ok_health_check_has_no_warning(self):
        now = datetime.now(timezone.utc)
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir)
            self._write_status(
                root,
                {
                    "updated_at": now.isoformat(),
                    "panel_8766": {"http_code": 302, "ok": True},
                    "backend_8765": {"http_code": 302, "ok": True},
                    "webdav_8080": {"http_code": 401, "ok": True},
                    "apps": [{"name": "hola", "http_code": 302, "http_ok": True}],
                    "repairs": [],
                    "overall_ok": True,
                },
            )
            health = _read_health_check(root, now=now)
        self.assertTrue(health["available"])
        self.assertTrue(health["overall_ok"])
        self.assertFalse(health["stale"])
        self.assertIsNone(_build_health_warning(health))

    def test_health_check_older_than_two_hours_is_stale(self):
        now = datetime.now(timezone.utc)
        old = now - timedelta(hours=3)
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir)
            self._write_status(root, {"updated_at": old.isoformat(), "overall_ok": True})
            health = _read_health_check(root, now=now)
        self.assertTrue(health["stale"])
        warning = _build_health_warning(health)
        self.assertIsNotNone(warning)
        self.assertIn("obsoleto", warning)

    def test_failing_health_check_names_the_service(self):
        now = datetime.now(timezone.utc)
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir)
            self._write_status(
                root,
                {
                    "updated_at": now.isoformat(),
                    "panel_8766": {"http_code": 502, "ok": False},
                    "backend_8765": {"http_code": 302, "ok": True},
                    "webdav_8080": {"http_code": 401, "ok": True},
                    "apps": [{"name": "hola", "http_code": 302, "http_ok": True}],
                    "repairs": [{"service": "panel_8766", "action": "sv restart"}],
                    "overall_ok": False,
                },
            )
            health = _read_health_check(root, now=now)
        self.assertFalse(health["overall_ok"])
        self.assertFalse(health["stale"])
        self.assertEqual(len(health["repairs"]), 1)
        warning = _build_health_warning(health)
        self.assertIsNotNone(warning)
        self.assertIn("panel 8766", warning)

    def test_apps_status_has_no_dynamic_apps(self):
        with tempfile.TemporaryDirectory() as tempdir:
            with patch(
                "control_center.status._http_check", return_value=(True, 302)
            ) as check:
                apps = _apps_status(Path(tempdir))
        self.assertEqual(apps, [])
        check.assert_not_called()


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

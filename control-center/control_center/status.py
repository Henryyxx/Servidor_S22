"""Read-only system and service status helpers for Termux."""

import json
import re
import shutil
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path


APP_STARTED_MONOTONIC = time.monotonic()
TIMESTAMP_RE = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]")


def _parse_proc_uptime(raw: str) -> float | None:
    try:
        return max(0.0, float(raw.split()[0]))
    except (ValueError, IndexError):
        return None


def _read_device_uptime(path: Path = Path("/proc/uptime")) -> float | None:
    try:
        return _parse_proc_uptime(path.read_text(encoding="ascii"))
    except (OSError, UnicodeError):
        pass
    # Respaldo cuando /proc/uptime esta denegado (SELinux en este Termux):
    # CLOCK_BOOTTIME cuenta desde el arranque, incluida la suspension.
    try:
        return max(0.0, float(time.clock_gettime(time.CLOCK_BOOTTIME)))
    except (OSError, AttributeError):
        return None


def _parse_load_average(raw: str) -> list[float] | None:
    """Carga media 1/5/15 min desde /proc/loadavg; None si no se puede leer."""
    try:
        parts = raw.split()
        values = [float(parts[0]), float(parts[1]), float(parts[2])]
    except (ValueError, IndexError):
        return None
    if any(value < 0 for value in values):
        return None
    return values


_LOADAVG_RE = re.compile(r"load average:\s*([0-9.]+),\s*([0-9.]+),\s*([0-9.]+)")


def _read_load_average(path: Path = Path("/proc/loadavg")) -> list[float] | None:
    try:
        return _parse_load_average(path.read_text(encoding="ascii"))
    except (OSError, UnicodeError):
        pass
    # En este Termux /proc/loadavg puede estar denegado por SELinux aunque
    # el binario `uptime` si lo lea: se usa su salida como respaldo.
    uptime_bin = shutil.which("uptime")
    if not uptime_bin:
        return None
    try:
        result = subprocess.run(
            [uptime_bin], capture_output=True, text=True, timeout=3, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = _LOADAVG_RE.search(result.stdout or "")
    if not match:
        return None
    try:
        return [float(match.group(1)), float(match.group(2)), float(match.group(3))]
    except ValueError:
        return None


def _parse_temperature_millidegrees(raw: str) -> float | None:
    """Un sensor thermal_zone en miligrados -> grados C, o None si es centinela.

    Los sensores apagados reportan valores centinela (-40000, -273000, 0);
    solo se aceptan lecturas entre 0 y 120 grados.
    """
    try:
        milli = int(raw.strip())
    except ValueError:
        return None
    if milli <= 0 or milli >= 120000:
        return None
    return milli / 1000.0


def _read_temperature(
    base: Path = Path("/sys/class/thermal"),
) -> dict | None:
    """Temperatura maxima valida entre los sensores thermal_zone.

    Devuelve {"celsius": float, "sensors": int} o None si ningun sensor
    da una lectura valida. Solo lectura; nunca escribe en /sys.
    """
    try:
        zones = sorted(base.glob("thermal_zone*/temp"))
    except OSError:
        return None
    readings = []
    for zone in zones:
        try:
            value = _parse_temperature_millidegrees(zone.read_text(encoding="ascii"))
        except (OSError, UnicodeError):
            continue
        if value is not None:
            readings.append(value)
    if not readings:
        return None
    return {"celsius": round(max(readings), 1), "sensors": len(readings)}


def _read_memory(path: Path = Path("/proc/meminfo")) -> dict | None:
    try:
        values = {}
        for line in path.read_text(encoding="ascii").splitlines():
            key, sep, rest = line.partition(":")
            if not sep:
                continue
            parts = rest.strip().split()
            if len(parts) >= 2 and parts[1] == "kB":
                values[key] = int(parts[0]) * 1024
        total = values.get("MemTotal")
        available = values.get("MemAvailable")
        if total is None or available is None:
            return None
        available = min(total, max(0, available))
        return {"total_bytes": total, "available_bytes": available, "used_bytes": total - available}
    except (OSError, UnicodeError, ValueError):
        return None


def _storage(path: Path, label: str) -> dict:
    try:
        usage = shutil.disk_usage(path)
        return {
            "label": label,
            "available": True,
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
        }
    except OSError:
        return {"label": label, "available": False}


def _process_state(process_name: str) -> str:
    pgrep = shutil.which("pgrep")
    if not pgrep:
        return "unknown"
    try:
        result = subprocess.run(
            [pgrep, "-x", process_name],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    if result.returncode == 0 and result.stdout.strip():
        return "active"
    if result.returncode == 1:
        return "inactive"
    return "unknown"


def _http_check(url: str, timeout: float = 3.0) -> tuple[bool, int | None]:
    """True si el servicio responde HTTP, aunque sea un 302/401."""
    context = ssl._create_unverified_context()
    try:
        with urllib.request.urlopen(url, timeout=timeout, context=context) as response:
            return True, response.status
    except urllib.error.HTTPError as exc:
        return True, exc.code
    except Exception:
        return False, None


def _nginx_panel_status(backend_active: bool) -> dict:
    process_state = _process_state_any("nginx")
    http_ok, http_code = _http_check("https://127.0.0.1:8766/")
    if http_ok:
        state = "active"
    elif process_state == "active":
        state = "unknown"
    elif process_state == "inactive":
        state = "inactive"
    else:
        state = "unknown"
    return {
        "id": "control-center-https",
        "label": "Panel HTTPS (nginx)",
        "state": state,
        "process_state": process_state,
        "http_code": http_code,
        "backend_active": backend_active,
    }


def _process_state_any(process_name: str) -> str:
    """Como _process_state, pero sin -x: nginx se llama
    'nginx: master process ...', asi que pgrep -x nunca lo encuentra."""
    pgrep = shutil.which("pgrep")
    if not pgrep:
        return "unknown"
    try:
        result = subprocess.run(
            [pgrep, process_name],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    if result.returncode == 0 and result.stdout.strip():
        return "active"
    if result.returncode == 1:
        return "inactive"
    return "unknown"


def _cron_schedule_label(fields: list[str]) -> str:
    if len(fields) == 5 and fields[2:4] == ["*", "*"]:
        try:
            minute, hour = int(fields[0]), int(fields[1])
        except ValueError:
            return " ".join(fields)
        if not (0 <= minute <= 59 and 0 <= hour <= 23):
            return " ".join(fields)
        if fields[4] == "*":
            return f"Cada día a las {hour:02d}:{minute:02d}"
        day_names = {"0": "domingo", "1": "lunes", "2": "martes", "3": "miércoles", "4": "jueves", "5": "viernes", "6": "sábado", "7": "domingo"}
        day_name = day_names.get(fields[4])
        if day_name:
            return f"Cada {day_name} a las {hour:02d}:{minute:02d}"
    return " ".join(fields)


def _cron_next_run(fields: list[str], now: datetime | None = None) -> str | None:
    if len(fields) != 5 or fields[2:4] != ["*", "*"]:
        return None
    try:
        minute, hour = int(fields[0]), int(fields[1])
    except ValueError:
        return None
    if not (0 <= minute <= 59 and 0 <= hour <= 23):
        return None
    local_now = now or datetime.now().astimezone()
    candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if fields[4] == "*":
        if candidate <= local_now:
            candidate += timedelta(days=1)
        return candidate.isoformat(timespec="minutes")
    if not fields[4].isdigit() or fields[4] not in {"0", "1", "2", "3", "4", "5", "6", "7"}:
        return None
    cron_weekday = int(fields[4]) % 7
    python_weekday = (cron_weekday - 1) % 7
    days_ahead = (python_weekday - local_now.weekday()) % 7
    candidate += timedelta(days=days_ahead)
    if candidate <= local_now:
        candidate += timedelta(days=7)
    return candidate.isoformat(timespec="minutes")




def _cron_previous_run(fields: list[str], now: datetime | None = None) -> datetime | None:
    if len(fields) != 5 or fields[2:4] != ["*", "*"]:
        return None
    try:
        minute, hour = int(fields[0]), int(fields[1])
    except ValueError:
        return None
    if not (0 <= minute <= 59 and 0 <= hour <= 23):
        return None

    local_now = now or datetime.now().astimezone()
    if local_now.tzinfo is None:
        local_now = local_now.astimezone()
    candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)

    if fields[4] == "*":
        if candidate > local_now:
            candidate -= timedelta(days=1)
        return candidate

    if not fields[4].isdigit() or fields[4] not in {"0", "1", "2", "3", "4", "5", "6", "7"}:
        return None

    cron_weekday = int(fields[4]) % 7
    python_weekday = (cron_weekday - 1) % 7
    days_back = (local_now.weekday() - python_weekday) % 7
    candidate -= timedelta(days=days_back)
    if candidate > local_now:
        candidate -= timedelta(days=7)
    return candidate


def _parse_status_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return stamp.astimezone() if stamp.tzinfo is None else stamp


def _backup_schedule_status(
    task: dict | None,
    backup: dict,
    crond_state: str,
    now: datetime | None = None,
) -> dict:
    grace_hours = 6
    local_now = now or datetime.now().astimezone()
    if local_now.tzinfo is None:
        local_now = local_now.astimezone()

    if task is None:
        return {
            "state": "not_scheduled",
            "last_due": None,
            "next_run": None,
            "grace_hours": grace_hours,
        }

    fields = task.get("schedule", "").split()
    last_due = _cron_previous_run(fields, local_now)
    next_run = task.get("next_run")

    def result(state: str) -> dict:
        return {
            "state": state,
            "last_due": last_due.isoformat(timespec="minutes") if last_due else None,
            "next_run": next_run,
            "grace_hours": grace_hours,
        }

    if last_due is None:
        return result("unknown")
    if crond_state == "inactive":
        return result("paused")
    if crond_state != "active":
        return result("unknown")

    last_completed = _parse_status_timestamp(backup.get("last_completed"))
    last_started = _parse_status_timestamp(backup.get("last_started"))
    last_error = _parse_status_timestamp(backup.get("last_error"))

    if last_completed and last_completed >= last_due:
        return result("on_time")
    if last_error and last_error >= last_due:
        return result("error")
    if (
        backup.get("state") == "incomplete"
        and last_started
        and last_started >= last_due
        and local_now <= last_due + timedelta(hours=grace_hours)
    ):
        return result("in_progress")
    if local_now <= last_due + timedelta(hours=grace_hours):
        return result("grace")
    return result("overdue")

def _read_crontab() -> tuple[list[dict], str]:
    command = shutil.which("crontab")
    if not command:
        return [], "unavailable"
    try:
        result = subprocess.run(
            [command, "-l"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return [], "unknown"
    if result.returncode != 0:
        return [], "empty" if not result.stdout.strip() else "unknown"

    tasks = []
    for raw in result.stdout.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("@"):
            continue
        fields = line.split()
        if len(fields) < 6:
            continue
        schedule = fields[:5]
        command_part = fields[5:]
        command_name = Path(command_part[0]).name if command_part else "tarea"
        task = {
            "name": command_name[:80],
            "schedule": " ".join(schedule),
            "frequency": _cron_schedule_label(schedule),
            "next_run": _cron_next_run(schedule),
        }
        if command_name == "respaldo.sh":
            task["name"] = "Respaldo del servidor"
        tasks.append(task)
    return tasks, "available"


def parse_backup_log(text: str) -> dict:
    latest_start = None
    latest_success = None
    latest_error = None
    for line in text.splitlines():
        match = TIMESTAMP_RE.match(line)
        if not match:
            continue
        try:
            stamp = datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S").astimezone()
        except ValueError:
            continue
        lower = line.lower()
        message = lower.partition("]")[2].strip() if "]" in lower else lower
        if message == "iniciando respaldo":
            latest_start = stamp
        elif "respaldo completado correctamente" in lower:
            latest_success = stamp
        elif "error:" in lower or "falló el respaldo" in lower:
            latest_error = stamp

    latest_terminal = max((item for item in (latest_success, latest_error) if item), default=None)
    if latest_start is None and latest_terminal is None:
        return {"state": "unknown", "last_started": None, "last_completed": None, "last_error": None}
    if latest_error and (not latest_success or latest_error > latest_success) and (not latest_start or latest_error >= latest_start):
        state = "error"
    elif latest_start and (not latest_terminal or latest_start > latest_terminal):
        state = "incomplete"
    elif latest_success and (not latest_start or latest_success >= latest_start):
        state = "success"
    else:
        state = "unknown"
    return {
        "state": state,
        "last_started": latest_start.isoformat(timespec="seconds") if latest_start else None,
        "last_completed": latest_success.isoformat(timespec="seconds") if latest_success else None,
        "last_error": latest_error.isoformat(timespec="seconds") if latest_error else None,
    }


def _backup_status(path: Path) -> dict:
    try:
        return parse_backup_log(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {"state": "unavailable", "last_started": None, "last_completed": None, "last_error": None}



def _read_health_check(data_dir: Path, now: datetime | None = None) -> dict:
    """Lee apps_status.json (escrito por check_apps.sh) como health_check.

    Solo lectura. stale = True si la última actualización tiene más de 2 h
    (o no se puede determinar). Si el archivo no existe o no es JSON válido,
    available = False y stale = True.
    """
    empty = {
        "available": False,
        "overall_ok": False,
        "stale": True,
        "updated_at": None,
        "panel_8766": None,
        "backend_8765": None,
        "webdav_8080": None,
        "apps": [],
        "repairs": [],
    }
    try:
        raw = json.loads((data_dir / "apps_status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty
    if not isinstance(raw, dict):
        return empty
    updated_at = raw.get("updated_at")
    stamp = _parse_status_timestamp(updated_at) if isinstance(updated_at, str) else None
    local_now = now or datetime.now().astimezone()
    if local_now.tzinfo is None:
        local_now = local_now.astimezone()
    stale = True if stamp is None else (local_now - stamp) > timedelta(hours=2)
    apps = raw.get("apps")
    repairs = raw.get("repairs")
    return {
        "available": True,
        "overall_ok": bool(raw.get("overall_ok", False)),
        "stale": stale,
        "updated_at": updated_at if isinstance(updated_at, str) else None,
        "panel_8766": raw.get("panel_8766"),
        "backend_8765": raw.get("backend_8765"),
        "webdav_8080": raw.get("webdav_8080"),
        "apps": apps if isinstance(apps, list) else [],
        "repairs": repairs if isinstance(repairs, list) else [],
    }


def _build_health_warning(health: dict) -> str | None:
    """Aviso legible a partir de health_check; None si todo está al día."""
    if not health.get("available"):
        return (
            "Chequeo de salud no disponible: no se encontró apps_status.json. "
            "Revisa que el cron horario de check_apps.sh esté activo."
        )
    if health.get("stale"):
        return (
            "Chequeo de salud obsoleto: última actualización "
            f"{health.get('updated_at') or 'desconocida'} (más de 2 h). "
            "Revisa el cron horario de check_apps.sh."
        )
    if health.get("overall_ok"):
        return None
    failing = []
    for key, label in (
        ("panel_8766", "panel 8766"),
        ("backend_8765", "backend 8765"),
        ("webdav_8080", "WebDAV 8080"),
    ):
        detail = health.get(key)
        if isinstance(detail, dict) and not detail.get("ok"):
            failing.append(f"{label} (HTTP {detail.get('http_code')})")
    for app in health.get("apps") or []:
        if isinstance(app, dict) and not app.get("http_ok"):
            failing.append(f"app {app.get('name')} (HTTP {app.get('http_code')})")
    detail_text = ", ".join(failing) if failing else "algún servicio"
    return f"Chequeo de salud con fallos: {detail_text}. Revisa apps_check.log."


def _apps_status(projects_root: Path) -> list[dict]:
    """Apps estáticas en ~/servidor/proyectos: existe index.html y responde por nginx.

    Solo lectura; nunca reinicia nada. Si la carpeta no existe, lista vacía.
    """
    try:
        entries = sorted(projects_root.iterdir(), key=lambda item: item.name)
    except OSError:
        entries = []
    apps = []
    for entry in entries:
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        has_index = (entry / "index.html").is_file()
        http_ok, http_code = _http_check(f"https://127.0.0.1:8766/apps/{entry.name}/")
        # Las apps estan tras el login del panel: sin sesion nginx devuelve
        # 302 a /login. Ese 302 ES la respuesta sana (protegida); el 200
        # solo lo ve quien inicio sesion.
        if has_index and http_ok and http_code == 302:
            state = "ok"
        elif has_index:
            state = "sin_respuesta_http"
        else:
            state = "sin_index"
        apps.append(
            {
                "name": entry.name,
                "has_index": has_index,
                "http_code": http_code,
                "http_ok": bool(http_ok and http_code == 302),
                "state": state,
                "url": f"/apps/{entry.name}/",
            }
        )
    return apps


def collect_status(server_root: Path, shared_root: Path, backup_log: Path) -> dict:
    crond_state = _process_state("crond")
    cron_tasks, cron_source = _read_crontab()
    for task in cron_tasks:
        task["state"] = "scheduled" if crond_state == "active" else "paused"

    backup_status = _backup_status(backup_log)
    backup_task = next(
        (task for task in cron_tasks if task["name"] == "Respaldo del servidor"),
        None,
    )
    backup_status["schedule"] = _backup_schedule_status(
        backup_task,
        backup_status,
        crond_state,
    )

    backend_ok, _backend_code = _http_check("http://127.0.0.1:8765/")
    backend_state = "active" if backend_ok else "inactive"
    nginx_panel = _nginx_panel_status(backend_ok)
    panel_warning = None
    if backend_ok and nginx_panel["state"] != "active":
        panel_warning = (
            "El panel HTTPS (nginx) no responde, pero el backend sigue activo. "
            "Reinicia control-center-https en Termux con: "
            "SVDIR=$PREFIX/var/service sv restart control-center-https"
        )

    health_check = _read_health_check(server_root / "control-center-data")
    health_warning = _build_health_warning(health_check)

    return {
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "device_uptime_seconds": _read_device_uptime(),
        "load_average": _read_load_average(),
        "temperature": _read_temperature(),
        "memory": _read_memory(),
        "application_uptime_seconds": max(0, int(time.monotonic() - APP_STARTED_MONOTONIC)),
        "storage": [
            _storage(server_root, "Servidor privado"),
            _storage(shared_root, "Almacenamiento compartido"),
        ],
        "services": [
            {"id": "control-center", "label": "Control Center", "state": backend_state},
            nginx_panel,
            {"id": "sshd", "label": "SSH", "state": _process_state("sshd")},
            {"id": "crond", "label": "Cron", "state": crond_state},
        ],
        "https_panel": nginx_panel,
        "panel_warning": panel_warning,
        "health_check": health_check,
        "health_warning": health_warning,
        "backup": backup_status,
        "cron": {"source": cron_source, "tasks": cron_tasks},
        "apps": _apps_status(server_root / "proyectos"),
    }

"""Managed cron tasks and a narrow, explicit crond control surface."""

import os
import re
import shutil
import signal
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from flask import Blueprint, current_app, jsonify, redirect, render_template, request, session, url_for

from .backup import _backup_process_state, _validated_script_path
from .db import audit, get_db
from .status import _cron_next_run, _cron_schedule_label, _process_state


scheduler_bp = Blueprint("scheduler", __name__)
_cron_lock = threading.Lock()
_service_lock = threading.Lock()
MARKER_RE = re.compile(r"#\s*CONTROL_CENTER_ID=([a-f0-9-]{36})\s*$")
DAY_NAMES = {"0": "domingo", "1": "lunes", "2": "martes", "3": "miércoles", "4": "jueves", "5": "viernes", "6": "sábado"}


class SchedulerError(Exception):
    pass


def _crontab_command() -> str:
    command = shutil.which("crontab")
    if not command:
        raise SchedulerError("crontab no está disponible.")
    return command


def _read_crontab() -> tuple[list[str], str]:
    command = _crontab_command()
    try:
        result = subprocess.run(
            [command, "-l"], capture_output=True, text=True, timeout=8, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SchedulerError("No se pudo consultar el crontab.") from exc
    if result.returncode == 0:
        raw = result.stdout
    elif result.returncode == 1 and "no crontab" in (result.stdout + result.stderr).lower():
        raw = ""
    else:
        raise SchedulerError("crontab devolvió un error al leerse.")
    return raw.splitlines(), raw


def _install_crontab(raw: str) -> None:
    command = _crontab_command()
    try:
        result = subprocess.run(
            [command, "-"], input=raw, capture_output=True, text=True, timeout=8, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SchedulerError("No se pudo instalar la copia actualizada del crontab.") from exc
    if result.returncode != 0:
        raise SchedulerError("crontab rechazó la actualización; no se registró la tarea.")


def _backup_crontab(raw: str) -> Path:
    database = Path(current_app.config["DATABASE"])
    backup_dir = database.parent / "crontab-backups"
    backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(backup_dir, 0o700)
    except OSError:
        pass
    stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    path = backup_dir / f"crontab-{stamp}-{uuid.uuid4().hex[:8]}.txt"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as backup_file:
        backup_file.write(raw)
    return path


def _schedule_from_form() -> tuple[list[str], str]:
    frequency = request.form.get("frequency", "")
    try:
        hour = int(request.form.get("hour", ""))
        minute = int(request.form.get("minute", ""))
    except ValueError as exc:
        raise ValueError("La hora no es válida.") from exc
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("La hora debe estar entre 00:00 y 23:59.")
    if frequency == "daily":
        weekday = "*"
        label = f"Cada día a las {hour:02d}:{minute:02d}"
    elif frequency == "weekly":
        weekday = request.form.get("weekday", "")
        if weekday not in DAY_NAMES:
            raise ValueError("El día seleccionado no es válido.")
        label = f"Cada {DAY_NAMES[weekday]} a las {hour:02d}:{minute:02d}"
    else:
        raise ValueError("Selecciona una frecuencia permitida.")
    return [str(minute), str(hour), "*", "*", weekday], label


def _task_entries(lines: list[str], managed_rows: dict[str, object], crond_state: str) -> list[dict]:
    tasks = []
    script_name = "respaldo.sh"
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("@"):
            continue
        fields = stripped.split()
        if len(fields) < 6:
            continue
        schedule = fields[:5]
        command_name = Path(fields[5]).name
        marker = MARKER_RE.search(stripped)
        task_id = marker.group(1) if marker else None
        record = managed_rows.get(task_id) if task_id else None
        if command_name == script_name:
            name = "Respaldo del servidor"
        else:
            name = command_name[:80]
        task = {
            "task_id": task_id if record else None,
            "name": name,
            "schedule": " ".join(schedule),
            "frequency": _cron_schedule_label(schedule),
            "next_run": _cron_next_run(schedule),
            "state": "scheduled" if crond_state == "active" else "paused",
            "managed": record is not None,
        }
        tasks.append(task)
    return tasks


def _audit_task(actor: str, operation: str, result: str, detail: str = "") -> None:
    db = get_db()
    audit(db, actor, operation, result, detail)
    db.commit()


def _restore_crontab(original: str) -> bool:
    try:
        _install_crontab(original)
    except SchedulerError:
        return False
    return True


@scheduler_bp.before_request
def require_login_for_scheduler_routes():
    if session.get("user_id"):
        return None
    if request.path.startswith("/api/"):
        return jsonify({"error": "autenticacion_requerida"}), 401
    return redirect(url_for("auth.login"))


@scheduler_bp.get("/tasks")
def task_manager_page():
    return render_template("tasks.html", username=session.get("username", "admin"))


@scheduler_bp.get("/api/tasks")
def get_tasks():
    try:
        lines, _raw = _read_crontab()
    except SchedulerError as exc:
        return jsonify({"error": str(exc)}), 503
    db = get_db()
    managed_rows = {row["task_id"]: row for row in db.execute("SELECT * FROM managed_tasks").fetchall()}
    crond_state = _process_state("crond")
    return jsonify(
        {
            "crond_state": crond_state,
            "tasks": _task_entries(lines, managed_rows, crond_state),
            "managed_count": len(managed_rows),
        }
    )


@scheduler_bp.post("/api/tasks")
def add_task():
    actor = session.get("username", "admin")
    try:
        schedule, label = _schedule_from_form()
        script = _validated_script_path()
    except ValueError as exc:
        _audit_task(actor, "add_task", "invalid", str(exc))
        return jsonify({"error": str(exc)}), 400
    except OSError:
        _audit_task(actor, "add_task", "unavailable", "backup_script")
        return jsonify({"error": "El script de respaldo no está disponible."}), 503

    with _cron_lock:
        try:
            lines, original = _read_crontab()
            schedule_text = " ".join(schedule)
            for line in lines:
                fields = line.strip().split()
                if len(fields) >= 6 and fields[:5] == schedule and Path(fields[5]).name == "respaldo.sh":
                    _audit_task(actor, "add_task", "duplicate", schedule_text)
                    return jsonify({"error": "Ya existe una tarea de respaldo con ese horario."}), 409
            task_id = str(uuid.uuid4())
            cron_line = f"{schedule_text} {script} # CONTROL_CENTER_ID={task_id}"
            new_lines = lines + [cron_line]
            updated = "\n".join(new_lines) + "\n"
            _backup_crontab(original)
            _install_crontab(updated)
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO managed_tasks (task_id, name, task_type, schedule, created_at, actor) VALUES (?, ?, ?, ?, ?, ?)",
                    (task_id, "Respaldo del servidor", "backup", schedule_text, int(time.time()), actor),
                )
                audit(db, actor, "add_task", "success", f"task_id={task_id}; {schedule_text}")
                db.commit()
            except Exception:
                db.rollback()
                if not _restore_crontab(original):
                    raise SchedulerError("La base de datos falló y no se pudo restaurar el crontab; usa la copia privada de respaldo para recuperarlo.")
                raise
            return jsonify({"ok": True, "task_id": task_id, "frequency": label}), 201
        except SchedulerError as exc:
            _audit_task(actor, "add_task", "error", str(exc))
            return jsonify({"error": str(exc)}), 503
        except OSError:
            _audit_task(actor, "add_task", "error", "backup_or_install")
            return jsonify({"error": "No se pudo guardar la copia de seguridad del crontab."}), 500


@scheduler_bp.post("/api/tasks/<task_id>/delete")
def delete_task(task_id: str):
    actor = session.get("username", "admin")
    try:
        task_id = str(uuid.UUID(task_id))
    except ValueError:
        return jsonify({"error": "Identificador de tarea no válido."}), 400

    with _cron_lock:
        db = get_db()
        managed = db.execute("SELECT * FROM managed_tasks WHERE task_id = ?", (task_id,)).fetchone()
        if managed is None:
            return jsonify({"error": "La tarea no está administrada por Control Center."}), 404
        try:
            lines, original = _read_crontab()
            marker = f"CONTROL_CENTER_ID={task_id}"
            matches = [line for line in lines if (match := MARKER_RE.search(line)) and match.group(1) == task_id]
            if len(matches) != 1:
                _audit_task(actor, "delete_task", "not_found", f"task_id={task_id}")
                return jsonify({"error": "No se encontró exactamente una entrada administrada; no se cambió el crontab."}), 409
            updated_lines = [
                line
                for line in lines
                if not ((match := MARKER_RE.search(line)) and match.group(1) == task_id)
            ]
            updated = "\n".join(updated_lines) + ("\n" if updated_lines else "")
            _backup_crontab(original)
            _install_crontab(updated)
            try:
                db.execute("DELETE FROM managed_tasks WHERE task_id = ?", (task_id,))
                audit(db, actor, "delete_task", "success", f"task_id={task_id}")
                db.commit()
            except Exception:
                db.rollback()
                if not _restore_crontab(original):
                    raise SchedulerError("La base de datos falló y no se pudo restaurar el crontab; usa la copia privada de respaldo para recuperarlo.")
                raise
            return jsonify({"ok": True})
        except SchedulerError as exc:
            _audit_task(actor, "delete_task", "error", str(exc))
            return jsonify({"error": str(exc)}), 503
        except OSError:
            _audit_task(actor, "delete_task", "error", "backup_or_install")
            return jsonify({"error": "No se pudo actualizar el crontab."}), 500


def _crond_pids() -> list[int] | None:
    pgrep = shutil.which("pgrep")
    if not pgrep:
        return None
    try:
        result = subprocess.run([pgrep, "-x", "crond"], capture_output=True, text=True, timeout=3, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode == 1:
        return []
    if result.returncode != 0:
        return None
    try:
        return [int(value) for value in result.stdout.split()]
    except ValueError:
        return None


def _terminate_crond() -> bool:
    pids = _crond_pids()
    if pids is None:
        return False
    for pid in pids:
        try:
            comm = Path(f"/proc/{pid}/comm").read_text(encoding="ascii").strip()
            if comm != "crond":
                continue
            os.kill(pid, signal.SIGTERM)
        except (OSError, UnicodeError):
            continue
    return True


def _crond_service_dir() -> Path:
    """Ruta de runit usada por termux-services para crond."""
    prefix = Path(os.environ.get("PREFIX", "/data/data/com.termux/files/usr"))
    return prefix / "var" / "service" / "crond"


def _crond_is_supervised() -> bool:
    service = _crond_service_dir()
    return service.exists() or service.is_symlink()


def _runit_crond_action(action: str) -> bool:
    """Controla crond con runit para que runsv no lo reinicie al detenerlo."""
    if action not in {"up", "down"}:
        return False
    service_dir = _crond_service_dir()
    if not (service_dir.exists() or service_dir.is_symlink()):
        return False
    prefix = service_dir.parents[2]
    sv = shutil.which("sv") or str(prefix / "bin" / "sv")
    if not Path(sv).is_file():
        return False
    env = os.environ.copy()
    env["PREFIX"] = str(prefix)
    env["SVDIR"] = str(service_dir.parent)
    env["PATH"] = f"{prefix / 'bin'}:{env.get('PATH', '')}"
    try:
        result = subprocess.run(
            [sv, action, "crond"],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def _wait_for_state(expected: str, timeout: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _process_state("crond") == expected:
            return True
        time.sleep(0.2)
    return _process_state("crond") == expected


@scheduler_bp.post("/api/services/crond/<action>")
def control_crond(action: str):
    actor = session.get("username", "admin")
    if action not in {"start", "stop"}:
        return jsonify({"error": "Acción de servicio no permitida."}), 400
    with _service_lock:
        state = _process_state("crond")
        if action == "start":
            if state == "active":
                return jsonify({"state": "active", "message": "Cron ya está activo."}), 200
            if state == "unknown":
                _audit_task(actor, "service_crond_start", "blocked_unknown_process_state")
                return jsonify({"error": "No se pudo verificar el estado de cron."}), 503
            backup_state = _backup_process_state()
            if backup_state != "inactive":
                result = "blocked_backup_active" if backup_state == "active" else "blocked_unknown_backup_state"
                _audit_task(actor, "service_crond_start", result)
                message = "No se inició cron porque rclone está ejecutándose." if backup_state == "active" else "No se inició cron porque no se pudo comprobar rclone."
                return jsonify({"error": message}), 409
            if _crond_is_supervised():
                active = _runit_crond_action("up") and _wait_for_state("active")
            else:
                executable = shutil.which("crond")
                if not executable:
                    _audit_task(actor, "service_crond_start", "unavailable")
                    return jsonify({"error": "crond no está instalado."}), 503
                try:
                    subprocess.Popen(
                        [executable],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        close_fds=True,
                        start_new_session=True,
                    )
                    active = _wait_for_state("active")
                except OSError:
                    active = False
            result = "success" if active else "error"
            _audit_task(actor, "service_crond_start", result)
            if active:
                return jsonify({"state": "active"}), 200
            return jsonify({"error": "No se pudo confirmar el inicio de cron."}), 500

        if state == "unknown":
            _audit_task(actor, "service_crond_stop", "blocked_unknown_process_state")
            return jsonify({"error": "No se pudo verificar el estado de cron."}), 503
        if state != "active":
            return jsonify({"state": state, "message": "Cron no está activo."}), 200
        backup_state = _backup_process_state()
        if backup_state != "inactive":
            result = "blocked_backup_active" if backup_state == "active" else "blocked_unknown_backup_state"
            _audit_task(actor, "service_crond_stop", result)
            message = "No se detuvo cron porque rclone está ejecutándose." if backup_state == "active" else "No se detuvo cron porque no se pudo comprobar rclone."
            return jsonify({"error": message}), 409
        if _crond_is_supervised():
            stopped = _runit_crond_action("down") and _wait_for_state("inactive")
        else:
            stopped = _terminate_crond() and _wait_for_state("inactive")
        result = "success" if stopped else "error"
        _audit_task(actor, "service_crond_stop", result)
        if stopped:
            return jsonify({"state": "inactive"}), 200
        return jsonify({"error": "No se pudo confirmar la detención de cron."}), 500

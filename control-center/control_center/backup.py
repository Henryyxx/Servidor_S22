"""Safe manual execution and history for the existing backup script."""

import os
import shutil
import signal
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from flask import Blueprint, current_app, jsonify, session

from .db import audit, get_db


backup_bp = Blueprint("backup", __name__)
MAX_RUNTIME_SECONDS = 2 * 60 * 60
MAX_LOG_BYTES = 2 * 1024 * 1024
MAX_OUTPUT_CHARS = 5000
_worker_lock = threading.Lock()
_workers: dict[int, threading.Thread] = {}


def _script_path() -> Path:
    configured = current_app.config.get("BACKUP_SCRIPT_PATH")
    return Path(configured) if configured else Path.home() / "servidor" / "scripts" / "respaldo.sh"


def _validated_script_path(path: Path | None = None) -> Path:
    path = path or _script_path()
    if path.is_symlink():
        raise PermissionError("No se ejecutan enlaces simbólicos como script de respaldo.")
    script = path.resolve(strict=True)
    if not script.is_file() or not os.access(script, os.X_OK):
        raise PermissionError("El script de respaldo no existe o no es ejecutable.")
    return script


def _log_path() -> Path:
    configured = current_app.config.get("BACKUP_LOG_PATH")
    return Path(configured) if configured else Path.home() / "servidor" / "scripts" / "respaldo.log"


def _read_log_tail(path: Path) -> str:
    try:
        with path.open("rb") as log_file:
            log_file.seek(0, os.SEEK_END)
            size = log_file.tell()
            log_file.seek(max(0, size - MAX_LOG_BYTES), os.SEEK_SET)
            return log_file.read(MAX_LOG_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _backup_process_state() -> str:
    try:
        # No validar que el archivo todavía exista aquí: tras reiniciar la
        # aplicación puede quedar un respaldo desacoplado que sigue corriendo.
        # La ruta absoluta también permite reconocerlo mientras se recupera
        # el registro de ejecuciones antiguas.
        script = _script_path().expanduser().resolve(strict=False)
        expected = os.fsencode(str(script))
        readable_process = False
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                argv = (entry / "cmdline").read_bytes().split(b"\0")
            except OSError:
                continue
            if not argv or argv == [b""]:
                continue
            readable_process = True
            if expected in argv:
                return "active"
    except (OSError, RuntimeError):
        return "unknown"
    return "inactive" if readable_process else "unknown"


def parse_backup_history(text: str, limit: int = 20) -> list[dict]:
    runs = []
    current = None
    for line in text.splitlines():
        stamp = None
        if line.startswith("[") and "]" in line:
            raw_stamp = line[1:line.find("]")]
            try:
                stamp = datetime.strptime(raw_stamp, "%Y-%m-%d %H:%M:%S").astimezone().isoformat(timespec="seconds")
            except ValueError:
                stamp = None
        lower = line.lower()
        message = lower.partition("]")[2].strip() if "]" in lower else lower
        # El respaldo del Control Center es una fase interna y escribe
        # "Iniciando respaldo cifrado...". Solo el marcador exacto abre una
        # ejecución nueva del respaldo general.
        if message == "iniciando respaldo":
            if current is not None:
                runs.append(current)
            current = {"started_at": stamp, "finished_at": None, "status": "incomplete", "errors": []}
            continue
        if current is None:
            continue
        if "respaldo completado correctamente" in lower:
            current["status"] = "success"
            current["finished_at"] = stamp
        elif "error:" in lower or "falló el respaldo" in lower:
            current["status"] = "error"
            current["errors"].append(line[-500:])
            current["finished_at"] = stamp
        elif "respaldando:" in lower:
            current["step"] = line[-200:]
    if current is not None:
        runs.append(current)
    return list(reversed(runs[-limit:]))


def _audit(actor: str, operation: str, result: str, detail: str = "") -> None:
    db = get_db()
    audit(db, actor, operation, result, detail)
    db.commit()


def _audit_attempt(actor: str, result: str, detail: str = "") -> None:
    try:
        _audit(actor, "backup_manual", result, detail)
    except Exception:
        pass


def _recover_stale_runs(db) -> None:
    now = int(time.time())
    changed = False
    for row in db.execute("SELECT id FROM backup_runs WHERE status = 'running'").fetchall():
        worker = _workers.get(row["id"])
        if worker is not None and worker.is_alive():
            continue
        # Un reinicio de Waitress puede dejar vivo el script del respaldo
        # aunque el hilo worker haya desaparecido. No marques esa ejecución
        # como interrumpida ni permitas iniciar otra hasta que termine.
        process_state = _backup_process_state()
        if process_state != "inactive":
            continue
        if worker is None or not worker.is_alive():
            db.execute(
                "UPDATE backup_runs SET status = 'interrupted', finished_at = ?, error = ? WHERE id = ? AND status = 'running'",
                (now, "La aplicación se reinició o perdió el proceso de respaldo.", row["id"]),
            )
            changed = True
    if changed:
        db.commit()


def _tail_errors(log_text: str) -> str:
    lines = log_text.splitlines()
    starts = [index for index, line in enumerate(lines) if "iniciando respaldo" in line.lower()]
    recent_lines = lines[starts[-1]:] if starts else lines[-50:]
    selected = [line for line in recent_lines if "error" in line.lower() or "falló" in line.lower()]
    if selected:
        return "\n".join(selected[-20:])[-MAX_OUTPUT_CHARS:]
    return ""


def _backup_worker(app, run_id: int, actor: str, script_path: Path, log_path: Path) -> None:
    exit_code = None
    status = "error"
    error = ""
    try:
        script = _validated_script_path(script_path)
        process = subprocess.Popen(
            [str(script)],
            cwd=str(Path.home()),
            env=os.environ.copy(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,
        )
        try:
            exit_code = process.wait(timeout=MAX_RUNTIME_SECONDS)
            status = "success" if exit_code == 0 else "error"
            if exit_code != 0:
                error = "El script terminó con un código distinto de cero."
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except OSError:
                process.terminate()
            try:
                exit_code = process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except OSError:
                    process.kill()
                exit_code = process.wait()
            status = "timeout"
            error = "El respaldo excedió el límite de dos horas y se detuvo."
    except Exception as exc:
        status = "error"
        error = str(exc)[:1000]

    log_text = _read_log_tail(log_path)
    output_tail = _tail_errors(log_text)
    if status == "error" and not output_tail:
        output_tail = error
    now = int(time.time())
    try:
        with app.app_context():
            db = get_db()
            db.execute(
                "UPDATE backup_runs SET finished_at = ?, status = ?, exit_code = ?, error = ?, output_tail = ? WHERE id = ?",
                (now, status, exit_code, error[:1000], output_tail[:MAX_OUTPUT_CHARS], run_id),
            )
            audit(db, actor, "backup_manual", status, f"run_id={run_id}; exit_code={exit_code}")
            db.commit()
    finally:
        with _worker_lock:
            _workers.pop(run_id, None)


def _launch_worker(app, run_id: int, actor: str, script_path: Path, log_path: Path) -> None:
    worker = threading.Thread(
        target=_backup_worker,
        args=(app, run_id, actor, script_path, log_path),
        name=f"control-center-backup-{run_id}",
        daemon=True,
    )
    _workers[run_id] = worker
    worker.start()


@backup_bp.before_request
def require_login_for_backup_routes():
    if session.get("user_id"):
        return None
    return jsonify({"error": "autenticacion_requerida"}), 401


@backup_bp.get("/api/backup/history")
def backup_history():
    db = get_db()
    with _worker_lock:
        _recover_stale_runs(db)
    log_runs = parse_backup_history(_read_log_tail(_log_path()))
    manual_runs = [
        {
            "id": row["id"],
            "actor": row["actor"],
            "started_at": datetime.fromtimestamp(row["started_at"]).astimezone().isoformat(timespec="seconds"),
            "finished_at": datetime.fromtimestamp(row["finished_at"]).astimezone().isoformat(timespec="seconds") if row["finished_at"] else None,
            "status": row["status"],
            "exit_code": row["exit_code"],
            "error": row["error"],
            "output_tail": row["output_tail"],
        }
        for row in db.execute("SELECT * FROM backup_runs ORDER BY started_at DESC LIMIT 20").fetchall()
    ]
    try:
        _validated_script_path()
        available = True
    except OSError:
        available = False
    return jsonify({"script_available": available, "log_history": log_runs, "manual_runs": manual_runs})


@backup_bp.get("/api/backup/runs/<int:run_id>")
def backup_run_status(run_id: int):
    db = get_db()
    with _worker_lock:
        _recover_stale_runs(db)
    row = db.execute("SELECT * FROM backup_runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        return jsonify({"error": "respaldo_no_encontrado"}), 404
    return jsonify(
        {
            "id": row["id"],
            "status": row["status"],
            "started_at": datetime.fromtimestamp(row["started_at"]).astimezone().isoformat(timespec="seconds"),
            "finished_at": datetime.fromtimestamp(row["finished_at"]).astimezone().isoformat(timespec="seconds") if row["finished_at"] else None,
            "exit_code": row["exit_code"],
            "error": row["error"],
            "output_tail": row["output_tail"],
        }
    )


@backup_bp.post("/api/backup/run")
def run_backup():
    actor = session.get("username", "admin")
    script_path = _script_path()
    log_path = _log_path()
    try:
        script_path = _validated_script_path()
    except OSError:
        _audit_attempt(actor, "unavailable")
        return jsonify({"error": "El script de respaldo no está disponible."}), 503
    process_state = _backup_process_state()
    if process_state == "active":
        _audit_attempt(actor, "blocked_active_rclone")
        return jsonify({"error": "Ya hay un proceso rclone activo; no se iniciará otro respaldo."}), 409
    if process_state == "unknown":
        _audit_attempt(actor, "blocked_unknown_process_state")
        return jsonify({"error": "No se pudo comprobar si hay otro respaldo activo; inténtalo más tarde."}), 503

    app = current_app._get_current_object()
    db = get_db()
    with _worker_lock:
        _recover_stale_runs(db)
        active = db.execute("SELECT id FROM backup_runs WHERE status = 'running' LIMIT 1").fetchone()
        if active:
            _audit(actor, "backup_manual", "blocked_already_running", f"run_id={active['id']}")
            db.commit()
            return jsonify({"error": "Ya hay un respaldo en curso.", "run_id": active["id"]}), 409
        now = int(time.time())
        cursor = db.execute(
            "INSERT INTO backup_runs (actor, started_at, status) VALUES (?, ?, 'running')",
            (actor, now),
        )
        run_id = cursor.lastrowid
        audit(db, actor, "backup_manual", "started", f"run_id={run_id}")
        db.commit()
        try:
            _launch_worker(app, run_id, actor, script_path, log_path)
        except Exception as exc:
            db.execute(
                "UPDATE backup_runs SET finished_at = ?, status = 'error', error = ? WHERE id = ?",
                (int(time.time()), str(exc)[:1000], run_id),
            )
            audit(db, actor, "backup_manual", "error", f"run_id={run_id}; launch_failed")
            db.commit()
            return jsonify({"error": "No se pudo iniciar el proceso de respaldo."}), 500
    return jsonify({"run_id": run_id, "status": "running"}), 202

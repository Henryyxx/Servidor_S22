"""Servidor MCP del S22 (Etapa 4).

Sirve en 127.0.0.1:8770 un endpoint MCP (/mcp) detras de nginx (location = /mcp
en nginx-panel.conf). Transporte Streamable HTTP, solo POST, respuestas JSON
(sin SSE ni sesiones). Atiende dos "eras" del protocolo en el mismo endpoint:

  * moderna (2026-07-28): sin handshake, cada peticion lleva _meta y cabeceras
    MCP-Protocol-Version / Mcp-Method / Mcp-Name; server/discover.
  * legada (2025-03-26 .. 2025-11-25): initialize + notifications/initialized.

Seguridad (distinta del resto de apps: los clientes MCP no tienen cookie del
panel, asi que esta ruta NO pasa por auth_request):
  * Token Bearer obligatorio, leido de un archivo 600 fuera del arbol web
    (MCP_TOKEN_FILE). Sin token configurado -> 503, nunca abierto.
  * Comparacion en tiempo constante y bloqueo tras 10 fallos / 5 min por IP.
  * Cabecera Origin: si existe y no esta en MCP_ALLOWED_ORIGINS -> 403.
  * Herramientas de lectura y de escritura por lista blanca: las de escritura
    solo ejecutan acciones fijas (scripts y servicios permitidos) y solo
    escriben archivos dentro de ~/servidor/entradas/ (nunca en scripts/, apps/
    ni en el codigo del propio servidor). Limite de 30 escrituras por hora e IP.
  * Sin ejecucion arbitraria: la PC solo admite acciones fijas de pc-exec.sh.
    Las herramientas que usan la accion "exec" (reiniciar Ollama/Open WebUI,
    procesos, reiniciar/apagar) estan DESACTIVADAS por defecto: se activan con
    MCP_ENABLE_PC_EXEC=1 una vez comprobado que pc-exec.sh acepta "exec", y
    aun asi el servidor solo envia comandos de una lista cerrada (PC_EXEC_ALLOWED).
Usa solo Flask + waitress (ya en el venv) y la libreria estandar.
"""
import base64
import hmac
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, request

log = logging.getLogger("mcp")

HOME = Path.home()
SERVIDOR = HOME / "servidor"
DATA_DIR = SERVIDOR / "control-center-data"


def _env_bool(name, default=False):
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "si", "sí", "on"}


CFG = {
    "token_file": Path(os.environ.get("MCP_TOKEN_FILE", str(DATA_DIR / "mcp.token"))),
    "enable_pc": _env_bool("MCP_ENABLE_PC", True),
    "enable_pc_exec": _env_bool("MCP_ENABLE_PC_EXEC", False),
    "allowed_origins": {o.strip() for o in os.environ.get("MCP_ALLOWED_ORIGINS", "").split(",") if o.strip()},
    "apps_status": DATA_DIR / "apps_status.json",
    "backup_log": SERVIDOR / "scripts" / "respaldo.log",
    "pc_exec": SERVIDOR / "scripts" / "pc-exec.sh",
}

# --- protocolo -------------------------------------------------------------
MODERN_VERSIONS = ["2026-07-28"]
LEGACY_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26"]
SUPPORTED_VERSIONS = MODERN_VERSIONS + LEGACY_VERSIONS
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_SERVER_INFO = "io.modelcontextprotocol/serverInfo"
SERVER_INFO = {"name": "s22-servidor", "title": "Servidor S22", "version": "1.2.1"}
INSTRUCTIONS = (
    "Servidor personal S22 (Termux). Herramientas de consulta: estado de servicios y "
    "recursos, respaldo y estado de la PC nitro5. Nuevas capacidades: gestión de archivos, "
    "reinicio de servicios, creación de notas, actualización de código, control de procesos."
)
CACHE_TTL_MS = 60_000

# --- limites ---------------------------------------------------------------
MAX_BODY = 64 * 1024
MAX_RESULT_CHARS = 60_000
FAIL_LIMIT = 10
FAIL_WINDOW = 300
STALE_SECONDS = 1800
PC_TIMEOUT = 45
PC_ACTIONS = ("check", "info", "uptime", "ps")

# --- escritura: constantes, limites y ayudantes --------------------------------
ENTRADAS_DIR = SERVIDOR / "entradas"
NOTAS_DIR = ENTRADAS_DIR / "notas"
PC_FILES_SCRIPT = SERVIDOR / "scripts" / "pc-files.sh"
WRITE_LIMIT = 30
WRITE_WINDOW = 3600
MAX_UPLOAD = 32 * 1024
RESTRICTED_PARTS = frozenset({
    "control-center-data", "backups", "certs", "tls-webdav", "scripts", "apps",
})
# Rutas/nombres que se envian a pc-files.sh: solo caracteres inocuos.
SAFE_REMOTE_PATH = re.compile(r"^[A-Za-z0-9._/-]+$")
# Unicos comandos que este servidor le envia a pc-exec.sh con la accion "exec".
PC_EXEC_ALLOWED = frozenset({
    "taskkill", "schtasks", "Invoke-WebRequest", "netstat",
    "Get-Process", "Start-Process", "shutdown",
})

_write_counts = defaultdict(deque)
_write_lock = threading.Lock()


def _arg_str(args, key, default=""):
    value = args.get(key, default)
    if not isinstance(value, str):
        raise ToolError(f"'{key}' debe ser texto")
    return value


def _ruta_permitida(ruta, base=ENTRADAS_DIR):
    """Valida una ruta relativa y devuelve su ruta real dentro de `base`.

    Rechaza rutas absolutas, `..`, `~`, barras invertidas, symlinks que salgan de
    la base, componentes ocultos (.git, .ssh...) y carpetas restringidas.
    """
    if not isinstance(ruta, str) or not ruta.strip():
        raise ToolError("Ruta inválida")
    if "\x00" in ruta or "\\" in ruta or ruta.startswith(("/", "~")) or ".." in ruta:
        raise ToolError("Ruta prohibida (absoluta, con .. o caracteres no permitidos)")
    base_real = base.resolve()
    resolved = (base_real / ruta).resolve()
    if resolved == base_real or not resolved.is_relative_to(base_real):
        raise ToolError("Ruta fuera de la carpeta permitida (~/servidor/entradas/)")
    for part in resolved.relative_to(base_real).parts:
        if part.startswith(".") or part in RESTRICTED_PARTS:
            raise ToolError("Ruta prohibida (carpeta oculta o restringida)")
    return resolved


def _reserve_write(ip):
    """Reserva una escritura para `ip`; False si superó el límite por hora.

    Comprobar y registrar ocurre bajo un mismo lock (sin carreras entre hilos).
    """
    now = time.time()
    with _write_lock:
        if len(_write_counts) > 1000:
            for key in list(_write_counts):
                _prune(_write_counts[key], now, WRITE_WINDOW)
                if not _write_counts[key]:
                    del _write_counts[key]
        queue = _write_counts[ip]
        _prune(queue, now, WRITE_WINDOW)
        if len(queue) >= WRITE_LIMIT:
            return False
        queue.append(now)
        return True


def _run_pc_script(script, argv, label):
    """Ejecuta `sh script argv...` con un solo hilo a la vez contra la PC."""
    if not CFG["enable_pc"]:
        raise ToolError("Las herramientas de la PC están deshabilitadas (MCP_ENABLE_PC=0).")
    if not script.is_file():
        raise ToolError(f"No existe {script.name}.")
    if not _pc_lock.acquire(blocking=False):
        raise PcBusyError("Ya hay una consulta a la PC en curso; reintenta en unos segundos.")
    try:
        proc = subprocess.run(
            ["sh", str(script), *argv],
            capture_output=True, text=True, errors="replace",
            timeout=PC_TIMEOUT, stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        raise ToolError(f"La PC no respondió en {PC_TIMEOUT} s (¿apagada o sin Tailscale?).")
    except OSError:
        raise ToolError(f"No se pudo ejecutar {script.name}.")
    finally:
        _pc_lock.release()
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()[:8000]
    if proc.returncode != 0:
        raise ToolError(f"{script.name} {label} falló (código {proc.returncode}):\n{output}")
    return output


def _pc_run(action, args=None):
    """pc-exec.sh con la accion "exec": solo comandos de PC_EXEC_ALLOWED y solo si
    MCP_ENABLE_PC_EXEC está activo."""
    args = [str(a) for a in (args or [])]
    if action != "exec":
        raise ToolError("Acción de PC no permitida.")
    if not CFG["enable_pc_exec"]:
        raise ToolError("Las acciones 'exec' de la PC están deshabilitadas (MCP_ENABLE_PC_EXEC=0).")
    if not args or args[0] not in PC_EXEC_ALLOWED:
        raise ToolError("Comando de PC no permitido.")
    return _run_pc_script(CFG["pc_exec"], [action, *args], action)


def _pc_files_run(action, src=None, dst=None):
    """pc-files.sh: solo la acción `put` (copiar un archivo local a ServidorPC/)."""
    if action != "put":
        raise ToolError("Acción de archivos de PC no permitida.")
    argv = [action] + [a for a in (src, dst) if a]
    return _run_pc_script(PC_FILES_SCRIPT, argv, action)


WRITE_TOOLS = frozenset({
    "hacer_respaldo", "rechequear_apps", "reiniciar_panel",
    "reiniciar_webdav", "limpiar_temporales", "crear_nota",
    "subir_archivo", "crear_editar_archivo", "iniciar_detener_servicio",
    "actualizar_codigo_github", "reiniciar_ollama", "reiniciar_openwebui",
    "reiniciar_pc", "apagar_pc", "cancelar_apagado",
})
# Herramientas que dependen de la accion "exec" de pc-exec.sh (ocultas por defecto).
PC_EXEC_TOOLS = frozenset({
    "reiniciar_ollama", "reiniciar_openwebui", "ver_procesos",
    "reiniciar_pc", "apagar_pc", "cancelar_apagado",
})

SVDIR = Path("/data/data/com.termux/files/usr/var/service")


def _sv(*args, timeout=60):
    """Ejecuta `sv` con SVDIR fijado (el servicio MCP no lo trae en el entorno)."""
    env = dict(os.environ)
    env["SVDIR"] = str(SVDIR)
    try:
        proc = subprocess.run(
            ["sv", *args],
            capture_output=True, text=True, errors="replace",
            timeout=timeout, stdin=subprocess.DEVNULL, env=env,
        )
    except subprocess.TimeoutExpired:
        raise ToolError("sv tardó demasiado.")
    except OSError:
        raise ToolError("No se pudo ejecutar sv.")
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()[:8000]
    if proc.returncode != 0:
        raise ToolError(f"sv {' '.join(args)} falló (código {proc.returncode}):\n{output}")
    return output

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_BODY


class ToolError(Exception):
    """Error de ejecucion de herramienta (se devuelve con isError=true)."""


class PcBusyError(ToolError):
    """Ya hay otra operacion contra la PC en curso."""


class RpcError(Exception):
    def __init__(self, code, message, status=200, data=None):
        super().__init__(message)
        self.code, self.message, self.status, self.data = code, message, status, data


# --- autenticacion ---------------------------------------------------------
_token_cache = {"key": None, "value": ""}
_fails = defaultdict(deque)
_fails_lock = threading.Lock()


def _load_token():
    path = CFG["token_file"]
    try:
        st = path.stat()
    except OSError:
        return ""
    key = (st.st_mtime_ns, st.st_size)
    if _token_cache["key"] != key:
        try:
            value = path.read_text(encoding="utf-8").strip()
        except OSError:
            value = ""
        if st.st_mode & 0o077:
            log.warning("%s es legible por otros usuarios; chmod 600", path)
        if len(value) < 32:
            log.warning("el token de %s tiene menos de 32 caracteres: se ignora", path)
            value = ""
        _token_cache.update(key=key, value=value)
    return _token_cache["value"]


def _client_ip():
    remote = request.remote_addr or "?"
    if remote in ("127.0.0.1", "::1"):
        # nginx sobrescribe X-Forwarded-For con $remote_addr (no se acumula).
        fwd = request.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
        return fwd or remote
    return remote


def _prune(queue, now, window):
    while queue and now - queue[0] > window:
        queue.popleft()


def _is_blocked(ip):
    now = time.time()
    with _fails_lock:
        if len(_fails) > 500:
            for key in list(_fails):
                _prune(_fails[key], now, FAIL_WINDOW)
                if not _fails[key]:
                    del _fails[key]
        queue = _fails[ip]
        _prune(queue, now, FAIL_WINDOW)
        return len(queue) >= FAIL_LIMIT


def _register_fail(ip):
    with _fails_lock:
        _fails[ip].append(time.time())


def _plain(status, message, **headers):
    resp = jsonify({"error": message})
    resp.status_code = status
    for key, value in headers.items():
        resp.headers[key.replace("_", "-")] = value
    return resp


def _check_origin():
    origin = request.headers.get("Origin")
    if origin is not None and origin not in CFG["allowed_origins"]:
        return _plain(403, "Origin no permitido")
    return None


def _check_auth():
    ip = _client_ip()
    if _is_blocked(ip):
        return _plain(429, "Demasiados intentos fallidos", Retry_After=str(FAIL_WINDOW))
    token = _load_token()
    if not token:
        return _plain(503, "MCP sin token configurado (MCP_TOKEN_FILE)")
    scheme, _, supplied = request.headers.get("Authorization", "").partition(" ")
    ok = scheme.lower() == "bearer" and hmac.compare_digest(supplied.strip().encode(), token.encode())
    if not ok:
        _register_fail(ip)
        return _plain(401, "No autorizado", WWW_Authenticate="Bearer")
    return None


# --- utilidades JSON-RPC -----------------------------------------------------
def _rpc_result(req_id, result, status=200):
    resp = jsonify({"jsonrpc": "2.0", "id": req_id, "result": result})
    resp.status_code = status
    return resp


def _rpc_error(req_id, code, message, status=200, data=None):
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    resp = jsonify({"jsonrpc": "2.0", "id": req_id, "error": error})
    resp.status_code = status
    return resp


def _decode_header(value):
    """Decodifica el centinela =?base64?...?= de Mcp-Name; None si es invalido."""
    if value.startswith("=?base64?") and value.endswith("?="):
        try:
            return base64.b64decode(value[9:-2], validate=True).decode("utf-8")
        except Exception:  # noqa: BLE001
            return None
    return value


def _header_mismatch(req_id, detail):
    return _rpc_error(req_id, -32020, "Header mismatch: " + detail, status=400)


def _validate_modern(req_id, method, params, meta):
    version = meta.get(META_VERSION)
    if version not in MODERN_VERSIONS:
        return _rpc_error(
            req_id, -32022, "Unsupported protocol version", status=400,
            data={"supported": SUPPORTED_VERSIONS, "requested": str(version)},
        )
    if request.headers.get("MCP-Protocol-Version") != version:
        return _header_mismatch(req_id, "MCP-Protocol-Version no coincide con _meta")
    if request.headers.get("Mcp-Method") != method:
        return _header_mismatch(req_id, "Mcp-Method ausente o distinto de method")
    if method == "tools/call":
        raw = request.headers.get("Mcp-Name")
        if raw is None or _decode_header(raw) != params.get("name"):
            return _header_mismatch(req_id, "Mcp-Name ausente o distinto de params.name")
    return None


# --- argumentos de herramientas ------------------------------------------------
def _only(args, allowed):
    unknown = sorted(set(args) - set(allowed))
    if unknown:
        raise ToolError("Argumentos no reconocidos: " + ", ".join(unknown))


def _arg_int(args, key, default, lo, hi):
    value = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError(f"'{key}' debe ser un entero")
    if not lo <= value <= hi:
        raise ToolError(f"'{key}' debe estar entre {lo} y {hi}")
    return value


# --- herramienta: estado_servidor -----------------------------------------------
def tool_estado_servidor(args):
    _only(args, [])
    path = CFG["apps_status"]
    try:
        st = path.stat()
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ToolError("apps_status.json no existe todavía (lo genera check_apps.sh).")
    except (OSError, ValueError):
        raise ToolError("apps_status.json es ilegible.")
    age = max(0, int(time.time() - st.st_mtime))
    return {"file_age_seconds": age, "stale": age > STALE_SECONDS, "status": data}


# --- herramienta: estado_respaldo -----------------------------------------------
def tool_estado_respaldo(args):
    _only(args, ["lineas"])
    lineas = _arg_int(args, "lineas", 15, 1, 100)
    path = CFG["backup_log"]
    try:
        size = path.stat().st_size
        mtime = datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(timespec="seconds")
        with path.open("rb") as handle:
            handle.seek(max(0, size - 65536))
            chunk = handle.read()
    except FileNotFoundError:
        raise ToolError("respaldo.log no existe todavía.")
    except OSError:
        raise ToolError("No se pudo leer respaldo.log.")
    lines = chunk.decode("utf-8", errors="replace").splitlines()
    if size > 65536:
        lines = lines[1:]  # la primera linea puede venir cortada
    return {"modified": mtime, "lines": [line[:500] for line in lines[-lineas:]]}


# --- herramienta: pc_estado ---------------------------------------------------
_pc_lock = threading.Lock()


def tool_pc_estado(args):
    if not CFG["enable_pc"]:
        raise ToolError("Las herramientas de la PC están deshabilitadas (MCP_ENABLE_PC=0).")
    _only(args, ["accion"])
    accion = args.get("accion")
    if accion not in PC_ACTIONS:
        raise ToolError("'accion' debe ser una de: " + ", ".join(PC_ACTIONS))
    script = CFG["pc_exec"]
    if not script.is_file():
        raise ToolError("No existe pc-exec.sh.")
    if not _pc_lock.acquire(blocking=False):
        raise ToolError("Ya hay una consulta a la PC en curso; reintenta en unos segundos.")
    try:
        proc = subprocess.run(
            ["sh", str(script), accion],
            capture_output=True, text=True, errors="replace",
            timeout=PC_TIMEOUT, stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        raise ToolError(f"La PC no respondió en {PC_TIMEOUT} s (¿apagada o sin Tailscale?).")
    except OSError:
        raise ToolError("No se pudo ejecutar pc-exec.sh.")
    finally:
        _pc_lock.release()
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()[:8000]
    if proc.returncode != 0:
        raise ToolError(f"pc-exec.sh {accion} falló (código {proc.returncode}):\n{output}")
    return {"accion": accion, "output": output}


# --- herramientas de escritura y de gestión ---------------------------------

def tool_hacer_respaldo(args):
    _only(args, [])
    script = SERVIDOR / "scripts" / "respaldo.sh"
    if not script.is_file():
        raise ToolError("No existe respaldo.sh.")
    try:
        proc = subprocess.run(
            ["sh", str(script)],
            capture_output=True, text=True, errors="replace",
            timeout=300, stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        raise ToolError("El respaldo tardó más de 5 minutos.")
    except OSError:
        raise ToolError("No se pudo ejecutar respaldo.sh.")
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()[:8000]
    if proc.returncode != 0:
        raise ToolError(f"respaldo.sh falló (código {proc.returncode}):\n{output}")
    return {"output": output.splitlines()[-15:]}


def tool_rechequear_apps(args):
    _only(args, [])
    script = SERVIDOR / "scripts" / "check_apps.sh"
    if not script.is_file():
        raise ToolError("No existe check_apps.sh.")
    try:
        proc = subprocess.run(
            ["sh", str(script)],
            capture_output=True, text=True, errors="replace",
            timeout=60, stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        raise ToolError("check_apps.sh tardó más de 1 minuto.")
    except OSError:
        raise ToolError("No se pudo ejecutar check_apps.sh.")
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()[:8000]
    if proc.returncode != 0:
        raise ToolError(f"check_apps.sh falló (código {proc.returncode}):\n{output}")
    return {"output": output.splitlines()[-15:]}


def tool_reiniciar_panel(args):
    _only(args, [])
    _sv("restart", "control-center", "control-center-https")
    return {"status": "Panel reiniciado."}


def tool_reiniciar_webdav(args):
    _only(args, [])
    _sv("restart", "rclone-webdav")
    return {"status": "WebDAV reiniciado."}


def tool_limpiar_temporales(args):
    _only(args, [])
    logs_to_truncate = [
        SERVIDOR / "scripts" / "respaldo.log",
        SERVIDOR / "scripts" / "apps_check.log",
        SERVIDOR / "scripts" / "system_check.log",
        SERVIDOR / "scripts" / "respaldo-control-center.log",
        SERVIDOR / "autostart-fix-20261116.log",
    ]
    freed_bytes = 0
    truncated_files = []
    skipped_files = []
    for log_path in logs_to_truncate:
        try:
            if not log_path.exists():
                skipped_files.append(str(log_path))
                continue
            size_before = log_path.stat().st_size
            with open(log_path, "r", encoding="utf-8", errors="replace") as handle:
                lines = handle.readlines()
            with open(log_path, "w", encoding="utf-8") as handle:
                handle.writelines(lines[-200:])
            size_after = log_path.stat().st_size
            freed_bytes += size_before - size_after
            truncated_files.append(str(log_path))
        except OSError:
            skipped_files.append(str(log_path))
    return {"truncated": truncated_files, "skipped": skipped_files, "bytes_freed": freed_bytes}


def tool_crear_nota(args):
    _only(args, ["titulo", "texto"])
    texto = _arg_str(args, "texto").strip()
    if not (1 <= len(texto) <= 20000):
        raise ToolError("El texto debe tener entre 1 y 20000 caracteres.")
    titulo = _arg_str(args, "titulo").strip()[:50]
    if titulo:
        # sanitizar título
        titulo = re.sub(r"[^a-zA-Z0-9._-]", "", titulo)
        if not titulo:
            raise ToolError("Título inválido.")
        filename = f"{datetime.now().strftime('%Y-%m-%d_%H%M%S_%f')}_{titulo}.txt"
    else:
        filename = f"{datetime.now().strftime('%Y-%m-%d_%H%M%S_%f')}.txt"
    NOTAS_DIR.mkdir(parents=True, exist_ok=True)
    note_path = NOTAS_DIR / filename
    try:
        note_path.write_text(texto, encoding="utf-8")
    except Exception:
        raise ToolError("No se pudo crear la nota.")
    return {"path": str(note_path), "size": len(texto)}


def tool_subir_archivo(args):
    _only(args, ["nombre", "contenido_b64", "destino"])
    nombre = _arg_str(args, "nombre").strip()
    if (not nombre or len(nombre) > 100 or nombre.startswith((".", "-"))
            or any(c in nombre for c in "/\\") or ".." in nombre
            or any(ord(c) < 32 for c in nombre)):
        raise ToolError("Nombre inválido o demasiado largo.")
    destino = _arg_str(args, "destino", "s22")
    if destino not in ("s22", "pc"):
        raise ToolError("Destino debe ser 's22' o 'pc'.")
    if destino == "pc" and not SAFE_REMOTE_PATH.fullmatch(nombre):
        raise ToolError("Para la PC el nombre solo admite letras, números, punto, guion y guion bajo.")
    contenido_b64 = _arg_str(args, "contenido_b64")
    if len(contenido_b64) > MAX_UPLOAD * 4 // 3 + 16:
        raise ToolError("El contenido excede el límite de 32 KiB.")
    try:
        contenido = base64.b64decode(contenido_b64, validate=True)
    except Exception:  # noqa: BLE001
        raise ToolError("Contenido no válido (base64 inválido).")
    if len(contenido) > MAX_UPLOAD:
        raise ToolError("El contenido excede el límite de 32 KiB.")
    if destino == "s22":
        path = ENTRADAS_DIR / nombre
        if path.is_dir() or path.is_symlink():
            raise ToolError("Ya existe una carpeta o enlace con ese nombre.")
        try:
            ENTRADAS_DIR.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contenido)
        except Exception:  # noqa: BLE001
            raise ToolError("No se pudo escribir el archivo en S22.")
        return {"path": str(path), "bytes": len(contenido)}
    # destino == "pc": rclone conserva el nombre del origen, así que el temporal
    # lleva el nombre final y vive en su propia carpeta temporal.
    tmpdir = None
    try:
        ENTRADAS_DIR.mkdir(parents=True, exist_ok=True)
        tmpdir = Path(tempfile.mkdtemp(prefix=".up_", dir=ENTRADAS_DIR))
        temp_path = tmpdir / nombre
        temp_path.write_bytes(contenido)
        _pc_files_run("put", str(temp_path), "ServidorPC/")
    except ToolError:
        raise
    except Exception:  # noqa: BLE001
        raise ToolError("No se pudo subir el archivo a la PC.")
    finally:
        if tmpdir is not None:
            shutil.rmtree(tmpdir, ignore_errors=True)
    return {"path": f"ServidorPC/{nombre}", "bytes": len(contenido)}


def tool_crear_editar_archivo(args):
    _only(args, ["ruta", "contenido", "destino"])
    ruta = _arg_str(args, "ruta").strip()
    contenido = _arg_str(args, "contenido")
    destino = _arg_str(args, "destino", "s22")
    if len(contenido) > 32000:
        raise ToolError("Contenido demasiado largo (máximo 32000 caracteres).")
    if destino not in ("s22", "pc"):
        raise ToolError("Destino debe ser 's22' o 'pc'.")
    resolved = _ruta_permitida(ruta)  # relativa a ~/servidor/entradas/
    nbytes = len(contenido.encode("utf-8"))
    if destino == "s22":
        if resolved.is_dir():
            raise ToolError("La ruta indicada es una carpeta.")
        try:
            resolved.parent.mkdir(parents=True, exist_ok=True)
            created = not resolved.exists()
            resolved.write_text(contenido, encoding="utf-8")
        except Exception:  # noqa: BLE001
            raise ToolError("No se pudo crear/editar el archivo en S22.")
        return {"path": str(resolved), "bytes": nbytes, "created": created}
    # destino == "pc": se sube a la carpeta padre de la ruta (rclone copy trata el
    # destino como carpeta), con el temporal en su propia carpeta temporal.
    rel = resolved.relative_to(ENTRADAS_DIR.resolve()).as_posix()
    if not SAFE_REMOTE_PATH.fullmatch(rel):
        raise ToolError("Para la PC la ruta solo admite letras, números, punto, guion, guion bajo y /.")
    parent = rel.rpartition("/")[0]
    remote_dir = f"ServidorPC/{parent}/" if parent else "ServidorPC/"
    tmpdir = None
    try:
        ENTRADAS_DIR.mkdir(parents=True, exist_ok=True)
        tmpdir = Path(tempfile.mkdtemp(prefix=".up_", dir=ENTRADAS_DIR))
        temp_path = tmpdir / resolved.name
        temp_path.write_text(contenido, encoding="utf-8")
        _pc_files_run("put", str(temp_path), remote_dir)
    except ToolError:
        raise
    except Exception:  # noqa: BLE001
        raise ToolError("No se pudo crear/editar el archivo en la PC.")
    finally:
        if tmpdir is not None:
            shutil.rmtree(tmpdir, ignore_errors=True)
    # No se consulta si el archivo ya existía en la PC: "created" queda en None.
    return {"path": f"ServidorPC/{rel}", "bytes": nbytes, "created": None}


def tool_iniciar_detener_servicio(args):
    _only(args, ["servicio", "accion"])
    servicio = args.get("servicio")
    accion = args.get("accion")
    if servicio not in ("control-center", "control-center-https", "mcp", "rclone-webdav"):
        raise ToolError("Servicio no permitido.")
    if accion not in ("iniciar", "detener"):
        raise ToolError("Acción debe ser 'iniciar' o 'detener'.")
    if servicio == "mcp" and accion == "detener":
        raise ToolError("No se puede detener el servicio MCP desde aquí.")
    _sv("up" if accion == "iniciar" else "down", servicio)
    return {"status": f"Servicio {servicio} {'iniciado' if accion == 'iniciar' else 'detenido'}."}


def tool_actualizar_codigo_github(args):
    _only(args, [])
    repo_path = SERVIDOR
    if not (repo_path / ".git").is_dir():
        raise ToolError("El repo aún no está clonado en el S22; clónalo primero (git clone https://github.com/Henryyxx/Servidor_S22.git)")
    try:
        proc = subprocess.run(
            ["git", "pull", "--ff-only"],
            cwd=str(repo_path),
            capture_output=True, text=True, errors="replace",
            timeout=120, stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        raise ToolError("El pull de GitHub tardó más de 2 minutos.")
    except OSError:
        raise ToolError("No se pudo ejecutar git pull.")
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()[:8000]
    if proc.returncode != 0:
        raise ToolError(f"git pull falló (código {proc.returncode}):\n{output}")
    return {"output": output.splitlines(), "message": "Cambios aplicados al reiniciar los servicios afectados."}


def _pc_wait_http(url, intentos, pausa):
    """Espera a que `url` responda desde la PC; devuelve la salida o None."""
    for _ in range(intentos):
        time.sleep(pausa)
        try:
            return _pc_run("exec", ["Invoke-WebRequest", "-Uri", url, "-UseBasicParsing", "-TimeoutSec", "10"])
        except ToolError:
            continue
    return None


def tool_reiniciar_ollama(args):
    _only(args, ["confirmar"])
    if args.get("confirmar") is not True:
        raise ToolError("Confirmación requerida para reiniciar Ollama.")
    # Paso 1: detener ollama.exe (puede no estar corriendo; pero si la PC está
    # ocupada con otra consulta se aborta en vez de seguir a ciegas).
    try:
        _pc_run("exec", ["taskkill", "/f", "/im", "ollama.exe"])
    except PcBusyError:
        raise
    except ToolError:
        pass
    # Paso 2: reiniciar la tarea programada
    try:
        _pc_run("exec", ["schtasks", "/run", "/tn", "OllamaServe"])
    except ToolError as e:
        raise ToolError(f"No se pudo reiniciar la tarea OllamaServe: {e}")
    # Paso 3: verificar (hasta ~20 s de espera en total)
    output = _pc_wait_http("http://localhost:11434/api/tags", 4, 5)
    if output is None:
        raise ToolError("Ollama no respondió después del reinicio.")
    return {"step1": "ollama.exe detenido", "step2": "tarea OllamaServe reiniciada", "step3": "verificación exitosa", "output": output[:500]}


def tool_reiniciar_openwebui(args):
    _only(args, ["confirmar"])
    if args.get("confirmar") is not True:
        raise ToolError("Confirmación requerida para reiniciar Open WebUI.")
    # Paso 1: buscar el PID que escucha en el puerto 3000. netstat localiza su
    # salida: en Windows en español el estado es "ESCUCHANDO".
    try:
        output = _pc_run("exec", ["netstat", "-ano"])
    except ToolError as e:
        raise ToolError(f"No se pudo obtener la lista de conexiones: {e}")
    pid = None
    for line in output.splitlines():
        parts = line.split()
        if (len(parts) >= 5 and parts[0].upper() == "TCP" and parts[1].endswith(":3000")
                and parts[3].upper() in ("LISTENING", "ESCUCHANDO")):
            try:
                pid = int(parts[4])
            except ValueError:
                continue
            break
    if pid is None or pid <= 4:
        raise ToolError("No se encontró un proceso escuchando en el puerto 3000.")
    # Paso 2: detener el proceso
    try:
        _pc_run("exec", ["taskkill", "/f", "/pid", str(pid)])
    except ToolError as e:
        raise ToolError(f"No se pudo detener el proceso Open WebUI: {e}")
    # Paso 3: lanzar de nuevo con la tarea programada (un Start-Process desde
    # la sesión SSH muere al cerrarla y además no llevaba --port 3000 ni el
    # entorno del lanzador; verificado en vivo el 2026-12-06).
    try:
        _pc_run("exec", ["schtasks", "/run", "/tn", "OpenWebUIServe"])
    except ToolError as e:
        raise ToolError(f"No se pudo reiniciar Open WebUI: {e}")
    # Paso 4: verificar (Open WebUI tarda en arrancar: hasta ~120 s)
    output = _pc_wait_http("http://localhost:3000", 12, 10)
    if output is None:
        raise ToolError("Open WebUI no respondió después del reinicio (puede seguir arrancando).")
    return {"step1": f"proceso PID {pid} detenido", "step2": "tarea OpenWebUIServe reiniciada", "step3": "verificación exitosa", "output": output[:500]}


def tool_ver_procesos(args):
    _only(args, ["nombre"])
    nombre = args.get("nombre")
    if nombre not in ("ollama", "python"):
        raise ToolError("Nombre de proceso debe ser 'ollama' o 'python'.")
    try:
        output = _pc_run("exec", ["Get-Process", "-Name", nombre])
    except ToolError as e:
        raise ToolError(f"No se pudo obtener procesos: {e}")
    return {"processes": output}


SHUTDOWN_DELAY = 60


def tool_reiniciar_pc(args):
    _only(args, ["confirmar"])
    if args.get("confirmar") is not True:
        raise ToolError("Confirmación requerida para reiniciar la PC.")
    try:
        _pc_run("exec", ["shutdown", "/r", "/t", str(SHUTDOWN_DELAY)])
    except ToolError as e:
        raise ToolError(f"No se pudo reiniciar la PC: {e}")
    return {"message": f"La PC se reiniciará en {SHUTDOWN_DELAY} segundos (se puede cancelar con cancelar_apagado). No se podrá acceder hasta que arranque."}


def tool_apagar_pc(args):
    _only(args, ["confirmar"])
    if args.get("confirmar") is not True:
        raise ToolError("Confirmación requerida para apagar la PC.")
    try:
        _pc_run("exec", ["shutdown", "/s", "/t", str(SHUTDOWN_DELAY)])
    except ToolError as e:
        raise ToolError(f"No se pudo apagar la PC: {e}")
    return {"message": f"La PC se apagará en {SHUTDOWN_DELAY} segundos (se puede cancelar con cancelar_apagado). Después no se podrá acceder hasta que se encienda."}


def tool_cancelar_apagado(args):
    _only(args, [])
    try:
        output = _pc_run("exec", ["shutdown", "/a"])
    except ToolError as e:
        raise ToolError(f"No se pudo cancelar (¿no había apagado/reinicio pendiente?): {e}")
    return {"message": "Apagado/reinicio de la PC cancelado.", "output": output}


# --- registro de herramientas ------------------------------------------------
def _schema(properties=None, required=None):
    schema = {"type": "object", "properties": properties or {}, "additionalProperties": False}
    if required:
        schema["required"] = required
    return schema


def _tool(name, title, description, handler, schema, readonly=True):
    annotations = {"readOnlyHint": readonly, "openWorldHint": False}
    return {
        "handler": handler,
        "definition": {
            "name": name, "title": title, "description": description,
            "inputSchema": schema, "annotations": annotations,
        },
    }


TOOLS = [
    _tool(
        "estado_servidor", "Estado del servidor",
        "Estado de panel, WebDAV, apps y recursos del S22 (disco, memoria, carga, temperatura) "
        "según el último chequeo de check_apps.sh. 'stale' indica que el chequeo está viejo.",
        tool_estado_servidor, _schema(),
    ),
    _tool(
        "estado_respaldo", "Estado del respaldo",
        "Últimas líneas de respaldo.log y la fecha de su última modificación.",
        tool_estado_respaldo,
        _schema({"lineas": {"type": "integer", "minimum": 1, "maximum": 100, "default": 15}}),
    ),
    _tool(
        "pc_estado", "Estado de la PC nitro5",
        "Consulta de solo lectura a la PC por SSH: check (conexión), info (equipo, disco, GPU), "
        "uptime o ps (procesos con más CPU). No ejecuta comandos arbitrarios.",
        tool_pc_estado,
        _schema({"accion": {"type": "string", "enum": list(PC_ACTIONS)}}, ["accion"]),
    ),
]


TOOLS.extend([
    _tool(
        "hacer_respaldo", "Hacer respaldo",
        "Ejecuta el script de respaldo inmediatamente. Devuelve las últimas líneas de salida.",
        tool_hacer_respaldo, _schema(), readonly=False,
    ),
    _tool(
        "rechequear_apps", "Rechequear apps",
        "Ejecuta check_apps.sh para actualizar el estado de los servicios y aplicaciones.",
        tool_rechequear_apps, _schema(), readonly=False,
    ),
    _tool(
        "reiniciar_panel", "Reiniciar panel",
        "Reinicia los servicios del panel (control-center y control-center-https).",
        tool_reiniciar_panel, _schema(), readonly=False,
    ),
    _tool(
        "reiniciar_webdav", "Reiniciar WebDAV",
        "Reinicia el servicio rclone-webdav.",
        tool_reiniciar_webdav, _schema(), readonly=False,
    ),
    _tool(
        "limpiar_temporales", "Limpiar temporales",
        "Trunca los logs de control a las últimas 200 líneas. No borra archivos.",
        tool_limpiar_temporales, _schema(), readonly=False,
    ),
    _tool(
        "crear_nota", "Crear nota",
        "Crea una nota como archivo de texto en ~/servidor/entradas/notas/. El título es opcional.",
        tool_crear_nota, _schema({
            "titulo": {"type": "string", "maxLength": 50},
            "texto": {"type": "string", "minLength": 1, "maxLength": 20000}
        }, ["texto"]), readonly=False,
    ),
    _tool(
        "subir_archivo", "Subir archivo",
        "Sube un archivo pequeño (máximo 32 KiB) a S22 o PC. Contenido en base64.",
        tool_subir_archivo, _schema({
            "nombre": {"type": "string", "maxLength": 100},
            "contenido_b64": {"type": "string"},
            "destino": {"type": "string", "enum": ["s22", "pc"], "default": "s22"}
        }, ["nombre", "contenido_b64"]), readonly=False,
    ),
    _tool(
        "crear_editar_archivo", "Crear o editar archivo",
        "Crea o edita un archivo de texto en S22 o PC. La ruta es relativa a ~/servidor/entradas/ (no se puede escribir fuera de ahí).",
        tool_crear_editar_archivo, _schema({
            "ruta": {"type": "string"},
            "contenido": {"type": "string", "maxLength": 32000},
            "destino": {"type": "string", "enum": ["s22", "pc"], "default": "s22"}
        }, ["ruta", "contenido"]), readonly=False,
    ),
    _tool(
        "iniciar_detener_servicio", "Iniciar/detener servicio",
        "Inicia o detiene un servicio del sistema (control-center, control-center-https, mcp, rclone-webdav).",
        tool_iniciar_detener_servicio, _schema({
            "servicio": {"type": "string", "enum": ["control-center", "control-center-https", "mcp", "rclone-webdav"]},
            "accion": {"type": "string", "enum": ["iniciar", "detener"]}
        }, ["servicio", "accion"]), readonly=False,
    ),
    _tool(
        "actualizar_codigo_github", "Actualizar código desde GitHub",
        "Ejecuta git pull --ff-only en el repo del servidor. Solo se aplican cambios al reiniciar servicios.",
        tool_actualizar_codigo_github, _schema(), readonly=False,
    ),
    _tool(
        "reiniciar_ollama", "Reiniciar Ollama",
        "Detiene y reinicia el servicio Ollama en la PC (requiere confirmación).",
        tool_reiniciar_ollama, _schema({"confirmar": {"type": "boolean"}}, ["confirmar"]), readonly=False,
    ),
    _tool(
        "reiniciar_openwebui", "Reiniciar Open WebUI",
        "Detiene y reinicia el servicio Open WebUI en la PC (requiere confirmación).",
        tool_reiniciar_openwebui, _schema({"confirmar": {"type": "boolean"}}, ["confirmar"]), readonly=False,
    ),
    _tool(
        "ver_procesos", "Ver procesos",
        "Muestra los procesos de Ollama o Python en la PC.",
        tool_ver_procesos, _schema({
            "nombre": {"type": "string", "enum": ["ollama", "python"]}
        }, ["nombre"]),
    ),
    _tool(
        "reiniciar_pc", "Reiniciar PC",
        "Reinicia la PC nitro5 en 60 s (requiere confirmación; se cancela con cancelar_apagado).",
        tool_reiniciar_pc, _schema({"confirmar": {"type": "boolean"}}, ["confirmar"]), readonly=False,
    ),
    _tool(
        "apagar_pc", "Apagar PC",
        "Apaga la PC nitro5 en 60 s (requiere confirmación; se cancela con cancelar_apagado).",
        tool_apagar_pc, _schema({"confirmar": {"type": "boolean"}}, ["confirmar"]), readonly=False,
    ),
    _tool(
        "cancelar_apagado", "Cancelar apagado/reinicio",
        "Cancela un apagado o reinicio pendiente de la PC nitro5 (shutdown /a).",
        tool_cancelar_apagado, _schema(), readonly=False,
    ),
])


def _active_tools():
    exec_on = CFG["enable_pc"] and CFG["enable_pc_exec"]
    return [t for t in TOOLS if exec_on or t["definition"]["name"] not in PC_EXEC_TOOLS]


def _call_tool(name, args):
    spec = next((t for t in _active_tools() if t["definition"]["name"] == name), None)
    if spec is None:
        raise RpcError(-32602, f"Herramienta desconocida: {name}")
    try:
        if name in WRITE_TOOLS:
            if not _reserve_write(_client_ip()):
                raise ToolError(f"Límite de escrituras por hora alcanzado ({WRITE_LIMIT}/hora).")
        text = json.dumps(spec["handler"](args), ensure_ascii=False, default=str)
        if len(text) > MAX_RESULT_CHARS:
            raise ToolError("El resultado es demasiado grande; pide menos elementos.")
        result = {"content": [{"type": "text", "text": text}], "isError": False}
    except ToolError as exc:
        result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
    except Exception:  # noqa: BLE001
        log.exception("fallo interno en la herramienta %s", name)
        result = {"content": [{"type": "text", "text": "Error interno en la herramienta."}], "isError": True}
    log.info("tools/call %s isError=%s", name, result["isError"])
    return result


# --- despacho -----------------------------------------------------------------
def _legacy_initialize(params):
    requested = params.get("protocolVersion")
    version = requested if requested in LEGACY_VERSIONS else LEGACY_VERSIONS[0]
    return {
        "protocolVersion": version,
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": SERVER_INFO,
        "instructions": INSTRUCTIONS,
    }


def _handle(method, params, modern):
    if method == "server/discover":
        return {
            "supportedVersions": SUPPORTED_VERSIONS,
            "capabilities": {"tools": {"listChanged": False}},
            "instructions": INSTRUCTIONS,
            "ttlMs": CACHE_TTL_MS,
            "cacheScope": "private",
        }
    if method == "tools/list":
        result = {"tools": [t["definition"] for t in _active_tools()]}
        if modern:
            result.update(ttlMs=CACHE_TTL_MS, cacheScope="private")
        return result
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(name, str) or not name:
            raise RpcError(-32602, "Falta params.name")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise RpcError(-32602, "params.arguments debe ser un objeto")
        return _call_tool(name, arguments)
    if method == "ping" and not modern:
        return {}
    raise RpcError(-32601, "Method not found", status=404 if modern else 200)


@app.errorhandler(413)
def _too_large(_exc):
    return _rpc_error(None, -32600, "Petición demasiado grande", status=413)


@app.get("/health")
def health():
    return jsonify({
        "ok": True,
        "tools": len(_active_tools()),
        "token_configured": bool(_load_token()),
        "pc_exec": bool(CFG["enable_pc"] and CFG["enable_pc_exec"]),
    })


@app.route("/mcp", methods=["GET", "POST", "DELETE"])
def mcp_endpoint():
    if request.method != "POST":
        return _plain(405, "Solo POST", Allow="POST")
    denied = _check_origin() or _check_auth()
    if denied is not None:
        return denied
    body = request.get_json(force=True, silent=True)
    if body is None:
        return _rpc_error(None, -32700, "JSON inválido", status=400)
    if isinstance(body, list):
        return _rpc_error(None, -32600, "Los lotes (batch) no están soportados", status=400)
    if not isinstance(body, dict) or body.get("jsonrpc") != "2.0":
        return _rpc_error(None, -32600, "Petición JSON-RPC 2.0 inválida", status=400)
    method = body.get("method")
    if "id" not in body or not isinstance(method, str):
        # Notificaciones (p. ej. notifications/initialized) y respuestas del cliente.
        if "id" in body and method is None and ("result" in body or "error" in body):
            return "", 202
        if "id" not in body:
            return "", 202
        return _rpc_error(None, -32600, "method inválido", status=400)
    req_id = body["id"]
    if isinstance(req_id, bool) or not isinstance(req_id, (int, str)):
        return _rpc_error(None, -32600, "id inválido", status=400)
    params = body.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _rpc_error(req_id, -32602, "params debe ser un objeto", status=400)
    meta = params.get("_meta")
    modern = isinstance(meta, dict) and META_VERSION in meta
    try:
        if method == "initialize":
            return _rpc_result(req_id, _legacy_initialize(params))
        if modern:
            bad = _validate_modern(req_id, method, params, meta)
            if bad is not None:
                return bad
        result = _handle(method, params, modern)
    except RpcError as exc:
        return _rpc_error(req_id, exc.code, exc.message, status=exc.status, data=exc.data)
    if modern:
        result["resultType"] = "complete"
        result.setdefault("_meta", {})[META_SERVER_INFO] = SERVER_INFO
    return _rpc_result(req_id, result)


if __name__ == "__main__":
    from waitress import serve

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    host = os.environ.get("MCP_BIND", "127.0.0.1")
    port = int(os.environ.get("MCP_PORT", "8770"))
    serve(app, host=host, port=port, threads=4, ident="MCP")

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
  * Solo herramientas de LECTURA: ninguna escribe datos.
  * Sin ejecucion arbitraria: la PC solo admite acciones fijas de pc-exec.sh.
Usa solo Flask + waitress (ya en el venv) y la libreria estandar.
"""
import base64
import hmac
import json
import logging
import os
import subprocess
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
SERVER_INFO = {"name": "s22-servidor", "title": "Servidor S22", "version": "1.0.0"}
INSTRUCTIONS = (
    "Servidor personal S22 (Termux). Herramientas de consulta: estado de servicios y "
    "recursos, respaldo y estado de la PC nitro5."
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

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_BODY


class ToolError(Exception):
    """Error de ejecucion de herramienta (se devuelve con isError=true)."""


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


# --- registro de herramientas ------------------------------------------------
def _schema(properties=None, required=None):
    schema = {"type": "object", "properties": properties or {}, "additionalProperties": False}
    if required:
        schema["required"] = required
    return schema


def _tool(name, title, description, handler, schema):
    annotations = {"readOnlyHint": True, "openWorldHint": False}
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


def _active_tools():
    return list(TOOLS)


def _call_tool(name, args):
    spec = next((t for t in _active_tools() if t["definition"]["name"] == name), None)
    if spec is None:
        raise RpcError(-32602, f"Herramienta desconocida: {name}")
    try:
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

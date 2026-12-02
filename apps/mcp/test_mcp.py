"""Pruebas del servidor MCP del S22. Uso: python -m unittest test_mcp -v
Solo necesitan Flask (no waitress) ni acceso a la red, ni a tus datos reales."""
import base64
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

import server

TOKEN = "t" * 64
V = "io.modelcontextprotocol/protocolVersion"


def meta():
    return {V: "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}


class McpBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.root = root
        token_file = root / "mcp.token"
        token_file.write_text(TOKEN + "\n")
        os.chmod(token_file, stat.S_IRUSR | stat.S_IWUSR)
        self.saved = dict(server.CFG)
        server.CFG.update(
            token_file=token_file,
            enable_pc=True,
            allowed_origins=set(),
            apps_status=root / "apps_status.json",
            backup_log=root / "respaldo.log",
            pc_exec=root / "pc-exec.sh",
        )
        server._token_cache.update(key=None, value="")
        server._fails.clear()
        self.client = server.app.test_client()

    def tearDown(self):
        server.CFG.clear()
        server.CFG.update(self.saved)
        self.tmp.cleanup()

    # --- ayudas ---
    def auth(self, token=TOKEN):
        return {"Authorization": f"Bearer {token}"}

    def post(self, body, headers=None):
        h = {"Content-Type": "application/json", **self.auth()}
        h.update(headers or {})
        return self.client.post("/mcp", data=json.dumps(body), headers=h)

    def modern(self, method, params=None, name=None, req_id=1, extra_headers=None):
        params = dict(params or {})
        params["_meta"] = meta()
        headers = {"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": method}
        if name is not None:
            headers["Mcp-Name"] = name
        headers.update(extra_headers or {})
        return self.post({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}, headers)

    def legacy(self, method, params=None, req_id=1):
        body = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            body["params"] = params
        return self.post(body, {"MCP-Protocol-Version": "2025-06-18"})

    def call_modern(self, name, arguments=None):
        r = self.modern("tools/call", {"name": name, "arguments": arguments or {}}, name=name)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()["result"]


class AuthTests(McpBase):
    def test_sin_token_configurado_503(self):
        server.CFG["token_file"] = self.root / "no-existe"
        r = self.post({"jsonrpc": "2.0", "id": 1, "method": "ping"})
        self.assertEqual(r.status_code, 503)

    def test_token_corto_se_ignora(self):
        (self.root / "mcp.token").write_text("corto")
        server._token_cache.update(key=None, value="")
        r = self.post({"jsonrpc": "2.0", "id": 1, "method": "ping"})
        self.assertEqual(r.status_code, 503)

    def test_sin_cabecera_o_token_malo_401(self):
        r = self.client.post("/mcp", data="{}", headers={"Content-Type": "application/json"})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.headers["WWW-Authenticate"], "Bearer")
        r = self.post({"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"Authorization": "Bearer " + "x" * 64})
        self.assertEqual(r.status_code, 401)

    def test_bloqueo_tras_10_fallos(self):
        for _ in range(10):
            self.assertEqual(
                self.post({"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"Authorization": "Bearer mal"}).status_code,
                401,
            )
        self.assertEqual(self.post({"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code, 429)

    def test_origin_no_permitido_403(self):
        r = self.post({"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"Origin": "https://evil.example"})
        self.assertEqual(r.status_code, 403)
        server.CFG["allowed_origins"] = {"https://ok.example"}
        r = self.post({"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"Origin": "https://ok.example"})
        self.assertEqual(r.status_code, 200)

    def test_get_y_delete_405(self):
        self.assertEqual(self.client.get("/mcp").status_code, 405)
        self.assertEqual(self.client.delete("/mcp").status_code, 405)

    def test_cuerpo_invalido(self):
        r = self.client.post("/mcp", data="no json", headers={"Content-Type": "application/json", **self.auth()})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"]["code"], -32700)
        r = self.post([{"jsonrpc": "2.0", "id": 1, "method": "ping"}])
        self.assertEqual(r.get_json()["error"]["code"], -32600)

    def test_cuerpo_demasiado_grande_413(self):
        r = self.client.post("/mcp", data="x" * (server.MAX_BODY + 1), headers={"Content-Type": "application/json", **self.auth()})
        self.assertEqual(r.status_code, 413)


class LegacyEraTests(McpBase):
    def test_flujo_initialize(self):
        r = self.legacy("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
        res = r.get_json()["result"]
        self.assertEqual(res["protocolVersion"], "2025-06-18")
        self.assertIn("tools", res["capabilities"])
        self.assertNotIn("Mcp-Session-Id", r.headers)
        n = self.post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertEqual(n.status_code, 202)
        self.assertEqual(n.get_data(), b"")

    def test_initialize_version_desconocida_devuelve_la_mas_nueva_legada(self):
        res = self.legacy("initialize", {"protocolVersion": "1999-01-01"}).get_json()["result"]
        self.assertEqual(res["protocolVersion"], "2025-11-25")

    def test_ping_y_tools_list(self):
        self.assertEqual(self.legacy("ping").get_json()["result"], {})
        res = self.legacy("tools/list").get_json()["result"]
        names = [t["name"] for t in res["tools"]]
        self.assertNotIn("resultType", res)
        self.assertEqual(names, ["estado_servidor", "estado_respaldo", "pc_estado"])

    def test_metodo_desconocido_200_con_error(self):
        r = self.legacy("resources/list")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["error"]["code"], -32601)

    def test_tools_call_legado(self):
        server.CFG["backup_log"].write_text("uno\ndos\n")
        r = self.legacy("tools/call", {"name": "estado_respaldo", "arguments": {"lineas": 1}})
        res = r.get_json()["result"]
        self.assertFalse(res["isError"])
        self.assertEqual(json.loads(res["content"][0]["text"])["lines"], ["dos"])


class ModernEraTests(McpBase):
    def test_discover(self):
        res = self.modern("server/discover").get_json()["result"]
        self.assertEqual(res["resultType"], "complete")
        self.assertIn("2026-07-28", res["supportedVersions"])
        self.assertIn("tools", res["capabilities"])
        self.assertIn(server.META_SERVER_INFO, res["_meta"])

    def test_tools_list_lleva_cache_y_resulttype(self):
        res = self.modern("tools/list").get_json()["result"]
        self.assertEqual(res["resultType"], "complete")
        self.assertIsInstance(res["ttlMs"], int)
        self.assertIn(res["cacheScope"], {"public", "private"})
        for tool in res["tools"]:
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertTrue(tool["name"].replace("_", "").isalnum())

    def test_cabeceras_faltantes_o_distintas_400_32020(self):
        for headers in (
            {"MCP-Protocol-Version": "2026-01-01"},
            {"Mcp-Method": "tools/call"},
        ):
            body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": meta()}}
            h = {"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/list"}
            h.update(headers)
            r = self.post(body, h)
            self.assertEqual(r.status_code, 400)
            self.assertEqual(r.get_json()["error"]["code"], -32020)
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": meta()}}
        r = self.post(body, {})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"]["code"], -32020)

    def test_mcp_name_debe_coincidir_y_acepta_base64(self):
        params = {"name": "estado_servidor", "arguments": {}, "_meta": meta()}
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
        base = {"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/call"}
        r = self.post(body, {**base, "Mcp-Name": "otra"})
        self.assertEqual(r.get_json()["error"]["code"], -32020)
        r = self.post(body, base)
        self.assertEqual(r.get_json()["error"]["code"], -32020)
        encoded = "=?base64?" + base64.b64encode(b"estado_servidor").decode() + "?="
        r = self.post(body, {**base, "Mcp-Name": encoded})
        self.assertEqual(r.status_code, 200)
        self.assertIn("result", r.get_json())

    def test_version_modernas_no_soportada_400_32022(self):
        params = {"_meta": {V: "2099-01-01"}}
        r = self.post(
            {"jsonrpc": "2.0", "id": 7, "method": "tools/list", "params": params},
            {"MCP-Protocol-Version": "2099-01-01", "Mcp-Method": "tools/list"},
        )
        self.assertEqual(r.status_code, 400)
        err = r.get_json()["error"]
        self.assertEqual(err["code"], -32022)
        self.assertEqual(err["data"]["requested"], "2099-01-01")
        self.assertIn("2026-07-28", err["data"]["supported"])
        self.assertEqual(r.get_json()["id"], 7)

    def test_metodo_desconocido_o_ping_404_32601(self):
        for method in ("resources/list", "ping"):
            r = self.modern(method)
            self.assertEqual(r.status_code, 404)
            self.assertEqual(r.get_json()["error"]["code"], -32601)

    def test_herramienta_desconocida_es_error_de_protocolo(self):
        r = self.modern("tools/call", {"name": "borrar_todo", "arguments": {}}, name="borrar_todo")
        self.assertEqual(r.get_json()["error"]["code"], -32602)

    def test_herramientas_quitadas_ya_no_existen(self):
        names = [t["name"] for t in self.modern("tools/list").get_json()["result"]["tools"]]
        for quitada in ("listar_notas", "leer_nota", "crear_nota", "listar_galeria"):
            self.assertNotIn(quitada, names)
            r = self.modern("tools/call", {"name": quitada, "arguments": {}}, name=quitada)
            self.assertEqual(r.get_json()["error"]["code"], -32602)

    def test_argumentos_invalidos_son_error_de_herramienta(self):
        res = self.call_modern("estado_respaldo", {"lineas": 0})
        self.assertTrue(res["isError"])
        res = self.call_modern("estado_respaldo", {"lineas": 5, "extra": 1})
        self.assertTrue(res["isError"])
        res = self.call_modern("pc_estado", {"accion": "exec"})
        self.assertTrue(res["isError"])
        self.assertEqual(res["resultType"], "complete")


class ToolTests(McpBase):
    def payload(self, res):
        self.assertFalse(res["isError"], res["content"][0]["text"])
        return json.loads(res["content"][0]["text"])

    def test_estado_servidor(self):
        res = self.call_modern("estado_servidor")
        self.assertTrue(res["isError"])  # aun no existe el archivo
        server.CFG["apps_status"].write_text(json.dumps({"overall_ok": True, "apps": []}))
        data = self.payload(self.call_modern("estado_servidor"))
        self.assertTrue(data["status"]["overall_ok"])
        self.assertFalse(data["stale"])
        old = server.time.time() - 7200
        os.utime(server.CFG["apps_status"], (old, old))
        self.assertTrue(self.payload(self.call_modern("estado_servidor"))["stale"])

    def test_respaldo_cola_y_log_largo(self):
        self.assertTrue(self.call_modern("estado_respaldo")["isError"])
        lines = [f"linea {i}" for i in range(20000)]
        server.CFG["backup_log"].write_text("\n".join(lines) + "\n")
        data = self.payload(self.call_modern("estado_respaldo", {"lineas": 3}))
        self.assertEqual(data["lines"], ["linea 19997", "linea 19998", "linea 19999"])

    def test_pc_estado_script_falso(self):
        script = server.CFG["pc_exec"]
        script.write_text('#!/bin/sh\nif [ "$1" = "info" ]; then echo "Acer Nitro"; exit 0; fi\necho "sin PC" >&2; exit 1\n')
        data = self.payload(self.call_modern("pc_estado", {"accion": "info"}))
        self.assertEqual(data["output"], "Acer Nitro")
        fallo = self.call_modern("pc_estado", {"accion": "check"})
        self.assertTrue(fallo["isError"])
        self.assertIn("sin PC", fallo["content"][0]["text"])

    def test_pc_estado_no_acepta_comandos_ni_acciones_extra(self):
        server.CFG["pc_exec"].write_text("#!/bin/sh\necho ok\n")
        for accion in ("exec", "info; whoami", "", None):
            self.assertTrue(self.call_modern("pc_estado", {"accion": accion})["isError"])
        self.assertTrue(self.call_modern("pc_estado", {"accion": "info", "comando": "dir"})["isError"])

    def test_pc_deshabilitada(self):
        server.CFG["enable_pc"] = False
        self.assertTrue(self.call_modern("pc_estado", {"accion": "info"})["isError"])

    def test_health_sin_auth(self):
        data = self.client.get("/health").get_json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["token_configured"])


if __name__ == "__main__":
    unittest.main()

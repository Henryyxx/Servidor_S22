"""Parcheo hallazgos 1 y 2 (2026-11-16): /auth/check + _apps_status protegido."""
from pathlib import Path

# --- 1. auth.py: endpoint /auth/check para nginx auth_request ---
p = Path("control_center/auth.py")
s = p.read_text()
old_import = "from flask import Blueprint, flash, redirect, render_template, request, session, url_for"
new_import = "from flask import Blueprint, flash, jsonify, redirect, render_template, request, session, url_for"
assert s.count(old_import) == 1
s = s.replace(old_import, new_import)
anchor = '@auth_bp.route("/login", methods=["GET", "POST"])'
assert s.count(anchor) == 1
endpoint = '''@auth_bp.get("/auth/check")
def auth_check():
    """Comprobacion de sesion para nginx auth_request (hallazgo 1).

    200 si hay sesion iniciada en el panel, 401 si no. Solo lectura;
    no crea usuario ni toca la base de datos.
    """
    if not session.get("user_id"):
        return jsonify({"error": "autenticacion_requerida"}), 401
    return jsonify({"authenticated": True, "username": session.get("username", "")})


'''
s = s.replace(anchor, endpoint + anchor)
p.write_text(s)
print("auth.py OK")

# --- 2. status.py: _apps_status: 302 (protegida) + /health directo en loopback ---
p = Path("control_center/status.py")
s = p.read_text()
old_static = '''        has_index = (entry / "index.html").is_file()
        http_ok, http_code = _http_check(f"https://127.0.0.1:8766/apps/{entry.name}/")
        if has_index and http_ok and http_code == 200:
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
                "http_ok": bool(http_ok and http_code == 200),'''
new_static = '''        has_index = (entry / "index.html").is_file()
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
                "http_ok": bool(http_ok and http_code == 302),'''
assert s.count(old_static) == 1, "static block no encontrado"
s = s.replace(old_static, new_static)

old_notas = '''    notas_ok, notas_code = _http_check("https://127.0.0.1:8766/apps/notas/")
    apps.append(
        {
            "name": "notas",
            "has_index": True,
            "http_code": notas_code,
            "http_ok": bool(notas_ok and notas_code == 200),
            "state": "ok" if (notas_ok and notas_code == 200) else "sin_respuesta_http",
            "url": "/apps/notas/",
            "kind": "dynamic",
        }
    )
    for _name in ("galeria", "ia"):
        _ok, _code = _http_check(f"https://127.0.0.1:8766/apps/{_name}/")
        apps.append(
            {
                "name": _name,
                "has_index": True,
                "http_code": _code,
                "http_ok": bool(_ok and _code == 200),
                "state": "ok" if (_ok and _code == 200) else "sin_respuesta_http",
                "url": f"/apps/{_name}/",
                "kind": "dynamic",
            }
        )
    return apps'''
new_notas = '''    # Apps dinamicas: sana = nginx protege (302 a /login sin sesion) Y el
    # backend responde a su /health directo en loopback (el 302 solo prueba
    # el panel, no el backend de la app).
    _dynamic_ports = {"notas": 8767, "galeria": 8768, "ia": 8769}
    for _name in ("notas", "galeria", "ia"):
        _ok, _code = _http_check(f"https://127.0.0.1:8766/apps/{_name}/")
        _health_ok, _health_code = _http_check(
            f"http://127.0.0.1:{_dynamic_ports[_name]}/health"
        )
        _healthy = bool(
            _ok and _code == 302 and _health_ok and _health_code == 200
        )
        apps.append(
            {
                "name": _name,
                "has_index": True,
                "http_code": _code,
                "http_ok": _healthy,
                "state": "ok" if _healthy else "sin_respuesta_http",
                "url": f"/apps/{_name}/",
                "kind": "dynamic",
            }
        )
    return apps'''
assert s.count(old_notas) == 1, "notas block no encontrado"
s = s.replace(old_notas, new_notas)
p.write_text(s)
print("status.py OK")

# --- 3. tests/test_status.py: mock 302 (nginx) y 200 (health) ---
p = Path("tests/test_status.py")
s = p.read_text()
old_test = '''    def test_apps_status_includes_dynamic_notas(self):
        with tempfile.TemporaryDirectory() as tempdir:
            with patch("control_center.status._http_check", return_value=(True, 200)):
                apps = _apps_status(Path(tempdir))'''
new_test = '''    def test_apps_status_includes_dynamic_notas(self):
        with tempfile.TemporaryDirectory() as tempdir:
            # Sin sesion nginx protege con 302 a /login; el backend sano
            # responde 200 a su /health directo en loopback.
            with patch(
                "control_center.status._http_check",
                side_effect=[(True, 302), (True, 200)] * 3,
            ):
                apps = _apps_status(Path(tempdir))'''
assert s.count(old_test) == 1, "test notas no encontrado"
s = s.replace(old_test, new_test)
p.write_text(s)
print("test_status.py OK")

# --- 4. tests/test_auth.py: tests del endpoint /auth/check ---
p = Path("tests/test_auth.py")
s = p.read_text()
anchor = "    def test_unknown_account_does_not_authenticate(self):"
assert s.count(anchor) == 1, "anchor test_auth no encontrado"
new_tests = '''    def test_auth_check_requires_login(self):
        response = self.client.get("/auth/check")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()["error"], "autenticacion_requerida")

    def test_auth_check_with_login(self):
        token = self.csrf_token()
        self.client.post(
            "/login",
            data={"csrf_token": token, "username": "admin", "password": "correct horse battery staple"},
        )
        response = self.client.get("/auth/check")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["authenticated"])

'''
s = s.replace(anchor, new_tests + anchor)
p.write_text(s)
print("test_auth.py OK")

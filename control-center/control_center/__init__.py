"""Control Center application factory."""

import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask, abort, jsonify, redirect, request, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from .auth import auth_bp
from .backup import backup_bp
from .db import close_db, init_db
from .files import files_bp
from .scheduler import scheduler_bp
from .status import collect_status


def _load_secret_key(data_dir: Path) -> str:
    data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(data_dir, 0o700)
    except OSError:
        pass
    key_path = data_dir / "secret_key"
    try:
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        key = key_path.read_text(encoding="ascii").strip()
        if len(key) < 64:
            raise RuntimeError("La clave de sesión existente no es válida.")
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
        return key

    key = secrets.token_hex(32)
    with os.fdopen(fd, "w", encoding="ascii") as secret_file:
        secret_file.write(key)
        secret_file.write("\n")
    return key


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    # Nginx es el unico proxy de confianza: el backend solo escucha en
    # 127.0.0.1, asi que X-Forwarded-For / X-Forwarded-Proto vienen de el.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=0, x_port=0, x_prefix=0)
    default_data_dir = Path(
        os.environ.get("CC_DATA_DIR", str(Path.home() / "servidor" / "control-center-data"))
    ).expanduser()
    app.config.from_mapping(
        DATABASE=str(default_data_dir / "control-center.sqlite3"),
        SECRET_KEY=(
            test_config["SECRET_KEY"]
            if test_config and "SECRET_KEY" in test_config
            else _load_secret_key(default_data_dir)
        ),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        SESSION_COOKIE_SECURE=os.environ.get("CC_COOKIE_SECURE", "1") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
        MAX_CONTENT_LENGTH=64 * 1024 * 1024,
    )
    if test_config:
        app.config.update(test_config)

    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)
    init_db(app)
    app.register_blueprint(auth_bp)
    app.register_blueprint(backup_bp)
    app.register_blueprint(files_bp)
    app.register_blueprint(scheduler_bp)

    @app.before_request
    def protect_state_changes():
        if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
            return None
        supplied = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not supplied or not expected or not secrets.compare_digest(supplied, expected):
            abort(400, description="Token de seguridad inválido. Recarga la página e inténtalo de nuevo.")
        return None

    @app.before_request
    def ensure_csrf_token():
        if not session.get("csrf_token"):
            session["csrf_token"] = secrets.token_urlsafe(32)
        return None

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self'; img-src 'self' data:; "
            "form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
        )
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.get("/")
    def index():
        if not session.get("user_id"):
            return redirect(url_for("auth.login"))
        return redirect(url_for("auth.dashboard"))

    @app.get("/api/status")
    def api_status():
        if not session.get("user_id"):
            return jsonify({"error": "autenticacion_requerida"}), 401
        home = Path.home()
        return jsonify(
            collect_status(
                server_root=home / "servidor",
                shared_root=home / "storage" / "shared" / "Servidor",
                backup_log=home / "servidor" / "scripts" / "respaldo.log",
            )
        )

    return app

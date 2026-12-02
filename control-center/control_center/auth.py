"""Login routes and the first protected dashboard page."""

import secrets
import time
from functools import wraps

from flask import Blueprint, flash, jsonify, redirect, render_template, request, session, url_for

from .db import audit, get_db, verify_password


auth_bp = Blueprint("auth", __name__)
WINDOW_SECONDS = 15 * 60
MAX_FAILURES = 5


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)

    return wrapped


def _limited(db, remote_addr: str, now: int) -> bool:
    db.execute("DELETE FROM failed_logins WHERE attempted_at < ?", (now - WINDOW_SECONDS,))
    row = db.execute(
        "SELECT COUNT(*) AS total FROM failed_logins WHERE remote_addr = ? AND attempted_at >= ?",
        (remote_addr, now - WINDOW_SECONDS),
    ).fetchone()
    return row["total"] >= MAX_FAILURES


@auth_bp.get("/auth/check")
def auth_check():
    """Comprobacion de sesion para nginx auth_request (hallazgo 1).

    200 si hay sesion iniciada en el panel, 401 si no. Solo lectura;
    no crea usuario ni toca la base de datos.
    """
    if not session.get("user_id"):
        return jsonify({"error": "autenticacion_requerida"}), 401
    return jsonify({"authenticated": True, "username": session.get("username", "")})


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return redirect(url_for("auth.dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "")[:80].strip()
        password = request.form.get("password", "")
        if len(password) > 1024:
            flash("La contraseña no puede superar 1024 caracteres.", "error")
            return render_template("login.html"), 400
        remote_addr = (request.remote_addr or "unknown")[:80]
        now = int(time.time())
        db = get_db()

        if _limited(db, remote_addr, now):
            audit(db, "anonymous", "login", "rate_limited")
            db.commit()
            flash("Demasiados intentos. Espera 15 minutos antes de volver a intentarlo.", "error")
            return render_template("login.html"), 429

        user = db.execute("SELECT id, username, password_hash FROM users WHERE username = ?", (username,)).fetchone()
        valid = bool(user and verify_password(password, user["password_hash"]))
        if valid:
            db.execute("DELETE FROM failed_logins WHERE remote_addr = ?", (remote_addr,))
            session.clear()
            session.permanent = True
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["csrf_token"] = secrets.token_urlsafe(32)
            audit(db, user["username"], "login", "success")
            db.commit()
            return redirect(url_for("auth.dashboard"))

        db.execute(
            "INSERT INTO failed_logins (username, remote_addr, attempted_at) VALUES (?, ?, ?)",
            (username or "unknown", remote_addr, now),
        )
        audit(db, "anonymous", "login", "failure")
        db.commit()
        flash("Usuario o contraseña incorrectos.", "error")

    return render_template("login.html")


@auth_bp.get("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html", username=session.get("username", "admin"))


@auth_bp.post("/logout")
@login_required
def logout():
    db = get_db()
    audit(db, session.get("username", "admin"), "logout", "success")
    db.commit()
    session.clear()
    flash("Sesión cerrada.", "success")
    return redirect(url_for("auth.login"))

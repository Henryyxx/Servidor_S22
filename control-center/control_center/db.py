"""SQLite access and schema for authentication and the administrative audit trail."""

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from pathlib import Path

from flask import current_app, g


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        db_path = Path(current_app.config["DATABASE"])
        db_path.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(db_path, timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        g.db.execute("PRAGMA journal_mode = WAL")
        try:
            os.chmod(db_path, 0o600)
        except OSError:
            pass
    return g.db


def close_db(_error: BaseException | None = None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(app) -> None:
    with app.app_context():
        db = get_db()
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS failed_logins (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL,
                remote_addr TEXT NOT NULL,
                attempted_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS failed_logins_recent
                ON failed_logins(remote_addr, attempted_at);
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY,
                occurred_at INTEGER NOT NULL,
                actor TEXT NOT NULL,
                operation TEXT NOT NULL,
                result TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS audit_log_recent ON audit_log(occurred_at);
            CREATE TABLE IF NOT EXISTS backup_runs (
                id INTEGER PRIMARY KEY,
                actor TEXT NOT NULL,
                started_at INTEGER NOT NULL,
                finished_at INTEGER,
                status TEXT NOT NULL,
                exit_code INTEGER,
                error TEXT NOT NULL DEFAULT '',
                output_tail TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS backup_runs_recent ON backup_runs(started_at DESC);
            CREATE TABLE IF NOT EXISTS managed_tasks (
                task_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                task_type TEXT NOT NULL,
                schedule TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                actor TEXT NOT NULL
            );
            """
        )
        db.commit()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    n, r, p, dklen = 16384, 8, 1, 64
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=dklen)
    return "scrypt${}${}${}${}${}".format(
        n,
        r,
        p,
        salt.hex(),
        digest.hex(),
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, n, r, p, salt_hex, digest_hex = encoded.split("$", 5)
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError, MemoryError):
        return False


def create_admin(db: sqlite3.Connection, username: str, password: str) -> None:
    db.execute(
        "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
        (username, hash_password(password), int(time.time())),
    )


def audit(db: sqlite3.Connection, actor: str, operation: str, result: str, detail: str = "") -> None:
    db.execute(
        "INSERT INTO audit_log (occurred_at, actor, operation, result, detail) VALUES (?, ?, ?, ?, ?)",
        (int(time.time()), actor[:80], operation[:80], result[:40], detail[:500]),
    )

"""Constrained file browser and operations for the two approved Termux roots."""

import errno
import os
import stat
from datetime import datetime
from pathlib import Path

from flask import Blueprint, current_app, jsonify, redirect, render_template, request, send_file, session, url_for

from .db import audit, get_db


files_bp = Blueprint("files", __name__)


class InvalidPath(ValueError):
    pass


# Carpeta de datos privados del panel (clave de sesion y SQLite).
# Nunca debe aparecer en el explorador, aunque este dentro de ~/servidor.
BLOCKED_TOP_LEVEL = {"control-center-data"}


class OutsideRoot(PermissionError):
    pass


def _roots() -> dict[str, tuple[str, Path]]:
    configured = current_app.config.get("FILE_ROOTS")
    if configured is not None:
        return {key: (key, Path(value)) for key, value in configured.items()}
    home = Path.home()
    return {
        "server": ("Servidor privado", home / "servidor"),
        "shared": ("Almacenamiento compartido", home / "storage" / "shared" / "Servidor"),
    }


def _root(root_id: str) -> tuple[str, Path]:
    entry = _roots().get(root_id)
    if not entry:
        raise InvalidPath("Raíz no autorizada.")
    label, raw_path = entry
    try:
        root = raw_path.resolve(strict=True)
    except OSError as exc:
        raise FileNotFoundError("La raíz autorizada no está disponible.") from exc
    if not root.is_dir():
        raise FileNotFoundError("La raíz autorizada no es un directorio.")
    return label, root


def _check_blocked(root_id: str, parts: tuple[str, ...]) -> None:
    if root_id == "server" and parts and parts[0] in BLOCKED_TOP_LEVEL:
        raise OutsideRoot("La carpeta de datos del panel no esta disponible en el explorador.")


def _relative_parts(raw: str) -> tuple[str, ...]:
    if not raw:
        return ()
    if raw.startswith("/") or "\\" in raw or "\x00" in raw:
        raise InvalidPath("Ruta no válida.")
    parts = raw.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise InvalidPath("Ruta no válida.")
    return tuple(parts)


def _safe_path(root_id: str, relative: str, *, allow_missing_last: bool = False) -> tuple[Path, Path]:
    _label, root = _root(root_id)
    parts = _relative_parts(relative)
    _check_blocked(root_id, parts)
    candidate = root
    for index, part in enumerate(parts):
        candidate = candidate / part
        try:
            metadata = candidate.lstat()
        except FileNotFoundError:
            if allow_missing_last and index == len(parts) - 1:
                break
            raise
        if stat.S_ISLNK(metadata.st_mode):
            raise OutsideRoot("No se permite navegar ni operar sobre enlaces simbólicos.")
        if index < len(parts) - 1 and not stat.S_ISDIR(metadata.st_mode):
            raise NotADirectoryError("La ruta contiene un componente que no es carpeta.")
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise OutsideRoot("La ruta está fuera de la raíz autorizada.") from exc
    return root, candidate


def _valid_name(raw: str) -> str:
    name = raw.strip()
    if (
        not name
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or "\x00" in name
        or any(ord(char) < 32 for char in name)
        or len(os.fsencode(name)) > 255
    ):
        raise InvalidPath("Nombre no válido.")
    return name


def _audit_operation(operation: str, result: str, detail: str) -> None:
    db = get_db()
    audit(db, session.get("username", "admin"), operation, result, detail)
    db.commit()


def _failure(operation: str, detail: str, message: str, status_code: int):
    try:
        _audit_operation(operation, "error", detail)
    except Exception:
        pass
    return jsonify({"error": message}), status_code


def _api_login_required():
    if session.get("user_id"):
        return None
    return jsonify({"error": "autenticacion_requerida"}), 401


@files_bp.before_request
def require_login_for_file_routes():
    if session.get("user_id"):
        return None
    if request.path.startswith("/api/files"):
        return jsonify({"error": "autenticacion_requerida"}), 401
    return redirect(url_for("auth.login"))


@files_bp.get("/files")
def file_browser():
    return render_template("files.html", username=session.get("username", "admin"))


@files_bp.get("/api/files")
def list_files():
    login_response = _api_login_required()
    if login_response:
        return login_response
    root_id = request.args.get("root", "")
    relative = request.args.get("path", "")
    try:
        label, root = _root(root_id)
        _resolved_root, folder = _safe_path(root_id, relative)
        if not folder.is_dir():
            return jsonify({"error": "La ruta no es una carpeta."}), 400
        entries = []
        with os.scandir(folder) as iterator:
            for entry in iterator:
                if len(entries) >= 501:
                    break
                if not relative and root_id == "server" and entry.name in BLOCKED_TOP_LEVEL:
                    continue
                try:
                    metadata = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                is_link = stat.S_ISLNK(metadata.st_mode)
                if is_link:
                    kind = "symlink"
                elif stat.S_ISDIR(metadata.st_mode):
                    kind = "directory"
                elif stat.S_ISREG(metadata.st_mode):
                    kind = "file"
                else:
                    kind = "other"
                relative_path = f"{relative}/{entry.name}" if relative else entry.name
                entries.append(
                    {
                        "name": entry.name,
                        "path": relative_path,
                        "kind": kind,
                        "size_bytes": metadata.st_size if kind == "file" else None,
                        "modified_at": datetime.fromtimestamp(metadata.st_mtime).astimezone().isoformat(timespec="seconds"),
                        "blocked": is_link or kind == "other",
                    }
                )
        entries.sort(key=lambda item: (item["kind"] != "directory", item["name"].casefold()))
        truncated = len(entries) > 500
        return jsonify(
            {
                "root": root_id,
                "root_label": label,
                "path": relative,
                "entries": entries[:500],
                "truncated": truncated,
            }
        )
    except InvalidPath:
        return jsonify({"error": "Ruta o raíz no autorizada."}), 400
    except OutsideRoot:
        return jsonify({"error": "La ruta queda fuera de los directorios permitidos."}), 403
    except FileNotFoundError:
        return jsonify({"error": "La carpeta no existe o no está disponible."}), 404
    except NotADirectoryError:
        return jsonify({"error": "La ruta no es una carpeta."}), 400
    except OSError:
        return jsonify({"error": "No se pudo leer la carpeta."}), 403


@files_bp.get("/api/files/download")
def download_file():
    login_response = _api_login_required()
    if login_response:
        return login_response
    root_id = request.args.get("root", "")
    relative = request.args.get("path", "")
    try:
        _root_path, path = _safe_path(root_id, relative)
        if not stat.S_ISREG(path.lstat().st_mode):
            return jsonify({"error": "Solo se pueden descargar archivos normales."}), 400
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(path, flags)
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            os.close(descriptor)
            return jsonify({"error": "Solo se pueden descargar archivos normales."}), 400
        file_object = os.fdopen(descriptor, "rb")
        return send_file(file_object, as_attachment=True, download_name=path.name, mimetype="application/octet-stream")
    except InvalidPath:
        return jsonify({"error": "Ruta o raíz no autorizada."}), 400
    except OutsideRoot:
        return jsonify({"error": "La ruta queda fuera de los directorios permitidos."}), 403
    except FileNotFoundError:
        return jsonify({"error": "El archivo no existe."}), 404
    except OSError:
        return jsonify({"error": "No se pudo leer el archivo."}), 403


@files_bp.post("/api/files/folder")
def create_folder():
    root_id = request.form.get("root", "")
    relative = request.form.get("path", "")
    name = request.form.get("name", "")
    detail = f"{root_id}:{relative}/{name}"[:500]
    try:
        name = _valid_name(name)
        _root_path, parent = _safe_path(root_id, relative)
        if not parent.is_dir():
            return _failure("create_folder", detail, "La ruta no es una carpeta.", 400)
        target = parent / name
        _safe_path(root_id, f"{relative}/{name}" if relative else name, allow_missing_last=True)
        target.mkdir(mode=0o700)
        _audit_operation("create_folder", "success", detail)
        return jsonify({"ok": True})
    except InvalidPath:
        return _failure("create_folder", detail, "Ruta o nombre no válido.", 400)
    except OutsideRoot:
        return _failure("create_folder", detail, "La ruta queda fuera de los directorios permitidos.", 403)
    except FileExistsError:
        return _failure("create_folder", detail, "Ya existe un archivo o carpeta con ese nombre.", 409)
    except FileNotFoundError:
        return _failure("create_folder", detail, "La carpeta de destino no existe.", 404)
    except PermissionError:
        return _failure("create_folder", detail, "No hay permiso para crear la carpeta.", 403)
    except OSError:
        return _failure("create_folder", detail, "No se pudo crear la carpeta.", 500)


@files_bp.post("/api/files/upload")
def upload_file():
    root_id = request.form.get("root", "")
    relative = request.form.get("path", "")
    uploaded = request.files.get("file")
    raw_name = uploaded.filename if uploaded else ""
    detail = f"{root_id}:{relative}/{raw_name}"[:500]
    try:
        if not uploaded or not raw_name:
            raise InvalidPath("Falta el archivo.")
        name = _valid_name(raw_name)
        _root_path, folder = _safe_path(root_id, relative)
        if not folder.is_dir():
            return _failure("upload_file", detail, "La ruta no es una carpeta.", 400)
        target = folder / name
        _safe_path(root_id, f"{relative}/{name}" if relative else name, allow_missing_last=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(target, flags, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as destination:
                while True:
                    chunk = uploaded.stream.read(1024 * 1024)
                    if not chunk:
                        break
                    destination.write(chunk)
        except Exception:
            try:
                target.unlink()
            except OSError:
                pass
            raise
        _audit_operation("upload_file", "success", detail)
        return jsonify({"ok": True})
    except InvalidPath:
        return _failure("upload_file", detail, "Archivo, ruta o nombre no válido.", 400)
    except OutsideRoot:
        return _failure("upload_file", detail, "La ruta queda fuera de los directorios permitidos.", 403)
    except FileExistsError:
        return _failure("upload_file", detail, "Ya existe un archivo con ese nombre; no se sobrescribió.", 409)
    except FileNotFoundError:
        return _failure("upload_file", detail, "La carpeta de destino no existe.", 404)
    except PermissionError:
        return _failure("upload_file", detail, "No hay permiso para escribir en esa carpeta.", 403)
    except OSError:
        return _failure("upload_file", detail, "No se pudo guardar el archivo.", 500)


@files_bp.post("/api/files/rename")
def rename_entry():
    root_id = request.form.get("root", "")
    relative = request.form.get("path", "")
    new_name = request.form.get("new_name", "")
    detail = f"{root_id}:{relative} -> {new_name}"[:500]
    try:
        parts = _relative_parts(relative)
        if not parts:
            raise InvalidPath("No se puede renombrar la raíz.")
        new_name = _valid_name(new_name)
        parent_relative = "/".join(parts[:-1])
        _root_path, parent = _safe_path(root_id, parent_relative)
        source = parent / parts[-1]
        source_info = source.lstat()
        if stat.S_ISLNK(source_info.st_mode) or not (stat.S_ISDIR(source_info.st_mode) or stat.S_ISREG(source_info.st_mode)):
            raise InvalidPath("Tipo de archivo no permitido.")
        destination = parent / new_name
        _safe_path(root_id, f"{parent_relative}/{new_name}" if parent_relative else new_name, allow_missing_last=True)
        if destination.exists() or destination.is_symlink():
            return _failure("rename_entry", detail, "Ya existe un elemento con ese nombre.", 409)
        os.rename(source, destination)
        _audit_operation("rename_entry", "success", detail)
        return jsonify({"ok": True})
    except InvalidPath:
        return _failure("rename_entry", detail, "Ruta, tipo de archivo o nombre no válido.", 400)
    except OutsideRoot:
        return _failure("rename_entry", detail, "La ruta queda fuera de los directorios permitidos.", 403)
    except FileNotFoundError:
        return _failure("rename_entry", detail, "El elemento de origen no existe.", 404)
    except PermissionError:
        return _failure("rename_entry", detail, "No hay permiso para renombrar el elemento.", 403)
    except OSError:
        return _failure("rename_entry", detail, "No se pudo renombrar el elemento.", 500)


@files_bp.post("/api/files/delete")
def delete_entry():
    root_id = request.form.get("root", "")
    relative = request.form.get("path", "")
    detail = f"{root_id}:{relative}"[:500]
    try:
        parts = _relative_parts(relative)
        if not parts:
            raise InvalidPath("No se puede eliminar la raíz.")
        _root_path, target = _safe_path(root_id, relative)
        metadata = target.lstat()
        if stat.S_ISLNK(metadata.st_mode):
            raise OutsideRoot("No se permite eliminar enlaces simbólicos.")
        if stat.S_ISDIR(metadata.st_mode):
            target.rmdir()
        elif stat.S_ISREG(metadata.st_mode):
            target.unlink()
        else:
            raise InvalidPath("Tipo de archivo no permitido.")
        _audit_operation("delete_entry", "success", detail)
        return jsonify({"ok": True})
    except InvalidPath:
        return _failure("delete_entry", detail, "Ruta o tipo de archivo no válido.", 400)
    except OutsideRoot:
        return _failure("delete_entry", detail, "No se permiten enlaces simbólicos ni rutas externas.", 403)
    except FileNotFoundError:
        return _failure("delete_entry", detail, "El elemento no existe.", 404)
    except OSError as exc:
        if exc.errno == errno.ENOTEMPTY:
            return _failure("delete_entry", detail, "La carpeta no está vacía.", 409)
        if isinstance(exc, PermissionError):
            return _failure("delete_entry", detail, "No hay permiso para eliminar el elemento.", 403)
        return _failure("delete_entry", detail, "No se pudo eliminar el elemento.", 500)

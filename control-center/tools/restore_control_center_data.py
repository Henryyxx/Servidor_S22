"""Verificar y restaurar un snapshot de Control Center en un destino seguro.

Uso habitual (solo verifica y copia a un directorio temporal, sin tocar
los datos vivos):

    python tools/restore_control_center_data.py ~/servidor/backups/control-center-data/control-center-20261115T000000000000

Para restaurar a una carpeta concreta:

    python tools/restore_control_center_data.py <snapshot> --dest /tmp/restauracion-prueba

La herramienta NUNCA escribe en ~/servidor/control-center-data por si
sola. Para aplicar una restauracion a los datos vivos hay que seguir
el procedimiento documentado en README.md (parar el servicio, guardar
una copia de los datos actuales, copiar los archivos verificados,
permisos 600/700 y volver a arrancar). No hay --apply automatico.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path


def verify_snapshot(snapshot: Path) -> dict:
    snapshot = snapshot.expanduser()
    if snapshot.is_symlink():
        raise ValueError("El snapshot no puede ser un enlace simbolico.")
    if not snapshot.is_dir():
        raise FileNotFoundError("La ruta del snapshot no es una carpeta.")
    database = snapshot / "control-center.sqlite3"
    secret_key = snapshot / "secret_key"
    if not database.is_file() or not secret_key.is_file():
        raise FileNotFoundError("El snapshot no contiene la base de datos o la clave.")
    if database.is_symlink() or secret_key.is_symlink():
        raise ValueError("No se aceptan enlaces simbolicos dentro del snapshot.")
    key = secret_key.read_text(encoding="ascii").strip()
    if len(key) < 64:
        raise ValueError("La clave del snapshot es demasiado corta.")
    conn = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=10)
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            raise ValueError(f"La base de datos no paso integrity_check: {integrity}")
        tables = [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()]
    finally:
        conn.close()
    return {"database": str(database), "key_length": len(key), "tables": tables}


def restore_to(snapshot: Path, dest: Path) -> Path:
    info = verify_snapshot(snapshot)
    dest = dest.expanduser()
    if dest.is_symlink():
        raise ValueError("El destino no puede ser un enlace simbólico.")
    if dest.exists():
        # Un directorio vacio (p. ej. creado por mkdtemp) si se acepta.
        if not dest.is_dir() or any(dest.iterdir()):
            raise FileExistsError(f"El destino ya existe: {dest}")
    else:
        dest.mkdir(mode=0o700, parents=True)
    try:
        os.chmod(dest, 0o700)
    except OSError:
        pass
    for name in ("control-center.sqlite3", "secret_key"):
        shutil.copyfile(snapshot / name, dest / name)
        os.chmod(dest / name, 0o600)
    # Verificar la copia restaurada, no solo el original.
    verify_snapshot(dest)
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="Carpeta del snapshot a restaurar")
    parser.add_argument("--dest", type=Path, default=None,
                        help="Carpeta de destino (por defecto, un directorio temporal)")
    args = parser.parse_args(argv)

    live = Path.home() / "servidor" / "control-center-data"
    if args.dest is not None:
        try:
            if args.dest.expanduser().resolve() == live.resolve():
                print("ERROR: no se restaura directamente a los datos vivos. "
                      "Usa un destino temporal y sigue el procedimiento de README.md.", file=sys.stderr)
                return 2
        except OSError:
            pass

    try:
        info = verify_snapshot(args.snapshot)
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"ERROR: snapshot no valido: {exc}", file=sys.stderr)
        return 1
    print(f"Snapshot valido: {args.snapshot}")
    print(f"  clave: {info['key_length']} caracteres")
    print(f"  tablas: {', '.join(info['tables']) or '(ninguna)'}")

    dest = args.dest
    if dest is None:
        dest = Path(tempfile.mkdtemp(prefix="restore-control-center-"))
        print(f"Restaurando a directorio temporal: {dest}")
    try:
        restored = restore_to(args.snapshot, dest)
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"ERROR: no se pudo restaurar: {exc}", file=sys.stderr)
        return 1
    print(f"Restauracion verificada en: {restored}")
    print("No se tocaron los datos vivos. Para aplicarlos, sigue README.md > Restauracion.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

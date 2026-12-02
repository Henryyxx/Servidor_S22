"""Create a private, consistent local snapshot of Control Center's SQLite data."""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path


def create_snapshot(data_dir: Path, backup_root: Path) -> Path:
    data_dir = data_dir.expanduser()
    backup_root = backup_root.expanduser()
    database = data_dir / "control-center.sqlite3"
    secret_key = data_dir / "secret_key"

    if data_dir.is_symlink() or database.is_symlink() or secret_key.is_symlink():
        raise ValueError("No se aceptan enlaces simbólicos en los datos del panel.")
    if not database.is_file() or not secret_key.is_file():
        raise FileNotFoundError("Faltan la base de datos o la clave privada del panel.")

    backup_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if backup_root.is_symlink():
        raise ValueError("La carpeta de respaldos no puede ser un enlace simbólico.")
    os.chmod(backup_root, 0o700)

    stamp = datetime.now().astimezone().strftime("%Y%m%dT%H%M%S%f")
    destination = backup_root / f"control-center-{stamp}"
    if destination.exists():
        raise FileExistsError(f"Ya existe el respaldo {destination}.")

    temporary = Path(tempfile.mkdtemp(prefix=".control-center-tmp-", dir=backup_root))
    os.chmod(temporary, 0o700)
    try:
        source = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=10)
        target = sqlite3.connect(temporary / "control-center.sqlite3")
        try:
            source.backup(target)
            target.commit()
        finally:
            target.close()
            source.close()

        shutil.copyfile(secret_key, temporary / "secret_key")
        os.chmod(temporary / "control-center.sqlite3", 0o600)
        os.chmod(temporary / "secret_key", 0o600)
        os.replace(temporary, destination)
        os.chmod(destination, 0o700)
        return destination
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def prune_snapshots(backup_root: Path, keep: int = 7) -> list[Path]:
    """Elimina los snapshots completos mas antiguos, conserva los ultimos `keep`."""
    backup_root = backup_root.expanduser()
    if not backup_root.is_dir():
        return []
    snapshots = sorted(
        (p for p in backup_root.glob("control-center-*") if p.is_dir() and not p.is_symlink()),
        key=lambda p: p.name,
        reverse=True,
    )
    to_delete = snapshots[keep:]
    for old in to_delete:
        shutil.rmtree(old, ignore_errors=True)
    return to_delete


def main() -> int:
    home = Path.home()
    data_dir = Path(os.environ.get("CC_DATA_DIR", home / "servidor" / "control-center-data"))
    backup_root = home / "servidor" / "backups" / "control-center-data"
    try:
        snapshot = create_snapshot(data_dir, backup_root)
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"ERROR: {exc}")
        return 1
    print(f"Respaldo local creado: {snapshot}")
    print("Contiene la base de datos y la clave de sesión; mantenlo privado.")
    pruned = prune_snapshots(backup_root, keep=7)
    if pruned:
        print(f"Poda: se eliminaron {len(pruned)} snapshot(s) antiguos, se conservan los 7 mas recientes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

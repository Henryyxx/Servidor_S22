"""Create the initial Control Center administrator without storing plaintext."""

import getpass
import sys

from control_center import create_app
from control_center.db import create_admin, get_db


def main() -> int:
    app = create_app()
    with app.app_context():
        db = get_db()
        if db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            print("Ya existe un administrador. No se realizaron cambios.")
            return 1

        print("Configura la contraseña del usuario admin (mínimo 12 caracteres).")
        first = getpass.getpass("Contraseña: ")
        second = getpass.getpass("Repite la contraseña: ")
        if len(first) < 12:
            print("La contraseña debe tener al menos 12 caracteres.", file=sys.stderr)
            return 2
        if len(first) > 1024:
            print("La contraseña no puede superar 1024 caracteres.", file=sys.stderr)
            return 2
        if first != second:
            print("Las contraseñas no coinciden.", file=sys.stderr)
            return 2

        create_admin(db, "admin", first)
        db.commit()
        print("Administrador creado. La contraseña no se guardó en texto claro.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Genera una cookie de sesion valida SOLO para verificar con-sesion (2026-11-16).

Usa la propia app (create_app) y su SECRET_KEY local; la cookie no sale
del S22, se guarda con modo 600 y se borra tras la verificacion. Solo GET.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path.home() / "servidor" / "control-center"))
from control_center import create_app  # noqa: E402

app = create_app()
serializer = app.session_interface.get_signing_serializer(app)
cookie = serializer.dumps(
    {"user_id": 1, "username": "admin", "csrf_token": "solo-verificacion", "_permanent": True}
)
out = Path.home() / "servidor" / "control-center-data" / ".test-cookie-20261116"
fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    f.write(cookie)
print(f"cookie escrita en {out} ({len(cookie)} caracteres, modo 600)")

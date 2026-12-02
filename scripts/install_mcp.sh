#!/data/data/com.termux/files/usr/bin/sh
# Instala el servicio runit "mcp" (servidor MCP en 127.0.0.1:8770).
# Uso: ~/servidor/scripts/install_mcp.sh
# Hace: comprueba dependencias, corre las pruebas, crea el token (si no existe),
# crea el servicio y lo habilita. NO toca nginx ni ningun otro servicio, y no
# reemplaza un servicio mcp que ya exista. El token nunca se imprime.
set -eu

PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
SERVIDOR="$HOME/servidor"
PROJECT="$SERVIDOR/apps/mcp"
PYTHON="$SERVIDOR/control-center/.venv/bin/python"
DATA="$SERVIDOR/control-center-data"
TOKEN_FILE="$DATA/mcp.token"
SERVICE="$PREFIX/var/service/mcp"

if [ ! -f "$PROJECT/server.py" ] || [ ! -f "$PROJECT/test_mcp.py" ]; then
    echo "Faltan server.py y/o test_mcp.py en $PROJECT" >&2
    exit 1
fi
if [ ! -x "$PYTHON" ]; then
    echo "No encuentro el Python del entorno virtual: $PYTHON" >&2
    exit 1
fi
if ! "$PYTHON" -c "import flask, waitress" 2>/dev/null; then
    echo "Al venv le falta Flask o waitress (revisa control-center/requirements.txt)." >&2
    exit 1
fi
if [ ! -x "$PREFIX/bin/sv-enable" ] || [ ! -x "$PREFIX/bin/sv" ]; then
    echo "Falta termux-services (pkg install termux-services)." >&2
    exit 1
fi
if [ ! -x "$PREFIX/share/termux-services/svlogger" ]; then
    echo "No encuentro el registrador de termux-services." >&2
    exit 1
fi
if [ -e "$SERVICE" ] || [ -L "$SERVICE" ]; then
    echo "Ya existe $SERVICE; no lo voy a reemplazar." >&2
    exit 1
fi

echo "== Pruebas =="
( cd "$PROJECT" && "$PYTHON" -m unittest test_mcp ) || {
    echo "Las pruebas fallaron: no se instala el servicio." >&2
    exit 1
}

echo "== Token =="
mkdir -p "$DATA"
if [ -s "$TOKEN_FILE" ]; then
    echo "Ya existe $TOKEN_FILE; no se cambia."
else
    ( umask 077; "$PYTHON" -c 'import secrets; print(secrets.token_hex(32))' > "$TOKEN_FILE" )
    echo "Token nuevo (64 caracteres hex) guardado en $TOKEN_FILE"
fi
chmod 600 "$TOKEN_FILE"

echo "== Servicio =="
mkdir -p "$SERVICE/log"
cp "$SERVIDOR/servicios/mcp-run.sh" "$SERVICE/run"
cat > "$SERVICE/log/run" <<EOF
#!/data/data/com.termux/files/usr/bin/sh
exec "$PREFIX/share/termux-services/svlogger"
EOF
chmod 700 "$SERVICE/run" "$SERVICE/log/run"

export SVDIR="$PREFIX/var/service"
export LOGDIR="$PREFIX/var/log"
if ! "$PREFIX/bin/sv-enable" mcp; then
    echo "No se pudo habilitar el servicio. Archivos creados en $SERVICE." >&2
    exit 1
fi
sleep 3
"$PREFIX/bin/sv" status mcp || true
curl -s --max-time 5 http://127.0.0.1:8770/health || echo "(sin respuesta en /health: revisa sv status mcp)"
echo
echo "Listo. Siguiente: agregar 'location = /mcp' a nginx-panel.conf (ver README-MCP.md)."

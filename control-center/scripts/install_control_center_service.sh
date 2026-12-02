#!/data/data/com.termux/files/usr/bin/sh
set -eu

PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
PROJECT="$HOME/servidor/control-center"
SERVICE="$PREFIX/var/service/control-center"
PYTHON="$PROJECT/.venv/bin/python"

if [ ! -x "$PYTHON" ]; then
    echo "No encuentro el Python del entorno virtual: $PYTHON" >&2
    exit 1
fi
if [ ! -x "$PREFIX/bin/sv-enable" ] || [ ! -x "$PREFIX/bin/sv" ]; then
    echo "Falta termux-services. Instálalo con: pkg install termux-services" >&2
    echo "Después cierra y vuelve a abrir Termux y ejecuta este instalador otra vez." >&2
    exit 1
fi
if [ ! -x "$PREFIX/share/termux-services/svlogger" ]; then
    echo "No encuentro el registrador de termux-services en $PREFIX/share/termux-services/svlogger." >&2
    exit 1
fi
if [ -e "$SERVICE" ] || [ -L "$SERVICE" ]; then
    echo "Ya existe $SERVICE; no lo voy a reemplazar." >&2
    exit 1
fi

mkdir -p "$SERVICE/log"
cat > "$SERVICE/run" <<EOF
#!/data/data/com.termux/files/usr/bin/sh
exec 2>&1
cd "$PROJECT"
export CC_BIND=127.0.0.1
export CC_PORT=8765
export CC_COOKIE_SECURE=1
exec "$PYTHON" "$PROJECT/run.py"
EOF
cat > "$SERVICE/log/run" <<EOF
#!/data/data/com.termux/files/usr/bin/sh
exec "$PREFIX/share/termux-services/svlogger"
EOF
chmod 700 "$SERVICE/run" "$SERVICE/log/run"

export SVDIR="$PREFIX/var/service"
export LOGDIR="$PREFIX/var/log"
if ! "$PREFIX/bin/sv-enable" control-center; then
    echo "No se pudo habilitar el servicio. Archivos creados en $SERVICE." >&2
    exit 1
fi
sleep 2
"$PREFIX/bin/sv" status control-center
echo "Control Center quedó habilitado y ligado solo a 127.0.0.1:8765."

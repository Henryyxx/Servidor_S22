#!/data/data/com.termux/files/usr/bin/sh
set -eu

PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
BOOT_DIR="$HOME/.termux/boot"
BOOT_SCRIPT="$BOOT_DIR/20-control-center-services"
START_SERVICES="$PREFIX/etc/profile.d/start-services.sh"

if [ ! -r "$START_SERVICES" ]; then
    echo "No encuentro $START_SERVICES. Instala termux-services y vuelve a abrir Termux." >&2
    exit 1
fi
if [ -e "$BOOT_SCRIPT" ] || [ -L "$BOOT_SCRIPT" ]; then
    echo "Ya existe $BOOT_SCRIPT; no lo voy a reemplazar." >&2
    exit 1
fi

mkdir -p "$BOOT_DIR"
cat > "$BOOT_SCRIPT" <<EOF
#!/data/data/com.termux/files/usr/bin/sh
export PREFIX="$PREFIX"
export PATH="$PREFIX/bin:\$PATH"
if command -v termux-wake-lock >/dev/null 2>&1; then
    termux-wake-lock
fi
. "$START_SERVICES"
EOF
chmod 700 "$BOOT_SCRIPT"
echo "Creado $BOOT_SCRIPT. Abre Termux:Boot una vez y permite el inicio automático."
echo "Este script inicia servicios habilitados; no habilita ni modifica crond."

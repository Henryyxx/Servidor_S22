#!/data/data/com.termux/files/usr/bin/sh
# start-services.sh — levanta el servidor S22 de forma idempotente.
# Creado 2026-11-19: Enrique intento correr ~/servidor/scripts/start-services.sh
# y no existia (el arranque real era ~/.termux/boot/iniciar-cron).
# Uso: ~/servidor/scripts/start-services.sh  (desde Termux, tras abrir la app)
# No mata nada ni arranca demonios a mano: solo asegura wake-lock, que el
# supervisor runsvdir este corriendo UNA sola vez, y levanta con sv los
# servicios que esten caidos. No se tocan nginx (servicio generico, down por
# diseno: el panel usa control-center-https) ni ssh-agent (down por diseno).
set -u
PREFIX_DIR="/data/data/com.termux/files/usr"
HOME_DIR="/data/data/com.termux/files/home"
export PREFIX="$PREFIX_DIR"
export HOME="$HOME_DIR"
export PATH="$PREFIX_DIR/bin:$PATH"
export SVDIR="$PREFIX_DIR/var/service"
export LOGDIR="$PREFIX_DIR/var/log"

termux-wake-lock 2>/dev/null || true

if pgrep -f 'runsvdir.*var/service' >/dev/null 2>&1; then
  echo "runsvdir ya esta corriendo, no se arranca otro (dos supervisores crean procesos huerfanos)"
else
  echo "runsvdir no esta corriendo, arrancandolo..."
  . "$PREFIX_DIR/etc/profile.d/start-services.sh"
  sleep 3
fi

for svc in control-center control-center-https sshd crond mcp rclone-webdav; do
  if sv status "$svc" 2>/dev/null | grep -q '^run:'; then
    echo "$svc: ya en run"
  else
    echo "$svc: caido, levantando con sv up..."
    sv up "$svc" 2>&1 | head -2
  fi
done

sleep 2
echo "--- estado ---"
sv status control-center control-center-https sshd crond mcp rclone-webdav 2>&1
echo "--- comprobacion rapida ---"
curl -sk -o /dev/null -w "panel loopback: %{http_code}\n" --max-time 5 https://127.0.0.1:8766/
curl -sk -o /dev/null -w "panel Tailscale: %{http_code}\n" --max-time 5 https://100.82.177.72:8766/
curl -sk -o /dev/null -w "WebDAV: %{http_code}\n" --max-time 5 https://100.82.177.72:8080/

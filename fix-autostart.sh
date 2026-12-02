#!/data/data/com.termux/files/usr/bin/sh
# Fix autostart v2: sshd y crond pasan a ser gestionados por runit.
# v1 hizo rollback por un check /dev/tcp que sh de Termux no soporta;
# aqui el check es sv status + pgrep, y la prueba real de SSH se hace
# desde fuera (nueva conexion), no dentro del script.
# Log: ~/servidor/autostart-fix-20261116.log (se anexa)
exec >>/data/data/com.termux/files/home/servidor/autostart-fix-20261116.log 2>&1
echo "=== fix-autostart v2 inicio $(date) ==="
export PREFIX=/data/data/com.termux/files/usr
export HOME=/data/data/com.termux/files/home
export PATH="$PREFIX/bin:$PATH"
export SVDIR="$PREFIX/var/service"

cp "$SVDIR/sshd/down" "$HOME/servidor/sshd.down.bak-20261116-autostart" 2>/dev/null || echo "sin down sshd"
cp "$SVDIR/crond/down" "$HOME/servidor/crond.down.bak-20261116-autostart" 2>/dev/null || echo "sin down crond"

echo "--- antes: manuales ---"
pgrep -a sshd || echo "sin sshd"
pgrep -a crond || echo "sin crond"

echo "--- parando demonios manuales ---"
pkill -x sshd || echo "sshd manual ya no estaba"
pkill -x crond || echo "crond manual ya no estaba"
sleep 3
echo "--- despues de pkill ---"
pgrep -a sshd || echo "sin sshd"
pgrep -a crond || echo "sin crond"

echo "--- habilitando runit sshd/crond ---"
rm -f "$SVDIR/sshd/down" "$SVDIR/crond/down"
sv up sshd crond || true
sleep 4
sv status sshd crond || true
echo "--- procesos runit ---"
pgrep -a sshd || echo "sin sshd tras sv up"
pgrep -a crond || echo "sin crond tras sv up"

# Check real: sv status dice run Y los procesos son los de runit (-D -e / -n -s)
SSHD_RUN=$(sv status sshd 2>/dev/null | grep -c "^run: sshd")
CROND_RUN=$(sv status crond 2>/dev/null | grep -c "^run: crond")
echo "SSHD_RUN=$SSHD_RUN CROND_RUN=$CROND_RUN"
if [ "$SSHD_RUN" = "1" ] && [ "$CROND_RUN" = "1" ]; then
  echo "=== fix-autostart v2 OK $(date) ==="
  exit 0
fi

echo "=== ROLLBACK v2 ==="
cp "$HOME/servidor/sshd.down.bak-20261116-autostart" "$SVDIR/sshd/down" 2>/dev/null || true
cp "$HOME/servidor/crond.down.bak-20261116-autostart" "$SVDIR/crond/down" 2>/dev/null || true
sv down sshd crond || true
sleep 1
sshd || true
crond || true
sleep 2
pgrep -a sshd || echo "sin sshd tras rollback"
pgrep -a crond || echo "sin crond tras rollback"
echo "=== fix-autostart v2 ROLLBACK hecho $(date) ==="
exit 1

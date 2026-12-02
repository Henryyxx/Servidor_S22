> NOTA 2026-11-16 (noche): este documento puede marcar como pendientes la PC, la IA o el reinicio. La referencia actual es README-REVISION.md en ~/servidor/ (y ESTADO-FINAL-2026-11-16.md, actualizado esta noche). No contradice la revisión externa: PC, IA y segundo reinicio ya están verificados.

# Recuperación del servidor S22 (objetivo 13)

## Arranque automático (cómo arranca solo)

1. Android inicia Termux:Boot al encender el teléfono (requiere la app
   Termux:Boot instalada y la optimización de batería desactivada para
   Termux y Termux:Boot).
2. Termux:Boot ejecuta `~/.termux/boot/` en orden:
   - `20-control-center-services` — `termux-wake-lock` (evita que
     Android suspenda Termux) y `start-services.sh` (runit).
   - `30-webdav` — arranca WebDAV si no está activo.
   - `iniciar-cron` — arranca `crond`.
3. runit (`$PREFIX/var/service/`) levanta: `control-center` (backend
   8765), `control-center-https` (nginx 8766), `notas` (8767),
   `galeria` (8768), `ia` (8769), `rclone-webdav` (8080), `crond`.
4. Cron: `check_apps.sh --repair` cada hora (repara solo el servicio
   que falle, tope 1 reinicio/30 min) y `respaldo.sh` lunes 00:00.

## Si algo no responde — diagnóstico rápido

```sh
# Estado de servicios y salud completa (1 min):
SVDIR=$PREFIX/var/service sv status $PREFIX/var/service/*
~/servidor/scripts/check_apps.sh --json
~/servidor/scripts/system_check.sh --json
# Salud HTTP esperada:
curl -sk -o /dev/null -w "panel: %{http_code}\n" https://127.0.0.1:8766/   # 302
curl -s -o /dev/null -w "backend: %{http_code}\n" http://127.0.0.1:8765/   # 302
curl -sk -o /dev/null -w "webdav: %{http_code}\n" https://100.82.177.72:8080/  # 401
curl -sk -o /dev/null -w "notas: %{http_code}\n" https://127.0.0.1:8766/apps/notas/  # 200
```

## Recuperación por servicio

```sh
export SVDIR=$PREFIX/var/service
sv restart control-center           # backend 8765
sv restart control-center-https     # panel nginx 8766
sv restart notas | galeria | ia     # apps 8767/8768/8769
sv restart rclone-webdav            # WebDAV 8080
sv restart crond                    # cron (check_apps + respaldo)
sv restart sshd                     # SSH 8022 (si el proceso suelto cae)
```

Notas:
- `sv status nginx` muestra `down` aunque nginx esté corriendo: nginx
  corre bajo `control-center-https`; reiniciar `control-center-https`.
- `sv status sshd` muestra `down` aunque `sshd` corra como proceso
  suelto; comprobar con `pgrep -x sshd`.
- Tras un reinicio completo del teléfono, esperar 1–2 minutos a que
  Termux:Boot levante todo; si algo no sube, `check_apps.sh --repair`
  lo repara en la siguiente pasada horaria, o reiniciar a mano con los
  comandos de arriba.
- Si el panel cae y el backend sigue: el panel muestra el aviso
  "El panel HTTPS (nginx) no responde..." con el comando de reinicio.

## Recuperación de datos (respaldo)

- Respaldo semanal: `~/servidor/scripts/respaldo.sh` (lunes 00:00) →
  `RespaldosServidor/Servidor/` en el almacenamiento compartido
  (vía remoto rclone `respaldo`). Registro: `respaldo.log`.
- Notas: el respaldo usa snapshot SQLite con `sqlite3.backup()` (nunca
  copia el `.sqlite3` vivo). Para restaurar notas: copiar
  `RespaldosServidor/Servidor/datos/notas.sqlite3` a
  `~/servidor/control-center-data/notas.sqlite3` con los servicios
  `notas` parado (`sv stop notas`) y volver a arrancar.
- `control-center-data/` (base del panel, `secret_key`, `apps_status.json`)
  no se respalda por rclone; la base tiene copias `.bak-module4/5` en el
  mismo directorio. Si se pierde `secret_key`, las sesiones se invalidan
  y hay que volver a entrar; la contraseña de admin se recrea con
  `setup_admin.py`.
- Antes de tocar archivos del panel o scripts, hay copia `.bak` con
  fecha (`*.bak-20261115*`); para revertir, copiar el `.bak` encima y
  reiniciar el servicio afectado.

## Registros útiles

- `~/servidor/scripts/apps_check.log` — salud horaria y reparaciones.
- `~/servidor/scripts/system_check.log` — recursos (disco/memoria/temp).
- `~/servidor/scripts/respaldo.log` — respaldos.
- `/data/data/com.termux/files/usr/var/log/sv/<servicio>/current` —
  salida de cada servicio runit.

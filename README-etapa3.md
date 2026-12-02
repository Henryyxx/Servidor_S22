> NOTA 2026-11-16 (noche): este documento puede marcar como pendientes la PC, la IA o el reinicio. La referencia actual es README-REVISION.md en ~/servidor/ (y ESTADO-FINAL-2026-11-16.md, actualizado esta noche). No contradice la revisión externa: PC, IA y segundo reinicio ya están verificados.

# Etapa 3 — Mapa de servicios, verificación y recuperación

Última actualización: 2026-11-15 (objetivos 8–14 completados en el S22;
la PC queda pendiente del paquete único `~/servidor/pc-setup/`).

## Mapa de servicios del S22 (Tailscale 100.82.177.72)

| Servicio | URL / acceso | Puerto | Estado 2026-11-15 21:xx |
|---|---|---|---|
| Panel Control Center (nginx HTTPS) | https://100.82.177.72:8766/ | 8766 | 302 a /login (OK) |
| Backend Flask (solo local) | http://127.0.0.1:8765/ | 8765 | 302 (OK) |
| WebDAV (rclone, HTTPS + usuario/clave) | https://100.82.177.72:8080/ | 8080 | 401 sin credenciales (OK: pide autenticación) |
| App Hola (estática) | https://100.82.177.72:8766/apps/hola/ | vía panel | 200 (OK) |
| App Notas (SQLite) | https://100.82.177.72:8766/apps/notas/ | 8767 local | 200 (OK) |
| App Galería | https://100.82.177.72:8766/apps/galeria/ | 8768 local | 200 (OK) |
| App IA (sin clave) | https://100.82.177.72:8766/apps/ia/ | 8769 local | 200, "No configurada", POST /api/chat 503 (esperado) |
| SSH del S22 | u0_a81@100.82.177.72 | 8022 | OK (llave muse_s22) |
| Site estático | https://100.82.177.72:8766/site/ | vía panel | — |

Notas:
- Notas/Galería/IA escuchan solo en 127.0.0.1 y se sirven por el panel
  (nginx 8766). Por eso un `curl` directo a `100.82.177.72:8767` da 000:
  es esperado, no un fallo.
- WebDAV escucha solo en la IP Tailscale (`100.82.177.72:8080`) con TLS;
  por HTTP plano da 400 y por HTTPS sin credenciales da 401 (esperado).
- El servicio runit `nginx` aparece como `down` en `sv status` y `sshd`
  igual: nginx corre bajo `control-center-https` y `sshd` como proceso
  suelto; lo que importa es que los procesos responden (verificado arriba).

## Galería, IA y respaldo (Etapa 3 original)

- Galería: fotos/videos de `~/servidor/archivos/` (máx. 64 MB por archivo,
  solo lectura, sin listado). Copia archivos ahí y aparecen solos.
  Ejemplo en `archivos/galeria-ejemplo/`.
- IA: lista para activar. Sin clave devuelve 503. Para activarla, en el
  servicio ia (`$PREFIX/var/service/ia/run`) añade:
  `export GROQ_API_KEY=<la-clave>` y reinicia con:
  `SVDIR=$PREFIX/var/service sv restart ia`. La clave nunca se muestra en
  el frontend ni se guarda en el código. Modelo por defecto:
  `llama-3.3-70b-versatile` (IA_MODEL para cambiarlo).
  **Estado 2026-11-15: sin clave en el S22** (buscada en `~/servidor` y en
  variables de entorno; no se inventó ninguna). Detalle y pasos en
  `~/servidor/ia/README-IA-S22.md`; comprobación:
  `~/servidor/ia/comprobar-ia.sh`.
- Respaldo: `respaldo.sh` copia `~/servidor/proyectos/`,
  `~/servidor/pc-setup/` y `~/servidor/ia/` (documentación) a
  `RespaldosServidor/Servidor/`, además de notas (snapshot SQLite) y del
  resto. Cron: lunes 00:00.

## Red Tailscale (2026-11-15)

| Máquina | IP Tailscale | Estado |
|---|---|---|
| s22-ultra-de-enrique (este servidor) | 100.82.177.72 | Activo; servicios arriba verificados |
| nitro5 (PC Windows 11 Home) | 100.83.148.102 | Registrada en la tailnet, **sin respuesta TCP el 2026-11-15 21:15–21:17** (puertos 22, 3389, 80, 443, 5938, 7070 cerrados desde la VM y desde el S22). Probablemente apagada, en suspensión o con Tailscale detenido. |
| poco-f8-ultra | 100.72.59.74 | Registrado; sin servicios en 443 (esperado, es un teléfono) |
| VM de Muse | 100.79.150.77 | Activa |

## PC nitro5 — paquete único pendiente (objetivos 8–11)

Todo lo de la PC quedó preparado en **un solo paquete** para correr una
sola vez en la PC: `~/servidor/pc-setup/` (copia de entrega en WebDAV:
`https://100.82.177.72:8080/pc-setup/`).

- `README-PC-SETUP.md` — qué hace cada paso, orden, verificación.
- `DIAGNOSTICO-PC.md` — diagnóstico exacto del 2026-11-15 (puertos, SSH
  verbose, vías: SSH elegida; RDP no viable en Home; RustDesk/AnyDesk
  como opción de escritorio).
- `Instalar-Todo.ps1` — corre los pasos 01→04 + verificación final.
- `Paso-01-SSH.ps1` (SSH + llaves), `Paso-02-Archivos.ps1` (SFTP +
  `ServidorPC`), `Paso-03-Ejecucion-Remota.ps1` (scripts remotos),
  `Paso-04-Ollama-WebUI.ps1` (Ollama por GPU + Open WebUI),
  `Verificar-Todo.ps1`, `info-pc.ps1`, `s22_to_nitro5.pub`.
- **Nada de esto se ejecutó en la PC** (sin acceso). Pasos exactos que
  faltan en la PC: encenderla, conectar Tailscale, copiar el paquete,
  abrir PowerShell como Administrador y correr `.\Instalar-Todo.ps1`.

Lado S22 ya listo:
- `~/servidor/scripts/pc-exec.sh` — `check | exec | ps | info | uptime`
  por SSH con la llave dedicada `~/.ssh/s22_to_nitro5` (privada solo en
  el S22; pública instalada por el Paso 01).
- `~/servidor/scripts/pc-files.sh` — `check | ls | get | put | tree`
  por SFTP/rclone (remoto `nitro5` en `~/.config/rclone/rclone.conf`).
- Verificación actual: `pc-exec.sh check` y `pc-files.sh check` fallan
  como es esperado (PC sin respuesta); deben dar OK tras el Paso 01.

## Supervisión (objetivo 13)

- `~/servidor/scripts/system_check.sh` — disco (home y compartido),
  memoria, carga media, temperatura (máxima válida de `thermal_zone`),
  estado de servicios runit. Escribe
  `~/servidor/control-center-data/system_status.json` y registra en
  `system_check.log`. Lo llama `check_apps.sh` en cada pasada (cada hora
  por cron) y su contenido se incrusta como `"system"` en
  `apps_status.json`.
- Panel: `collect_status()` ahora incluye `load_average` y `temperature`
  (máxima válida, con nº de sensores); el dashboard muestra tarjetas de
  TEMPERATURA y CARGA. Tests nuevos en `tests/test_status.py`.
- Batería: **no disponible** sin Termux:API (`termux-battery-status` no
  existe y `dumpsys` no está disponible en este Termux). Si se instala
  Termux:API, `system_check.sh` puede ampliarse.
- Temperatura observada 2026-11-15: máx. ~31,6 °C (zonas `cpuss-0/1`),
  disco home 49% usado (115 GB libres), memoria ~11 GB total.
- Arranque automático: `~/.termux/boot/` (`20-control-center-services`,
  `30-webdav`, `iniciar-cron`) + `termux-wake-lock`. Procedimiento de
  recuperación completo en `~/servidor/recuperacion.md`.

## Acceso externo seguro (objetivo 14)

Nada expuesto a internet. Tailscale sigue siendo el único mecanismo de
acceso. Evaluación completa en `~/servidor/seguridad-acceso-externo.md`.

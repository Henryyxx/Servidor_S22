# Revisión del proyecto — Servidor personal S22 Ultra + PC nitro5

Paquete preparado el 2026-11-19 para que otra IA revise TODO el código del proyecto.
Fecha de corte del código: 2026-11-19, 03:05 CST, sacado directo del S22 por SSH
(la vía habitual; no es copia local). Versión v2: incluye todas las
correcciones nuevas del 2026-11-19 (estabilidad, /site/ protegido, respaldo
cifrado del Control Center, JSON válido de check_apps.sh), listadas abajo.

## Qué es

Un Samsung Galaxy S22 Ultra (Termux + Tailscale) como servidor personal 24/7,
con panel de control, WebDAV, apps propias (Hola, Notas, Galería, IA) y una
PC Windows 11 (Acer Nitro AN515-55, GTX 1650 4 GB, RAM 31.8 GB) como centro
de IA con Ollama + Open WebUI, accesible por Tailscale.

## Estado verificado 2026-11-19 03:05 CST (en vivo, desde el S22)

- SSH al S22 OK, up 2 días 7 h, load average 2.87 / 2.99 / 3.39.
- Panel https://100.82.177.72:8766/ : 302 a `/login`, también por loopback
  https://127.0.0.1:8766/ : 302.
- WebDAV https://100.82.177.72:8080/ : 401 sin auth (normal).
- Apps `/apps/hola/`, `/apps/notas/`, `/apps/galeria/`, `/apps/ia/` : 302
  (protegidas con login, correcto). `/site/` : 302 sin sesión, 200 con
  sesión (protegido desde ~02:50, ya no público).
- IA del S22: `/health`
  `{"configured":true,"model":"openai/gpt-oss-120b","ok":true}`.
- `check_apps.sh --json`: `overall_ok: true`, `repairs: []`.
- Disco home 49% usado, 115 GB libres. Memoria 53% usada.
  Temperatura 37.0 °C (antes 39.8 °C).
- Tests del Control Center: **58/58 OK** (`python -m unittest discover -s tests`).
- PC: `pc-exec.sh check` OK (Nitro5, `nitro5\jeaa_`), `pc-files.sh check` OK,
  Open WebUI 200, versión 0.13.3.
- **Ollama en la PC sigue caído**: `http://100.83.148.102:11434/api/tags`
  000, timeout 8 s. Es el único servicio de la PC que sigue caído.
  Ollama en Windows no es un servicio de Windows: hay que abrirlo desde
  el menú Inicio.

## Correcciones nuevas en esta v2 (2026-11-19, después del ZIP v1 de las 02:29)

1. **Estabilidad — causa real de las caídas (02:38):** no era solo
   Tailscale. Un Flask huérfano (PID 5236, padre 1) ocupaba el puerto
   8765 y el Flask de runsv chocaba con `Address already in use` en
   bucle al 98% de CPU, llenando el log (~1 MB cada 12 min) y calentando
   el teléfono. Se mató el huérfano; el Flask de runsv quedó estable
   (CPU 0.6%, un solo proceso). El `run` de control-center
   (`servicios/control-center-run.sh`) ahora tiene guarda: si el puerto
   8765 ya responde, espera 30 s sin atarse. `check_apps.sh` tenía un
   bug (`http_code` devolvía `000000` y `--repair` reiniciaba nginx y
   WebDAV cada hora aunque estuvieran sanos): corregido, con doble
   confirmación 10 s después y `sv up` de respaldo. `crond` estaba
   caído en runsv (huérfano PID 12607): reparado, `system_check` vuelve
   a dar `overall_ok=true`. Vigilancia: cron pasó de cada hora a
   `*/10 * * * * check_apps.sh --repair`. Nuevo
   `scripts/start-services.sh` (antes no existía): levanta todo de
   forma idempotente, sin arrancar un segundo `runsvdir`.
   Respaldos en `~/servidor/backup-estabilidad-20261119/`.
   Temperatura bajó de 39.8 °C a 37.0 °C.
2. **`/site/` protegido (pendiente 1, ~02:50):** `location = /site` y
   `location /site/` en `nginx-panel.conf` ahora exigen la sesión del
   panel (`auth_request /_auth` + `error_page 401 = @to_login`), igual
   que `/apps/`. El 301 va por `try_files` a `@slash_site`, porque un
   `return 301` directo se ejecuta antes que `auth_request` y no
   protegería. Sin sesión `/site/` y `/site` dan 302 a `/login`; con
   sesión, 200. En `login.html` se quitó el enlace «Ver Site sin
   iniciar sesión». `check_apps.sh` verifica `/site/` 302 sin sesión
   (campo `site_8766`) y lo incluye en `overall_ok`. Listen: se
   **mantiene wildcard** (`listen 8766 ssl` + `127.0.0.1:8766 ssl`);
   NO se vuelve a `listen 100.82.177.72:8766` (causó el bucle
   `accept4()` del 15 y 17-nov, worker al 96% de CPU) ni a solo
   127.0.0.1 (rompería el acceso por Tailscale). La protección es el
   login + `auth_request` en todas las rutas.
3. **Respaldo cifrado del Control Center (pendiente 2, 02:51):** nuevo
   `scripts/respaldo-control-center.sh` +
   `scripts/respaldo-control-center-README.md`. Snapshot SQLite con
   la API `backup()` + `secret_key` + `manifest.txt`, cifrado con
   `openssl enc -aes-256-cbc -pbkdf2 -iter 200000`. La contraseña **no
   está en el script**: se lee de
   `~/.config/control-center-backup-passphrase` (modo 600, fuera del
   árbol web y excluida del paquete) o se pide por teclado, mínimo 12
   caracteres. Destino local
   `~/servidor/backups/control-center-data/control-center.tar.gz.enc`
   y nube
   `respaldo:storage/shared/RespaldosServidor/Servidor/datos/control-center.tar.gz.enc`.
   `respaldo.sh` lo ejecuta cada lunes 00:00 si existe la contraseña;
   sin ella queda como AVISO y el resto del respaldo sigue.
   **Verificado en la nube 2026-11-19 03:01:** Enrique arrancó `sshd`
   en el POCO y creó la contraseña; el `.enc` (2,032 bytes) subió y
   `--verify-remote` dio OK (descifra en temporal, BD
   `integrity_check=ok`, `secret_key` presente). Sin esa contraseña el
   `.enc` es irrecuperable.
4. **JSON válido de `check_apps.sh` (pendiente 3, 02:51):** el `000000`
   ya estaba corregido, pero incompleto. Nueva `sanitize_code()`:
   devuelve exactamente 3 dígitos o `000`; nueva `json_escape()` para
   nombres de app; `system_status.json` validado con
   `python3 -m json.tool` antes de incrustarlo (si es inválido, `null`);
   blindaje final que sanea todos los códigos antes de emitir el JSON;
   si la validación final falla, se escribe un JSON mínimo válido con
   `"json_fallback": true`. Verificado con `ia` parada temporalmente:
   JSON válido, `overall_ok: false`, y al restaurarla,
   `overall_ok: true`. `check_apps.sh` pasó de 241 a 312 líneas.

## Aclaración importante: el S22 NO estaba caído el 2026-11-17/18

Los intentos de SSH de esos días fallaron porque se intentaba el puerto 22
por defecto, no el 8022 de Termux. Con `-p 8022` el S22 responde a la
primera: `sshd` corre (PIDs 9748 y 12593, `runsv sshd`), up 2 días.
Lección: verificar siempre el puerto 8022 antes de dar por caído el S22.

## Cambios desde el paquete anterior (2026-11-16)

1. **Auth de apps (2026-11-16 noche):** nuevo endpoint `GET /auth/check`
   en `control_center/auth.py` (200 con sesión, 401 sin ella) y
   `auth_request /_auth;` + `error_page 401 = @to_login;` en las 8
   locations de apps de `nginx-panel.conf`. Sin sesión, las apps dan 302
   a `/login`; con sesión, 200. `/site/` quedaba público por diseño en
   ese momento; **eso cambió en la v2 (~02:50): `/site/` ahora también
   exige login, ver «Correcciones nuevas en esta v2».**
2. **Nginx listen — REGRESIÓN a revisar (2026-11-17):** el
   `nginx-panel.conf` actual escucha `listen 8766 ssl;` (0.0.0.0, todas
   las interfaces) + `listen 127.0.0.1:8766 ssl;`. El listen solo a la IP
   de Tailscale (`100.82.177.72:8766`) puesto el 2026-11-16 fue revertido
   el 2026-11-17 (respaldo `nginx-panel.conf.bak-20261117-nginxfix`,
   excluido del paquete) para atajar el bucle `accept4() failed (22:
   Invalid argument)` que dejaba el worker de nginx al 96% de CPU y el
   S22 a 53.9 °C. El panel sigue exigiendo login, pero vuelve a escuchar
   en todas las interfaces. La revisión externa pedía limitarlo a
   Tailscale; hay que decidir una solución duradera (por ejemplo,
   escuchar en 127.0.0.1 y re-enlazar al cambiar la IP de Tailscale, o
   un vigilante que reinicie nginx).
3. **Respaldo (2026-11-16 noche, verificado en la nube 2026-11-17):**
   `respaldo.sh` con función `respaldar` (`rclone mkdir` previo):
   `proyectos-servidor` separado de `proyectos`, `ia` ahora va a
   `$DEST/ia` (antes `ia-docs`, que queda como copia obsoleta en la
   nube), `pc-setup` con `mkdir` previo. Verificado: `ia` 4 archivos,
   `pc-setup` 31 archivos, `proyectos-servidor` 2 archivos en la nube.
   La causa de que `ia` no apareciera: se respaldaba una carpeta vacía
   y la IA real se subía como `ia-docs`.
4. **SSH S22→PC (2026-11-16 noche):** `pc-exec.sh` ya no usa
   `StrictHostKeyChecking=no`; host key de la PC fijada en
   `~/.ssh/known_hosts` (RSA, ECDSA, ED25519) y `StrictHostKeyChecking=yes`.
   También fijado `host_keys` en el remoto `[nitro5]` de rclone.
5. **SSH de la PC endurecido (2026-11-17):** `PasswordAuthentication no`,
   `ListenAddress 100.83.148.102` (solo Tailscale), solo llave
   `s22-to-nitro5` en `authorized_keys` y en
   `administrators_authorized_keys` (llaves temporales `muse_temp`
   limpiadas, línea corrupta corregida). Firewall: solo reglas Tailscale
   para Open WebUI 3000 y Ollama 11434; eliminadas las reglas Public de
   `ollama.exe`. Incidente en el intento: un script corrompió ambos
   archivos de llaves a 3 bytes; Enrique los restauró desde
   `C:\Users\Enrique\backup-ssh-20261116\` y el endurecimiento se
   reintentó con el script corregido y quedó verificado.
6. **Respaldo de la PC (2026-11-16):** `F:\Respaldo-PC-20261116`, 6.1 GB
   (Ollama, OneDrive sin Call of Duty, Downloads, Documents, ServidorPC,
   `.ssh`). La imagen del sistema a F: **no se pudo crear**: wbAdmin se
   rompe (`wbengine.exe` 0xc0000005) por el catálogo viejo de 2023, y
   DISM en vivo se atora con archivos bloqueados. Queda pendiente la
   decisión de Enrique (`wbadmin delete catalog` o captura desde WinRE).
7. **Auditoría de la PC (2026-11-16):** BitLocker desactivado en C:, E:
   y F:; clave Groq en texto plano en `Iniciar-OpenWebUI.ps1` (también
   en el respaldo de F: sin cifrar); Chrome Remote Desktop activo;
   RustDesk sin contraseña permanente (Enrique no pudo ponerla y se dejó
   así); Defender sin escaneo completo desde hace 410 días; 4
   actualizaciones pendientes; Windows Insider build 26320.

## Modelos

| Modelo | Dónde | Para qué | Límite |
|---|---|---|---|
| `llama3.2:3b` (2.0 GB) | Ollama local, PC | Texto rápido | Sin límite, local |
| `qwen2.5vl:3b` (3.2 GB) | Ollama local, PC | Visión / imágenes | Sin límite, local. No soporta tools |
| `openai/gpt-oss-120b` | Groq, nube | Razonamiento | Plan on-demand Groq: 8,000 TPM; es solo texto, no ve imágenes |

La memoria y el historial son de Open WebUI y aplican a todos los modelos
que se usen ahí. La IA sencilla del S22 no tiene memoria ni historial.

## Servicios y puertos

S22 (Tailscale 100.82.177.72):
- SSH 8022, usuario u0_a81, llave Muse `~/.ssh/muse_s22`
- WebDAV HTTPS 8080, rclone, solo IP Tailscale, usuario `servidor`
- Control Center: backend Flask/Waitress 8765 solo 127.0.0.1, panel nginx HTTPS 8766
- Apps Flask solo 127.0.0.1: notas 8767, galería 8768, IA 8769
- runit: sshd, crond, control-center, control-center-https, notas, galeria,
  ia, rclone-webdav, nginx, ssh-agent

PC nitro5 (Tailscale 100.83.148.102, cuenta Windows `jeaa_`,
carpeta de perfil `C:\Users\Enrique\`):
- SSH 22, OpenSSH (solo llave, solo Tailscale)
- Ollama 0.40.16, API 11434 (caído al 2026-11-19 02:29)
- Open WebUI 0.13.3, puerto 3000, `--host 0.0.0.0`, lanzador
  `ServidorPC\scripts\Iniciar-OpenWebUI.ps1`
- RustDesk 1.5.3, ID 1892431055, sin contraseña permanente
- Chrome Remote Desktop activo (ver auditoría)

## Contenido del paquete (85 archivos + este README)

- `control-center/` — Panel Flask completo (auth con `/auth/check`, db,
  backup, files, scheduler, status, static, templates, `run.py`,
  `requirements.txt`, `nginx-panel.conf`, tests 58, tools)
- `web/` — `index.html`
- `apps/` — hola (de `~/servidor/proyectos/hola/`), notas, galeria, ia
- `scripts/` — `respaldo.sh`, `check_apps.sh`, `system_check.sh`,
  `pc-exec.sh`, `pc-files.sh`, `rotate_webdav_password.py`,
  `fix_rotate_webdav.py`, `fix-autostart.sh` (vive en `~/servidor/`,
  no en `scripts/`), `pc-hw.sh`, `pc-hw2.sh`, **`start-services.sh`
  (nuevo, 2026-11-19)**, **`respaldo-control-center.sh` +
  `respaldo-control-center-README.md` (nuevos, 2026-11-19)**
- `pc-setup/` — Pasos 01-06 PowerShell, `Instalar-Todo.ps1`,
  `Verificar-Todo.ps1`, `info-pc.ps1`, READMEs, `s22_to_nitro5.pub`
  (clave pública)
- `ia/` — `README-IA-S22.md`, `comprobar-ia.sh`
- `boot/` — Termux:Boot: `20-control-center-services`, `30-webdav`,
  `iniciar-cron` (reescrito 2026-11-16)
- `servicios/` — archivos `run` de runit, redactados: sshd, crond,
  control-center, control-center-https, notas, galeria, ia,
  rclone-webdav, nginx, ssh-agent
- `pc/` — `Iniciar-OpenWebUI.ps1`, redactado, sacado directo de la PC
- Docs: `ESTADO-FINAL-2026-11-16.md`, `README-etapa3.md`,
  `recuperacion.md`, `seguridad-acceso-externo.md`

## Sin secretos (verificado)

Grep antes y después de descomprimir: ningún archivo contiene una clave
Groq real (patrón `gsk_` + valor), ningún valor `GROQ_API_KEY`, ninguna
contraseña WebDAV, ninguna contraseña de respaldo. Excluidos: `.venv/`,
`__pycache__/`, `*.db`, `*.sqlite*`, `*.bak*`, `*.zip`, `*.tar.gz`, `*.log`,
`*.enc`, fotos de galería,
bases de datos, `authorized_keys`, `webui_secret_key`, archivos de
respaldo, `~/.config/control-center-backup-passphrase`. Redactados con `<REDACTED>`: `export GROQ_API_KEY=` en
`servicios/ia-run.sh`, `--pass` en `servicios/rclone-webdav-run.sh`,
`OPENAI_API_KEYS` en `pc/Iniciar-OpenWebUI.ps1`. Hallazgo anotado sin
valor: el original de `Iniciar-OpenWebUI.ps1` en la PC guarda la clave
Groq en texto plano, igual que la BD de Open WebUI; el `run` de WebDAV
guarda su contraseña en texto plano.

El paquete trae el código fuente, pero sus archivos de servicio y algunas
claves están redactados para revisión; no debe tratarse como paquete listo
para instalar.

## Quirks conocidos (no son fallos nuevos)

- `sv status` falla con `unable to change to service directory: file does
  not exist` cuando se corre fuera del directorio de servicios; es un
  artefacto, los procesos sí corren (`system_check` los reporta `run`).
- `system_check` reportaba `crond` como `down` aunque su proceso corría;
  **corregido en la v2 (2026-11-19):** `crond` reparado y `system_check`
  vuelve a dar `overall_ok=true`.
- `~/servidor/scripts/start-services.sh` **ahora existe (creado en la
  v2, 2026-11-19)**; antes no existía y el arranque era
  `~/.termux/boot/iniciar-cron`, que levanta `runsvdir`. No arrancar
  servicios a mano (`sshd`, Flask, `runsvdir`): eso crea los huérfanos
  que tiran el servidor.
- El comando `tailscale` no existe en Termux; Tailscale es la app de
  Android, se revisa ahí (Connected, IP 100.82.177.72).
- El log de `control-center-https` aparece como `down` en `sv status`
  aunque nginx corre y el panel responde 302; es solo el recolector
  de logs.

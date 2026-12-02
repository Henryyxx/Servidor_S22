# Estado final — Servidor S22 + PC nitro5
Fecha: 2026-11-16 03:17 CST (mientras Enrique duerme)
Autor: Muse, cierre nocturno tras el Paso 06

## Resumen
Proyecto S22 + PC terminado en todo lo que se podía hacer sin Enrique.
Verificación final 2026-11-16 03:10-03:17: TODO OK en la PC y todo OK en el S22,
salvo el detalle de los tests (ver abajo) y los pendientes que necesitan a Enrique.

## PC nitro5 — TODO OK (Verificar-Todo.ps1, 2026-11-16 03:10)
- Tailscale 100.83.148.102, sshd Running / Automatic, puerto 22 OK
- Llaves SSH (S22 + Muse) en administrators_authorized_keys y .ssh/authorized_keys
- ServidorPC y SFTP OK; info-pc.ps1 en ServidorPC/scripts
- Ollama 0.40.16, modelo llama3.2:3b 2.0 GB, puerto 11434 OK
- Python 3.12.10, Open WebUI instalado con pip
- Open WebUI (3000) en localhost OK
- Open WebUI por Tailscale (3000) OK

## Acceso remoto S22 -> PC — OK desde las 03:14
- Usuario correcto: jeaa_ (no Enrique; Enrique es solo la carpeta C:\Users\Enrique\)
- pc-exec.sh check: OK, Nitro5 / nitro5\jeaa_
- pc-files.sh check: OK, rclone llega a nitro5
- pc-exec.sh info: OK (corregido 2026-11-16 03:17, ver abajo)
- pc-exec.sh ps: OK
- pc-exec.sh exec hostname: OK, Nitro5
- pc-exec.sh uptime: OK, 0 días, 8 horas, 10 minutos (a las 03:17)
- pc-files.sh ls ServidorPC: OK (LEEME.txt, Iniciar-OpenWebUI.bat/.ps1, info-pc.ps1)
- Open WebUI por Tailscale desde el S22: http://100.83.148.102:3000/ -> 200
- Ollama por Tailscale desde el S22: http://100.83.148.102:11434/ -> 200

### Corrección pc-exec.sh info (2026-11-16 ~03:17)
Causa: la shell remota por defecto de OpenSSH en Windows es cmd, no PowerShell.
Un comando con tuberías (|) enviado con -Command se partía en cmd y
Select-Object / Sort-Object se interpretaban como programas de cmd (exit 255).
Fix: info y ps usan ahora ps_encoded: el script PowerShell se codifica en
UTF-16LE base64 y se envía con powershell -EncodedCommand, sin que cmd lo toque.
Respaldo: pc-exec.sh.bak-20261116-user y pc-exec.sh.bak-20261116-info.
Verificado: info exit 0 (Acer Nitro AN515-55, Windows 11 Home Insider Preview,
GPU Intel UHD + NVIDIA GTX 1650, disco C: 1225.2 GB libres de 1860.3 GB),
ps exit 0.

## S22 — todo OK (2026-11-16 03:17)
Servicios en run: control-center (pid 4444), control-center-https (pid 25779),
crond (pid 18544), notas, galeria, ia.
- Panel https://100.82.177.72:8766/ -> 302 a /login
- Backend 8765 -> 302
- WebDAV https://100.82.177.72:8080/ -> 401 sin auth (normal)
- Apps: /apps/hola/ 200, /apps/notas/ 200, /apps/galeria/ 200, /apps/ia/ 200
- check_apps.sh: overall_ok=true
- system_check.sh: disco home 49% usado (115 GB libres), memoria 58%,
  temperatura 37.0 C (45 sensores), carga 3.31 / 2.97 / 2.87, overall_ok=true
- Crontab: respaldo lunes 00:00, check_apps --repair cada hora

## Respaldo — ciclo del lunes YA COMPLETADO hoy
respaldo.log 2026-11-16 00:00:01-00:00:11: "Respaldo completado correctamente".
Pasos: archivos, proyectos, ia, proyectos-servidor, pc-setup, ia-docs, notas.
Dry-run 2026-11-16 03:17 (solo lectura, sin subir nada):
archivos, proyectos, ia, proyectos-servidor, ia-docs: 0 B por transferir, rc 0.
pc-setup: 148.639 KiB / 30 archivos en dry-run, rc 0 — son los scripts nuevos
(Paso 05, Paso 06, v4/v5/v6) añadidos después del respaldo de las 00:00;
se subirán en el próximo respaldo del lunes, no se ejecutó respaldo completo
esta noche, como estaba acordado.
Notas: notas.sqlite3 12K, 2026-11-15 20:39, snapshot seguro vía API backup().

## Tests del Control Center — 56/56 OK, re-corridos esta noche
`.venv/bin/python -m unittest discover -s tests` en ~/servidor/control-center:
56 tests, 13.889 s, OK (2026-11-16 03:18). pytest no está instalado ni en
python3 del sistema ni en el venv ("No module named pytest"); con python3
del sistema falla por falta de flask, hay que usar el venv. Pendiente:
instalar pytest en otro momento si se quiere volver a correr con pytest.

## Lo que NO se pudo terminar sin Enrique
1. App IA del S22 sin clave: sigue "No configurada", POST /api/chat 503.
   Enrique revocó su llave Groq el 2026-11-15. NO reutilizarla ni inventar
   una nueva. Solo se activa si él aporta una clave nueva, en el run del
   servicio ia, nunca en frontend ni en chat.
2. Galería sin fotos/vídeos reales: solo ejemplos ejemplo-1.svg / ejemplo-2.svg
   y la carpeta vacía Prueba_stpf. Hay que añadir multimedia a ~/servidor/archivos/.
3. Confirmación visual del dashboard con navegación y botones "Abrir ->":
   Enrique aún no la confirmó. Si ve versión vieja, Ctrl+F5.
4. Prueba de reinicio completo del S22: arranque automático tras reinicio
   sin comprobar. No se reinició el S22 esta noche.
5. Restauración real desde la nube: solo dry-run. Falta probar una
   restauración real de una sola carpeta, con --dry-run primero, con Enrique.
6. Cambio de nombre de cuenta Windows jeaa_ -> Enrique: posible en un
   futuro, pero no se hizo. Primero dejar estable el SSH con jeaa_.

## Para mañana con Enrique
- Probar Open WebUI desde el teléfono por Tailscale:
  http://100.83.148.102:3000/ , crear cuenta local y primer chat con llama3.2:3b.
- Probar Ollama por Tailscale: http://100.83.148.102:11434/
- Confirmar visualmente el dashboard del S22.
- Decidir si se añaden fotos a Galería y si se aporta clave Groq nueva para la IA del S22.
- Nada urgente: todo lo demás quedó OK y el próximo respaldo es el lunes siguiente.

## Ultima comprobacion en seco — 2026-11-16 03:23-03:24 CST (mientras Enrique duerme)
Solo dry-run y lectura. No se reinicio el S22 ni la PC, no se subio ni se borro nada, no se tocaron datos vivos.

### 1. Prueba de restauracion en seco — OK, funcionaria
- Herramienta: tools/restore_control_center_data.py, snapshot control-center-20261115T195347452407, destino temporal ~/restore-dryrun-7gm4gh, luego eliminado.
- Resultado: "Snapshot valido", clave 64 caracteres, tablas users, failed_logins, audit_log, backup_runs, managed_tasks. Exit 0.
- Restauracion verificada en el temporal: control-center.sqlite3 45056 bytes, secret_key 65 bytes. "No se tocaron los datos vivos."
- rclone dry-run, una sola carpeta proyectos-servidor: 0 B por transferir, Checks 2/2, exit 0. respaldo.sh no se ejecuto completo, solo dry-run.
- Queda pendiente, con Enrique: restauracion real desde la nube para una sola carpeta, con --dry-run primero. La restauracion a datos vivos requiere parar el servicio y seguir README.md > Restauracion; no hay --apply automatico.

### 2. Galeria — solo ejemplos, sin fotos reales
- ~/servidor/archivos/: Prueba_stpf (vacia), README-galeria.txt, galeria-ejemplo/ejemplo-1.svg y ejemplo-2.svg.
- Sin fotos ni videos reales (.jpg/.png/.mp4, etc.).
- README ya existente y listo: copiar fotos/videos en ~/servidor/archivos/ o en una subcarpeta, maximo 64 MB por archivo; aparecen en https://100.82.177.72:8766/apps/galeria/ sin reiniciar nada.

### 3. IA S22 — sigue "No configurada", 503 sin clave
- Pagina /apps/ia/ 200: Estado "No configurada". Modelo: llama-3.3-70b-versatile.
- POST /api/chat: 503.
- Solo se activa con una clave Groq nueva aportada por Enrique, en el run del servicio ia, fuera del arbol web. La llave anterior la revoco el 2026-11-15; no reutilizarla ni inventar una.

### 4. Verificacion final — TODO OK, 2026-11-16 03:23
- Panel 8766: 302; backend 8765: 302; WebDAV 8080: 401 sin auth (normal)
- Apps: hola 200, notas 200, galeria 200, ia 200; site 200
- pc-exec.sh check: OK, Nitro5 / nitro5\jeaa_; pc-files.sh check: OK
- Open WebUI por Tailscale http://100.83.148.102:3000/: 200
- Ollama por Tailscale http://100.83.148.102:11434/: 200

### Cierre
Proyecto S22 + PC cerrado en todo lo realizable sin Enrique. Quedan para manana, con el: fotos reales para Galeria, clave Groq nueva si quiere activar la IA del S22, restauracion real desde la nube para una sola carpeta, y prueba de reinicio completo del S22.

## Actualización 2026-11-16 noche — correcciones de la revisión externa

Referencia actual: README-REVISION.md (en ~/servidor/) junto con este archivo.

- Hallazgo 1 y 2 (auth apps / Nginx): CORREGIDO. Notas, Galería, IA y Hola exigen login del panel: sin sesión 302 a /login, con sesión 200. Nuevo endpoint GET /auth/check en control_center/auth.py, auth_request en nginx-panel.conf. Nginx solo escucha en 100.82.177.72:8766 ssl y 127.0.0.1:8766 ssl. /site/ sigue público por diseño. Tests del panel: 58/58 OK (antes 56/56). Monitoreo check_apps.sh adaptado: sana = 302 protegida + 200 a /health directo.
- Hallazgo 3 (SSH host key PC): CORREGIDO. pc-exec.sh ya no usa StrictHostKeyChecking=no; verifica contra ~/.ssh/known_hosts (RSA, ECDSA, ED25519, ED25519 SHA256:o2ph7NFcpHAQir6oL+YfzPL/LlJEvFxR5NuXYUJCxBM, verificado contra la propia PC). rclone remoto [nitro5] con host_keys fijadas. pc-exec.sh check / exec hostname / pc-files.sh check OK. Pruebas negativas con clave falsa: rechazadas.
- Hallazgo 4 (respaldo): CORREGIDO EN EL SCRIPT, VERIFICACIÓN EN LA NUBE PENDIENTE. respaldo.sh ahora separa proyectos-servidor (~/servidor/proyectos) de proyectos (usuario) y envía ~/servidor/ia a ia (antes ia-docs, y la fuente storage/.../ia estaba vacía). rclone mkdir previo garantiza que la carpeta exista. Verificación en la nube bloqueada: el destino es el POCO F8 Ultra (100.72.59.74) y su sshd está caído (puerto 8022 rechazado). Falta: en el POCO abrir Termux y arrancar sshd, luego dry-run + copia real de ia, pc-setup, proyectos-servidor y proyectos, y rclone lsd. Si no se hace antes, el cron del lunes 00:00 lo hará con el script corregido. La copia vieja ia-docs queda en la nube sin borrar.
- Hallazgo 5 (panel / multimedia): NO CAMBIADO en esta ronda. El panel no ofrece control general de todos los servicios desde el navegador; Galería sigue siendo galería de imágenes y videos, no servidor de música/streaming.
- Preexistente, sin tocar: los supervisores runsv de control-center (Flask 8765) y rclone-webdav están muertos; sus procesos viven huérfanos (PPID 1) pero responden. sv status los reporta down aunque el panel responde 302.
- Estado verificado 2026-11-16 19:25: segundo reinicio OK, sshd run pid 12593, crond run pid 12607, panel 302, WebDAV 401, IA configured:true gpt-oss-120b, Open WebUI Groq conectado, qwen2.5vl:3b 3.2 GB instalado, RustDesk 1.5.3 en la PC.

## Actualización 2026-11-17 15:12 — panel por Tailscale (bug accept4, 2a vez)
- Síntoma: panel https://100.82.177.72:8766/ 000, nginx worker 96% CPU, svlogd 91% CPU, log inundado de "accept4() failed (22: Invalid argument)", S22 a 53.9 C, load ~7. Loopback 302 OK, WebDAV 401 OK, apps e IA OK.
- Causa: nginx estaba atado a la IP fija de Tailscale (listen 100.82.177.72:8766). En Android Tailscale es una interfaz VPN de usuario que se duerme/recrea; el socket queda inválido y nginx entra en bucle. Mismo fallo del 2026-11-15.
- Corrección duradera: listen 8766 ssl (0.0.0.0, wildcard) + 127.0.0.1. La protección es el login del panel + auth_request en /apps/, no la IP de escucha. Respaldo nginx-panel.conf.bak-20261117-nginxfix.
- Monitor: check_apps.sh ahora prueba también https://100.82.177.72:8766/ (antes solo loopback, por eso decía overall_ok aunque el panel por Tailscale estaba muerto). Respaldo check_apps.sh.bak-20261117-nginxfix. Cron --repair cada hora lo reiniciará si vuelve a fallar.
- Verificación 15:13: panel Tailscale 302, loopback 302, apps 302, WebDAV 401, IA configured:true, check_apps overall_ok:true, temp bajando a 38.2 C, nginx worker 0% CPU, log sin crecimiento.
- Pendiente: PC nitro5 Ollama 11434 y SSH 22 siguen sin responder (Open WebUI 200). Necesita a Enrique en Windows: Servicios ollama y sshd en Running.

## Actualización 2026-11-19 — estabilidad (no más caídas)
Causa real de las caídas, encontrada hoy: NO era solo Tailscale.
1. Flask huérfano: un proceso Flask viejo (PID 5236, padre 1) ocupaba el
   puerto 8765 y el Flask de runsv chocaba con "Address already in use"
   en bucle al 98% de CPU, llenando el log (~1 MB cada 12 min) y
   calentando el teléfono. Se mató el huérfano; el Flask de runsv quedó
   estable (CPU 0.6%, un solo proceso). El run de control-center ahora
   tiene guarda: si el puerto 8765 ya responde, espera 30 s sin atarse.
2. check_apps.sh tenía un bug: http_code devolvía "000000" cuando curl
   fallaba, así que --repair reiniciaba nginx y WebDAV cada hora aunque
   estuvieran sanos. Corregido; además panel/WebDAV se confirman 10 s
   después antes de reiniciar, y si sv restart falla se intenta sv up.
   Cron de vigilancia pasó de cada hora a cada 10 min.
3. crond estaba caído en runsv (proceso huérfano PID 12607). Se mató el
   huérfano y runsv lo levanta supervisado. system_check vuelve a dar
   overall_ok=true.
4. nginx: se MANTIENE listen 8766 ssl (wildcard). Pasar a 127.0.0.1 solo
   rompería el acceso por Tailscale (el destino es la IP 100.82.177.72,
   no loopback). El bind a la IP fija fue lo que causó el bucle
   accept4() del 15 y 17-nov; el wildcard es la solución duradera y el
   login + auth_request siguen protegiendo el panel. Últimos errores
   accept4 en el log: 17-nov, ninguno desde el cambio a wildcard.
5. Nuevo script ~/servidor/scripts/start-services.sh (antes no existía):
   levanta todo de forma idempotente, no arranca un segundo runsvdir.
   Respaldos en ~/servidor/backup-estabilidad-20261119/.
Verificado 2026-11-19 02:37: panel 302/302, WebDAV 401, IA configured:true,
check_apps overall_ok=true, tests 58/58 OK, temp 37.0 C, disco 49%, mem 53%.
Pendiente fuera del S22: Ollama en la PC sigue caído (abrirlo desde Inicio,
no es servicio de Windows). sshd tiene un duplicado huérfano (PID 12593,
manual); no se tocó para no arriesgar el acceso SSH, se resuelve con un
reinicio limpio del teléfono.

## Actualización 2026-11-19 ~02:50 — pendiente 1 revisión externa: /site/ protegido
- Decisión: /site/ TAMBIÉN exige la sesión del panel (criterio preferido de
  la tarea). La frase del 16-nov "/site/ sigue público por diseño" queda
  sustituida por esta actualización: ya no hay ninguna ruta del panel
  pública salvo /login (y el endpoint interno /_auth, no llamable desde
  fuera). /site/ no tenía contenido que justificara dejarlo abierto: es
  una portada con enlaces a servicios que ya estaban todos protegidos.
- Cambio nginx-panel.conf: `location = /site` y `location /site/` con
  auth_request /_auth + error_page 401 = @to_login, mismo patrón que
  /apps/. Ojo: un `return 301` directo NO habría protegido /site, porque
  se ejecuta en fase rewrite, antes del access donde corre auth_request;
  por eso el 301 va por try_files a @slash_site (nuevo). Sin sesión
  /site/ 302 a /login y /site 302 a /login; con sesión /site/ 200 y
  /site 301 a /site/.
- Login: se quitó el enlace "Ver Site sin iniciar sesión" de
  control_center/templates/login.html; ahora dice "El Site también
  requiere iniciar sesión."
- listen: se MANTIENE wildcard (listen 8766 ssl + 127.0.0.1:8766 ssl).
  NO se vuelve a listen 100.82.177.72:8766 (causó el bucle accept4() del
  15 y 17-nov, worker al 96% CPU) ni a 127.0.0.1 solo (rompería el acceso
  por Tailscale: el destino es 100.82.177.72, no loopback). La protección
  es el login + auth_request en todas las rutas, no la IP de escucha.
  Último accept4() en el log de control-center-https: 17-nov 15:12:27;
  ninguno desde el cambio a wildcard. Decisión documentada también en
  el comentario del listen en nginx-panel.conf.
- Vigilancia (sin cambios de arquitectura, solo documentada): runsv
  supervisa control-center-https (run, pid 1971 tras el reinicio de hoy)
  y lo relanza si el proceso muere; el cron check_apps.sh --repair cada
  10 min lo reinicia con `sv restart` si el panel por Tailscale o
  loopback deja de dar 302 (confirmado 10 s después, tope 1 reinicio
  cada 30 min). check_apps.sh ahora verifica además /site/ 302 sin
  sesión (campo site_8766) y lo incluye en overall_ok; si /site/ falla
  con el panel OK es un canario de la config de auth y no se arregla
  reiniciando (hay que revisar nginx-panel.conf), por eso no tiene rama
  --repair propia.
- Respaldos .bak-20261119-site (antes de editar): nginx-panel.conf,
  control_center/templates/login.html, scripts/check_apps.sh,
  ESTADO-FINAL-2026-11-16.md y README-REVISION.md.
- Verificado 2026-11-19 ~02:50, tras `sv restart control-center-https`
  (nginx -t OK antes): panel / 302 sin sesión (loopback y Tailscale) y
  302 a /dashboard con sesión, /dashboard 200 con sesión; /site/ 302
  sin sesión y 200 con sesión (loopback y Tailscale); /site 302 sin
  sesión y 301 con sesión; /apps/ y /apps/notas/ 302 sin sesión,
  /apps/hola/, /apps/notas/ e /apps/ia/ 200 con sesión; WebDAV 401;
  IA /health configured:true; check_apps.sh --json overall_ok:true
  (exit 0), con site_8766 302 ok:true.
- Nota (preexistente, no tocado): /apps/ con sesión da 403 porque
  ~/servidor/proyectos/ no tiene index.html y autoindex está off
  ("directory index ... is forbidden" en el log). No es una regresión
  de este cambio: el bloque /apps/ no se modificó.
- No se tocó la clave Groq, la contraseña WebDAV ni la PC (solo se
  verificó Open WebUI/IA por sus endpoints, sin cambios).

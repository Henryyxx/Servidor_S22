# CONTROL CENTER — módulos 1 a 6

Módulos 1 a 5: autenticación de administrador, límite de intentos, sesiones protegidas, historial de auditoría, dashboard de solo lectura, explorador restringido a las dos raíces autorizadas, ejecución manual del respaldo existente y administración controlada de cron.

El dashboard consulta uptime, memoria cuando `/proc/meminfo` la ofrece, espacio de las dos rutas, SSH, cron, tareas del crontab y marcas del registro del respaldo. El explorador permite listar, crear carpetas, subir y descargar archivos, renombrar y eliminar archivos, y eliminar carpetas vacías. Bloquea enlaces simbólicos, rutas externas y sobrescritura de archivos al subir; limita las cargas a 64 MiB y las listas a 500 elementos.

El respaldo manual invoca únicamente `~/servidor/scripts/respaldo.sh`, sin argumentos y sin editarlo. Evita iniciar otro respaldo si hay uno manual activo o detecta un proceso `rclone`, aplica un tiempo máximo de dos horas y guarda resultados e historial en SQLite. El historial del script existente se lee desde `respaldo.log`.

La sección Tareas solo permite programar respaldos diarios o semanales. Antes de cambiar crontab guarda una copia privada; conserva tareas que no creó el panel y solo permite quitar entradas marcadas por Control Center. El control de servicio se limita a iniciar/detener `crond`; SSH queda en modo consulta. Detener cron se bloquea mientras `rclone` esté activo. Iniciar cron puede activar las tareas existentes y requiere confirmación en la interfaz.

El módulo 6 añade un servicio supervisado por `termux-services` y un snapshot local coherente de SQLite junto con la clave de sesión. El servicio escucha solo en `127.0.0.1:8765`; no modifica el panel para exponerlo en la red local ni pública. El snapshot incluye una clave privada y debe permanecer en el almacenamiento privado de Termux. No lo copies a almacenamiento compartido o remoto sin cifrado.

## Requisitos

- Termux con Python 3.14 y `pip` (ya presentes en el dispositivo).
- Flask y Waitress, instalados únicamente en un entorno virtual del proyecto.

Flask se usa para rutas y plantillas; Waitress sirve la aplicación sin activar el servidor de desarrollo de Flask. El código usa SQLite de la biblioteca estándar.

## Instalación en Termux

Desde PowerShell en la computadora, copia la carpeta del proyecto a una carpeta nueva del servidor. `scp` puede pedirte la contraseña SSH en la terminal; introdúcela allí, no la agregues al comando:

```powershell
scp -P 8022 -r .\outputs\control-center u0_a81@100.82.177.72:~/servidor/
```

Para aplicar solo la actualización del módulo 6 al proyecto existente, copia su ZIP desde PowerShell:

```powershell
scp -P 8022 "C:\Users\Enrique\Documents\Codex\2026-11-14\files-pasted-by-the-user-act\outputs\control-center-module-6-update.zip" u0_a81@100.82.177.72:~/servidor/
```

Después, en Termux:

```sh
cd ~/servidor/control-center
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python setup_admin.py
python -m unittest discover -s tests -v
```

El instalador solicita la contraseña dos veces en la terminal. Debe tener al menos 12 caracteres. Se guarda solo un hash scrypt. No uses una contraseña de otro servicio.

## Inicio de la primera vista

El servidor escucha en `127.0.0.1:8765` por defecto, para no exponer el panel accidentalmente. Para iniciar la vista local en Termux:

```sh
cd ~/servidor/control-center
. .venv/bin/activate
python run.py
```

Todavía no configures `CC_BIND=0.0.0.0`. Antes de acceso remoto hay que validar el direccionamiento Tailscale en Android y fijar una forma que no publique el panel en la red local. Para cerrar el proceso en primer plano, usa `Ctrl+C`.

Los datos privados se guardan por defecto en `~/servidor/control-center-data/`, fuera del código. La clave de sesión y SQLite se crean con permisos restringidos. El respaldo existente no incluye esa carpeta; definiremos cómo respaldar la configuración en una etapa posterior, sin modificar `respaldo.sh` ahora. Nunca publiques el contenido de la carpeta de datos.

## Verificación

Los tests de `tests/` cubren acceso protegido, CSRF, inicio/cierre de sesión, límite de intentos, parseo de métricas y registros de respaldo, cálculo de tareas cron, protección de endpoints, confinamiento de rutas, enlaces simbólicos, operaciones del explorador, invocación fija del respaldo con el proceso sustituido por un mock y cambios controlados de tareas/servicio con comandos externos simulados. Deben ejecutarse en Termux dentro del entorno virtual antes de avanzar al siguiente módulo.

## Módulo 6: instalación incremental

Extrae el paquete de actualización desde Termux después de copiarlo por SCP. Si `python run.py` está en primer plano, detenlo con `Ctrl+C` antes de activar el servicio supervisado.

```sh
python -m zipfile -e ~/servidor/control-center-module-6-update.zip ~/servidor
cd ~/servidor/control-center
. .venv/bin/activate
python -m unittest discover -s tests -v
```

Después de que pasen los tests, instala el supervisor y reinicia la sesión de Termux:

```sh
pkg install termux-services
```

Vuelve a abrir Termux y ejecuta:

```sh
cd ~/servidor/control-center
sh scripts/install_control_center_service.sh
```

Esto crea un servicio nuevo llamado `control-center` y lo inicia. No cambia ni habilita `crond`. Comprueba el resultado con `sv status control-center` y el registro con `tail -n 60 "$PREFIX/var/log/sv/control-center/current"`.

Para crear el iniciador de servicios de Termux:Boot:

```sh
sh scripts/install_control_center_boot.sh
```

Termux:Boot debe instalarse desde la misma fuente que Termux, abrirse una vez y tener permiso de inicio automático. En Android, configura Termux y Termux:Boot para que el ahorro de batería no los restrinja. El script de arranque solo inicia servicios habilitados; este módulo no habilita ni inicia cron.

Para crear un snapshot local privado de la configuración del panel:

```sh
cd ~/servidor/control-center
. .venv/bin/activate
python tools/backup_control_center_data.py
```

El snapshot queda en `~/servidor/backups/control-center-data/`. Incluye la base de datos y la clave de sesión con permisos privados, pero no sale del teléfono. Este módulo no modifica `respaldo.sh` y no copia esos datos sensibles a la nube.

## Restauración (procedimiento probado)

### Respaldo semanal (`respaldo.sh`, nube con rclone)

`~/servidor/scripts/respaldo.sh` copia con `rclone copy` las carpetas
`archivos`, `proyectos` e `ia` desde `~/storage/shared/Servidor/` al
destino remoto `respaldo:storage/shared/RespaldosServidor/Servidor/<carpeta>`,
y registra el resultado en `~/servidor/scripts/respaldo.log`
(`Iniciando respaldo` / `Respaldo completado correctamente` / `ERROR:`).
No borra archivos en el destino. Para restaurar una carpeta, primero
en seco y luego de verdad, en Termux:

```sh
# 1. Ver qué cambiaría, sin tocar nada:
rclone copy --dry-run "respaldo:storage/shared/RespaldosServidor/Servidor/archivos" ~/storage/shared/Servidor/archivos
# 2. Si el listado es correcto, restaurar:
rclone copy "respaldo:storage/shared/RespaldosServidor/Servidor/archivos" ~/storage/shared/Servidor/archivos
# 3. Comprobar que origen y destino coinciden:
rclone check "respaldo:storage/shared/RespaldosServidor/Servidor/archivos" ~/storage/shared/Servidor/archivos
```

Repite con `proyectos` e `ia` solo para las carpetas que necesites.
`rclone copy` no elimina archivos que existan solo en el destino; si
quieres una restauración exacta, haz primero una copia de seguridad
de la carpeta local. No restaures mientras un respaldo esté en curso
(el panel lo bloquea con 409).

### Snapshot local del panel (`tools/backup_control_center_data.py`)

El snapshot en `~/servidor/backups/control-center-data/control-center-<fecha>/`
contiene `control-center.sqlite3` y `secret_key`. Contiene una clave
privada: nunca lo copies a almacenamiento compartido o remoto sin cifrado.
Cada snapshot nuevo poda los antiguos y conserva solo los 7 más recientes.

Para verificar y restaurar a un directorio temporal, sin tocar los
datos vivos:

```sh
cd ~/servidor/control-center
. .venv/bin/activate
python tools/backup_control_center_data.py
python tools/restore_control_center_data.py ~/servidor/backups/control-center-data/control-center-<fecha>
```

La herramienta verifica `PRAGMA integrity_check` de SQLite y la
longitud de la clave, copia a un directorio temporal y vuelve a
verificar la copia. Si el snapshot no es válido, se niega y no escribe nada.

Para aplicar una restauración a los datos vivos, solo a mano:

```sh
SVDIR=$PREFIX/var/service sv stop control-center
cp -a ~/servidor/control-center-data ~/servidor/control-center-data.bak-<fecha>
cp ~/servidor/backups/control-center-data/control-center-<fecha>/control-center.sqlite3 ~/servidor/control-center-data/
cp ~/servidor/backups/control-center-data/control-center-<fecha>/secret_key ~/servidor/control-center-data/
chmod 700 ~/servidor/control-center-data
chmod 600 ~/servidor/control-center-data/control-center.sqlite3 ~/servidor/control-center-data/secret_key
SVDIR=$PREFIX/var/service sv start control-center
curl -k -s -o /dev/null -w '%{http_code}\n' https://100.82.177.72:8766/
```

Si el panel no responde 302 a `/login` tras restaurar, vuelve a poner
la copia `control-center-data.bak-<fecha>` y arranca el servicio de nuevo.

## Cambios de estabilidad y seguridad (2026-11-15)

- El backend y nginx ya no dependen de la IP fija de Tailscale:
  `CC_BIND=127.0.0.1`, nginx `listen 8766 ssl` y `proxy_pass http://127.0.0.1:8765`.
  El instalador `scripts/install_control_center_service.sh` ya crea el
  servicio con `CC_BIND=127.0.0.1` y `CC_COOKIE_SECURE=1`; no lo vuelvas
  a poner en `100.82.177.72`.
- Detrás de nginx, Flask usa `ProxyFix` (`x_for=1`, `x_proto=1`) y nginx
  envía `X-Forwarded-For`, para que el límite de intentos y la auditoría
  vean la IP real y no siempre `127.0.0.1`. La cookie de sesión es segura
  por defecto (`CC_COOKIE_SECURE=1`).
- El explorador de archivos excluye `control-center-data` (clave y SQLite).
- El panel vigila nginx de verdad: `/api/status` comprueba el proceso
  `nginx` y que `https://127.0.0.1:8766/` responda, y muestra un aviso
  cuando el backend responde pero nginx no. No se añade control de
  inicio/parada de nginx desde el panel a propósito: nginx es la única
  vía de acceso al panel; si un reinicio desde el propio panel fallara,
  no habría forma de recuperarlo sin Termux. El reinicio sigue siendo
  manual en Termux: `SVDIR=$PREFIX/var/service sv restart control-center-https`.

## Estado de los archivos existentes

Este módulo se instala en una carpeta nueva. No reemplaza `~/servidor/web/index.html`, `~/servidor/scripts/respaldo.sh`, el `crontab` ni el registro del respaldo.

## Respaldo cifrado en la nube (pendiente 2)

La base de datos del panel y su clave de sesión ya se respaldan cifradas en
la nube con `~/servidor/scripts/respaldo-control-center.sh` (openssl
AES-256-CBC, contraseña en `~/.config/control-center-backup-passphrase`,
modo 600). Destino:
`respaldo:storage/shared/RespaldosServidor/Servidor/datos/control-center.tar.gz.enc`.
`respaldo.sh` lo ejecuta cada semana si existe la contraseña; sin ella, lo
registra como AVISO y sigue. Procedimiento completo y restauración en
`~/servidor/scripts/respaldo-control-center-README.md`.

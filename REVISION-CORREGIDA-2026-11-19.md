# Revisión y correcciones del proyecto

Fecha: 2026-11-19  
Base revisada: `codigo-proyecto-s22-20261119-v2.zip`  
Alcance: copia de trabajo separada; no se modificó el ZIP original ni se instaló nada en el S22.

## Correcciones aplicadas

- `control-center/control_center/backup.py`: la lectura de `/proc/*/cmdline` ahora separa argumentos por NUL; se detectan respaldos activos y no se inicia otro por error. La recuperación de registros no marca como interrumpido un script de respaldo que siga vivo después de reiniciar Waitress.
- `control-center/control_center/backup.py` y `control-center/control_center/status.py`: el inicio exacto del respaldo se distingue del subrespaldo cifrado del panel, evitando fragmentar una ejecución en el historial.
- `control-center/control_center/scheduler.py`: el inicio y la detención de `crond` usan runit cuando Termux lo supervisa; el modo directo queda como alternativa para instalaciones sin ese servicio.
- `apps/ia/app.py` y `apps/notas/app.py`: los endpoints JSON rechazan listas, escalares y cuerpos inválidos con HTTP 400 en vez de producir errores 500. La página de IA escapa el nombre configurable del modelo y limita la lectura de la respuesta del proveedor.
- `control-center/control_center/auth.py` y `control-center/setup_admin.py`: ambos aplican el mismo límite de longitud de contraseña.
- `control-center/tools/restore_control_center_data.py`: se rechazan destinos que sean enlaces simbólicos.
- `scripts/respaldo.sh`: el snapshot temporal de Notas se limpia también al salir por error o señal.
- `scripts/respaldo-control-center.sh`: la nueva copia local se valida antes de reemplazar la anterior; la subida conserva archivos remotos versionados y verifica la versión antes de actualizar el alias más reciente. El verificador ahora permite solo los tres miembros esperados del TAR y comprueba los hashes del manifiesto. La contraseña se valida sin el error de conteo que descontaba un byte aunque no hubiera salto final.
- `scripts/respaldo-control-center-README.md`: documenta las copias versionadas, la retención remota y la limitación de autenticidad del formato criptográfico actual.
- `scripts/rotate_webdav_password.py`: corregidos dos textos con caracteres dañados.
- `control-center/tests/test_scheduler.py`: el caso existente refleja el uso de runit cuando `crond` está supervisado.

## Comprobación realizada

- AST de Python: 26 archivos, sin errores de sintaxis.
- Parser de PowerShell: 10 archivos, sin errores de sintaxis.
- No se ejecutó la suite de tests ni las aplicaciones.
- No se pudo hacer `bash -n`: Bash no está disponible en el entorno Windows de esta sesión.
- No se desplegó ni se cambió ningún servicio del teléfono.

## Pendientes conocidos antes de una instalación

- `openssl enc -aes-256-cbc` no autentica el archivo cifrado. La comprobación del paquete y los hashes detectan corrupción accidental frecuente, pero no sustituyen un formato con autenticación criptográfica. Conviene migrar a un formato autenticado antes de tratar este respaldo como única copia de recuperación.
- Los archivos del paquete que muestran `<REDACTED>` son plantillas deliberadamente sanitizadas. Sustituirlos por secretos reales debe hacerse en el dispositivo/PC y nunca incluirlos en el paquete compartible.
- Las copias remotas versionadas crecen sin poda automática; hay que revisar el espacio y la retención.
- La revisión es estática. Hay que ejecutar los tests existentes y verificar en una copia segura de Termux antes de desplegar estos cambios.

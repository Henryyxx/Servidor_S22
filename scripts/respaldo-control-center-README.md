# Respaldo cifrado del Control Center (pendiente 2)

## Problema que corrige

El respaldo semanal (`respaldo.sh`) subía Notas, pero la base de datos del
panel (`control-center.sqlite3`) y su clave de sesión (`secret_key`) solo
quedaban en snapshots locales del teléfono
(`~/servidor/backups/control-center-data/`). Si se pierde el S22, esos datos
no se recuperaban desde el destino remoto.

## Qué se respalda ahora

- `~/servidor/control-center-data/control-center.sqlite3` (snapshot con la
  API `backup()` de SQLite; nunca se copia la BD viva).
- `~/servidor/control-center-data/secret_key` (clave de sesión del panel).
- Un `manifest.txt` con fecha y sha256 de los archivos en claro (dentro del
  paquete cifrado, no en la nube en claro).

Todo va en un archivo cifrado con
`openssl enc -aes-256-cbc -pbkdf2 -iter 200000`:

- Local (staging): `~/servidor/backups/control-center-data/control-center.tar.gz.enc`
- Nube: `respaldo:storage/shared/RespaldosServidor/Servidor/datos/control-center.tar.gz.enc`

Cada ejecución conserva además una copia remota con fecha y un identificador
en `.../datos/control-center-<fecha>-<proceso>.tar.gz.enc`; el nombre fijo
`control-center.tar.gz.enc` queda como alias de la versión más reciente.
Las copias versionadas no se borran automáticamente. Revisa periódicamente
el espacio remoto y elimina versiones antiguas desde el proveedor cuando ya
no sean necesarias.

La `secret_key` **nunca** se sube en claro. La contraseña de cifrado **no**
se guarda en el script ni en el paquete.

## Crear la contraseña (la hace Enrique, una sola vez)

El archivo vive fuera del árbol web y fuera de `~/servidor`, con permisos 600:

```sh
mkdir -p ~/.config
printf '%s\n' 'TU-CONTRASEÑA-LARGA-AQUI' > ~/.config/control-center-backup-passphrase
chmod 600 ~/.config/control-center-backup-passphrase
```

Recomendación: contraseña larga (12 caracteres mínimo, mejor una frase).
Escríbela con un editor si no quieres dejarla en el historial del shell.
**Sin esa contraseña el respaldo NO se puede restaurar. No hay forma de
recuperarla.** Guárdala en un lugar seguro fuera del teléfono.

Si no existe ese archivo y se ejecuta en terminal, el script pide la
contraseña por teclado (dos veces, sin mostrarla). Sin archivo y sin
terminal (cron), termina con código 2 y `respaldo.sh` lo registra como AVISO
sin romper el resto del respaldo semanal.

## Uso

```sh
# Respaldo + subida + verificación (descifra la copia de la nube en temporal)
sh ~/servidor/scripts/respaldo-control-center.sh

# Solo local (sin subir), útil si el destino remoto no responde
sh ~/servidor/scripts/respaldo-control-center.sh --local-only

# Verificar que un .enc local descifra y que la BD abre (en temporal, sin tocar datos vivos)
sh ~/servidor/scripts/respaldo-control-center.sh --verify-only

# Verificar la copia que está en la nube (la descarga a temporal y la descifra)
sh ~/servidor/scripts/respaldo-control-center.sh --verify-remote
```

El script está integrado en `respaldo.sh`: cada respaldo semanal intenta
también este respaldo cifrado (si existe el archivo de contraseña); si no
hay contraseña o falla la subida, queda como AVISO en
`~/servidor/scripts/respaldo.log` y el resto del respaldo sigue.

Registro de este respaldo: `~/servidor/scripts/respaldo-control-center.log`
(solo nombres, tamaños y sha256 del archivo **cifrado**; nunca la contraseña
ni el contenido de la clave de sesión).

## Restauración

1. Descargar el `.enc` desde la nube a un temporal (en Termux el temporal
   es `$TMPDIR`, no `/tmp`):
   ```sh
   RESTORE_DIR="$(mktemp -d)"
   openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
     -in control-center.tar.gz.enc -out "$RESTORE_DIR/cc-restore.tar.gz"
   ```
2. Descomprimir en el temporal y comprobar la base:
   ```sh
   mkdir -p "$RESTORE_DIR/extraido"
   tar -xzf "$RESTORE_DIR/cc-restore.tar.gz" -C "$RESTORE_DIR/extraido"
   ~/servidor/control-center/.venv/bin/python -c "import sqlite3,sys; c=sqlite3.connect('file:'+sys.argv[1]+'?mode=ro', uri=True); print(c.execute('PRAGMA integrity_check').fetchone()[0])" "$RESTORE_DIR/extraido/control-center.sqlite3"
   ```
   Debe decir `ok`. El paquete contiene `control-center.sqlite3`,
   `secret_key` y `manifest.txt`.
3. Respaldar primero los datos vivos actuales y detener el panel.
4. Copiar con permisos 600 a `~/servidor/control-center-data/`:
   ```sh
   cp "$RESTORE_DIR/extraido/control-center.sqlite3" "$RESTORE_DIR/extraido/secret_key" ~/servidor/control-center-data/
   chmod 600 ~/servidor/control-center-data/control-center.sqlite3 ~/servidor/control-center-data/secret_key
   ```
5. Borrar el temporal: `rm -rf "$RESTORE_DIR"`.
6. Arrancar el panel y comprobar el inicio de sesión.

## Si se pierde la contraseña

El respaldo cifrado es irrecuperable. Hay que crear una contraseña nueva y
volver a ejecutar el script: genera un `.enc` nuevo que sustituye al
anterior en la nube.

## Notas

- No se toca la clave de Groq, la contraseña de WebDAV, los modelos Ollama
  ni la PC.
- El destino remoto es el mismo SFTP de `respaldo.sh` (POCO, usuario
  `u0_a441`, puerto 8022). Si el POCO tiene el SSH de Termux apagado, la
  subida falla con `connection refused`: hay que abrir Termux en el POCO y
  arrancar `sshd`, y volver a ejecutar el script.
- El formato usa AES-CBC con PBKDF2. La comprobación de descifrado, el
  `integrity_check` de SQLite y los hashes del manifiesto detectan muchos
  daños accidentales, pero AES-CBC por sí solo no autentica el archivo
  frente a una modificación intencional. Para datos que necesiten esa
  garantía, migra a un formato autenticado antes de confiar en el archivo
  como única copia de recuperación.

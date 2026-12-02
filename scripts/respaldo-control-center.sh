#!/data/data/com.termux/files/usr/bin/bash
# respaldo-control-center.sh — Respaldo cifrado del Control Center en la nube.
#
# Qué cubre: la base de datos del panel (control-center.sqlite3) y su clave
# de sesión (secret_key), tomadas de ~/servidor/control-center-data/.
# Ambas van DENTRO de un archivo cifrado; la SECRET_KEY nunca se sube en claro.
#
# Cifrado: openssl enc -aes-256-cbc -pbkdf2 -iter 200000 (sin GPG en Termux).
# La contraseña NO se guarda en este script ni en el paquete. Se obtiene de:
#   1) el archivo $HOME/.config/control-center-backup-passphrase (modo 600),
#      fuera del árbol web y fuera de ~/servidor, o
#   2) si no existe ese archivo y hay terminal, se pide por teclado (dos veces).
# Sin archivo y sin terminal (p. ej. cron) el script termina con código 2 y
# respaldo.sh lo registra como AVISO sin romper el resto del respaldo.
#
# Destino remoto (mismo que respaldo.sh):
#   respaldo:storage/shared/RespaldosServidor/Servidor/datos/control-center.tar.gz.enc
# Copia local (cifrada) de staging:
#   ~/servidor/backups/control-center-data/control-center.tar.gz.enc (modo 600)
#
# Uso:
#   sh ~/servidor/scripts/respaldo-control-center.sh            # respaldo + subida + verificación
#   sh ~/servidor/scripts/respaldo-control-center.sh --local-only
#   sh ~/servidor/scripts/respaldo-control-center.sh --verify-only [archivo.enc]
#   sh ~/servidor/scripts/respaldo-control-center.sh --verify-remote
#
# Crear la contraseña (la hace Enrique, una sola vez):
#   mkdir -p ~/.config
#   printf '%s\n' 'TU-CONTRASEÑA-LARGA-AQUI' > ~/.config/control-center-backup-passphrase
#   chmod 600 ~/.config/control-center-backup-passphrase
#   (mejor: escribirla con un editor, sin dejarla en el historial del shell)
# Sin esa contraseña el respaldo cifrado NO se puede restaurar. No hay forma
# de recuperarla: guárdala en un lugar seguro fuera del teléfono.
#
# Restauración (ver también respaldo-control-center-README.md):
#   1) Descargar el .enc a un temporal y descifrarlo con la misma contraseña:
#        RESTORE_DIR="$(mktemp -d)"
#        openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
#          -in control-center.tar.gz.enc -out "$RESTORE_DIR/cc-restore.tar.gz"
#   2) Descomprimir en el temporal y comprobar la base:
#        mkdir -p "$RESTORE_DIR/extraido"
#        tar -xzf "$RESTORE_DIR/cc-restore.tar.gz" -C "$RESTORE_DIR/extraido"
#        python3 -c "import sqlite3,sys; c=sqlite3.connect('file:'+sys.argv[1]+'?mode=ro', uri=True); print(c.execute('PRAGMA integrity_check').fetchone()[0])" "$RESTORE_DIR/extraido/control-center.sqlite3"
#      (ajusta la ruta al $RESTORE_DIR real; debe decir ok)
#   3) Con el panel detenido, copiar control-center.sqlite3 y secret_key a
#      ~/servidor/control-center-data/ con permisos 600, y borrar el temporal.
#   Nunca restaures sobre los datos vivos sin haberlos respaldado antes.
set -o pipefail
export PATH="/data/data/com.termux/files/usr/bin:$PATH"

DATA_DIR="$HOME/servidor/control-center-data"
DB="$DATA_DIR/control-center.sqlite3"
SECRET="$DATA_DIR/secret_key"
VENV_PY="$HOME/servidor/control-center/.venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"
DEST="respaldo:storage/shared/RespaldosServidor/Servidor/datos"
REMOTE_NAME="control-center.tar.gz.enc"
STAGE_DIR="$HOME/servidor/backups/control-center-data"
STAGE_FILE="$STAGE_DIR/$REMOTE_NAME"
LOG="$HOME/servidor/scripts/respaldo-control-center.log"
PASS_FILE="${CC_BACKUP_PASSPHRASE_FILE:-$HOME/.config/control-center-backup-passphrase}"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG"; }

TMPDIR_WORK=""
PASS_TMP=""
TMP_STAGE_FILE=""
TEMP_DIRS=()

registrar_temporal() {
    TEMP_DIRS+=("$1")
}

limpiar() {
    [ -n "$PASS_TMP" ] && [ -f "$PASS_TMP" ] && rm -f "$PASS_TMP"
    [ -n "$TMP_STAGE_FILE" ] && [ -f "$TMP_STAGE_FILE" ] && rm -f "$TMP_STAGE_FILE"
    for path in "${TEMP_DIRS[@]}"; do
        [ -n "$path" ] && [ -d "$path" ] && rm -rf "$path"
    done
}
trap limpiar EXIT
trap 'log "ERROR: Respaldo interrumpido por señal"; exit 130' INT TERM HUP

# Verificación de restauración en temporal: descifra un .enc en $TMPDIR,
# comprueba que la BD abre e integrity_check dice "ok", y borra el temporal.
# No toca los datos vivos. Devuelve 0 si es restaurable, 1 si no.
verificar_enc() {
    local enc="$1"
    local origen="$2"
    local vtmp
    vtmp="$(mktemp -d)"
    registrar_temporal "$vtmp"
    chmod 700 "$vtmp"
    if ! openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
            -in "$enc" -out "$vtmp/bundle.tar.gz" -pass "file:$PASS_TMP" 2>"$vtmp/openssl.err"; then
        log "ERROR: no se pudo descifrar $origen (contraseña incorrecta o archivo dañado)"
        sed 's/^/  openssl: /' "$vtmp/openssl.err" >> "$LOG" 2>/dev/null || true
        rm -rf "$vtmp"
        return 1
    fi
    if ! tar -tzf "$vtmp/bundle.tar.gz" > "$vtmp/contenido.txt" 2>"$vtmp/tar.err"; then
        log "ERROR: el paquete descifrado de $origen no es un tar.gz válido"
        rm -rf "$vtmp"
        return 1
    fi
    if [ "$(wc -l < "$vtmp/contenido.txt")" -ne 3 ] \
        || ! grep -Fxq 'control-center.sqlite3' "$vtmp/contenido.txt" \
        || ! grep -Fxq 'secret_key' "$vtmp/contenido.txt" \
        || ! grep -Fxq 'manifest.txt' "$vtmp/contenido.txt"; then
        log "ERROR: el paquete de $origen no contiene exactamente los archivos esperados"
        rm -rf "$vtmp"
        return 1
    fi
    mkdir -p "$vtmp/extraido"
    tar -xzf "$vtmp/bundle.tar.gz" -C "$vtmp/extraido" -- control-center.sqlite3 secret_key manifest.txt 2>/dev/null || { log "ERROR: no se pudo extraer $origen"; rm -rf "$vtmp"; return 1; }
    if ! "$VENV_PY" -c 'import hashlib,pathlib,re,sys; p=pathlib.Path(sys.argv[1]); m={x.group(1):x.group(2) for line in (p/"manifest.txt").read_text(encoding="ascii").splitlines() if (x:=re.fullmatch(r"sha256 (control-center\.sqlite3|secret_key): ([0-9a-f]{64})",line))}; names=("control-center.sqlite3","secret_key"); sys.exit(0 if len(m)==2 and all(hashlib.sha256((p/n).read_bytes()).hexdigest()==m[n] for n in names) else 1)' "$vtmp/extraido" 2>"$vtmp/manifest.err"; then
        log "ERROR: los hashes del manifiesto de $origen no coinciden"
        cat "$vtmp/manifest.err" >> "$LOG" 2>/dev/null || true
        rm -rf "$vtmp"
        return 1
    fi
    local res
    res="$("$VENV_PY" -c 'import sqlite3,sys; c=sqlite3.connect("file:"+sys.argv[1]+"?mode=ro", uri=True, timeout=10); print(c.execute("PRAGMA integrity_check").fetchone()[0]); c.close()' "$vtmp/extraido/control-center.sqlite3" 2>"$vtmp/sqlite.err")"
    if [ "$res" != "ok" ]; then
        log "ERROR: integrity_check de $origen no dio ok: $res"
        cat "$vtmp/sqlite.err" >> "$LOG" 2>/dev/null || true
        rm -rf "$vtmp"
        return 1
    fi
    [ -s "$vtmp/extraido/secret_key" ] || { log "ERROR: secret_key vacía en $origen"; rm -rf "$vtmp"; return 1; }
    log "Verificación OK: $origen descifra en temporal, BD integrity_check=ok, secret_key presente (temporal borrado)"
    rm -rf "$vtmp"
    return 0
}

obtener_contrasena() {
    PASS_TMP="$(mktemp)"
    chmod 600 "$PASS_TMP"
    if [ -f "$PASS_FILE" ]; then
        [ -L "$PASS_FILE" ] && { log "ERROR: el archivo de contraseña no puede ser un enlace simbólico"; return 1; }
        perm="$(stat -c %a "$PASS_FILE" 2>/dev/null || echo "?")"
        if [ "$perm" != "600" ]; then
            log "AVISO: permisos de $PASS_FILE eran $perm, se ajustan a 600"
            chmod 600 "$PASS_FILE"
        fi
        cat "$PASS_FILE" > "$PASS_TMP"
        chmod 600 "$PASS_TMP"
    elif [ -t 0 ]; then
        printf 'Contraseña del respaldo cifrado: ' >&2
        IFS= read -r -s pw1 < /dev/tty; printf '\n' >&2
        printf 'Repite la contraseña: ' >&2
        IFS= read -r -s pw2 < /dev/tty; printf '\n' >&2
        [ "$pw1" = "$pw2" ] || { log "ERROR: las contraseñas no coinciden"; return 1; }
        printf '%s\n' "$pw1" > "$PASS_TMP"
        chmod 600 "$PASS_TMP"
        pw1=""; pw2=""
    else
        log "AVISO: no hay archivo de contraseña ($PASS_FILE) ni terminal; se omite el respaldo cifrado (código 2)"
        return 2
    fi
    # Longitud mínima 12 caracteres (sin contar el salto de línea final).
    if ! "$VENV_PY" -c 'import pathlib,sys; b=pathlib.Path(sys.argv[1]).read_bytes(); b=b[:-1] if b.endswith(b"\n") else b; b=b[:-1] if b.endswith(b"\r") else b; sys.exit(0 if len(b)>=12 and not any(c in b for c in (b"\r",b"\n",b"\0")) else 1)' "$PASS_TMP"; then
        log "ERROR: la contraseña tiene menos de 12 caracteres"
        return 1
    fi
    return 0
}

hacer_respaldo_local() {
    log "Iniciando respaldo cifrado del Control Center"
    [ -d "$DATA_DIR" ] || { log "ERROR: no existe $DATA_DIR"; return 1; }
    if [ -L "$DB" ] || [ -L "$SECRET" ]; then
        log "ERROR: enlaces simbólicos no aceptados en los datos del panel"
        return 1
    fi
    [ -f "$DB" ] || { log "ERROR: falta $DB"; return 1; }
    [ -f "$SECRET" ] || { log "ERROR: falta $SECRET"; return 1; }
    [ ! -L "$STAGE_DIR" ] || { log "ERROR: la carpeta de staging no puede ser enlace simbólico"; return 1; }
    mkdir -p "$STAGE_DIR"
    [ ! -L "$STAGE_DIR" ] || { log "ERROR: la carpeta de staging no puede ser enlace simbólico"; return 1; }
    chmod 700 "$STAGE_DIR"
    TMPDIR_WORK="$(mktemp -d)"
    registrar_temporal "$TMPDIR_WORK"
    chmod 700 "$TMPDIR_WORK"
    # Snapshot consistente con la API backup() de SQLite (nunca se copia la BD viva).
    if ! "$VENV_PY" -c 'import sqlite3,sys; src=sqlite3.connect("file:"+sys.argv[1]+"?mode=ro", uri=True, timeout=10); dst=sqlite3.connect(sys.argv[2]); src.backup(dst); dst.close(); src.close()' "$DB" "$TMPDIR_WORK/control-center.sqlite3" 2>>"$LOG"; then
        log "ERROR: falló el snapshot de la base de datos"
        return 1
    fi
    cp "$SECRET" "$TMPDIR_WORK/secret_key"
    chmod 600 "$TMPDIR_WORK/control-center.sqlite3" "$TMPDIR_WORK/secret_key"
    {
        echo "Respaldo cifrado del Control Center"
        echo "Fecha: $(date '+%Y-%m-%d %H:%M:%S %Z')"
        echo "Equipo: $(hostname)"
        echo "Archivos: control-center.sqlite3, secret_key"
        echo "sha256 control-center.sqlite3: $(sha256sum "$TMPDIR_WORK/control-center.sqlite3" | cut -d' ' -f1)"
        echo "sha256 secret_key: $(sha256sum "$TMPDIR_WORK/secret_key" | cut -d' ' -f1)"
    } > "$TMPDIR_WORK/manifest.txt"
    chmod 600 "$TMPDIR_WORK/manifest.txt"
    tar -czf "$TMPDIR_WORK/bundle.tar.gz" -C "$TMPDIR_WORK" control-center.sqlite3 secret_key manifest.txt || { log "ERROR: falló el empaquetado"; return 1; }
    chmod 600 "$TMPDIR_WORK/bundle.tar.gz"
    # Cifrar primero a un archivo temporal en el mismo directorio. Solo se
    # reemplaza el último respaldo local después de descifrar y validar este.
    [ ! -d "$STAGE_FILE" ] || { log "ERROR: el destino del respaldo es una carpeta"; return 1; }
    TMP_STAGE_FILE="$(mktemp "$STAGE_DIR/.control-center-XXXXXX")"
    chmod 600 "$TMP_STAGE_FILE"
    if ! openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt \
            -in "$TMPDIR_WORK/bundle.tar.gz" -out "$TMP_STAGE_FILE" -pass "file:$PASS_TMP" 2>>"$LOG"; then
        log "ERROR: falló el cifrado con openssl"
        return 1
    fi
    chmod 600 "$TMP_STAGE_FILE"
    verificar_enc "$TMP_STAGE_FILE" "copia local nueva" || return 1
    mv -f "$TMP_STAGE_FILE" "$STAGE_FILE"
    TMP_STAGE_FILE=""
    log "Respaldo cifrado local: $STAGE_FILE ($(stat -c %s "$STAGE_FILE") bytes, sha256 $(sha256sum "$STAGE_FILE" | cut -d' ' -f1))"
    return 0
}

subir_y_verificar_remoto() {
    local version_name version_remote vtmp ok intento
    version_name="control-center-$(date '+%Y%m%dT%H%M%S')-$$.tar.gz.enc"
    version_remote="$DEST/$version_name"
    log "Subiendo copia versionada a $version_remote"
    rclone mkdir "$DEST" >>"$LOG" 2>&1 || log "AVISO: no se pudo crear $DEST en la nube (se intenta la subida de todos modos)"
    ok=0
    for intento in 1 2; do
        if rclone copyto "$STAGE_FILE" "$version_remote" >>"$LOG" 2>&1; then ok=1; break; fi
        log "AVISO: intento $intento de subida falló; se reintenta"
        sleep 10
    done
    [ "$ok" = "1" ] || { log "ERROR: falló la subida a la nube tras 2 intentos"; return 1; }
    log "Subida versionada completada: $version_remote"

    # Descarga y valida la copia nueva antes de actualizar el alias estable;
    # así, una subida dañada no reemplaza el último respaldo válido.
    vtmp="$(mktemp -d)"; registrar_temporal "$vtmp"; chmod 700 "$vtmp"
    if ! rclone copyto "$version_remote" "$vtmp/$version_name" >>"$LOG" 2>&1; then
        log "ERROR: no se pudo descargar la copia versionada para verificarla"
        return 1
    fi
    verificar_enc "$vtmp/$version_name" "copia versionada de la nube" || return 1

    log "Actualizando el alias más reciente $DEST/$REMOTE_NAME"
    if ! rclone copyto "$STAGE_FILE" "$DEST/$REMOTE_NAME" >>"$LOG" 2>&1; then
        log "ERROR: la versión quedó guardada, pero no se pudo actualizar el alias más reciente"
        return 1
    fi
    if ! rclone copyto "$DEST/$REMOTE_NAME" "$vtmp/$REMOTE_NAME" >>"$LOG" 2>&1; then
        log "ERROR: no se pudo descargar el alias más reciente para verificarlo"
        return 1
    fi
    verificar_enc "$vtmp/$REMOTE_NAME" "alias más reciente de la nube" || return 1
    log "Verificación remota completa: alias vigente y copia versionada conservados"
    return 0
}

# --- modos ---
MODO="${1:-}"
case "$MODO" in
    --verify-only)
        ENC="${2:-$STAGE_FILE}"
        [ -f "$ENC" ] || { log "ERROR: no existe $ENC para verificar"; exit 1; }
        obtener_contrasena || exit $?
        verificar_enc "$ENC" "$ENC" || exit 1
        log "Verificación completada correctamente"
        exit 0
        ;;
    --verify-remote)
        obtener_contrasena || exit $?
        vtmp="$(mktemp -d)"; registrar_temporal "$vtmp"; chmod 700 "$vtmp"
        rclone copyto "$DEST/$REMOTE_NAME" "$vtmp/$REMOTE_NAME" >>"$LOG" 2>&1 || { log "ERROR: no se pudo descargar $DEST/$REMOTE_NAME"; rm -rf "$vtmp"; exit 1; }
        verificar_enc "$vtmp/$REMOTE_NAME" "copia de la nube" || { rm -rf "$vtmp"; exit 1; }
        rm -rf "$vtmp"
        log "Verificación remota completada correctamente"
        exit 0
        ;;
    --local-only|"")
        obtener_contrasena || exit $?
        hacer_respaldo_local || exit 1
        if [ "$MODO" = "--local-only" ]; then
            log "Respaldo cifrado local completado (sin subir: --local-only)"
            exit 0
        fi
        subir_y_verificar_remoto || exit 1
        log "Respaldo cifrado del Control Center completado correctamente"
        exit 0
        ;;
    *)
        echo "Uso: $0 [--local-only | --verify-only [archivo.enc] | --verify-remote]" >&2
        exit 2
        ;;
esac

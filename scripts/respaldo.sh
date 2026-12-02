#!/data/data/com.termux/files/usr/bin/bash
set -o pipefail
export PATH="/data/data/com.termux/files/usr/bin:$PATH"

LOG="$HOME/servidor/scripts/respaldo.log"
DEST="respaldo:storage/shared/RespaldosServidor/Servidor"

registrar_interrupcion() {
    signal="$1"
    code="$2"
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] ERROR: Respaldo interrumpido por señal $signal" | tee -a "$LOG"
    exit "$code"
}
trap 'registrar_interrupcion HUP 129' HUP
trap 'registrar_interrupcion INT 130' INT
trap 'registrar_interrupcion TERM 143' TERM

# Copia una carpeta al destino remoto indicado. Antes de copiar crea la
# carpeta en la nube (rclone mkdir) para que aparezca aunque el origen
# este vacio: rclone copy de un origen vacio no crea la carpeta en
# destino y el registro decia "completado" sin que existiera nada.
respaldar() {
    nombre="$1"
    origen="$2"
    destino="$3"
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Respaldando: $nombre" | tee -a "$LOG"
    if ! rclone mkdir "$destino" 2>&1 | tee -a "$LOG"; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] AVISO: no se pudo crear $destino en la nube (se intenta la copia de todos modos)" | tee -a "$LOG"
    fi
    if ! rclone copy "$origen" "$destino" 2>&1 | tee -a "$LOG"; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] ERROR: Falló el respaldo de $nombre" | tee -a "$LOG"
        exit 1
    fi
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Respaldo completado: $nombre" | tee -a "$LOG"
}

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Iniciando respaldo" | tee -a "$LOG"

# Almacenamiento compartido (archivos de usuario).
respaldar "archivos" "$HOME/storage/shared/Servidor/archivos" "$DEST/archivos"
respaldar "proyectos" "$HOME/storage/shared/Servidor/proyectos" "$DEST/proyectos"

# Proyectos del servidor (apps estaticas en ~/servidor/proyectos/).
# ANTES se copiaba al mismo destino "$DEST/proyectos" que la carpeta de
# usuario y ambas se mezclaban; ahora va a "$DEST/proyectos-servidor".
respaldar "proyectos-servidor" "$HOME/servidor/proyectos" "$DEST/proyectos-servidor"

# Paquete de instalacion de la PC (Etapa 3, objetivos 8-11): scripts y
# documentacion para correr una sola vez en nitro5. Sin secretos: solo
# la clave PUBLICA s22_to_nitro5.pub y la de Muse.
respaldar "pc-setup" "$HOME/servidor/pc-setup" "$DEST/pc-setup"

# 2026-11-23: se quitaron los respaldos de la documentacion de IA
# (~/servidor/ia) y de la base de notas (notas.sqlite3). Las copias que ya
# estan en la nube (ia/ y datos/notas.sqlite3) quedan sin borrar.

# Respaldo cifrado del Control Center (pendiente 2): base de datos y clave
# de sesión en un .enc con openssl. No es fatal: si no hay contraseña o
# falla la subida, queda como AVISO y el resto del respaldo sigue.
# La contraseña vive en ~/.config/control-center-backup-passphrase (600).
if [ -x "$HOME/servidor/scripts/respaldo-control-center.sh" ]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Respaldando: control-center (cifrado)" | tee -a "$LOG"
    if "$HOME/servidor/scripts/respaldo-control-center.sh" >> "$LOG" 2>&1; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] Respaldo completado: control-center (cifrado)" | tee -a "$LOG"
    else
        code="$?"
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] AVISO: respaldo cifrado del Control Center omitido o fallido (código $code, ver respaldo-control-center.log)" | tee -a "$LOG"
    fi
fi

# Verificacion final (solo lectura, no es fatal): lista las carpetas que
# quedaron en la nube para que el registro pruebe que existen.
echo "[$(date '+%Y-%m-%d %H:%M:%S')] Verificando carpetas en la nube" | tee -a "$LOG"
if ! rclone lsd "$DEST" 2>&1 | tee -a "$LOG"; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] AVISO: no se pudo listar la nube (el respaldo ya se completo)" | tee -a "$LOG"
fi

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Respaldo completado correctamente" | tee -a "$LOG"

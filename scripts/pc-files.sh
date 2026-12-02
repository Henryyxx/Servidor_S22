#!/data/data/com.termux/files/usr/bin/sh
# Acceso a archivos de nitro5 por SFTP/rclone (objetivo 9, Etapa 3).
# Usa el remoto rclone "nitro5" (SFTP a 100.83.148.102 con la llave
# dedicada ~/.ssh/s22_to_nitro5). No hay contrasenas en este script.
# Requisito previo: Paso 01 del paquete ~/servidor/pc-setup/ en la PC.
# Uso:
#   pc-files.sh check                 # prueba el remoto rclone
#   pc-files.sh ls [ruta]             # lista (por defecto: home de Enrique)
#   pc-files.sh get <remoto> <local>  # descarga un archivo/carpeta
#   pc-files.sh put <local> <remoto>  # sube un archivo/carpeta
#   pc-files.sh tree [ruta]           # arbol de carpetas (max. 2 niveles)
# Rutas remotas: relativas al home de Enrique (ej. "ServidorPC/notas.txt").
# Salida 0 = OK, 1 = fallo.
set -u
REMOTE="nitro5:"
TIMEOUT=25

usage() {
  echo "Uso: pc-files.sh check | ls [ruta] | get <remoto> <local> | put <local> <remoto> | tree [ruta]"
  echo "Remoto rclone: nitro5 (SFTP a nitro5 por Tailscale, llave dedicada del S22)"
}

case "${1:-}" in
  check)
    if timeout "$TIMEOUT" rclone lsd "$REMOTE" >/dev/null 2>&1; then
      echo "OK: rclone llega a nitro5 (remoto nitro5)."
    else
      echo "FALLO: rclone no llega a nitro5."
      echo "Verifica: PC encendida, Tailscale conectado en la PC y Paso 01 del paquete pc-setup corrido."
      exit 1
    fi
    ;;
  ls)
    timeout "$TIMEOUT" rclone ls "${REMOTE}${2:-}" || exit 1
    ;;
  tree)
    timeout "$TIMEOUT" rclone tree --dirs-only --level 2 "${REMOTE}${2:-}" 2>/dev/null || timeout "$TIMEOUT" rclone lsd -R --max-depth 2 "${REMOTE}${2:-}" || exit 1
    ;;
  get)
    [ "${3:-}" != "" ] || { echo "Uso: pc-files.sh get <ruta-remota> <destino-local>"; exit 1; }
    timeout 300 rclone copy "${REMOTE}$2" "$3" --progress || exit 1
    echo "Descargado: $2 -> $3"
    ;;
  put)
    [ "${3:-}" != "" ] || { echo "Uso: pc-files.sh put <ruta-local> <destino-remoto>"; exit 1; }
    [ -e "$2" ] || { echo "No existe: $2"; exit 1; }
    timeout 300 rclone copy "$2" "${REMOTE}$3" --progress || exit 1
    echo "Subido: $2 -> nitro5:$3"
    ;;
  *)
    usage
    exit 1
    ;;
esac

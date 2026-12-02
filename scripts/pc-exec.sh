#!/data/data/com.termux/files/usr/bin/sh
# Ejecucion remota en nitro5 por SSH (objetivo 10, Etapa 3).
# Usa la llave dedicada generada en el S22 (~/.ssh/s22_to_nitro5);
# la llave privada NUNCA sale del S22 y aqui no hay contrasenas.
# Requisito previo: correr el paquete ~/servidor/pc-setup/ en la PC
# (Paso 01), que instala esa llave publica en authorized_keys.
# Nota 2026-11-16 (hallazgo 3, revision externa): la host key de nitro5 esta fijada en ~/.ssh/known_hosts y se verifica con StrictHostKeyChecking=yes; ya no se acepta cualquier clave de host.
# Uso:
#   pc-exec.sh check                 # prueba conexion y login SSH
#   pc-exec.sh exec <comando...>     # ejecuta en PowerShell remoto
#   pc-exec.sh ps                    # procesos con mas CPU/memoria
#   pc-exec.sh info                  # equipo, uptime, disco, GPU
#   pc-exec.sh uptime                # tiempo activo de Windows
# Sin argumentos muestra esta ayuda. Salida 0 = OK, 1 = fallo.
#
# Nota 2026-11-16: la shell remota por defecto de OpenSSH en Windows
# es cmd, no PowerShell. Si un comando PowerShell con tuberias (|)
# se envia con -Command sin protegerlo, cmd parte el comando en la
# tuberia e intenta ejecutar Select-Object / Sort-Object como si
# fueran programas de cmd (exit 255). Por eso info y ps usan
# ps_encoded: el script se codifica en UTF-16LE base64 y se envia
# con powershell -EncodedCommand, sin que cmd lo toque.
set -u
HOST="100.83.148.102"
USER="jeaa_"
KEY="$HOME/.ssh/s22_to_nitro5"
TIMEOUT=20

ssh_base() {
  timeout "$TIMEOUT" ssh -i "$KEY" -o BatchMode=yes -o ConnectTimeout=10 \
    -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$HOME/.ssh/known_hosts" \
    -p 22 "$USER@$HOST" "$@"
}

# Ejecuta un script PowerShell sin problemas de comillas ni tuberias.
# Uso: ps_encoded 'script PowerShell en una linea'
ps_encoded() {
  script="$1"
  b64=$(printf '%s' "$script" | python3 -c 'import sys,base64; print(base64.b64encode(sys.stdin.read().encode("utf-16-le")).decode())')
  timeout "$TIMEOUT" ssh -i "$KEY" -o BatchMode=yes -o ConnectTimeout=10 \
    -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$HOME/.ssh/known_hosts" \
    -p 22 "$USER@$HOST" powershell -NoProfile -EncodedCommand "$b64"
}

usage() {
  echo "Uso: pc-exec.sh check | exec <comando...> | ps | info | uptime"
  echo "PC: nitro5 ($HOST) por Tailscale, llave $KEY"
}

case "${1:-}" in
  check)
    if [ ! -f "$KEY" ]; then echo "Falta la llave $KEY"; exit 1; fi
    if ssh_base powershell -NoProfile -Command "hostname; whoami"; then
      echo "OK: login SSH a nitro5 funciona."
    else
      echo "FALLO: no se pudo entrar a nitro5 por SSH."
      echo "Verifica: PC encendida, Tailscale conectado en la PC y Paso 01 del paquete pc-setup corrido."
      exit 1
    fi
    ;;
  exec)
    shift
    [ "$#" -gt 0 ] || { echo "Falta el comando."; usage; exit 1; }
    ssh_base powershell -NoProfile -Command "$*"
    ;;
  ps)
    ps_encoded 'Get-Process | Sort-Object CPU -Descending | Select-Object -First 15 Id, ProcessName, CPU, WorkingSet64, StartTime | Format-Table -AutoSize'
    ;;
  info)
    ps_encoded '$cs = Get-CimInstance Win32_ComputerSystem; $os = Get-CimInstance Win32_OperatingSystem; $gpu = Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name; $d = Get-PSDrive C; Write-Output "Equipo: $($cs.Manufacturer) $($cs.Model)"; Write-Output "Windows: $($os.Caption) ($($os.Version))"; Write-Output "Arranque: $($os.LastBootUpTime)"; Write-Output "GPU: $($gpu -join "; ")"; Write-Output "Disco C: $([math]::Round($d.Free/1GB,1)) GB libres de $([math]::Round(($d.Used+$d.Free)/1GB,1)) GB"'
    ;;
  uptime)
    ssh_base powershell -NoProfile -Command "(Get-Date) - (Get-CimInstance Win32_OperatingSystem).LastBootUpTime"
    ;;
  *)
    usage
    exit 1
    ;;
esac

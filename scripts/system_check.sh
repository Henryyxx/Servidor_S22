#!/data/data/com.termux/files/usr/bin/sh
# Supervision de recursos del S22 (objetivo 13, Etapa 3).
# Solo lectura: df, /proc/meminfo, /proc/loadavg, /proc/uptime,
# sensores thermal_zone y estado de servicios runit (sv status).
# Sin termux-api: la bateria no se puede leer desde Termux sin esa
# app (termux-battery-status no existe y dumpsys no esta disponible);
# si se instala Termux:API, este script puede ampliarse.
# Escribe control-center-data/system_status.json (una sola linea) y
# anade una linea a servidor/scripts/system_check.log.
# Uso: system_check.sh [--json]
# Salida: 0 = todo dentro de umbrales, 1 = algun aviso (disco >= 90%
#         o temperatura >= 60 C o algun servicio esperado caido).
set -u
HOME_DIR="$HOME"
DATA_DIR="$HOME_DIR/servidor/control-center-data"
OUT_JSON="$DATA_DIR/system_status.json"
LOG_FILE="$HOME_DIR/servidor/scripts/system_check.log"
SVDIR="/data/data/com.termux/files/usr/var/service"
export SVDIR

stamp() { date '+%Y-%m-%d %H:%M:%S %Z'; }
log() { printf '[%s] %s\n' "$(stamp)" "$*" >> "$LOG_FILE"; }

# --- disco (raiz de Termux y almacenamiento compartido) ---
disk_json() { # $1 = ruta, $2 = etiqueta
  set -- "$1" "$2"
  line=$(df -k "$1" 2>/dev/null | tail -1)
  if [ -z "$line" ]; then
    printf '{"label":"%s","path":"%s","available":false}' "$2" "$1"
    return
  fi
  total=$(printf '%s' "$line" | awk '{print $2}')
  used=$(printf '%s' "$line" | awk '{print $3}')
  avail=$(printf '%s' "$line" | awk '{print $4}')
  pct=$(printf '%s' "$line" | awk '{print $5}' | tr -d '%')
  case "$total" in ''|*[!0-9]*) total=0 ;; esac
  case "$used" in ''|*[!0-9]*) used=0 ;; esac
  case "$avail" in ''|*[!0-9]*) avail=0 ;; esac
  case "$pct" in ''|*[!0-9]*) pct=0 ;; esac
  printf '{"label":"%s","path":"%s","available":true,"total_kb":%s,"used_kb":%s,"free_kb":%s,"used_percent":%s}' \
    "$2" "$1" "$total" "$used" "$avail" "$pct"
}

# --- memoria desde /proc/meminfo ---
mem_total=0; mem_avail=0
while IFS=: read -r key rest; do
  case "$key" in
    MemTotal) mem_total=$(printf '%s' "$rest" | awk '{print $1 * 1024}') ;;
    MemAvailable) mem_avail=$(printf '%s' "$rest" | awk '{print $1 * 1024}') ;;
  esac
done < /proc/meminfo 2>/dev/null
case "$mem_total" in ''|*[!0-9]*) mem_total=0 ;; esac
case "$mem_avail" in ''|*[!0-9]*) mem_avail=0 ;; esac
mem_used=$((mem_total - mem_avail))
[ "$mem_used" -lt 0 ] && mem_used=0
if [ "$mem_total" -gt 0 ]; then mem_pct=$((mem_used * 100 / mem_total)); else mem_pct=0; fi

# --- carga y tiempo activo ---
# /proc/loadavg y /proc/uptime estan denegados por SELinux en este Termux,
# pero el binario `uptime` si los lee: se usa su salida como respaldo.
load1="null"; load5="null"; load15="null"
if [ -r /proc/loadavg ]; then
  set -- $(cat /proc/loadavg)
  load1=$1; load5=$2; load15=$3
else
  up_line=$(uptime 2>/dev/null || echo "")
  case "$up_line" in
    *"load average:"*)
      load_str=$(printf '%s' "$up_line" | sed -E 's/^.*load average: //; s/,//g')
      set -- $load_str
      load1=${1:-null}; load5=${2:-null}; load15=${3:-null}
      ;;
  esac
fi
uptime_s="null"
if [ -r /proc/uptime ]; then
  uptime_s=$(awk '{print int($1)}' /proc/uptime)
else
  up_line=$(uptime 2>/dev/null || echo "")
  case "$up_line" in
    *" up "*)
      up_part=$(printf '%s' "$up_line" | sed -E 's/^.* up //; s/, *[0-9]+ users?.*//')
      d=0; rest="$up_part"
      case "$up_part" in
        *" day, "*|*" days, "*)
          d=$(printf '%s' "$up_part" | sed -E 's/^([0-9]+) days?,.*/\1/')
          rest=$(printf '%s' "$up_part" | sed -E 's/^[0-9]+ days?, //')
          ;;
      esac
      case "$rest" in
        *:*)
          h=${rest%%:*}; m=${rest##*:}
          case "$h$m" in *[!0-9]*) ;; *) uptime_s=$((d * 86400 + h * 3600 + m * 60)) ;; esac
          ;;
        *" min"*)
          m=${rest%% *}
          case "$m" in *[!0-9]*) ;; *) uptime_s=$((d * 86400 + m * 60)) ;; esac
          ;;
      esac
      ;;
  esac
fi

# --- temperatura: maxima valida de thermal_zone (miligardos; se ignoran
#     centinelas 0, -40000 y -273000 y lecturas fuera de 0-120 C) ---
temp_c="null"; temp_sensors=0
for f in /sys/class/thermal/thermal_zone*/temp; do
  [ -r "$f" ] || continue
  raw=$(cat "$f" 2>/dev/null || echo "")
  case "$raw" in ''|*[!0-9-]*) continue ;; esac
  if [ "$raw" -gt 0 ] && [ "$raw" -lt 120000 ]; then
    temp_sensors=$((temp_sensors + 1))
    if [ "$temp_c" = "null" ] || [ "$raw" -gt "$temp_c" ]; then temp_c=$raw; fi
  fi
done
if [ "$temp_c" != "null" ]; then
  temp_c=$(awk -v m="$temp_c" 'BEGIN {printf "%.1f", m / 1000}')
fi

# --- servicios runit esperados (sv status; nginx/sshd corren bajo otros
#     servicios: nginx bajo control-center-https, sshd como proceso suelto,
#     por eso se comprueba tambien el proceso) ---
services_json=""
first=1
for svc in control-center control-center-https crond rclone-webdav; do
  state="down"
  if [ -x /data/data/com.termux/files/usr/bin/sv ]; then
    if /data/data/com.termux/files/usr/bin/sv status "$svc" 2>/dev/null | grep -q '^run:'; then state="run"; fi
  fi
  entry=$(printf '{"id":"%s","state":"%s"}' "$svc" "$state")
  if [ "$first" = 1 ]; then services_json="$entry"; first=0; else services_json="$services_json,$entry"; fi
done
nginx_state="down"
pgrep -f '[n]ginx: master process' >/dev/null 2>&1 && nginx_state="run"
sshd_state="down"
pgrep -x sshd >/dev/null 2>&1 && sshd_state="run"
services_json="$services_json,{\"id\":\"nginx\",\"state\":\"$nginx_state\"},{\"id\":\"sshd\",\"state\":\"$sshd_state\"}"

# --- umbrales de aviso ---
overall=0
disk_home_pct=$(df -k "$HOME_DIR" 2>/dev/null | tail -1 | awk '{print $5}' | tr -d '%')
case "$disk_home_pct" in ''|*[!0-9]*) disk_home_pct=0 ;; esac
[ "$disk_home_pct" -ge 90 ] && overall=1
if [ "$temp_c" != "null" ]; then
  temp_int=$(awk -v t="$temp_c" 'BEGIN {print int(t)}')
  [ "$temp_int" -ge 60 ] && overall=1
fi
echo "$services_json" | grep -q '"state":"down"' && {
  case "$services_json" in
    *'"id":"control-center","state":"down"'*) overall=1 ;;
    *'"id":"control-center-https","state":"down"'*) overall=1 ;;
    *'"id":"rclone-webdav","state":"down"'*) overall=1 ;;
    *'"id":"crond","state":"down"'*) overall=1 ;;
  esac
}

mkdir -p "$DATA_DIR"
tmp_json="$OUT_JSON.tmp.$$"
{
  printf '{'
  printf '"updated_at":"%s",' "$(date -Iseconds)"
  printf '"disk_home":%s,' "$(disk_json "$HOME_DIR" "Termux (home)")"
  printf '"disk_shared":%s,' "$(disk_json "$HOME_DIR/storage/shared" "Almacenamiento compartido")"
  printf '"memory":{"total_bytes":%s,"available_bytes":%s,"used_bytes":%s,"used_percent":%s},' "$mem_total" "$mem_avail" "$mem_used" "$mem_pct"
  printf '"load_average":[%s,%s,%s],' "$load1" "$load5" "$load15"
  printf '"uptime_seconds":%s,' "$uptime_s"
  printf '"temperature_c":%s,"temperature_sensors":%s,' "$temp_c" "$temp_sensors"
  printf '"battery":null,'
  printf '"services":[%s],' "$services_json"
  printf '"overall_ok":%s' "$([ "$overall" = 0 ] && echo true || echo false)"
  printf '}\n'
} > "$tmp_json"
mv "$tmp_json" "$OUT_JSON"

log "system_check overall_ok=$([ "$overall" = 0 ] && echo true || echo false) disk_home=${disk_home_pct}% mem=${mem_pct}% temp=${temp_c}C sensors=${temp_sensors} load=${load1},${load5},${load15}"
if [ "${1:-}" = "--json" ]; then cat "$OUT_JSON"; else
  echo "Disco home: ${disk_home_pct}% usado | Memoria: ${mem_pct}% usada | Temp: ${temp_c} C (${temp_sensors} sensores) | Carga: ${load1} ${load5} ${load15}"
  echo "Estado guardado en $OUT_JSON (overall_ok=$([ "$overall" = 0 ] && echo true || echo false))"
fi
exit "$overall"

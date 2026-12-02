#!/data/data/com.termux/files/usr/bin/sh
# Salud de Etapa 3: comprueba panel, backend, WebDAV y apps; con --repair
# reinicia de forma supervisada solo el servicio que falle (tope: 1 reinicio
# por servicio cada 30 minutos, con marcador en control-center-data).
# Uso: check_apps.sh [--json] [--repair]
# Códigos de salida: 0 = todo OK, 1 = algún aviso.
# 2026-11-19 (estabilidad): http_code ya no devuelve "000000" (bug que
# hacia creer que panel/WebDAV estaban caidos y reiniciaba nginx cada
# hora); el panel por Tailscale y WebDAV se confirman 10 s despues antes
# de reiniciar; si sv restart falla se intenta sv up. Cron cada 10 min.
# 2026-11-19 (pendiente 3, revision externa): blindaje JSON — sanitize_code
# en todos los codigos que se insertan sin comillas, system_status.json
# validado antes de incrustarlo y validacion final del JSON con fallback
# minimo valido; apps_status.json ya no puede quedar ilegible en una caida.
# 2026-11-23 (limpieza): se quitaron las apps dinamicas notas, galeria e ia
# (chequeos, reparaciones y entradas en apps_status.json). Quedan panel,
# backend, WebDAV, /site/ y las apps estaticas de ~/servidor/proyectos.
HOME_DIR="$HOME"
PROJECTS_DIR="$HOME_DIR/servidor/proyectos"
DATA_DIR="$HOME_DIR/servidor/control-center-data"
OUT_JSON="$DATA_DIR/apps_status.json"
LOG_FILE="$HOME_DIR/servidor/scripts/apps_check.log"
BASE_URL="https://127.0.0.1:8766"
SV_BIN="/data/data/com.termux/files/usr/bin/sv"
SVDIR="/data/data/com.termux/files/usr/var/service"
export SVDIR
REPAIR_WINDOW=1800
REPAIR_WAIT=15

REPAIR=0
JSON_OUT=0
for arg in "$@"; do
  case "$arg" in
    --repair) REPAIR=1 ;;
    --json) JSON_OUT=1 ;;
  esac
done

stamp() { date '+%Y-%m-%d %H:%M:%S %Z'; }
log() { printf '[%s] %s\n' "$(stamp)" "$*" >> "$LOG_FILE"; }

sanitize_code() { # $1 -> exactamente 3 digitos o 000 (nunca "", "000000" ni texto)
  case "$1" in
    [0-9][0-9][0-9]) printf '%s' "$1" ;;
    *) printf '000' ;;
  esac
}

json_escape() { # $1 -> texto seguro dentro de comillas JSON (nombres de app)
  printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' | tr -d '\n\r'
}

http_code() { # $1 = url -> código de 3 dígitos o 000 (una sola vez)
  # 2026-11-19: antes era "curl ... -w '%{http_code}' || echo 000": cuando
  # curl fallaba, -w ya imprimía 000 y el || añadía otro 000 -> "000000".
  # Ese código nunca igualaba al esperado y check_apps --repair reiniciaba
  # nginx y WebDAV cada hora aunque estuvieran sanos. Ahora se captura la
  # salida y solo se devuelve 000 si no es un código de 3 dígitos.
  code=$(curl -sk -o /dev/null -w '%{http_code}' --max-time 5 "$1" 2>/dev/null)
  sanitize_code "$code"
}

# confirm_code <url> <esperado>: re-comprueba 10 s después si el primer
# intento no dio el código esperado. Un solo curl fallido (flap de
# Tailscale, reinicio en curso) no debe bastar para reiniciar un servicio.
confirm_code() {
  first=$(http_code "$1")
  [ "$first" = "$2" ] && { printf '%s' "$first"; return 0; }
  sleep 10
  http_code "$1"
}

json_bool() { # $1 = 0/1 -> true/false
  if [ "$1" = "1" ]; then echo true; else echo false; fi
}

# repairs: un intento por línea en un archivo temporal de esta corrida
# (repair_service se llama sin sustitución de comandos para no perder estado).
REPAIRS_FILE="$DATA_DIR/.repairs.$$.jsonl"
REPAIR_RESULT_FILE="$DATA_DIR/.repair_result.$$.txt"
: > "$REPAIRS_FILE"
repair_add() { # $1 = entrada JSON ya formada
  printf '%s\n' "$1" >> "$REPAIRS_FILE"
}

# repair_service <nombre> <servicio-sv> <url> <codigo-esperado> <codigo-actual>
# Escribe el código tras la re-comprobación en $REPAIR_RESULT_FILE.
# Registra el intento en el log y en $REPAIRS_FILE.
repair_service() {
  name="$1"; service="$2"; url="$3"; expected="$4"; current="$5"
  current=$(sanitize_code "$current")
  now_epoch=$(date +%s)
  marker="$DATA_DIR/repair-$name.marker"
  last=0
  if [ -f "$marker" ]; then last=$(cat "$marker" 2>/dev/null || echo 0); fi
  case "$last" in ''|*[!0-9]*) last=0 ;; esac
  age=$((now_epoch - last))
  if [ "$age" -lt "$REPAIR_WINDOW" ]; then
    log "repair $name omitido: ultimo reinicio hace ${age}s (< 30 min, tope 1/30min)"
    repair_add "$(printf '{"service":"%s","sv_service":"%s","action":"skipped_throttled","at":"%s","result":"omitido por tope 30 min","recheck_code":%s,"recheck_ok":false}' "$name" "$service" "$(date -Iseconds)" "$current")"
    printf '%s' "$current" > "$REPAIR_RESULT_FILE"
    return 0
  fi
  log "repair $name: sv restart $service (codigo actual $current, esperado $expected)"
  if "$SV_BIN" restart "$service" >> "$LOG_FILE" 2>&1; then
    restart_result="sv restart ok"
  else
    # 2026-11-19: sv restart puede dar error aunque el servicio acabe
    # levantando (rclone-webdav tardaba mas que el timeout de sv).
    # Un intento de sv up antes de darlo por fallido.
    log "repair $name: sv restart $service devolvio error, intentando sv up"
    if "$SV_BIN" up "$service" >> "$LOG_FILE" 2>&1; then
      restart_result="sv restart fallo, sv up ok"
    else
      restart_result="sv restart fallo"
      log "repair $name: sv restart $service devolvio error"
    fi
  fi
  printf '%s' "$now_epoch" > "$marker"
  sleep "$REPAIR_WAIT"
  recheck=$(http_code "$url")
  recheck=$(sanitize_code "$recheck")
  recheck_ok=0
  [ "$recheck" = "$expected" ] && recheck_ok=1
  log "repair $name: re-comprobacion a los ${REPAIR_WAIT}s: codigo $recheck (esperado $expected) -> $([ "$recheck_ok" = 1 ] && echo recuperado || echo sigue_fallando)"
  repair_add "$(printf '{"service":"%s","sv_service":"%s","action":"sv restart","at":"%s","result":"%s","recheck_code":%s,"recheck_ok":%s}' "$name" "$service" "$(date -Iseconds)" "$restart_result" "$recheck" "$(json_bool "$recheck_ok")")"
  printf '%s' "$recheck" > "$REPAIR_RESULT_FILE"
}

panel_code=$(http_code "$BASE_URL/")
# 2026-11-17: el panel por loopback puede dar 302 aunque el socket de
# Tailscale este muerto (bug accept4, 15-nov y 17-nov). Probar tambien
# por la IP de Tailscale; si esa falla, el panel esta caido para Enrique.
panel_ts_code=$(http_code "https://100.82.177.72:8766/")
backend_code=$(http_code "http://127.0.0.1:8765/")
webdav_code=$(http_code "https://100.82.177.72:8080/")
# 2026-11-19 (pendiente 1, revision externa): /site/ tambien exige login
# (302 sin sesion). Es el mismo nginx del panel, asi que si nginx falla ya
# lo detecta panel_8766 y --repair lo reinicia; el chequeo de /site/ es un
# canario de la configuracion de auth (un fallo aqui con panel OK no se
# arregla reiniciando: hay que revisar nginx-panel.conf). Sin rama --repair
# propia para /site/ por eso mismo.
site_code=$(http_code "$BASE_URL/site/")

ok_panel=0; ok_backend=0; ok_webdav=0; ok_site=0
[ "$panel_code" = "302" ] && [ "$panel_ts_code" = "302" ] && ok_panel=1
[ "$backend_code" = "302" ] && ok_backend=1
[ "$webdav_code" = "401" ] && ok_webdav=1
[ "$site_code" = "302" ] && ok_site=1

# Modo --repair: solo reinicia el servicio que falle, con tope 1/30 min.
# 2026-11-19: el panel por loopback puede estar sano y fallar solo el curl
# a la propia IP de Tailscale (flap de la VPN), y WebDAV igual. No reiniciar
# nginx ni rclone por un solo fallo: confirmar 10 s despues; solo si el
# fallo persiste se reinicia el servicio.
if [ "$REPAIR" = "1" ]; then
  if [ "$ok_panel" = "0" ] && [ "$panel_code" = "302" ]; then
    panel_ts_code=$(confirm_code "https://100.82.177.72:8766/" "302")
    if [ "$panel_ts_code" = "302" ]; then
      log "panel_8766: fallo por Tailscale no confirmado en re-comprobacion, sin reinicio"
      ok_panel=1
    fi
  fi
  if [ "$ok_panel" = "0" ]; then repair_service "panel_8766" "control-center-https" "$BASE_URL/" "302" "$panel_code"; panel_code=$(cat "$REPAIR_RESULT_FILE"); panel_ts_code=$(http_code "https://100.82.177.72:8766/"); fi
  if [ "$ok_backend" = "0" ]; then repair_service "backend_8765" "control-center" "http://127.0.0.1:8765/" "302" "$backend_code"; backend_code=$(cat "$REPAIR_RESULT_FILE"); fi
  if [ "$ok_webdav" = "0" ]; then
    webdav_code=$(confirm_code "https://100.82.177.72:8080/" "401")
    if [ "$webdav_code" = "401" ]; then
      log "webdav_8080: fallo no confirmado en re-comprobacion, sin reinicio"
      ok_webdav=1
    fi
  fi
  if [ "$ok_webdav" = "0" ]; then repair_service "webdav_8080" "rclone-webdav" "https://100.82.177.72:8080/" "401" "$webdav_code"; webdav_code=$(cat "$REPAIR_RESULT_FILE"); fi
  ok_panel=0; ok_backend=0; ok_webdav=0; ok_site=0
  [ "$panel_code" = "302" ] && [ "$panel_ts_code" = "302" ] && ok_panel=1
  site_code=$(http_code "$BASE_URL/site/")
  [ "$site_code" = "302" ] && ok_site=1
  [ "$backend_code" = "302" ] && ok_backend=1
  [ "$webdav_code" = "401" ] && ok_webdav=1
fi

# Blindaje final antes de emitir el JSON: todo codigo que se inserta sin
# comillas pasa por sanitize_code, incluidos los releidos de
# $REPAIR_RESULT_FILE (un archivo vacio o ausente daria "" y romperia el
# JSON con "http_code": ,).
panel_code=$(sanitize_code "$panel_code")
panel_ts_code=$(sanitize_code "$panel_ts_code")
backend_code=$(sanitize_code "$backend_code")
webdav_code=$(sanitize_code "$webdav_code")
site_code=$(sanitize_code "$site_code")

apps_json=""
first=1
overall=0
[ "$ok_panel" = 0 ] && overall=1
[ "$ok_backend" = 0 ] && overall=1
[ "$ok_webdav" = 0 ] && overall=1
[ "$ok_site" = 0 ] && overall=1

for dir in "$PROJECTS_DIR"/*/; do
  [ -d "$dir" ] || continue
  name=$(basename "$dir")
  has_index=0
  [ -f "$dir/index.html" ] && has_index=1
  code=$(sanitize_code "$(http_code "$BASE_URL/apps/$name/")")
  http_ok=0
  [ "$code" = "302" ] && http_ok=1
  [ "$http_ok" = 0 ] && overall=1
  if [ "$has_index" = 1 ] && [ "$http_ok" = 1 ]; then state="ok";
  elif [ "$has_index" = 1 ]; then state="sin_respuesta_http";
  else state="sin_index"; fi
  entry=$(printf '{"name":"%s","has_index":%s,"http_code":%s,"http_ok":%s,"state":"%s","url":"/apps/%s/"}' \
    "$(json_escape "$name")" "$([ "$has_index" = 1 ] && echo true || echo false)" "$code" \
    "$([ "$http_ok" = 1 ] && echo true || echo false)" "$state" "$(json_escape "$name")")
  if [ "$first" = 1 ]; then apps_json="$entry"; first=0; else apps_json="$apps_json,$entry"; fi
done

mkdir -p "$DATA_DIR"
# Supervision de recursos (objetivo 13): system_check.sh escribe
# control-center-data/system_status.json (disco, memoria, carga,
# temperatura, servicios). Se incrusta tal cual si existe; si falla,
# el chequeo de apps sigue igual y queda registrado en el log.
SYSTEM_JSON="$DATA_DIR/system_status.json"
"$HOME_DIR/servidor/scripts/system_check.sh" >/dev/null 2>&1 || log "system_check.sh devolvio error (se conserva el JSON anterior si existe)"
system_json="null"
if [ -f "$SYSTEM_JSON" ]; then
  candidate=$(cat "$SYSTEM_JSON" 2>/dev/null || echo "")
  # Validar antes de incrustar: un system_status.json truncado o vacio
  # (system_check interrumpido) romperia apps_status.json entero.
  if [ -n "$candidate" ] && printf '%s' "$candidate" | python3 -m json.tool >/dev/null 2>&1; then
    system_json="$candidate"
  else
    log "system_status.json invalido o vacio, se incrusta null"
    system_json="null"
  fi
fi
repairs_json=$(paste -sd, "$REPAIRS_FILE" 2>/dev/null || true)
rm -f "$REPAIRS_FILE" "$REPAIR_RESULT_FILE"
tmp_json="$OUT_JSON.tmp.$$"
{
  printf '{\n  "updated_at": "%s",\n' "$(date -Iseconds)"
  printf '  "panel_8766": {"http_code": %s, "ok": %s},\n' "$panel_code" "$(json_bool "$ok_panel")"
  printf '  "backend_8765": {"http_code": %s, "ok": %s},\n' "$backend_code" "$(json_bool "$ok_backend")"
  printf '  "webdav_8080": {"http_code": %s, "ok": %s},\n' "$webdav_code" "$(json_bool "$ok_webdav")"
  printf '  "site_8766": {"http_code": %s, "ok": %s},\n' "$site_code" "$(json_bool "$ok_site")"
  printf '  "apps": [%s],\n' "$apps_json"
  printf '  "repairs": [%s],\n' "$repairs_json"
  printf '  "system": %s,\n' "$system_json"
  printf '  "overall_ok": %s\n}\n' "$(json_bool "$((1 - overall))")"
} > "$tmp_json"
# Validacion final: apps_status.json nunca debe quedar ilegible, ni con
# un servicio caido. Si algo se colo (p. ej. repairs corruptos), se
# escribe un JSON minimo valido con los codigos ya saneados y se registra.
if python3 -m json.tool "$tmp_json" >/dev/null 2>&1; then
  mv "$tmp_json" "$OUT_JSON"
else
  log "check_apps: JSON generado invalido, se escribe fallback minimo valido"
  {
    printf '{\n  "updated_at": "%s",\n' "$(date -Iseconds)"
    printf '  "panel_8766": {"http_code": %s, "ok": %s},\n' "$panel_code" "$(json_bool "$ok_panel")"
    printf '  "backend_8765": {"http_code": %s, "ok": %s},\n' "$backend_code" "$(json_bool "$ok_backend")"
    printf '  "webdav_8080": {"http_code": %s, "ok": %s},\n' "$webdav_code" "$(json_bool "$ok_webdav")"
    printf '  "apps": [],\n  "repairs": [],\n  "system": null,\n'
    printf '  "overall_ok": %s,\n  "json_fallback": true\n}\n' "$(json_bool "$((1 - overall))")"
  } > "$OUT_JSON"
  rm -f "$tmp_json"
fi

summary="panel=$panel_code backend=$backend_code webdav=$webdav_code site=$site_code apps=[$apps_json] repairs=[$repairs_json]"
log "check_apps overall_ok=$(json_bool "$((1 - overall))") $summary"
if [ "$JSON_OUT" = "1" ]; then cat "$OUT_JSON"; else
  echo "Panel 8766: $panel_code | Backend 8765: $backend_code | WebDAV 8080: $webdav_code | Site: $site_code"
  echo "Apps: $apps_json"
  echo "Estado guardado en $OUT_JSON (overall_ok=$(json_bool "$((1 - overall))"))"
fi
exit "$overall"

"""Parcheo check_apps.sh (2026-11-16): apps protegidas -> 302 sano + /health directo."""
from pathlib import Path

p = Path("check_apps.sh")
s = p.read_text()

# 1. Health directo en loopback junto a los codigos por nginx.
old = '''notas_code=$(http_code "$BASE_URL/apps/notas/")
galeria_code=$(http_code "$BASE_URL/apps/galeria/")
ia_code=$(http_code "$BASE_URL/apps/ia/")'''
new = '''notas_code=$(http_code "$BASE_URL/apps/notas/")
galeria_code=$(http_code "$BASE_URL/apps/galeria/")
ia_code=$(http_code "$BASE_URL/apps/ia/")
# Liveness real del backend (solo loopback, no expuesto): el 302 de nginx
# solo prueba que el panel protege, no que la app responde.
notas_health=$(http_code "http://127.0.0.1:8767/health")
galeria_health=$(http_code "http://127.0.0.1:8768/health")
ia_health=$(http_code "http://127.0.0.1:8769/health")'''
assert s.count(old) == 1, "bloque codigos no encontrado"
s = s.replace(old, new)

# 2. Condiciones de OK: 302 protegido + health 200.
old = '''[ "$notas_code" = "200" ] && ok_notas=1
[ "$galeria_code" = "200" ] && ok_galeria=1
[ "$ia_code" = "200" ] && ok_ia=1'''
new = '''# Sana = protegida por login (302 a /login sin sesion) + backend vivo (200 a /health).
[ "$notas_code" = "302" ] && [ "$notas_health" = "200" ] && ok_notas=1
[ "$galeria_code" = "302" ] && [ "$galeria_health" = "200" ] && ok_galeria=1
[ "$ia_code" = "302" ] && [ "$ia_health" = "200" ] && ok_ia=1'''
assert s.count(old) == 1, "bloque ok inicial no encontrado"
s = s.replace(old, new)

# 3. Reparacion: repara segun el health directo y re-mide ambos codigos.
old = '''  if [ "$ok_notas" = "0" ]; then repair_service "notas" "notas" "$BASE_URL/apps/notas/" "200" "$notas_code"; notas_code=$(cat "$REPAIR_RESULT_FILE"); fi
  if [ "$ok_galeria" = "0" ]; then repair_service "galeria" "galeria" "$BASE_URL/apps/galeria/" "200" "$galeria_code"; galeria_code=$(cat "$REPAIR_RESULT_FILE"); fi
  if [ "$ok_ia" = "0" ]; then repair_service "ia" "ia" "$BASE_URL/apps/ia/" "200" "$ia_code"; ia_code=$(cat "$REPAIR_RESULT_FILE"); fi'''
new = '''  if [ "$ok_notas" = "0" ]; then repair_service "notas" "notas" "http://127.0.0.1:8767/health" "200" "$notas_health"; notas_health=$(cat "$REPAIR_RESULT_FILE"); notas_code=$(http_code "$BASE_URL/apps/notas/"); fi
  if [ "$ok_galeria" = "0" ]; then repair_service "galeria" "galeria" "http://127.0.0.1:8768/health" "200" "$galeria_health"; galeria_health=$(cat "$REPAIR_RESULT_FILE"); galeria_code=$(http_code "$BASE_URL/apps/galeria/"); fi
  if [ "$ok_ia" = "0" ]; then repair_service "ia" "ia" "http://127.0.0.1:8769/health" "200" "$ia_health"; ia_health=$(cat "$REPAIR_RESULT_FILE"); ia_code=$(http_code "$BASE_URL/apps/ia/"); fi'''
assert s.count(old) == 1, "bloque repair no encontrado"
s = s.replace(old, new)

# 4. Re-evaluacion tras reparar: misma condicion 302 + health 200.
old = '''  [ "$notas_code" = "200" ] && ok_notas=1
  [ "$galeria_code" = "200" ] && ok_galeria=1
  [ "$ia_code" = "200" ] && ok_ia=1'''
new = '''  [ "$notas_code" = "302" ] && [ "$notas_health" = "200" ] && ok_notas=1
  [ "$galeria_code" = "302" ] && [ "$galeria_health" = "200" ] && ok_galeria=1
  [ "$ia_code" = "302" ] && [ "$ia_health" = "200" ] && ok_ia=1'''
assert s.count(old) == 1, "bloque re-evaluacion no encontrado"
s = s.replace(old, new)

# 5. Apps estaticas del bucle (hola, ...): 302 protegido es sano.
old = '''  code=$(http_code "$BASE_URL/apps/$name/")
  http_ok=0
  [ "$code" = "200" ] && http_ok=1'''
new = '''  code=$(http_code "$BASE_URL/apps/$name/")
  http_ok=0
  [ "$code" = "302" ] && http_ok=1'''
assert s.count(old) == 1, "bloque estaticas no encontrado"
s = s.replace(old, new)

p.write_text(s)
print("check_apps.sh OK")

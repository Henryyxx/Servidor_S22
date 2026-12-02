"""Parcheo nginx-panel.conf (2026-11-16): 301 sin barra tambien tras el login.

"return" corre en fase rewrite, antes que auth_request (fase access), por
lo que el 301 de /apps/notas (sin barra) saltaba el login. try_files corre
en fase precontent, DESPUES del acceso: sin sesion -> 302 a /login (por
error_page 401), con sesion -> 301 a la URL con barra.
"""
from pathlib import Path

p = Path("nginx-panel.conf")
s = p.read_text()

for name, uri in (("apps", "/apps/"), ("notas", "/apps/notas/"),
                  ("galeria", "/apps/galeria/"), ("ia", "/apps/ia/")):
    if name == "apps":
        old = """        location = /apps {
            auth_request /_auth;
            error_page 401 = @to_login;
            return 301 /apps/;
        }"""
    else:
        old = f"""        location = /apps/{name} {{
            auth_request /_auth;
            error_page 401 = @to_login;
            return 301 /apps/{name}/;
        }}"""
    new = f"""        # El 301 va por try_files (precontent, tras auth): sin sesion
        # 302 a /login; con sesion 301 a {uri}.
        location = /apps{'' if name == 'apps' else '/' + name} {{
            auth_request /_auth;
            error_page 401 = @to_login;
            try_files /__no_existe__ @slash_{name};
        }}"""
    assert s.count(old) == 1, f"bloque {name} no encontrado"
    s = s.replace(old, new)

anchor = """        location @to_login {
            return 302 /login;
        }"""
assert s.count(anchor) == 1
named = anchor + """

        location @slash_apps {
            return 301 /apps/;
        }

        location @slash_notas {
            return 301 /apps/notas/;
        }

        location @slash_galeria {
            return 301 /apps/galeria/;
        }

        location @slash_ia {
            return 301 /apps/ia/;
        }"""
s = s.replace(anchor, named)
p.write_text(s)
print("nginx-panel.conf OK")

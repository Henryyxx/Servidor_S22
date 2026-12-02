> NOTA 2026-11-16 (noche): este documento puede marcar como pendientes la PC, la IA o el reinicio. La referencia actual es README-REVISION.md en ~/servidor/ (y ESTADO-FINAL-2026-11-16.md, actualizado esta noche). No contradice la revisión externa: PC, IA y segundo reinicio ya están verificados.

# Acceso externo seguro — evaluación (objetivo 14)

Fecha: 2026-11-15. **Decisión: no se expone nada ahora. Tailscale sigue
siendo el único mecanismo de acceso.**

## Estado actual

- Todos los servicios del S22 escuchan en `127.0.0.1` o en la IP
  Tailscale `100.82.177.72`: panel 8766, backend 8765, WebDAV 8080,
  apps 8767–8769, SSH 8022.
- Ningún puerto está abierto al router ni a internet (no se abrió ningún
  puerto, no hay port forwarding, no hay túneles públicos).
- El acceso desde fuera de casa pasa solo por la tailnet de Tailscale
  (WireGuard, con la cuenta de Enrique).

## Qué servicios se podrían exponer algún día (y qué exigiría cada uno)

| Servicio | Para exponerlo haría falta | Riesgo |
|---|---|---|
| Panel Control Center (8766) | HTTPS con certificado válido (no autofirmado), autenticación ya existente (login + CSRF), límite de intentos, y exponerlo solo vía un túnel con autenticación (p. ej. Tailscale Funnel/Serve o Cloudflare Tunnel), nunca directo al router | Medio: expone login a internet; un fallo de contraseña lo abre todo |
| WebDAV 8080 | Lo mismo que el panel + usuario/clave fuerte por recurso; el usuario actual es `servidor` | Medio-alto: da acceso a archivos |
| Apps Notas/Galería/IA | Pasar por el panel (no directas) y respetar su autenticación | Bajo si van detrás del panel |
| SSH 8022 | Nunca exponerlo directo: solo llave, sin contraseña, y mejor solo por Tailscale o con fail2ban | Alto: escaneos constantes |
| Ollama 11434 / Open WebUI 3000 (PC) | Solo por Tailscale (así quedan en el Paso 04); exponerlos a internet exigiría autenticación de Open WebUI y no dejar Ollama abierto sin clave | Alto si Ollama queda abierto: cualquiera podría usar la GPU |

## Controles mínimos antes de exponer cualquier cosa

1. HTTPS con certificado válido y HSTS (hoy el panel usa certificado
   autofirmado, válido solo dentro de la tailnet).
2. Autenticación en todos los servicios (el panel la tiene; WebDAV la
   tiene por usuario/clave; Ollama no tiene ninguna: nunca exponerlo solo).
3. Contraseñas/claves fuertes y únicas; rotación de la clave WebDAV si se
   sospecha filtración (`rotate_webdav_password.py` ya existe).
4. Límite de intentos y registro de accesos (el panel ya registra fallos
   de login; habría que vigilarlos).
5. Exponer por túnel autenticado (Tailscale Funnel o Cloudflare Tunnel),
   no con port forwarding del router.
6. Revisar qué queda visible con un escaneo externo antes de darlo por bueno.

## Recomendación

No exponer nada. Para el uso de Enrique (él mismo y su PC, ambos en la
tailnet), Tailscale cubre todo: panel, WebDAV, apps, SSH y, tras el
paquete de la PC, Ollama/Open WebUI. Si algún día necesita enseñar algo a
otra persona, mejor una opción temporal (Tailscale Funnel con
autenticación, o compartir un archivo concreto) que abrir servicios
permanentes.

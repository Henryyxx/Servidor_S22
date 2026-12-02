> NOTA 2026-11-16 (noche): este documento puede marcar como pendientes la PC, la IA o el reinicio. La referencia actual es README-REVISION.md en ~/servidor/ (y ESTADO-FINAL-2026-11-16.md, actualizado esta noche). No contradice la revisión externa: PC, IA y segundo reinicio ya están verificados.

# Paquete único de instalación en la PC nitro5 (Etapa 3, objetivos 8–11)

**Fecha de preparación:** 2026-11-15. **Preparado en el S22, sin ejecutar nada en la PC.**
Ubicación en el S22: `~/servidor/pc-setup/` (copia de entrega también en
el WebDAV: `https://100.82.177.72:8080/pc-setup/` → carpeta `pc-setup`).

## Qué resuelve de una vez

| Paso | Qué hace | Verifica después |
|---|---|---|
| 01 SSH | Instala/activa OpenSSH Server, arranca `sshd`, abre el puerto 22, instala las 2 llaves públicas (S22 y Muse) en `authorized_keys` con permisos correctos | `sshd` en ejecución, puerto 22 escuchando, llaves presentes |
| 02 Archivos | Crea `C:\Users\Enrique\ServidorPC`, verifica el subsistema SFTP | Carpeta creada, `sftp-server.exe` presente |
| 03 Ejecución remota | Deja `info-pc.ps1` en `ServidorPC\scripts` y documenta la invocación remota desde el S22 | El script corre local y su salida es legible |
| 04 Ollama + Open WebUI | Detecta la GPU NVIDIA, instala Ollama, descarga modelos según la VRAM, instala Open WebUI (Docker o pip), abre 11434 y 3000 solo para Tailscale | `ollama list` muestra modelos, `localhost:11434` y `localhost:3000` responden |
| 05 Python + Open WebUI | Instala Python 3.12 (o 3.11) con winget, instala open-webui con pip, abre 3000 solo para Tailscale, arranca Open WebUI en 127.0.0.1:3000 y crea lanzador de inicio | `python --version` responde, `open-webui` esta en PATH, `localhost:3000` responde |
| 06 Reparar SSH y Open WebUI | Diagnostica las llaves SSH, corrige la ACL con SID y reinicia sshd; diagnostica el puerto 3000 y vuelve a arrancar Open WebUI en 0.0.0.0:3000 | `pc-exec.sh check` OK desde el S22, `http://100.83.148.102:3000` responde |

Al final se corre `Verificar-Todo.ps1`, que comprueba todo junto.

## Antes de correrlo (requisitos)

1. **PC encendida y con sesión iniciada** como Enrique (cuenta con permisos
   de administrador). El 2026-11-15 a las 21:15–21:17 la PC no respondía a
   ningún puerto (22, 3389, 80, 443, 5938, 7070) ni desde la VM ni desde
   el S22, aunque Tailscale la lista como miembro (`nitro5`,
   `100.83.148.102`): estaba apagada, en suspensión o con Tailscale
   detenido. Sin PC encendida y Tailscale conectado, nada de esto funciona.
2. **Tailscale conectado en la PC** (icono en la bandeja del sistema;
   debe mostrar la IP `100.83.148.102`).
3. **PowerShell como Administrador**: clic derecho en PowerShell →
   "Ejecutar como administrador".
4. Copiar esta carpeta a la PC (USB, o descargarla del WebDAV del S22:
   abrir `https://100.82.177.72:8080/pc-setup/` en el navegador de la PC
   con usuario `servidor`).
5. **No se necesita ninguna contraseña** para estos scripts. No se pide
   ni se guarda ninguna contraseña. Las únicas claves son públicas
   (`s22_to_nitro5.pub` y la de Muse); la privada del S22 nunca sale del S22.

## Cómo se corre (una sola vez, en orden)

```powershell
cd C:\ruta\donde\copiaste\pc-setup
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
.\Instalar-Todo.ps1
```

`Instalar-Todo.ps1` corre los pasos 01→06 en orden, escribe el registro en
`$env:TEMP\pc-setup-AAAA-MM-DD-HHmm.log` y **se detiene si un paso falla**:
hay que leer el error, corregirlo y volver a correr `Instalar-Todo.ps1`
(repite los pasos ya hechos sin romper nada; son idempotentes).
Al final corre `Verificar-Todo.ps1` automáticamente.

También se puede correr cada paso por separado, en orden:
`.\Paso-01-SSH.ps1`, `.\Paso-02-Archivos.ps1`, `.\Paso-03-Ejecucion-Remota.ps1`,
`.\Paso-04-Ollama-WebUI.ps1`, `.\Paso-05-OpenWebUI-Python.ps1`, `.\Paso-06-Reparar-SSH-y-OpenWebUI.ps1`, `.\Verificar-Todo.ps1`.

## Qué se verifica después de cada paso

- **Paso 01:** en la PC, `Get-Service sshd` = Running, `StartType` =
  Automatic; `Test-NetConnection -ComputerName localhost -Port 22` =
  `TcpTestSucceeded: True`; el archivo
  `C:\Users\Enrique\.ssh\authorized_keys` contiene las 2 llaves. Desde el
  S22: `~/servidor/scripts/pc-exec.sh check` debe decir
  `OK: login SSH a nitro5 funciona.`
- **Paso 02:** existe `C:\Users\Enrique\ServidorPC` con `LEEME.txt`. Desde
  el S22: `~/servidor/scripts/pc-files.sh check` y
  `pc-files.sh ls ServidorPC` deben listar la carpeta.
- **Paso 03:** `C:\Users\Enrique\ServidorPC\scripts\info-pc.ps1` corre y
  muestra equipo, Windows, GPU y disco. Desde el S22:
  `pc-exec.sh info` muestra lo mismo.
- **Paso 04:** `ollama list` muestra al menos un modelo;
  `http://localhost:11434/api/tags` responde; Open WebUI abre en
  `http://localhost:3000` y por Tailscale en `http://100.83.148.102:3000`.

## Si algo falla

- **"No se puede conectar con Tailscale"**: abrir Tailscale en la PC,
  iniciar sesión con la misma cuenta que en el S22 y comprobar que la IP
  es `100.83.148.102` (`tailscale ip` en PowerShell o `ipconfig`).
- **Paso 01, `Add-WindowsCapability` falla**: comprobar internet y
  Windows Update; reintentar. En Windows 11 Home, OpenSSH Server es una
  característica opcional, no necesita Pro.
- **Escritorio Remoto (RDP) no aplica**: Windows 11 Home no puede ser
  servidor RDP (puerto 3389 cerrado por diseño). Por eso este paquete usa
  SSH; para escritorio gráfico remoto la vía es RustDesk o AnyDesk
  (ver `DIAGNOSTICO-PC.md`), no RDP.
- **Ollama sin GPU NVIDIA**: el paso 04 instala igual en CPU con el
  modelo pequeño `llama3.2:3b` y avisa que será más lento.
**2026-11-16 02:38 - Paso 05 (v4):** el Paso 04 dejo Open WebUI como
  "pendiente manual" porque no habia Docker ni Python/pip en la PC.
  Enrique eligio la opcion Python. El Paso 05 instala Python 3.12 con
  winget, `pip install open-webui`, abre el 3000 solo para Tailscale y
  arranca Open WebUI en 127.0.0.1:3000, con lanzador de inicio en
  `ServidorPC\scripts\Iniciar-OpenWebUI.bat` (acceso directo en Inicio
  de Windows). Al abrir Open WebUI la primera vez se crea una cuenta
  local (admin) con correo y contrasena; esa cuenta solo vive en la PC.
- **Open WebUI sin Docker ni Python**: el paso 04 lo marca como
  "pendiente manual" con las instrucciones; el Paso 05 lo resuelve con
  Python. El resto (SSH, archivos, Ollama) queda funcionando.

## Seguridad

- Nada se expone a internet: los puertos 22, 11434 y 3000 solo se abren
  en el cortafuegos de Windows para la red Tailscale (`100.64.0.0/10`).
- SSH solo con llave (las contraseñas no se tocan ni se desactivan, para
  no bloquear el acceso local).
- No se instala RustDesk ni AnyDesk en este paquete: solo se documentan
  como opción de escritorio remoto (ver `DIAGNOSTICO-PC.md`); instalarlos
  es decisión de Enrique cuando lo necesite.

## Archivos del paquete

- `README-PC-SETUP.md` — este archivo.
- `DIAGNOSTICO-PC.md` — diagnóstico del 2026-11-15 (puertos, SSH verbose,
  vías evaluadas: SSH / RustDesk / AnyDesk / RDP).
- `Instalar-Todo.ps1` — corredor único de los 4 pasos + verificación.
- `Paso-01-SSH.ps1`, `Paso-02-Archivos.ps1`, `Paso-03-Ejecucion-Remota.ps1`,
  `Paso-04-Ollama-WebUI.ps1` — pasos en orden.
- `Verificar-Todo.ps1` — verificación final de todo.
- `info-pc.ps1` — script de ejemplo que el S22 puede invocar remoto.
- `s22_to_nitro5.pub` — clave pública del S22 (la privada queda en el S22).

**2026-11-16 03:06 - Paso 06 (v6):** Verificar-Todo salio TODO OK en local
a las 03:00, pero desde el S22 el SSH seguia denegado (Permission denied)
y Open WebUI no respondia por Tailscale (solo en localhost:3000).
Causas probables: la ACL de administrators_authorized_keys quedo mal
porque icacls con el nombre BUILTIN\Administrators no se resuelve en
Windows en espanol, y Open WebUI estaba atado solo a 127.0.0.1.
El Paso 06 corrige la ACL con SID (SYSTEM S-1-5-18, Administrators
S-1-5-32-544), reinstala las 2 llaves si falta alguna, reinicia sshd,
y vuelve a arrancar Open WebUI en 0.0.0.0:3000 actualizando el lanzador
de inicio. Despues, desde el S22: pc-exec.sh check y pc-files.sh check.

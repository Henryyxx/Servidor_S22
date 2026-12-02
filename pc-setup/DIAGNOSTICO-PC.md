# Diagnóstico de acceso remoto a nitro5 (objetivo 8, Etapa 3)
Fecha: 2026-11-15, 21:15–21:17 CST. Hecho desde la VM y desde el S22.

## Datos conocidos

- Equipo: nitro5, Windows 11 Home, Tailscale `100.83.148.102`.
- OpenSSH Server instalado, servicio `sshd` en RUNNING (verificado el
  2026-11-15 17:57 por Enrique). El login de Muse con llave estaba
  denegado en ese momento (sin detalle del error exacto).
- Llave pública de Muse para nitro5 (ya conocida, sin secreto):
  `ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPQ9i31z8UtSv5Jzfr0r1vv80DFabRx2WhWQQRoWWl8D muse@nitro5-temp`
- Llave pública generada en el S22 para este proyecto (2026-11-15):
  `ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEk69CMJ28fSnQYBrmbeyClOm4az6iHR61rcUnNFB+lb s22-to-nitro5`
  (huella SHA256:q9P3rEyt4ATc+wX6lUvrywXvFq7dDFRlENQC0nXtSjc).
  La privada `~/.ssh/s22_to_nitro5` queda solo en el S22.

## Pruebas del 2026-11-15 21:15–21:17

Desde la VM (proxy Tailscale) y desde el S22 (TCP directo en la tailnet),
puertos probados en `100.83.148.102`: 22, 3389, 80, 443, 8080, 5900, 5938,
7070, 21115–21119. **Resultado: ninguno responde (000 / cerrado).**

SSH verbose desde la VM (usuario Enrique, llave muse_nitro5):
`proxy closed` y `kex_exchange_identification: Connection closed by remote
host` — la conexión TCP al puerto 22 no se establece siquiera, así que no
llega a negociar llaves. No es un error de llave: es que no hay nadie
escuchando o no hay ruta.

Tailscale sí lista la máquina (`tailscale status` en la VM muestra
`nitro5 100.83.148.102`), pero eso solo dice que está registrada en la
tailnet, no que esté encendida ni conectada ahora mismo.

## Conclusión

La PC estaba **apagada, en suspensión o con Tailscale detenido** a esa
hora. El "login denegado" de las 17:57 es un problema distinto y anterior
(servicio corriendo pero llave rechazada) que el Paso 01 corrige de raíz:
reinstala/verifica OpenSSH Server, deja `sshd` en automático, instala las
2 llaves públicas en los dos lugares que usa Windows y arregla los
permisos ACL, que es la causa más común del rechazo en Windows.

Causas típicas del rechazo de llave en Windows OpenSSH (todas las cubre
el Paso 01):

1. La llave está solo en `%USERPROFILE%\.ssh\authorized_keys` pero la
   cuenta es administradora: Windows exige
   `C:\ProgramData\ssh\administrators_authorized_keys` para admins.
2. Permisos ACL incorrectos: `administrators_authorized_keys` solo puede
   tener SYSTEM y Administrators; el archivo de usuario solo el usuario y
   SYSTEM. Si otro usuario/grupo tiene acceso, `sshd` ignora el archivo.
3. `sshd_config` con `PubkeyAuthentication no` o el servicio sin
   reiniciar tras el cambio.
4. Cortafuegos bloqueando el 22 (la instalación de la característica
   suele crear la regla, pero no siempre queda habilitada).

## Vías evaluadas para control remoto (Windows 11 Home)

| Vía | Sirve para | Estado |
|---|---|---|
| **SSH (OpenSSH Server)** | Consola, SFTP/archivos, ejecutar programas y procesos, túneles | **Elegida como vía principal.** Ya instalado; falta corregir llaves (Paso 01). |
| **RustDesk** | Escritorio gráfico remoto (alternativa a RDP) | Recomendada si se quiere ver el escritorio. No instalada: se instala en la PC cuando Enrique lo decida (descargar de rustdesk.com, poner contraseña de acceso o llave). Puede usarse con el servidor público de RustDesk o con el S22 como servidor propio (no incluido en este paquete). |
| **AnyDesk** | Escritorio gráfico remoto | Alternativa a RustDesk; requiere cuenta/descarga en la PC. No instalada. |
| **RDP (Escritorio Remoto, 3389)** | Escritorio gráfico nativo | **No viable**: Windows 11 Home no puede ser servidor RDP (la edición no lo incluye). El puerto 3389 no responde por diseño. No se intenta habilitar con parches. |
| **VNC (p. ej. TightVNC)** | Escritorio gráfico remoto | Viable pero con peor cifrado que RustDesk/AnyDesk; queda como segunda opción detrás de RustDesk. |

## Qué queda preparado en el S22

- `~/servidor/scripts/pc-exec.sh` — `check | exec | ps | info | uptime`
  contra nitro5 por SSH (llave del S22).
- `~/servidor/scripts/pc-files.sh` — `check | ls | get | put | tree`
  por SFTP/rclone (remoto `nitro5` en `~/.config/rclone/rclone.conf`).
- `~/servidor/pc-setup/` — paquete único para la PC (este diagnóstico,
  README y pasos 01–04 + verificación).

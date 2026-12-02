#Requires -RunAsAdministrator
<#
  Paso 06 - Reparar SSH y Open WebUI en nitro5.
  - Diagnostica SSH: muestra las llaves en administrators_authorized_keys
    y en .ssh\authorized_keys, las compara con las 2 llaves esperadas
    (S22 y Muse), anade la que falte, corrige los permisos ACL con SID
    (no con nombres, que fallan en Windows en espanol) y reinicia sshd.
  - Diagnostica Open WebUI: muestra en que IP escucha el puerto 3000.
    Si solo escucha 127.0.0.1, lo detiene y lo vuelve a arrancar en
    0.0.0.0:3000, actualiza el lanzador de inicio y comprueba que
    responde en localhost:3000 y en la IP de Tailscale.
  - No pide ni guarda contrasenas. Idempotente: se puede repetir.
#>
$ErrorActionPreference = "Stop"
$Log = "$env:TEMP\pc-setup-paso06.log"
function Say($msg) { $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $msg"; Write-Host $line; Add-Content -Path $Log -Value $line }
function Fail($msg) { Say "ERROR: $msg"; exit 1 }

$S22Pub = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEk69CMJ28fSnQYBrmbeyClOm4az6iHR61rcUnNFB+lb s22-to-nitro5"
$MusePub = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPQ9i31z8UtSv5Jzfr0r1vv80DFabRx2WhWQQRoWWl8D muse@nitro5-temp"
$Keys = @($S22Pub, $MusePub)
$User = $env:USERNAME
$tsIp = "100.83.148.102"

Say "Paso 06 - Reparar SSH y Open WebUI. Usuario actual: $User"

# ---------- Parte 1: SSH ----------
Say "--- SSH: diagnostico ---"
Say "Equipo: $env:COMPUTERNAME | Usuario: $User | Dominio: $env:USERDOMAIN"
try { $ts = (tailscale ip -4 2>$null); if ($ts) { $tsIp = $ts.Trim(); Say "IP Tailscale: $tsIp" } } catch { Say "AVISO: tailscale ip no responde; se usa $tsIp" }

$sshdConfig = "C:\ProgramData\ssh\sshd_config"
if (Test-Path $sshdConfig) {
    Say "sshd_config (lineas relevantes):"
    Get-Content $sshdConfig -ErrorAction SilentlyContinue | Where-Object { $_ -match "PubkeyAuthentication|AuthorizedKeysFile|PasswordAuthentication|Match|Subsystem" } | ForEach-Object { Say "  $_" }
} else { Say "AVISO: no existe $sshdConfig; se usa la configuracion por defecto." }

function Show-Keys($file, $label) {
    Say "Llaves en $label ($file):"
    if (-not (Test-Path $file)) { Say "  NO EXISTE el archivo."; return @() }
    $lines = @(Get-Content $file -ErrorAction SilentlyContinue | Where-Object { $_.Trim() -ne "" })
    Say "  Lineas: $($lines.Count)"
    $i = 0
    foreach ($l in $lines) {
        $i++
        $parts = $l -split "\s+"
        $kind = $parts[0]
        $body = if ($parts.Count -gt 1) { $parts[1] } else { "" }
        $comment = if ($parts.Count -gt 2) { $parts[2] } else { "(sin comentario)" }
        $head = if ($body.Length -ge 20) { $body.Substring(0, 20) } else { $body }
        $tail = if ($body.Length -ge 8) { $body.Substring($body.Length - 8) } else { "" }
        Say "  [$i] $kind $head...$tail comentario=$comment largo=$($l.Length)"
    }
    try { $acl = icacls $file 2>&1 | Out-String; Say "  ACL de $file :"; $acl -split "`r`n" | ForEach-Object { if ($_.Trim() -ne "") { Say "    $_" } } } catch { Say "  AVISO: no se pudo leer la ACL de $file" }
    return $lines
}

$adminKeysFile = "C:\ProgramData\ssh\administrators_authorized_keys"
$userKeysFile = "$env:USERPROFILE\.ssh\authorized_keys"
$adminLines = Show-Keys $adminKeysFile "administrators_authorized_keys"
$userLines = Show-Keys $userKeysFile "authorized_keys del usuario"

Say "Comparacion con las llaves esperadas:"
Say "  S22 esperada: ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEk69CMJ28fSnQYBrmbeyClOm4az6iHR61rcUnNFB+lb s22-to-nitro5"
Say "  Muse esperada: ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPQ9i31z8UtSv5Jzfr0r1vv80DFabRx2WhWQQRoWWl8D muse@nitro5-temp"
foreach ($k in $Keys) {
    $inAdmin = ($adminLines -join "`n") -match [regex]::Escape(($k -split "\s+")[1].Substring(0, 20))
    $inUser = ($userLines -join "`n") -match [regex]::Escape(($k -split "\s+")[1].Substring(0, 20))
    Say "  Llave $($k -split '\s+' | Select-Object -Last 1): en admin=$inAdmin en usuario=$inUser"
}
if (($adminLines.Count -gt 2) -or ($userLines.Count -gt 2)) { Say "AVISO: hay mas de 2 lineas en algun archivo de llaves; revisa arriba si hay una llave vieja que sobra. No se borra nada automatico." }

# Reparar llaves: anadir las que falten en ambos archivos
foreach ($file in @($adminKeysFile, $userKeysFile)) {
    $dir = Split-Path $file -Parent
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    $existing = @()
    if (Test-Path $file) { $existing = @(Get-Content $file -ErrorAction SilentlyContinue) }
    $all = @($existing) + $Keys | Select-Object -Unique | Where-Object { $_.Trim() -ne "" }
    Set-Content -Path $file -Value $all -Encoding ascii
    Say "Llaves aseguradas en $file ($($all.Count) lineas)."
}

# Reparar ACL con SID (no con nombres: en Windows en espanol
# BUILTIN\Administrators no se resuelve y daba el error
# "No se efectuo ninguna asignacion entre los nombres de cuenta
# y los identificadores de seguridad", y la ACL quedaba mal,
# por eso sshd rechazaba las llaves aunque estuvieran en el archivo).
# SID: S-1-5-18 = SYSTEM, S-1-5-32-544 = Administrators.
Say "Corrigiendo ACL con SID (SYSTEM S-1-5-18, Administrators S-1-5-32-544)..."
$userSid = $null
try { $userSid = ([System.Security.Principal.WindowsIdentity]::GetCurrent()).User.Value; Say "SID del usuario actual: $userSid" } catch { Say "AVISO: no se pudo obtener el SID del usuario." }
$aclOut1 = icacls $adminKeysFile /inheritance:r /grant:r "*S-1-5-18:(F)" /grant:r "*S-1-5-32-544:(F)" 2>&1 | Out-String
Say "icacls admin: $($aclOut1.Trim() -replace "`r`n", " | ")"
$aclOut2 = $null
if ($userSid) {
    $aclOut2 = icacls $userKeysFile /inheritance:r /grant:r "*S-1-5-18:(F)" /grant:r "*$($userSid):(F)" 2>&1 | Out-String
} else {
    $aclOut2 = icacls $userKeysFile /inheritance:r /grant:r "*S-1-5-18:(F)" 2>&1 | Out-String
}
Say "icacls usuario: $($aclOut2.Trim() -replace "`r`n", " | ")"
# Carpeta .ssh del usuario: mismo criterio
$sshDir = "$env:USERPROFILE\.ssh"
if ($userSid) { icacls $sshDir /inheritance:r /grant:r "*S-1-5-18:(F)" /grant:r "*$($userSid):(F)" 2>&1 | Out-Null }
Say "ACL corregidas. Verificacion:"
Show-Keys $adminKeysFile "administrators_authorized_keys (tras reparar)" | Out-Null
Show-Keys $userKeysFile "authorized_keys del usuario (tras reparar)" | Out-Null

# sshd_config: PubkeyAuthentication yes
if (Test-Path $sshdConfig) {
    $cfg = Get-Content $sshdConfig
    $hasPubkey = $false
    $cfg = $cfg | ForEach-Object {
        if ($_ -match "^\s*#?\s*PubkeyAuthentication\s+") { $hasPubkey = $true; "PubkeyAuthentication yes" } else { $_ }
    }
    if (-not $hasPubkey) { $cfg += "PubkeyAuthentication yes" }
    Set-Content -Path $sshdConfig -Value $cfg -Encoding ascii
    Say "sshd_config: PubkeyAuthentication yes."
}

# Reiniciar sshd y verificar puerto 22
Restart-Service -Name sshd
Start-Sleep -Seconds 3
$svc = Get-Service -Name sshd
if ($svc.Status -ne "Running") { Fail "sshd no quedo en ejecucion tras reiniciar." }
$tcp = Test-NetConnection -ComputerName localhost -Port 22 -WarningAction SilentlyContinue
if (-not $tcp.TcpTestSucceeded) { Fail "El puerto 22 no responde en localhost tras reiniciar sshd." }
Say "OK SSH: sshd Running, puerto 22 responde."
Say "Ultimos errores de sshd en el Visor de eventos (si hay):"
try {
    Get-WinEvent -LogName Application -MaxEvents 200 -ErrorAction SilentlyContinue | Where-Object { $_.ProviderName -match "sshd" -and $_.LevelDisplayName -match "Error|Advertencia" } | Select-Object -First 5 | ForEach-Object { Say "  $($_.TimeCreated) $($_.LevelDisplayName) $($_.Message -replace "`r`n", " " | ForEach-Object { $_.Substring(0, [Math]::Min(200, $_.Length)) })" }
} catch { Say "  (no se pudo leer el Visor de eventos)" }
Say "Para probar desde el S22: pc-exec.sh check ; pc-files.sh check"

# ---------- Parte 2: Open WebUI ----------
Say "--- Open WebUI: diagnostico ---"
$tcp3000 = Get-NetTCPConnection -LocalPort 3000 -ErrorAction SilentlyContinue
if ($tcp3000) {
    foreach ($c in $tcp3000) { Say "Puerto 3000: LocalAddress=$($c.LocalAddress) LocalPort=$($c.LocalPort) State=$($c.State) OwningProcess=$($c.OwningProcess)" }
} else { Say "Puerto 3000: nada escuchando segun Get-NetTCPConnection." }
try { $ns = netstat -ano | Select-String ":3000"; if ($ns) { $ns | ForEach-Object { Say "  netstat: $($_.Line.Trim())" } } else { Say "netstat: nada en :3000." } } catch { Say "netstat no disponible." }
$webuiProcs = Get-Process -Name "open-webui" -ErrorAction SilentlyContinue
if ($webuiProcs) { foreach ($p in $webuiProcs) { Say "Proceso open-webui: Id=$($p.Id) Inicio=$($p.StartTime)" } } else { Say "No hay proceso open-webui en marcha." }

# Detectar ruta de open-webui
$OpenWebUIExe = $null
$cmd = Get-Command open-webui -ErrorAction SilentlyContinue
if ($cmd) { $OpenWebUIExe = $cmd.Source }
if (-not $OpenWebUIExe) {
    foreach ($d in @("$env:LOCALAPPDATA\Programs\Python\Python312\Scripts", "$env:LOCALAPPDATA\Programs\Python\Python311\Scripts", "$env:APPDATA\Python\Python312\Scripts")) {
        $p = Join-Path $d "open-webui.exe"; if (Test-Path $p) { $OpenWebUIExe = $p; break }
    }
}
if (-not $OpenWebUIExe) { Fail "open-webui.exe no aparece. Repite el Paso 05." }
Say "Open WebUI: $OpenWebUIExe"

# Si escucha solo en 127.0.0.1, o no escucha, reiniciar en 0.0.0.0
$onlyLocal = $false
if ($tcp3000) {
    $addrs = @($tcp3000 | Select-Object -ExpandProperty LocalAddress -Unique)
    if (($addrs.Count -eq 1) -and ($addrs[0] -eq "127.0.0.1")) { $onlyLocal = $true }
    Say "Direcciones en 3000: $($addrs -join ', ')"
}
if ($onlyLocal -or (-not $tcp3000)) {
    if ($onlyLocal) { Say "Open WebUI solo escucha en 127.0.0.1; por eso no llega por Tailscale. Se reinicia en 0.0.0.0." }
    if (-not $tcp3000) { Say "Open WebUI no estaba escuchando; se arranca en 0.0.0.0." }
    if ($webuiProcs) { foreach ($p in $webuiProcs) { try { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue; Say "Proceso open-webui $($p.Id) detenido." } catch { } } ; Start-Sleep -Seconds 3 }
    $env:OLLAMA_BASE_URL = "http://127.0.0.1:11434"
    [System.Environment]::SetEnvironmentVariable("OLLAMA_BASE_URL", "http://127.0.0.1:11434", "Machine")
    Start-Process -FilePath $OpenWebUIExe -ArgumentList "serve","--port","3000","--host","0.0.0.0" -WindowStyle Hidden -RedirectStandardOutput "$env:TEMP\open-webui.log" -RedirectStandardError "$env:TEMP\open-webui-error.log"
    Say "Open WebUI arrancado en 0.0.0.0:3000; log en $env:TEMP\open-webui.log"
} else {
    Say "Open WebUI ya escucha fuera de 127.0.0.1; no se reinicia."
}

# Actualizar lanzador de inicio para usar 0.0.0.0
$scriptsFolder = "$env:USERPROFILE\ServidorPC\scripts"
if (-not (Test-Path $scriptsFolder)) { New-Item -ItemType Directory -Path $scriptsFolder -Force | Out-Null }
$launcherPs1 = Join-Path $scriptsFolder "Iniciar-OpenWebUI.ps1"
$launcherBat = Join-Path $scriptsFolder "Iniciar-OpenWebUI.bat"
$launcherPs1Content = @"
`$env:OLLAMA_BASE_URL = "http://127.0.0.1:11434"
Start-Process -FilePath "$OpenWebUIExe" -ArgumentList "serve","--port","3000","--host","0.0.0.0" -WindowStyle Hidden -RedirectStandardOutput "$env:TEMP\open-webui.log" -RedirectStandardError "$env:TEMP\open-webui-error.log"
"@
Set-Content -Path $launcherPs1 -Value $launcherPs1Content -Encoding UTF8
$launcherBatContent = "@echo off`r`npowershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$launcherPs1`"`r`n"
Set-Content -Path $launcherBat -Value $launcherBatContent -Encoding ASCII
Say "Lanzador actualizado a 0.0.0.0: $launcherPs1 y $launcherBat"
try {
    $startup = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup"
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut("$startup\OpenWebUI.lnk")
    $shortcut.TargetPath = $launcherBat
    $shortcut.WorkingDirectory = $scriptsFolder
    $shortcut.Description = "Open WebUI (Ollama local)"
    $shortcut.Save()
    Say "Acceso de inicio actualizado: $startup\OpenWebUI.lnk"
} catch { Say "AVISO: no se pudo actualizar el acceso de inicio: $($_.Exception.Message)" }

# Cortafuegos 3000 solo Tailscale
$rule = Get-NetFirewallRule -Name "OpenWebUI-Tailscale" -ErrorAction SilentlyContinue
if ($rule) {
    Set-NetFirewallRule -Name "OpenWebUI-Tailscale" -Direction Inbound -Protocol TCP -Action Allow -LocalPort 3000 -RemoteAddress "100.64.0.0/10" -Enabled True -ErrorAction SilentlyContinue | Out-Null
    Say "Cortafuegos: regla OpenWebUI-Tailscale actualizada, puerto 3000 solo Tailscale."
} else {
    New-NetFirewallRule -Name "OpenWebUI-Tailscale" -DisplayName "Open WebUI (Tailscale)" -Enabled True -Direction Inbound -Protocol TCP -Action Allow -LocalPort 3000 -RemoteAddress "100.64.0.0/10" | Out-Null
    Say "Cortafuegos: regla OpenWebUI-Tailscale creada, puerto 3000 solo Tailscale."
}

# Comprobar que responde en localhost y en Tailscale (hasta 3 minutos)
$webuiOkLocal = $false
$webuiOkTs = $false
for ($i = 1; $i -le 18; $i++) {
    Start-Sleep -Seconds 10
    if (-not $webuiOkLocal) {
        try { $r = Invoke-WebRequest -Uri "http://localhost:3000/" -UseBasicParsing -TimeoutSec 10; if ($r.StatusCode -eq 200) { $webuiOkLocal = $true; Say "Open WebUI responde en localhost:3000 (HTTP 200)." } } catch { }
    }
    if (-not $webuiOkTs) {
        try { $r2 = Invoke-WebRequest -Uri "http://${tsIp}:3000/" -UseBasicParsing -TimeoutSec 10; if ($r2.StatusCode -eq 200) { $webuiOkTs = $true; Say "Open WebUI responde por Tailscale en http://${tsIp}:3000/ (HTTP 200)." } } catch { }
    }
    if ($webuiOkLocal -and $webuiOkTs) { break }
    Say "Esperando a Open WebUI... intento $i de 18. Local=$webuiOkLocal Tailscale=$webuiOkTs"
}
$tcp3000b = Get-NetTCPConnection -LocalPort 3000 -ErrorAction SilentlyContinue
if ($tcp3000b) { foreach ($c in $tcp3000b) { Say "Puerto 3000 tras reparar: LocalAddress=$($c.LocalAddress) State=$($c.State)" } }
if ($webuiOkLocal -and $webuiOkTs) {
    Say "OK Paso 06: SSH reparado y Open WebUI responde en localhost y por Tailscale."
} elseif ($webuiOkLocal) {
    Say "PARCIAL: Open WebUI responde en localhost:3000 pero NO por Tailscale http://${tsIp}:3000/."
    Say "  Revisa el cortafuegos de Windows y que Tailscale este conectado en la PC."
    exit 1
} else {
    Say "FALTA: Open WebUI no responde aun en localhost:3000 tras 3 minutos."
    Say "  Revisa $env:TEMP\open-webui.log y $env:TEMP\open-webui-error.log y vuelve a arrancarlo con: $launcherBat"
    exit 1
}
Say "Acceso: en la PC http://localhost:3000 ; por Tailscale http://${tsIp}:3000 ; Ollama http://${tsIp}:11434"
Say "Desde el S22, probar: pc-exec.sh check ; pc-files.sh check"
exit 0

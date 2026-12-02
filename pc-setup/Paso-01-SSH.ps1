#Requires -RunAsAdministrator
<#
  Paso 01 - SSH en nitro5 (objetivo 8).
  - Verifica/instala OpenSSH Server (caracteristica opcional de Windows).
  - Deja sshd en Automatico y en ejecucion; verifica la regla de cortafuegos del puerto 22.
  - Instala las 2 llaves publicas (S22 y Muse) en authorized_keys:
    * C:\ProgramData\ssh\administrators_authorized_keys (cuentas administradoras)
    * C:\Users\<usuario>\.ssh\authorized_keys (cuenta normal)
    con los permisos ACL exactos que exige Win32-OpenSSH.
  - Asegura PubkeyAuthentication yes en sshd_config y reinicia sshd.
  - NO toca PasswordAuthentication (no se bloquea el acceso local).
  - NO pide ni guarda contrasenas. Idempotente: se puede repetir.
#>
$ErrorActionPreference = "Stop"

$S22Pub = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEk69CMJ28fSnQYBrmbeyClOm4az6iHR61rcUnNFB+lb s22-to-nitro5"
$MusePub = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPQ9i31z8UtSv5Jzfr0r1vv80DFabRx2WhWQQRoWWl8D muse@nitro5-temp"
$Keys = @($S22Pub, $MusePub)
$User = $env:USERNAME
$Log = "$env:TEMP\pc-setup-paso01.log"

function Say($msg) { $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $msg"; Write-Host $line; Add-Content -Path $Log -Value $line }
function Fail($msg) { Say "ERROR: $msg"; exit 1 }

Say "Paso 01 - SSH. Usuario actual: $User"

# 1. OpenSSH Server instalado
$cap = Get-WindowsCapability -Online -Name "OpenSSH.Server~~~~0.0.1.0" -ErrorAction SilentlyContinue
if (-not $cap -or $cap.State -ne "Installed") {
    Say "OpenSSH Server no instalado; instalando (requiere internet)..."
    Add-WindowsCapability -Online -Name "OpenSSH.Server~~~~0.0.1.0" | Out-Null
    $cap = Get-WindowsCapability -Online -Name "OpenSSH.Server~~~~0.0.1.0"
    if ($cap.State -ne "Installed") { Fail "No se pudo instalar OpenSSH Server (estado: $($cap.State)). Revisa internet y Windows Update." }
}
Say "OpenSSH Server instalado."

# 2. Servicio sshd automatico y en ejecucion
Set-Service -Name sshd -StartupType Automatic
Start-Service -Name sshd -ErrorAction SilentlyContinue
$svc = Get-Service -Name sshd
if ($svc.Status -ne "Running") { Fail "sshd no arranca (estado: $($svc.Status)). Revisa el Visor de eventos, Registros de Windows, Aplicacion, origen sshd." }
Say "sshd en ejecucion (Automatic)."

# 3. Cortafuegos: regla del puerto 22
# Nota: la regla que crea Windows al instalar OpenSSH tiene Name
# "OpenSSH-Server-In-TCP" pero DisplayName distinto, por eso se
# busca por Name primero; buscar solo por DisplayName no la veia
# y New-NetFirewallRule fallaba con Error 183 (ya existe).
$rule = Get-NetFirewallRule -Name "OpenSSH-Server-In-TCP" -ErrorAction SilentlyContinue
if (-not $rule) { $rule = Get-NetFirewallRule -DisplayName "OpenSSH-Server-In-TCP" -ErrorAction SilentlyContinue }
if (-not $rule) {
    New-NetFirewallRule -Name "OpenSSH-Server-In-TCP" -DisplayName "OpenSSH-Server-In-TCP" -Enabled True -Direction Inbound -Protocol TCP -Action Allow -LocalPort 22 | Out-Null
    Say "Regla de cortafuegos 22 creada."
} else {
    $ruleName = @($rule)[0].Name
    Enable-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue | Out-Null
    Say "Regla de cortafuegos 22 ya existe ($ruleName); habilitada."
}

# 4. Llaves en administrators_authorized_keys (obligatorio si la cuenta es admin)
$adminKeysFile = "C:\ProgramData\ssh\administrators_authorized_keys"
if (-not (Test-Path "C:\ProgramData\ssh")) { New-Item -ItemType Directory -Path "C:\ProgramData\ssh" -Force | Out-Null }
$existing = @()
if (Test-Path $adminKeysFile) { $existing = Get-Content $adminKeysFile -ErrorAction SilentlyContinue }
$all = @($existing) + $Keys | Select-Object -Unique | Where-Object { $_.Trim() -ne "" }
Set-Content -Path $adminKeysFile -Value $all -Encoding ascii
icacls $adminKeysFile /inheritance:r /grant "NT AUTHORITY\SYSTEM:(F)" /grant "BUILTIN\Administrators:(F)" | Out-Null
$nAdmin = $all.Count
Say "Llaves instaladas en administrators_authorized_keys ($nAdmin lineas)."

# 5. Llaves en %USERPROFILE%\.ssh\authorized_keys
$sshDir = "$env:USERPROFILE\.ssh"
if (-not (Test-Path $sshDir)) { New-Item -ItemType Directory -Path $sshDir -Force | Out-Null }
$userKeysFile = Join-Path $sshDir "authorized_keys"
$existingU = @()
if (Test-Path $userKeysFile) { $existingU = Get-Content $userKeysFile -ErrorAction SilentlyContinue }
$allU = @($existingU) + $Keys | Select-Object -Unique | Where-Object { $_.Trim() -ne "" }
Set-Content -Path $userKeysFile -Value $allU -Encoding ascii
$userGrant = $env:USERDOMAIN + "\" + $User + ":(F)"
icacls $userKeysFile /inheritance:r /grant "NT AUTHORITY\SYSTEM:(F)" /grant $userGrant | Out-Null
$nUser = $allU.Count
Say "Llaves instaladas en $userKeysFile ($nUser lineas)."

# 6. sshd_config: PubkeyAuthentication yes (sin tocar PasswordAuthentication)
$sshdConfig = "C:\ProgramData\ssh\sshd_config"
if (Test-Path $sshdConfig) {
    $cfg = Get-Content $sshdConfig
    $hasPubkey = $false
    $cfg = $cfg | ForEach-Object {
        if ($_ -match "^\s*#?\s*PubkeyAuthentication\s+") { $hasPubkey = $true; "PubkeyAuthentication yes" } else { $_ }
    }
    if (-not $hasPubkey) { $cfg += "PubkeyAuthentication yes" }
    Set-Content -Path $sshdConfig -Value $cfg -Encoding ascii
    Say "sshd_config: PubkeyAuthentication yes."
} else { Say "Aviso: no existe $sshdConfig; se usa la configuracion por defecto (PubkeyAuthentication yes)." }

# 7. Reiniciar sshd y verificar
Restart-Service -Name sshd
Start-Sleep -Seconds 3
$svc = Get-Service -Name sshd
if ($svc.Status -ne "Running") { Fail "sshd no quedo en ejecucion tras reiniciar." }
$tcp = Test-NetConnection -ComputerName localhost -Port 22 -WarningAction SilentlyContinue
if (-not $tcp.TcpTestSucceeded) { Fail "El puerto 22 no responde en localhost tras reiniciar sshd." }
Say "OK Paso 01: sshd Running, puerto 22 responde, 2 llaves instaladas."
Say "Verificacion desde el S22 (cuando Tailscale este conectado): pc-exec.sh check"
exit 0

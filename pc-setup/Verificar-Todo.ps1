#Requires -RunAsAdministrator
<#
  Verificar-Todo.ps1 - verificacion final de todo el paquete pc-setup.
  No instala nada: solo comprueba y resume. Se puede correr en cualquier
  momento (tambien lo corre Instalar-Todo.ps1 al final).
  Salida: 0 = todo OK, 1 = algo pendiente (el resumen dice que).
#>
$Log = "$env:TEMP\pc-setup-verificar.log"
$ok = $true
function Check($label, $cond, $detail) {
    if ($cond) { Write-Host "[OK]   $label - $detail" }
    else { Write-Host "[FALTA] $label - $detail"; $script:ok = $false }
}

Write-Host "=== Verificacion pc-setup - $(Get-Date -Format 'yyyy-MM-dd HH:mm') ==="

# Tailscale
$ts = $null
try { $ts = (tailscale ip 2>$null) } catch { }
Check "Tailscale conectado" ($ts -match "100.83.148.102") "IP Tailscale: $($ts -join ', ')"
if (-not $ts) { Write-Host "       (si Tailscale no esta instalado, descargalo de https://tailscale.com/download/windows)" }

# SSH
$svc = Get-Service -Name sshd -ErrorAction SilentlyContinue
Check "Servicio sshd" ($svc -and $svc.Status -eq "Running") "Estado: $($svc.Status) | Inicio: $($svc.StartType)"
$tcp = Test-NetConnection -ComputerName localhost -Port 22 -WarningAction SilentlyContinue
Check "Puerto 22 (SSH)" $tcp.TcpTestSucceeded "localhost:22"
$adminKeys = "C:\ProgramData\ssh\administrators_authorized_keys"
$userKeys = "$env:USERPROFILE\.ssh\authorized_keys"
$keysOk = $false
foreach ($f in @($adminKeys, $userKeys)) {
    if (Test-Path $f) {
        $c = Get-Content $f -ErrorAction SilentlyContinue
        if (($c | Select-String -Quiet "s22-to-nitro5") -and ($c | Select-String -Quiet "muse@nitro5-temp")) { $keysOk = $true }
    }
}
Check "Llaves SSH (S22 + Muse)" $keysOk "en administrators_authorized_keys o .ssh\authorized_keys"

# Archivos
Check "Carpeta ServidorPC" (Test-Path "$env:USERPROFILE\ServidorPC") "$env:USERPROFILE\ServidorPC"
Check "SFTP (sftp-server.exe)" (Test-Path "C:\Windows\System32\OpenSSH\sftp-server.exe") "presente"

# Ejecucion remota
Check "Script info-pc.ps1" (Test-Path "$env:USERPROFILE\ServidorPC\scripts\info-pc.ps1") "en ServidorPC\scripts"

# Ollama
$ollama = Get-Command ollama -ErrorAction SilentlyContinue
Check "Ollama instalado" ($null -ne $ollama) "$(if ($ollama) { ollama --version } else { 'no encontrado en PATH' })"
$ollamaApi = $false; $modelCount = 0
try {
    $tags = Invoke-RestMethod -Uri "http://localhost:11434/api/tags" -TimeoutSec 8
    $ollamaApi = $true; $modelCount = $tags.models.Count
} catch { }
Check "Ollama API (11434)" $ollamaApi "$modelCount modelo(s)"
if ($ollamaApi) { try { ollama list | ForEach-Object { Write-Host "       $_" } } catch { } }
$tcp11434 = Test-NetConnection -ComputerName localhost -Port 11434 -WarningAction SilentlyContinue
Check "Puerto 11434 escuchando" $tcp11434.TcpTestSucceeded "localhost:11434"

# Python (Paso 05)
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { $python = Get-Command py -ErrorAction SilentlyContinue }
Check "Python instalado" ($null -ne $python) "$(if ($python) { try { python --version } catch { 'presente' } } else { 'no encontrado en PATH - ver Paso 05' })"
$webuiExe = Get-Command open-webui -ErrorAction SilentlyContinue
Check "Open WebUI instalado (pip)" ($null -ne $webuiExe) "$(if ($webuiExe) { $webuiExe.Source } else { 'open-webui no esta en PATH - ver Paso 05' })"

# Open WebUI
$webui = $false
try { $r = Invoke-WebRequest -Uri "http://localhost:3000/" -UseBasicParsing -TimeoutSec 10; $webui = ($r.StatusCode -eq 200) } catch { }
$docker = Get-Command docker -ErrorAction SilentlyContinue
$dockerState = if ($docker) { try { (docker ps --filter name=open-webui --format "{{.Status}}" 2>$null) } catch { "" } } else { "" }
Check "Open WebUI (3000)" $webui "$(if ($webui) { 'http://localhost:3000 responde' } elseif ($dockerState) { "contenedor: $dockerState" } else { 'no responde - ver Paso 04 (pendiente manual si no hay Docker/Python)' })"

# Open WebUI por Tailscale (Paso 06): debe responder en la IP de Tailscale, no solo en localhost
$webuiTs = $false
try { $tsIp = (tailscale ip -4 2>$null); if ($tsIp) { $rTs = Invoke-WebRequest -Uri "http://$($tsIp.Trim()):3000/" -UseBasicParsing -TimeoutSec 10; $webuiTs = ($rTs.StatusCode -eq 200) } } catch { }
Check "Open WebUI por Tailscale (3000)" $webuiTs "$(if ($webuiTs) { 'responde por Tailscale' } else { 'no responde por Tailscale - ver Paso 06' })"

Write-Host "=== Resultado: $(if ($ok) { 'TODO OK' } else { 'HAY PENDIENTES - ver [FALTA] arriba' }) ==="
Add-Content -Path $Log -Value "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Verificar-Todo: $(if ($ok) { 'TODO OK' } else { 'PENDIENTES' })"
if ($ok) { exit 0 } else { exit 1 }

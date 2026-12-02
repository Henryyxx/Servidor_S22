#Requires -RunAsAdministrator
<#
  Paso 03 - Ejecucion remota de programas y procesos (objetivo 10).
  - Copia info-pc.ps1 a C:\Users\<usuario>\ServidorPC\scripts\.
  - Lo ejecuta en local para comprobar que funciona.
  - No instala nada: la ejecucion remota usa el SSH del Paso 01.
  - Desde el S22 se invoca con: pc-exec.sh exec "powershell -NoProfile -File C:\Users\Enrique\ServidorPC\scripts\info-pc.ps1"
    o cualquier otro comando PowerShell.
  - Idempotente.
#>
$ErrorActionPreference = "Stop"
$Log = "$env:TEMP\pc-setup-paso03.log"
function Say($msg) { $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $msg"; Write-Host $line; Add-Content -Path $Log -Value $line }
function Fail($msg) { Say "ERROR: $msg"; exit 1 }

Say "Paso 03 - Ejecucion remota."

$scriptsDir = Join-Path $env:USERPROFILE "ServidorPC\scripts"
if (-not (Test-Path $scriptsDir)) { New-Item -ItemType Directory -Path $scriptsDir -Force | Out-Null }
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$src = Join-Path $here "info-pc.ps1"
$dst = Join-Path $scriptsDir "info-pc.ps1"
if (-not (Test-Path $src)) { Fail "No se encontro info-pc.ps1 junto a este script ($src). Copia todo el paquete pc-setup junto." }
Copy-Item -Path $src -Destination $dst -Force
Say "info-pc.ps1 copiado a $dst"

$out = & powershell -NoProfile -ExecutionPolicy Bypass -File $dst
if ($LASTEXITCODE -ne 0) { Fail "info-pc.ps1 devolvio error al correr en local." }
Say "Salida de info-pc.ps1 en local:"
$out | ForEach-Object { Say "  $_" }

Say "OK Paso 03: scripts listos y ejecucion local comprobada."
Say "Desde el S22: pc-exec.sh info, pc-exec.sh ps, pc-exec.sh exec [comando PowerShell]"
exit 0

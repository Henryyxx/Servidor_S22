#Requires -RunAsAdministrator
<#
  Instalar-Todo.ps1 - corredor unico del paquete pc-setup.
  Corre los pasos 01->06 en orden y al final Verificar-Todo.ps1.
  Se detiene si un paso falla. Idempotente: repetirlo es seguro.
  Registro: $env:TEMP\pc-setup-AAAA-MM-DD-HHmm.log
#>
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$stamp = Get-Date -Format "yyyy-MM-dd-HHmm"
$Log = "$env:TEMP\pc-setup-$stamp.log"
Start-Transcript -Path $Log -Append | Out-Null
function Say($msg) { Write-Host "[$(Get-Date -Format 'HH:mm:ss')] $msg" }

Say "=== pc-setup: instalacion completa en nitro5 ($stamp) ==="
Say "Registro: $Log"
Say "Carpeta del paquete: $here"

$steps = @(
    @{ Name = "Paso 01 - SSH"; File = "Paso-01-SSH.ps1" },
    @{ Name = "Paso 02 - Archivos (SFTP)"; File = "Paso-02-Archivos.ps1" },
    @{ Name = "Paso 03 - Ejecucion remota"; File = "Paso-03-Ejecucion-Remota.ps1" },
    @{ Name = "Paso 04 - Ollama + Open WebUI"; File = "Paso-04-Ollama-WebUI.ps1" },
    @{ Name = "Paso 05 - Python + Open WebUI"; File = "Paso-05-OpenWebUI-Python.ps1" },
    @{ Name = "Paso 06 - Reparar SSH y Open WebUI"; File = "Paso-06-Reparar-SSH-y-OpenWebUI.ps1" }
)

foreach ($step in $steps) {
    Say "--- $($step.Name) ---"
    $path = Join-Path $here $step.File
    if (-not (Test-Path $path)) { Say "ERROR: falta $path. Copia el paquete completo."; Stop-Transcript | Out-Null; exit 1 }
    & powershell -NoProfile -ExecutionPolicy Bypass -File $path
    if ($LASTEXITCODE -ne 0) {
        Say "ERROR: $($step.Name) fallo (codigo $LASTEXITCODE). Lee el registro $Log, corrige y vuelve a correr .\Instalar-Todo.ps1."
        Stop-Transcript | Out-Null
        exit 1
    }
    Say "OK: $($step.Name)"
}

Say "--- Verificacion final ---"
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $here "Verificar-Todo.ps1")
Say "=== pc-setup terminado. Registro: $Log ==="
Stop-Transcript | Out-Null
exit 0

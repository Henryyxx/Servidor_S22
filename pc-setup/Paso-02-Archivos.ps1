#Requires -RunAsAdministrator
<#
  Paso 02 - Archivos de la PC por SFTP (objetivo 9).
  - Crea C:\Users\<usuario>\ServidorPC con Entrada/Salida y un LEEME.txt.
  - Verifica el subsistema SFTP (sftp-server.exe y linea Subsystem en sshd_config).
  - No instala nada mas: con el Paso 01 hecho, SFTP ya funciona por el puerto 22.
  - Idempotente.
#>
$ErrorActionPreference = "Stop"
$Log = "$env:TEMP\pc-setup-paso02.log"
function Say($msg) { $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $msg"; Write-Host $line; Add-Content -Path $Log -Value $line }
function Fail($msg) { Say "ERROR: $msg"; exit 1 }

Say "Paso 02 - Archivos (SFTP)."

$base = Join-Path $env:USERPROFILE "ServidorPC"
foreach ($dir in @($base, (Join-Path $base "Entrada"), (Join-Path $base "Salida"))) {
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null; Say "Carpeta creada: $dir" }
    else { Say "Carpeta ya existe: $dir" }
}

$leeme = Join-Path $base "LEEME.txt"
Set-Content -Path $leeme -Value @(
    "Carpeta compartida entre nitro5 y el S22 por SFTP (puerto 22, llave SSH).",
    "Desde el S22: pc-files.sh ls ServidorPC, get [ruta] [destino], put [local] [destino]",
    "Entrada: archivos que el S22 deja para la PC. Salida: archivos que la PC deja para el S22.",
    "No se expone a internet: solo accesible por Tailscale (100.83.148.102)."
) -Encoding utf8
Say "LEEME.txt escrito."

$sftpServer = "C:\Windows\System32\OpenSSH\sftp-server.exe"
if (-not (Test-Path $sftpServer)) { Fail "No existe $sftpServer. Reinstala OpenSSH Server (Paso 01) o repara Windows." }
Say "sftp-server.exe presente."

$sshdConfig = "C:\ProgramData\ssh\sshd_config"
if (Test-Path $sshdConfig) {
    $cfg = Get-Content $sshdConfig
    if (-not ($cfg | Select-String -Quiet "Subsystem\s+sftp")) {
        Add-Content -Path $sshdConfig -Value "Subsystem sftp sftp-server.exe"
        Restart-Service -Name sshd
        Start-Sleep -Seconds 2
        Say "Linea Subsystem sftp anadida y sshd reiniciado."
    } else { Say "Subsystem sftp ya configurado en sshd_config." }
}
$svc = Get-Service -Name sshd
if ($svc.Status -ne "Running") { Fail "sshd no esta en ejecucion. Corre el Paso 01." }

Say "OK Paso 02: ServidorPC lista y SFTP verificado."
Say "Verificacion desde el S22: pc-files.sh check ; pc-files.sh ls ServidorPC"
exit 0

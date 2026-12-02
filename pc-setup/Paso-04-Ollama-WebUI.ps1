#Requires -RunAsAdministrator
<#
  Paso 04 - Ollama con GPU NVIDIA + Open WebUI (objetivo 11).
  - Detecta la GPU NVIDIA y su VRAM (nvidia-smi o Win32_VideoController).
  - Instala Ollama con winget (o el instalador oficial si winget falla).
  - Configura OLLAMA_HOST=0.0.0.0:11434 y abre el puerto 11434 SOLO para
    la red Tailscale (100.64.0.0/10). Nada se expone a internet.
  - Descarga modelos segun la VRAM:
      >= 12 GB : llama3.1:8b, qwen2.5:7b, nomic-embed-text
      6-12 GB  : llama3.1:8b, nomic-embed-text
      < 6 GB o sin NVIDIA : llama3.2:3b (CPU, mas lento; avisa)
  - Instala Open WebUI: Docker si esta disponible; si no, pip install
    open-webui (requiere Python). Puerto 3000, tambien solo para Tailscale.
    Si no hay Docker ni Python, lo deja como pendiente manual (no falla todo).
  - Idempotente: si Ollama/modelos ya existen, los conserva.
#>
$ErrorActionPreference = "Stop"
$Log = "$env:TEMP\pc-setup-paso04.log"
function Say($msg) { $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $msg"; Write-Host $line; Add-Content -Path $Log -Value $line }
function Fail($msg) { Say "ERROR: $msg"; exit 1 }
function Firewall-TailscaleOnly($Name, $Display, $Port) {
    # Buscar por Name primero: una regla puede existir con ese Name
    # y otro DisplayName; crearla de nuevo fallaria con Error 183.
    $existing = Get-NetFirewallRule -Name $Name -ErrorAction SilentlyContinue
    if (-not $existing) { $existing = Get-NetFirewallRule -DisplayName $Display -ErrorAction SilentlyContinue }
    if ($existing) {
        $existingName = @($existing)[0].Name
        Set-NetFirewallRule -Name $existingName -Direction Inbound -Protocol TCP -Action Allow -LocalPort $Port -RemoteAddress "100.64.0.0/10" -Enabled True -ErrorAction SilentlyContinue | Out-Null
        Say "Cortafuegos: regla $existingName ya existe; actualizada para puerto $Port solo para Tailscale (100.64.0.0/10)."
    } else {
        try {
            New-NetFirewallRule -Name $Name -DisplayName $Display -Enabled True -Direction Inbound -Protocol TCP -Action Allow -LocalPort $Port -RemoteAddress "100.64.0.0/10" | Out-Null
        } catch {
            $retry = Get-NetFirewallRule -Name $Name -ErrorAction SilentlyContinue
            if ($retry) { Set-NetFirewallRule -Name $Name -Direction Inbound -Protocol TCP -Action Allow -LocalPort $Port -RemoteAddress "100.64.0.0/10" -Enabled True -ErrorAction SilentlyContinue | Out-Null }
            else { throw }
        }
        Say "Cortafuegos: puerto $Port solo para Tailscale (100.64.0.0/10)."
    }
}

Say "Paso 04 - Ollama + Open WebUI."

# 1. GPU
$vramGB = 0; $gpuName = "sin detectar"
try {
    $smi = (nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>$null)
    if ($smi) {
        $gpuName = ($smi -split ",")[0].Trim()
        $vramMB = [int](($smi -split ",")[1] -replace "[^0-9]","")
        $vramGB = [math]::Round($vramMB / 1024, 1)
    }
} catch { }
if ($vramGB -eq 0) {
    $vc = Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | Where-Object { $_.Name -match "NVIDIA" } | Select-Object -First 1
    if ($vc) {
        $gpuName = $vc.Name
        if ($vc.AdapterRAM) { $vramGB = [math]::Round($vc.AdapterRAM / 1GB, 1) }
    }
}
Say "GPU: $gpuName | VRAM: $vramGB GB"

# 2. Ollama - si ya esta instalado, NO se llama a winget (winget abria el
# instalador GUI de Ollama y se quedaba esperando, y tambien se atoraba
# diciendo que ya estaba instalado sin actualizacion disponible).
function Get-OllamaPath {
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
    $cmd = Get-Command ollama -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = @(
        "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe",
        "$env:ProgramFiles\Ollama\ollama.exe",
        "C:\Program Files\Ollama\ollama.exe"
    )
    foreach ($c in $candidates) { if (Test-Path $c) { return $c } }
    return $null
}
$OllamaExe = Get-OllamaPath
if ($OllamaExe) {
    $ollamaDir = Split-Path $OllamaExe -Parent
    if ($env:Path -notlike "*$ollamaDir*") { $env:Path = "$ollamaDir;$env:Path" }
    Say "Ollama ya instalado, se brinca la instalacion: $( & $OllamaExe --version )"
} else {
    Say "Instalando Ollama..."
    $oldEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        winget install --id Ollama.Ollama -e --accept-source-agreements --accept-package-agreements --silent --disable-interactivity
        Say "winget termino con codigo $LASTEXITCODE (0 = ok; otro codigo no detiene el paso, se verifica si ollama quedo instalado)."
    } catch { Say "winget fallo o se interrumpio; se verifica si ollama quedo instalado y, si no, se prueba el instalador oficial..." }
    $ErrorActionPreference = $oldEap
    $OllamaExe = Get-OllamaPath
    if (-not $OllamaExe) {
        Say "Ollama no aparece tras winget; probando instalador oficial en modo silencioso..."
        try {
            $setup = "$env:TEMP\OllamaSetup.exe"
            Invoke-WebRequest -Uri "https://ollama.com/download/OllamaSetup.exe" -OutFile $setup
            Start-Process -FilePath $setup -ArgumentList "/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART","/SP-" -Wait
        } catch { Say "Instalador oficial fallo: $($_.Exception.Message)" }
        $OllamaExe = Get-OllamaPath
    }
    if (-not $OllamaExe) { Fail "Ollama no quedo instalado. Instalalo manual desde https://ollama.com/download y repite este paso." }
    $ollamaDir = Split-Path $OllamaExe -Parent
    if ($env:Path -notlike "*$ollamaDir*") { $env:Path = "$ollamaDir;$env:Path" }
    Say "Ollama instalado: $( & $OllamaExe --version )"
}

# 3. OLLAMA_HOST para acceso por Tailscale + cortafuegos
[System.Environment]::SetEnvironmentVariable("OLLAMA_HOST", "0.0.0.0:11434", "Machine")
$env:OLLAMA_HOST = "0.0.0.0:11434"
Get-Process ollama -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
Start-Process -FilePath $OllamaExe -ArgumentList "serve" -WindowStyle Hidden
Start-Sleep -Seconds 5
Firewall-TailscaleOnly "Ollama-Tailscale" "Ollama (Tailscale)" 11434

# 4. Modelos segun VRAM
if ($vramGB -ge 12) { $models = @("llama3.1:8b", "qwen2.5:7b", "nomic-embed-text") }
elseif ($vramGB -ge 6) { $models = @("llama3.1:8b", "nomic-embed-text") }
else {
    $models = @("llama3.2:3b")
    if ($vramGB -eq 0) { Say "AVISO: sin GPU NVIDIA con VRAM detectable; Ollama correra en CPU (mas lento). Modelo pequeno: llama3.2:3b." }
    else { Say "AVISO: VRAM baja ($vramGB GB); solo modelo pequeno llama3.2:3b." }
}
foreach ($m in $models) {
    if (& $OllamaExe list | Select-String -Quiet $m) { Say "Modelo ya presente: $m" }
    else { Say "Descargando modelo $m (puede tardar varios minutos)..."; & $OllamaExe pull $m }
}
Say "Modelos instalados:"; & $OllamaExe list | ForEach-Object { Say "  $_" }

# 5. Open WebUI (Docker, o pip, o pendiente manual)
$webuiOk = $false
try {
    $tags = Invoke-RestMethod -Uri "http://localhost:11434/api/tags" -TimeoutSec 10
    Say "Ollama responde en localhost:11434 ($($tags.models.Count) modelo(s))."
} catch { Fail "Ollama no responde en localhost:11434." }

if (Get-Command docker -ErrorAction SilentlyContinue) {
    try {
        docker info 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) {
            Say "Docker disponible; instalando Open WebUI..."
            docker rm -f open-webui 2>$null | Out-Null
            docker run -d --name open-webui -p 127.0.0.1:3000:8080 -e OLLAMA_BASE_URL=http://host.docker.internal:11434 -v open-webui:/app/backend/data --restart always ghcr.io/open-webui/open-webui:main | Out-Null
            Start-Sleep -Seconds 10
            $webuiOk = $true
        } else { Say "Docker instalado pero el motor no responde; se prueba pip." }
    } catch { Say "Docker fallo; se prueba pip." }
}
if (-not $webuiOk -and (Get-Command pip -ErrorAction SilentlyContinue)) {
    Say "Instalando Open WebUI con pip (puede tardar varios minutos)..."
    pip install --upgrade open-webui
    $env:OLLAMA_BASE_URL = "http://127.0.0.1:11434"
    [System.Environment]::SetEnvironmentVariable("OLLAMA_BASE_URL", "http://127.0.0.1:11434", "Machine")
    Start-Process -FilePath "open-webui" -ArgumentList "serve", "--port", "3000" -WindowStyle Hidden
    Start-Sleep -Seconds 10
    $webuiOk = $true
}
if ($webuiOk) {
    Firewall-TailscaleOnly "OpenWebUI-Tailscale" "Open WebUI (Tailscale)" 3000
    try {
        $r = Invoke-WebRequest -Uri "http://localhost:3000/" -UseBasicParsing -TimeoutSec 15
        Say "Open WebUI responde en localhost:3000 (HTTP $($r.StatusCode))."
    } catch { Say "AVISO: Open WebUI no responde aun en localhost:3000; espera 1-2 minutos y reintenta. Revisa 'docker logs open-webui' o la ventana de open-webui." }
} else {
    Say "PENDIENTE MANUAL: Open WebUI no se pudo instalar (sin Docker ni Python/pip)."
    Say "  Opcion A: instala Docker Desktop (https://www.docker.com/products/docker-desktop/) y corre:"
    Say "    docker run -d --name open-webui -p 127.0.0.1:3000:8080 -e OLLAMA_BASE_URL=http://host.docker.internal:11434 -v open-webui:/app/backend/data --restart always ghcr.io/open-webui/open-webui:main"
    Say "  Opcion B: instala Python 3.11+ (https://www.python.org/) y corre: pip install open-webui ; open-webui serve --port 3000"
    Say "  Despues abre el puerto 3000 solo para Tailscale con Verificar-Todo.ps1 o el cortafuegos de Windows."
}

Say "OK Paso 04: Ollama con modelos instalado. Open WebUI: $(if ($webuiOk) { 'instalado' } else { 'pendiente manual (ver arriba)' })."
Say "Acceso: en la PC http://localhost:3000 ; por Tailscale http://100.83.148.102:3000 ; Ollama http://100.83.148.102:11434"
exit 0

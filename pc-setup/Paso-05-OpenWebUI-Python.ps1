#Requires -RunAsAdministrator
<#
  Paso 05 - Python + Open WebUI (objetivo 11, opcion B).
  - Detecta Python real (python / py / rutas habituales). Ignora el alias
    de Microsoft Store en WindowsApps (python.exe de 0 KB, no es Python real).
    Solo acepta Python si 'python --version' devuelve 'Python 3.x'. Si no esta,
    lo instala con winget (Python 3.12, si falla 3.11) sin
    detenerse si winget dice que ya esta instalado.
  - Actualiza pip e instala open-webui con pip (puede tardar
    varios minutos; es un paquete grande).
  - Abre el puerto 3000 SOLO para la red Tailscale (100.64.0.0/10).
  - Levanta Open WebUI en 127.0.0.1:3000 con
    OLLAMA_BASE_URL=http://127.0.0.1:11434, comprueba que responde
    en localhost:3000 y lo deja corriendo en segundo plano.
  - Crea un lanzador de inicio para que Open WebUI arranque al
    iniciar sesion: ServidorPC\scripts\Iniciar-OpenWebUI.ps1 y
    .bat, mas un acceso directo en la carpeta Inicio de Windows.
  - Idempotente: si Python / open-webui ya existen, los conserva
    y solo verifica y arranca el servicio.
#>
$ErrorActionPreference = "Stop"
$Log = "$env:TEMP\pc-setup-paso05.log"
function Say($msg) { $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $msg"; Write-Host $line; Add-Content -Path $Log -Value $line }
function Fail($msg) { Say "ERROR: $msg"; exit 1 }
function Firewall-TailscaleOnly($Name, $Display, $Port) {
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
function Refresh-Path {
    $machine = [System.Environment]::GetEnvironmentVariable("Path","Machine")
    $user = [System.Environment]::GetEnvironmentVariable("Path","User")
    $env:Path = "$machine;$user"
}
function Test-RealPython($Path) {
    if (-not $Path) { return $false }
    if ($Path -like "*\WindowsApps\*") { return $false }
    if ($Path -like "*Microsoft\WindowsApps*") { return $false }
    if (-not (Test-Path $Path)) { return $false }
    try { $len = (Get-Item $Path).Length; if ($len -lt 10000) { return $false } } catch { return $false }
    try { $out = & $Path --version 2>&1 | Out-String; if ($out -match "Python 3\.") { return $true } } catch { return $false }
    return $false
}
function Get-PythonPath {
    Refresh-Path
    foreach ($cmdName in @("python","py")) {
        $cmd = Get-Command $cmdName -ErrorAction SilentlyContinue
        if ($cmd) {
            if ($cmd.Source -like "*\WindowsApps\*") { Say "Ignorando alias de Microsoft Store: $($cmd.Source)"; continue }
            if ($cmdName -eq "py") {
                try {
                    $exe = & $cmd.Source -3 -c "import sys; print(sys.executable)" 2>$null
                    if ($exe -and (Test-RealPython $exe.Trim())) { return $exe.Trim() }
                } catch { }
            } else {
                if (Test-RealPython $cmd.Source) { return $cmd.Source }
            }
        }
    }
    $candidates = @(
        "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe",
        "$env:ProgramFiles\Python312\python.exe",
        "$env:ProgramFiles\Python311\python.exe",
        "C:\Program Files\Python312\python.exe",
        "C:\Program Files\Python311\python.exe"
    )
    foreach ($c in $candidates) { if (Test-RealPython $c) { return $c } }
    $found = Get-ChildItem "$env:LOCALAPPDATA\Programs\Python" -Filter "python.exe" -Recurse -Depth 2 -ErrorAction SilentlyContinue
    foreach ($f in $found) { if (Test-RealPython $f.FullName) { return $f.FullName } }
    return $null
}
function Get-OpenWebUIPath($PythonExe) {
    Refresh-Path
    $cmd = Get-Command open-webui -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $dirs = @()
    if ($PythonExe) { $dirs += (Split-Path $PythonExe -Parent); $dirs += (Join-Path (Split-Path $PythonExe -Parent) "Scripts") }
    $dirs += "$env:LOCALAPPDATA\Programs\Python\Python312\Scripts"
    $dirs += "$env:LOCALAPPDATA\Programs\Python\Python311\Scripts"
    $dirs += "$env:APPDATA\Python\Python312\Scripts"
    $dirs += "$env:APPDATA\Python\Python311\Scripts"
    foreach ($d in $dirs) {
        $p = Join-Path $d "open-webui.exe"
        if (Test-Path $p) { return $p }
    }
    $found = Get-ChildItem "$env:LOCALAPPDATA\Programs\Python" -Filter "open-webui.exe" -Recurse -Depth 3 -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($found) { return $found.FullName }
    $found2 = Get-ChildItem "$env:APPDATA\Python" -Filter "open-webui.exe" -Recurse -Depth 3 -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($found2) { return $found2.FullName }
    return $null
}

Say "Paso 05 - Python + Open WebUI."

# 1. Python
$PythonExe = Get-PythonPath
if ($PythonExe) {
    Say "Python ya instalado: $PythonExe"
    $ver = $null
    try { $ver = & $PythonExe --version 2>&1 | Out-String } catch { }
    if (-not ($ver -match "Python 3\.")) { Fail "Python detectado pero no responde con una version real ($PythonExe). No es el alias de Store; instala Python manual desde https://www.python.org/downloads/ y repite este paso." }
    Say "Version: $ver"
} else {
    Say "Python no detectado; instalando Python 3.12 con winget..."
    $oldEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        winget install --id Python.Python.3.12 -e --accept-source-agreements --accept-package-agreements --silent --disable-interactivity
        Say "winget 3.12 termino con codigo $LASTEXITCODE (0 = ok; otro codigo no detiene el paso, se verifica si python quedo instalado)."
    } catch { Say "winget 3.12 fallo o se interrumpio; se verifica si python quedo instalado y, si no, se prueba 3.11..." }
    $ErrorActionPreference = $oldEap
    $PythonExe = Get-PythonPath
    if (-not $PythonExe) {
        Say "Python 3.12 no aparece tras winget; probando Python 3.11..."
        $ErrorActionPreference = "Continue"
        try {
            winget install --id Python.Python.3.11 -e --accept-source-agreements --accept-package-agreements --silent --disable-interactivity
            Say "winget 3.11 termino con codigo $LASTEXITCODE."
        } catch { Say "winget 3.11 fallo; se verifica si python quedo instalado..." }
        $ErrorActionPreference = $oldEap
        $PythonExe = Get-PythonPath
    }
    if (-not $PythonExe) { Fail "Python no quedo instalado. Instalalo manual desde https://www.python.org/downloads/ (marca 'Add python.exe to PATH') y repite este paso." }
    Say "Python instalado: $PythonExe"
    try { Say "Version: $( & $PythonExe --version )" } catch { }
}
$pythonDir = Split-Path $PythonExe -Parent
$scriptsDir = Join-Path $pythonDir "Scripts"
if ($env:Path -notlike "*$pythonDir*") { $env:Path = "$pythonDir;$env:Path" }
if ($env:Path -notlike "*$scriptsDir*") { $env:Path = "$scriptsDir;$env:Path" }

# 2. pip + open-webui
Say "Comprobando pip..."
$pipOk = $false
try { $pipOut = & $PythonExe -m pip --version 2>&1 | Out-String; if ($pipOut -match "pip ") { $pipOk = $true } } catch { }
if (-not $pipOk) {
    Say "pip no responde; probando ensurepip..."
    & $PythonExe -m ensurepip --upgrade
    try { $pipOut = & $PythonExe -m pip --version 2>&1 | Out-String; if ($pipOut -match "pip ") { $pipOk = $true } } catch { }
}
if (-not $pipOk) { Fail "pip no responde con el Python real ($PythonExe). Reinstala Python desde https://www.python.org/downloads/ (marca 'Add python.exe to PATH') y repite este paso." }
Say "Actualizando pip (puede tardar un minuto)..."
$oldEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
& $PythonExe -m pip install --upgrade pip
$ErrorActionPreference = $oldEap
$OpenWebUIExe = Get-OpenWebUIPath $PythonExe
if ($OpenWebUIExe) {
    Say "Open WebUI ya instalado: $OpenWebUIExe"
} else {
    Say "Instalando Open WebUI con pip (puede tardar 10-20 minutos, es un paquete grande; no cierres la ventana)..."
    $oldEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    & $PythonExe -m pip install --upgrade open-webui
    $pipCode = $LASTEXITCODE
    $ErrorActionPreference = $oldEap
    Say "pip install open-webui termino con codigo $pipCode."
    $OpenWebUIExe = Get-OpenWebUIPath $PythonExe
    if (-not $OpenWebUIExe) { Fail "pip termino pero open-webui.exe no aparece. Revisa el registro $Log y repite este paso. Si pip fallo por red, reintenta con internet estable." }
    Say "Open WebUI instalado: $OpenWebUIExe"
}
$webuiDir = Split-Path $OpenWebUIExe -Parent
if ($env:Path -notlike "*$webuiDir*") { $env:Path = "$webuiDir;$env:Path" }

# 3. Ollama debe responder (si no, intentar arrancarlo)
$env:OLLAMA_BASE_URL = "http://127.0.0.1:11434"
[System.Environment]::SetEnvironmentVariable("OLLAMA_BASE_URL", "http://127.0.0.1:11434", "Machine")
try {
    $tags = Invoke-RestMethod -Uri "http://localhost:11434/api/tags" -TimeoutSec 10
    Say "Ollama responde en localhost:11434 ($($tags.models.Count) modelo(s))."
} catch {
    Say "AVISO: Ollama no responde en localhost:11434; intentando arrancarlo..."
    $ollamaExe = $null
    $cmd = Get-Command ollama -ErrorAction SilentlyContinue
    if ($cmd) { $ollamaExe = $cmd.Source }
    if (-not $ollamaExe) {
        foreach ($c in @("$env:LOCALAPPDATA\Programs\Ollama\ollama.exe", "$env:ProgramFiles\Ollama\ollama.exe", "C:\Program Files\Ollama\ollama.exe")) { if (Test-Path $c) { $ollamaExe = $c; break } }
    }
    if ($ollamaExe) {
        $env:OLLAMA_HOST = "0.0.0.0:11434"
        Start-Process -FilePath $ollamaExe -ArgumentList "serve" -WindowStyle Hidden
        Start-Sleep -Seconds 5
        Say "Ollama arrancado; Open WebUI lo usara en http://127.0.0.1:11434."
    } else { Say "AVISO: Ollama no encontrado; Open WebUI arrancara igual, pero no podra chatear hasta que Ollama este en marcha (repite el Paso 04)." }
}

# 4. Lanzador de inicio (para que Open WebUI arranque al iniciar sesion)
$scriptsFolder = "$env:USERPROFILE\ServidorPC\scripts"
if (-not (Test-Path $scriptsFolder)) { New-Item -ItemType Directory -Path $scriptsFolder -Force | Out-Null }
$launcherPs1 = Join-Path $scriptsFolder "Iniciar-OpenWebUI.ps1"
$launcherBat = Join-Path $scriptsFolder "Iniciar-OpenWebUI.bat"
$launcherPs1Content = @"
`$env:OLLAMA_BASE_URL = "http://127.0.0.1:11434"
`$env:OLLAMA_HOST = "0.0.0.0:11434"
Start-Process -FilePath "$OpenWebUIExe" -ArgumentList "serve","--port","3000","--host","127.0.0.1" -WindowStyle Hidden -RedirectStandardOutput "$env:TEMP\open-webui.log" -RedirectStandardError "$env:TEMP\open-webui-error.log"
"@
Set-Content -Path $launcherPs1 -Value $launcherPs1Content -Encoding UTF8
$launcherBatContent = "@echo off`r`npowershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$launcherPs1`"`r`n"
Set-Content -Path $launcherBat -Value $launcherBatContent -Encoding ASCII
try {
    $startup = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup"
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut("$startup\OpenWebUI.lnk")
    $shortcut.TargetPath = $launcherBat
    $shortcut.WorkingDirectory = $scriptsFolder
    $shortcut.Description = "Open WebUI (Ollama local)"
    $shortcut.Save()
    Say "Acceso de inicio creado: $startup\OpenWebUI.lnk"
} catch { Say "AVISO: no se pudo crear el acceso de inicio: $($_.Exception.Message). Para arrancar manual, corre: $launcherBat" }
Say "Para volver a arrancar Open WebUI manual: $launcherBat"

# 5. Arrancar Open WebUI ahora (si ya responde, no se arranca otro)
$alreadyUp = $false
try { $r = Invoke-WebRequest -Uri "http://localhost:3000/" -UseBasicParsing -TimeoutSec 10; if ($r.StatusCode -eq 200) { $alreadyUp = $true } } catch { }
if ($alreadyUp) {
    Say "Open WebUI ya estaba respondiendo en localhost:3000; no se arranca otro."
} else {
    Say "Arrancando Open WebUI en 127.0.0.1:3000..."
    Start-Process -FilePath $OpenWebUIExe -ArgumentList "serve","--port","3000","--host","127.0.0.1" -WindowStyle Hidden -RedirectStandardOutput "$env:TEMP\open-webui.log" -RedirectStandardError "$env:TEMP\open-webui-error.log"
    Say "Open WebUI arrancado en segundo plano; log en $env:TEMP\open-webui.log"
}

# 6. Cortafuegos 3000 solo Tailscale
Firewall-TailscaleOnly "OpenWebUI-Tailscale" "Open WebUI (Tailscale)" 3000

# 7. Comprobar que responde (hasta 3 minutos; la primera vez tarda)
$webuiOk = $false
for ($i = 1; $i -le 18; $i++) {
    Start-Sleep -Seconds 10
    try {
        $r = Invoke-WebRequest -Uri "http://localhost:3000/" -UseBasicParsing -TimeoutSec 10
        if ($r.StatusCode -eq 200) { $webuiOk = $true; Say "Open WebUI responde en localhost:3000 (HTTP 200) tras $($i * 10) segundos."; break }
    } catch { Say "Esperando a Open WebUI... intento $i de 18." }
}
if ($webuiOk) {
    Say "OK Paso 05: Python + Open WebUI instalado y respondiendo."
} else {
    Say "FALTA: Open WebUI instalado pero no responde aun en localhost:3000 tras 3 minutos."
    Say "  Espera 1-2 minutos mas y abre http://localhost:3000 en el navegador."
    Say "  Si sigue sin responder, revisa $env:TEMP\open-webui.log y $env:TEMP\open-webui-error.log"
    Say "  y vuelve a arrancarlo con: $launcherBat"
    exit 1
}
Say "Acceso: en la PC http://localhost:3000 ; por Tailscale http://100.83.148.102:3000 ; Ollama http://100.83.148.102:11434"
Say "Al abrir Open WebUI la primera vez, crea una cuenta local (admin) con correo y contrasena; esa cuenta solo vive en tu PC."
exit 0

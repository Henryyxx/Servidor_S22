# Informacion basica de la PC (para invocacion remota desde el S22).
# Uso local: powershell -NoProfile -File info-pc.ps1
# Uso remoto: pc-exec.sh exec "powershell -NoProfile -File C:\Users\Enrique\ServidorPC\scripts\info-pc.ps1"
$cs = Get-CimInstance Win32_ComputerSystem
$os = Get-CimInstance Win32_OperatingSystem
$gpu = (Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name) -join "; "
$d = Get-PSDrive C
Write-Output "Equipo: $($cs.Manufacturer) $($cs.Model)"
Write-Output "Windows: $($os.Caption) ($($os.Version))"
Write-Output "Arranque: $($os.LastBootUpTime)"
Write-Output "GPU: $gpu"
Write-Output "Disco C: $([math]::Round($d.Free/1GB,1)) GB libres de $([math]::Round(($d.Used+$d.Free)/1GB,1)) GB"
Write-Output "RAM: $([math]::Round($cs.TotalPhysicalMemory/1GB,1)) GB"

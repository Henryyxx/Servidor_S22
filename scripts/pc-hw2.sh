#!/data/data/com.termux/files/usr/bin/sh
KEY="$HOME/.ssh/s22_to_nitro5"
HOST="100.83.148.102"
USER="jeaa_"
run_ps() {
  script="$1"
  b64=$(printf '%s' "$script" | python3 -c 'import sys,base64; print(base64.b64encode(sys.stdin.read().encode("utf-16-le")).decode())')
  timeout 30 ssh -i "$KEY" -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$HOME/.ssh/known_hosts" -p 22 "$USER@$HOST" powershell -NoProfile -EncodedCommand "$b64" 2>/dev/null
}
echo "=== SISTEMA ==="
run_ps '$cs=Get-CimInstance Win32_ComputerSystem; $os=Get-CimInstance Win32_OperatingSystem; $bb=Get-CimInstance Win32_BaseBoard; $bios=Get-CimInstance Win32_BIOS; Write-Output "Equipo: $($cs.Manufacturer) $($cs.Model)"; Write-Output "Tipo: $($cs.SystemType)"; Write-Output "Windows: $($os.Caption) $($os.Version) build $($os.BuildNumber) $($os.OSArchitecture)"; Write-Output "Instalado: $($os.InstallDate)"; Write-Output "Arranque: $($os.LastBootUpTime)"; Write-Output "Placa: $($bb.Manufacturer) $($bb.Product) ver $($bb.Version) serie $($bb.SerialNumber)"; Write-Output "BIOS: $($bios.Manufacturer) $($bios.SMBIOSBIOSVersion) fecha $($bios.ReleaseDate) serie $($bios.SerialNumber)"'
echo ""
echo "=== CPU ==="
run_ps '$c=Get-CimInstance Win32_Processor; Write-Output "CPU: $($c.Name)"; Write-Output "Nucleos: $($c.NumberOfCores) Logicos: $($c.NumberOfLogicalProcessors) MaxMHz: $($c.MaxClockSpeed) Socket: $($c.SocketDesignation)"; Write-Output "L2: $($c.L2CacheSize) KB L3: $($c.L3CacheSize) KB ID: $($c.ProcessorId)"'
echo ""
echo "=== RAM ==="
run_ps '$cs=Get-CimInstance Win32_ComputerSystem; $total=[math]::Round($cs.TotalPhysicalMemory/1GB,2); Write-Output "RAM total: $total GB"; $mods=Get-CimInstance Win32_PhysicalMemory; foreach($m in $mods){ $cap=[math]::Round($m.Capacity/1GB,2); Write-Output "Modulo $($m.DeviceLocator) $($m.Manufacturer) $($m.PartNumber) ${cap}GB Speed:$($m.Speed) Config:$($m.ConfiguredClockSpeed) Tipo:$($m.SMBIOSMemoryType) Serial:$($m.SerialNumber)" }'
echo ""
echo "=== GPU ==="
run_ps '$gpus=Get-CimInstance Win32_VideoController; foreach($g in $gpus){ $vram=[math]::Round($g.AdapterRAM/1GB,2); Write-Output "GPU: $($g.Name) VRAM:${vram}GB Driver:$($g.DriverVersion) Fecha:$($g.DriverDate)"; Write-Output " Res: $($g.CurrentHorizontalResolution)x$($g.CurrentVerticalResolution)@$($g.CurrentRefreshRate)Hz Bits:$($g.CurrentBitsPerPixel) Estado:$($g.Status)" }'
echo ""
echo "=== DISCOS ==="
run_ps '$disks=Get-CimInstance Win32_DiskDrive; foreach($d in $disks){ $sz=[math]::Round($d.Size/1GB,1); Write-Output "Disco: $($d.Model) ${sz}GB Interfaz:$($d.InterfaceType) Medio:$($d.MediaType) Part:$($d.Partitions) Serial:$($d.SerialNumber) FW:$($d.FirmwareRevision)" }'
echo ""
echo "=== VOLUMENES ==="
run_ps '$vols=Get-CimInstance Win32_LogicalDisk; foreach($v in $vols){ if($v.Size){ $free=[math]::Round($v.FreeSpace/1GB,1); $size=[math]::Round($v.Size/1GB,1); Write-Output "$($v.DeviceID) $($v.VolumeName) FS:$($v.FileSystem) Total:${size}GB Libre:${free}GB Tipo:$($v.DriveType)" } }'
echo ""
echo "=== RED ==="
run_ps '$nics=Get-CimInstance Win32_NetworkAdapter; foreach($n in $nics){ if($n.PhysicalAdapter){ Write-Output "NIC: $($n.Name) MAC:$($n.MACAddress) Vel:$($n.Speed) Estado:$($n.NetConnectionStatus)" } }'

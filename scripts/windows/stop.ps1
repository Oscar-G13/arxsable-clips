# Stops the Arx Clips Local web app if it is running.
$procs = Get-CimInstance Win32_Process -Filter "Name = 'arxclips.exe' OR Name = 'python.exe'" |
    Where-Object { $_.CommandLine -match 'arxclips(\.exe)?"?\s+serve' -or $_.CommandLine -match '-m arxclips serve' }
if (-not $procs) { Write-Host "Arx Clips is not running."; exit 0 }
foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
Write-Host ("Stopped {0} process(es)." -f @($procs).Count)
exit 0

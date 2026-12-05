<#
  Starts Arx Clips Local in the background (if it is not already running) and opens it.
    start.ps1               start if needed, open http://localhost:8765
    start.ps1 -NoBrowser    start if needed, do not open the browser
  Server output goes to %USERPROFILE%\ArxClips\logs\server.log
#>
param([switch]$NoBrowser)
$ErrorActionPreference = "Continue"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$App = Join-Path $Repo ".venv\Scripts\arxclips.exe"
$Port = 8765
$envFile = Join-Path $Repo ".env"
if (Test-Path $envFile) {
    $m = Select-String -Path $envFile -Pattern '^\s*ARXCLIPS_PORT\s*=\s*(\d+)' | Select-Object -First 1
    if ($m) { $Port = [int]$m.Matches[0].Groups[1].Value }
}
$Url = "http://localhost:$Port"
$LogDir = Join-Path $HOME "ArxClips\logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

function Test-Up {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/health" -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
        return $r.StatusCode -eq 200
    } catch { return $false }
}

if (-not (Test-Up)) {
    if (-not (Test-Path $App)) {
        Write-Host "Arx Clips is not installed yet: run scripts\windows\install.ps1"
        exit 1
    }
    $out = Join-Path $LogDir "server.log"
    $err = Join-Path $LogDir "server.err.log"
    Start-Process -FilePath $App -ArgumentList @("serve", "--port", "$Port") -WorkingDirectory $Repo `
        -WindowStyle Hidden -RedirectStandardOutput $out -RedirectStandardError $err | Out-Null
    $deadline = (Get-Date).AddSeconds(90)
    while ((Get-Date) -lt $deadline -and -not (Test-Up)) { Start-Sleep -Milliseconds 700 }
    if (-not (Test-Up)) {
        Write-Host "Arx Clips did not start. See $err"
        exit 1
    }
}
if (-not $NoBrowser) { Start-Process $Url }
Write-Host "Arx Clips is running at $Url"
exit 0

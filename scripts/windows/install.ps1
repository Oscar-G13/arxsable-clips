<#
  Arx Clips Local installer for Windows 10/11 with an NVIDIA GPU.

  Safe to run again: every step checks first and skips what is already done.
  Runs non-interactively (fine over SSH). Changes nothing system-wide:
    - tools (uv, ffmpeg, deno) go in %LOCALAPPDATA%\ArxClips\tools
    - Python 3.12 is managed by uv, the app lives in <repo>\.venv
    - no PATH, firewall, registry or service changes
    - the web app only listens on 127.0.0.1

  Usage (from the repo folder):
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\windows\install.ps1
  Options:
    -SkipPrefetch    do not download the Whisper model now (about 3 GB)
    -NoShortcut      do not create the desktop shortcut
    -AutoStart       also start the app (in the background) when Windows signs in
    -AnthropicKey / -OpenAIKey   write these keys into .env (existing keys are kept unless given)
  Exit code 0 means every required step passed. The last line printed is a JSON summary.
#>
[CmdletBinding()]
param(
    [switch]$SkipPrefetch,
    [switch]$NoShortcut,
    [switch]$AutoStart,
    [string]$AnthropicKey = "",
    [string]$OpenAIKey = ""
)

$ErrorActionPreference = "Continue"   # native tools write progress to stderr; cmdlets below use -ErrorAction Stop
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Tools = Join-Path $env:LOCALAPPDATA "ArxClips\tools"
$DataDir = Join-Path $HOME "ArxClips"
$LogDir = Join-Path $DataDir "logs"
New-Item -ItemType Directory -Force -Path $Tools, $DataDir, $LogDir | Out-Null
$Log = Join-Path $LogDir "install.log"
$Summary = [ordered]@{ repo = $Repo; tools = $Tools; data = $DataDir; steps = [ordered]@{} }

function Say([string]$msg) {
    $line = "[{0}] {1}" -f (Get-Date -Format "HH:mm:ss"), $msg
    Write-Host $line
    Add-Content -Path $Log -Value $line -Encoding UTF8
}
function Mark([string]$step, [string]$state, [string]$detail = "") {
    $Summary.steps[$step] = [ordered]@{ state = $state; detail = $detail }
    Say ("{0,-10} {1} {2}" -f $step, $state.ToUpper(), $detail)
}
function Fetch([string]$url, [string]$dest) {
    for ($i = 1; $i -le 3; $i++) {
        try {
            Invoke-WebRequest -Uri $url -OutFile $dest -UseBasicParsing -TimeoutSec 600 -ErrorAction Stop
            return
        } catch {
            if ($i -eq 3) { throw }
            Start-Sleep -Seconds (5 * $i)
        }
    }
}
function Run([string]$exe, [string[]]$argv, [switch]$Show) {
    # Runs a native program, logs every line, returns its exit code.
    & $exe @argv 2>&1 | ForEach-Object {
        $s = "$_"
        Add-Content -Path $Log -Value $s -Encoding UTF8
        if ($Show) { Write-Host $s }
    }
    return $LASTEXITCODE
}
function Write-Utf8NoBom([string]$path, [string]$text) {
    [IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding($false)))
}

Say "Arx Clips Local install starting in $Repo"

# 1. NVIDIA driver -------------------------------------------------------------
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if (-not $smi) {
    $cand = Join-Path $env:SystemRoot "System32\nvidia-smi.exe"
    if (Test-Path $cand) { $smi = Get-Item $cand }
}
if ($smi) {
    $gpuLine = (& $smi.Source --query-gpu=name,driver_version,memory.total --format=csv,noheader 2>$null | Select-Object -First 1)
    if ($gpuLine) {
        $driver = ($gpuLine -split ",")[1].Trim()
        $major = [int]($driver -split "\.")[0]
        if ($major -ge 528) { Mark "gpu" "ok" $gpuLine } else { Mark "gpu" "warn" "$gpuLine (driver 528+ needed for CUDA 12; update the NVIDIA driver)" }
    } else { Mark "gpu" "warn" "nvidia-smi found but returned nothing" }
} else {
    Mark "gpu" "warn" "no NVIDIA driver found; the app will run on CPU"
}

# 2. uv ----------------------------------------------------------------------------
$uv = Get-Command uv -ErrorAction SilentlyContinue
if ($uv) { $UvExe = $uv.Source } else {
    $UvDir = Join-Path $Tools "uv"
    $UvExe = Join-Path $UvDir "uv.exe"
    if (-not (Test-Path $UvExe)) {
        Say "Downloading uv"
        $zip = Join-Path $env:TEMP "arxclips-uv.zip"
        Fetch "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip" $zip
        New-Item -ItemType Directory -Force -Path $UvDir | Out-Null
        Expand-Archive -Path $zip -DestinationPath $UvDir -Force -ErrorAction Stop
        Remove-Item $zip -Force
        $nested = Get-ChildItem -Path $UvDir -Recurse -Filter uv.exe | Select-Object -First 1
        if ($nested -and $nested.FullName -ne $UvExe) { Copy-Item (Join-Path $nested.DirectoryName "*.exe") $UvDir -Force }
    }
}
$uvVer = (& $UvExe --version) 2>&1
Mark "uv" "ok" "$uvVer ($UvExe)"

# 3. ffmpeg with NVENC ----------------------------------------------------------------
function Test-Ffmpeg([string]$exe) {
    if (-not $exe -or -not (Test-Path $exe)) { return $false }
    $enc = (& $exe -hide_banner -encoders 2>$null) -join "`n"
    return ($enc -match "h264_nvenc") -and ($enc -match "libx264")
}
$FfDir = Join-Path $Tools "ffmpeg"
$FfExe = Join-Path $FfDir "bin\ffmpeg.exe"
if (-not (Test-Ffmpeg $FfExe)) {
    Say "Downloading ffmpeg (BtbN GPL build: NVENC, CUDA decode, x264)"
    $zip = Join-Path $env:TEMP "arxclips-ffmpeg.zip"
    $ok = $false
    try {
        Fetch "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip" $zip
        $tmp = Join-Path $env:TEMP "arxclips-ffmpeg"
        if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
        Expand-Archive -Path $zip -DestinationPath $tmp -Force -ErrorAction Stop
        $inner = Get-ChildItem -Path $tmp -Directory | Select-Object -First 1
        if (Test-Path $FfDir) { Remove-Item $FfDir -Recurse -Force }
        Move-Item $inner.FullName $FfDir -ErrorAction Stop
        Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
        Remove-Item $zip -Force -ErrorAction SilentlyContinue
        $ok = Test-Ffmpeg $FfExe
    } catch { Say "ffmpeg download failed: $($_.Exception.Message)" }
    if (-not $ok) {
        $winget = Get-Command winget -ErrorAction SilentlyContinue
        if ($winget) {
            Say "Trying winget Gyan.FFmpeg"
            $null = Run $winget.Source @("install", "--id", "Gyan.FFmpeg", "-e", "--accept-source-agreements", "--accept-package-agreements", "--silent")
            $found = Get-ChildItem -Path (Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages") -Recurse -Filter ffmpeg.exe -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($found -and (Test-Ffmpeg $found.FullName)) {
                New-Item -ItemType Directory -Force -Path (Join-Path $FfDir "bin") | Out-Null
                Copy-Item (Join-Path $found.DirectoryName "*") (Join-Path $FfDir "bin") -Force
            }
        }
    }
}
if (Test-Ffmpeg $FfExe) {
    $ffVer = ((& $FfExe -hide_banner -version) | Select-Object -First 1)
    Mark "ffmpeg" "ok" $ffVer
} else {
    Mark "ffmpeg" "fail" "no ffmpeg with h264_nvenc and libx264"
}

# 4. Deno (yt-dlp needs a JavaScript runtime for YouTube) ------------------------------
$DenoDir = Join-Path $Tools "deno"
$DenoExe = Join-Path $DenoDir "deno.exe"
if (-not (Test-Path $DenoExe)) {
    $sys = Get-Command deno -ErrorAction SilentlyContinue
    if ($sys) {
        New-Item -ItemType Directory -Force -Path $DenoDir | Out-Null
        Copy-Item $sys.Source $DenoExe -Force
    } else {
        Say "Downloading Deno"
        $zip = Join-Path $env:TEMP "arxclips-deno.zip"
        try {
            Fetch "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip" $zip
            New-Item -ItemType Directory -Force -Path $DenoDir | Out-Null
            Expand-Archive -Path $zip -DestinationPath $DenoDir -Force -ErrorAction Stop
            Remove-Item $zip -Force
        } catch { Say "Deno download failed: $($_.Exception.Message)" }
    }
}
if (Test-Path $DenoExe) { Mark "deno" "ok" ((& $DenoExe --version) | Select-Object -First 1) }
else { Mark "deno" "warn" "missing; YouTube links may fail, files and Twitch/Kick still work" }

# 5. .env ----------------------------------------------------------------------------
$EnvPath = Join-Path $Repo ".env"
$envMap = [ordered]@{}
$template = Join-Path $Repo ".env.example"
foreach ($src in @($template, $EnvPath)) {
    if (Test-Path $src) {
        foreach ($line in Get-Content $src -Encoding UTF8) {
            $t = $line.Trim().TrimStart([char]0xFEFF)
            if ($t -eq "" -or $t.StartsWith("#") -or -not $t.Contains("=")) { continue }
            $k, $v = $t.Split("=", 2)
            $envMap[$k.Trim()] = $v.Trim()
        }
    }
}
foreach ($pair in @(@("ANTHROPIC_API_KEY", $AnthropicKey), @("OPENAI_API_KEY", $OpenAIKey))) {
    if ($pair[1]) { $envMap[$pair[0]] = $pair[1].Trim() }
}
foreach ($k in @("ANTHROPIC_API_KEY", "OPENAI_API_KEY")) {
    if (-not $envMap.Contains($k) -or -not $envMap[$k]) {
        $fromEnv = [Environment]::GetEnvironmentVariable($k, "User")
        if ($fromEnv) { $envMap[$k] = $fromEnv }
    }
}
$envMap["ARXCLIPS_TOOLS_DIR"] = $Tools
$body = "# Arx Clips Local settings. Written by install.ps1; keys you add here are kept on reinstall.`r`n"
foreach ($k in $envMap.Keys) { $body += "$k=$($envMap[$k])`r`n" }
Write-Utf8NoBom $EnvPath $body
$hasA = [bool]$envMap["ANTHROPIC_API_KEY"]; $hasO = [bool]$envMap["OPENAI_API_KEY"]
Mark "env" "ok" ("anthropic key: {0}, openai key: {1}" -f $hasA, $hasO)

# 6. Python 3.12 + app ---------------------------------------------------------------
Push-Location $Repo
try {
    $env:UV_PYTHON_PREFERENCE = "only-managed"
    Say "Installing Python 3.12 and the app's packages (first run downloads about 1.5 GB)"
    $code = Run $UvExe @("python", "install", "3.12")
    if ($code -ne 0) { throw "uv python install failed (see $Log)" }
    $syncArgs = @("sync", "--no-dev", "--python", "3.12")
    if (Test-Path (Join-Path $Repo "uv.lock")) { $syncArgs = @("sync", "--frozen", "--no-dev", "--python", "3.12") }
    $code = Run $UvExe $syncArgs
    if ($code -ne 0) { throw "uv sync failed (see $Log)" }
    $App = Join-Path $Repo ".venv\Scripts\arxclips.exe"
    if (-not (Test-Path $App)) { throw "arxclips.exe was not created" }
    Mark "python" "ok" ((& (Join-Path $Repo ".venv\Scripts\python.exe") --version) 2>&1)
} catch {
    Mark "python" "fail" $_.Exception.Message
} finally { Pop-Location }

# 7. Whisper model ---------------------------------------------------------------------
$App = Join-Path $Repo ".venv\Scripts\arxclips.exe"
if ((Test-Path $App) -and -not $SkipPrefetch) {
    Say "Downloading the Whisper model (one time, about 3 GB)"
    $code = Run $App @("prefetch") -Show
    if ($code -eq 0) { Mark "whisper" "ok" "large-v3 cached" } else { Mark "whisper" "warn" "prefetch failed; it will download on the first job" }
} elseif ($SkipPrefetch) { Mark "whisper" "skip" "downloads on the first job" }

# 8. Launcher -------------------------------------------------------------------------------
$Vbs = Join-Path $Repo "scripts\windows\ArxClips.vbs"
function New-Shortcut([string]$path, [string]$arguments) {
    $sh = New-Object -ComObject WScript.Shell
    $lnk = $sh.CreateShortcut($path)
    $lnk.TargetPath = Join-Path $env:SystemRoot "System32\wscript.exe"
    $lnk.Arguments = "`"$Vbs`" $arguments".Trim()
    $lnk.WorkingDirectory = $Repo
    $ico = Join-Path $Repo "arxclips\web\icon.ico"
    if (Test-Path $ico) { $lnk.IconLocation = $ico } else { $lnk.IconLocation = "$env:SystemRoot\System32\imageres.dll,18" }
    $lnk.Description = "Arx Clips Local"
    $lnk.Save()
}
if (-not $NoShortcut) {
    $desk = [Environment]::GetFolderPath("Desktop")
    New-Shortcut (Join-Path $desk "Arx Clips.lnk") ""
    Mark "shortcut" "ok" (Join-Path $desk "Arx Clips.lnk")
}
$startup = Join-Path ([Environment]::GetFolderPath("Startup")) "Arx Clips (background).lnk"
if ($AutoStart) {
    New-Shortcut $startup "/background"
    Mark "autostart" "ok" $startup
} elseif (Test-Path $startup) {
    Mark "autostart" "ok" "already set up earlier (left as is)"
}

$failed = @($Summary.steps.Keys | Where-Object { $Summary.steps[$_].state -eq "fail" })
$Summary["result"] = $(if ($failed.Count -eq 0) { "PASS" } else { "FAIL" })
Say "Install $($Summary.result). Log: $Log"
Write-Host ($Summary | ConvertTo-Json -Depth 5 -Compress)
if ($failed.Count -eq 0) { exit 0 } else { exit 1 }

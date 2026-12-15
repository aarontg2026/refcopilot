# RefCoPilot installer for Windows.
# Installs: the VST3 plugin, the Ableton Remote Script, and the analysis engine (Python venv).
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
function Step($msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }

# 1. VST3 plugin -> system VST3 folder (needs admin)
Step "Installing the VST3 plugin"
$vst3Dir = Join-Path $env:CommonProgramFiles "VST3"
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host "Asking for administrator rights to copy into $vst3Dir ..."
    $cmd = "New-Item -ItemType Directory -Force -Path '$vst3Dir' | Out-Null; " +
           "if (Test-Path '$vst3Dir\RefCoPilot.vst3') { Remove-Item '$vst3Dir\RefCoPilot.vst3' -Recurse -Force }; " +
           "Copy-Item '$here\RefCoPilot.vst3' '$vst3Dir' -Recurse"
    Start-Process powershell -Verb RunAs -Wait -ArgumentList "-NoProfile", "-Command", $cmd
} else {
    New-Item -ItemType Directory -Force -Path $vst3Dir | Out-Null
    if (Test-Path "$vst3Dir\RefCoPilot.vst3") { Remove-Item "$vst3Dir\RefCoPilot.vst3" -Recurse -Force }
    Copy-Item "$here\RefCoPilot.vst3" $vst3Dir -Recurse
}
if (Test-Path "$vst3Dir\RefCoPilot.vst3") { Write-Host "Plugin installed to $vst3Dir" }
else { Write-Warning "Plugin wasn't copied. Copy RefCoPilot.vst3 to $vst3Dir yourself." }

# 2. Ableton Remote Script -> User Library (Documents may be redirected to OneDrive; ask Windows)
Step "Installing the Ableton Remote Script"
$docs = [Environment]::GetFolderPath("MyDocuments")
$scripts = Join-Path $docs "Ableton\User Library\Remote Scripts"
New-Item -ItemType Directory -Force -Path $scripts | Out-Null
if (Test-Path "$scripts\RefCoPilot") { Remove-Item "$scripts\RefCoPilot" -Recurse -Force }
Copy-Item "$here\RemoteScript\RefCoPilot" $scripts -Recurse
Write-Host "Remote Script installed to $scripts\RefCoPilot"

# 3. Engine -> %LOCALAPPDATA%\RefCoPilot with its own Python environment
Step "Installing the analysis engine"
$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) {
    Write-Warning "Python isn't installed. Install Python 3.12 from python.org (tick 'Add python.exe to PATH'), then run this installer again."
    exit 1
}
$engineHome = Join-Path $env:LOCALAPPDATA "RefCoPilot"
New-Item -ItemType Directory -Force -Path $engineHome | Out-Null
if (Test-Path "$engineHome\engine") { Remove-Item "$engineHome\engine" -Recurse -Force }
Copy-Item "$here\engine" $engineHome -Recurse
if (-not (Test-Path "$engineHome\venv")) { & py -3 -m venv "$engineHome\venv" }
& "$engineHome\venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
& "$engineHome\venv\Scripts\pip.exe" install -e "$engineHome\engine" --quiet
if ($LASTEXITCODE -ne 0) { Write-Warning "Engine install failed (see messages above)."; exit 1 }
Write-Host "Engine installed to $engineHome"

Step "Done"
Write-Host @"
Next:
 1. Double-click 'Start RefCoPilot Engine.bat' (leave the window open while you work).
 2. Open (or restart) Ableton Live.
 3. Settings > Link, Tempo & MIDI > Control Surface: choose RefCoPilot (Input/Output: None).
 4. Settings > Plug-Ins: turn on 'Use VST3 Plug-In System Folders' and press Rescan.
 5. Drop RefCoPilot on an audio track.
Optional, better analysis (downloads ~2 GB):  $engineHome\venv\Scripts\pip install demucs
"@

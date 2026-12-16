# RefCoPilot installer for Windows.
# Installs: the VST3 plugin, the Ableton Remote Script, and the analysis engine (Python venv).
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
function Step($msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }

# Windows locks a plugin while Live has it loaded, so it can't be replaced then.
while (Get-Process -Name "Ableton Live*" -ErrorAction SilentlyContinue) {
    Write-Host "Ableton Live is open. Please close it (save your Set first), then press Enter to continue." -ForegroundColor Yellow
    [void](Read-Host)
}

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

# 2. Ableton Remote Script -> every User Library Live might be using.
# Live keeps its User Library location in %APPDATA%\Ableton\Live <version>\Preferences\Library.cfg,
# and it often differs from Windows' Documents folder (OneDrive, a moved library...).
Step "Installing the Ableton Remote Script"
$libraries = New-Object System.Collections.Generic.List[string]
$cfgs = Get-ChildItem (Join-Path $env:APPDATA "Ableton") -Filter "Library.cfg" -Recurse -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending
foreach ($cfg in $cfgs) {
    $text = Get-Content $cfg.FullName -Raw -ErrorAction SilentlyContinue
    if (-not $text) { continue }
    $block = [regex]::Match($text, "(?s)<UserLibrary>.*?</UserLibrary>").Value
    $path = [regex]::Match($block, '<ProjectPath Value="([^"]+)"').Groups[1].Value
    $name = [regex]::Match($block, '<ProjectName Value="([^"]+)"').Groups[1].Value
    if ($path -and $name) {
        $lib = Join-Path $path $name
        if ((Test-Path $lib) -and -not $libraries.Contains($lib)) { $libraries.Add($lib) }
    }
}
$defaultLib = Join-Path ([Environment]::GetFolderPath("MyDocuments")) "Ableton\User Library"
if (-not $libraries.Contains($defaultLib)) { $libraries.Add($defaultLib) }
foreach ($lib in $libraries) {
    $scripts = Join-Path $lib "Remote Scripts"
    New-Item -ItemType Directory -Force -Path $scripts | Out-Null
    if (Test-Path "$scripts\RefCoPilot") { Remove-Item "$scripts\RefCoPilot" -Recurse -Force }
    Copy-Item "$here\RemoteScript\RefCoPilot" $scripts -Recurse
    Write-Host "Remote Script installed to $scripts\RefCoPilot"
}
Write-Host "If RefCoPilot isn't listed in Live, check Settings > Library > Location of User Library and"
Write-Host "copy the RefCoPilot folder into that location's 'Remote Scripts' folder."

# 3. Engine -> %LOCALAPPDATA%\RefCoPilot with its own Python environment
Step "Installing the analysis engine"
function Find-Python312 {
    # The "py" launcher comes with every python.org / winget install of Python.
    # Windows PowerShell 5.1 turns a native program's error output into a terminating error
    # when ErrorActionPreference is Stop, so relax it while probing.
    $saved = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $launcher = Get-Command py -ErrorAction SilentlyContinue
        if ($launcher) {
            & $launcher.Source -3.12 -c "import sys" 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) { return @($launcher.Source, "-3.12") }
        }
        return $null
    } finally {
        $ErrorActionPreference = $saved
    }
}
function Update-PathFromRegistry {
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$machine;$user"
}

$python = Find-Python312
if (-not $python) {
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $winget) {
        Write-Warning "Couldn't install Python automatically (winget isn't available). Install Python 3.12 from https://www.python.org/downloads/windows/ and run this installer again."
        exit 1
    }
    Write-Host "Python 3.12 isn't installed yet. Installing it with winget (this can take a few minutes)..."
    $ErrorActionPreference = "Continue"
    & winget install --id Python.Python.3.12 --exact --silent --accept-package-agreements --accept-source-agreements
    $ErrorActionPreference = "Stop"
    Update-PathFromRegistry
    $python = Find-Python312
    if (-not $python) {
        Write-Warning "Python was installed, but this window can't see it yet. Close this window and double-click 'Install RefCoPilot.bat' again."
        exit 1
    }
}
Write-Host "Using Python 3.12"
$engineHome = Join-Path $env:LOCALAPPDATA "RefCoPilot"
New-Item -ItemType Directory -Force -Path $engineHome | Out-Null
if (Test-Path "$engineHome\engine") { Remove-Item "$engineHome\engine" -Recurse -Force }
Copy-Item "$here\engine" $engineHome -Recurse
if (-not (Test-Path "$engineHome\venv")) { & $python[0] $python[1] -m venv "$engineHome\venv" }
Write-Host "Downloading the engine's libraries (about 400 MB). This can take 5-10 minutes;"
Write-Host "the progress bars below show it's working. Please leave this window open."
& "$engineHome\venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
& "$engineHome\venv\Scripts\pip.exe" install -e "$engineHome\engine" --progress-bar on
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

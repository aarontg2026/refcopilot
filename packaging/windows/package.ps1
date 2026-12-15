# Collects the built plugin, Remote Script, engine and installer into dist/RefCoPilot-Windows.
$ErrorActionPreference = "Stop"
$root = Resolve-Path "$PSScriptRoot/../.."
$out = Join-Path $root "dist/RefCoPilot-Windows"
if (Test-Path $out) { Remove-Item $out -Recurse -Force }
New-Item -ItemType Directory -Path $out | Out-Null

$artefacts = Join-Path $root "plugin/build/RefCoPilot_artefacts/Release"
Copy-Item (Join-Path $artefacts "VST3/RefCoPilot.vst3") $out -Recurse
Copy-Item (Join-Path $artefacts "Standalone/RefCoPilot.exe") $out
New-Item -ItemType Directory -Path (Join-Path $out "RemoteScript") | Out-Null
Copy-Item (Join-Path $root "ableton/RefCoPilot") (Join-Path $out "RemoteScript") -Recurse

New-Item -ItemType Directory -Path (Join-Path $out "engine") | Out-Null
Copy-Item (Join-Path $root "engine/refcopilot") (Join-Path $out "engine") -Recurse
Copy-Item (Join-Path $root "engine/pyproject.toml") (Join-Path $out "engine")
Get-ChildItem $out -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

Copy-Item (Join-Path $PSScriptRoot "install.ps1") $out
Copy-Item (Join-Path $PSScriptRoot "Install RefCoPilot.bat") $out
Copy-Item (Join-Path $PSScriptRoot "Start RefCoPilot Engine.bat") $out
Copy-Item (Join-Path $PSScriptRoot "README.txt") $out
Write-Host "Packaged to $out"

@echo off
title RefCoPilot engine
set "ENGINE=%LOCALAPPDATA%\RefCoPilot\venv\Scripts\refcopilot.exe"
if not exist "%ENGINE%" (
  echo The engine isn't installed yet. Run "Install RefCoPilot.bat" first.
  pause
  exit /b 1
)
echo RefCoPilot engine is running. Leave this window open while you use the plugin.
"%ENGINE%" serve
pause

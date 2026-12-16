@echo off
title RefCoPilot engine
set "ENGINE=%LOCALAPPDATA%\RefCoPilot\venv\Scripts\refcopilot.exe"
if not exist "%ENGINE%" (
  echo The engine isn't installed yet. Run "Install RefCoPilot.bat" first.
  pause
  exit /b 1
)
echo Checking for downloader updates (keeps YouTube/SoundCloud links working)...
"%LOCALAPPDATA%\RefCoPilot\venv\Scripts\python.exe" -m pip install --upgrade --quiet --disable-pip-version-check "yt-dlp[default,deno]" >nul 2>&1
echo.
echo RefCoPilot engine is running. Leave this window open while you use the plugin.
"%ENGINE%" serve
pause

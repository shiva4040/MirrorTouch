@echo off
title MirrorTouch - Fix Mobile Hotspot

net session >nul 2>&1
if %errorLevel% neq 0 (
    echo Requesting Administrator permissions...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

for %%I in ("%~dp0..") do set "SERVER_DIR=%%~fI"

echo Restarting Windows Hotspot and ICS services...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Restart-Service SharedAccess -Force -ErrorAction SilentlyContinue; Restart-Service icssvc -Force -ErrorAction SilentlyContinue; Start-Sleep -Seconds 2"

echo Enabling Mobile Hotspot on 2.4 GHz...
powershell -NoProfile -ExecutionPolicy Bypass -File "%SERVER_DIR%\ensure_hotspot.ps1"

echo.
echo Done. Now connect your phone to the hotspot.
pause

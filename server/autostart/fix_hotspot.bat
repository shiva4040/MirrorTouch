@echo off
setlocal
title MirrorTouch - Fix Mobile Hotspot

set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" set "PS=powershell.exe"
set "REG=%SystemRoot%\System32\reg.exe"
set "SC=%SystemRoot%\System32\sc.exe"

net session >nul 2>&1
if %errorLevel% neq 0 (
    echo Requesting Administrator permissions...
    "%PS%" -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath $env:ComSpec -ArgumentList '/c','\"%~f0\"' -Verb RunAs"
    exit /b
)

for %%I in ("%~dp0..") do set "SERVER_DIR=%%~fI"

echo Disabling hotspot idle timeout and restarting services...
"%REG%" add "HKLM\SYSTEM\CurrentControlSet\Services\icssvc\Settings" /v PeerlessTimeoutEnabled /t REG_DWORD /d 0 /f >nul 2>&1
"%SC%" config icssvc start= auto >nul 2>&1
"%SC%" config SharedAccess start= auto >nul 2>&1
"%PS%" -NoProfile -ExecutionPolicy Bypass -Command "Restart-Service SharedAccess -Force -ErrorAction SilentlyContinue; Restart-Service icssvc -Force -ErrorAction SilentlyContinue; Start-Sleep -Seconds 2"

echo Enabling Mobile Hotspot on 2.4 GHz...
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%SERVER_DIR%\ensure_hotspot.ps1"

echo.
echo Done. Now connect your phone/tablet to the hotspot.
pause

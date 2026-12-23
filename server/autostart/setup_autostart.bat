@echo off
setlocal
title MirrorTouch - Setup Auto-Start (Admin)

set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" set "PS=powershell.exe"

:: Request Administrator privileges once to register the Scheduled Task
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo Requesting Administrator permissions - one-time setup...
    "%PS%" -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath $env:ComSpec -ArgumentList '/c','\"%~f0\"' -Verb RunAs"
    exit /b
)

set "TASK_NAME=MirrorTouchServer"
for %%I in ("%~dp0..") do set "SERVER_DIR=%%~fI"
set "REG_PS=%~dp0register_task.ps1"

if not exist "%REG_PS%" (
    echo ERROR: register_task.ps1 not found at "%REG_PS%"!
    pause
    exit /b 1
)

echo Creating scheduled task "%TASK_NAME%"...
echo.
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%REG_PS%" -ServerDir "%SERVER_DIR%" -TaskName "%TASK_NAME%"

if %errorLevel% equ 0 (
    echo.
    echo SUCCESS! MirrorTouch Server is now registered to auto-start in Admin mode
    echo silently in the background every time you log in to Windows.
    echo It has also been started right now.
    echo.
    echo To disable auto-start later, run remove_autostart.bat.
) else (
    echo.
    echo ERROR: Failed to register the scheduled task.
)

echo.
pause

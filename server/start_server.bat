@echo off
setlocal
title MirrorTouch Server

set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" set "PS=powershell.exe"

:: Request Administrator privileges automatically via standard Windows UAC
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo Requesting Administrator permissions...
    "%PS%" -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath $env:ComSpec -ArgumentList '/c','\"%~f0\"' -Verb RunAs"
    exit /b
)

cd /d "%~dp0"
echo Starting MirrorTouch Server (Administrator Mode)...
echo (Press Ctrl+C anytime to stop)
echo.

:: Find a real python.exe (skip WindowsApps stub)
set "PYTHON_EXE="
for /f "usebackq delims=" %%I in (`""%PS%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0autostart\find_python.ps1""`) do (
    set "PYTHON_EXE=%%I"
)

if "%PYTHON_EXE%"=="" (
    echo ERROR: Python 3 not found! Run Install_MirrorTouch.bat first.
    pause
    exit /b 1
)

"%PYTHON_EXE%" -u server.py
echo.
echo MirrorTouch Server stopped.
pause

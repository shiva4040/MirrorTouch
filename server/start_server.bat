@echo off
title MirrorTouch Server

:: Request Administrator privileges automatically via standard Windows UAC
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo Requesting Administrator permissions...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

cd /d "%~dp0"
echo Starting MirrorTouch Server (Administrator Mode)...
echo (Press Ctrl+C anytime to stop)
echo.
python -u server.py
echo.
echo MirrorTouch Server stopped.
pause

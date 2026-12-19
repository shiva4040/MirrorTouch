@echo off
title MirrorTouch Server
cd /d "%~dp0"
echo Starting MirrorTouch Server...
echo (Press Ctrl+C anytime to stop)
echo.
python -u server.py
echo.
echo MirrorTouch Server stopped.
pause

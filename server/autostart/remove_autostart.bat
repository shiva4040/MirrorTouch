@echo off
setlocal
title MirrorTouch - Remove Auto-Start

set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" set "PS=powershell.exe"

:: Request Administrator privileges to remove the Scheduled Task
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo Requesting Administrator permissions...
    "%PS%" -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath $env:ComSpec -ArgumentList '/c','\"%~f0\"' -Verb RunAs"
    exit /b
)

set "TASK_NAME=MirrorTouchServer"

echo Stopping and removing scheduled task "%TASK_NAME%"...
"%PS%" -NoProfile -ExecutionPolicy Bypass -Command "Stop-ScheduledTask -TaskName $env:TASK_NAME -ErrorAction SilentlyContinue; Unregister-ScheduledTask -TaskName $env:TASK_NAME -Confirm:$false -ErrorAction SilentlyContinue"

if %errorLevel% equ 0 (
    echo.
    echo DONE! Auto-start task "%TASK_NAME%" has been removed.
) else (
    echo.
    echo Could not remove "%TASK_NAME%" - it may not exist.
)

echo.
pause

@echo off
title MirrorTouch - Setup Auto-Start (Admin)

:: Request Administrator privileges once to register the Scheduled Task
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo Requesting Administrator permissions - one-time setup...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

set "TASK_NAME=MirrorTouchServer"
for %%I in ("%~dp0..") do set "SERVER_DIR=%%~fI"
set "PYTHONW=C:\Python314\pythonw.exe"
set "SCRIPT=%SERVER_DIR%\server.py"

if not exist "%PYTHONW%" (
    for /f "delims=" %%I in ('where pythonw 2^>nul') do (
        set "PYTHONW=%%I"
        goto :found_pythonw
    )
)
:found_pythonw

if not exist "%PYTHONW%" (
    echo ERROR: pythonw.exe not found!
    pause
    exit /b 1
)

if not exist "%SCRIPT%" (
    echo ERROR: server.py not found in "%SERVER_DIR%"!
    pause
    exit /b 1
)

echo Creating scheduled task "%TASK_NAME%"...
echo   Pythonw : %PYTHONW%
echo   Script  : %SCRIPT%
echo   WorkDir : %SERVER_DIR%
echo.

powershell -NoProfile -ExecutionPolicy Bypass -Command "$q=[char]34; $action = New-ScheduledTaskAction -Execute $env:PYTHONW -Argument ($q + $env:SCRIPT + $q) -WorkingDirectory $env:SERVER_DIR; $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; $principal = New-ScheduledTaskPrincipal -UserId ($env:USERDOMAIN + '\' + $env:USERNAME) -LogonType Interactive -RunLevel Highest; $settings = New-ScheduledTaskSettingsSet -Hidden -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew; Register-ScheduledTask -TaskName $env:TASK_NAME -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null; Stop-ScheduledTask -TaskName $env:TASK_NAME -ErrorAction SilentlyContinue; Start-Sleep -Seconds 1; Start-ScheduledTask -TaskName $env:TASK_NAME"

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

@echo off
setlocal EnableDelayedExpansion
title MirrorTouch - One-Click Setup & Auto-Start Installer

:: 1. Request Administrator privileges automatically
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo Requesting Administrator permissions...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"
set "SERVER_DIR=%ROOT_DIR%\server"
set "SCRIPT=%SERVER_DIR%\server.py"
set "TASK_NAME=MirrorTouchServer"

echo ================================================================
echo   MirrorTouch - All-in-One Setup, Hotspot Fix ^& Auto-Start
echo ================================================================
echo.

:: 2. Ensure Python 3 is installed
echo [1/6] Checking Python...
set "PYTHON_EXE="
for /f "delims=" %%I in ('where python 2^>nul') do (
    set "PYTHON_EXE=%%I"
    goto :found_python
)
:found_python
if "%PYTHON_EXE%"=="" (
    echo   Python not found. Installing Python 3.12 via winget...
    winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
    for /f "delims=" %%I in ('powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')"') do set "PATH=%%I"
    for /f "delims=" %%I in ('where python 2^>nul') do (
        set "PYTHON_EXE=%%I"
        goto :found_python2
    )
)
:found_python2
if "%PYTHON_EXE%"=="" (
    if exist "C:\Python314\python.exe" set "PYTHON_EXE=C:\Python314\python.exe"
)
if "%PYTHON_EXE%"=="" (
    echo   ERROR: Could not find or install Python. Install Python 3 and re-run.
    pause
    exit /b 1
)
echo   OK: %PYTHON_EXE%

:: Locate pythonw.exe next to python.exe
set "PYTHONW="
for %%I in ("%PYTHON_EXE%") do (
    if exist "%%~dpIpythonw.exe" set "PYTHONW=%%~dpIpythonw.exe"
)
if "%PYTHONW%"=="" (
    for /f "delims=" %%I in ('where pythonw 2^>nul') do (
        set "PYTHONW=%%I"
        goto :found_pythonw
    )
)
:found_pythonw
if "%PYTHONW%"=="" set "PYTHONW=%PYTHON_EXE%"

:: 3. Install required Python packages
echo [2/6] Installing required Python package (pyaudiowpatch)...
"%PYTHON_EXE%" -m pip install --upgrade pip --quiet
"%PYTHON_EXE%" -m pip install --upgrade pyaudiowpatch --quiet
if %errorLevel% neq 0 (
    echo   WARNING: pyaudiowpatch install failed. Audio/Mic may not work.
) else (
    echo   OK: pyaudiowpatch ready.
)

:: 4. Ensure FFmpeg is installed
echo [3/6] Checking FFmpeg...
where ffmpeg >nul 2>&1
if %errorLevel% neq 0 (
    echo   FFmpeg not found. Installing FFmpeg via winget...
    winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
    for /f "delims=" %%I in ('powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')"') do set "PATH=%%I"
)
where ffmpeg >nul 2>&1
if %errorLevel% equ 0 (
    echo   OK: FFmpeg ready.
) else (
    echo   WARNING: FFmpeg not found in PATH yet. Reboot or add FFmpeg to PATH.
)

:: 5. Check virtual audio cables & SoundVolumeView
echo [4/6] Checking Audio Tools ^& Virtual Cables...
if exist "%SERVER_DIR%\tools\SoundVolumeView.exe" (
    echo   OK: SoundVolumeView.exe present.
) else (
    echo   WARNING: Missing server\tools\SoundVolumeView.exe
)
powershell -NoProfile -Command "$d = (Get-CimInstance Win32_SoundDevice | Select-Object -ExpandProperty Name) -join '|'; if ($d -notmatch 'Hi-Fi Cable') { Write-Host '   WARNING: VB-Audio Hi-Fi Cable not detected (needed for Tablet Mic).' } else { Write-Host '   OK: VB-Audio Hi-Fi Cable detected.' }; if ($d -notmatch 'AudioRelay|Virtual Speakers') { Write-Host '   WARNING: Virtual Speakers for AudioRelay not detected (needed for PC Audio loopback).' } else { Write-Host '   OK: Virtual Speakers detected.' }"

:: 6. Add Windows Firewall rules & Fix/Enable Mobile Hotspot (stays ON even with no device)
echo [5/6] Configuring Firewall ^& Fixing Windows Mobile Hotspot...
netsh advfirewall firewall delete rule name="MirrorTouch Server TCP" >nul 2>&1
netsh advfirewall firewall delete rule name="MirrorTouch Server UDP" >nul 2>&1
netsh advfirewall firewall add rule name="MirrorTouch Server TCP" dir=in action=allow protocol=TCP localport=9994,9995,9996,9998,9999 >nul
netsh advfirewall firewall add rule name="MirrorTouch Server UDP" dir=in action=allow protocol=UDP localport=9997 >nul
echo   OK: Firewall rules added (TCP 9994-9999, UDP 9997).

:: Disable Windows Mobile Hotspot idle auto-turn-off (PeerlessTimeoutEnabled = 0)
reg add "HKLM\SYSTEM\CurrentControlSet\Services\icssvc\Settings" /v PeerlessTimeoutEnabled /t REG_DWORD /d 0 /f >nul 2>&1
sc config icssvc start= auto >nul 2>&1
sc config SharedAccess start= auto >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command "Restart-Service SharedAccess -Force -ErrorAction SilentlyContinue; Restart-Service icssvc -Force -ErrorAction SilentlyContinue; Start-Sleep -Seconds 2"
powershell -NoProfile -ExecutionPolicy Bypass -File "%SERVER_DIR%\ensure_hotspot.ps1"

:: 7. Register & start silent Admin Auto-Start Scheduled Task
echo [6/6] Registering ^& starting MirrorTouchServer auto-start task...
if not exist "%SCRIPT%" (
    echo   ERROR: server.py not found at "%SCRIPT%"
    pause
    exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$q=[char]34; $action = New-ScheduledTaskAction -Execute $env:PYTHONW -Argument ($q + $env:SCRIPT + $q) -WorkingDirectory $env:SERVER_DIR; $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; $principal = New-ScheduledTaskPrincipal -UserId ($env:USERDOMAIN + '\' + $env:USERNAME) -LogonType Interactive -RunLevel Highest; $settings = New-ScheduledTaskSettingsSet -Hidden -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew; Register-ScheduledTask -TaskName $env:TASK_NAME -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null; Stop-ScheduledTask -TaskName $env:TASK_NAME -ErrorAction SilentlyContinue; Start-Sleep -Seconds 1; Start-ScheduledTask -TaskName $env:TASK_NAME"

if %errorLevel% equ 0 (
    echo.
    echo ================================================================
    echo   SUCCESS! MirrorTouch is fully installed, hotspot is fixed,
    echo   and MirrorTouchServer is running silently in Admin mode!
    echo ================================================================
) else (
    echo.
    echo   ERROR: Failed to register MirrorTouchServer scheduled task.
)

echo.
pause

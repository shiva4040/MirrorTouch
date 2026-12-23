@echo off
setlocal
title MirrorTouch - One-Click Setup and Auto-Start Installer

:: Resolve absolute Windows system tool paths so missing/broken PATH never breaks setup
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" set "PS=powershell.exe"
set "NETSH=%SystemRoot%\System32\netsh.exe"
set "REG=%SystemRoot%\System32\reg.exe"
set "SC=%SystemRoot%\System32\sc.exe"

:: 1. Request Administrator privileges automatically
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo Requesting Administrator permissions...
    "%PS%" -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath $env:ComSpec -ArgumentList '/c','\"%~f0\"' -Verb RunAs"
    exit /b
)

set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"
set "SERVER_DIR=%ROOT_DIR%\server"
set "SCRIPT=%SERVER_DIR%\server.py"
set "REG_PS=%SERVER_DIR%\autostart\register_task.ps1"
set "TASK_NAME=MirrorTouchServer"

echo ================================================================
echo   MirrorTouch - All-in-One Setup, Hotspot Fix ^& Auto-Start
echo ================================================================
echo   Folder: %ROOT_DIR%
echo.

:: Helper: always keep System32 and PowerShell in PATH
set "PATH=%SystemRoot%\System32;%SystemRoot%;%SystemRoot%\System32\Wbem;%SystemRoot%\System32\WindowsPowerShell\v1.0;%PATH%"

:: 2. Ensure real Python 3 is installed (ignore Microsoft Store WindowsApps stub)
echo [1/6] Checking Python...
call :find_python
if "%PYTHON_EXE%"=="" (
    echo   Python not found. Installing Python 3.12 via winget...
    where winget >nul 2>&1
    if %errorLevel% equ 0 (
        winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
        call :refresh_path
        call :find_python
    ) else (
        echo   ERROR: winget not found. Please install Python 3 from https://www.python.org/downloads/
        pause
        exit /b 1
    )
)
if "%PYTHON_EXE%"=="" (
    echo   ERROR: Could not find or install real Python 3.
    echo   Install Python 3 from python.org (check "Add Python to PATH") and re-run.
    pause
    exit /b 1
)
echo   OK: %PYTHON_EXE%

:: Locate pythonw.exe next to python.exe
set "PYTHONW="
for %%I in ("%PYTHON_EXE%") do (
    if exist "%%~dpIpythonw.exe" set "PYTHONW=%%~dpIpythonw.exe"
)
if "%PYTHONW%"=="" set "PYTHONW=%PYTHON_EXE%"

:: 3. Install required Python packages
echo [2/6] Installing required Python package (pyaudiowpatch)...
"%PYTHON_EXE%" -m pip install --upgrade pip --quiet >nul 2>&1
"%PYTHON_EXE%" -m pip install --upgrade pyaudiowpatch --quiet
if %errorLevel% neq 0 (
    echo   WARNING: pyaudiowpatch install failed. Audio/Mic may not work until installed.
) else (
    echo   OK: pyaudiowpatch ready.
)

:: 4. Ensure FFmpeg is installed
echo [3/6] Checking FFmpeg...
where ffmpeg >nul 2>&1
if %errorLevel% neq 0 (
    echo   FFmpeg not found. Installing FFmpeg via winget...
    where winget >nul 2>&1
    if %errorLevel% equ 0 (
        winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
        call :refresh_path
    )
)
where ffmpeg >nul 2>&1
if %errorLevel% equ 0 (
    echo   OK: FFmpeg ready.
) else (
    echo   WARNING: FFmpeg not found in PATH yet. Reboot PC after install if needed.
)

:: 5. Check virtual audio cables & SoundVolumeView
echo [4/6] Checking Audio Tools ^& Virtual Cables...
if exist "%SERVER_DIR%\tools\SoundVolumeView.exe" (
    echo   OK: SoundVolumeView.exe present.
) else (
    echo   WARNING: Missing server\tools\SoundVolumeView.exe
)
"%PS%" -NoProfile -Command "$d = (Get-CimInstance Win32_SoundDevice | Select-Object -ExpandProperty Name) -join '|'; if ($d -notmatch 'Hi-Fi Cable') { Write-Host '   WARNING: VB-Audio Hi-Fi Cable not detected (needed for Tablet Mic).' } else { Write-Host '   OK: VB-Audio Hi-Fi Cable detected.' }; if ($d -notmatch 'AudioRelay|Virtual Speakers') { Write-Host '   WARNING: Virtual Speakers for AudioRelay not detected (needed for PC Audio loopback).' } else { Write-Host '   OK: Virtual Speakers detected.' }"

:: 6. Add Windows Firewall rules & Fix/Enable Mobile Hotspot (stays ON even with no device)
echo [5/6] Configuring Firewall ^& Fixing Windows Mobile Hotspot...
"%NETSH%" advfirewall firewall delete rule name="MirrorTouch Server TCP" >nul 2>&1
"%NETSH%" advfirewall firewall delete rule name="MirrorTouch Server UDP" >nul 2>&1
"%NETSH%" advfirewall firewall add rule name="MirrorTouch Server TCP" dir=in action=allow protocol=TCP localport=9994,9995,9996,9998,9999 >nul
"%NETSH%" advfirewall firewall add rule name="MirrorTouch Server UDP" dir=in action=allow protocol=UDP localport=9997 >nul
echo   OK: Firewall rules added (TCP 9994-9999, UDP 9997).

:: Disable Windows Mobile Hotspot idle auto-turn-off (PeerlessTimeoutEnabled = 0)
"%REG%" add "HKLM\SYSTEM\CurrentControlSet\Services\icssvc\Settings" /v PeerlessTimeoutEnabled /t REG_DWORD /d 0 /f >nul 2>&1
"%SC%" config icssvc start= auto >nul 2>&1
"%SC%" config SharedAccess start= auto >nul 2>&1
"%PS%" -NoProfile -ExecutionPolicy Bypass -Command "Restart-Service SharedAccess -Force -ErrorAction SilentlyContinue; Restart-Service icssvc -Force -ErrorAction SilentlyContinue; Start-Sleep -Seconds 2"
if exist "%SERVER_DIR%\ensure_hotspot.ps1" (
    "%PS%" -NoProfile -ExecutionPolicy Bypass -File "%SERVER_DIR%\ensure_hotspot.ps1"
)

:: 7. Register & start silent Admin Auto-Start Scheduled Task
echo [6/6] Registering ^& starting MirrorTouchServer auto-start task...
if not exist "%SCRIPT%" (
    echo   ERROR: server.py not found at "%SCRIPT%"
    pause
    exit /b 1
)
if not exist "%REG_PS%" (
    echo   ERROR: register_task.ps1 not found at "%REG_PS%"
    pause
    exit /b 1
)
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%REG_PS%" -ServerDir "%SERVER_DIR%" -PythonW "%PYTHONW%" -TaskName "%TASK_NAME%"

if %errorLevel% equ 0 (
    echo.
    echo ================================================================
    echo   SUCCESS! MirrorTouch is fully installed, hotspot is fixed,
    echo   and MirrorTouchServer is running silently in Admin mode!
    echo ================================================================
) else (
    echo.
    echo   ERROR: Failed to register MirrorTouchServer scheduled task.
    echo   Check the messages above or run server\start_server.bat manually.
)

echo.
pause
exit /b %errorLevel%

:refresh_path
for /f "usebackq delims=" %%I in (`"%PS%" -NoProfile -Command "[Environment]::ExpandEnvironmentVariables(([Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')))"`) do (
    set "PATH=%SystemRoot%\System32;%SystemRoot%;%SystemRoot%\System32\Wbem;%SystemRoot%\System32\WindowsPowerShell\v1.0;%%I"
)
exit /b 0

:find_python
set "PYTHON_EXE="
for /f "usebackq delims=" %%I in (`""%PS%" -NoProfile -ExecutionPolicy Bypass -File "%SERVER_DIR%\autostart\find_python.ps1""`) do (
    set "PYTHON_EXE=%%I"
)
exit /b 0

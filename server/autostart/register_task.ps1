param(
    [string]$ServerDir = "",
    [string]$PythonW = "",
    [string]$TaskName = "MirrorTouchServer"
)

$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($ServerDir)) {
    $ServerDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
}
$ServerDir = [System.IO.Path]::GetFullPath($ServerDir.TrimEnd('\'))
$ScriptPath = Join-Path $ServerDir "server.py"

if (-not (Test-Path -LiteralPath $ScriptPath)) {
    Write-Error "server.py not found at: $ScriptPath"
    exit 1
}

function Find-RealPython {
    $candidates = @()

    # 1. Explicit argument
    if (-not [string]::IsNullOrWhiteSpace($PythonW)) {
        $candidates += $PythonW
    }

    # 2. Check py launcher
    try {
        $pyExe = & py -3 -c "import sys; print(sys.executable)" 2>$null
        if ($pyExe -and (Test-Path -LiteralPath $pyExe)) {
            $candidates += $pyExe.Trim()
        }
    } catch {}

    # 3. Check common install directories (skipping WindowsApps stubs)
    $roots = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python"),
        $env:ProgramFiles,
        ${env:ProgramFiles(x86)},
        "C:\"
    ) | Where-Object { $_ -and (Test-Path -LiteralPath $_) }

    foreach ($r in $roots) {
        Get-ChildItem -Path $r -Directory -Filter "Python*" -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending |
            ForEach-Object {
                $p = Join-Path $_.FullName "pythonw.exe"
                if (Test-Path -LiteralPath $p) { $candidates += $p }
                $p2 = Join-Path $_.FullName "python.exe"
                if (Test-Path -LiteralPath $p2) { $candidates += $p2 }
            }
    }

    # 4. PATH lookup (explicitly excluding WindowsApps fake stubs)
    foreach ($cmd in @("pythonw.exe", "python.exe")) {
        Get-Command $cmd -All -ErrorAction SilentlyContinue | ForEach-Object {
            if ($_.Source -and ($_.Source -notlike "*\Microsoft\WindowsApps\*")) {
                $candidates += $_.Source
            }
        }
    }

    foreach ($c in $candidates) {
        if ($c -and ($c -notlike "*\Microsoft\WindowsApps\*") -and (Test-Path -LiteralPath $c)) {
            $dir = Split-Path -Parent $c
            $pw = Join-Path $dir "pythonw.exe"
            if (Test-Path -LiteralPath $pw) {
                return [System.IO.Path]::GetFullPath($pw)
            }
            return [System.IO.Path]::GetFullPath($c)
        }
    }
    return $null
}

$ResolvedPython = Find-RealPython
if (-not $ResolvedPython) {
    Write-Error "Could not locate a real Python installation (pythonw.exe / python.exe)."
    exit 1
}

$UserId = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name

Write-Host "  Task    : $TaskName"
Write-Host "  User    : $UserId"
Write-Host "  Python  : $ResolvedPython"
Write-Host "  Script  : $ScriptPath"
Write-Host "  WorkDir : $ServerDir"

try {
    $q = [char]34
    $action = New-ScheduledTaskAction -Execute $ResolvedPython -Argument ($q + $ScriptPath + $q) -WorkingDirectory $ServerDir
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $UserId
    $principal = New-ScheduledTaskPrincipal -UserId $UserId -LogonType Interactive -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet `
        -Hidden `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -RestartCount 3 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -MultipleInstances IgnoreNew

    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
    Start-Sleep -Milliseconds 700
    Start-ScheduledTask -TaskName $TaskName

    Start-Sleep -Milliseconds 1200
    $info = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop
    Write-Host "  Status  : $($info.State)"
    exit 0
} catch {
    Write-Warning "ScheduledTask cmdlet failed ($($_.Exception.Message)). Trying schtasks.exe fallback..."
    try {
        $tr = "`"$ResolvedPython`" `"$ScriptPath`""
        & "$env:SystemRoot\System32\schtasks.exe" /Delete /TN $TaskName /F 2>$null | Out-Null
        & "$env:SystemRoot\System32\schtasks.exe" /Create /TN $TaskName /TR $tr /SC ONLOGON /RL HIGHEST /F | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "schtasks /Create failed with exit code $LASTEXITCODE"
        }
        & "$env:SystemRoot\System32\schtasks.exe" /Run /TN $TaskName | Out-Null
        Write-Host "  Status  : Registered via schtasks.exe fallback"
        exit 0
    } catch {
        Write-Error "Failed to register scheduled task: $($_.Exception.Message)"
        exit 1
    }
}

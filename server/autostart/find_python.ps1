# Prints the full path to the best real Python executable (skipping WindowsApps stubs).
$candidates = @()

try {
    $pyExe = & py -3 -c "import sys; print(sys.executable)" 2>$null
    if ($pyExe -and (Test-Path -LiteralPath $pyExe.Trim())) {
        $candidates += $pyExe.Trim()
    }
} catch {}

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
            $exe = Join-Path $_.FullName "python.exe"
            if (Test-Path -LiteralPath $exe) {
                $candidates += $exe
            }
        }
}

Get-Command python.exe -All -ErrorAction SilentlyContinue | ForEach-Object {
    if ($_.Source) { $candidates += $_.Source }
}

$found = $candidates |
    Where-Object { $_ -and ($_ -notlike "*\Microsoft\WindowsApps\*") -and (Test-Path -LiteralPath $_) } |
    Select-Object -First 1

if ($found) {
    Write-Output ([System.IO.Path]::GetFullPath($found))
}

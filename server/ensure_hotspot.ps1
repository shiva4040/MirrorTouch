# Ensures Windows Mobile Hotspot is turned ON on 2.4 GHz (skips VPN profiles when possible).
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $asTaskOp = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and
        $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0]
    $asTaskAct = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and
        $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction'
    })[0]

    function AwaitOp($WinRtTask, $ResultType) {
        $netTask = $asTaskOp.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
        $netTask.Wait(-1) | Out-Null
        return $netTask.Result
    }
    function AwaitAct($WinRtTask) {
        $netTask = $asTaskAct.Invoke($null, @($WinRtTask))
        $netTask.Wait(-1) | Out-Null
    }

    [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime] | Out-Null
    [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime] | Out-Null
    [Windows.Networking.NetworkOperators.TetheringWiFiBand,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime] | Out-Null

    # Prefer physical Wi-Fi (71) or Ethernet (6) with connectivity over VPN tunnels
    $allProfiles = [Windows.Networking.Connectivity.NetworkInformation]::GetConnectionProfiles()
    $connected = $allProfiles | Where-Object {
        $_.GetNetworkConnectivityLevel() -ne 'None'
    }
    $profile = $connected | Where-Object {
        $_.NetworkAdapter -and ($_.NetworkAdapter.IanaInterfaceType -eq 6 -or $_.NetworkAdapter.IanaInterfaceType -eq 71)
    } | Select-Object -First 1

    if (-not $profile) {
        $profile = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
    }
    # Offline / disconnected fallback: pick any physical Wi-Fi or Ethernet profile so hotspot can still turn ON
    if (-not $profile) {
        $profile = $allProfiles | Where-Object {
            $_.NetworkAdapter -and ($_.NetworkAdapter.IanaInterfaceType -eq 6 -or $_.NetworkAdapter.IanaInterfaceType -eq 71)
        } | Select-Object -First 1
    }
    if (-not $profile) {
        Write-Output "NO_PROFILE"
        exit 0
    }

    $tm = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($profile)
    $cfg = $tm.GetCurrentAccessPointConfiguration()

    if ("$($cfg.Band)".Trim() -ne "TwoPointFourGigahertz") {
        $cfg.Band = [Windows.Networking.NetworkOperators.TetheringWiFiBand]::TwoPointFourGigahertz
        AwaitAct ($tm.ConfigureAccessPointAsync($cfg))
    }

    $state = "$($tm.TetheringOperationalState)".Trim()
    if ($state -eq "On") {
        Write-Output "ALREADY_ON"
        exit 0
    }
    if ($state -eq "InTransition") {
        Write-Output "TRANSITIONING"
        exit 0
    }

    $result = AwaitOp ($tm.StartTetheringAsync()) ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult])
    Write-Output "START:$($result.Status)"
} catch {
    Write-Output "ERROR:$($_.Exception.Message)"
    exit 1
}

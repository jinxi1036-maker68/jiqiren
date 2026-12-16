function Get-PublishedGatewayProcess {
    param([Parameter(Mandatory=$true)][string]$HermesDirectory)
    $identityFile = Join-Path $HermesDirectory 'gateway.pid'
    if (-not (Test-Path -LiteralPath $identityFile)) { return @() }
    try {
        $identity = Get-Content -LiteralPath $identityFile -Raw | ConvertFrom-Json
        if ($identity.kind -ne 'hermes-gateway' -or [int]$identity.pid -le 0) { return @() }
        if ([IO.Path]::GetFullPath($identity.hermes_home).TrimEnd('\') -ne [IO.Path]::GetFullPath($HermesDirectory).TrimEnd('\')) { return @() }
        $candidate = Get-CimInstance Win32_Process -Filter ('ProcessId={0}' -f [int]$identity.pid) -ErrorAction SilentlyContinue
        if (-not $candidate) { return @() }
        # The published Windows identity uses creation centiseconds. This also
        # rejects a reused PID; no argv substring is used to identify a gateway.
        $creation = [long][math]::Floor(([DateTimeOffset]$candidate.CreationDate).ToUnixTimeMilliseconds() / 10)
        if ([math]::Abs($creation - [long]$identity.start_time) -gt 2) { return @() }
        return @($candidate)
    } catch { return @() }
}

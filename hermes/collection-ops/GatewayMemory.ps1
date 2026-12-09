# Loaded by the one existing watcher. Private committed bytes, not working-set trim.
function Get-GatewayMemorySample {
    param([Parameter(Mandatory=$true)]$GatewayProcess)
    $all = @(Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,CreationDate)
    $selected = @{}; $selected[[int]$GatewayProcess.ProcessId] = $GatewayProcess
    do {
        $added = $false
        foreach ($candidate in $all) {
            $parent = $selected[[int]$candidate.ParentProcessId]
            if (-not $selected.ContainsKey([int]$candidate.ProcessId) -and $parent -and
                $candidate.CreationDate -ge $parent.CreationDate) {
                $selected[[int]$candidate.ProcessId] = $candidate; $added = $true
            }
        }
    } while ($added)
    $privateTotal = 0L; $workingTotal = 0L; $rootPrivate = 0L; $count = 0
    foreach ($entry in $selected.Values) {
        try {
            $live = Get-Process -Id $entry.ProcessId -ErrorAction Stop
            if ([math]::Abs(($live.StartTime - [datetime]$entry.CreationDate).TotalSeconds) -gt 1) { continue }
            $privateTotal += $live.PrivateMemorySize64; $workingTotal += $live.WorkingSet64; $count++
            if ($entry.ProcessId -eq $GatewayProcess.ProcessId) { $rootPrivate = $live.PrivateMemorySize64 }
        } catch { }
    }
    if ($rootPrivate -le 0) { throw 'Published gateway exited during memory sample' }
    return [pscustomobject]@{
        pid = [int]$GatewayProcess.ProcessId
        identity = ('{0}:{1}' -f $GatewayProcess.ProcessId, ([datetime]$GatewayProcess.CreationDate).ToUniversalTime().Ticks)
        uptime_seconds = ([datetime]::UtcNow - ([datetime]$GatewayProcess.CreationDate).ToUniversalTime()).TotalSeconds
        root_private_mb = [math]::Round($rootPrivate / 1MB, 1)
        tree_private_mb = [math]::Round($privateTotal / 1MB, 1)
        tree_working_mb = [math]::Round($workingTotal / 1MB, 1)
        process_count = $count
    }
}

function Get-GatewayMemoryDecision {
    param($Sample, $Runtime, $Policy, $Previous, [double]$Now)
    $lastAttempt = if ($Previous) { [double]$Previous.last_attempt_at } else { 0 }
    $same = $Previous -and $Previous.identity -eq $Sample.identity
    $highSince = if ($same) { [double]$Previous.high_since } else { 0 }
    $idleSince = if ($same) { [double]$Previous.idle_since } else { 0 }
    $fresh = $false
    try { $age = $Now - [DateTimeOffset]::Parse($Runtime.updated_at).ToUnixTimeSeconds(); $fresh = $age -ge -5 -and $age -le 120 } catch { }
    $valid = $fresh -and $Runtime.pid -eq $Sample.pid -and $Runtime.gateway_state -eq 'running' -and
        $null -ne $Runtime.active_agents -and [string]$Runtime.active_agents -match '^\d+$' -and
        -not $Runtime.restart_requested
    $idle = $valid -and [int]$Runtime.active_agents -eq 0 -and @($Runtime.active_work | Where-Object { $null -ne $_ }).Count -eq 0
    $high = $Sample.root_private_mb -ge $Policy.root_private_mb -or $Sample.tree_private_mb -ge $Policy.tree_private_mb
    if (-not $valid) { $highSince = 0; $idleSince = 0 }
    else {
        if (-not $high) { $highSince = 0 } elseif ($highSince -le 0) { $highSince = $Now }
        if (-not $idle) { $idleSince = 0 } elseif ($idleSince -le 0) { $idleSince = $Now }
    }
    $request = $valid -and $high -and $idle -and $highSince -gt 0 -and $idleSince -gt 0 -and
        ($Now - $highSince) -ge $Policy.sustained_seconds -and ($Now - $idleSince) -ge $Policy.idle_seconds -and
        $Sample.uptime_seconds -ge $Policy.minimum_uptime_seconds -and
        ($lastAttempt -le 0 -or ($Now - $lastAttempt) -ge $Policy.cooldown_seconds)
    return [pscustomobject]@{
        sampled_at = $Now; identity = $Sample.identity; pid = $Sample.pid
        high_since = $highSince; idle_since = $idleSince; last_attempt_at = $lastAttempt
        root_private_mb = $Sample.root_private_mb; tree_private_mb = $Sample.tree_private_mb
        tree_working_mb = $Sample.tree_working_mb; process_count = $Sample.process_count
        status_valid = [bool]$valid; idle = [bool]$idle; high = [bool]$high; request_recycle = [bool]$request
    }
}

function Save-GatewayMemoryState {
    param([string]$Path, $Record)
    $temp = $Path + '.tmp'
    $Record | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $temp -Encoding UTF8
    Move-Item -LiteralPath $temp -Destination $Path -Force
}

function Invoke-GatewayMemoryMaintenance {
    param([string]$HermesHome, [string]$RepoPath)
    $toolRoot = Join-Path $HermesHome 'tools\company-collection-ops'
    $statePath = Join-Path $HermesHome 'state\gateway-memory.json'
    $policy = Get-Content -LiteralPath (Join-Path $toolRoot 'gateway-memory-policy.json') -Raw | ConvertFrom-Json
    foreach ($key in @('sample_interval_seconds','root_private_mb','tree_private_mb','sustained_seconds','idle_seconds','minimum_uptime_seconds','cooldown_seconds')) {
        if (-not ($policy.$key -is [ValueType]) -or [double]$policy.$key -le 0) { throw "Invalid memory policy: $key" }
    }
    $now = [double][DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    $previous = $null
    if (Test-Path -LiteralPath $statePath) {
        # A damaged cooldown record must not cause a restart storm: fail closed.
        $previous = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
        if (($now - [double]$previous.sampled_at) -lt $policy.sample_interval_seconds) { return }
    }
    $gateway = @(Get-PublishedGatewayProcess -HermesDirectory $HermesHome)
    if ($gateway.Count -ne 1) { return }
    $sample = Get-GatewayMemorySample -GatewayProcess $gateway[0]
    $runtime = Get-Content -LiteralPath (Join-Path $HermesHome 'gateway_state.json') -Raw | ConvertFrom-Json
    $decision = Get-GatewayMemoryDecision -Sample $sample -Runtime $runtime -Policy $policy -Previous $previous -Now $now
    if ($decision.request_recycle) {
        # Commit cooldown BEFORE a possibly lost ACK. No force/kill fallback.
        $decision.last_attempt_at = $now
        Save-GatewayMemoryState -Path $statePath -Record $decision
        Write-WatchdogLog "Sustained memory pressure; requesting native restart-when-idle PID=$($sample.pid) rootMB=$($sample.root_private_mb) treeMB=$($sample.tree_private_mb)"
        $launcher = Join-Path $HermesHome 'gateway-service\Start-HermesSourceGateway.ps1'
        & $launcher -RepoPath $RepoPath -HermesHome $HermesHome -RuntimeDirectory (Join-Path $HermesHome 'tools') -Action idle-recycle -ExpectedGatewayPid $sample.pid
        Write-WatchdogLog "Memory recycle request returned code=$LASTEXITCODE; existing watcher retains recovery ownership"
    } else { Save-GatewayMemoryState -Path $statePath -Record $decision }
}

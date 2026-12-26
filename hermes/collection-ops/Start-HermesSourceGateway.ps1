[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$RepoPath,
    [Parameter(Mandatory=$true)][string]$HermesHome,
    [Parameter(Mandatory=$true)][string]$RuntimeDirectory,
    [ValidateSet('run','version','stop','idle-recycle')][string]$Action = 'run',
    [int]$ExpectedGatewayPid = 0
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$env:PYTHONIOENCODING = 'utf-8'
$env:HERMES_HOME = $HermesHome
$env:HERMES_RUNTIME_DIR = $RuntimeDirectory
$env:PYTHONPATH = $RepoPath
Remove-Item Env:PYTHONHOME,Env:VIRTUAL_ENV -ErrorAction SilentlyContinue
# Codex's transient credential overlay is not a persistent Hermes setting.
# Windows PowerShell 5.1 drops its empty helper-reset values, leaving Git's
# COUNT/KEY/VALUE triples invalid. Remove only an entirely Codex-specific
# inherited overlay; user Git config and unrelated overlays are untouched.
$gitOverlayCount = 0
if ([int]::TryParse($env:GIT_CONFIG_COUNT, [ref]$gitOverlayCount) -and $gitOverlayCount -gt 0) {
    $codexOnly = $true
    for ($i = 0; $i -lt $gitOverlayCount; $i++) {
        $key = [Environment]::GetEnvironmentVariable(('GIT_CONFIG_KEY_' + $i))
        if ($key -notmatch '^(credential|http)\.https://chatgpt(-staging)?\.com/backend-api/codex/sites/git/') { $codexOnly = $false }
    }
    if ($codexOnly) {
        Remove-Item Env:GIT_CONFIG_COUNT -ErrorAction SilentlyContinue
        for ($i = 0; $i -lt $gitOverlayCount; $i++) {
            Remove-Item ('Env:GIT_CONFIG_KEY_' + $i),('Env:GIT_CONFIG_VALUE_' + $i) -ErrorAction SilentlyContinue
        }
    }
}
$env:HTTP_PROXY = 'http://127.0.0.1:7897'
$env:HTTPS_PROXY = 'http://127.0.0.1:7897'
$env:NO_PROXY = '127.0.0.1,localhost,open.feishu.cn,feishu.cn,.feishu.cn,ldp.lingrobotics.com,lingrobotics.com,.lingrobotics.com'
$env:HERMES_TUOGUAN_NATIVE_ROUTER = '0'
$env:HERMES_TUOGUAN_OUTBOUND_ENABLED = '0'
$env:HERMES_TUOGUAN_DASHBOARD_ENABLED = '0'
$env:HERMES_GATEWAY_DETACHED = '1'
$bootstrap = Join-Path $RuntimeDirectory 'python-3.14.9+20261021-win32-x64\python.exe'
if (-not (Test-Path -LiteralPath $bootstrap)) { throw 'Pinned bootstrap Python is missing' }
Push-Location -LiteralPath $RepoPath
try {
    $composition = (& $bootstrap -m pm.environments) -join "`n"
    if ($LASTEXITCODE -ne 0) { throw 'PM environment unavailable; refusing fallback to another engine' }
    $selected = $composition | ConvertFrom-Json
    foreach ($entry in $selected.PSObject.Properties) {
        Set-Item -Path ('env:' + $entry.Name) -Value ([string]$entry.Value)
    }
    # A login supervisor may retain retired PATH entries until the next login.
    $retiredRoots=@(
        (Join-Path $env:USERPROFILE 'hermes-agent-v0.21.0'),
        (Join-Path $env:USERPROFILE 'hermes-agent-v0.23.1'),
        (Join-Path $env:USERPROFILE 'AppData\Local\hermes\hermes-agent'),
        (Join-Path $HermesHome 'installs\1b16b2e0e063e403')
    )
    $managedBin=Join-Path $HermesHome 'bin'
    $keptPaths=@($env:PATH -split ';' | Where-Object {
        $candidate=$_.Trim().Replace('/','\').TrimEnd('\')
        $candidate -and $candidate -ne $managedBin -and -not @($retiredRoots | Where-Object {
            $candidate -eq $_ -or $candidate.StartsWith($_+'\',[StringComparison]::OrdinalIgnoreCase)
        }).Count
    })
    $env:PATH=(@($managedBin)+$keptPaths) -join ';'
    # The login supervisor can retain an older PATH than interactive shells.
    # Source installs need Git to report their real version/SHA after recovery.
    $gitExe = Join-Path $env:ProgramFiles 'Git\cmd\git.exe'
    if (-not (Test-Path -LiteralPath $gitExe)) {
        $gitCommand = Get-Command git.exe -CommandType Application -ErrorAction Stop
        $gitExe = $gitCommand.Source
    }
    $env:PATH = (Split-Path -Parent $gitExe) + ';' + $env:PATH
    $gitHead = (& $gitExe -C $RepoPath rev-parse --verify HEAD) -join ''
    if ($LASTEXITCODE -ne 0 -or $gitHead -notmatch '^[0-9a-f]{40}$') {
        throw 'Cannot verify the pinned source checkout'
    }
    $entryPoint = Join-Path $RepoPath 'hermes'
    if ($Action -eq 'version') { & $bootstrap $entryPoint --version }
    elseif ($Action -eq 'stop') { & $bootstrap $entryPoint gateway stop }
    elseif ($Action -eq 'idle-recycle') {
        if ($ExpectedGatewayPid -le 0) { throw 'Expected published gateway PID is required' }
        $helper = Join-Path $HermesHome 'tools\company-collection-ops\idle_recycle.py'
        & $bootstrap $helper --home $HermesHome --pid $ExpectedGatewayPid
    }
    else { & $bootstrap $entryPoint gateway run }
    $result = $LASTEXITCODE
} catch {
    $failureLog = Join-Path $HermesHome 'logs\source-launcher-error.log'
    Add-Content -LiteralPath $failureLog -Value ((Get-Date -Format o) + ' ' + $_.Exception.Message) -Encoding UTF8
    throw
} finally { Pop-Location }
exit $result

[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$RepoPath,
    [Parameter(Mandatory=$true)][string]$HermesHome,
    [Parameter(Mandatory=$true)][string]$RuntimeDirectory,
    [ValidateSet('run','version','stop')][string]$Action = 'run'
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$env:PYTHONIOENCODING = 'utf-8'
$env:HERMES_HOME = $HermesHome
$env:HERMES_RUNTIME_DIR = $RuntimeDirectory
$env:PYTHONPATH = $RepoPath
Remove-Item Env:PYTHONHOME,Env:VIRTUAL_ENV -ErrorAction SilentlyContinue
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
    $entryPoint = Join-Path $RepoPath 'hermes'
    if ($Action -eq 'version') { & $bootstrap $entryPoint --version }
    elseif ($Action -eq 'stop') { & $bootstrap $entryPoint gateway stop }
    else { & $bootstrap $entryPoint gateway run }
    $result = $LASTEXITCODE
} finally { Pop-Location }
exit $result

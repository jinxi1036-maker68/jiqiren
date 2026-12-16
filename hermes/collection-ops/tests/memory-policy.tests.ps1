$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\GatewayMemory.ps1')
$policy = Get-Content (Join-Path $PSScriptRoot '..\gateway-memory-policy.json') -Raw | ConvertFrom-Json
$sample = [pscustomobject]@{pid=7;identity='7:synthetic';uptime_seconds=7200;root_private_mb=1300;tree_private_mb=1500;tree_working_mb=1550;process_count=3}
$epoch = 1800000000.0
function Runtime($at) { [pscustomobject]@{pid=7;gateway_state='running';updated_at=[DateTimeOffset]::FromUnixTimeSeconds($at).ToString('o');active_agents=0;active_work=$null;restart_requested=$false} }
function Check($condition, $name) { if (-not $condition) { throw "FAILED: $name" }; Write-Output "PASS: $name" }
function Decide($s, $r, $prev, $at) { Get-GatewayMemoryDecision -Sample $s -Runtime $r -Policy $policy -Previous $prev -Now $at }
$initial = Decide $sample (Runtime $epoch) $null $epoch
Check (-not $initial.request_recycle) 'no restart from one spike'
$ready = Decide $sample (Runtime ($epoch+300)) $initial ($epoch+300)
Check $ready.request_recycle 'sustained high and idle permit native request'
$busy = Runtime ($epoch+300); $busy.active_agents=1
$blocked = Decide $sample $busy $initial ($epoch+300)
Check (-not $blocked.request_recycle -and $blocked.idle_since -eq 0) 'foreground work resets idle period'
$busy.active_agents=0; $busy.active_work=@(@{kind='cron'})
Check (-not (Decide $sample $busy $initial ($epoch+300)).request_recycle) 'cron/background work blocks request'
$stale = Runtime ($epoch-500)
Check (-not (Decide $sample $stale $initial ($epoch+300)).request_recycle) 'stale status fails closed'
$wrong = Runtime ($epoch+300); $wrong.pid=8
Check (-not (Decide $sample $wrong $initial ($epoch+300)).request_recycle) 'different published PID fails closed'
$initial.last_attempt_at=$epoch-100
Check (-not (Decide $sample (Runtime ($epoch+300)) $initial ($epoch+300)).request_recycle) 'six-hour cooldown survives watcher reload'
$initial.last_attempt_at=0; $sample.identity='8:new'
Check (-not (Decide $sample (Runtime ($epoch+300)) $initial ($epoch+300)).request_recycle) 'new process resets duration'
$sample.identity='7:synthetic'; $sample.root_private_mb=600; $sample.tree_private_mb=1850
Check (Decide $sample (Runtime ($epoch+300)) $initial ($epoch+300)).request_recycle 'child process pressure counts'
$sample.tree_private_mb=800
$low = Decide $sample (Runtime ($epoch+300)) $initial ($epoch+300)
Check (-not $low.request_recycle -and $low.high_since -eq 0) 'recovery resets sustained pressure'
$sample.root_private_mb=1300; $sample.uptime_seconds=100
Check (-not (Decide $sample (Runtime ($epoch+300)) $initial ($epoch+300)).request_recycle) 'startup grace blocks request'
$sample.uptime_seconds=7200; $bad = Runtime ($epoch+300); $bad.active_agents=$null
Check (-not (Decide $sample $bad $initial ($epoch+300)).request_recycle) 'unknown activity is not idle'

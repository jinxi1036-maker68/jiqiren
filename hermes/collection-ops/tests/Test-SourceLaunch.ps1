param([Parameter(Mandatory=$true)][string]$StagedWatcher)
$ErrorActionPreference = 'Stop'
$parseErrors = $null
$tokens = $null
$tree = [Management.Automation.Language.Parser]::ParseFile(
    (Resolve-Path -LiteralPath $StagedWatcher).Path, [ref]$tokens, [ref]$parseErrors)
if ($parseErrors.Count) { throw $parseErrors[0] }
$check = $tree.FindAll({
    param($node)
    $node -is [Management.Automation.Language.FunctionDefinitionAst] -and
    $node.Name -eq 'Test-SourceLaunchPending'
}, $false)
if ($check.Count -ne 1) { throw 'Missing or duplicated guard' }
# Evaluate just the pure predicate from our generated file. Do not run the service.
$predicate = $check[0].Body.GetScriptBlock()
$live = [pscustomobject]@{HasExited=$false}
$dead = [pscustomobject]@{HasExited=$true}
$clock = [Diagnostics.Stopwatch]::StartNew()
if (-not (& $predicate $live $clock.Elapsed.TotalSeconds)) { throw 'Initial startup' }
if (-not (& $predicate $live 45)) { throw 'Slow bootstrap' }
if (-not (& $predicate $live 149)) { throw 'Late publication' }
if (& $predicate $live 150) { throw 'Timeout suppressed' }
if (& $predicate $dead 45) { throw 'Early exit undetected' }
if (& $predicate $null 45) { throw 'Missing launcher' }
Write-Output 'Watcher parsed. Six launcher checks passed.'

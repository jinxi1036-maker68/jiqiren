"""Pin the current single startup chain; never select versions by filename order."""
import argparse
import json
from pathlib import Path
import shutil


def pin(home, engine, source):
    script = home / 'gateway-service/Watch-HermesGateway.ps1'
    original = script.read_text(encoding='utf-8-sig')
    start = original.index('# ── Auto-detect repo path')
    end = original.index('Write-Host "Watch-HermesGateway', start)
    replacement = '''# Explicit target; temporary evaluation checkouts are never production candidates.
if (-not $RepoPath) {
    $selection = Get-Content -LiteralPath (Join-Path $HermesHome 'state\\gateway-runtime.json') -Raw | ConvertFrom-Json
    $RepoPath = [string]$selection.repo_path
}
if (-not (Test-Path -LiteralPath (Join-Path $RepoPath '.venv\\Scripts\\hermes.exe'))) {
    throw 'Pinned Hermes startup target is unavailable; refusing automatic fallback'
}
. (Join-Path $HermesHome 'tools\\company-collection-ops\\PublishedGateway.ps1')
'''
    rendered = original[:start] + replacement + original[end:]
    start = rendered.index('function Get-GatewayProcesses {')
    end = rendered.index('function Test-HeartbeatFresh {', start)
    rendered = rendered[:start] + '''function Get-GatewayProcesses {
    return @(Get-PublishedGatewayProcess -HermesDirectory $HermesHome)
}

''' + rendered[end:]
    rendered = rendered.replace('@("gateway","run","--replace")', '@("gateway","run")')
    shutil.copy2(source / 'PublishedGateway.ps1', home / 'tools/company-collection-ops/PublishedGateway.ps1')
    (home / 'state/gateway-runtime.json').write_text(json.dumps({'repo_path':str(engine),'selection':'explicit','version':'0.23.1'},indent=2),encoding='utf8')
    script.write_text(rendered,encoding='utf-8-sig')
    print(json.dumps({'startup_target':str(engine),'chain':'existing supervisor -> existing watcher -> single published gateway','restarted':False}))


if __name__ == '__main__':
    p=argparse.ArgumentParser()
    for name in ('home','engine','source'):
        p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args();pin(a.home.resolve(),a.engine.resolve(),a.source.resolve())

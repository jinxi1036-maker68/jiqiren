"""Stage a pinned official platform plugin and source launcher for the same home."""
import argparse
import io
import json
from pathlib import Path
import shutil


def prepare(home, source, plugin, backup):
    if not (backup/'manifest.private.json').exists():
        raise RuntimeError('Current verified recovery point required')
    pin=json.loads((plugin/'.hermes-catalog.json').read_text(encoding='utf8'))
    if pin['sha']!='e4bebe24b33aabd1680aec8409b6d79699b3a8d0':
        raise RuntimeError('Unexpected Feishu plugin pin')
    from ruamel.yaml import YAML
    yaml=YAML(); file=home/'config.yaml'; config=yaml.load(file.read_text(encoding='utf-8-sig'))
    assert [str(k) for k,v in config['platforms'].items() if v.get('enabled') is True]==['feishu']
    original_model=json.dumps(config['model'],sort_keys=True)
    config.setdefault('gateway',{})['platform_connect_timeout']=180
    enabled=config.setdefault('plugins',{}).setdefault('enabled',[])
    if 'feishu' not in enabled:
        enabled.append('feishu')
    disabled=config['plugins'].setdefault('disabled',[])
    for name,platform in config['platforms'].items():
        if name!='feishu' and platform.get('enabled') is False and name not in disabled:
            disabled.append(name)
    shutil.copytree(plugin,home/'plugins/feishu',dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','.git'))
    buffer=io.StringIO();yaml.dump(config,buffer)
    parsed=YAML(typ='safe').load(buffer.getvalue())
    assert json.dumps(parsed['model'],sort_keys=True)==original_model
    temporary=file.with_suffix('.yaml.v1.tmp');temporary.write_text(buffer.getvalue(),encoding='utf8');temporary.replace(file)
    launcher=home/'gateway-service/Start-HermesSourceGateway.ps1'
    shutil.copy2(source/'Start-HermesSourceGateway.ps1',launcher)
    watcher=home/'gateway-service/Watch-HermesGateway.ps1'; text=watcher.read_text(encoding='utf-8-sig')
    old="if (-not (Test-Path -LiteralPath (Join-Path $RepoPath '.venv\\Scripts\\hermes.exe'))) {"
    new="if (-not (Test-Path -LiteralPath (Join-Path $RepoPath '.venv\\Scripts\\hermes.exe')) -and -not (Test-Path -LiteralPath (Join-Path $RepoPath 'hermes'))) {"
    if old not in text:
        raise RuntimeError('Unexpected watcher validation block')
    text=text.replace(old,new,1)
    anchor='    if (Test-Path -LiteralPath $hermesExe) {'
    source_branch='''    $launchSelection = Get-Content -LiteralPath (Join-Path $HermesHome 'state\\gateway-runtime.json') -Raw | ConvertFrom-Json
    if ($launchSelection.launch_kind -eq 'source_pm') {
        $shell = Join-Path $env:SystemRoot 'System32\\WindowsPowerShell\\v1.0\\powershell.exe'
        $launcher = Join-Path $HermesHome 'gateway-service\\Start-HermesSourceGateway.ps1'
        $runtimeDirectory = Join-Path $HermesHome 'tools'
        $launchArgs = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $launcher + '" -RepoPath "' + $RepoPath + '" -HermesHome "' + $HermesHome + '" -RuntimeDirectory "' + $runtimeDirectory + '"'
        $proc = Start-Process -FilePath $shell -ArgumentList $launchArgs -WorkingDirectory $HermesHome -WindowStyle Hidden -PassThru
        Write-WatchdogLog "Source gateway launcher started PID=$($proc.Id) repo=$RepoPath"
        return
    }

'''
    if text.count(anchor)!=1:
        raise RuntimeError('Unexpected watcher launch block')
    watcher.write_text(text.replace(anchor,source_branch+anchor,1),encoding='utf-8-sig')
    print(json.dumps({'staged':True,'production_selection_changed':False,'model_changed':False,'feishu_plugin_sha':pin['sha']}))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for name in ('home','source','plugin','backup'):
        p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args();prepare(a.home.resolve(),a.source.resolve(),a.plugin.resolve(),a.backup.resolve())

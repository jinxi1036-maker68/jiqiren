"""Scoped, backed-up RAM policy for the existing v1 gateway; no data deletion."""
import argparse
import hashlib
from io import StringIO
import json
from pathlib import Path
import shutil


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def configure(home, source, backup):
    from ruamel.yaml import YAML
    yaml = YAML()
    config_path = home / 'config.yaml'
    config = yaml.load(config_path.read_text(encoding='utf-8-sig'))
    if [str(k) for k, v in config['platforms'].items() if v.get('enabled') is True] != ['feishu']:
        raise RuntimeError('Expected the existing Feishu-only employee')
    selection = json.loads((home / 'state/gateway-runtime.json').read_text(encoding='utf8'))
    if selection.get('version') != '1.0.0' or selection.get('launch_kind') != 'source_pm':
        raise RuntimeError('Native v1 restart-when-idle is required')
    paths = ['config.yaml', 'gateway-service/Watch-HermesGateway.ps1',
             'gateway-service/Start-HermesSourceGateway.ps1']
    backup.mkdir(parents=True, exist_ok=False)
    before = {}
    for relative in paths:
        src = home / relative; dst = backup / relative
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst); before[relative] = sha(src)
        assert sha(dst) == before[relative]
    # Retain fingerprints of authority/credentials/schedule; no public copies.
    retained = {p: sha(home / p) for p in ('.env', 'SOUL.md', 'cron/jobs.json', 'state/gateway-runtime.json')}
    for name in ('company_browser_simulation', 'playwright-xianyu-lab'):
        if name in config.get('mcp_servers', {}):
            config['mcp_servers'][name]['enabled'] = False
    bitable = config['mcp_servers']['company_feishu_bitable']
    if bitable.get('enabled', True) is not True:
        raise RuntimeError('Do not enable a previously disabled capability')
    bitable.update(lazy=True, idle_timeout_seconds=600)
    cache = config.setdefault('agent', {}).setdefault('agent_cache', {})
    cache.update(max_size=8, idle_ttl_secs=1800, memory_high_mb=768,
                 max_evictions_per_pass=2, protect_recent=2)
    stream = StringIO(); yaml.dump(config, stream)
    rendered = stream.getvalue()
    original = YAML(typ='safe').load((backup / 'config.yaml').read_text(encoding='utf-8-sig'))
    parsed = YAML(typ='safe').load(rendered)
    # Explicit allowlist of semantic differences; formatting is not authority.
    import copy
    expected = copy.deepcopy(original)
    expected.setdefault('agent', {}).setdefault('agent_cache', {}).update(dict(cache))
    for name in ('company_browser_simulation', 'playwright-xianyu-lab'):
        if name in expected.get('mcp_servers', {}): expected['mcp_servers'][name]['enabled'] = False
    expected['mcp_servers']['company_feishu_bitable'].update(lazy=True, idle_timeout_seconds=600)
    assert parsed == expected, 'Unexpected semantic configuration change'

    watch_path = home / 'gateway-service/Watch-HermesGateway.ps1'
    watch = watch_path.read_text(encoding='utf-8-sig')
    marker = ". (Join-Path $HermesHome 'tools\\company-collection-ops\\PublishedGateway.ps1')"
    if watch.count(marker) != 1 or 'Invoke-GatewayMemoryMaintenance' in watch:
        raise RuntimeError('Unexpected/already-patched watcher; inspect before deployment')
    watch = watch.replace(marker, marker + "\n. (Join-Path $HermesHome 'tools\\company-collection-ops\\GatewayMemory.ps1')")
    healthy = 'if (Test-GatewayHealthy) {'
    assert watch.count(healthy) == 1
    watch = watch.replace(healthy, healthy + '\n                Invoke-GatewayMemoryMaintenance -HermesHome $HermesHome -RepoPath $RepoPath')
    # Reloading the existing watcher must recover an abandoned mutex cleanly.
    mutex = '$hasMutex = $mutex.WaitOne(0)'
    assert watch.count(mutex) == 1
    watch = watch.replace(mutex, 'try { ' + mutex + ' }\n    catch [Threading.AbandonedMutexException] { $hasMutex = $true }')
    runtime = home / 'tools/company-collection-ops'
    runtime.mkdir(parents=True, exist_ok=True)
    for name in ('GatewayMemory.ps1', 'idle_recycle.py', 'gateway-memory-policy.json', 'Start-HermesSourceGateway.ps1'):
        shutil.copy2(source / name, runtime / name)
    shutil.copy2(source / 'Start-HermesSourceGateway.ps1', home / 'gateway-service/Start-HermesSourceGateway.ps1')
    temp = config_path.with_suffix('.yaml.memory.tmp'); temp.write_text(rendered, encoding='utf8'); temp.replace(config_path)
    watch_path.write_text(watch, encoding='utf-8-sig')
    assert all(sha(home / p) == value for p, value in retained.items()), 'Retained files changed during deployment'
    manifest = {'before_hashes': before, 'retained_hashes': retained,
                'after_hashes': {p: sha(home / p) for p in paths},
                'native_cache': dict(cache), 'backup': str(backup),
                'policy': json.loads((runtime / 'gateway-memory-policy.json').read_text(encoding='utf8')),
                'restarted': False}
    (backup / 'manifest.private.json').write_text(json.dumps(manifest, indent=2), encoding='utf8')
    print(json.dumps({'configured': True, 'backup': str(backup), 'restarted': False}))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    for key in ('home', 'source', 'backup'): p.add_argument('--'+key, type=Path, required=True)
    a = p.parse_args(); configure(a.home.resolve(), a.source.resolve(), a.backup.resolve())

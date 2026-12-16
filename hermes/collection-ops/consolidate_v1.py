"""Move the same employee's tool and cron interpreters off retired installations.

Requires a successful native MCP schema probe and a verified data recovery point.
This does not delete files, change schedules/authority, or submit business data.
"""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from io import StringIO
import json
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def consolidate(home, backup):
    from ruamel.yaml import YAML
    manifest=json.loads((backup/'manifest.private.json').read_text(encoding='utf8'))
    assert len(manifest['databases'])==5 and all(x['restore_verified'] for x in manifest['databases'].values())
    state=json.loads((home/'gateway_state.json').read_text(encoding='utf8'))
    assert state['code_version']=='1.0.0' and state['gateway_state']=='running'
    assert state.get('active_agents')==0 and not state.get('active_work')
    probe=json.loads((home/'state/collection-ops/single-v1-mcp.private.json').read_text(encoding='utf8'))
    assert probe['read_and_write_schema_preserved'] and len(probe['listed_tools'])==6
    interpreter=Path(probe['candidate_command']).resolve()
    assert interpreter.is_relative_to((home/'installs').resolve()) and interpreter.is_file()
    protected={p:digest(home/p) for p in ('.env','SOUL.md','state/gateway-runtime.json')}
    yaml=YAML(); config_path=home/'config.yaml'
    config=yaml.load(config_path.read_text(encoding='utf-8-sig')); previous=deepcopy(config)
    assert [str(k) for k,v in config['platforms'].items() if v.get('enabled') is True]==['feishu']
    changed=[]
    for name in ('company_feishu_bitable','company_browser_simulation'):
        server=config['mcp_servers'].get(name)
        if server:
            server['command']=str(interpreter); changed.append(name)
    expected=deepcopy(previous)
    for name in changed:expected['mcp_servers'][name]['command']=str(interpreter)
    stream=StringIO();yaml.dump(config,stream)
    assert YAML(typ='safe').load(stream.getvalue())==expected
    temporary=config_path.with_suffix('.single-v1.tmp');temporary.write_text(stream.getvalue(),encoding='utf8');temporary.replace(config_path)

    jobs_path=home/'cron/jobs.json'; jobs=json.loads(jobs_path.read_text(encoding='utf8')); old=deepcopy(jobs)
    script_jobs=[j for j in jobs['jobs'] if j.get('no_agent') is True and j.get('script') in ('collection-reminder.py','collection-forecast.py')]
    assert len(script_jobs)==2
    for job in script_jobs:job['interpreter']=str(interpreter)
    expected_jobs=deepcopy(old)
    for job in expected_jobs['jobs']:
        if job['id'] in {j['id'] for j in script_jobs}:job['interpreter']=str(interpreter)
    assert jobs==expected_jobs
    temporary=jobs_path.with_suffix('.single-v1.tmp');temporary.write_text(json.dumps(jobs,ensure_ascii=False,indent=2),encoding='utf8');temporary.replace(jobs_path)
    assert all(digest(home/p)==value for p,value in protected.items())
    result={'changed_at':datetime.now(timezone.utc).isoformat(),'interpreter':str(interpreter),
            'mcp_commands_updated':changed,'cron_interpreters_updated':2,'cron_jobs_retained':len(jobs['jobs']),
            'schedules_targets_and_payloads_unchanged':True,'identity_credentials_retained':True,
            'protected_hashes':protected,'config_sha256':digest(config_path),'cron_sha256':digest(jobs_path),
            'backup':str(backup),'business_writes':0}
    (home/'state/collection-ops/single-v1-config.private.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps({'mcp_commands_updated':len(changed),'cron_interpreters_updated':2,'schedules_and_targets_unchanged':True}))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for name in ('home','backup'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args();consolidate(args.home.resolve(),args.backup.resolve())

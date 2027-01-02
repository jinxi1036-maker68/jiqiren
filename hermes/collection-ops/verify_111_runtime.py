"""Read-only checks after the single-profile source gateway changes versions."""
from contextlib import closing
from datetime import datetime, timezone
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
from ruamel.yaml import YAML


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def check(home, backup):
    if not __debug__:
        raise RuntimeError('Assertions must be enabled')
    cfg = lambda p: YAML(typ='safe').load((p/'config.yaml').read_text(encoding='utf-8-sig'))
    previous,current = cfg(backup),cfg(home)
    for k in ('model','auxiliary','agent'):
        assert previous[k] == current[k], k
    assert previous['platforms']['feishu']==current['platforms']['feishu']
    assert {k for k,v in current['platforms'].items() if v.get('enabled')} == {'feishu'}
    extra = current['platforms']['feishu']['extra']
    groups = extra['group_allowed_chats']
    assert groups and all(extra['group_rules'][k].get('policy') == 'open' and
                          extra['group_rules'][k].get('require_mention') is True for k in groups)
    assert current.get('gateway', {}).get('group_sessions_per_user', True)
    for server, settings in current['mcp_servers'].items():
        assert {k:v for k,v in settings.items() if k != 'command'} == {
            k:v for k,v in previous['mcp_servers'][server].items() if k != 'command'}
    assert current['mcp_servers'].keys() == previous['mcp_servers'].keys()
    assert current['plugins']['enabled']==previous['plugins']['enabled']
    assert not current['plugins']['auto_apply'] and not current['display']['prompt_suggestions']
    assert current['compression']['prepare_ahead'] and not current['cron']['proactive']
    assert not current['auxiliary']['background_review']['enabled']
    for key in ('.env','SOUL.md','memories/MEMORY.md','memories/USER.md'):
        assert digest(home/key)==digest(backup/key),key
    target=read(home/'state/gateway-runtime.json')
    engine=Path(target['repo_path'])
    assert target['version']=='1.1.1' and target['launch_kind']=='source_pm'
    commit=subprocess.check_output(['git','-C',str(engine),'rev-parse','HEAD'],text=True).strip()
    assert commit=='4f19896848cf7d09d934ec99c12f1c2e6c7de6ec'
    g=read(home/'gateway_state.json')
    beat=read(home/'state/gateway.heartbeat')
    identity = read(home/'gateway.pid')
    assert identity['kind']=='hermes-gateway' and Path(identity['hermes_home']).resolve()==home
    assert beat['pid']==g['pid']==identity['pid']
    watchdog = (home/'state/watchdog.heartbeat').read_text(encoding='ascii').strip()
    assert 0 <= (datetime.now(timezone.utc)-datetime.fromisoformat(watchdog)).total_seconds()<120
    assert 0 <= (datetime.now(timezone.utc)-datetime.fromisoformat(beat['updated_at'])).total_seconds()<90
    assert g['gateway_state']=='running' and g['code_version']==target['version']
    assert {k:v['state'] for k,v in g['platforms'].items() if v.get('writer_pid')==g['pid']}=={'feishu':'connected'}
    mcp=current['mcp_servers']['company_feishu_bitable']
    interpreter=Path(mcp['command'])
    assert interpreter.is_file() and interpreter.is_relative_to(home/'installs')
    assert mcp['enabled']
    install=hashlib.sha256(str(engine.resolve()).encode()).hexdigest()[:16]
    selected=read(home/'installs'/install/'facts.json')['packages']['venv']
    assert interpreter.resolve()==(Path(selected['environment'])/'Scripts/python.exe').resolve()
    def jobs(p):
        return {j['id']:j for j in read(p/'cron/jobs.json')['jobs']}
    before,after=jobs(backup),jobs(home)
    assert after.keys()==before.keys()
    for key,job in after.items():
        for k in ('name','schedule','enabled','no_agent','prompt','origin','script','deliver','deliver_to'):
            assert job.get(k)==before[key].get(k),k
        if job.get('enabled') and job.get('script'):
            assert Path(job['interpreter'])==interpreter
    manifest = read(backup/'manifest.private.json')
    assert manifest['databases'] and all(x['restore_verified'] for x in manifest['databases'].values())
    parent = Path(manifest.get('parent_recovery_point', backup))
    for root, folder in [(backup,'plugins/company_collection_learning'),
                         (backup,'plugins/company_feishu_crosschat'),
                         (backup,'tools/company-collection-ops'),
                         (parent,'tools/company-feishu-bitable')]:
        code = [p for p in (root/folder).rglob('*') if p.suffix in {'.mjs','.py','.ps1'}]
        assert code, folder
        for file in code:
            assert digest(home/file.relative_to(root))==digest(file), folder
    for folder in ('operations','messages'):
        rel=Path('state/collection-ops')/folder
        for p in (backup/rel).glob('*.private.json'):
            assert digest(home/rel/p.name)==digest(p),folder
    def connect(p):
        return sqlite3.connect((p/'state.db').as_uri()+'?mode=ro',uri=True)
    with closing(connect(backup)) as old, closing(connect(home)) as new:
        for table in ('messages','sessions','system_prompts'):
            sql='SELECT count(*) FROM '+table
            assert new.execute(sql).fetchone()[0]>=old.execute(sql).fetchone()[0],table
        for row in old.execute('SELECT id,content FROM messages ORDER BY id DESC LIMIT 10'):
            assert new.execute('SELECT id,content FROM messages WHERE id=?',(row[0],)).fetchone()==row
    return dict(version=g['code_version'],pid=g['pid'],heartbeat=True,feishu=True,
                enabled_jobs=sum(bool(j['enabled']) for j in after.values()),history_sample=True,
                tools_interpreter_matches=True,approved_groups=len(groups),watchdog=True,tool_files_unchanged=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--home',type=Path,required=True)
    parser.add_argument('--backup',type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(check(args.home.resolve(),args.backup.resolve())))

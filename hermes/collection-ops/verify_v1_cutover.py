"""Read-only acceptance of the formal v1 gateway and retained business state."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess


def verify(home, engine, backup):
    from ruamel.yaml import YAML
    yaml=YAML(typ='safe')
    current=yaml.load((home/'config.yaml').read_text(encoding='utf8'))
    previous=yaml.load((backup/'config.yaml').read_text(encoding='utf8'))
    state=json.loads((home/'gateway_state.json').read_text(encoding='utf8'))
    heartbeat=json.loads((home/'state/gateway.heartbeat').read_text(encoding='utf8'))
    platforms={k:v['state'] for k,v in state['platforms'].items() if v.get('writer_pid')==state['pid']}
    assert state['code_version']=='1.0.0' and state['gateway_state']=='running'
    assert platforms=={'feishu':'connected'},platforms
    assert heartbeat['pid']==state['pid']
    assert (datetime.now(timezone.utc)-datetime.fromisoformat(heartbeat['updated_at'])).total_seconds()<90
    assert [str(k) for k,v in current['platforms'].items() if v.get('enabled') is True]==['feishu']
    assert current['model']==previous['model']
    assert (home/'.env').read_bytes()==(backup/'.env').read_bytes()
    assert (home/'SOUL.md').read_bytes()==(backup/'SOUL.md').read_bytes()
    assert current['auxiliary']['background_review']['enabled'] is False
    assert all(n in current['plugins']['enabled'] for n in ['feishu','company_collection_learning','company_feishu_crosschat'])
    commit=subprocess.check_output(['git','-C',str(engine),'rev-parse','HEAD'],text=True).strip()
    assert commit=='2e0157dd930767521e3f9ed1a7f61a7b59a0576d'
    # The live gateway and PowerShell may be upgraded while Git Bash still
    # resolves ~/bin/hermes to an old tree. Check both entry points explicitly.
    windows_cli=subprocess.check_output([str(home/'bin/hermes.exe'),'--version'],
        text=True,encoding='utf8',errors='replace',timeout=30)
    bash=Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'Git/bin/bash.exe'
    bash_cli=subprocess.check_output([str(bash),'-lc','command -v hermes; hermes --version'],
        cwd=str(home),text=True,encoding='utf8',errors='replace',timeout=30)
    for output in (windows_cli,bash_cli):
        assert 'Hermes Agent v1.0.0 ' in output and str(engine) in output, output
    cli_checks={'windows':'1.0.0','git_bash':'1.0.0','bash_entry':bash_cli.splitlines()[0]}
    old_jobs=json.loads((backup/'cron/jobs.json').read_text(encoding='utf8'))['jobs']
    new_jobs=json.loads((home/'cron/jobs.json').read_text(encoding='utf8'))['jobs']
    old_by_id={j['id']:j for j in old_jobs};new_by_id={j['id']:j for j in new_jobs}
    assert old_by_id.keys()==new_by_id.keys()
    for key in old_by_id:
        for field in ('name','schedule','origin','script','no_agent','enabled'):
            assert old_by_id[key].get(field)==new_by_id[key].get(field),(key,field)
    cleanup_checks={}
    cleanup_file=home/'state/collection-ops/legacy-cleanup.private.json'
    if cleanup_file.exists():
        cleanup=json.loads(cleanup_file.read_text(encoding='utf-8-sig'))
        assert all(not Path(p).exists() for p in cleanup['targets']), 'A retired artifact remains'
        migrated=json.loads((home/'state/collection-ops/single-v1-config.private.json').read_text(encoding='utf8'))
        assert current['mcp_servers']['company_feishu_bitable']['command']==migrated['interpreter']
        assert all(j['interpreter']==migrated['interpreter'] for j in new_jobs if j.get('script'))
        entries={str(Path(p).resolve()).casefold() for p in subprocess.check_output(['where.exe','hermes'],text=True).splitlines() if p.strip()}
        assert entries=={str((home/'bin/hermes.exe').resolve()).casefold()},entries
        assert not list(home.parent.glob('hermes-agent-v0.*'))
        cleanup_checks={'retired_artifacts_absent':len(cleanup['targets']),'one_windows_entry':True,
                        'mcp_and_cron_use_v1_environment':True}
    with closing(sqlite3.connect((backup/'state.db').as_uri()+'?mode=ro',uri=True)) as old:
        counts={table:old.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in ('sessions','messages','system_prompts')}
        sample=old.execute('SELECT id,content FROM messages ORDER BY id DESC LIMIT 10').fetchall()
    with closing(sqlite3.connect((home/'state.db').as_uri()+'?mode=ro',uri=True)) as new:
        after={table:new.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in counts}
        for table in counts:
            assert after[table]>=counts[table],(table,counts[table],after[table])
        retained=[new.execute('SELECT id,content FROM messages WHERE id=?',(row[0],)).fetchone() for row in sample]
        assert retained==sample
    result={'version':'1.0.0','commit':commit,'pid':state['pid'],'platforms':platforms,'cli_checks':cli_checks,'cleanup_checks':cleanup_checks,
            'heartbeat_fresh':True,'model_and_credentials_retained':True,'identity_retained':True,
            'cron_jobs_retained':len(new_jobs),'before_counts':counts,'after_counts':after,
            'old_message_sample_retained':True,'backup':str(backup),'checked_at':datetime.now(timezone.utc).isoformat()}
    target=home/'state/collection-ops/v1-cutover.private.json'
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for n in ('home','engine','backup'):
        p.add_argument('--'+n,type=Path,required=True)
    a=p.parse_args();verify(a.home.resolve(),a.engine.resolve(),a.backup.resolve())

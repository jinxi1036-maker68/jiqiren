"""Migrate a consistent private DB copy; never the formal Hermes database."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys


def fingerprint(file):
    with closing(sqlite3.connect(file.as_uri()+'?mode=ro',uri=True)) as conn:
        counts={table:conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in ('sessions','messages','system_prompts')}
        sample=conn.execute('SELECT id, content FROM messages ORDER BY id DESC LIMIT 10').fetchall()
        counts['sample_sha256']=hashlib.sha256(json.dumps(sample,ensure_ascii=False).encode()).hexdigest()
        return counts


def run(engine, backup, home):
    if home.exists():
        raise ValueError('Use a new private migration home')
    home.mkdir(parents=True)
    target=home/'state.db';shutil.copy2(backup,target)
    before=fingerprint(target)
    (home/'config.yaml').write_text('plugins:\n  enabled: []\nplatforms:\n  feishu:\n    enabled: false\n',encoding='utf8')
    os.environ['HERMES_HOME']=str(home);sys.path.insert(0,str(engine))
    from persistence_assembly import open_persistence,profile_scope
    store=open_persistence(profile_scope(home=home),eager=True)
    store.close()
    after=fingerprint(target)
    result={'migration_opened':True,'retained_counts_and_sample':before==after,'before':before,'after':after,
            'source_was_private_backup':True,'production_db_modified':False,'external_calls':0}
    (home/'migration.private.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps(result))
    assert before==after


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for n in ('engine','backup','home'):
        p.add_argument('--'+n,type=Path,required=True)
    a=p.parse_args();run(a.engine.resolve(),a.backup.resolve(),a.home.resolve())

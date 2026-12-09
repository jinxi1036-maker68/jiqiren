"""Capture the drained gateway's final SQLite generation before the new engine opens it."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
from datetime import datetime, timezone


def capture(home,destination):
    destination.mkdir(parents=True,exist_ok=False)
    result={'drained_at':datetime.now(timezone.utc).isoformat(),'databases':{}}
    for source in sorted(home.glob('*.db')):
        target=destination/source.name
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as reader:
            with closing(sqlite3.connect(target)) as writer:
                reader.backup(writer)
                assert writer.execute('PRAGMA quick_check').fetchall()==[('ok',)]
        sha=hashlib.sha256()
        with target.open('rb') as stream:
            for block in iter(lambda:stream.read(1024*1024),b''):sha.update(block)
        result['databases'][source.name]={'sha256':sha.hexdigest(),'quick_check':'ok'}
        print('Final data captured: '+source.name,flush=True)
    (destination/'manifest.private.json').write_text(json.dumps(result,indent=2),encoding='utf8')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--home',type=Path,required=True);p.add_argument('--destination',type=Path,required=True)
    a=p.parse_args();capture(a.home.resolve(),a.destination.resolve())

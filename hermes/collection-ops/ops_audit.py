"""Aggregate-only audit on a verified backup. No prompts, names or IDs in output."""
from collections import Counter
import json
from pathlib import Path
import sqlite3
from contextlib import closing
from statistics import median
from datetime import datetime
import argparse
from learning_plugin.operations_view import daily_numbers, annotated_daily


def audit(backup, now):
    root = backup/'state/collection-ops'
    manifest = json.loads((backup/'manifest.private.json').read_text('utf8'))
    if not manifest['databases']['state.db']['restore_verified']:
        raise ValueError('Verified snapshot required')
    summary = {}
    with closing(sqlite3.connect((backup/'state.db').as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        for days in (7,30):
            rows = db.execute("""SELECT m.session_id,m.role,m.timestamp,m.tool_name,
                       CASE WHEN m.role='user' THEN substr(m.content,1,1001) ELSE '' END,
                       length(m.content),m.finish_reason
                       FROM messages m JOIN sessions s ON m.session_id=s.id
                       WHERE s.source='feishu' AND m.timestamp BETWEEN ? AND ? ORDER BY m.id""",
                       (now-86400*days,now))
            tools, roles = Counter(), Counter()
            starts, elapsed, first = {}, [], []
            seen = set()
            matches = candidates = 0
            for sid,role,stamp,tool,text,length,reason in rows:
                roles[role]+=1
                if role=='user':
                    starts[sid]=stamp
                    seen.discard(sid)
                    if text and '设备' in text and '人均' in text and '明天' in text:
                        candidates+=1
                        matches+=int(bool(length<=1000 and (daily_numbers(text) or annotated_daily(text))))
                elif role=='tool':
                    tools[tool if tool in ('terminal','write_file','execute_code','collection_task',
                                         'collection_review','read_file','process_manage') else 'other']+=1
                elif role=='assistant' and sid in starts and length and stamp>=starts[sid]:
                    if sid not in seen:
                        first.append(stamp-starts[sid])
                        seen.add(sid)
                    if reason=='stop':
                        elapsed.append(stamp-starts.pop(sid))
            summary[days]=dict(roles=roles,tools=tools,recognized_daily=matches,
                               daily_candidates=candidates,paired_stop=len(elapsed),
                               initial_record_median_s=round(median(first),2) if first else None,
                               stop_record_median_s=round(median(elapsed),2) if elapsed else None)
        summary['db_MiB']=round((backup/'state.db').stat().st_size/1048576,2)
        summary['free_pages']=db.execute('PRAGMA freelist_count').fetchone()[0]
    samples=[]
    for file in (root/'health').glob('day-*.jsonl'):
        for line in file.read_text(encoding='utf8').splitlines():
            try:
                record=json.loads(line)
            except ValueError:
                continue
            if record.get('current_sample') and record.get('at',0)>=now-604800:
                samples.append(record['tree_private_mb'])
    if samples:
        summary['tree_MiB']=dict(samples=len(samples),median=median(samples),peak=max(samples))
    return summary


if __name__=='__main__':
    args=argparse.ArgumentParser()
    args.add_argument('--backup',type=Path,required=True)
    backup=args.parse_args().backup.resolve()
    created=json.loads((backup/'manifest.private.json').read_text('utf8'))['created_at']
    print(json.dumps(audit(backup, datetime.fromisoformat(created).timestamp())))

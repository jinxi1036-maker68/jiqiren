from datetime import datetime
import json
from pathlib import Path
import runpy
import tempfile
import unittest
import sys
import os

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import cron_collection as cron
from feishu_send import Feishu, ApiError, atomic_json

DAY = '2026-12-12'
TIME = datetime.fromisoformat(DAY+'T16:00:00+08:00').timestamp()


class API:
    def __init__(self):
        self.before = True
        self.after = False
        self.posts = []
        self.history = False

    def is_member(self,chat):
        return chat == 'team'

    def find_today(self,chat,day,text):
        if self.before:
            raise ApiError('outcome_unknown')
        self.previous = dict(receive_id=chat,content=json.dumps(dict(text=text)))
        return (['m'] if self.history else []),True

    def call(self,method,path,params=None,body=None):
        if method == 'POST':
            self.posts.append(body)
            if self.after:
                raise ApiError('outcome_unknown')
            return {'data':{'message_id':'m'}}
        item = self.posts[0] if self.posts else self.previous
        return {'data':{'items':[dict(message_id='m',chat_id=item['receive_id'], body=item)]}}


class TestRecovery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.api = API()
        info = dict(owner_dm='owner',forecast_group='team',message_target_kinds={'owner':'direct','team':'group'},
                    forecast_authorization='existing',reminder_authorization='existing')
        atomic_json(self.home/'tools/company-collection-ops/runtime.private.json',info)
        atomic_json(self.home/'cron/jobs.json',{'jobs':[dict(script='collection-forecast.py',enabled=True,no_agent=True,state='scheduled')]})

    def run_at(self,delay):
        return cron.deliver(self.home,'forecast',DAY,recovery=bool(delay),clock=lambda:TIME+delay,client=lambda home:self.api)

    def forecast(self):
        atomic_json(self.home/'cron/production-forecast'/f'{DAY}.json',dict(date=DAY,people=1,est_hours=2,avg_eff=2))

    def missed(self, delay=180, **updates):
        job = dict(script='collection-forecast.py',enabled=True,no_agent=True,state='scheduled',
                   last_status='error',last_run_at=DAY+'T16:00:09+08:00',
                   last_error='Script execution failed: [WinError 1455] pagefile',
                   schedule={'kind':'cron','expr':'0 16 * * *'})
        job.update(updates)
        atomic_json(self.home/'cron/jobs.json',{'jobs':[job]})
        self.api.before=False
        return cron.deliver(self.home,'forecast',DAY,recovery=True,check_start=True,
                            clock=lambda:TIME+delay,client=lambda home:self.api)

    def test_missing_ticket_dm_once(self):
        self.assertEqual(self.missed(50),'grace')
        self.assertEqual(self.missed(),'verified')
        self.assertEqual(self.missed(240),'verified')
        self.assertEqual(len(self.api.posts),1)

    def test_no_automatic_group_start(self):
        self.forecast()
        self.assertEqual(self.missed(),'review_group')
        self.assertFalse(self.api.posts)

    def test_recovery_no_late_or_unknown_writes(self):
        self.assertEqual(self.missed(1800),'expired_no_receipt')
        self.assertEqual(self.missed(enabled=False),'disabled_or_changed')
        self.assertEqual(self.missed(last_error='timeout'),'review_missing_receipt')
        self.assertEqual(self.missed(last_run_at='2026-12-11T16:00:00+08:00'),'review_missing_receipt')
        self.assertEqual(self.missed(schedule={'expr':'5 16 * * *'}),'disabled_or_changed')
        self.assertFalse(self.api.posts)

    def test_no_duplicate_from_history(self):
        self.api.history=True
        self.assertEqual(self.missed(),'verified')
        self.assertFalse(self.api.posts)

    def test_launch_failure_dm_ambiguous(self):
        self.api.after=True
        self.assertEqual(self.missed(),'pending')
        self.assertEqual(self.missed(500),'pending')
        self.assertEqual(self.missed(1900),'review')
        self.assertEqual(len(self.api.posts),1)

    def test_preflight_loss_retry_and_dedupe(self):
        self.assertEqual(self.run_at(60),'absent')
        self.assertEqual(self.run_at(0),'pending')
        self.api.before=False
        self.assertEqual(self.run_at(5),'pending')
        self.assertEqual(self.run_at(120),'verified')
        self.assertEqual(self.run_at(240),'verified')
        self.assertEqual(len(self.api.posts),1)

    def test_response_lost_only_reconcile(self):
        self.api.before=False
        self.api.after=True
        self.assertEqual(self.run_at(0),'pending')
        self.assertEqual(self.run_at(120),'pending')
        self.api.history=True
        self.assertEqual(self.run_at(500),'verified')
        self.assertEqual(len(self.api.posts),1)

    def test_changed_data_no_escalation_to_group(self):
        self.run_at(0)
        self.api.before=False
        self.forecast()
        self.assertEqual(self.run_at(180),'review')
        self.assertFalse(self.api.posts)

    def test_late_group_query_only(self):
        self.forecast()
        self.run_at(0)
        self.api.before=False
        self.assertEqual(self.run_at(180),'pending')
        self.assertEqual(self.run_at(15000),'review')
        self.assertEqual(self.run_at(86400),'expired')
        self.assertFalse(self.api.posts)

    def test_full_pagination_and_stuck_cursor(self):
        api = object.__new__(Feishu)
        api.app_id='app'
        calls=[]
        def page(*args):
            calls.append(1)
            m = dict(body={'content':'{"text":"ok"}'},sender={'id':'app'},message_id='m')
            return {'data':dict(items=[m] if len(calls)==5 else [],has_more=len(calls)<5,page_token=str(len(calls)))}
        api.call=page
        self.assertEqual(api.find_today('owner',DAY,'ok'),(['m'],True))
        self.assertEqual(len(calls),5)
        api.call=lambda *a: {'data':dict(items=[],has_more=True,page_token='stuck')}
        self.assertEqual(api.find_today('owner',DAY,'ok'),([],False))

    def test_forecast_short_date_and_conflict(self):
        from feishu_send import same_text
        full='产能预告（当天 2026/12/12）\n预估采集数据 12h'
        short=full.replace('2026/','')
        self.assertTrue(same_text(short,full,DAY))
        self.assertFalse(same_text(short.replace('12h','1h'),full,DAY))
        self.assertFalse(same_text(short,full,'2026-12-13'))
        api=object.__new__(Feishu)
        api.app_id='app'
        api.call=lambda *a: {'data':dict(items=[dict(sender={'id':'app'},message_id='test',
                body={'content':json.dumps(dict(text=short))})],has_more=False)}
        self.assertEqual(api.find_today('owner',DAY,full),(['test'],True))
        with self.assertRaises(ValueError):
            api.find_today('owner',DAY,full+'x')

    def test_rate_limit(self):
        self.assertGreaterEqual(cron._delay(ApiError(429,'800'),1),800)

    def test_history_bounded(self):
        handler=runpy.run_path(str(ROOT/'collection_health/handler.py'))
        link=handler['Link']()
        for day in range(9):
            now=TIME+day*86400
            atomic_json(self.home/'state/gateway-memory.json',dict(pid=os.getpid(),sampled_at=now,
                root_private_mb=1,tree_private_mb=2,idle=True,process_count=1,high=False))
            handler['capture'](self.home,now,link,True,{})
        files=list(self.home.rglob('*.jsonl'))
        self.assertEqual(len(files),7)
        self.assertTrue(all(len(f.read_text().splitlines())==1 for f in files))

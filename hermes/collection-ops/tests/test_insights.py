from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
import json
import sqlite3
import tempfile
import unittest
from learning_plugin.insights import facts, overview, series, local
from learning_plugin.desk import direct
from types import SimpleNamespace


class InsightTests(unittest.TestCase):
    now=datetime.fromisoformat('2026-12-26T15:00:00+08:00')
    text='今天上了3个人，可用设备4台，异常1台，人均录制3.5个小时，明天预计上人5个人'

    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.home=Path(td.name)
        path=self.home/'tools/company-feishu-crosschat/policy.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(dict(owner_dm_chat_id='dm',owner_user_id='owner')))
        self.db=sqlite3.connect(self.home/'state.db')
        self.addCleanup(self.db.close)
        self.db.executescript("""
        create table sessions(id,source,chat_type,chat_id,user_id);
        insert into sessions values(1,'feishu','dm','dm','owner'),(2,'feishu','group','g','owner'),(3,'feishu','dm','dm','other');
        create table messages(session_id,timestamp,content,role);
        """)

    def add(self,n,person=1,text=None):
        self.db.execute('insert into messages values(?,?,?,?)',
                        (person,(self.now-timedelta(days=n)).timestamp(),text or self.text,'user'))
        self.db.commit()

    def test_scope_conflicts_and_calendar(self):
        self.add(0);self.add(0);self.add(1,2);self.add(2,3);self.add(7)
        self.add(3);self.add(3,1,self.text.replace('3.5','2'))
        rows,skipped=series(self.home,self.now)
        self.assertEqual((len(rows),skipped),(1,1))
        self.assertEqual(rows[self.now.date()],(3,Decimal('3.5'),4,1,5))
        self.assertIn('暂不能',overview(rows,skipped,self.now,True))

    def test_median_and_device_gap(self):
        for i in range(3):
            self.add(i)
        self.assertIn('17.5小时',local(self.home,'明日产能测算',self.now))
        self.assertIn('缺口',local(self.home,'明日产能测算',self.now))
        self.assertIn('暂不能',local(self.home,'明日产能测算',self.now+timedelta(days=1)))

    def test_owner_scope(self):
        self.assertIsNone(direct(self.home,SimpleNamespace(text='近七天采集分析'),'group',self.now))
        self.assertIsNone(facts(self.text+'，说错了，改为2人'))
        self.assertIsNone(local(self.home,'生成日报草稿'+self.text+'直接发群',self.now))
        self.assertIn('10.5小时',local(self.home,'生成日报草稿'+self.text,self.now))

    def test_billing_and_quality(self):
        self.assertIn('差额70.00元',local(self.home,'核算项目有效4小时每小时20元成本10元',self.now))
        self.assertIn('未超过',local(self.home,'核算质检总时长100秒无效20秒',self.now))
        self.assertIn('请核对',local(self.home,'核算质检总时长10秒无效20秒',self.now))
        self.assertIsNone(local(self.home,'核算项目有效4小时每小时20元成本10元去付款',self.now))

    def test_same_tool_requires_success(self):
        from learning_plugin import _outcome, _method
        _outcome('a','terminal',True)
        self.assertIsNone(_outcome('b','terminal',False))
        self.assertIsNone(_outcome('a','write_file',False))
        self.assertEqual(_outcome('a','terminal',False),'retry_observed')
        self.assertIsNone(_method('a'))
        self.assertIsNone(_outcome('a','terminal',False))

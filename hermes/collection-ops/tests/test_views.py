from datetime import datetime
import tempfile
from pathlib import Path
import unittest
from learning_plugin.operations_view import answer, daily_numbers, context
from collection_health.handler import host_pressure
from cron_collection import refresh_summary
from feishu_send import atomic_json

class Views(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home/'state/collection-ops'
        self.now = datetime.fromisoformat('2026-12-26T20:30:00+08:00')
        self.text = '今天上了6个人，可用设备9台，异常1台，人均录制3.5个小时，人效降低的原因无，场景没有变，明天预计上人8个人'

    def test_math(self):
        reply = answer(self.home,'核算日报：'+self.text,self.now)
        self.assertIn('推算21.0小时', reply)
        self.assertIn('明日预计8人',reply)
        self.assertIsNone(answer(self.home,'核算日报'+self.text+'直接发群',self.now))
        self.assertIn('回读',context(self.home,self.text+'直接发群',self.now))

    def test_no_partial(self):
        for t in ('昨天'+self.text,self.text+'其实是5人',self.text+'场景增加',
                  self.text.replace('3.5','35'),self.text.replace('9台','九台')):
            self.assertIsNone(daily_numbers(t))

    def test_ambiguous_work(self):
        atomic_json(self.root/'operations/test.private.json',
                    dict(items={'a':dict(status='verified'),'b':dict(status='submitted')}))
        self.assertIn('待核对2条',answer(self.home,'采集待办',self.now))
        self.assertIsNone(answer(self.home,'采集待办并发群',self.now))

    def test_stale_sample(self):
        atomic_json(self.root/'health/latest.json',dict(current_sample=True,at=0))
        self.assertIn('过期',answer(self.home,'小优健康状态',self.now))

    def test_aggregate(self):
        f=self.root/'lessons/test.private.json'
        atomic_json(f,dict(status='candidate',kind='tool_failure',summary='private error'))
        refresh_summary(self.home,self.now.timestamp())
        self.assertNotIn('private error',(self.root/'summary.private.json').read_text())
        self.assertTrue(f.exists())

    def test_pressure(self):
        sample = host_pressure()
        if sample:
            self.assertTrue(0 <= sample['commit_pct'] <= 100)

    def test_methods(self):
        from learning_plugin import _method
        _method('one','terminal')
        self.assertIsNone(_method('two'))
        self.assertIn('对账',_method('one'))
        self.assertIsNone(_method('one'))

    def test_receipts_are_separate(self):
        atomic_json(self.home/'tools/company-collection-ops/runtime.private.json',
                    dict(owner_dm='me',forecast_group='team'))
        atomic_json(self.root/'messages/test.private.json',
                    dict(identity=['2026-12-26','forecast-missing','me','v1'],
                         status='verified',message_id='abc'))
        t=answer(self.home,'今日运营概况',self.now)
        self.assertIn('预告发群未见回执',t)
        self.assertIn('缺数私聊已核实',t)
        self.assertIn('日报提醒未见回执',t)

    def test_new_scene_is_context_only(self):
        t = self.text.replace('场景没有变','场景增加了厂房')
        self.assertIn('推算21.0小时',context(self.home,t,self.now))
        self.assertIsNone(answer(self.home,'核算日报'+t,self.now))
        self.assertEqual(context(self.home,t.replace('场景增加了厂房','更正实际是7人'),self.now),'')

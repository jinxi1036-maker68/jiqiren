import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import patch
from learning_plugin.desk import access, direct, review, forecast_values, CN, receipt
from learning_plugin.quick import handle


class Desk(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.now = datetime(2026, 1, 2, 17, tzinfo=CN)
        self.event = Obj(user_id='u', message_id='example', timestamp=self.now,
                         source=Obj(chat_type='dm', chat_id='dm', is_bot=False, user_id='u', user_id_alt='alt'),
                         text='今天预估采集数据100个小时，投入人力20个人，平均人效5.5个小时')
        self.put('tools/company-feishu-crosschat/policy.json',
                 dict(owner_dm_chat_id='dm',owner_user_id='u',owner_union_id='alt'))
        self.put('tools/company-collection-ops/runtime.private.json',dict(owner_dm='dm',forecast_group='team'))
        self.file = self.home/'cron/production-forecast/2026-01-02.json'

    def put(self, name, value):
        f = self.home/name
        f.parent.mkdir(parents=True,exist_ok=True)
        f.write_text(json.dumps(value),encoding='utf8')

    def test_owner_and_group(self):
        auth = lambda: access(self.home, self.event, 'u', {'team'})
        self.assertEqual(auth(),'owner')
        self.event.source.user_id_alt='other'
        self.assertFalse(auth())
        self.event.source.chat_type='group'
        self.assertFalse(auth())
        self.event.source.chat_id='team'
        self.assertEqual(auth(),'group')
        self.event.user_id=''
        self.assertFalse(auth())
        self.event.user_id='u'
        self.event.source.is_bot=True
        self.assertFalse(auth())

    def test_no_group_forecast_or_private_totals(self):
        for action in ('forecast','receipt','daily','settlement'):
            with self.assertRaises(ValueError):
                review(dict(action=action),'group',self.home,self.event,self.now)
        self.assertFalse(self.file.exists())

    def test_forecast_preserves_spoken_total_and_never_replaces(self):
        self.assertIn('110',direct(self.home,self.event,'owner',self.now))
        saved=self.file.read_bytes()
        self.assertEqual(json.loads(saved)['est_hours'],100)
        self.assertIn('未补发',direct(self.home,self.event,'owner',self.now))
        self.event.text=self.event.text.replace('100','99')
        self.assertIn('未覆盖',direct(self.home,self.event,'owner',self.now))
        self.assertEqual(saved,self.file.read_bytes())

    def test_strict_match(self):
        for text in ['明天'+self.event.text,self.event.text+'发群',self.event.text+'？',
                     '举例'+self.event.text,'今天上了20个人，预估人效5.5个小时',self.event.text+'投入人力20人']:
            self.assertIsNone(forecast_values(text))
        self.assertIsNone(direct(self.home,self.event,'group',self.now))
        self.event.reply_to_text='quote'
        self.assertIsNone(direct(self.home,self.event,'owner',self.now))
        self.event.reply_to_text=None
        self.event.timestamp-=timedelta(days=1)
        self.assertIn('当天',direct(self.home,self.event,'owner',self.now))
        self.assertFalse(self.file.exists())

    def test_receipts_distinguish_destination_type_time_and_status(self):
        day=self.now.date().isoformat()
        for i,(when,kind,target,status) in enumerate([
                (day,'forecast-missing','dm','verified'), (day,'production-forecast','other','verified'),
                ('2026-01-01','production-forecast','team','verified'), (day,'production-forecast','team','submitted'),
                (day,'production-forecast','team','verified')]):
            self.put(f'state/collection-ops/messages/{i}.private.json',
                     dict(identity=[when,kind,target,'v1'],message_id='receipt',status=status))
            result=receipt(self.home,day)
            self.assertEqual(result['missing_reminder'],'verified')
            self.assertEqual(result['group']=='verified',i==4)

    def test_daily_no_inferred_platform_or_qa(self):
        data=dict(action='daily', business_date='2026-01-01',people=3,average_hours=2.5,total_hours=7)
        out=review(data,'owner')
        self.assertEqual(out['calculated_hours'],7.5)
        self.assertTrue(out['discrepancy'])
        self.assertIsNone(out['qa_hours'])
        for invalid in (dict(people=2.5),dict(people=True),dict(qa_hours=1),dict(platform_hours=2)):
            with self.assertRaises(ValueError):
                review({**data,**invalid},'owner')
        self.assertEqual(review(dict(data,qa_hours=0,qa_source='example'),'owner')['qa_hours'],0)

    def test_appeal_threshold_and_episodes(self):
        d=dict(action='qa',task_id='123',qa_source='progress',total_seconds=1000,invalid_seconds=200,
               episode_seconds=180,review_invalid=True)
        self.assertFalse(review(d,'group')['over_threshold'])
        d['invalid_seconds']=201
        self.assertTrue(review(d,'group')['episode_candidate'])
        self.assertFalse(review(dict(d,episode_seconds=179),'group')['episode_candidate'])
        self.assertFalse(review(dict(d,review_invalid=False),'group')['episode_candidate'])
        for invalid in (dict(task_id='name'),dict(total_seconds=0),dict(qa_source='')):
            with self.assertRaises(ValueError):
                review({**d,**invalid},'owner')

    def test_settlement_only_computes_supplied_values(self):
        result=review(dict(action='settlement',units=3,unit_rate=0.1,reported_amount=0.3),'owner')
        self.assertEqual(result['status'],'calculation_only')
        self.assertEqual(result['product'],'0.3')

    def test_decline_continue_and_ambiguous_ack(self):
        with patch('learning_plugin.desk.current',return_value=(self.home,self.event,'u',set(),'owner')), \
                patch('learning_plugin.quick.invoke') as call:
            for text in ('不用再建，我已经改好了','继续','我自己来','只写 SOP'):
                self.event.text=text
                self.assertIsNone(direct(self.home,self.event,'owner',self.now))
                self.assertEqual(json.loads(handle({'action':'create','mode':'execute'}))['status'],'blocked')
            call.assert_not_called()

    def test_usage_no_message_or_error_body(self):
        from learning_plugin import usage
        with patch('learning_plugin._home',return_value=self.home):
            usage.on_error(platform='feishu',status_code=429,error='private example')
            usage.on_response(platform='feishu',usage={'prompt_tokens':23,'input_tokens':8,'cache_read_tokens':15},
                              api_duration=1,user_message='sensitive')
        data=json.loads(next((self.home/'state/collection-ops/usage').glob('*.json')).read_text())
        self.assertEqual(data['rate_limited'],1)
        self.assertEqual(data['input_tokens'],8)
        self.assertEqual(data['prompt_tokens'],23)
        self.assertNotIn('private',str(data))
        self.assertNotIn('sensitive',str(data))

    def test_routing_is_adaptive_and_preserves_unknown_models(self):
        from learning_plugin.usage import adjust
        with patch('learning_plugin.desk.current',return_value=(self.home,self.event,'u',set(),'owner')):
            self.event.text='给模拟甲建一个收纳任务'
            args=dict(platform='feishu',model='agnes-3.0-flash')
            req={'reasoning_effort':'high'}
            self.assertEqual(adjust(req,**args)['request']['reasoning_effort'],'medium')
            self.assertIsNone(adjust({},**args))
            self.assertIsNone(adjust(req,platform='feishu',model='other'))
            self.event.text='查一下昨天的异常'
            self.assertIsNone(adjust(req,**args))
            self.assertEqual(req['reasoning_effort'],'high')

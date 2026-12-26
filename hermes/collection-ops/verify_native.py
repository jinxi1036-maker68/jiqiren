"""No-model native hook/config compatibility probe in a temporary Hermes home."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys


def verify(engine, home, source, crosschat=None):
    if home.exists():
        raise ValueError('Use a new isolated test home')
    (home / 'plugins').mkdir(parents=True)
    shutil.copytree(source / 'learning_plugin', home / 'plugins/company_collection_learning', ignore=shutil.ignore_patterns('__pycache__'))
    enabled = ['company_collection_learning']
    if crosschat:
        shutil.copytree(crosschat, home / 'plugins/company_feishu_crosschat', ignore=shutil.ignore_patterns('__pycache__'))
        enabled.append('company_feishu_crosschat')
    # No production .env, schedule, session, identity, or browser is copied.
    (home / 'config.yaml').write_text('plugins:\n  enabled: ' + json.dumps(enabled) + '\nplatforms:\n  feishu:\n    enabled: false\n    extra: {group_allowed_chats: [team], group_rules: {team: {policy: open, require_mention: true}}}\n  telegram:\n    enabled: false\nauxiliary:\n  background_review:\n    enabled: false\n', encoding='utf8')
    os.environ['HERMES_HOME'] = str(home)
    sys.path.insert(0, str(engine))
    from hermes_cli.plugins import get_plugin_manager
    manager = get_plugin_manager()
    manager.discover_and_load(force=True)
    assert manager.has_hook('pre_llm_call') and manager.has_hook('post_tool_call')
    assert 'collection_task' in manager._plugin_tool_names, 'Collection tool not registered'
    assert 'collection_review' in manager._plugin_tool_names
    if crosschat:
        assert 'company_feishu_crosschat' in manager._plugin_tool_names, 'Crosschat tool not registered'
    from hermes_cli.lifecycle import invoke_hook
    result = invoke_hook('pre_llm_call', user_message='不是改旧任务而是编写新版SOP，以后只用新任务',
                         session_id='synthetic-native', platform='feishu', turn_id='synthetic-turn')
    invoke_hook('post_tool_call', tool_name='terminal', args={}, result={'exit_code':1,'error':'synthetic native failure'},
                session_id='synthetic-native', tool_call_id='synthetic-call', status='error')
    from gateway.session_context import set_session_vars, clear_session_vars
    from gateway.platforms.event import MessageEvent
    from types import SimpleNamespace as NS
    from agent.turn_context import _collect_pre_llm_call_context
    policy = home/'tools/company-feishu-crosschat/policy.json'
    policy.parent.mkdir(parents=True,exist_ok=True)
    policy.write_text(json.dumps(dict(owner_dm_chat_id='dm',owner_user_id='u',owner_union_id='alt')))
    src = NS(chat_id='dm', chat_type='dm', user_id='u',user_id_alt='alt',is_bot=False)
    event = MessageEvent(text='收到',message_id='test',source=src,user_id='u')
    tokens=set_session_vars(platform='feishu',chat_id='dm',chat_type='dm',user_id='u',user_id_alt='alt',turn_event=event)
    try:
        blocks=[]
        _collect_pre_llm_call_context(NS(session_id='example',model='offline',platform='feishu'),
            effective_task_id='example',turn_id='demo',original_user_message='收到',messages=[],conversation_history=[],blocks=blocks)
        assert blocks == ['收到。'], blocks
        (home/'tools/company-collection-ops').mkdir(exist_ok=True)
        (home/'tools/company-collection-ops/runtime.private.json').write_text(
            json.dumps(dict(owner_dm='dm',forecast_group='team')))
        for message, fragment in [('今日运营概况','平台记录'),('核算质检总时长100秒无效24秒','超过20%'),
                                  ('核算项目有效4小时每小时20元成本10元','70.00元'),
                                  ('生成日报草稿今天上了6个人，可用设备9台，异常1台，人均录制3.5个小时','21.0小时'),('采集待办','待核对'),
                                  ('小优近七天用量','模型响应'),('日报提醒发了吗','未查到'),
                                  ('核算日报今天上了6个人，可用设备9台，异常1台，人均录制3.5个小时','21.0小时')]:
            event.text = message
            replies = []
            _collect_pre_llm_call_context(NS(session_id='example',model='test-model',platform='feishu'),
                effective_task_id='example',turn_id='demo',original_user_message=message,
                messages=[],conversation_history=[],blocks=replies)
            assert len(replies) == 1 and fragment in replies[0], (message,replies)
        state = dict(pid=os.getpid(), gateway_state='running', code_version='1.2.3',
                     platforms={'feishu':dict(state='connected',writer_pid=os.getpid())})
        for message, expected in [('你现在运行的版本是什么版本', 'Hermes Agent v1.2.3'),
                                  ('你现在运行的hermes是什么版本的', 'Hermes Agent v1.2.3'),
                                  ('你是谁', '质检申诉'), ('你用的什么模型', 'test-model'),
                                  ('你现在是什么版本', '暂未核实')]:
            if expected == '暂未核实':
                state['pid'] += 1
            (home/'gateway_state.json').write_text(json.dumps(state))
            event.text = message
            replies = []
            _collect_pre_llm_call_context(NS(session_id='example',model='test-model',platform='feishu'),
                effective_task_id='example',turn_id='demo',original_user_message=message,
                messages=[],conversation_history=[],blocks=replies)
            assert len(replies)==1 and expected in replies[0], (message,replies)
        from hermes_plugins.company_collection_learning.desk import runtime_answer
        for text in ('查一下任务版本', '你是什么版本，帮我建单', '更新SOP版本', '继续'):
            assert runtime_answer(home,text,'test-model') is None
    finally:
        clear_session_vars(tokens)
    lessons = list((home / 'state/collection-ops/lessons').glob('*.private.json'))
    assert len(lessons) == 2, len(lessons)
    assert all(json.loads(p.read_text(encoding='utf8'))['status'] == 'candidate' for p in lessons)
    summary = {'native_hook_dispatch':True,'native_local_reply':True,'collection_review':True,'incremental_candidates':len(lessons),'full_transcript_reads':0,
               'external_writes':0,'model_calls':0,'crosschat_requested':bool(crosschat),
               'pre_turn_context':bool(result),'engine':str(engine)}
    (home / 'verification.private.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(summary,ensure_ascii=False))


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    for key in ('engine','home','source'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--crosschat',type=Path)
    a=parser.parse_args()
    verify(a.engine.resolve(),a.home.resolve(),a.source.resolve(),a.crosschat)

"""Offline upgrade check for the Feishu adapter, shared chat scopes and business tools."""
import argparse
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch


def verify(engine, installed, sample):
    if not __debug__:
        raise RuntimeError('Assertions must be enabled')
    os.environ['HERMES_HOME'] = str(sample)
    sys.path.insert(0, str(engine))
    for k in list(os.environ):
        if k.startswith(('FEISHU_', 'LARK_', 'COMPANY_FEISHU_', 'HERMES_SESSION_')):
            del os.environ[k]
    plugins = ['feishu','company_collection_learning','company_feishu_crosschat']
    for name in plugins:
        shutil.copytree(installed/'plugins'/name, sample/'plugins'/name,
                        ignore=shutil.ignore_patterns('__pycache__','.git','*.private.*','.env'))
    teams = ['team', 'north', 'east', 'south']
    policy = {'group_allowed_chats': teams,
              'group_rules': {t: {'policy': 'open', 'require_mention': True} for t in teams}}
    (sample/'config.yaml').write_text(json.dumps({
        'plugins':{'enabled':plugins,'auto_apply':False},
        'platforms':{'feishu':{'enabled':False,'extra':policy}},
        'gateway':{'group_sessions_per_user':True},'auxiliary':{'background_review':{'enabled':False}},
    }), encoding='utf8')
    from hermes_cli.plugins import get_plugin_manager
    from hermes_cli.lifecycle import invoke_hook
    from hermes_cli.middleware import apply_llm_request_middleware
    from gateway.platform_registry import platform_registry
    from gateway.session import Platform, SessionSource, build_session_key
    from gateway.platforms.event import MessageEvent
    from gateway.session_context import set_session_vars, clear_session_vars
    from gateway.control_socket import identify_gateway, query_gateway_control, pause_gateway_for_update
    assert all(callable(x) for x in (identify_gateway,query_gateway_control,pause_gateway_for_update))
    manager = get_plugin_manager()
    manager.discover_and_load(force=True)
    entry = platform_registry.get('feishu')
    assert entry is not None and entry.check_fn(), 'Feishu transport missing'
    assert {'company_feishu_crosschat','collection_task','collection_review'} <= set(manager._plugin_tool_names)
    assert all(manager.has_hook(h) for h in ('post_api_request','api_request_error','pre_llm_call','post_tool_call'))
    from gateway.authz_mixin import GatewayAuthorizationMixin
    from gateway.config import PlatformConfig
    adapter = entry.adapter_factory(PlatformConfig(enabled=False, extra=policy))
    adapter._bot_open_id = 'self'

    class Fixture(GatewayAuthorizationMixin):
        def _delivery_adapter_for(self, source):
            return adapter

        def _authorization_adapter(self, platform, profile):
            return adapter

        def _adapter_profile_for_source(self, source):
            return 'default'

    runner = Fixture()
    for chat in teams:
        for user in ('a', 'b'):
            source = SessionSource(platform=Platform('feishu'), chat_type='group',
                                   chat_id=chat, user_id=user, is_bot=False)
            sender = SimpleNamespace(sender_type='user', sender_id=SimpleNamespace(open_id=user))
            msg = SimpleNamespace(chat_type='group', chat_id=chat, message_type='text', content='{}',
                                  mentions=[SimpleNamespace(id=SimpleNamespace(open_id='self'))])
            assert adapter._admit(sender, msg) is None
            assert runner._is_user_authorized(source)
            msg.mentions = []
            assert adapter._admit(sender, msg) == 'group_policy_rejected'
    keys = set()
    for user, chat, actor, valid in [('a','team','a',True),('b','team','b',True),
                                     ('b','other','b',False),('a','team','',False)]:
        src = SessionSource(platform=Platform('feishu'),chat_type='group',chat_id=chat,
                            user_id=user,user_id_alt='alt-'+user,is_bot=False)
        if valid:
            keys.add(build_session_key(src))
        event = MessageEvent(source=src,text='查一下设备尾号',message_id='demo-'+user,user_id=actor)
        tokens = set_session_vars(platform='feishu',chat_type='group',chat_id=chat,
                                  user_id=user,actor_id=actor,turn_event=event)
        try:
            reply = invoke_hook('pre_llm_call', platform='feishu',user_message=event.text,session_id='demo')
            assert ('所有群成员' in str(reply)) == valid
            def effort():
                return apply_llm_request_middleware({'reasoning_effort':'high'},platform='feishu',
                                                    model='agnes-3.0-flash').payload['reasoning_effort']
            assert effort()==('medium' if valid else 'high')
            event.text='排查昨天的异常'
            assert effort()=='high'
            event.text='收到'
            result=invoke_hook('pre_llm_call',platform='feishu',user_message=event.text,session_id='demo')
            assert ('收到。' in str(result)) == valid
        finally:
            clear_session_vars(tokens)
    assert len(keys)==2
    table = runpy.run_path(str(installed/'tools/company-feishu-bitable/server.py'))
    for flag in (False,True):
        assert table['build_server'](SimpleNamespace(write_enabled=flag)) is not None
    sys.path.insert(0,str(installed/'tools/company-collection-ops'))
    from cron_collection import prepare
    config = sample/'tools/company-collection-ops/runtime.private.json'
    config.parent.mkdir(parents=True,exist_ok=True)
    config.write_text(json.dumps(dict(owner_dm='private',forecast_group='team',
                         forecast_authorization='example',reminder_authorization='example',
                         message_target_kinds={})),encoding='utf8')
    day='2026-01-03'
    assert prepare(sample,'reminder',day)[0]['target']=='private'
    assert prepare(sample,'forecast',day)[0]['message_type']=='forecast-missing'
    data=sample/'cron/production-forecast'/f'{day}.json'
    data.parent.mkdir(parents=True,exist_ok=True)
    data.write_text(json.dumps(dict(date=day,people=2,avg_eff=3,est_hours=5)),encoding='utf8')
    assert prepare(sample,'forecast',day)[0]['target']=='team'
    print(json.dumps(dict(adapter=True,mentions_admitted=8,unmentioned_ignored=8,actor_isolation=True,merged_sender_refused=True,
                          short_reply=True,reasoning=True,table_registered=True,schedules_prepared=True,
                          model_calls=0,sends=0,submissions=0)))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--engine',type=Path,required=True)
    parser.add_argument('--installed',type=Path,required=True)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='hermes-offline-') as temp, \
            patch.object(socket.socket,'connect',side_effect=RuntimeError('Offline check')):
        verify(args.engine.resolve(),args.installed.resolve(),Path(temp))

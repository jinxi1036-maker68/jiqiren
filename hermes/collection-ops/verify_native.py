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
    (home / 'config.yaml').write_text('plugins:\n  enabled: ' + json.dumps(enabled) + '\nplatforms:\n  feishu:\n    enabled: false\n  telegram:\n    enabled: false\nauxiliary:\n  background_review:\n    enabled: false\n', encoding='utf8')
    os.environ['HERMES_HOME'] = str(home)
    sys.path.insert(0, str(engine))
    from hermes_cli.plugins import get_plugin_manager
    manager = get_plugin_manager()
    manager.discover_and_load(force=True)
    assert manager.has_hook('pre_llm_call') and manager.has_hook('post_tool_call')
    assert 'collection_task' in manager._plugin_tool_names, 'Collection tool not registered'
    if crosschat:
        assert 'company_feishu_crosschat' in manager._plugin_tool_names, 'Crosschat tool not registered'
    from hermes_cli.lifecycle import invoke_hook
    result = invoke_hook('pre_llm_call', user_message='不是改旧任务而是编写新版SOP，以后只用新任务',
                         session_id='synthetic-native', platform='feishu', turn_id='synthetic-turn')
    invoke_hook('post_tool_call', tool_name='terminal', args={}, result={'exit_code':1,'error':'synthetic native failure'},
                session_id='synthetic-native', tool_call_id='synthetic-call', status='error')
    lessons = list((home / 'state/collection-ops/lessons').glob('*.private.json'))
    assert len(lessons) == 2, len(lessons)
    assert all(json.loads(p.read_text(encoding='utf8'))['status'] == 'candidate' for p in lessons)
    summary = {'native_hook_dispatch':True,'incremental_candidates':len(lessons),'full_transcript_reads':0,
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

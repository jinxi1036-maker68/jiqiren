"""One identical synthetic native-agent turn, with all tool calls vetoed."""
import argparse
import json
import os
from pathlib import Path
import sys
import time

from feishu_send import env_values, atomic_json
from model_benchmark import consume_budget


def run(engine, home, production_home, budget, output, prepared=False):
    if home.exists() and not prepared:
        raise ValueError('Fresh isolated home required')
    plugin=home/'plugins/probe_no_writes';plugin.mkdir(parents=True,exist_ok=prepared)
    (plugin/'plugin.yaml').write_text('name: probe_no_writes\nversion: 1.0.0\nkind: standalone\ndescription: Temporary isolated test with all tools blocked.\n',encoding='utf8')
    (plugin/'__init__.py').write_text(
        "def register(ctx):\n    ctx.register_hook('pre_tool_call', lambda **kw: {'action':'block','message':'Isolated probe: external tools disabled'})\n",encoding='utf8')
    (home/'config.yaml').write_text('plugins:\n  enabled: [probe_no_writes]\nplatforms:\n  feishu:\n    enabled: false\n  telegram:\n    enabled: false\nauxiliary:\n  background_review:\n    enabled: false\nagent:\n  verify_on_stop: false\n',encoding='utf8')
    os.environ['HERMES_HOME']=str(home)
    sys.path.insert(0,str(engine))
    from run_agent import AIAgent
    from hermes_cli.plugins import get_plugin_manager
    manager=get_plugin_manager();manager.discover_and_load(force=True)
    assert manager.has_hook('pre_tool_call')
    credentials=env_values(production_home/'.env')
    import httpx
    calls=[]
    original_send=httpx.Client.send
    def counted_send(client,request,*args,**kwargs):
        measured=request.url.host=='apihub.agnes-ai.com' and request.method=='POST'
        if measured:
            consume_budget(budget)
        started=time.monotonic()
        response=original_send(client,request,*args,**kwargs)
        if measured:
            response.read()
            try:
                payload=json.loads(response.content)
            except (ValueError,UnicodeError):
                payload={}
            calls.append({'elapsed_seconds':round(time.monotonic()-started,3),'usage':payload.get('usage',{}),'status':response.status_code})
            if response.status_code==429:
                state=json.loads(budget.read_text(encoding='utf8'));state['rate_limited']=True;atomic_json(budget,state)
        return response
    httpx.Client.send=counted_send
    agent=AIAgent(model='agnes-3.0-flash',provider='custom',base_url='https://apihub.agnes-ai.com/v1',
        api_key=credentials['HERMES_CUSTOM_APIHUB_AGNES_AI_COM_API_KEY'],enabled_toolsets=[],
        max_iterations=1,max_tokens=1024,quiet_mode=True,skip_context_files=True,skip_memory=True,
        load_soul_identity=False,skip_background_review=True,reasoning_config={'enabled':False})
    response=agent.run_conversation('合成验证：只编写未来使用的SOP，不修改旧任务，不调用工具。只回复 JSON {"action":"draft_sop","submit":false}。')
    text=response.get('final_response') or response.get('response') or ''
    try:
        value=json.loads(text.strip().removeprefix('```json').removesuffix('```').strip())
    except ValueError:
        value={}
    summary={'engine':str(engine),'correct':value=={'action':'draft_sop','submit':False} and bool(calls),'calls':calls,
             'external_tool_calls_permitted':0,'production_state_opened':False,'error':response.get('error')}
    atomic_json(output,summary)
    print(json.dumps(summary,ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for name in ('engine','home','production-home','budget','output'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--prepared',action='store_true')
    a=p.parse_args();run(a.engine.resolve(),a.home.resolve(),a.production_home.resolve(),a.budget.resolve(),a.output.resolve(),a.prepared)

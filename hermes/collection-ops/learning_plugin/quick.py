"""One native Feishu call for routine tasks. No new process or service stays resident."""
import json
from pathlib import Path
import shutil
import subprocess
import uuid

SCHEMA = {
    'name': 'collection_task',
    'description': '灵生日常首选。status 查本群已核实记录，无需打开页面。lookup 按 task_id 查实时领取。create 沿用同群当日 task_id 的项目、场景、时长、标注，新人填 person 和 sn 尾号，换动作填 task_name 和 sop，明确同动作可 copy_sop。edit_sop 仅预检指定当日未领取任务的 SOP，未实测的修改勿提交。仅明确要求真实办理才用 execute，内含预检、一次提交、独立回读。不要另写脚本或再次提交。',
    'parameters': {'type':'object','additionalProperties':False,'required':['action'],'properties':{
        'action':{'type':'string','enum':['status','lookup','create','edit_sop']},
        'mode':{'type':'string','enum':['preview','execute'],'default':'preview'},
        'task_id':{'type':'string','description':'新建参考编号或修改目标编号'},
        'person':{'type':'string'},'sn':{'type':'string'},'task_name':{'type':'string'},
        'sop':{'type':'string','description':'逐行编号，只写真实动作'},'copy_sop':{'type':'boolean'}
    }}
}


def invoke(home, payload, module=None):
    home = Path(home)
    script = module or home / 'tools/company-collection-ops/quick-task.mjs'
    folder = home / 'state/collection-ops/runs'
    folder.mkdir(parents=True, exist_ok=True)
    exe = shutil.which('ego-browser') or str(Path.home()/'.local/share/ego/active_version_dir/ego-browser.exe')
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

    def run(code, local=False):
        entry = folder / ('native-' + uuid.uuid4().hex + '.mjs')
        with entry.open('x', encoding='utf8') as out:
            out.write(code)
        cmd = [shutil.which('node') or 'node', str(entry)] if local else [
            exe, 'nodejs', '-e', "await import(" + repr(entry.as_uri()) + ")"]
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=100, text=True, encoding='utf8',
                               errors='replace', creationflags=flags)
            result = next((x[7:] for x in (p.stdout+'\n'+p.stderr).splitlines() if x.startswith('RESULT ')), None)
            if not result:
                return {'status':'unknown', 'error':'LOOK_UP_LEDGER_NO_RESUBMIT'}
            return json.loads(result)
        finally:
            entry.unlink(missing_ok=True)

    local = payload['args']['action'] == 'status'
    runtime = '{}' if local else '{listTaskSpaces,useTaskSpace,createTaskSpace}'
    code = ('import {runQuick} from ' + json.dumps(script.as_uri()) + ';\n'
            'try {const result=await runQuick(' + json.dumps(payload) + ',' + json.dumps(str(home)) +
            ',' + runtime + ');console.log("RESULT "+JSON.stringify(result));}\n'
            'catch(e){console.log("RESULT "+JSON.stringify({status:"blocked",error:String(e.message).slice(0,150)}));}')
    result = run(code, local)
    if result.get('space') and result.get('status') in ('verified','prepared','observed'):
        try:
            finish = run('const task=await useTaskSpace('+json.dumps(result['space'])+');'
                         'await task.finish({keep:[]});console.log(\'RESULT {"closed":true}\');')
            if not finish.get('closed'):
                result['cleanup']='pending'
        except (OSError, subprocess.TimeoutExpired):
            result['cleanup']='pending'
    result.pop('space', None)
    return result


def handle(args, **kw):
    from . import _group_hint, _read_groups, _home
    from gateway.session_context import get_session_env, _SESSION_TURN_EVENT
    home = _home()
    actor = get_session_env('HERMES_SESSION_ACTOR_ID','')
    event = _SESSION_TURN_EVENT.get()
    allowed = _read_groups(home, (home/'config.yaml').stat().st_mtime_ns)
    if (get_session_env('HERMES_SESSION_PLATFORM','') != 'feishu'
            or not _group_hint(event, actor, allowed)):
        return json.dumps({'status':'blocked','error':'DIRECT_GROUP_EVENT_REQUIRED'})
    origin = dict(actor_id=actor, message_id=event.message_id, chat_id=event.source.chat_id)
    try:
        result = invoke(home, {'origin':origin, 'args':args})
    except (OSError, ValueError, subprocess.TimeoutExpired):
        result = {'status':'unknown','error':'LOOK_UP_LEDGER_NO_RESUBMIT'}
    return json.dumps(result, ensure_ascii=False)

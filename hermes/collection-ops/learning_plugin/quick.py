"""One native Feishu call for routine tasks. No new process or service stays resident."""
import json
from pathlib import Path
import shutil
import subprocess
import uuid

SCHEMA = {
    'name': 'collection_task',
    'description': 'device 核对 person 和 sn，status 查历史，lookup 查实时领取。create 用已核实参考 task_id，今天或明确沿用昨天。person 和 sn 尾号，批量用 targets，无参考时给完整 template。继续原单用 resume + operation_id，换动作填 task_name 和 sop，明确同动作可 copy_sop。edit_sop 仅预检指定未领取任务。明确建单直接 execute，内含预检、提交与独立回读。不要重复提交。',
    'parameters': {'type':'object','additionalProperties':False,'required':['action'],'properties':{
        'action':{'type':'string','enum':['device','status','lookup','create','edit_sop','resume']},
        'mode':{'type':'string','enum':['preview','execute'],'default':'preview'},
        'operation_id':{'type':'string'},
        'template':{'type':'object','additionalProperties':False,
            'required':['project_id','project_name','scene','collection_hours','delivery_hours','open_annotation'],
            'properties':{'project_id':{'type':'string'},'project_name':{'type':'string'},'scene':{'type':'string'},
                          'collection_hours':{'type':'number'},'delivery_hours':{'type':'number'},'open_annotation':{'type':'boolean'}}},
        'task_id':{'type':'string','description':'新建参考编号或修改目标编号'},
        'targets':{'type':'array','minItems':1,'items':{'type':'object','additionalProperties':False,
                   'required':['person','sn'],'properties':{'person':{'type':'string'},'sn':{'type':'string'}}}},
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
            p = subprocess.run(cmd, capture_output=True, timeout=100 + 50 * len(payload["args"].get("targets", [])), text=True, encoding='utf8',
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
    from .desk import current
    import re
    try:
        home, event, actor, groups, role = current()
        if not role:
            return json.dumps({'status':'blocked','error':'DIRECT_FEISHU_EVENT_REQUIRED'})
        origin = dict(actor_id=actor, message_id=event.message_id, chat_id=event.source.chat_id)
        text = event.text or ''
        if args.get('mode') == 'execute' and args.get('action') in ('create','edit_sop','resume'):
            if re.search('不用再|不需要了|别建|暂停|我已经改好|仅预检|只写|不要提交|不用建|先不建|我自己来', text):
                return json.dumps({'status':'blocked','error':'NO_WRITE_REQUEST'})
        if args.get('action')=='create' and re.fullmatch(r'[\s，。！]*(?:继续|接着干|接着做|接着建|继续吧|继续执行)[\s，。！]*',text):
            return json.dumps({'status':'blocked','error':'RESUME_ORIGINAL_OPERATION'})
        if args.get('action')=='resume' and args.get('mode')=='execute' and not re.search('继续|接着|补建|恢复|确认执行',text):
            return json.dumps({'status':'blocked','error':'RESUME_INTENT_REQUIRED'})
        result = invoke(home, {'origin':origin, 'args':args,
                     'second_batch':bool(re.search('再建一批|另建一批|再创建一批',text) and not re.search('不要|不用|不再|是否|能否|吗|？|[?]',text)),
                     'previous_day':bool(re.search('昨天|昨日|前一天',text)),
                     'owner_groups':sorted(groups) if role=='owner' else []})
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired):
        result = {'status':'unknown','error':'LOOK_UP_LEDGER_NO_RESUBMIT'}
    return json.dumps(result, ensure_ascii=False)

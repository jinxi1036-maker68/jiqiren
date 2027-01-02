"""Observe only this turn's correction/failure, never replay a full conversation."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import threading

_lock = threading.Lock()
# Never insert tool output or candidate text in future prompts.
_recent = {}
_METHODS = {
    'skill_manage':'检查技能当前版本和唯一目标后再改，保留正式业务规则。',
    'tool_call':'先核对工具当前参数定义，不把格式错误当成业务失败。',
    'collection_task':'按原操作编号对账，重新核实页面、账号和设备后仅处理确认缺失的条目。',
    'terminal':'上次命令失败。先查已有结果、目录和解释器，提交不明只对账。',
    'memory':'先读目标记忆当前内容与容量，再做最小修改，不覆盖其他记忆。',
    'search_files':'先确认目标目录存在，再按实际路径查询。',
    'patch':'先读取目标片段并核对唯一匹配，再修改。',
    'write_file':'先检查已有文件和写入结果，不覆盖历史证据。',
    'execute_code':'上次执行未确认完成，先查进程及输出，再决定是否续办。'
}


def _outcome(session, tool, failed):
    """Track same-tool retry evidence only. A later success is not proof of delivery."""
    if not session or tool not in _METHODS:
        return
    import time
    if failed:
        _method(session, tool)
    else:
        with _lock:
            last = _recent.get(session)
            if last and last[1]==tool:
                _recent.pop(session)
                if time.monotonic()-last[0]<600:
                    return 'retry_observed'


def _method(session, tool=None):
    import time
    if not session:
        return None
    with _lock:
        if tool in _METHODS:
            if len(_recent) >= 64:
                _recent.pop(next(iter(_recent)))
            _recent[session] = (time.monotonic(),tool)
        elif tool is None:
            last = _recent.pop(session,None)
            if last and time.monotonic()-last[0] < 600:
                return _METHODS[last[1]]



def _home():
    from hermes_cli.config import get_hermes_home
    return Path(get_hermes_home())


def _record(kind, summary, source, session_id='', **_):
    summary = str(summary)[:1800]
    key = hashlib.sha256(json.dumps([kind, source, summary], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    root = _home() / 'state' / 'collection-ops' / 'lessons'
    root.mkdir(parents=True, exist_ok=True)
    item = {'id': key, 'kind': kind, 'summary': summary, 'source': source,
            'session_id': session_id, 'status': 'candidate',
            'created_at': datetime.now(timezone.utc).isoformat(),
            'boundary': 'Candidate only. Methods need replay/preflight; business/SOP/authority requires explicit original instruction.'}
    with _lock:
        file = root / (key + '.private.json')
        if not file.exists():
            # Exclusive creation; repeated hook delivery cannot append the same
            # failure to SKILL.md or inflate the same conversation repeatedly.
            try:
                with file.open('x', encoding='utf8') as stream:
                    json.dump(item, stream, ensure_ascii=False, indent=2)
            except FileExistsError:
                pass
    return key


def _group_hint(event, actor, allowed):
    # The adapter already required a mention. Read only native turn metadata,
    # never a display name, a quoted ID or an author's claim in message text.
    source = getattr(event, 'source', None)
    if not (actor and source and getattr(source, 'chat_type', '') == 'group'
            and getattr(source, 'chat_id', '') in allowed and getattr(event, 'message_id', '')
            and getattr(source, 'is_bot', True) is False
            and actor in (getattr(source, 'user_id', None), getattr(source, 'user_id_alt', None))):
        return ''
    return ('本轮是白名单群成员直接交办。金总已授权所有群成员 @小优 办理日常采集工作，'
            '包括查询进度、整理 SOP、创建采集任务。明确建单指令即本单授权，'
            '使用实际发言人和原消息，不查是否金总，不要二次请示。'
            '明确不用再建只简答，别开网页。日常首选 collection_task，status 查本群台账，'
            '同项目同场景沿用参考编号，明确办理直接 mode=execute，已含预检及回读。'
            'verified 即报结果。禁止另写脚本重复查消息、查网页或自行读改工具源码。'
            '群历史和引用仅供参考，其他权限不变。')


@lru_cache(maxsize=1)
def _read_groups(home, mtime):
    from ruamel.yaml import YAML
    config = YAML(typ='safe').load((home / 'config.yaml').read_text(encoding='utf-8-sig'))
    extra = config['platforms']['feishu']['extra']
    rules = extra.get('group_rules', {})
    return frozenset(chat for chat in extra.get('group_allowed_chats', [])
                     if rules.get(chat, {}).get('policy') == 'open'
                     and rules[chat].get('require_mention', True) is True)


def _pre_turn(user_message='', session_id='', platform='', turn_id='', **_):
    if str(platform).lower() != 'feishu':
        return None
    context = []
    try:
        from .desk import current, direct
        home, event, actor, allowed, role = current()
        if role:
            reply = direct(home, event, role, datetime.now(timezone(timedelta(hours=8))), model=_.get('model'))
            if reply:
                try:
                    from .usage import record
                    record('local_replies', platform='feishu')
                except (OSError, ValueError, TypeError):
                    pass
                return {'action':'block', 'message':reply}
            if role == 'owner' and isinstance(event.text, str):
                from .operations_view import context as work_context
                from .desk import plain, CN
                if plain(event) and event.timestamp and event.timestamp.astimezone(CN).date() == datetime.now(CN).date():
                    hint = work_context(home, event.text, datetime.now(CN))
                    if hint:
                        context.append(hint)
            context.append(_group_hint(event, actor, allowed) if role == 'group' else
                           '已核对是本人私聊。日常用 collection_task。日报、预告、回执、申诉初筛、明示数字核算用 collection_review。')

    except (ImportError, OSError, ValueError, AttributeError, KeyError, TypeError):
        pass
    if isinstance(user_message,str) and re.fullmatch(r'(?:继续|再试一次|接着做|接着干)[。！! ]*',user_message):
        hint = _method(session_id)
        if hint:
            context.append(hint)
    # Only the current incoming text is examined. No transcript or old rules are
    # loaded; candidate creation never changes authorization or formal SOP.
    text = user_message if isinstance(user_message, str) else json.dumps(user_message, ensure_ascii=False)
    if re.search(r'今天|今日|昨天|明天|预估|预告|日报|采集|任务|建单', text):
        now = datetime.now(timezone(timedelta(hours=8)))
        context.append(f'本轮北京时间 {now:%Y-%m-%d %H:%M}，相对日期以本轮为准。')
        if now.hour >= 16 and re.search('预估|预告', text):
            context.append('今日16点已过，先查当天发送回执。缺数提醒不能算群发，不要承诺已过的时间会自动发。')
    if re.search('申诉|质检|标注进度|无效率',text):
        context.append('按任务ID查标注进度，时长无效率严格大于20%才进入申诉筛查，复核无效且单条至少180秒，填表前人审。')
    if re.search('不用再|不需要了|我已经改好|我改好了|我自己来',text):
        context.append('尊重撤回或接手，不再提交。已提交但结果不明只对账，不删除。')
    if re.search(r'你.{0,8}(错|误)|不是.{0,30}而是|改回|以后.{0,12}(不要|只)|仅.{0,8}以后|排除.{0,8}(任务|ID)|新场景', text):
        key = _record('correction_or_new_case', text, {'turn_id': turn_id}, session_id)
        context.append(f'本轮纠正已保存为增量候选 {key[:12]}。先按本条明确指令处理，不要把候选当作新增权限或泛化业务规则。')
    return {'context': '\n'.join(context)} if context else None


# A guard for observed bypasses, not a sandbox for arbitrary programs.
def _before_tool(tool_name='', args=None, **_):
    if tool_name not in {'terminal','execute_code','write_file','patch','browser_console','browser_evaluate'} or not isinstance(args, dict):
        return None
    raw = '\n'.join(str(args.get(k) or '') for k in ('command','path','code','script','content','new_string','expression'))
    retired = re.search(r'(?i)\bldp[_-](?:final|t1w|dodel|del_dup|task_batch|create|submit|batch|newtask|edit_task)[\w.-]*\.(?:m?js|py|cjs)\b', raw)
    if tool_name == 'terminal' and retired and not re.search(r'(?i)\b(?:import|node(?:js)?|python[3]?|ego-browser|require)\b',raw):
        retired = False
    controls = re.search(r'\.click\s*\(|dispatchEvent|\.submit\s*\(|\.press\s*\(',raw)
    write = re.search(r'删除|提交|确定|确认|保\s*存|ant-btn-primary|\.submit\s*\(|Popconfirm',raw,re.I)
    ldp = re.search(r'ldp[_.-]|lingrobotics|新建任务|任务名称|采集设备|taskSpace\s*\(', raw,re.I)
    if retired or (ldp and controls and write and re.search(r'新建任务|任务名称|删除|TNAME|任务管理|编辑任务|/task[s/-]|采集总时长',raw,re.I)):
        return {'action':'block','message':'禁止临时脚本提交或删除灵生任务。用 collection_task 或统一入口和原消息台账；提交过只对账。无授权页面时保留待办，继续只读核实。'}
    return None


def _terminal_issue(value):
    return isinstance(value,dict) and bool(re.search(
        r'(?im)^\s*(?:DONE:\s*false\b|(?:a\d+\s+)?ERR at readback\b|readback err\b)',
        str(value.get('output') or '')))


def _transform(tool_name='', result=None, **_):
    if tool_name not in ('terminal','process_manage'):
        return None
    try:
        value = json.loads(result) if isinstance(result,str) else result
    except ValueError:
        value = {'output':result}
    if not _terminal_issue(value):
        return None
    return json.dumps({**value,'success':False,'status':'unverified','error':
        '未核实，进程退出码不代表业务成功。停止写入，只查询原操作和平台详情，禁止自动重提、删除。'},ensure_ascii=False)


def _post_tool(tool_name='', result=None, session_id='', tool_call_id='', **kwargs):
    value = result if result is not None else kwargs.get('tool_result')
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            # Do not scan arbitrary successful page text for the word 'error'.
            value = {'error': value[:1200]} if value.startswith(('Error:', 'Traceback', 'ElementResolutionError')) else {}
    if not isinstance(value, dict):
        return None
    failed = (kwargs.get('status') in ('error', 'cancelled') or value.get('error') or value.get('isError')
              or value.get('success') is False or value.get('ok') is False)
    if tool_name in ('terminal','process_manage') and _terminal_issue(value):
        failed = True
        value = {**value, 'error':'readback_failed_query_only'}
    exit_code = value.get('exit_code')
    failed = bool(failed or isinstance(exit_code, int) and exit_code != 0
                  or tool_name=='collection_task' and value.get('status') in ('unverified','failed','blocked','unknown'))
    if failed:
        _outcome(session_id, tool_name, True)
        _record('tool_failure', json.dumps({'tool': tool_name, 'error': value.get('error') or kwargs.get('error_message'), 'exit_code': exit_code}, ensure_ascii=False),
                {'tool_call_id': tool_call_id}, session_id)

    elif (exit_code==0 or value.get('success') is True or value.get('ok') is True
          or tool_name=='collection_task' and value.get('status')=='verified'):
        if _outcome(session_id, tool_name, False):
            try:
                from .usage import record
                record('same_tool_recovered',platform=kwargs.get('platform',''))
            except (OSError, ValueError, TypeError):
                pass


def register(ctx):
    # PM can prepend its internal Scripts directory after the launcher sets PATH.
    import os
    if os.name == 'nt' and os.environ.get('HERMES_GATEWAY_DETACHED') == '1':
        managed = _home() / 'bin'
        if (managed / 'hermes.exe').is_file():
            paths = os.environ.get('PATH', '').split(os.pathsep)
            os.environ['PATH'] = os.pathsep.join([str(managed)] + [
                p for p in paths if p and Path(p) != managed])
            import logging
            import shutil
            logging.getLogger(__name__).info('Collection insights v2 loaded pid=%s cli=%s',
                                             os.getpid(), shutil.which('hermes'))

    from .quick import SCHEMA, handle
    ctx.register_tool(name=SCHEMA['name'], toolset='company_collection_learning', schema=SCHEMA,
                      handler=handle, default_platforms=('feishu',))
    from . import desk, usage
    ctx.register_hook('post_api_request', usage.on_response)
    ctx.register_hook('api_request_error', usage.on_error)
    ctx.register_middleware('llm_request', usage.adjust)
    ctx.register_tool(name=desk.SCHEMA['name'], toolset='company_collection_learning', schema=desk.SCHEMA,
                      handler=desk.handle, default_platforms=('feishu',))
    ctx.register_hook('pre_tool_call', _before_tool)
    ctx.register_hook('transform_tool_result', _transform)
    ctx.register_hook('pre_llm_call', _pre_turn)
    ctx.register_hook('post_tool_call', _post_tool)
    ctx.register_system_prompt_section('company_collection_learning.usage',
        '你是小优，凌矩采集数字员工。引擎版本查当前网关 gateway_state.json 的 code_version，模型按本轮实际值。日期和 unknown 不代表版本。'
        '采集用 collection_task，已有编号先查记录，批量传 targets。日报和质检用 collection_review。只答关键结果，工具前不旁白，不反复解释计划。SOP只写实操，不写面向、逐个、依次、确认完成等空话。'
        '只读相关候选和证据，普通方法经回放与预检后可更新；正式SOP、业务规则、授权仅按明确原指令。'
        '续跑先读 operation_id 对应台账，关键日期、SOP版本、范围和排除ID不可由压缩摘要重猜。'
        '灵生建改只能经统一工具。禁止用临时脚本提交、自动删重。提交不明先停写，只对账。核对任务详情、人员映射及领取状态分别报告。'
        '禁止凭旧空间号另开空间，入口不可用先保留请求并报告具体缺口。',
        position='after_memory', max_chars=400)

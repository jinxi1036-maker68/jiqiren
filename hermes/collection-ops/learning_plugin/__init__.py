"""Observe only this turn's correction/failure, never replay a full conversation."""
from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import threading

_lock = threading.Lock()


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
            '查台账，已建报编号，信息齐全就预检、执行、回读。只有影响结果的缺项才问。'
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
        from gateway.session_context import _SESSION_TURN_EVENT, get_session_env
        if get_session_env('HERMES_SESSION_CHAT_TYPE', '') == 'group':
            home = _home()
            allowed = _read_groups(home, (home / 'config.yaml').stat().st_mtime_ns)
            hint = _group_hint(_SESSION_TURN_EVENT.get(), get_session_env('HERMES_SESSION_ACTOR_ID', ''), allowed)
            if hint:
                context.append(hint)
    except (ImportError, OSError, ValueError, AttributeError, KeyError, TypeError):
        pass
    # Only the current incoming text is examined. No transcript or old rules are
    # loaded; candidate creation never changes authorization or formal SOP.
    text = user_message if isinstance(user_message, str) else json.dumps(user_message, ensure_ascii=False)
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
        return {'action':'block','message':'禁止临时脚本提交或删除灵生任务。用 company-collection-ops/prepare-run.mjs 和原消息台账；提交过只对账。无授权页面时保留待办，继续只读核实。'}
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
    if failed or isinstance(exit_code, int) and exit_code != 0:
        _record('tool_failure', json.dumps({'tool': tool_name, 'error': value.get('error') or kwargs.get('error_message'), 'exit_code': exit_code}, ensure_ascii=False),
                {'tool_call_id': tool_call_id}, session_id)


def register(ctx):
    ctx.register_hook('pre_tool_call', _before_tool)
    ctx.register_hook('transform_tool_result', _transform)
    ctx.register_hook('pre_llm_call', _pre_turn)
    ctx.register_hook('post_tool_call', _post_tool)
    ctx.register_system_prompt_section('company_collection_learning.usage',
        '采集业务：纠正与工具失败按当轮记录到 state/collection-ops/lessons；新方法主动记录候选及来源。'
        '只读相关候选和证据，普通方法经回放与预检后可更新；正式SOP、业务规则、授权仅按明确原指令。'
        '续跑先读 operation_id 对应台账，关键日期、SOP版本、范围和排除ID不可由压缩摘要重猜。'
        '灵生建改只能经统一工具。禁止用临时脚本提交、自动删重。提交不明先停写，只对账。核对任务详情、人员映射及领取状态分别报告。'
        '禁止凭旧空间号另开空间，入口不可用先保留请求并报告具体缺口。',
        position='after_memory', max_chars=400)

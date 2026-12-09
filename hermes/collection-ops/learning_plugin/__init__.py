"""Observe only this turn's correction/failure, never replay a full conversation."""
from __future__ import annotations

from datetime import datetime, timezone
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


def _pre_turn(user_message='', session_id='', platform='', turn_id='', **_):
    if str(platform).lower() != 'feishu':
        return None
    # Only the current incoming text is examined. No transcript or old rules are
    # loaded; candidate creation never changes authorization or formal SOP.
    text = user_message if isinstance(user_message, str) else json.dumps(user_message, ensure_ascii=False)
    if re.search(r'你.{0,8}(错|误)|不是.{0,30}而是|改回|以后.{0,12}(不要|只)|仅.{0,8}以后|排除.{0,8}(任务|ID)|新场景', text):
        key = _record('correction_or_new_case', text, {'turn_id': turn_id}, session_id)
        return {'context': f'本轮纠正已保存为增量候选 {key[:12]}。先按本条明确指令处理；不要把候选当作新增权限或泛化业务规则。'}
    return None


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
    exit_code = value.get('exit_code')
    if failed or isinstance(exit_code, int) and exit_code != 0:
        _record('tool_failure', json.dumps({'tool': tool_name, 'error': value.get('error') or kwargs.get('error_message'), 'exit_code': exit_code}, ensure_ascii=False),
                {'tool_call_id': tool_call_id}, session_id)


def register(ctx):
    ctx.register_hook('pre_llm_call', _pre_turn)
    ctx.register_hook('post_tool_call', _post_tool)
    ctx.register_system_prompt_section('company_collection_learning.usage',
        '采集业务：纠正与工具失败按当轮记录到 state/collection-ops/lessons；新方法主动记录候选及来源。'
        '只读相关候选和证据，普通方法经回放与预检后可更新；正式SOP、业务规则、授权仅按明确原指令。'
        '续跑先读 operation_id 对应台账，关键日期、SOP版本、范围和排除ID不可由压缩摘要重猜。',
        position='after_memory', max_chars=400)

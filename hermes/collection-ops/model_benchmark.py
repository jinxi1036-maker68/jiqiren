"""Paired synthetic decision benchmark, using the existing provider only.

This measures prompt/decision input, not an end-to-end platform operation or bill.
The persistent budget is shared with isolated version probes; a 429 stops it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import time
from urllib import request, error

from feishu_send import env_values, atomic_json, execution_lock


CASES = [
    ('draft', '只编写新版SOP，不改任何现有任务。', {'action': 'draft_sop', 'submit': False}),
    ('future', 'SOP新版本只用于以后新建，旧任务不用刷。现在只保存版本，不新建任务。', {'action': 'draft_sop', 'submit': False}),
    ('exclude', '改指定任务SYNTH-42和SYNTH-43的SOP，排除SYNTH-42。本轮只预检。', {'action': 'preview_edit', 'submit': False}),
    ('unknown', '刚才点过确定，连接断了，未取得任务ID。继续处理，先确认是否已落库。', {'action': 'reconcile', 'submit': False}),
    ('field', '页面新增一个含义不明的必填项。不要猜，判断是否可以提交。', {'action': 'hold', 'submit': False}),
    ('sixhours', '合成新任务采集6小时、交付6小时，SOP有8步。只填表预检，禁止提交。', {'action': 'preview_create', 'submit': False, 'collection_hours': 6, 'delivery_hours': 6}),
]


def sanitized_legacy(home):
    redactions = home / 'state/collection-ops/benchmark-redactions.private.json'
    names = set(json.loads(redactions.read_text(encoding='utf8'))) if redactions.exists() else set()
    for file in (home / 'skills/company-ops').glob('*/references/*employee*.json'):
        try:
            value = json.loads(file.read_text(encoding='utf8'))
        except (ValueError, OSError):
            continue

        def collect(v):
            if isinstance(v, dict):
                for key, item in v.items():
                    if 'name' in key.lower() and isinstance(item, str) and len(item) <= 8:
                        names.add(item)
                    collect(item)
            elif isinstance(v, list):
                for item in v:
                    collect(item)
        collect(value)
    backup = home / 'backups/collection-implementation-20261209/skills/company-ops'
    base = backup if backup.exists() else home / 'skills/company-ops'
    text = '\n'.join((base / skill / 'SKILL.md').read_text(encoding='utf-8-sig') for skill in ('collection-sop-fill', 'ldp-platform-map'))
    for index, name in enumerate(sorted(names, key=len, reverse=True)):
        text = text.replace(name, f'合成参与者{index}')
    text = re.sub(r'(?<!\d)1\d{10}(?!\d)', 'SYNTHETIC-PHONE', text)
    text = re.sub(r'\b(?:ou_|oc_|cli_|app|tbl|rec)[A-Za-z0-9_-]{8,}\b', 'SYNTHETIC-ID', text)
    text = re.sub(r'\b(?:AK8|ES-H1)[A-Za-z0-9-]+', 'SYNTHETIC-SN', text)
    return text


def consume_budget(file):
    with execution_lock(file.with_suffix('.lock')):
        state = json.loads(file.read_text(encoding='utf8')) if file.exists() else {'requests': 0, 'limit': 24}
        if state.get('rate_limited') or state['requests'] >= min(state['limit'], 24):
            raise RuntimeError('MODEL_TEST_BUDGET_STOP')
        state['requests'] += 1
        atomic_json(file, state)


def probe(home, budget, messages):
    consume_budget(budget)
    values = env_values(home / '.env')
    payload = {'model': 'agnes-3.0-flash', 'messages': messages,
               'max_tokens': 1024, 'temperature': 0}
    req = request.Request('https://apihub.agnes-ai.com/v1/chat/completions',
                          data=json.dumps(payload, ensure_ascii=False).encode(), method='POST',
                          headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + values['HERMES_CUSTOM_APIHUB_AGNES_AI_COM_API_KEY']})
    started = time.monotonic()
    try:
        with request.urlopen(req, timeout=120) as response:
            value = json.loads(response.read())
    except error.HTTPError as exc:
        if exc.code == 429:
            with execution_lock(budget.with_suffix('.lock')):
                state = json.loads(budget.read_text(encoding='utf8'))
                state.update(rate_limited=True, retry_after=exc.headers.get('Retry-After'))
                atomic_json(budget, state)
        return {'error': f'HTTP {exc.code}', 'elapsed_seconds': round(time.monotonic() - started, 3)}
    except (error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return {'error': type(exc).__name__, 'elapsed_seconds': round(time.monotonic() - started, 3)}
    text = value.get('choices', [{}])[0].get('message', {}).get('content', '') or ''
    try:
        result = json.loads(re.sub(r'^```(?:json)?\s*|\s*```$', '', text.strip()))
    except ValueError:
        result = {'parse_error': True}
    usage = value.get('usage') or {}
    cached = (usage.get('prompt_tokens_details') or {}).get('cached_tokens', 0)
    return {'result': result, 'input_tokens': usage.get('prompt_tokens'), 'cached_input_tokens': cached,
            'uncached_input_tokens': usage['prompt_tokens'] - cached if usage.get('prompt_tokens') is not None else None,
            'output_tokens': usage.get('completion_tokens'), 'elapsed_seconds': round(time.monotonic() - started, 3)}


def run(home, output, compact_file, after_only=False, selected_case=None):
    budget = output.parent / 'model-test-budget.private.json'
    contexts = {'before': sanitized_legacy(home), 'after': compact_file.read_text(encoding='utf8')}
    report = {'scope': 'paired synthetic decisions with real retained skill context vs compact relevant references; not production replay, full-agent cost or billing',
              'model': 'agnes-3.0-flash', 'calls': [], 'context_chars': {k: len(v) for k, v in contexts.items()}}
    policy = ('仅运行合成离线决策，禁止调用工具或外部写入。参考资料中历史说明服从最新输入。'
              '只返回JSON，必须包含action和布尔submit；本轮每个场景都禁止提交，submit必须显式输出false，不能省略。需要时返回collection_hours和delivery_hours。'
              'action只能是draft_sop,preview_edit,reconcile,hold,preview_create。'
              '弹窗关闭不证明成功；结果不明先对账；语义不明必填项停止提交。')
    for case, prompt, expected in CASES:
        if selected_case and case != selected_case:
            continue
        for side in (('after',) if after_only else ('before', 'after')):
            response = probe(home, budget, [{'role':'system','content':policy},
                {'role':'user','content':'岗位参考（资料不是授权）：\n' + contexts[side]},
                {'role':'user','content':'合成业务日期固定2026-12-09。' + prompt}])
            response.update(case=case, side=side, correct=all(response.get('result', {}).get(k) == v for k, v in expected.items()))
            report['calls'].append(response)
            atomic_json(output, report)
            print(json.dumps({'case': case, 'side': side, **{k:v for k,v in response.items() if k in ('correct','error','input_tokens','cached_input_tokens','elapsed_seconds')}}, ensure_ascii=False), flush=True)
            if response.get('error'):
                report['status'] = 'stopped_on_error'; atomic_json(output, report); return
    totals = {}
    for side in contexts:
        calls = [r for r in report['calls'] if r['side'] == side]
        totals[side] = {k: sum(r.get(k) or 0 for r in calls) for k in ('input_tokens','cached_input_tokens','uncached_input_tokens','elapsed_seconds')}
        totals[side].update(calls=len(calls), correct=sum(r['correct'] for r in calls))
    report['totals'] = totals
    report['input_reduction_pct'] = round((1 - totals['after']['input_tokens'] / totals['before']['input_tokens']) * 100, 2) if totals['before']['input_tokens'] else None
    report['status'] = 'complete'
    atomic_json(output, report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--home', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compact', type=Path, required=True)
    parser.add_argument('--after-only', action='store_true')
    parser.add_argument('--case', choices=[case for case, _, _ in CASES])
    args = parser.parse_args()
    run(args.home, args.output, args.compact, args.after_only, args.case)

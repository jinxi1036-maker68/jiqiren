"""Small local daily counters. Never persist chat, response, exception, or API payloads."""
import json
import os
import re
from threading import Lock
from datetime import datetime
from .desk import CN

_lock = Lock()
_BUCKETS = ('input_tokens','output_tokens','cache_read_tokens','cache_write_tokens','prompt_tokens','reasoning_tokens')


def record(kind, platform='', usage=None, api_duration=None, status_code=None, error=None, **_):
    if str(platform).lower() != 'feishu':
        return
    from . import _home
    folder = _home()/'state/collection-ops/usage'
    folder.mkdir(parents=True,exist_ok=True)
    now = datetime.now(CN)
    path = folder/(now.date().isoformat()+'.private.json')
    with _lock:
        data = json.loads(path.read_text('utf8')) if path.exists() else {}
        def add(key, value=1):
            data[key] = data.get(key,0)+value
        add(kind)
        if isinstance(api_duration,(float,int)):
            add('api_ms',round(api_duration*1000))
        if kind=='responses':
            if not usage:
                add('usage_unknown')
            for k in _BUCKETS:
                if type((usage or {}).get(k)) is int:
                    add(k,usage[k])
            data['last_success']=now.isoformat()
        elif kind=='errors' and (str(status_code)=='429' or re.search(r'\b429\b|rate limit',str(error),re.I)):
            add('rate_limited')
            data['last_limit']=now.isoformat()
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data),encoding='utf8')
        os.replace(tmp,path)


def on_response(**kwargs):
    record('responses',**kwargs)


def on_error(**kwargs):
    record('errors',**kwargs)


def adjust(request, platform='', model='', **_):
    # Never introduce an unsupported parameter. Keep the provider's default
    # when effort is absent. Ambiguous or high-impact turns keep full effort.
    if (str(platform).lower()!='feishu' or model!='agnes-3.0-flash'
            or request.get('reasoning_effort')!='high'):
        return
    from .desk import current, plain
    _, event, _, _, role = current()
    if not role or not plain(event):
        return
    text = (event.text or '').strip()
    if (len(text)>100 or not re.search('设备尾号|建一个|创建一个|查一下|查下|整理日报|整理SOP|整理一下SOP',text)
            or re.search('异常|修复|分析|失败|没有|不|批量|多个|删除|重绑|申诉|工资|结算|变更|修改|跨|冲突|错误|为什么|排除|昨天|昨日|继续',text)):
        return
    return dict(request={**request,'reasoning_effort':'medium'},source='collection',reason='routine')

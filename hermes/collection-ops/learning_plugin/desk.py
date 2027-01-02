"""Small Feishu-only collection routines. No network, model, or delivery code."""
import json
import os
import re
import uuid
from datetime import datetime, timezone, timedelta, date
from decimal import Decimal

CN = timezone(timedelta(hours=8))
FIELDS = ('people', 'average_hours', 'total_hours', 'available_devices', 'abnormal_devices',
          'platform_hours', 'qa_hours', 'invalid_seconds', 'total_seconds', 'episode_seconds',
          'units', 'unit_rate', 'reported_amount')
SCHEMA = {
    'name':'collection_review',
    'description':'私聊核对。daily 日报草稿，平台/质检数要来源。receipt 预告回执。forecast 从本条三项口述存当天数据，不发送。settlement 仅核对本人明示的数值。群内也可 qa 按任务 ID 和标注进度秒数筛申诉，只初筛不写表。',
    'parameters':{'type':'object','additionalProperties':False,'required':['action'],'properties':{
        'action':{'type':'string','enum':['daily','forecast','receipt','qa','settlement']},
        **{k:{'type':'number','minimum':0} for k in FIELDS},
        **{k:{'type':'string'} for k in ('business_date','task_id','platform_source','qa_source','reason')},
        'review_invalid':{'type':'boolean'}
    }}
}


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def access(home, event, actor, groups):
    from . import _group_hint
    src = getattr(event, 'source', None)
    if (not actor or not src or getattr(event, 'internal', False) or
            getattr(event, 'user_id', None) not in (None, actor) or
            not getattr(event, 'message_id', None) or getattr(src, 'is_bot', True) is not False):
        return ''
    if _group_hint(event, actor, groups):
        return 'group'
    if src.chat_type != 'dm':
        return ''
    policy = read(home/'tools/company-feishu-crosschat/policy.json')
    if (src.chat_id == policy['owner_dm_chat_id'] and actor == src.user_id == policy['owner_user_id']
            and src.user_id_alt and src.user_id_alt == policy['owner_union_id']):
        return 'owner'
    return ''


def current():
    from . import _home, _read_groups
    from gateway.session_context import get_session_env, _SESSION_TURN_EVENT
    home = _home()
    event = _SESSION_TURN_EVENT.get()
    actor = get_session_env('HERMES_SESSION_ACTOR_ID', '')
    groups = _read_groups(home, (home/'config.yaml').stat().st_mtime_ns)
    role = ''
    src = getattr(event, 'source', None)
    if (src and get_session_env('HERMES_SESSION_PLATFORM','') == 'feishu'
            and get_session_env('HERMES_SESSION_CHAT_ID','') == src.chat_id
            and get_session_env('HERMES_SESSION_CHAT_TYPE','') == src.chat_type):
        role = access(home, event, actor, groups)
    return home, event, actor, groups, role


def plain(event):
    return not any(getattr(event, k, None) for k in (
        'media_urls','reply_to_message_id','reply_to_text','ledger_message_id','reply_anchor_override',
        'internal','prompt_response','synthetic'))


def forecast_values(text):
    # Match the entire utterance. No guesses from a quote, a hypothetical or a partial report.
    s = re.sub(r'[\s，,。；;：:]', '', text).removeprefix('今天').removesuffix('这是产能预估')
    fields = {}
    while s:
        match = re.match(r'(?:然后)?(?:(?:预估|预计)(?:采集数据|数据|产能)?是?(\d+(?:\.\d+)?)(?:个?小时|[hH])'
                         r'|(?:投入人力|预计上人|上人)是?(\d+)个?人'
                         r'|(?:预估)?(?:平均)?人效是?(\d+(?:\.\d+)?)(?:个?小时|[hH]))', s)
        if not match:
            return None
        for key, v in zip(('est_hours','people','avg_eff'), match.groups()):
            if v is not None:
                if key in fields or len(v) > 12:
                    return None
                fields[key] = float(v) if '.' in v else int(v)
        s = s[match.end():]
    return fields if len(fields) == 3 else None


def receipt(home, day):
    cfg = read(home/'tools/company-collection-ops/runtime.private.json')
    result = {'group':'unknown', 'missing_reminder':'unknown'}
    for p in (home/'state/collection-ops/messages').glob('*.private.json'):
        data = read(p)
        identity = data.get('identity') or []
        if len(identity) != 4 or identity[0] != day:
            continue
        kind, target = identity[1:3]
        if kind == 'production-forecast' and target == cfg['forecast_group']:
            key = 'group'
        elif kind == 'forecast-missing' and target == cfg['owner_dm']:
            key = 'missing_reminder'
        else:
            continue
        if data.get('status') == 'verified' and data.get('message_id'):
            result[key] = 'verified'
        elif result[key] != 'verified':
            result[key] = 'unverified'
    return result


def save_forecast(home, event, now):
    values = forecast_values(event.text) if plain(event) else None
    day = now.date().isoformat()
    if not values or not event.timestamp or event.timestamp.astimezone(CN).date() != now.date():
        raise ValueError('需要当天原消息中的预估小时、投入人数、平均人效')
    result = receipt(home, day)
    file = home/'cron/production-forecast'/(day+'.json')
    file.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(values, date=day, raw=event.text, source_message_id=event.message_id, received_at=now.isoformat())
    if not file.exists() and result['group'] == 'unknown':
        temp = file.with_suffix('.'+uuid.uuid4().hex+'.tmp')
        try:
            temp.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf8')
            os.link(temp, file)  # atomic publish, never replace another message
        except FileExistsError:
            pass
        finally:
            temp.unlink(missing_ok=True)
    if not file.exists():
        raise ValueError('已有发群记录，先对账')
    existing = read(file)
    if existing.get('date') != day or any(existing.get(k) != v for k,v in values.items()):
        raise ValueError('当天已有不同数据，未覆盖，请核对变更')
    calc = Decimal(str(values['avg_eff'])) * values['people']
    return dict(result, **values, calculated_hours=float(calc), status='recorded', business_date=day)


def review(args, role, home=None, event=None, now=None):
    action = args['action']
    if role != 'owner' and not (role == 'group' and action == 'qa'):
        raise ValueError('仅限相应业务范围内的直接消息')
    now = now or datetime.now(CN)
    day = date.fromisoformat(args.get('business_date', now.date().isoformat())).isoformat()
    def number(k):
        v = args.get(k)
        if type(v) not in (int,float) or not 0 <= v < float('inf'):
            raise ValueError('缺少或无效的数字 '+k)
        return Decimal(str(v))
    if action == 'receipt':
        return dict(receipt(home, day), business_date=day)
    if action == 'forecast' and day == now.date().isoformat():
        return save_forecast(home, event, now)
    if action == 'qa':
        if not re.fullmatch(r'[0-9]+',args.get('task_id','')) or not args.get('qa_source','').strip():
            raise ValueError('按任务ID提供标注进度来源')
        bad, total = number('invalid_seconds'), number('total_seconds')
        if not total or bad > total:
            raise ValueError('检查标注总时长和无效时长')
        eligible = bad * 5 > total
        episode = None
        if 'episode_seconds' in args and type(args.get('review_invalid')) is bool:
            duration = number('episode_seconds')
            if duration > total:
                raise ValueError('单条时长超过任务总时长')
            episode = eligible and args['review_invalid'] and duration >= 180
        return dict(status='screen_only',task_id=args['task_id'], over_threshold=eligible,
                    episode_candidate=episode, qa_source=args['qa_source'], business_date=day)
    if action == 'settlement':
        amount = number('units') * number('unit_rate')
        return dict(status='calculation_only', product=str(amount), difference=str(number('reported_amount')-amount))
    if action != 'daily' or not args.get('business_date'):
        raise ValueError('请核对动作和业务日期')
    values = {k:number(k) for k in FIELDS[:7] if k in args}
    for k in ('available_devices','abnormal_devices','people'):
        if k in values and values[k] != int(values[k]):
            raise ValueError('人数和台数须为整数')
    for k in ('platform','qa'):
        if k+'_hours' in args and not args.get(k+'_source','').strip():
            raise ValueError('缺少来源 '+k)
    if not values:
        raise ValueError('没有可核对的日报数据')
    calc = values['people'] * values['average_hours'] if {'people','average_hours'} <= values.keys() else None
    return dict(status='draft', business_date=day, reported={k:args[k] for k in FIELDS[:5] if k in args},
                calculated_hours=float(calc) if calc is not None else None,
                discrepancy=calc is not None and 'total_hours' in values and values['total_hours'] != calc,
                **{k:args.get(k) for k in ('platform_hours','qa_hours','platform_source','qa_source','reason')})


def runtime_answer(home, text, model):
    question = re.sub(r'[\s，,：:]', '', text).lower()
    if not re.fullmatch(
        r'(?:小优)?(?:请问|查一下|告诉我)?(?:你|小优)?(?:现在|目前|当前)?'
        r'(?:(?:正在)?(?:运行|使用|用|跑)(?:的|的是)?)?(?:的)?'
        r'(?:hermes(?:agent)?|引擎|程序|系统)?(?:的)?'
        r'(?:(?:版本号?|模型)(?:是)?(?:多少|什么|哪个|啥|什么版本|哪个版本|什么模型)?'
        r'|(?:是)?(?:什么|哪个|啥)(?:版本|模型)(?:的)?|是谁|能做什么|能干什么|有哪些能力)(?:呢|啊|呀)?',
        question
    ):
        return None
    try:
        state = json.loads((home/'gateway_state.json').read_text('utf-8-sig'))
        feishu = state['platforms']['feishu']
        version = state['code_version']
        if not (state['pid'] == os.getpid() == feishu['writer_pid']
                and state['gateway_state'] == 'running' and feishu['state'] == 'connected'
                and re.fullmatch(r'\d+\.\d+\.\d+(?:[-+][\w.-]+)?', version)):
            raise ValueError('Unconfirmed runtime')
        engine = 'Hermes Agent v' + version
    except (OSError, KeyError, TypeError, ValueError):
        engine = 'Hermes Agent（当前版本暂未核实）'
    name = model if isinstance(model, str) and re.fullmatch(r'[\w./:-]{1,96}', model) else '暂未核实'
    answer = f'我是小优，凌矩采集数字员工。当前运行的是 {engine}，本次会话模型为 {name}。'
    if re.search('是谁|能做|能干|能力', question):
        answer += '我可以核对人员和设备、创建并回查采集任务、整理日报和产能预告、初筛质检申诉。'
    return answer


def direct(home, event, role, now, model=None):
    if not role or not plain(event) or not isinstance(event.text,str):
        return None
    text = event.text.strip().rstrip('。！!？?')
    if role == 'owner':
        from .insights import local as insights
        insight = insights(home,text,now)
        if insight:
            return insight
        from .operations_view import answer
        local = answer(home, text, now)
        if local:
            return local
    identification = runtime_answer(home, text, model)
    if identification:
        return identification
    if text in ('收到','好的收到','明白了','谢谢','辛苦了'):
        return '收到。' if text not in ('谢谢','辛苦了') else '不客气。'
    relation = re.fullmatch(r'查历史关联(?:设备尾号([A-Za-z0-9]{4,18})|任务[ #]*(\d+))',text)
    if role=='owner' and relation:
        from .quick import invoke
        from . import _read_groups
        groups = sorted(_read_groups(home, (home/'config.yaml').stat().st_mtime_ns))
        result = invoke(home, {'origin':{'chat_id':event.source.chat_id},'owner_groups':groups,
                         'args':{'action':'status','history_only':True,'sn':relation[1],'task_id':relation[2]}})
        if result.get('status')=='history_only':
            lines = [f"{x['date']} #{x['id']} {x['project']} / {x['person']} / 尾号{x['suffix']}"
                     for x in result['items']]
            return ('已核实的历史关联，当前归属须实时核对。\n'+'\n'.join(lines)) if lines else '本地台账未找到匹配的历史关联。'
        return '历史关联暂时无法核对，未推断当前归属。'
    query = re.fullmatch(r'(?:查一下|查|看下)?(?:最近建的任务|最近建的任务编号|最近建单记录|任务\s*#?(\d+)\s*的?建单回执)', text)
    if query:
        from .quick import invoke
        from . import _read_groups
        groups = sorted(_read_groups(home, (home/'config.yaml').stat().st_mtime_ns)) if role=='owner' else []
        result = invoke(home, {'origin':{'chat_id':event.source.chat_id},'owner_groups':groups,
                               'args':{'action':'status','task_id':query.group(1)}})
        if result.get('status')=='historical':
            lines = [f"{x['date']} #{x['task_id']} {x['name']}" for x in result['items']]
            return ('已核实的历史建单回执\n'+'\n'.join(lines)) if lines else '没查到对应的本地建单回执，平台现状待查。'
    if role == 'owner' and text in ('预告发了吗','产能预告发了吗','今天预告发了吗','今天产能预告发了吗'):
        state = receipt(home, now.date().isoformat())
        if state['group']=='verified':
            return '今天的产能预告已发群，消息已读回核实。'
        return ('今天的缺数提醒已发私聊。' if state['missing_reminder']=='verified' else '')+'还没有查到今天已核实的群发回执。'
    if role == 'owner' and forecast_values(text) and event.text.strip().rstrip('。') == text:
        try:
            r = save_forecast(home, event, now)
        except ValueError as exc:
            return str(exc)
        msg = f"今天预估 {r['est_hours']} 小时，{r['people']} 人，人均 {r['avg_eff']} 小时，已记录。"
        if r['calculated_hours'] != r['est_hours']:
            msg += f"按人均算是 {r['calculated_hours']:g} 小时，保留你的原数。"
        if r['group'] == 'verified':
            return msg+'今天已有群发回执，未重发。'
        return msg+('已过16点，本次未补发。' if now.hour >= 16 else '按原计划16点处理。')
    return None


def handle(args, **kw):
    try:
        home, event, _, _, role = current()
        result = review(args, role, home, event)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        result = {'status':'needs_check','error':str(exc)[:128] if type(exc) is ValueError else '检查原消息或本机记录'}
    return json.dumps(result, ensure_ascii=False)

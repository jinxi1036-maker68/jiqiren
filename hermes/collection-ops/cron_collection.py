"""Existing native cron invokes this script; it never starts an agent or scheduler."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path

import hashlib
import time
if __package__:
    from .feishu_send import CN, Feishu, atomic_json, send_text, execution_lock, ApiError
else:
    from feishu_send import CN, Feishu, atomic_json, send_text, execution_lock, ApiError


def reminder(day):
    parsed = datetime.strptime(day, '%Y-%m-%d')
    return (f'该发【今天（{parsed.month}月{parsed.day}日）】的采集日报数了。\n'
            '① 人力：上了 __ 人\n② 设备：可用 __ 台 / 异常 __ 台\n'
            '③ 录制：人均 __ 小时（或实际共 __ 小时）\n④ 人效降低原因：__（没有写“无”）\n'
            '⑤ 今日计划设备数 / 场景 / 上传情况：变了才说，没变沿用最近一天。\n'
            '发我后，我按最近一天模板准备当天日报，21:00 前发您过目，再写进文档。'
            '口述、计算、平台采集和质检有效时长分别记录。\n'
            '如果今天已经给过数字、当天日报已填好，这条可忽略，不用重复发数。')


def forecast(data, day):
    if data.get('date') != day:
        raise ValueError('Forecast business date mismatch')
    for key in ('est_hours', 'people', 'avg_eff'):
        value = data.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
            raise ValueError('Forecast values missing or invalid')
    if int(data['people']) != data['people']:
        raise ValueError('Forecast people must be integer')
    return (f'产能预告（当天 {day.replace("-", "/")}）\n预估采集数据 {data["est_hours"]}h\n'
            f'投入人力 {data["people"]}人\n预估平均人效 {data["avg_eff"]}')


def prepare(home, kind, day):
    if kind not in ('forecast','reminder'):
        raise ValueError('Unknown schedule')
    day = day or datetime.now(CN).strftime('%Y-%m-%d')
    config = json.loads((home / 'tools/company-collection-ops/runtime.private.json').read_text(encoding='utf8'))
    root = home / 'state/collection-ops'
    if kind == 'reminder':
        text, target, message_type = reminder(day), config['owner_dm'], 'daily-report-reminder'
        evidence = config['reminder_authorization']
    else:
        file = home / 'cron/production-forecast' / (day + '.json')
        if not file.exists():
            text, target, message_type = '【数字还没给我，产能预告没发】请发①预估采集数据 Xh ②投入人力 N人 ③预估平均人效 X。', config['owner_dm'], 'forecast-missing'
        else:
            data = json.loads(file.read_text(encoding='utf8'))
            try:
                text = forecast(data, day)
            except ValueError:
                text, target, message_type = '【产能预告未发】当天数据缺项或格式不符，请核对三项预估值。', config['owner_dm'], 'forecast-missing'
            else:
                target, message_type = config['forecast_group'], 'production-forecast'
        evidence = config['forecast_authorization']
    payload = {'business_date': day, 'message_type': message_type, 'target': target,
               'target_kind': 'direct' if target == config['owner_dm'] else 'group',
               'content_version': 'template-v1', 'text': text, 'authorization_evidence': evidence}
    return payload, config['message_target_kinds']


def run(home, kind, *, execute=False, day=None):
    day = day or datetime.now(CN).date().isoformat()
    if not execute:
        payload, targets = prepare(home, kind, day)
        send_text(None, home/'state/collection-ops', payload, targets)
        print(json.dumps({'status':'prepared', 'kind':kind, 'external_writes':0}))
        return
    result = deliver(home, kind, day)
    if result != 'verified':
        raise SystemExit('采集提醒暂未核实，已记录待核对。请勿重复发送。')


def _delay(error, attempts):
    if isinstance(error, ApiError) and error.status == 429:
        try:
            return max(60, int(float(error.retry_after)) + 1)
        except (TypeError, ValueError, OverflowError):
            from email.utils import parsedate_to_datetime
            try:
                return max(60, int(parsedate_to_datetime(error.retry_after).timestamp() - time.time()) + 1)
            except (ValueError, TypeError, OverflowError):
                return 300
    return min(900, 60 * 2 ** min(attempts - 1, 4))


def _enabled(home, kind):
    jobs = json.loads((home/'cron/jobs.json').read_text(encoding='utf-8-sig'))['jobs']
    matched = [j for j in jobs if str(j.get('script','')).replace(chr(92),'/').split('/')[-1] == f'collection-{kind}.py']
    return (len(matched) == 1 and matched[0].get('enabled') is True
            and matched[0].get('no_agent') is True and matched[0].get('state') == 'scheduled')


def refresh_summary(home, now):
    """One replaceable local index. Existing evidence and permissions stay intact."""
    from collections import Counter
    from datetime import timedelta
    root = home/'state/collection-ops'
    dest = root/'summary.private.json'
    if dest.exists() and 0 <= now-dest.stat().st_mtime < 3600:
        return
    counts = Counter()
    for path in (root/'lessons').glob('*.private.json'):
        item = json.loads(path.read_text(encoding='utf8'))
        if item.get('status') != 'candidate':
            continue
        if item.get('kind') != 'tool_failure':
            counts['business_review'] += 1
            continue
        try:
            tool = json.loads(item['summary']).get('tool')
        except (ValueError,AttributeError,TypeError):
            tool = None
        name = tool if tool in ('terminal','memory','skill_manage','patch','execute_code',
                                'write_file','search_files','tool_call') else 'other'
        counts[name] += 1
    activity = Counter()
    today = datetime.fromtimestamp(now,CN).date()
    for path in (root/'messages').glob('*.private.json'):
        item = json.loads(path.read_text(encoding='utf8'))
        key = item.get('identity') or []
        if len(key)!=4 or not (str(today-timedelta(days=6)) <= key[0] <= str(today)):
            continue
        if item.get('status')=='verified' and item.get('message_id'):
            if key[1] in ('production-forecast','forecast-missing','daily-report-reminder'):
                activity[key[1]] += 1
        else:
            activity['unverified'] += 1
    usage = Counter()
    for path in (root/'usage').glob('*.private.json'):
        if str(today-timedelta(days=6)) <= path.name[:10] <= str(today):
            row = json.loads(path.read_text(encoding='utf8'))
            for k in ('responses','api_ms','input_tokens','cache_read_tokens','local_replies'):
                usage[k] += row.get(k,0)
    tiers = Counter()
    for section in ('messages','operations','usage','lessons','outbox','cron'):
        for path in (root/section).glob('*.json'):
            age = (now-path.stat().st_mtime)/86400
            tiers['recent' if age<=7 else 'month' if age<=30 else 'archive_candidate'] += 1
    atomic_json(dest,dict(at=int(now),candidate_categories=counts,receipt_counts_7d=activity,
                          usage_7d=usage,files_by_age=tiers))


def missed_start(home, kind, now):
    """Only a confirmed Windows process creation failure can recover without a ticket."""
    hour = {'forecast':16, 'reminder':20}[kind]
    local = datetime.fromtimestamp(now, CN)
    due = local.replace(hour=hour, minute=0, second=0, microsecond=0)
    if local < due:
        return 'not_due'
    filename = f'{local.date()}-{kind}.private.json'
    root = home/'state/collection-ops'
    if (root/'cron'/filename).exists():
        return 'receipt_present'
    jobs = json.loads((home/'cron/jobs.json').read_text(encoding='utf-8-sig'))['jobs']
    jobs = [j for j in jobs if j.get('script') == f'collection-{kind}.py']
    if len(jobs) != 1 or not _enabled(home, kind):
        return 'disabled_or_changed'
    job = jobs[0]
    if job.get('schedule',{}).get('kind') != 'cron' or job['schedule'].get('expr') != f'0 {hour} * * *':
        return 'disabled_or_changed'
    elapsed = now - due.timestamp()
    if elapsed < 120:
        return 'grace'
    if elapsed >= 1800:
        return 'expired_no_receipt'
    stamp = datetime.fromisoformat(job['last_run_at']) if job.get('last_run_at') else None
    if (not stamp or not stamp.tzinfo or not 0 <= stamp.timestamp()-due.timestamp() <= 120
            or stamp.timestamp() > now or job.get('last_status') != 'error'
            or not str(job.get('last_error')).startswith('Script execution failed: [WinError 1455]')):
        return 'review_missing_receipt'
    return 'start_failed'


def deliver(home, kind, day, *, recovery=False, check_start=False, clock=time.time, client=Feishu):
    """Retry only the same authorized, still applicable DM. Group recovery is query-only."""
    root = home/'state/collection-ops'
    filename = f'{day}-{kind}.private.json'
    file = root/'outbox'/filename
    receipt = root/'cron'/filename
    with execution_lock(root/'locks'/('schedule-'+kind+'.lock')):
        now = clock()
        if day != datetime.fromtimestamp(now, CN).date().isoformat():
            return 'expired'
        item = json.loads(file.read_text(encoding='utf8')) if file.exists() else None
        if check_start:
            if not recovery:
                raise ValueError('Recovery flag required')
            if not item:
                decision = missed_start(home, kind, now)
                if decision != 'start_failed':
                    return decision
        elif recovery and not item:
            return 'absent'
        if item and (item['status'] != 'pending' or now < item['retry_at']):
            return item['status']
        payload, targets = prepare(home, kind, day)
        if check_start and not item and payload['target_kind'] != 'direct':
            return 'review_group'
        fingerprint = hashlib.sha256(json.dumps([payload,targets],sort_keys=True).encode()).hexdigest()
        if item:
            if (item['fingerprint'] != fingerprint or not _enabled(home,kind)
                    or now > item['expires_at'] or item['attempts'] >= 16):
                item['status'] = 'review'
                atomic_json(file,item)
                return 'review'
        else:
            # No text, secrets or recipients in the retry ticket. Recover by re-deriving and comparing.
            item = dict(status='pending', attempts=0, fingerprint=fingerprint,
                        expires_at=now + (3600 if kind == 'reminder' else 4*3600))
            if check_start:
                item['origin'] = 'launch_failure'
                item['expires_at'] = datetime.fromtimestamp(now,CN).replace(
                    minute=30,second=0,microsecond=0).timestamp()
        if item.get('origin') == 'launch_failure' and missed_start(home,kind,now) != 'start_failed':
            item['status'] = 'review'
            atomic_json(file,item)
            return 'review'
        item.update(attempts=item['attempts']+1, retry_at=now+180)
        atomic_json(file,item)
        try:
            result = send_text(client(home),root,payload,targets,execute=True,
                               query_only=(recovery or item['attempts']>1) and payload['target_kind']=='group')
            if result['status'] == 'verified':
                atomic_json(receipt,result)
                item.update(status='verified', verified_at=clock())
                item.pop('reason',None)
            else:
                item.update(reason='query_only',retry_at=max(result.get('retry_at',0),clock()+300))
        except (ApiError,OSError,ValueError,KeyError,TypeError) as exc:
            item.update(reason=type(exc).__name__,retry_at=clock()+_delay(exc,item['attempts']))
            if not isinstance(exc,(ApiError,OSError)) or (isinstance(exc,ApiError)
                    and exc.status not in ('outcome_unknown',429,500,502,503,504)):
                item['status']='review'
        atomic_json(file,item)
        return item['status']



def late_forecast(home, execute=False):
    """Explicit authorization for today's provided figures. Never runs from the recovery loop."""
    day = datetime.now(CN).date().isoformat()
    payload,targets=prepare(home,'forecast',day)
    if payload['message_type']!='production-forecast' or not _enabled(home,'forecast'):
        raise SystemExit('No valid authorized forecast for today')
    root=home/'state/collection-ops'
    result=send_text(Feishu(home),root,payload,targets,execute=execute)
    if result['status']=='verified':
        atomic_json(root/'cron'/(day+'-late-forecast.private.json'),result)
    print(json.dumps({'status':result['status'],'kind':'late-forecast'}))
    if execute and result['status']!='verified':
        raise SystemExit(2)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--home', type=Path, required=True)
    parser.add_argument('--kind', choices=['reminder', 'forecast', 'late-forecast'], required=True)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    if args.kind=='late-forecast':
        late_forecast(args.home.resolve(),execute=args.execute)
    else:
        run(args.home.resolve(), args.kind, execute=args.execute)

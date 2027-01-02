"""Read only. Owner DM observations never grant authority or replace live records."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta
from decimal import Decimal
import json
import re
import sqlite3
import statistics
import time
from .operations_view import load, daily_numbers, annotated_daily


def facts(text):
    if not isinstance(text,str) or len(text)>1000:
        return None
    line = daily_numbers(text) or annotated_daily(text)
    if not line:
        return None
    m = re.fullmatch(r'口述(\d+)人，人均([\d.]+)小时，可用(\d+)台，异常(\d+)台。按人数推算[\d.]+小时。(?:明日预计(\d+)人。)?', line)
    if not m:
        return None
    people, avg, available, faults, tomorrow = m.groups()
    return int(people), Decimal(avg), int(available), int(faults), int(tomorrow) if tomorrow else None


def series(home, now, days=7):
    policy = load(home/'tools/company-feishu-crosschat/policy.json')
    if not policy['owner_dm_chat_id'] or not policy['owner_user_id']:
        raise ValueError('Owner unavailable')
    start = now.replace(hour=0,minute=0,second=0,microsecond=0)-timedelta(days=days-1)
    buckets = defaultdict(set)
    deadline = time.monotonic()+1.5
    with closing(sqlite3.connect((home/'state.db').as_uri()+'?mode=ro', uri=True, timeout=.25)) as conn:
        conn.set_progress_handler(lambda: int(time.monotonic()>deadline), 10000)
        rows = conn.execute("""SELECT m.timestamp,m.content FROM sessions s JOIN messages m ON s.id=m.session_id
            WHERE s.source='feishu' AND s.chat_type='dm' AND s.chat_id=? AND s.user_id=?
            AND m.role='user' AND m.timestamp BETWEEN ? AND ? AND length(m.content)<=1000
            AND m.content LIKE '%设备%' AND m.content LIKE '%人均%' ORDER BY m.timestamp DESC LIMIT 501""",
            (policy['owner_dm_chat_id'],policy['owner_user_id'],start.timestamp(),now.timestamp())).fetchall()
    if len(rows)>500:
        raise ValueError('Incomplete')
    for stamp,text in rows:
        day = datetime.fromtimestamp(stamp,now.tzinfo).date()
        row = facts(text)
        if row or re.match('今[天日]上',text.strip()):
            buckets[day].add(row)
    good = {day:next(iter(items)) for day,items in buckets.items() if len(items)==1 and None not in items}
    return good,len(buckets)-len(good)


def overview(data, skipped, now, forecast=False):
    if not data:
        return '近7天没有可唯一核对的口述日报，不能推算。'
    day=max(data)
    people, avg, available, faults, tomorrow=data[day]
    median=statistics.median([r[1] for r in data.values() if r[0]>0]) if any(r[0] for r in data.values()) else None
    if forecast:
        if day!=now.date() or tomorrow is None or sum(r[0]>0 for r in data.values())<3:
            return '明日产能暂不能估算。需今天的明日人数和近7天至少3天出勤口述记录。'
        risk = '若一人一机，按今日可用设备有缺口。' if tomorrow>available else ''
        return (f'明日计划{tomorrow}人，按近7天有出勤日报的人均中位数{median:f}小时，'
                f'估计录制{tomorrow*median:f}小时。{risk}不含质检折损，未写入或发送。')
    hours=sum(row[0]*row[1] for row in data.values())
    out = [f'近7天口述可核对{len(data)}天，未纳入{skipped}天疑点记录。'
           f'合计{sum(r[0] for r in data.values())}人次，推算{hours:f}录制小时。',
           f'最近一条{day:%m月%d日}，{people}人，人均{avg:f}小时，可用{available}台、异常{faults}台。']
    if people>available:
        out.append('人数超过可用设备数，需核实轮班或共用。')
    if len(data)>=3 and median and avg<median*Decimal('.8'):
        out.append('该日人均低于样本中位数的八成，建议查场景和设备。')
    if faults and data.get(day-timedelta(days=1),(0,0,0,0))[3]:
        out.append('连续两天报告设备异常，具体设备需实时查。')
    return ''.join(out)+'实际设备利用率、平台时长与质检有效时长未核实。'


def local(home,text,now):
    if text in ('近七天采集分析','近7天采集分析','明日产能测算','估算明天产能'):
        try:
            return overview(*series(home,now),now,'产能' in text)
        except (sqlite3.Error,ValueError,KeyError,OSError):
            return '日报来源暂时无法完整读取，未作估算。'
    m=re.fullmatch(r'核算质检[，, ]*总时长(\d{1,7})秒[，, ]*无效(\d{1,7})秒',text)
    if m:
        total,bad=map(int,m.groups())
        if not total or bad>total:
            return '请核对总时长和无效时长。'
        return (f'按口述推算有效{total-bad}秒，无效率{bad/total:.2%}。'
                + ('超过20%，需逐条复核。' if bad*5>total else '未超过20%。')+'未提交申诉。')
    m=re.fullmatch(r'核算项目[，, ]*有效(\d{1,6}(?:\.\d{1,3})?)小时[，, ]*每小时(\d{1,6}(?:\.\d{1,3})?)元[，, ]*成本(\d{1,9}(?:\.\d{1,2})?)元',text)
    if m:
        hours,price,cost=map(Decimal,m.groups())
        value=hours*price
        return f'按口述测算收入{value:.2f}元，扣除所列成本后差额{value-cost:.2f}元，未核销。'
    if text.startswith('生成日报草稿'):
        raw=text[6:].lstrip(' ：:')
        r=facts(raw)
        if r and '发群' not in raw and '发到群' not in raw and daily_numbers(raw):
            return f'{now:%m月%d日}采集日报草稿\n'+daily_numbers(raw)+'\n原话：'+raw+'\n未写入文档或发送。'
    return None

"""Local owner views. Never grants write authority or routes to another chat."""
from collections import Counter
from datetime import timedelta
from decimal import Decimal
import json
import re


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def daily_numbers(text):
    # All four measurements must be explicit. Never substitute tomorrow's staff.
    s = re.sub(r'[\s，,。；;：:]', '', text)
    match = re.fullmatch(
        r'今[天日]上了?(\d{1,4})个?人可用设备(\d{1,4})台异常(?:设备)?(\d{1,4})台'
        r'人均(?:录制|采集)?(\d{1,2}(?:\.\d{1,3})?)个?小时'
        r'(?:人效降低的?原因(?:是)?无)?(?:今日)?(?:场景没有变|场景没变|场景还是这几个场景|场景计划没有变|计划设备数还有场景都没有变)?'
        r'(?:然后)?(?:明天预计上人(\d{1,4})个?人)?'
        r'(?:(?:你?(?:写完(?:之后)?|弄好))?直接发群里?去?)?', s)
    if not match:
        return None
    people, available, abnormal, hours, tomorrow = match.groups()
    if Decimal(hours) > 24:
        return None
    result = (f'口述{int(people)}人，人均{hours}小时，可用{int(available)}台，异常{int(abnormal)}台。'
              f'按人数推算{Decimal(hours)*int(people):f}小时。')
    return result + (f'明日预计{int(tomorrow)}人。' if tomorrow else '')


def annotated_daily(text):
    # Extract only the unambiguous prefix. Leave narrative and delivery to Hermes.
    match = re.fullmatch(
        r'(今[天日]上了?\d{1,4}个?人可用设备\d{1,4}台异常(?:设备)?(?:零|\d{1,4})台'
        r'人均(?:录制|采集)?\d{1,2}(?:\.\d{1,3})?个?小时)'
        r'((?:人效降低的?原因|原因|场景).{1,480}?)明天预计上人(\d{1,4})个?人'
        r'(?:你?(?:写完(?:之后)?|弄好)?(?:直接)?发(?:到)?群里?去?)?',
        re.sub(r'[\s，,。；;：:]', '', text))
    if not match or re.search(r'更正|改成|说错|实际是|不是|重新|预计上人|人均录制|可用设备',match[2]):
        return None
    return daily_numbers(match[1].replace('零台','0台')+'明天预计上人'+match[3]+'人')


def context(home, text, now):
    numbers = daily_numbers(text) or annotated_daily(text)
    if numbers:
        return (numbers+'推算值与平台时长、质检时长分开。原因和场景按原话，沿用先查最近确认版。'
                '遵循原授权和原话，写前查当天文档和目标群，已做不重复，写后分别回读。')
    if re.search('继续|补建|再建一批|换设备|改绑|昨日|昨天', text):
        return ('按消息和操作编号追溯原目标、项目、业务日期、排除项及SOP版本。'
                '继续先对账，再建一批用新编号。设备归属查实时记录，勿按人名推断完成。')
    if re.search('脚本报错|命令失败|命令报错|路径不存在', text):
        return '先核对运行目录、解释器和路径。退出码异常先查业务结果，禁止直接重跑写入。'
    return ''


def inventory(root):
    states = Counter()
    for f in (root/'operations').glob('*.private.json'):
        op = load(f)
        if op.get('superseded_by') and not op['items']:
            states['superseded'] += 1
            continue
        expected = {i['item_id'] for i in op.get('request',{}).get('items',[])}
        if op['items'] and not op.get('cancelled_at') and not op.get('superseded_by'):
            states['pending'] += len(expected - set(op['items']))
        for row in op['items'].values():
            state = row.get('status','unknown')
            if state == 'verified' and not row.get('task_id'):
                state = 'unverified'
            if op.get('cancelled_at') and state in ('failed','prepared'):
                state = 'cancelled'
            states[state] += 1
        if not op['items'] and not op.get('cancelled_at'):
            states['empty'] += 1
    return states


def answer(home, text, now):
    root = home/'state/collection-ops'
    if text in ('今天运营概况','今日运营概况','今天采集运营概况'):
        day = now.date().isoformat()
        cfg = load(home/'tools/company-collection-ops/runtime.private.json')
        targets = {'production-forecast':cfg['forecast_group'], 'forecast-missing':cfg['owner_dm'],
                   'daily-report-reminder':cfg['owner_dm']}
        done = set()
        for f in (root/'messages').glob('*.private.json'):
            row = load(f)
            key = row.get('identity',[])
            if (len(key)==4 and key[0]==day and key[1] in targets and targets[key[1]]==key[2]
                    and row.get('status')=='verified' and row.get('message_id')):
                done.add(key[1])
        report = [day+' 本机回执']
        for k, label, hour in [('production-forecast','预告发群',16),('forecast-missing','缺数私聊',16),
                               ('daily-report-reminder','日报提醒',20)]:
            report.append(label+('已核实' if k in done else '未到时间' if now.hour<hour else '未见回执'))
        source = home/'cron/production-forecast'/(day+'.json')
        if source.exists():
            item = load(source)
            if item.get('date')==day:
                people, hours, avg = (item.get(k) for k in ('people','est_hours','avg_eff'))
                if all(type(v) in (int,float) and 0<=v<1e8 for v in (people,hours,avg)):
                    report.append(f'预估{people}人、{hours}小时，人均{avg}小时')
                    if Decimal(str(avg))*people != Decimal(str(hours)):
                        report.append('人数乘人均与口述预估不符')
        report.append('实际产量及质检时长需按平台记录核对')
        return '。'.join(report)+'。'
    if text in ('今天的日报提醒发了吗','日报提醒发了吗','今天日报提醒发了吗'):
        day = now.date().isoformat()
        owner = load(home/'tools/company-collection-ops/runtime.private.json')['owner_dm']
        for f in (root/'messages').glob('*.private.json'):
            receipt = load(f)
            if (receipt.get('identity',[])[:3] == [day,'daily-report-reminder',owner]
                    and receipt.get('status')=='verified' and receipt.get('message_id')):
                return '今天的日报私聊提醒已发送并回读。日报是否发群另行核对。'
        return '未查到今天日报私聊提醒的已核实回执。'
    if text in ('小优运行情况','小优健康状态','你现在占多少内存','查看小优运行状态'):
        data = load(root/'health/latest.json')
        if (not data.get('current_sample') or not 0 <= now.timestamp()-data['at'] < 180
                or data['pid'] != load(home/'gateway.pid')['pid']):
            return '本机运行采样已过期，暂不判断。'
        line = f"小优进程树约{data['tree_private_mb']:.0f} MiB。"
        if 'commit_pct' in data:
            line += f"整机提交内存已用{data['commit_pct']}%，剩余{data['headroom_mb']} MiB。"
        for key, name in [('forecast','预告流程'),('reminder','日报提醒')]:
            state = data.get('receipts',{}).get(key)
            if state and state not in ('verified','not_due','grace'):
                line += name+'回执需要核对。'
        return line
    if text in ('小优最近遇到什么问题','小优故障统计'):
        path = root/'summary.private.json'
        if not path.is_file():
            return '还没有生成本地经验摘要。'
        data = load(path)
        counts = data['candidate_categories']
        from datetime import datetime
        at = datetime.fromtimestamp(data['at'],now.tzinfo)
        return (f"截至{at:%m月%d日 %H:%M}，共{sum(counts.values())}条经验候选，"
                f"终端{counts.get('terminal',0)}条、记忆{counts.get('memory',0)}条、"
                f"业务纠错{counts.get('business_review',0)}条。候选次数不等于未解决故障数。")
    if text in ('采集待办','还有哪些任务没核实','采集台账概况'):
        s = inventory(root)
        unresolved = sum(v for k,v in s.items() if k not in ('verified','cancelled','empty','superseded'))
        return (f"本机建单台账已核实{s['verified']}条，待核对{unresolved}条，"
                f"已替代{s['superseded']}批，无明细{s['empty']}批，已取消{s['cancelled']}条。平台最新状态需实时查询。")
    if text in ('小优近七天用量','最近七天模型用量','小优近7天用量统计'):
        totals = Counter()
        days = 0
        for offset in range(7):
            f = root/'usage'/f'{now.date()-timedelta(days=offset)}.private.json'
            if f.exists():
                row = load(f)
                totals.update({key:row.get(key,0) for key in
                               ('responses','api_ms','input_tokens','cache_read_tokens','local_replies')})
                days += 1
        return (f"截至今天近7天有{days}天记录，模型响应{totals['responses']}次，"
                f"非缓存输入{totals['input_tokens']}，缓存读取{totals['cache_read_tokens']} token，"
                f"接口累计{totals['api_ms']/1000:.1f}秒，本地回复{totals['local_replies']}次。")
    if text.startswith('核算日报'):
        details = text[4:].lstrip(' ：:')
        if '发群' not in details:
            nums = daily_numbers(details)
            if nums:
                return nums+'仅核算，未写文档或发群。'
    return None

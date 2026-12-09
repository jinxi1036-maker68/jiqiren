"""Existing native cron invokes this script; it never starts an agent or scheduler."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path

from feishu_send import CN, Feishu, atomic_json, send_text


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


def run(home, kind, *, execute=False, day=None):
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
    receipt = send_text(Feishu(home), root, payload, config['message_target_kinds'], execute=execute)
    if receipt['status'] not in ('prepared', 'verified'):
        # Native cron records an error and alerts the original Owner target.
        # Do not report success for an unknown group submission.
        raise RuntimeError(f'Delivery {receipt["status"]}; reconcile local message ledger')
    atomic_json(root / 'cron' / (day + '-' + kind + '.private.json'), receipt)
    if not execute:
        print(json.dumps({'status': 'prepared', 'kind': kind, 'external_writes': 0}, ensure_ascii=False))
    # Successful live send prints nothing: native no_agent treats empty stdout
    # as SILENT, avoiding a second gateway delivery of the same reminder.


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--home', type=Path, required=True)
    parser.add_argument('--kind', choices=['reminder', 'forecast'], required=True)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    run(args.home.resolve(), args.kind, execute=args.execute)

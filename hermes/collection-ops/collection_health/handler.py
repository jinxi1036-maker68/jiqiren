"""One gateway-owned thread. No separate process, cron entry or model request."""
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import logging
import os
from pathlib import Path
import socket
import sys
import threading
import time
from types import ModuleType

CN = timezone(timedelta(hours=8))
_lock = threading.Lock()
_thread = None


class Link(logging.Handler):
    """Keep only event type/time. WS URLs and user messages must not persist."""
    def __init__(self):
        super().__init__()
        self.event = ('unknown',0)

    def emit(self, record):
        msg = record.getMessage().lower()
        if 'connect failed' in msg or 'disconnected to' in msg or 'receive message loop exit' in msg:
            self.event = ('disconnected',time.time())
        elif msg.startswith('connected to'):
            self.event = ('connected',time.time())


def host_pressure():
    if os.name != 'nt':
        return {}
    import ctypes as ct
    class Info(ct.Structure):
        _fields_ = [('size',ct.c_ulong)] + [(n,ct.c_size_t) for n in
            'used limit peak physical available cache kernel paged nonpaged page'.split()] + [
            (n,ct.c_ulong) for n in ('handles','processes','threads')]
    info = Info()
    if not ct.windll.psapi.GetPerformanceInfo(ct.byref(info),ct.sizeof(info)) or not info.limit:
        return {}
    pct = round(info.used*100/info.limit,1)
    return dict(commit_pct=pct, headroom_mb=round((info.limit-info.used)*info.page/1048576),
                pressure='critical' if pct >= 93 else 'high' if pct >= 85 else
                'watch' if pct >= 75 else 'normal')


def capture(home, now, link, dns, delivery):
    state = home/'state'
    sample = json.loads((state/'gateway-memory.json').read_text(encoding='utf-8-sig'))
    current = sample.get('pid') == os.getpid() and -5 <= now - sample['sampled_at'] <= 180
    day = datetime.fromtimestamp(now,CN).date()
    folder = state/'collection-ops'/'health'
    folder.mkdir(parents=True,exist_ok=True)
    health = dict(pid=os.getpid(), at=int(now), dns=dns, transport=link.event[0],
                  last_event=int(link.event[1]), current_sample=current, receipts=delivery)
    health.update(host_pressure())
    if current:
        health.update({k:sample[k] for k in ('root_private_mb','tree_private_mb','idle','process_count','high')})
    # Seven fixed slots, one sample per minute. No per-turn files.
    file = folder/f'day-{day.toordinal()%7}.jsonl'
    prefix = day.isoformat()
    if file.exists():
        with file.open('r', encoding='utf8') as stream:
            same = stream.readline().startswith('{"day":"'+prefix+'"')
    else:
        same = False
    with file.open('a' if same and file.stat().st_size < 1024*1024 else 'w',encoding='utf8') as stream:
        stream.write(json.dumps({'day':prefix,**health},separators=(',',':'))+'\n')
    temp = folder/'latest.tmp'
    temp.write_text(json.dumps(health),encoding='utf8')
    os.replace(temp,folder/'latest.json')


def _load(home):
    name = '_lingju_collection_local'
    folder = home/'tools/company-collection-ops'
    module = ModuleType(name)
    module.__path__ = [str(folder)]
    sys.modules[name] = module
    return importlib.import_module(name+'.cron_collection')


def _monitor(home, link):
    cron = _load(home)
    dns = None
    next_check = 0
    while True:
        try:
            now = time.time()
            if json.loads((home/'gateway.pid').read_text(encoding='utf-8-sig'))['pid'] != os.getpid():
                return
            if now >= next_check:
                try:
                    dns = bool(socket.getaddrinfo('open.feishu.cn',443,type=socket.SOCK_STREAM))
                except OSError:
                    dns = False
                next_check = now + (300 if dns else 60)
            day = datetime.fromtimestamp(now,CN).date().isoformat()
            receipts = {}
            for kind in ('forecast','reminder'):
                try:
                    ticket = home/'state/collection-ops/outbox'/f'{day}-{kind}.private.json'
                    if not ticket.exists():
                        decision = cron.missed_start(home,kind,now)
                        if decision != 'start_failed':
                            receipts[kind] = decision
                            continue
                    receipts[kind] = cron.deliver(home,kind,day,recovery=True,check_start=True)
                except Exception as exc:
                    receipts[kind] = type(exc).__name__
            if host_pressure().get('pressure') not in ('high','critical'):
                try:
                    cron.refresh_summary(home,now)
                except Exception as exc:
                    receipts['summary'] = type(exc).__name__
            capture(home,now,link,dns,receipts)
        except Exception as exc:
            logging.getLogger(__name__).warning('Collection health sample unavailable (%s)',type(exc).__name__)
        time.sleep(60)


def handle(event_type, context):
    global _thread
    if event_type != 'gateway:startup' or set(context.get('platforms',[])) != {'feishu'}:
        return
    from hermes_cli.config import get_hermes_home
    home = Path(get_hermes_home())
    with _lock:
        if _thread and _thread.is_alive():
            return
        link = Link()
        logging.getLogger('Lark').addHandler(link)
        _thread = threading.Thread(name='collection-receipts',target=_monitor,args=(home,link),daemon=True)
        _thread.start()

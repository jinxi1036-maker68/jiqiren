"""Bounded, idempotent Feishu text delivery for existing authorized targets."""
from __future__ import annotations

import contextlib
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import time
from urllib import request, parse, error
import uuid

CN = timezone(timedelta(hours=8))


def same_text(actual, expected, day):
    if actual == expected:
        return True
    date = datetime.strptime(day, '%Y-%m-%d')
    header = f'产能预告（当天 {date:%Y/%m/%d}）'
    if not expected.startswith(header+'\n'):
        return False
    return any(actual == f'产能预告（当天 {label}）' + expected[len(header):]
               for label in (date.strftime('%m/%d'),f'{date.month}/{date.day}'))


def env_values(file):
    result = {}
    for line in file.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip() or line.lstrip().startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        result[key.strip()] = value.strip().strip('"').strip("'")
    return result


def atomic_json(file, value):
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_name(file.name + '.' + uuid.uuid4().hex + '.tmp')
    with temp.open('x', encoding='utf8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, file)


@contextlib.contextmanager
def execution_lock(file):
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open('a+b') as stream:
        stream.seek(0)
        if os.name == 'nt':
            import msvcrt
            if file.stat().st_size == 0:
                stream.write(b'0'); stream.flush(); stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


class ApiError(RuntimeError):
    def __init__(self, status, retry_after=None):
        super().__init__(f'Feishu request failed ({status}); no blind write retry')
        self.status, self.retry_after = status, retry_after


class Feishu:
    def __init__(self, home):
        values = env_values(home / '.env')
        self.app_id = values['FEISHU_APP_ID']
        self.secret = values['FEISHU_APP_SECRET']
        self.token = None
        # Critical business Feishu endpoint uses DIRECT, like the gateway.
        self.http = request.build_opener(request.ProxyHandler({}))

    def call(self, method, route, params=None, body=None, authenticated=True):
        if authenticated and not self.token:
            self.token = self.call('POST', '/auth/v3/tenant_access_token/internal', body={
                'app_id': self.app_id, 'app_secret': self.secret}, authenticated=False)['tenant_access_token']
        url = 'https://open.feishu.cn/open-apis' + route
        if params:
            url += '?' + parse.urlencode(params)
        headers = {'Content-Type': 'application/json; charset=utf-8'}
        if authenticated:
            headers['Authorization'] = 'Bearer ' + self.token
        data = json.dumps(body, ensure_ascii=False).encode('utf8') if body is not None else None
        retryable = method == 'GET' or (not authenticated and route == '/auth/v3/tenant_access_token/internal')
        for attempt in range(3 if retryable else 1):
            try:
                with self.http.open(request.Request(url, data=data, headers=headers, method=method), timeout=20) as response:
                    payload = json.loads(response.read())
                if payload.get('code', 0) != 0:
                    raise ApiError(payload['code'])
                return payload
            except error.HTTPError as exc:
                if exc.code == 429:
                    raise ApiError(429, exc.headers.get('Retry-After', '300')) from None
                if retryable and exc.code >= 500 and attempt < 2:
                    time.sleep(2 ** attempt)
                    continue
                raise ApiError(exc.code) from None
            except (error.URLError, TimeoutError, json.JSONDecodeError):
                if retryable and attempt < 2:
                    time.sleep(2 ** attempt)
                    continue
                raise ApiError('outcome_unknown') from None

    def is_member(self, chat_id):
        token = None
        for _ in range(5):
            args = {'page_size': 100}
            if token:
                args['page_token'] = token
            data = self.call('GET', '/im/v1/chats', args)['data']
            if any(i.get('chat_id') == chat_id for i in data.get('items', [])):
                return True
            if not data.get('has_more'):
                return False
            token = data['page_token']
        raise ApiError('membership_query_incomplete')

    def find_today(self, chat_id, day, text):
        start = datetime.strptime(day, '%Y-%m-%d').replace(tzinfo=CN)
        args = {'container_id_type': 'chat', 'container_id': chat_id, 'page_size': 50,
                'start_time': str(int(start.timestamp())), 'end_time': str(int((start + timedelta(days=1)).timestamp())),
                'sort_type': 'ByCreateTimeDesc'}
        matches = []
        seen = set()
        for _ in range(100):
            data = self.call('GET', '/im/v1/messages', args)['data']
            for item in data.get('items', []):
                try:
                    content = json.loads(item.get('body', {}).get('content', '{}'))
                except (ValueError, TypeError):
                    continue
                if (item.get('sender', {}).get('id') == self.app_id and
                        not item.get('deleted')):
                    actual = content.get('text')
                    if same_text(actual,text,day):
                        matches.append(item['message_id'])
                    elif (text.startswith('产能预告（当天 ') and isinstance(actual,str)
                          and actual.lstrip().startswith('产能预告')):
                        raise ValueError('Different forecast already exists today; reconcile before any send')
            if data.get('has_more') is False:
                return list(dict.fromkeys(matches)), True
            cursor = data.get('page_token')
            if not cursor or cursor in seen:
                return matches, False
            seen.add(cursor)
            args['page_token'] = cursor
        return matches, False


def send_text(api, root, payload, allowed_targets, *, execute=False, query_only=False):
    required = ('business_date', 'message_type', 'target', 'content_version', 'text', 'authorization_evidence')
    if any(not payload.get(key) for key in required):
        raise ValueError('Complete message key and existing authorization evidence required')
    datetime.strptime(payload['business_date'], '%Y-%m-%d')
    if payload['target'] not in allowed_targets:
        raise ValueError('Target is outside the existing allowlist')
    target_kind = payload.get('target_kind', 'group')
    allowed_kind = allowed_targets[payload['target']] if isinstance(allowed_targets, dict) else 'group'
    if target_kind not in ('group', 'direct') or target_kind != allowed_kind:
        raise ValueError('Target type must match the existing policy')
    identity = [payload[k] for k in required[:4]]
    key = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    content_hash = hashlib.sha256(payload['text'].encode()).hexdigest()
    file = root / 'messages' / (key + '.private.json')
    with execution_lock(root / 'locks' / 'feishu-send.lock'):
        state = json.loads(file.read_text(encoding='utf8')) if file.exists() else {}
        if state and state['content_hash'] != content_hash:
            raise ValueError('Same message version has different content; choose an explicit new version')
        if not execute:
            return {'status': 'prepared', 'key': key, 'external_writes': 0}
        if state.get('status') == 'verified':
            return {'status': 'verified', 'message_id': state['message_id'], 'deduplicated': True}
        if state.get('retry_at') and datetime.now(timezone.utc).timestamp() < state['retry_at']:
            return {'status': 'waiting', 'retry_at': state['retry_at']}
        # Feishu's chat-list endpoint lists groups, not the Owner's P2P DM.
        # Direct targets are explicitly bound in local policy; the bounded
        # message read below verifies access before any send.
        if target_kind == 'group' and not api.is_member(payload['target']):
            raise ValueError('Bot is not currently in target chat')
        matches, complete = api.find_today(payload['target'], payload['business_date'], payload['text'])
        if not complete:
            raise ValueError('Today query incomplete; no send')
        if len(matches) == 1:
            message_id = matches[0]
        elif matches:
            raise ValueError('More than one matching message; reconcile existing duplicates')
        elif query_only or state.get('status') in ('submitted', 'unverified'):
            # Even if the current list is complete, delayed indexing can hide a
            # successful POST. Reconcile only; do not automatically resubmit.
            return {'status': 'unverified', 'reason': 'unknown_submission_query_only'}
        else:
            if isinstance(api, Feishu) and datetime.now(CN).date().isoformat() != payload['business_date']:
                raise ValueError('Stale business date')
            state = {'status': 'submitted', 'content_hash': content_hash, 'identity': identity,
                     'submitted_at': datetime.now(timezone.utc).isoformat()}
            atomic_json(file, state)
            try:
                result = api.call('POST', '/im/v1/messages', {'receive_id_type': 'chat_id'}, {
                    'receive_id': payload['target'], 'msg_type': 'text',
                    'content': json.dumps({'text': payload['text']}, ensure_ascii=False),
                    'uuid': str(uuid.uuid5(uuid.NAMESPACE_URL, key))})
                message_id = result['data']['message_id']
                state.update(status='unverified', message_id=message_id)
                atomic_json(file, state)
            except ApiError as exc:
                state.update(status='unverified', error=str(exc))
                if exc.status == 429:
                    try:
                        seconds = max(float(exc.retry_after), 0)
                    except (TypeError, ValueError):
                        from email.utils import parsedate_to_datetime
                        try:
                            seconds = max(parsedate_to_datetime(exc.retry_after).timestamp() - time.time(), 0)
                        except (TypeError, ValueError):
                            seconds = 300
                    state['retry_at'] = time.time() + seconds
                atomic_json(file, state)
                raise
        readback = api.call('GET', '/im/v1/messages/' + message_id)['data']['items']
        confirmed = [m for m in readback if m.get('message_id') == message_id and m.get('chat_id') == payload['target']
                     and same_text(json.loads(m.get('body', {}).get('content', '{}')).get('text'), payload['text'],payload['business_date']) and not m.get('deleted')]
        state.update(status='verified' if len(confirmed) == 1 else 'unverified', message_id=message_id, content_hash=content_hash, identity=identity)
        atomic_json(file, state)
        return {'status': state['status'], 'message_id': message_id, 'state_path': str(file)}

"""Read-only sender check. A match by itself never authorizes an action."""
import json
from pathlib import Path
import sqlite3
import sys


def check(home, origin):
    runtime = home / 'tools/company-collection-ops/runtime.private.json'
    owner = json.loads(runtime.read_text(encoding='utf-8-sig'))['owner_dm']
    chat, message, actor = (origin[k] for k in ('chat_id', 'message_id', 'actor_id'))
    if not all((owner, chat, message, actor)):
        return False
    con = sqlite3.connect((home / 'state.db').as_uri() + '?mode=ro', uri=True)
    try:
        rows = con.execute("""
            SELECT DISTINCT s.session_key, s.chat_type, s.origin_json, s.user_id
            FROM messages m JOIN sessions s ON s.id=m.session_id
            WHERE s.source='feishu' AND m.role='user' AND m.platform_message_id=? AND s.chat_id=?
        """, (message, chat)).fetchall()
        if len(rows) != 1:
            return False
        key, kind, raw, uid = rows[0]
        meta = json.loads(raw)
        alt = meta.get('user_id_alt')
        if not uid or not alt or meta.get('user_id') != uid or meta.get('chat_id') != chat:
            return False
        if actor not in (uid, alt):
            # Feishu returns an app open_id for message history. The native
            # session stores the tenant user_id and the union_id instead.
            policy = home / 'tools/company-feishu-crosschat/policy.json'
            if not policy.is_file():
                return False
            identity = json.loads(policy.read_text(encoding='utf-8-sig'))
            if not (actor.startswith('ou_') and actor == identity.get('owner_open_id')
                    and owner == identity.get('owner_dm_chat_id')
                    and uid == identity.get('owner_user_id') and alt == identity.get('owner_union_id')):
                return False
        # Shared group sessions can carry the first speaker's origin.
        if kind == 'group':
            if not key.endswith(':feishu:group:' + chat + ':' + alt):
                return False
        elif kind != 'dm' or chat != owner:
            return False
        trusted = con.execute("""
            SELECT DISTINCT origin_json FROM sessions
            WHERE source='feishu' AND chat_type='dm' AND chat_id=? AND user_id=?
        """, (owner, uid))
        return any(o.get('user_id_alt') == alt and o.get('user_id') == uid and o.get('chat_id') == owner
                   for o in (json.loads(x[0]) for x in trusted))
    finally:
        con.close()


if __name__ == '__main__':
    payload = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig'))
    match = check(Path(__file__).resolve().parents[2], payload['origin'])
    print(json.dumps({'sender_matches_owner': match, 'scope': 'identity_only',
                      'owner_match_required_for_routine_whitelisted_group_work': False}))

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from source_check import check


class Source(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        runtime = self.home / 'tools/company-collection-ops/runtime.private.json'
        runtime.parent.mkdir(parents=True)
        runtime.write_text('{"owner_dm":"direct"}')
        db = sqlite3.connect(self.home / 'state.db')
        db.executescript("""
          CREATE TABLE sessions(id,session_key,chat_type,origin_json,user_id,source,chat_id);
          CREATE TABLE messages(session_id,role,platform_message_id);
          INSERT INTO messages VALUES (1,'user','ask'),(1,'assistant','bot'),(2,'user','shared');
        """)
        for i, chat, key in [(0, 'direct', 'dm:direct'), (1, 'team', 'group:team:alt'), (2, 'team', 'group:team')]:
            meta = json.dumps(dict(chat_id=chat, user_id='account', user_id_alt='alt'))
            db.execute('INSERT INTO sessions VALUES(?,?,?,?,?,?,?)',
                       (i, 'agent:main:feishu:'+key, key.split(':')[0], meta, 'account', 'feishu', chat))
        db.commit()
        db.close()
        self.origin = dict(chat_id='team', message_id='ask', actor_id='alt')

    def test_dm_and_sender_scoped_group(self):
        self.assertTrue(check(self.home, self.origin))

    def test_no_owner_inference_from_group_membership(self):
        for change in [dict(message_id='bot'), dict(message_id='shared'), dict(actor_id='other'), dict(chat_id='elsewhere')]:
            self.assertFalse(check(self.home, {**self.origin, **change}))

    def test_open_id_requires_existing_owner_mapping_and_original_message(self):
        origin = {**self.origin, 'actor_id': 'ou_synthetic'}
        self.assertFalse(check(self.home, origin))
        policy = self.home / 'tools/company-feishu-crosschat/policy.json'
        policy.parent.mkdir()
        identity = dict(owner_dm_chat_id='direct', owner_user_id='account',
                        owner_union_id='alt', owner_open_id='ou_synthetic')
        policy.write_text(json.dumps(identity))
        self.assertTrue(check(self.home, origin))
        for field in ('owner_dm_chat_id', 'owner_user_id', 'owner_union_id', 'owner_open_id'):
            policy.write_text(json.dumps({**identity, field: 'wrong'}))
            self.assertFalse(check(self.home, origin))

    def test_live_actor_not_quoted_or_mixed_sender(self):
        from learning_plugin import _owner_hint
        policy = self.home / 'tools/company-feishu-crosschat/policy.json'
        policy.parent.mkdir()
        identity = dict(owner_user_id='account', owner_union_id='alt', owner_open_id='ou_synthetic')
        policy.write_text(json.dumps(identity))
        event = dict(ACTOR_ID='account', USER_ID='account', USER_ID_ALT='alt',
                     CHAT_TYPE='group', MESSAGE_ID='ask')
        self.assertIn('金总本人', _owner_hint(self.home, event.get))
        for change in [dict(ACTOR_ID='other'), dict(ACTOR_ID=''), dict(USER_ID='other'),
                       dict(USER_ID_ALT=''), dict(CHAT_TYPE='dm'), dict(MESSAGE_ID='')]:
            self.assertFalse(_owner_hint(self.home, {**event, **change}.get))

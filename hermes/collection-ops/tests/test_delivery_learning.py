import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def module(name, file):
    spec = importlib.util.spec_from_file_location(name, file)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


send = module('collection_send_test', ROOT / 'feishu_send.py')
learning = module('collection_learning_test', ROOT / 'learning_plugin' / '__init__.py')


class FakeFeishu:
    app_id = 'synthetic-app'

    def __init__(self):
        self.posts = 0
        self.messages = []
        self.disconnect = False

    def is_member(self, chat):
        return chat == 'synthetic-chat'

    def find_today(self, chat, day, text):
        return [m['message_id'] for m in self.messages if json.loads(m['body']['content'])['text'] == text], True

    def call(self, method, route, params=None, body=None):
        if method == 'POST':
            assert params == {'receive_id_type': 'chat_id'}
            assert 'receive_id_type' not in body
            self.posts += 1
            self.messages.append({'message_id': f'synthetic-{self.posts}', 'chat_id': 'synthetic-chat', 'body': {'content': body['content']}})
            if self.disconnect:
                raise send.ApiError('outcome_unknown')
            return {'data': {'message_id': self.messages[-1]['message_id']}}
        return {'data': {'items': self.messages}}


class DeliveryLearning(unittest.TestCase):
    def payload(self):
        return {'business_date': '2026-12-09', 'message_type': 'forecast', 'target': 'synthetic-chat',
                'content_version': 'v1', 'text': '合成消息', 'authorization_evidence': 'synthetic original instruction'}

    def test_preview_dedupe_collision_and_readback(self):
        with tempfile.TemporaryDirectory() as directory:
            root, api, p = Path(directory), FakeFeishu(), self.payload()
            self.assertEqual(send.send_text(api, root, p, ['synthetic-chat'])['status'], 'prepared')
            self.assertEqual(api.posts, 0)
            self.assertEqual(send.send_text(api, root, p, ['synthetic-chat'], execute=True)['status'], 'verified')
            send.send_text(api, root, p, ['synthetic-chat'], execute=True)
            self.assertEqual(api.posts, 1)
            p['text'] = '合成修改'
            with self.assertRaises(ValueError):
                send.send_text(api, root, p, ['synthetic-chat'], execute=True)

    def test_disconnect_reconciles_no_second_post(self):
        with tempfile.TemporaryDirectory() as directory:
            root, api, p = Path(directory), FakeFeishu(), self.payload()
            api.disconnect = True
            with self.assertRaises(send.ApiError):
                send.send_text(api, root, p, ['synthetic-chat'], execute=True)
            self.assertEqual(send.send_text(api, root, p, ['synthetic-chat'], execute=True)['status'], 'verified')
            self.assertEqual(api.posts, 1)

    def test_owner_direct_message_does_not_require_group_membership(self):
        with tempfile.TemporaryDirectory() as directory:
            root, api, p = Path(directory), FakeFeishu(), self.payload()
            p['target_kind'] = 'direct'
            api.is_member = lambda target: self.fail('P2P is not listed in group membership API')
            result = send.send_text(api, root, p, {'synthetic-chat':'direct'}, execute=True)
            self.assertEqual(result['status'], 'verified')
            self.assertEqual(api.posts, 1)

    def test_unknown_not_found_and_partial_history_never_resubmit(self):
        with tempfile.TemporaryDirectory() as directory:
            root, api, p = Path(directory), FakeFeishu(), self.payload()
            api.disconnect = True
            with self.assertRaises(send.ApiError):
                send.send_text(api, root, p, ['synthetic-chat'], execute=True)
            api.messages = []
            self.assertEqual(send.send_text(api, root, p, ['synthetic-chat'], execute=True)['status'], 'unverified')
            self.assertEqual(api.posts, 1)

    def test_incremental_hook_keeps_candidates_without_rewriting_sop(self):
        with tempfile.TemporaryDirectory() as directory:
            learning._home = lambda: Path(directory)
            payload = dict(user_message='不是改旧任务而是写新版SOP，以后只给新任务用', session_id='synthetic-session', platform='feishu', turn_id='synthetic-turn')
            learning._pre_turn(**payload)
            learning._pre_turn(**payload)
            learning._post_tool(tool_name='terminal', result={'exit_code': 1, 'error': 'synthetic failure'}, tool_call_id='synthetic-call')
            files = list(Path(directory).rglob('*.private.json'))
            self.assertEqual(len(files), 2)
            self.assertTrue(all(json.loads(f.read_text(encoding='utf8'))['status'] == 'candidate' for f in files))
            self.assertFalse(list(Path(directory).rglob('SKILL.md')))


if __name__ == '__main__':
    unittest.main()

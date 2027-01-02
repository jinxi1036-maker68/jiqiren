import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('idle_recycle_test', Path(__file__).resolve().parents[1] / 'idle_recycle.py')
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)


class RecycleSafety(unittest.TestCase):
    def run_case(self, *, work=None, identity_change=False, answer=None):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            identity = {'kind': 'hermes-gateway', 'pid': 7, 'start_time': 123,
                        'hermes_home': str(home), 'state': 'ready'}
            (home / 'gateway.pid').write_text(json.dumps({**identity, 'start_time': 124 if identity_change else 123}))
            calls = []
            def pause(*args, **kwargs):
                calls.append(kwargs)
                return answer
            result = mod.request_recycle(home, 7, lambda *a, **kw: identity,
                lambda *a, **kw: work, pause)
            return result, calls

    def test_foreground_and_background_busy(self):
        for work in ({'pid': 7, 'active_agents': 1, 'active_work': []},
                     {'pid': 7, 'active_agents': 0, 'active_work': [{'kind': 'cron'}]}):
            result, calls = self.run_case(work=work)
            self.assertEqual(result['status'], 'deferred'); self.assertEqual(calls, [])

    def test_stale_or_unknown_work(self):
        for work in (None, {'pid': 8, 'active_agents': 0, 'active_work': []}, {'pid': 7}):
            result, calls = self.run_case(work=work)
            self.assertEqual(result['status'], 'refused'); self.assertEqual(calls, [])

    def test_pid_incarnation_changed(self):
        result, calls = self.run_case(identity_change=True)
        self.assertEqual(result['status'], 'refused'); self.assertEqual(calls, [])

    def test_native_nonforce_ack_and_lost_ack(self):
        idle = {'pid': 7, 'active_agents': 0, 'active_work': []}
        result, calls = self.run_case(work=idle, answer={'pid': 7, 'force': False, 'pausing': True})
        self.assertEqual(result['status'], 'accepted'); self.assertEqual(calls, [{'timeout': 8.0, 'force': False}])
        result, calls = self.run_case(work=idle)
        self.assertEqual(result['status'], 'unknown'); self.assertEqual(len(calls), 1)


if __name__ == '__main__': unittest.main()

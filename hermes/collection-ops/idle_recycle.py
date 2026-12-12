"""Request native restart-when-idle; never kill or start a gateway here.

Run through the pinned source/PM launcher. The existing watchdog restarts the
gateway after its clean exit. Unknown identity/work/control answers fail closed.
"""
import argparse
import json
from pathlib import Path


def request_recycle(home, expected_pid, identify, query, pause):
    identity = identify(home, timeout=5.0)
    if not isinstance(identity, dict) or identity.get('pid') != expected_pid:
        return {'status': 'refused', 'reason': 'identity_unavailable_or_changed'}
    if identity.get('kind') != 'hermes-gateway' or Path(identity.get('hermes_home') or '').resolve() != home.resolve():
        return {'status': 'refused', 'reason': 'wrong_home_or_kind'}
    if identity.get('state') != 'ready':
        return {'status': 'refused', 'reason': 'not_serving'}
    published = json.loads((home / 'gateway.pid').read_text(encoding='utf-8-sig'))
    if any(published.get(k) != identity.get(k) for k in ('pid', 'start_time', 'kind')):
        return {'status': 'refused', 'reason': 'published_identity_changed'}
    work = query(home, 'active-work', timeout=5.0)
    if not isinstance(work, dict) or work.get('pid') != expected_pid:
        return {'status': 'refused', 'reason': 'live_work_unavailable'}
    if type(work.get('active_agents')) is not int or not isinstance(work.get('active_work'), list):
        return {'status': 'refused', 'reason': 'invalid_live_work'}
    if work['active_agents'] != 0 or work['active_work']:
        return {'status': 'deferred', 'reason': 'work_in_progress'}
    # Native implementation re-checks foreground, cron, delegations, notices and
    # inbound delivery at cutover. Work arriving after the read is allowed to finish.
    answer = pause(home, timeout=8.0, force=False)
    if not isinstance(answer, dict) or answer.get('pid') != expected_pid or answer.get('force') is not False:
        return {'status': 'unknown', 'reason': 'no_safe_ack_no_force_fallback'}
    return {'status': 'accepted' if answer.get('pausing') is True else 'deferred',
            'reason': 'native_restart_when_idle', 'pid': expected_pid,
            'waiting_count': len(answer.get('waiting_on') or [])}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--home', type=Path, required=True)
    parser.add_argument('--pid', type=int, required=True)
    args = parser.parse_args()
    from gateway.control_socket import identify_gateway, query_gateway_control, pause_gateway_for_update
    result = request_recycle(args.home.resolve(), args.pid, identify_gateway,
                             query_gateway_control, pause_gateway_for_update)
    print(json.dumps(result))
    return 0 if result['status'] == 'accepted' else 2


if __name__ == '__main__':
    raise SystemExit(main())

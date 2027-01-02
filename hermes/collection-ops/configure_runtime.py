"""Apply scoped config and update only the two existing collection cron jobs."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

from feishu_send import atomic_json


def configure(home, engine, account_name, space_name, interpreter):
    sys.path.insert(0, str(engine))
    from ruamel.yaml import YAML
    yaml = YAML()
    config_file = home / 'config.yaml'
    original = config_file.read_text(encoding='utf-8-sig')
    config = yaml.load(original)
    enabled = [str(k) for k, v in config['platforms'].items() if v.get('enabled') is True]
    if enabled != ['feishu']:
        raise RuntimeError('Refuse configuration with unexpected enabled channels')
    native_check = home / 'state/collection-ops/native-hooks.private.json'
    check = json.loads(native_check.read_text(encoding='utf8'))
    if check.get('native_hook_dispatch') is not True or check.get('incremental_candidates') != 2:
        raise RuntimeError('Incremental hook acceptance required')
    policy = json.loads((home / 'tools/company-feishu-crosschat/policy.json').read_text(encoding='utf8'))
    jobs_file = home / 'cron/jobs.json'
    old_jobs = json.loads(jobs_file.read_text(encoding='utf8'))['jobs']
    reminders = [j for j in old_jobs if j['name'].startswith('平顶山每日采集日报')]
    forecasts = [j for j in old_jobs if j['name'].startswith('平顶山产能预告')]
    if len(reminders) != 1 or len(forecasts) != 1:
        raise RuntimeError('Existing collection jobs not uniquely identified')
    reminder, forecast = reminders[0], forecasts[0]
    owner_dm = reminder['origin']['chat_id']
    # Reuse exact existing targets/authorization; never infer a new group by name.
    target_match = re.search(r'container_id=(oc_[a-zA-Z0-9]+)', forecast['prompt'])
    if target_match:
        target = target_match.group(1)
    else:
        # Re-running after the original job prompt was replaced must retain the
        # already-bound target, not infer a new chat from names or current text.
        existing = json.loads((home / 'tools/company-collection-ops/runtime.private.json').read_text(encoding='utf8'))
        target = existing['forecast_group']
    policy_text = json.dumps(policy)
    if owner_dm not in policy_text or target not in policy_text:
        raise RuntimeError('Existing target is outside current policy')
    runtime = {'space_name': space_name, 'reopen_closed_space':True, 'page_label':'p1', 'account_display_name':account_name,
               'account_id':'ldp:visible-name:' + account_name, 'identity_basis':'visible account name, no API user-id assertion',
               'autosave_verified':None, 'autosave_evidence':None,
               'write_adapter_status':'held_until_page_contract_and_no_autosave_verified',
               'owner_dm':owner_dm, 'forecast_group':target, 'allowed_message_targets':[owner_dm,target],
               'message_target_kinds':{owner_dm:'direct',target:'group'},
               'reminder_authorization':{'existing_job_id':reminder['id'],'scope':'same reminder to same Owner at same schedule'},
               'forecast_authorization':{'existing_job_id':forecast['id'],'scope':'same daily provided values to existing authorized group'}}
    runtime_path = home / 'tools/company-collection-ops/runtime.private.json'
    if runtime_path.is_file():
        prior = json.loads(runtime_path.read_text(encoding='utf8'))
        if all(prior.get(k) == runtime[k] for k in ('account_id', 'space_name', 'page_label')):
            for key in ('autosave_verified', 'autosave_evidence', 'write_adapter_status', 'reopen_closed_space'):
                if key in prior:
                    runtime[key] = prior[key]
    atomic_json(runtime_path, runtime)
    plugins = config.setdefault('plugins', {}).setdefault('enabled', [])
    if 'company_collection_learning' not in plugins:
        plugins.append('company_collection_learning')
    config.setdefault('auxiliary', {}).setdefault('background_review', {})['enabled'] = False
    # Keep compression/model/context limits unchanged until real migration gates pass.
    import io
    stream = io.StringIO(); yaml.dump(config, stream)
    rendered = stream.getvalue()
    parsed = yaml.load(rendered)
    assert [str(k) for k, v in parsed['platforms'].items() if v.get('enabled') is True] == ['feishu']
    assert parsed['auxiliary']['background_review']['enabled'] is False
    if parsed['model'] != yaml.load(original)['model'] or parsed.get('compression') != yaml.load(original).get('compression'):
        raise RuntimeError('Unexpected model/compression drift')
    temp = config_file.with_suffix('.yaml.collection.tmp')
    temp.write_text(rendered, encoding='utf8')
    # Independent second parser instance: malformed YAML never reaches restart.
    YAML(typ='safe').load(temp.read_text(encoding='utf8'))
    temp.replace(config_file)
    scripts = home / 'scripts'; scripts.mkdir(exist_ok=True)
    from cron.jobs import update_job
    unchanged = {j['id']: j for j in old_jobs if j['id'] not in (reminder['id'],forecast['id'])}
    for job, kind in ((reminder,'reminder'), (forecast,'forecast')):
        filename = 'collection-' + kind + '.py'
        (scripts / filename).write_text(
            "from pathlib import Path\nimport sys\nhome=Path(__file__).resolve().parents[1]\n"
            "sys.path.insert(0,str(home/'tools/company-collection-ops'))\n"
            f"from cron_collection import run\nrun(home,{kind!r},execute=True)\n", encoding='utf8')
        updated = update_job(job['id'], {'script':filename, 'no_agent':True,
                                        'interpreter':str(interpreter), 'skills':[], 'skill':None,
                                        'prompt':'Existing collection schedule; deterministic script handles the same authorized delivery.'})
        if not updated or updated['schedule'] != job['schedule'] or updated['origin'] != job['origin']:
            raise RuntimeError('Cron schedule/recipient drift')
    new_jobs = json.loads(jobs_file.read_text(encoding='utf8'))['jobs']
    assert {j['id']:j for j in new_jobs if j['id'] in unchanged} == unchanged
    result = {'learning_enabled':True, 'full_background_review_enabled':False, 'model_changed':False,
              'compression_changed':False,'converted_collection_jobs':[reminder['id'],forecast['id']],
              'other_jobs_unchanged':len(unchanged),'config_sha256':hashlib.sha256(config_file.read_bytes()).hexdigest(),
              'business_write_adapter':runtime['write_adapter_status']}
    atomic_json(home / 'state/collection-ops/configuration.private.json', result)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    for name in ('home','engine','interpreter'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--account-display-name',required=True)
    parser.add_argument('--space-name',required=True)
    a=parser.parse_args()
    configure(a.home.resolve(),a.engine.resolve(),a.account_display_name,a.space_name,a.interpreter.resolve())

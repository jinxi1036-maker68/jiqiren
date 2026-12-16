"""Deploy reviewed edge tools and progressively disclose existing private skills."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil

from feishu_send import atomic_json


def split_private_skill(source, target):
    text = source.read_text(encoding='utf-8-sig')
    references = target / 'references'
    references.mkdir(parents=True, exist_ok=True)
    header = ('# SUPERSEDED methods / dated source reference\n\n'
              '原文用于追溯；不是当前授权或当日人员设备事实。业务 SOP 保留其原有批准/DRAFT 标识；'
              '用本批明确版本核对。旧回退/坐标/React注入/换空间/位置选择器方法已停用。\n\n')
    (references / 'original-20261209.private.md').write_text(header + text, encoding='utf8')
    sections = re.split(r'(?=^#{1,3} )', text, flags=re.M)
    index = ['# 本机按需参考索引', '', '源文件 SHA256: ' + hashlib.sha256(text.encode()).hexdigest(),
             '', '只读当前任务所需小节。历史快变量必须现核；不要一次加载全部文件。', '']
    sequence = 0
    for section in sections:
        if not section.strip() or section.startswith('---'):
            continue
        title = section.splitlines()[0].lstrip('# ').strip()
        # Chunk on paragraph boundaries; never silently drop a long SOP.
        pieces, chunk = [], ''
        for paragraph in section.split('\n\n'):
            if chunk and len(chunk) + len(paragraph) > 5500:
                pieces.append(chunk); chunk = ''
            chunk += paragraph + '\n\n'
        if chunk:
            pieces.append(chunk)
        links = []
        for piece in pieces:
            filename = f'legacy-{sequence:03d}.private.md'
            (references / filename).write_text(header + piece, encoding='utf8')
            links.append(f'[{sequence}]({filename})'); sequence += 1
        index.append(f'- {title}: ' + ' '.join(links))
    (references / 'legacy-index.private.md').write_text('\n'.join(index) + '\n', encoding='utf8')
    return {'source_sha256': hashlib.sha256(text.encode()).hexdigest(), 'original_chars': len(text), 'reference_parts': sequence}


def deploy(source, home):
    backup = home / 'backups/collection-implementation-20261209'
    if not (backup / 'manifest.private.json').exists():
        raise RuntimeError('Completed recovery point required before deployment')
    runtime = home / 'tools/company-collection-ops'
    runtime.mkdir(parents=True, exist_ok=True)
    for file in source.iterdir():
        if file.is_file() and file.suffix in ('.mjs', '.py', '.ps1') and not file.name.startswith('legacy-'):
            shutil.copy2(file, runtime / file.name)
    report = {'runtime': str(runtime), 'skills': {}, 'source_hashes': {}}
    for name in ('ldp-platform-map', 'collection-sop-fill', 'daily-collection-report'):
        target = home / 'skills/company-ops' / name
        original = backup / 'skills/company-ops' / name / 'SKILL.md'
        report['skills'][name] = split_private_skill(original, target)
        shutil.copytree(source / 'skills' / name, target, dirs_exist_ok=True)
        report['skills'][name]['entry_chars'] = len((target / 'SKILL.md').read_text(encoding='utf8'))
    scripts = home / 'skills/company-ops/ldp-platform-map/scripts'
    for name in ('ldp-task-form.mjs', 'ldp-task-batch.mjs'):
        shutil.copy2(source / 'legacy-form.mjs', scripts / name)
    plugin = home / 'plugins/company_collection_learning'
    shutil.copytree(source / 'learning_plugin', plugin, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__'))
    for file in runtime.iterdir():
        if file.is_file() and not file.name.endswith('.private.json'):
            report['source_hashes'][file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
    atomic_json(home / 'state/collection-ops/deployment.private.json', report)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--home', type=Path, required=True)
    args = parser.parse_args()
    deploy(args.source.resolve(), args.home.resolve())

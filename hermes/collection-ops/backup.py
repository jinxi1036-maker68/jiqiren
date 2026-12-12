"""Local, consistent recovery point. Never put its output in the public repo."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timezone


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def snapshot(home: Path, destination: Path, resume=False, parent: Path | None = None):
    home, destination = home.resolve(), destination.resolve()
    if destination.exists() and (not resume or (destination / 'manifest.private.json').exists()):
        raise ValueError('Destination must be new; do not overwrite a recovery point')
    destination.mkdir(parents=True, exist_ok=resume)
    manifest = {'created_at': datetime.now(timezone.utc).isoformat(),
                'source_home': str(home), 'files': {}, 'databases': {}}
    if parent:
        parent = parent.resolve()
        if not (parent / 'manifest.private.json').exists():
            raise ValueError('Verified full parent recovery point required')
        manifest['parent_recovery_point'] = str(parent)
    def copy_file(src, dst):
        src, dst = Path(src), Path(dst)
        if not (resume and dst.exists() and src.stat().st_size == dst.stat().st_size
                and src.stat().st_mtime_ns == dst.stat().st_mtime_ns):
            shutil.copy2(src, dst)
        return str(dst)

    names = ['config.yaml', '.env', 'SOUL.md', 'AGENTS.md', 'USER.md',
                 'MEMORY.md', 'skills', 'plugins', 'cron', 'memories',
                 'gateway-service', 'scripts', 'hooks', 'sessions/sessions.json', 'state/gateway-runtime.json', 'state/collection-ops']
    names += ['tools/company-collection-ops', 'bin/hermes.exe', 'bin/hermes-acp.exe'] if parent else ['tools']
    for name in names:
        src, dst = home / name, destination / name
        if not src.exists():
            continue
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=resume, copy_function=copy_file,
                            ignore=shutil.ignore_patterns('__pycache__', 'node_modules', '.git', '.venv', 'venv', '*.db-wal', '*.db-shm'))
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            copy_file(src, dst)
    for src in sorted(home.glob('*.db')):
        print('Backing up ' + src.name, flush=True)
        dst = destination / src.name
        with closing(sqlite3.connect(src.as_uri() + '?mode=ro', uri=True, timeout=30)) as source:
            with closing(sqlite3.connect(dst)) as target:
                source.backup(target, pages=4096, sleep=0.05)
                result = target.execute('PRAGMA quick_check').fetchall()
                if result != [('ok',)]:
                    raise RuntimeError(f'Backup integrity failed: {src.name}')
                tables = [r[0] for r in target.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        # Restore to a separate file, then check that the restored DB opens and agrees.
        probe = destination / (src.name + '.restore-probe')
        shutil.copy2(dst, probe)
        with closing(sqlite3.connect(probe.as_uri() + '?mode=ro', uri=True)) as restored:
            if restored.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                raise RuntimeError('Restore probe failed')
            restored_tables = [r[0] for r in restored.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            if restored_tables != tables:
                raise RuntimeError('Restore schema mismatch')
        if digest(dst) != digest(probe):
            raise RuntimeError('Restore bytes mismatch')
        probe.unlink()
        manifest['databases'][src.name] = {'restore_verified': True, 'tables': len(tables)}
    for path in sorted(destination.rglob('*')):
        if path.is_file():
            manifest['files'][path.relative_to(destination).as_posix()] = {
                'bytes': path.stat().st_size, 'sha256': digest(path)}
    (destination / 'manifest.private.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding='utf8')
    print(json.dumps({'backup': str(destination), 'file_count': len(manifest['files']),
                      'databases': manifest['databases']}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--home', required=True, type=Path)
    parser.add_argument('--destination', required=True, type=Path)
    parser.add_argument('--resume', action='store_true', help='Finish an incomplete recovery point; never overwrites a completed manifest')
    parser.add_argument('--parent', type=Path, help='Verified full recovery point for unchanged binary tools; snapshot current company tools and state')
    args = parser.parse_args()
    snapshot(args.home, args.destination, args.resume, args.parent)

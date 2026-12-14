"""Allowlisted Linux distribution; exclude runtimes, private data and test outputs."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TOP = {'launcher.py', 'bootstrap_linux.py', 'start.sh', 'requirements.txt', 'requirements-linux.lock', 'THIRD_PARTY_NOTICES.txt', 'CONTRACT.txt', '.gitignore'}
TREES = {'clipworkbench', 'frontend', 'tests', 'tools', 'licenses'}
SKIP = {'node_modules', '.venv', '.runtime', '__pycache__', '.pytest_cache', '.git', 'dist', 'data', 'verification', 'media-verified'}
EXCLUDE = {'tests/test_bootstrap.py', 'tools/build_preview.py'}
DOCS = {'사용안내.txt': '사용안내-Linux.txt', '검증상태.txt': '검증상태-Linux.txt'}
PUBLIC_CATALOGS = {'clipworkbench/data/gemini-voices.json', 'clipworkbench/data/google-cloud-voices.json'}


def selected(root: Path = ROOT):
    entries = {}
    # Keep the broad private-data exclusion. These two versioned, sanitized
    # public snapshots are the only permitted files beneath any data directory.
    for name in sorted(PUBLIC_CATALOGS):
        path = root / name
        if path.is_symlink() or any(p.is_symlink() for p in path.parents if p != root.parent) or not path.is_file():
            raise RuntimeError('Required normal public catalog missing: ' + name)
        entries[name] = path
    for name in sorted(TOP):
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise RuntimeError('Required normal file missing: ' + name)
        entries[name] = path
    for target, source in DOCS.items():
        path = root / source
        if not path.exists():
            path = root / target  # Rebuilding an extracted Linux distribution.
        if path.is_symlink() or not path.is_file():
            raise RuntimeError('Required Linux guide missing: ' + target)
        entries[target] = path
    for tree in sorted(TREES):
        base = root / tree
        if base.is_symlink() or not base.is_dir():
            raise RuntimeError('Required normal source tree missing: ' + tree)
        for directory, dirs, files in os.walk(base, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith('.env'))
            for name in dirs:
                if (Path(directory) / name).is_symlink():
                    raise RuntimeError('Directory symlink cannot ship')
            for name in sorted(files):
                path = Path(directory) / name
                rel = path.relative_to(root).as_posix()
                if rel in EXCLUDE or name.startswith('.env') or path.suffix in {'.pyc', '.log', '.db', '.sqlite', '.sqlite3'}:
                    continue
                if path.is_symlink():
                    raise RuntimeError('File symlink cannot ship: ' + rel)
                if path.is_file():
                    entries[rel] = path
    return sorted(entries.items())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--extract-to', type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.extract_to.mkdir(parents=True, exist_ok=False)
    entries = selected()
    manifest = {name: {'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'bytes': path.stat().st_size,
                       'mode': '0755' if name == 'start.sh' else '0644'} for name, path in entries}
    prefix = 'ClipWorkbench-Linux'
    with zipfile.ZipFile(args.output, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name, path in entries:
            info = zipfile.ZipInfo.from_file(path, prefix + '/' + name)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | int(manifest[name]['mode'], 8)) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())
        archive.writestr(prefix + '/MANIFEST.sha256.json', json.dumps(manifest, ensure_ascii=False, indent=2))
    with zipfile.ZipFile(args.output) as archive:
        if archive.testzip() is not None:
            raise RuntimeError('Archive CRC failed')
        for info in archive.infolist():
            name = info.filename
            if name.startswith('/') or '..' in Path(name).parts or not name.startswith(prefix + '/'):
                raise RuntimeError('Unsafe archive entry')
        archive.extractall(args.extract_to)
    extracted = args.extract_to / prefix
    actual = {p.relative_to(extracted).as_posix() for p in extracted.rglob('*') if p.is_file()}
    if actual != set(manifest) | {'MANIFEST.sha256.json'}:
        raise RuntimeError('Extracted payload set differs')
    for name, expected in manifest.items():
        path = extracted / name
        if path.stat().st_size != expected['bytes'] or hashlib.sha256(path.read_bytes()).hexdigest() != expected['sha256']:
            raise RuntimeError('Extracted bytes differ: ' + name)
        path.chmod(int(expected['mode'], 8))
    for name in ('start.cmd', 'bootstrap.py', 'requirements-windows.lock', 'vendor', '.venv', '.runtime'):
        if (extracted / name).exists():
            raise RuntimeError('Non-Linux/private payload leaked: ' + name)
    result = {'archive': str(args.output), 'sha256': hashlib.sha256(args.output.read_bytes()).hexdigest(),
              'bytes': args.output.stat().st_size, 'payload_files': len(manifest), 'extract_root': str(extracted),
              'manifest_verified': True, 'target': 'Linux',
              'note': 'Packaging receipt only; actual install, runtime and browser checks are separate.'}
    args.output.with_suffix('.receipt.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

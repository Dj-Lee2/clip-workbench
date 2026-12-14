"""Build an allowlisted private Windows preview, with byte-level manifest."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[1]
TOP={'launcher.py','bootstrap.py','start.cmd','requirements.txt','requirements-windows.lock','사용안내.txt','THIRD_PARTY_NOTICES.txt','검증상태.txt','CONTRACT.txt','.gitignore'}
TREES={'clipworkbench','frontend','tests','tools','vendor','licenses'}
SKIP={'node_modules','.venv','.runtime','__pycache__','.pytest_cache','.git','dist','data'}
PUBLIC_CATALOGS={'clipworkbench/data/gemini-voices.json','clipworkbench/data/google-cloud-voices.json'}


def selected():
    found=[]
    # Do not allow arbitrary data (especially private credentials) to ship.
    for name in sorted(PUBLIC_CATALOGS):
        path=ROOT/name
        if path.is_symlink() or any(p.is_symlink() for p in path.parents if p != ROOT.parent) or not path.is_file():
            raise RuntimeError('Required normal public catalog missing: '+name)
        found.append((name,path))
    for path in ROOT.rglob('*'):
        relative=path.relative_to(ROOT)
        if any(part in SKIP or part.startswith('.env') for part in relative.parts):
            continue
        if not path.is_file():
            continue
        if len(relative.parts)==1 and path.name not in TOP:
            continue
        if len(relative.parts)>1 and relative.parts[0] not in TREES:
            continue
        if len(relative.parts) > 2 and relative.parts[:3] == ('tests', 'fixtures', 'media-verified'):
            continue
        if path.suffix in {'.pyc','.log','.db','.sqlite','.sqlite3'}:
            continue
        if path.is_symlink():
            raise RuntimeError('Symlinks must not be shipped: '+str(relative))
        found.append((relative.as_posix(),path))
    return sorted(found)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--extract-to',type=Path,required=True)
    args=parser.parse_args()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.extract_to.mkdir(parents=True,exist_ok=False)
    entries=selected()
    assert TOP-{'.gitignore'} <= {name for name,_ in entries}
    manifests={name:{'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'bytes':path.stat().st_size} for name,path in entries}
    prefix='ClipWorkbench'
    with zipfile.ZipFile(args.output,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for name,path in entries:
            z.write(path,prefix+'/'+name)
        z.writestr(prefix+'/MANIFEST.sha256.json',json.dumps(manifests,ensure_ascii=False,indent=2))
    with zipfile.ZipFile(args.output) as z:
        assert z.testzip() is None
        for name in z.namelist():
            assert not name.startswith('/') and '..' not in Path(name).parts
        z.extractall(args.extract_to)
    extracted=args.extract_to/prefix
    actual={p.relative_to(extracted).as_posix() for p in extracted.rglob('*') if p.is_file()}
    assert actual == set(manifests)|{'MANIFEST.sha256.json'}
    for name,expected in manifests.items():
        path=extracted/name
        assert path.stat().st_size==expected['bytes']
        assert hashlib.sha256(path.read_bytes()).hexdigest()==expected['sha256']
    summary={'archive':str(args.output),'sha256':hashlib.sha256(args.output.read_bytes()).hexdigest(),'bytes':args.output.stat().st_size,'payload_files':len(manifests),'extract_root':str(extracted),'manifest_verified':True,'windows_native_install_verified':False}
    args.output.with_suffix('.receipt.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()

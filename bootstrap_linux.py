"""Linux bootstrap: standard-library only, consented private hash-locked install."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
SUPPORTED_PYTHON = ((3, 11), (3, 13))


def installer_env() -> dict[str, str]:
    # Do not reuse another app's pip index, target, prefix or Python injection.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('PIP_', 'PYTHON')) and k not in {'VIRTUAL_ENV', '__PYVENV_LAUNCHER__'}}
    env['PIP_CONFIG_FILE'] = os.devnull
    env['PYTHONUTF8'] = '1'
    return env


def locked_versions(lock: Path) -> dict[str, str]:
    return dict(re.findall(r'^([A-Za-z0-9_.-]+)==([^\s\\;]+)', lock.read_text(encoding='utf-8'), re.M))


def ready(python: Path, lock: Path) -> bool:
    if not python.is_file():
        return False
    code = (
        'import importlib.metadata as m,json,sys;'
        'import fastapi,uvicorn,multipart,yt_dlp,imageio_ffmpeg,pycapcut,httpx,numpy,pydantic_core;'
        'from PIL import Image;'
        'print(json.dumps({"prefix":sys.prefix,"version":list(sys.version_info[:2]),'
        '"packages":{n:m.version(n) for n in json.loads(sys.argv[1])}}))'
    )
    expected = locked_versions(lock)
    if not expected:
        return False
    try:
        result = subprocess.run([str(python), '-I', '-c', code, json.dumps(list(expected))],
                                env=installer_env(), capture_output=True, text=True,
                                timeout=30, check=True)
        actual = json.loads(result.stdout)
        version = tuple(actual['version'])
        return (Path(actual['prefix']).resolve() == python.parent.parent.resolve()
                and SUPPORTED_PYTHON[0] <= version <= SUPPORTED_PYTHON[1]
                and actual['packages'] == expected)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return False


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description='클립작업실 Linux: 처음 한 번 전용 환경을 설치한 뒤 로컬 브라우저로 실행합니다.')
    parser.add_argument('--yes', action='store_true', help='첫 실행의 PyPI 패키지 설치에 동의')
    parser.add_argument('--install-only', action='store_true', help='설치와 실행 환경 점검만 수행')
    parser.add_argument('--check', action='store_true', help='이미 설치된 환경만 점검 (설치/서버 실행 없음)')
    parser.add_argument('--no-browser', action='store_true', help='기본 브라우저를 열지 않음 (서버/SSH용)')
    parser.add_argument('--port', type=int, default=8765, help='로컬 포트 (사용 중이면 빈 포트 자동 선택)')
    parser.add_argument('--data-dir', type=Path, help='별도 작업 데이터 폴더')
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error('포트는 0~65535 범위여야 합니다.')
    if args.check and args.install_only:
        parser.error('--check와 --install-only는 함께 사용할 수 없습니다.')
    return args


def prepare(root: Path, *, consent: bool, check_only: bool) -> Path:
    import fcntl
    lockfile = root / 'requirements-linux.lock'
    if not lockfile.is_file():
        raise RuntimeError('requirements-linux.lock이 없습니다. 패키지를 완전히 압축 해제해 주세요.')
    environment = root / '.venv'
    if environment.is_symlink():
        raise RuntimeError('.venv 바로가기는 사용하지 않습니다. 새 폴더에 패키지를 풀어 주세요.')
    python = environment / 'bin/python'
    setup_lock = root / '.setup.lock'
    if setup_lock.is_symlink():
        raise RuntimeError('설치 잠금 파일이 바로가기입니다. 새 폴더에 패키지를 풀어 주세요.')
    # Serialise only setup; release before the long-running app starts.
    with setup_lock.open('a') as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('다른 창에서 패키지를 설치하고 있습니다. 설치 후 다시 실행해 주세요.') from None
        if ready(python, lockfile):
            return python
        if check_only:
            raise RuntimeError('전용 실행 환경이 준비되지 않았습니다. bash start.sh로 먼저 설치해 주세요.')
        if not consent:
            print('처음 한 번 공식 PyPI에서 패키지를 내려받아 앱 폴더의 .venv에만 설치합니다.', flush=True)
            print('관리자 권한이나 전역 Python 변경은 사용하지 않습니다. 인터넷이 필요합니다.', flush=True)
            if not sys.stdin.isatty():
                raise RuntimeError('설치 동의가 필요합니다. 터미널에서 실행하거나 --yes를 명시해 주세요.')
            if input('설치할까요? (Y/N): ').strip().lower() != 'y':
                raise RuntimeError('설치하지 않았습니다.')
        if not environment.exists():
            print('전용 Python 환경을 만듭니다.', flush=True)
            try:
                subprocess.run([sys.executable, '-I', '-m', 'venv', str(environment)],
                               cwd=root, env=installer_env(), timeout=120, check=True)
            except subprocess.SubprocessError:
                raise RuntimeError('가상환경 생성에 실패했습니다. 사용안내.txt의 python3-venv 준비 단계를 확인해 주세요. 기존 파일은 삭제하지 않았습니다.') from None
        elif not (environment / 'pyvenv.cfg').is_file():
            raise RuntimeError('기존 .venv가 정상 가상환경이 아닙니다. 파일을 보존한 채 새 폴더에 압축을 풀어 주세요.')
        if not python.is_file():
            raise RuntimeError('전용 Python 실행 파일을 찾지 못했습니다. 새 폴더에 압축을 풀어 다시 설치해 주세요.')
        env = installer_env()
        identity = subprocess.run(
            [str(python), '-I', '-c', 'import sys,json;print(json.dumps({"prefix":sys.prefix,"base_prefix":sys.base_prefix,"version":list(sys.version_info[:2])}))'],
            cwd=root, env=env, capture_output=True, text=True, timeout=30, check=True,
        )
        try:
            value = json.loads(identity.stdout)
            private = (Path(value['prefix']).resolve() == environment.resolve()
                       and Path(value['base_prefix']).resolve() != environment.resolve()
                       and SUPPORTED_PYTHON[0] <= tuple(value['version']) <= SUPPORTED_PYTHON[1])
        except (ValueError, KeyError, TypeError):
            private = False
        if not private:
            raise RuntimeError('전용 가상환경이 아니므로 설치를 중단했습니다. 새 폴더에 패키지를 풀어 주세요.')
        pip = [str(python), '-I', '-m', 'pip']
        print('해시로 고정된 Linux 패키지를 설치합니다.', flush=True)
        subprocess.run(pip + ['install', '--index-url', 'https://pypi.org/simple',
                             '--disable-pip-version-check', '--only-binary=:all:',
                             '--require-hashes', '-r', str(lockfile)],
                       cwd=root, env=env, timeout=900, check=True)
        subprocess.run(pip + ['check'], cwd=root, env=env, timeout=60, check=True)
        if not ready(python, lockfile):
            raise RuntimeError('설치한 패키지와 고정 버전 또는 실행 환경이 일치하지 않습니다.')
        marker = environment / 'clip-workbench-lock.sha256'
        marker.write_text(hashlib.sha256(lockfile.read_bytes()).hexdigest() + '\n', encoding='ascii')
        return python


def main(argv=None) -> int:
    args = parse_args(argv)
    if sys.platform != 'linux':
        raise RuntimeError('이 실행기는 Linux용입니다.')
    if not SUPPORTED_PYTHON[0] <= sys.version_info[:2] <= SUPPORTED_PYTHON[1]:
        raise RuntimeError('Python 3.11~3.13을 사용해 주세요. CLIP_WORKBENCH_PYTHON으로 실행 파일을 지정할 수 있습니다.')
    if platform.machine().lower() not in {'aarch64', 'arm64', 'x86_64', 'amd64'}:
        raise RuntimeError('이 패키지는 64비트 Linux ARM64 또는 x86-64용입니다.')
    python = prepare(ROOT, consent=args.yes, check_only=args.check)
    check = subprocess.run([str(python), '-I', str(ROOT / 'tools/check_linux.py')],
                           cwd=ROOT, env=installer_env(), timeout=45)
    if check.returncode:
        return check.returncode
    if args.install_only or args.check:
        return 0
    command = [str(python), '-I', str(ROOT / 'launcher.py'), '--port', str(args.port)]
    if args.no_browser or not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
        command.append('--no-browser')
    if args.data_dir is not None:
        command.extend(['--data-dir', str(args.data_dir.expanduser().absolute())])
    # Replace the bootstrap so Ctrl+C/TERM reach the real server directly.
    os.execve(str(python), command, installer_env())
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print('\n설치 또는 실행을 마치지 못했습니다: ' + str(exc), file=sys.stderr, flush=True)
        raise SystemExit(1)
    except KeyboardInterrupt:
        print('\n중단했습니다. 기존 작업 파일은 유지됩니다.', flush=True)
        raise SystemExit(130)

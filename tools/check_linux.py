"""Read-only native media preflight for the shipped Linux environment."""
from __future__ import annotations
import json
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    result = {'platform': platform.system(), 'architecture': platform.machine(), 'python': platform.python_version(), 'checks': {}, 'errors': []}
    try:
        from clipworkbench import __version__
        from clipworkbench.media import ffmpeg_executable
        from clipworkbench.media_text import font_path
        from PIL import ImageFont
        result['version'] = __version__
        ffmpeg = ffmpeg_executable()
        response = subprocess.run([ffmpeg, '-hide_banner', '-version'], capture_output=True, text=True, timeout=15, check=True)
        result['checks']['ffmpeg'] = response.stdout.splitlines()[0]
        font = font_path('한글 자막 확인')
        parsed = ImageFont.truetype(str(font), 30)
        if parsed.getlength('한글 자막 확인') <= 0:
            raise RuntimeError('한글 글꼴을 읽지 못했습니다.')
        result['checks']['korean_font'] = str(font)
        result['checks']['frontend'] = (ROOT / 'clipworkbench/static/index.html').is_file()
        if not result['checks']['frontend']:
            raise RuntimeError('빌드된 화면 파일이 없습니다. 전체 실행 패키지를 다시 받아 주세요.')
    except (ImportError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        result['errors'].append(str(exc))
    result['status'] = 'ready' if not result['errors'] else 'not_ready'
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    if result['errors']:
        print('Debian/Ubuntu 준비 예: sudo apt install python3-venv ffmpeg fonts-noto-cjk', file=sys.stderr)
        print('앱이 시스템 패키지를 자동으로 설치하지는 않습니다. 사용안내.txt를 확인해 주세요.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

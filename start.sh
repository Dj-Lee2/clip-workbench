#!/usr/bin/env bash
# Clip Workbench Linux launcher: private environment, no sudo/global changes.
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
if [[ "$(uname -s)" != "Linux" ]]; then
  printf '%s\n' '이 실행기는 Linux용입니다.' >&2
  exit 1
fi
PYTHON=""
if [[ -n "${CLIP_WORKBENCH_PYTHON:-}" ]]; then
  PYTHON="$CLIP_WORKBENCH_PYTHON"
else
  for candidate in python3 python3.13 python3.12 python3.11; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -I -c 'import sys; sys.exit(not ((3, 11) <= sys.version_info[:2] <= (3, 13)))' >/dev/null 2>&1; then
      PYTHON="$(command -v "$candidate")"
      break
    fi
  done
fi
if [[ -z "$PYTHON" ]]; then
  printf '%s\n' 'Python 3.11~3.13이 필요합니다. 사용안내.txt의 설치 준비를 확인해 주세요.' >&2
  exit 1
fi
exec "$PYTHON" -I "$ROOT/bootstrap_linux.py" "$@"

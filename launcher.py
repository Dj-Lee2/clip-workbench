"""Start only a loopback listener, with a private per-user workspace."""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

# Isolated Python (-I) deliberately omits the script directory. Only admit this
# exact application tree, never the working directory or an inherited PYTHONPATH.
if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from clipworkbench.server import create_app, default_home


def bind_loopback(preferred: int = 8765) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name == "nt":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        sock.bind(("127.0.0.1", preferred))
    except OSError:
        sock.close()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name == "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    sock.setblocking(False)
    return sock


def open_after_ready(url: str, token: str):
    # A bounded foreground-readiness helper, not a background polling service.
    for _ in range(100):
        try:
            with urllib.request.urlopen(url + "/api/health", timeout=0.8) as response:
                if json.load(response).get("name") == "클립작업실":
                    webbrowser.open(url)
                    return
        except (OSError, ValueError):
            pass
        time.sleep(0.1)


def main():
    parser = argparse.ArgumentParser(description="클립작업실 로컬 실행")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-dir", type=Path)
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    home = (args.data_dir or default_home()).resolve()
    from clipworkbench.instance import WorkspaceBusy, WorkspaceLock
    try:
        with WorkspaceLock(home):
            serve(home, args)
    except WorkspaceBusy as exc:
        print(str(exc), flush=True)


def serve(home: Path, args):
    (home / "tmp").mkdir(parents=True, exist_ok=True)
    tempfile.tempdir = str(home / "tmp")
    for key in ("TMPDIR", "TMP", "TEMP"):
        os.environ[key] = str(home / "tmp")
    sock = bind_loopback(args.port)
    port = sock.getsockname()[1]
    app = create_app(home, allowed_port=port)
    url = f"http://127.0.0.1:{port}"
    print("\n클립작업실이 내 PC에서 실행됩니다.", flush=True)
    print("화면 주소: " + url, flush=True)
    print("작업 폴더: " + str(home), flush=True)
    print("이 창을 닫으면 앱이 종료됩니다. 영상 출력 중에는 기다려 주세요.\n", flush=True)
    if not args.no_browser:
        threading.Thread(target=open_after_ready, args=(url, app.state.token), daemon=True).start()
    import uvicorn
    config = uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, log_level="warning")
    server = uvicorn.Server(config)
    try:
        server.run(sockets=[sock])
    finally:
        sock.close()


if __name__ == "__main__":
    main()

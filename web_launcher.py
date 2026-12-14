"""Single-process VPS entrypoint: loopback only, behind the exact HTTPS origin."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import sys
import tempfile

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from clipworkbench.web import create_web_app, validate_frontend_origins, validate_public_origin
from clipworkbench.instance import WorkspaceBusy


def main(argv=None):
    parser = argparse.ArgumentParser(description="클립작업실 HTTPS 프록시용 웹 서버")
    parser.add_argument("--origin", required=True, type=validate_public_origin)
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--secret-file", type=Path, required=True)
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    if os.name != "posix" or not sys.platform.startswith("linux"):
        parser.error("the web service requires Linux")
    # Explicit JSON only; absent means canonical-origin-only. Validate before
    # creating the data root, signing key, lock or listener. Never echo input.
    try:
        raw_origins = os.environ.get("CLIP_WORKBENCH_FRONTEND_ORIGINS_JSON", "[]")
        if len(raw_origins) > 8192:
            raise ValueError("frontend origin configuration too large")
        frontend_origins = validate_frontend_origins(json.loads(raw_origins))
    except (ValueError, RecursionError):
        parser.error("CLIP_WORKBENCH_FRONTEND_ORIGINS_JSON must be a JSON array of at most 8 unique canonical HTTPS origins")
    os.umask(0o077)
    app = sock = None
    try:
        app = create_web_app(args.data_dir, public_origin=args.origin, secret_file=args.secret_file,
                             frontend_origins=frontend_origins)
        temporary = str(app.root / "tmp")
        tempfile.tempdir = temporary
        for key in ("TMPDIR", "TMP", "TEMP"):
            os.environ[key] = temporary
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # Permit same-port service restarts after accepted keep-alive sockets
        # enter TIME_WAIT; this does not allow a second active listener.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", args.port))  # Never fall back to a different port.
        sock.listen(64)
        sock.setblocking(False)
        port = sock.getsockname()[1]
        import uvicorn
        config = uvicorn.Config(app, host="127.0.0.1", port=port, workers=1,
                                proxy_headers=True, forwarded_allow_ips="127.0.0.1",
                                access_log=False, log_level="warning", limit_concurrency=64,
                                timeout_keep_alive=5, h11_max_incomplete_event_size=16384)
        print(f"클립작업실 웹 서버: {args.origin} (loopback port {port})", flush=True)
        uvicorn.Server(config).run(sockets=[sock])
    except (WorkspaceBusy, ValueError, OSError) as exc:
        # Filesystem exception strings can contain sensitive deployment paths.
        print("웹 서버를 시작하지 못했습니다. 설정·권한·중복 실행을 확인해 주세요. (" + type(exc).__name__ + ")", file=sys.stderr, flush=True)
        return 1
    finally:
        if sock is not None:
            sock.close()
        if app is not None:
            app.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

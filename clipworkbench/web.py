"""Anonymous, signed-browser workspaces for a single trusted HTTPS proxy.

The cookie is a bearer credential, not a recoverable account. Never log it.
A single root lock, bounded app LRU and shared one-worker executor are deliberate:
multiple ASGI workers would make admission limits and job recovery unsafe.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

# Also used as an isolated (-I) render child. Admit only this application tree.
if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import FastAPI, HTTPException
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse
from starlette.staticfiles import StaticFiles
from clipworkbench import __version__
from clipworkbench.instance import WorkspaceLock
from clipworkbench.server import BodyTooLarge, JSON_LIMIT, UPLOAD_LIMIT, create_app
from clipworkbench.chat import IMAGE_BODY_LIMIT
from clipworkbench.chat_service import ChatService
from clipworkbench.tts_service import TTSService, WORK_RESERVE

COOKIE_NAME = "__Host-clip_workspace"
COOKIE_SECONDS = 180 * 24 * 60 * 60
SID = re.compile(r"[0-9a-f]{32}\Z")
SIGNED_COOKIE = re.compile(r"([0-9a-f]{32})\.([0-9]{1,12})\.([0-9a-f]{64})\Z")
INITIAL_PATHS = {"/", "/presets", "/explore", "/library", "/studio", "/voices", "/guides", "/projects", "/settings", "/api/session"}
MIB = 1024 * 1024


def validate_public_origin(value: str) -> str:
    """Canonical HTTPS DNS host only: no credentials, port, path or decoration."""
    if not isinstance(value, str) or len(value) > 260:
        raise ValueError("origin must be an HTTPS host only")
    parsed = urlsplit(value)
    host = parsed.netloc
    labels = host.split(".")
    if (value != "https://" + host or not host or len(host) > 253 or
            any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)):
        raise ValueError("origin must be a canonical HTTPS host without port or path")
    return value


def validate_frontend_origins(values: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    """Snapshot a bounded explicit allowlist; never normalize or echo input."""
    if not isinstance(values, (list, tuple)) or len(values) > 8:
        raise ValueError("frontend origins must be a list or tuple of at most 8 origins")
    try:
        origins = tuple(validate_public_origin(value) for value in values)
    except ValueError:
        raise ValueError("frontend origins must contain canonical HTTPS hosts") from None
    if len(set(origins)) != len(origins):
        raise ValueError("frontend origins must not contain duplicates")
    return origins


def _private_dir(path: Path) -> None:
    if path.is_symlink():
        raise ValueError("web storage must not be a symbolic link")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("web storage requires an owner-only directory")


def _signing_key(path: Path) -> bytes:
    """Fail closed on unsafe existing keys; never rotate a key implicitly."""
    flags = os.O_CLOEXEC | os.O_NOFOLLOW
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | flags, 0o600)
    except FileExistsError:
        pass
    except OSError:
        raise ValueError("unable to create restricted signing key") from None
    else:
        with os.fdopen(fd, "wb") as handle:
            handle.write(secrets.token_bytes(32))
            handle.flush()
            os.fsync(handle.fileno())
    try:
        fd = os.open(path, os.O_RDONLY | flags)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1:
                raise ValueError("signing key requires a private owner-only regular file")
            key = handle.read(33)
        if len(key) != 32:
            raise ValueError("invalid signing key length")
        return key
    except OSError:
        raise ValueError("unable to read restricted signing key") from None


def tree_bytes(root: Path) -> int:
    """Account temporary/failed outputs too; never follow a symlink."""
    total = 0
    if not root.exists():
        return 0
    for directory, folders, files in os.walk(root, followlinks=False):
        folders[:] = [name for name in folders if not (Path(directory) / name).is_symlink()]
        for name in files:
            try:
                info = (Path(directory) / name).lstat()
                if stat.S_ISREG(info.st_mode):
                    total += info.st_size
            except FileNotFoundError:  # render temporary files are renamed concurrently
                pass
    return total


@dataclass(frozen=True)
class WebLimits:
    # Anonymous workspaces persist across visits; keep a bounded metadata
    # allowance without changing storage, concurrency or provider spend limits.
    max_workspaces: int = 500
    max_active_apps: int = 16
    new_sessions_per_minute: int = 10
    requests_per_minute: int = 120
    searches_per_minute: int = 6
    renders_per_minute: int = 3
    max_requests: int = 32
    max_session_requests: int = 4
    max_uploads: int = 2
    max_searches: int = 2
    max_pending_jobs: int = 3
    max_session_pending_jobs: int = 2
    max_assets: int = 100
    max_projects: int = 100
    max_library: int = 500
    session_bytes: int = 1024 * MIB
    global_bytes: int = 10 * 1024 * MIB
    reserve_free_bytes: int = 2 * 1024 * MIB
    metadata_reserve_bytes: int = 2 * MIB
    job_reserve_bytes: int = 512 * MIB
    demo_reserve_bytes: int = 32 * MIB
    render_timeout: int = 5400
    request_timeout: int = 300

    def __post_init__(self):
        for name, value in vars(self).items():
            if not isinstance(value, int) or value < (0 if name == "reserve_free_bytes" else 1):
                raise ValueError("web limits must be positive integers")


@dataclass
class Entry:
    app: FastAPI
    references: int = 0


@dataclass
class SessionState:
    rates: dict = field(default_factory=dict)
    pending: int = 0
    reserved: int = 0
    writes: int = 0


class Reservation:
    def __init__(self, owner, sid: str, size: int, job=False):
        self.owner, self.sid, self.size, self.job = owner, sid, size, job
        self.released = False

    def release(self):
        with self.owner.mutex:
            if self.released:
                return
            self.released = True
            state = self.owner.sessions[self.sid]
            state.reserved -= self.size
            self.owner.reserved_bytes -= self.size
            if self.job:
                state.pending -= 1
                self.owner.pending_jobs -= 1


class WorkspaceResources:
    """Hooks used only by web create_app instances; no change to local rendering."""
    def __init__(self, owner, sid: str):
        self.owner, self.sid = owner, sid

    def reserve_job(self):
        from .asr import busy as asr_busy
        if asr_busy():
            raise HTTPException(429, "음성 인식이 진행 중입니다. 끝난 뒤 다시 시도해 주세요.")
        with self.owner.mutex:
            state = self.owner.sessions[self.sid]
            if (self.owner.pending_jobs >= self.owner.limits.max_pending_jobs or
                    state.pending >= self.owner.limits.max_session_pending_jobs):
                raise HTTPException(429, "서버의 제작 대기열이 가득 찼습니다. 잠시 후 다시 시도해 주세요.")
            ticket = self.owner.reserve(self.sid, self.owner.limits.job_reserve_bytes, job=True)
            self.owner.pending_jobs += 1
            state.pending += 1
            return ticket

    def render_project(self, source, folder, options, preset, progress):
        # Native FFmpeg cannot be safely cancelled as a Python thread. Isolate
        # each job in its own process group, with hard per-file/address-space
        # limits and a total-directory watchdog. No inherited provider secrets.
        return supervised_render(source, folder, options, preset, progress,
                                 budget=self.render_budget(), timeout=self.owner.limits.render_timeout,
                                 disk_root=self.owner.root,
                                 reserve_free=self.owner.limits.reserve_free_bytes)

    def render_budget(self) -> int:
        """Bytes one job folder may hold while rendering (unchanged rule; named so admission can read it)."""
        return self.owner.limits.job_reserve_bytes // 2 - MIB

    def usage_limits(self):
        limits = self.owner.limits
        return {"bytes": limits.session_bytes, "assets": limits.max_assets, "jobs": limits.max_projects}

    def check_archive_budget(self, folder):
        # Deflate may grow incompressible data. This conservative upper bound
        # admits the *whole* zip before creating it, including name/header costs.
        capcut = folder / "capcut"
        estimate = 1024
        for path in capcut.rglob("*"):
            if path.is_symlink():
                raise RuntimeError("Unsupported project link")
            if path.is_file():
                size = path.stat().st_size
                estimate += size + size // 100 + 2048 + 4 * len(str(path).encode("utf-8"))
        if tree_bytes(folder) + estimate > self.owner.limits.job_reserve_bytes:
            raise RuntimeError("Project output exceeds reserved storage")


class WebApp:
    def __init__(self, root: Path, *, public_origin: str, secret_file: Path, limits: WebLimits | None = None,
                 frontend_origins: list[str] | tuple[str, ...] = ()):
        self.public_origin = validate_public_origin(public_origin)
        self.frontend_origins = validate_frontend_origins(frontend_origins)
        # Trusted same-origin proxies forward the browser's TRUE Origin. This
        # changes only exact Origin admission, not Host, cookies or FetchMetadata.
        self.allowed_origins = frozenset((self.public_origin, *self.frontend_origins))
        self.host = urlsplit(self.public_origin).netloc
        self.limits = limits or WebLimits()
        # Versioned public UI assets contain no workspace data. Do not let font
        # downloads exhaust the private API's four-request browser allowance.
        self.public_assets = StaticFiles(directory=Path(__file__).resolve().parent / 'static')
        _private_dir(Path(root))
        self.root = Path(root).resolve()
        self.lock = WorkspaceLock(self.root)
        self.closed = False
        try:
            self._key = _signing_key(Path(secret_file))
            self.workspaces = self.root / "workspaces"
            _private_dir(self.workspaces)
            _private_dir(self.root / "tmp")
            self.workspace_ids = set()
            for path in self.workspaces.iterdir():
                if not SID.fullmatch(path.name) or path.is_symlink() or not path.is_dir():
                    raise ValueError("unexpected entry in web workspaces")
                _private_dir(path)
                self.workspace_ids.add(path.name)
            if len(self.workspace_ids) > self.limits.max_workspaces:
                raise ValueError("persisted workspace count exceeds configured cap")
            self.apps: OrderedDict[str, Entry] = OrderedDict()
            self.sessions: dict[str, SessionState] = {}
            self.initialized = set()
            self.creation_times = deque()
            self.mutex = threading.RLock()
            self.reserved_bytes = 0
            self.pending_jobs = 0
            self.requests = self.uploads = self.searches = 0
            self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="clip-web-render")
            self.chat_service = ChatService(self.root)
            self.tts_service = TTSService(self.root)
        except BaseException:
            self.lock.close()
            raise

    @property
    def workspace_count(self):
        return len(self.workspace_ids)

    def close(self):
        if not self.closed:
            self.closed = True
            if not self.tts_service.close():
                raise RuntimeError("TTS requests did not drain; root lock retained")
            if not self.chat_service.close():
                raise RuntimeError("AI requests did not drain; root lock retained")
            deadline = time.monotonic() + 65
            while self.requests:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Requests did not drain; root lock retained")
                time.sleep(0.01)
            # Drain accepted work, never interrupt a job because its browser left.
            self.executor.shutdown(wait=True, cancel_futures=False)
            self.apps.clear()
            self.lock.close()

    def mac(self, purpose: str, value: str) -> str:
        message = (purpose + "\0" + self.public_origin + "\0" + value).encode("ascii")
        return hmac.new(self._key, message, hashlib.sha256).hexdigest()

    def token(self, sid: str) -> str:
        return self.mac("csrf", sid)

    def cookie(self, sid: str) -> str:
        body = f"{sid}.{int(time.time())}"
        return body + "." + self.mac("workspace", body)

    def parse_cookie(self, headers: dict) -> str | None:
        values = []
        for entry in headers.get("cookie", "").split(";"):
            name, sep, value = entry.strip().partition("=")
            if name == COOKIE_NAME and sep:
                values.append(value)
        if not values:
            return None
        if len(values) != 1:
            raise HTTPException(401, "작업실 쿠키가 올바르지 않습니다. 쿠키를 지우고 새로 열어 주세요.")
        match = SIGNED_COOKIE.fullmatch(values[0])
        if not match:
            raise HTTPException(401, "작업실 쿠키가 올바르지 않습니다. 쿠키를 지우고 새로 열어 주세요.")
        sid, issued, signature = match.groups()
        now = time.time()
        if (not hmac.compare_digest(signature, self.mac("workspace", sid + "." + issued)) or
                int(issued) > now + 60 or now - int(issued) > COOKIE_SECONDS or sid not in self.workspace_ids):
            raise HTTPException(401, "작업실 쿠키가 만료되었거나 올바르지 않습니다. 쿠키를 지우고 새로 열어 주세요.")
        return sid

    def boundary(self, scope) -> dict:
        headers = {}
        for key, value in scope.get("headers", []):
            key, value = key.decode("latin1").lower(), value.decode("latin1")
            if key in headers and key in {"host", "origin", "cookie", "content-length", "x-clip-token", "sec-fetch-site"}:
                raise HTTPException(403, "중복된 보안 헤더는 허용하지 않습니다.")
            headers[key] = value
        if scope.get("scheme") != "https" or headers.get("host") != self.host:
            raise HTTPException(403, "지정된 HTTPS 주소에서만 사용할 수 있습니다.")
        if "origin" in headers and headers["origin"] not in self.allowed_origins:
            raise HTTPException(403, "다른 사이트의 요청은 허용하지 않습니다.")
        if headers.get("sec-fetch-site", "none") not in {"same-origin", "none"}:
            raise HTTPException(403, "다른 사이트의 요청은 허용하지 않습니다.")
        return headers

    def rate(self, queue, maximum):
        now = time.monotonic()
        while queue and queue[0] <= now - 60:
            queue.popleft()
        if len(queue) >= maximum:
            raise HTTPException(429, "요청이 많습니다. 1분 후 다시 시도해 주세요.")
        queue.append(now)

    def quota(self, sid: str | None, amount: int):
        local = tree_bytes(self.workspaces / sid) if sid else 0
        held = self.sessions[sid].reserved if sid in self.sessions else 0
        if local + held + amount > self.limits.session_bytes:
            raise HTTPException(507, "이 브라우저의 저장 용량이 부족합니다. 운영자에게 문의해 주세요.")
        if tree_bytes(self.root) + self.reserved_bytes + amount > self.limits.global_bytes:
            raise HTTPException(507, "서버 저장 용량이 부족합니다. 운영자에게 문의해 주세요.")
        if shutil.disk_usage(self.root).free < self.limits.reserve_free_bytes + self.reserved_bytes + amount:
            raise HTTPException(507, "서버의 여유 저장 공간이 부족합니다. 잠시 후 다시 시도해 주세요.")

    def reserve(self, sid, amount, job=False):
        with self.mutex:
            self.quota(sid, amount)
            self.reserved_bytes += amount
            self.sessions[sid].reserved += amount
            return Reservation(self, sid, amount, job)

    def room_for_app(self):
        if len(self.apps) < self.limits.max_active_apps:
            return
        for sid, entry in list(self.apps.items()):
            if entry.references == 0 and self.sessions[sid].pending == 0:
                # No child lifespan shutdown: all children use the same executor.
                del self.apps[sid]
                return
        raise HTTPException(503, "서버가 사용 중입니다. 현재 작업이 끝난 후 다시 시도해 주세요.")

    def acquire(self, sid):
        if sid not in self.apps:
            self.room_for_app()
            workspace = self.workspaces / sid
            _private_dir(workspace)
            app = create_app(workspace, public_origin=self.public_origin, session_token=self.token(sid),
                             external_executor=self.executor, deployment_mode="web", initialize_jobs=False,
                             resource_policy=WorkspaceResources(self, sid), frontend_origins=self.frontend_origins,
                             chat_service=self.chat_service, tts_service=self.tts_service)
            if sid not in self.initialized:
                app.state.store.interrupt_jobs()
                self.initialized.add(sid)
            self.apps[sid] = Entry(app)
        entry = self.apps[sid]
        if entry.references >= self.limits.max_session_requests:
            raise HTTPException(429, "이 브라우저에서 처리 중인 요청이 많습니다.")
        entry.references += 1
        self.apps.move_to_end(sid)
        return entry

    def record_limit(self, entry, path):
        caps = {"/api/media": ("assets", self.limits.max_assets),
                "/api/media/demo": ("assets", self.limits.max_assets),
                "/api/jobs": ("jobs", self.limits.max_projects),
                "/api/library": ("library", self.limits.max_library),
                "/api/library/import": ("library", self.limits.max_library)}
        if path in caps:
            table, maximum = caps[path]
            with entry.app.state.store.connect() as cx:
                count = cx.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
            if count >= maximum:
                raise HTTPException(429, "이 브라우저의 저장 개수 한도에 도달했습니다. 운영자에게 문의해 주세요.")

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await asyncio.to_thread(self.close)
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        elif scope["type"] != "http":
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return
        entry = ticket = None
        sid = new_cookie = None
        admitted = upload = search = writing = False
        started = oversized = abandoned = timed_out = False
        path, method = scope.get("path", ""), scope.get("method", "GET")
        public_asset = path.startswith('/assets/') and method in {'GET','HEAD'}

        async def secured_send(message):
            nonlocal started
            if oversized or abandoned or timed_out:
                return
            if message["type"] == "http.response.start":
                started = True
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                cache = b'public, max-age=31536000, immutable' if public_asset and message['status'] < 400 else b'no-store'
                headers.extend([(b"cache-control", cache), (b"vary", b"Cookie"),
                                (b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer")])
                if new_cookie:
                    response = JSONResponse({})
                    response.set_cookie(COOKIE_NAME, new_cookie, max_age=COOKIE_SECONDS,
                                        secure=True, httponly=True, samesite="strict", path="/")
                    headers.extend((k, v) for k, v in response.raw_headers if k == b"set-cookie")
                message["headers"] = headers
            await send(message)

        try:
            headers = self.boundary(scope)  # always before touching a namespace
            if self.closed:
                raise HTTPException(503, "서버를 다시 시작하고 있습니다.")
            if public_asset:
                await self.public_assets(scope, receive, secured_send)
                return
            if path == "/api/health" and method in {"GET", "HEAD"}:
                await JSONResponse({"ok": True, "name": "클립작업실", "version": __version__,
                                    "deployment_mode": "web"})(scope, receive, secured_send)
                return
            sid = self.parse_cookie(headers)
            if sid is None and not (method == "GET" and path in INITIAL_PATHS):
                raise HTTPException(401, "먼저 앱 화면을 열어 주세요.")
            if "x-clip-token" in headers and not re.fullmatch(r"[0-9a-f]{64}", headers["x-clip-token"]):
                raise HTTPException(401, "앱 화면을 새로고침한 뒤 다시 시도해 주세요.")
            if method not in {"GET", "HEAD"}:
                if headers.get("origin") not in self.allowed_origins:
                    raise HTTPException(403, "동일한 사이트의 요청만 허용합니다.")
                if not sid or not hmac.compare_digest(headers.get("x-clip-token", ""), self.token(sid)):
                    raise HTTPException(401, "앱 화면을 새로고침한 뒤 다시 시도해 주세요.")
            limit = UPLOAD_LIMIT + MIB if path == "/api/media" and method == "POST" else JSON_LIMIT
            if path == "/api/chat/attachments" and method == "POST":
                limit = IMAGE_BODY_LIMIT
            try:
                length = int(headers.get("content-length", "0"))
            except ValueError:
                length = limit + 1
            if length < 0 or length > limit:
                raise HTTPException(413, "요청 또는 파일 크기가 허용 범위를 넘었습니다.")
            with self.mutex:
                if self.requests >= self.limits.max_requests:
                    raise HTTPException(503, "서버 요청이 많습니다. 잠시 후 다시 시도해 주세요.")
                if sid is None:
                    if self.workspace_count >= self.limits.max_workspaces:
                        raise HTTPException(503, "새 작업실을 만들 수 없습니다. 운영자에게 문의해 주세요.")
                    self.room_for_app()
                    self.rate(self.creation_times, self.limits.new_sessions_per_minute)
                    self.quota(None, self.limits.metadata_reserve_bytes)
                    sid = secrets.token_hex(16)
                    (self.workspaces / sid).mkdir(mode=0o700, exist_ok=False)
                    self.workspace_ids.add(sid)
                    new_cookie = self.cookie(sid)
                state = self.sessions.setdefault(sid, SessionState())
                self.rate(state.rates.setdefault("request", deque()), self.limits.requests_per_minute)
                entry = self.acquire(sid)
                self.requests += 1
                admitted = True
                writing = method not in {"GET", "HEAD"}
                if writing:
                    # Chat persistence is transactional; concurrent exact replay
                    # must read a pending turn rather than fail the write gate.
                    if state.writes and not (path == '/api/tts/requests' or path.startswith('/api/chat/conversations/') and path.endswith('/messages')):
                        writing = False
                        raise HTTPException(429, "진행 중인 저장 요청을 마친 후 다시 시도해 주세요.")
                    state.writes += 1
                    self.record_limit(entry, path)
                    if path == "/api/explore" or path == "/api/library/import" or path.endswith("/refresh"):
                        self.rate(state.rates.setdefault("search", deque()), self.limits.searches_per_minute)
                        if self.searches >= self.limits.max_searches:
                            raise HTTPException(429, "검색 요청이 많습니다. 잠시 후 다시 시도해 주세요.")
                        self.searches += 1
                        search = True
                    if path in {"/api/jobs", "/api/asr"}:
                        self.rate(state.rates.setdefault("render", deque()), self.limits.renders_per_minute)
                    if path in {"/api/media", "/api/media/demo", "/api/chat/attachments"}:
                        if self.uploads >= self.limits.max_uploads:
                            raise HTTPException(429, "영상 업로드가 진행 중입니다. 잠시 후 다시 시도해 주세요.")
                        self.uploads += 1
                        upload = True
                    amount = self.limits.metadata_reserve_bytes
                    if path == "/api/tts/requests":
                        amount += WORK_RESERVE
                    if path in {"/api/media", "/api/chat/attachments"}:
                        # Multipart spool and final file may coexist. Chunked uploads
                        # reserve the entire cap before reading their first byte.
                        amount += 2 * (length if "content-length" in headers else limit)
                    elif path == "/api/media/demo":
                        amount += self.limits.demo_reserve_bytes
                    if method != "DELETE":
                        ticket = self.reserve(sid, amount)
            received = 0
            deadline = time.monotonic() + self.limits.request_timeout
            async def bounded_receive():
                nonlocal received, oversized, timed_out
                remaining = deadline - time.monotonic()
                try:
                    if remaining <= 0:
                        raise TimeoutError()
                    message = await asyncio.wait_for(receive(), timeout=remaining)
                except TimeoutError:
                    timed_out = True
                    raise
                if message["type"] == "http.request":
                    received += len(message.get("body", b""))
                    if received > limit or ("content-length" in headers and received > length):
                        oversized = True
                        raise BodyTooLarge()
                return message
            inner_scope = dict(scope)
            # The signed browser cookie itself authenticates namespace reads;
            # mutations still require the namespace-specific non-simple header.
            if method in {"GET", "HEAD"} and not headers.get("x-clip-token"):
                inner_scope["headers"] = list(scope["headers"]) + [(b"x-clip-token", self.token(sid).encode("ascii"))]
            # Cancelling a threadpool await does not stop its worker. Shield the
            # entire operation and retain ALL leases/references until it really
            # ends, even if the peer disconnects or the request deadline passes.
            # Native operations have their own finite subprocess timeouts.
            operation = asyncio.create_task(entry.app(inner_scope, bounded_receive, secured_send))
            async def drain():
                while not operation.done():
                    try:
                        await asyncio.shield(operation)
                    except asyncio.CancelledError:
                        continue
                    except Exception:
                        break
                if not operation.cancelled():
                    operation.exception()
            try:
                await asyncio.wait_for(asyncio.shield(operation), timeout=self.limits.request_timeout)
            except TimeoutError:
                abandoned = True
                await drain()
                abandoned = False
                timed_out = False
                if not started:
                    await JSONResponse({"detail": "요청 시간이 초과되었습니다. 작업 기록을 확인해 주세요."}, status_code=408)(scope, receive, secured_send)
            except asyncio.CancelledError:
                abandoned = True
                await drain()
                raise
            except BodyTooLarge:
                oversized = True
            if oversized and not started:
                await JSONResponse({"detail": "요청 또는 파일 크기가 허용 범위를 넘었습니다."}, status_code=413)(scope, receive, send)
            elif timed_out and not started:
                timed_out = False
                await JSONResponse({"detail": "요청 시간이 초과되었습니다."}, status_code=408)(scope, receive, secured_send)
        except StarletteHTTPException as exc:
            if not started:
                await JSONResponse({"detail": exc.detail}, status_code=exc.status_code,
                                   headers={"Retry-After": "60"} if exc.status_code in {429, 503} else None)(scope, receive, secured_send)
        except TimeoutError:
            if not started:
                await JSONResponse({"detail": "요청 시간이 초과되었습니다."}, status_code=408)(scope, receive, secured_send)
        finally:
            with self.mutex:
                if ticket:
                    ticket.release()
                if entry:
                    entry.references -= 1
                if admitted:
                    self.requests -= 1
                if writing:
                    self.sessions[sid].writes -= 1
                if upload:
                    self.uploads -= 1
                if search:
                    self.searches -= 1


def create_web_app(root: Path, *, public_origin: str, secret_file: Path, limits: WebLimits | None = None,
                   frontend_origins: list[str] | tuple[str, ...] = ()) -> WebApp:
    return WebApp(root, public_origin=public_origin, secret_file=secret_file, limits=limits,
                  frontend_origins=frontend_origins)


def supervised_render(source, folder, options, preset, progress, *, budget, timeout, disk_root, reserve_free):
    result_file = folder / ".web-result.json"
    progress_file = folder.parent / (folder.name + ".progress.json")
    environment = {key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL", "HOME", "SYSTEMROOT", "IMAGEIO_FFMPEG_EXE") if key in os.environ}
    environment.update(TMPDIR=str(disk_root / "tmp"), TMP=str(disk_root / "tmp"), TEMP=str(disk_root / "tmp"),
                       OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    payload = {"source": str(source), "folder": str(folder), "options": options, "preset": preset,
               "budget": budget, "timeout": timeout}
    process = subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), "--render-worker"],
                               stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               start_new_session=True, env=environment)
    try:
        process.stdin.write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        process.stdin.close()
        deadline = time.monotonic() + timeout
        last = None
        while process.poll() is None:
            if time.monotonic() > deadline or tree_bytes(folder) > budget or shutil.disk_usage(disk_root).free < reserve_free:
                raise RuntimeError("Render resource budget exceeded")
            try:
                update = json.loads(progress_file.read_text())
                if update != last:
                    progress(int(update["progress"]), "영상을 만드는 중입니다.")
                    last = update
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(0.1)
        if process.returncode != 0 or tree_bytes(folder) > budget or not result_file.is_file() or result_file.stat().st_size > JSON_LIMIT:
            raise RuntimeError("Render did not complete within its resource budget")
        result = json.loads(result_file.read_text())
        if not result.get("ok"):
            raise RuntimeError("Render failed")
        return result["result"]
    finally:
        # Also reap a still-running FFmpeg descendant after the Python child exits.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
        if process.stdin and not process.stdin.closed:
            process.stdin.close()
        # No user outputs are deleted on resource failure. They count against quota.


def _render_worker():
    import resource
    payload = json.loads(sys.stdin.buffer.read(JSON_LIMIT + 1))
    budget = int(payload["budget"])
    resource.setrlimit(resource.RLIMIT_FSIZE, (budget, budget))
    resource.setrlimit(resource.RLIMIT_AS, (2 * 1024 * MIB, 2 * 1024 * MIB))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CPU, (int(payload["timeout"]), int(payload["timeout"]) + 1))
    os.umask(0o077)
    folder = Path(payload["folder"])
    def progress(value, message):
        if tree_bytes(folder) > budget:
            raise RuntimeError("Render storage budget exceeded")
        (folder.parent / (folder.name + ".progress.json")).write_text(json.dumps({"progress": value}))
    try:
        from clipworkbench.media import render_project
        result = render_project(Path(payload["source"]), folder, payload["options"], payload["preset"], progress=progress)
        response = {"ok": True, "result": result}
    except Exception:
        response = {"ok": False}
    (folder / ".web-result.json").write_text(json.dumps(response, ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1:] != ["--render-worker"]:
        raise SystemExit("Use web_launcher.py to start the web service")
    _render_worker()

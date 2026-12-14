"""One process-wide, fail-closed provider gate with durable conservative quotas.

The caller persists accepted turns before invoking this synchronous service. Run
attempt/close off the event loop and retain the caller's lease through completion.
No retries, refunds, provider tools, user-selectable endpoints or secret logging.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import socket
import sqlite3
import stat
import threading
import time
from urllib import error, request

from fastapi import HTTPException

MODEL = "gpt-6-luna"
ENDPOINT = "https://api.openai.com/v1/responses"
MAX_RESPONSE_BYTES = 128 * 1024
MAX_PROMPT_BYTES = 128 * 1024
CONFIG_BYTES = 16 * 1024
DEFAULT_LIMITS = {
    "global_requests_per_day": 100,
    "session_requests_per_day": 20,
    "ip_requests_per_day": 30,
    "global_input_units_per_day": 500000,
    "global_output_tokens_per_day": 100000,
    "max_output_tokens": 1200,
}
PRIVACY_NOTICE = (
    "메시지, 현재 제목·대본·스타일과 선택한 참고 이미지는 OpenAI로 전송됩니다. "
    "원본 영상은 서버에 저장·렌더링되며 AI로 전송되지 않습니다. "
    "음성 인식이나 전체 영상 분석은 제공하지 않습니다."
)


def _day() -> str:
    return datetime.now(timezone(timedelta(hours=9))).date().isoformat()


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


def _json(data):
    def reject(_):
        raise ValueError("nonfinite JSON")
    return json.loads(data, object_pairs_hook=_pairs, parse_constant=reject)


def _validate_config(value):
    if not isinstance(value, dict) or set(value) != {"api_key", "model", *DEFAULT_LIMITS}:
        return None
    key = value["api_key"]
    if (value["model"] != MODEL or not isinstance(key, str) or not 1 <= len(key) <= 4096
            or any(ord(char) < 33 or ord(char) > 126 for char in key)):
        return None
    for name, ceiling in DEFAULT_LIMITS.items():
        number = value[name]
        if type(number) is not int or not 1 <= number <= ceiling:
            return None
    return dict(value)


def _load_config(path):
    # Unix owner/mode validation is not a Windows ACL validator. Preserve the
    # native editor there while leaving provider configuration fail-closed.
    if os.name == "nt":
        return None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                    or info.st_size > CONFIG_BYTES):
                return None
            raw = handle.read(CONFIG_BYTES + 1)
        if len(raw) > CONFIG_BYTES:
            return None
        return _validate_config(_json(raw))
    except (OSError, ValueError, TypeError, RecursionError):
        return None


def input_units(payload: dict, image_count: int) -> int:
    """UTF-8 serialized prompt/schema overhead + margin + image worst-case units.

    Only genuine input_image.image_url data URLs are excluded from text. Text
    which merely resembles a data URL is still fully counted. The routes own
    image decoding; this boundary prevents remote URLs and mismatched counts.
    """
    if type(image_count) is not int or not 0 <= image_count <= 2:
        raise HTTPException(400, "Invalid AI image count")
    images = 0

    def scrub(value):
        nonlocal images
        if isinstance(value, dict):
            result = {}
            if value.get("type") == "input_image":
                images += 1
                url = value.get("image_url")
                if (not isinstance(url, str) or not url.startswith("data:image/jpeg;base64,")
                        or value.get("detail") != "low"):
                    raise HTTPException(400, "Invalid AI image input")
                result = {key: scrub(item) for key, item in value.items() if key != "image_url"}
                result["image_url"] = "[owned image]"
                return result
            return {key: scrub(item) for key, item in value.items()}
        if isinstance(value, list):
            return [scrub(item) for item in value]
        return value

    try:
        text_bytes = len(json.dumps(scrub(payload), ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise HTTPException(400, "Invalid AI input") from None
    if images != image_count:
        raise HTTPException(400, "Invalid AI image count")
    if text_bytes > MAX_PROMPT_BYTES:
        raise HTTPException(413, "AI context is too large")
    return text_bytes + 1024 + 32768 * image_count


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise error.HTTPError(req.full_url, code, "Redirect refused", headers, fp)


class ChatService:
    def __init__(self, root: Path, *, config=None, provider=None):
        self.root = Path(root)
        self.config = _load_config(self.root / "ai-config.json") if config is None else _validate_config(config)
        self._provider = provider if provider is not None else self._http_provider
        self._condition = threading.Condition()
        self._active = set()
        self._closed = False
        self._killed = False
        self._storage_ok = False
        self._path = self.root / "ai-budget.sqlite3"
        if os.name == "nt":
            return
        try:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            if self.root.is_symlink():
                raise OSError("unsafe storage")
            fd = os.open(self._path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            with os.fdopen(fd, "rb") as handle:
                info = os.fstat(handle.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
                    raise OSError("unsafe storage")
            with self._db() as conn:
                conn.execute("CREATE TABLE IF NOT EXISTS quota (day TEXT NOT NULL, scope TEXT NOT NULL, identity TEXT NOT NULL, requests INTEGER NOT NULL DEFAULT 0, input_units INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(day,scope,identity))")
                conn.execute("CREATE TABLE IF NOT EXISTS service_state (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
                self._killed = conn.execute("SELECT 1 FROM service_state WHERE name='killed'").fetchone() is not None
            self._storage_ok = True
        except (OSError, sqlite3.Error):
            self._storage_ok = False

    @contextmanager
    def _db(self):
        conn = sqlite3.connect(self._path, timeout=0.25)
        try:
            # FULL sync commits the reservation before any provider side effect.
            conn.execute("PRAGMA synchronous=FULL")
            with conn:
                yield conn
        finally:
            conn.close()

    def _enabled(self):
        return bool(self.config and self._storage_ok and not self._killed and not self._closed)

    def status(self, workspace_id):
        with self._condition:
            settings = self.config or DEFAULT_LIMITS
            global_used = session_used = 0
            if self._storage_ok:
                try:
                    with self._db() as conn:
                        for scope, identity, count in conn.execute(
                                "SELECT scope,identity,requests FROM quota WHERE day=? AND ((scope='global' AND identity='') OR (scope='workspace' AND identity=?))", (_day(), workspace_id)):
                            if scope == "global":
                                global_used = count
                            else:
                                session_used = count
                        self._killed = self._killed or conn.execute("SELECT 1 FROM service_state WHERE name='killed'").fetchone() is not None
                except sqlite3.Error:
                    self._storage_ok = False
            return {
                "enabled": self._enabled(), "provider": "OpenAI", "model": MODEL,
                "limits": {**{name: settings[name] for name in ("global_requests_per_day", "session_requests_per_day", "ip_requests_per_day")}, "max_message_chars": 3000, "max_attachments": 2},
                "remaining": {"global_requests": max(0, settings["global_requests_per_day"] - global_used), "session_requests": max(0, settings["session_requests_per_day"] - session_used)},
                "privacy_notice": PRIVACY_NOTICE,
            }

    def _reserve(self, workspace_id, actor_hash, units):
        settings = self.config
        if settings is None:
            raise HTTPException(503, "AI is unavailable")
        day = _day()
        with self._db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM service_state WHERE name='killed'").fetchone():
                self._killed = True
                raise HTTPException(503, "AI is unavailable")
            conn.execute("DELETE FROM quota WHERE day < ?", (day,))
            scopes = (("global", "", settings["global_requests_per_day"]),
                      ("workspace", workspace_id, settings["session_requests_per_day"]),
                      ("actor", actor_hash, settings["ip_requests_per_day"]))
            for scope, identity, cap in scopes:
                row = conn.execute("SELECT requests,input_units,output_tokens FROM quota WHERE day=? AND scope=? AND identity=?", (day, scope, identity)).fetchone() or (0, 0, 0)
                if (row[0] >= cap or scope == "global" and (
                        row[1] + units > settings["global_input_units_per_day"]
                        or row[2] + settings["max_output_tokens"] > settings["global_output_tokens_per_day"])):
                    raise HTTPException(429, "Daily AI usage limit reached")
            for scope, identity, _ in scopes:
                conn.execute("INSERT INTO quota(day,scope,identity,requests,input_units,output_tokens) VALUES(?,?,?,1,?,?) ON CONFLICT(day,scope,identity) DO UPDATE SET requests=requests+1,input_units=input_units+excluded.input_units,output_tokens=output_tokens+excluded.output_tokens", (day, scope, identity, units if scope == "global" else 0, settings["max_output_tokens"] if scope == "global" else 0))

    def _kill(self):
        with self._condition:
            self._killed = True
            try:
                with self._db() as conn:
                    conn.execute("INSERT OR REPLACE INTO service_state(name,value) VALUES('killed','usage-validation')")
            except sqlite3.Error:
                self._storage_ok = False

    def attempt(self, workspace_id, actor_hash, payload: dict, image_count: int):
        if (not isinstance(workspace_id, str) or not 1 <= len(workspace_id) <= 128
                or not isinstance(actor_hash, str) or not 1 <= len(actor_hash) <= 128
                or not isinstance(payload, dict)):
            raise HTTPException(400, "Invalid AI request")
        with self._condition:
            if not self._enabled():
                raise HTTPException(503, "AI is unavailable")
            if len(self._active) >= 2 or workspace_id in self._active:
                raise HTTPException(429, "AI is busy; try again later")
            self._active.add(workspace_id)
        try:
            settings = self.config
            if settings is None:
                raise HTTPException(503, "AI is unavailable")
            if "tools" in payload or "tool_choice" in payload:
                raise HTTPException(400, "AI tools are unavailable")
            if set(payload) - {"input", "instructions", "text", "model", "store", "max_output_tokens"}:
                raise HTTPException(400, "Invalid AI request")
            try:
                outbound = copy.deepcopy(payload)
            except (TypeError, ValueError, RecursionError):
                raise HTTPException(400, "Invalid AI request") from None
            outbound.update(model=MODEL, store=False, max_output_tokens=settings["max_output_tokens"])
            units = input_units(outbound, image_count)
            with self._condition:
                if not self._enabled():
                    raise HTTPException(503, "AI is unavailable")
                try:
                    self._reserve(workspace_id, actor_hash, units)
                except sqlite3.Error:
                    self._storage_ok = False
                    raise HTTPException(503, "AI is unavailable") from None
            try:
                result = self._provider(outbound)
            except (TimeoutError, socket.timeout):
                raise HTTPException(504, "AI provider timed out") from None
            except Exception:
                raise HTTPException(502, "AI provider request failed") from None
            if not isinstance(result, dict):
                raise HTTPException(502, "Invalid AI provider response")
            usage = result.get("usage")
            if (not isinstance(usage, dict)
                    or type(usage.get("input_tokens")) is not int
                    or type(usage.get("output_tokens")) is not int
                    or not 0 <= usage["input_tokens"] <= units
                    or not 0 <= usage["output_tokens"] <= settings["max_output_tokens"]):
                self._kill()
                raise HTTPException(502, "AI usage could not be verified")
            try:
                if len(json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")) > MAX_RESPONSE_BYTES:
                    raise ValueError("response too large")
            except (ValueError, TypeError, RecursionError, UnicodeError):
                raise HTTPException(502, "Invalid AI provider response") from None
            return result
        finally:
            with self._condition:
                self._active.discard(workspace_id)
                self._condition.notify_all()

    def _http_provider(self, payload):
        settings = self.config
        if settings is None:
            raise ValueError("provider disabled")
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        req = request.Request(ENDPOINT, data=body, method="POST", headers={
            "Authorization": "Bearer " + settings["api_key"],
            "Content-Type": "application/json", "Accept": "application/json",
            "Accept-Encoding": "identity",
        })
        opener = request.build_opener(request.ProxyHandler({}), _NoRedirect())
        deadline = time.monotonic() + 60
        try:
            response = opener.open(req, timeout=60)
        except error.HTTPError as exc:
            exc.close()
            raise ValueError("provider HTTP failure") from None
        with response:
            if response.status != 200:
                raise ValueError("unexpected provider status")
            raw = bytearray()
            while len(raw) <= MAX_RESPONSE_BYTES:
                if response.isclosed():
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError()
                # read1 issues at most one underlying read, bounding trickle reads
                # against the total deadline rather than restarting 60s per chunk.
                response.fp.raw._sock.settimeout(remaining)
                chunk = response.read1(min(8192, MAX_RESPONSE_BYTES + 1 - len(raw)))
                if not chunk:
                    break
                raw.extend(chunk)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ValueError("provider response too large")
        result = _json(raw)
        if not isinstance(result, dict):
            raise ValueError("invalid provider response")
        return result

    def close(self, timeout=65) -> bool:
        """Stop admission permanently; wait for actual calls, never refund them.

        False means a provider is still running: the owner must retain its root
        process lock rather than pretending the drain has completed.
        """
        if not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout < 0:
            raise ValueError("invalid drain timeout")
        deadline = time.monotonic() + timeout
        with self._condition:
            self._closed = True
            while self._active:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._condition.wait(remaining)
            return True

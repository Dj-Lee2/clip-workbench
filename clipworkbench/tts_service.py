"""Private Google whole-script synthesis; durable, conservative, no-retry gate.

Records are immutable identities, including failures and interrupted calls. No
expiry/eviction silently makes an old ID eligible for another provider call.
The web root owner must retain its process lock until close() drains real work.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import wave

from fastapi import HTTPException

from .chat_service import _day, _json
from .tts_catalog import VOICES, CATALOG_UPDATED, CATALOG_SCOPE, GEMINI_UPDATED, CLOUD_UPDATED
from . import google_cloud_tts

MODEL = "gemini-3.8-flash-tts"
ENDPOINT = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
TEMPOS = (0.9, 1.0, 1.1, 1.2)
MAX_SCRIPT_CHARS = 600
MAX_SECONDS = 180
MAX_OUTPUT_TOKENS = 4096
MAX_WAV_BYTES = 24000 * 2 * MAX_SECONDS + 65536
MAX_RESPONSE_BYTES = 12 * 1024 * 1024
PROVIDER_TIMEOUT_SECONDS = 60
MAX_RECORDS = 10000
MAX_DISK_BYTES = 512 * 1024 * 1024
# At most two calls; native tempo input/output can coexist.
WORK_RESERVE = 3 * MAX_WAV_BYTES
DEFAULT_LIMITS = {
    "global_requests_per_day": 30,
    "session_requests_per_day": 5,
    "ip_requests_per_day": 10,
    "global_script_chars_per_day": 12000,
    "global_output_tokens_per_day": 122880,
}
NOTICE = "대본은 선택한 Google 음성 제공자(Gemini 또는 Cloud TTS)로 전송됩니다. 자막 시간은 실제 음성 길이에 따른 추정값이며 음성 정렬·인식 결과가 아닙니다. 두 제공자는 같은 일일 한도를 공유합니다. Cloud도 요청당 출력 토큰 상당량 4096을 보수적으로 예약하며 실제 Cloud 토큰 사용량이 아닙니다."
FAILURE = "음성을 만들지 못했습니다. 상태를 확인한 뒤 새 요청으로 다시 시도해 주세요."
INTERRUPTED = "서버 재시작으로 음성 결과를 확인하지 못했습니다. 같은 요청은 재전송하지 않습니다. 새 요청으로 시도해 주세요."
HEX = re.compile(r"^[0-9a-f]{32}$")


class UnverifiedUsage(ValueError):
    pass


def _audio_storage_bytes(directory):
    total = 0
    for root, folders, files in os.walk(directory, followlinks=False):
        for name in [*folders, *files]:
            try:
                info = (Path(root) / name).lstat()
            except FileNotFoundError:  # tempo workers remove their own temp files
                continue
            if stat.S_ISLNK(info.st_mode):
                raise OSError("unsafe audio storage")
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
    return total


def _validate_config(value):
    if not isinstance(value, dict) or set(value) != {"api_key", "model", *DEFAULT_LIMITS}:
        return None
    key = value["api_key"]
    if (value["model"] != MODEL or not isinstance(key, str) or not 1 <= len(key) <= 4096
            or any(ord(c) < 33 or ord(c) > 126 for c in key)):
        return None
    if any(type(value[k]) is not int or not 1 <= value[k] <= cap for k, cap in DEFAULT_LIMITS.items()):
        return None
    return dict(value)


def _private_read(path, maximum):
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                or info.st_size > maximum):
            raise ValueError("unsafe private file")
        result = handle.read(maximum + 1)
    if len(result) > maximum:
        raise ValueError("private file too large")
    return result


def _load_config(path):
    if os.name == "nt":
        return None
    try:
        return _validate_config(_json(_private_read(path, 16384)))
    except (OSError, ValueError, TypeError, RecursionError):
        return None


def _load_cloud_config(path):
    if os.name == "nt":
        return None
    try:
        return google_cloud_tts.validate_config(_json(_private_read(path, 16384)))
    except (OSError, ValueError, TypeError, RecursionError):
        return None


def decode_cloud_response(result):
    if (not isinstance(result, dict) or set(result) != {"audioContent"}
            or not isinstance(result["audioContent"], str)
            or len(result["audioContent"]) > 4 * ((MAX_WAV_BYTES + 2) // 3)):
        raise ValueError("invalid Cloud audio response")
    # LINEAR16 is a WAV container. Ancillary chunks are accepted and removed
    # by the same canonical decoder before digest/storage; never wrap twice.
    return validate_wav(base64.b64decode(result["audioContent"], validate=True))


def canonical_script(value):
    # Do not collapse whitespace: preview identity must include every script edit.
    if (not isinstance(value, str) or not value.strip() or len(value) > MAX_SCRIPT_CHARS
            or any(ord(c) < 32 and c not in "\n\r\t" for c in value)):
        raise ValueError("invalid script")
    value.encode("utf-8")
    return value


def _wav(pcm):
    out = io.BytesIO()
    with wave.open(out, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(24000)
        target.writeframes(pcm)
    return out.getvalue()


def validate_wav(data):
    """Decode bounded mono PCM16/24k WAV and return canonical bytes + seconds."""
    if (not isinstance(data, bytes) or not 44 <= len(data) <= MAX_WAV_BYTES
            or data[:4] != b"RIFF" or data[8:12] != b"WAVE"
            or struct.unpack("<I", data[4:8])[0] + 8 != len(data)):
        raise ValueError("invalid WAV container")
    # Validate every chunk boundary, including truncated ancillary chunks.
    offset = 12
    kinds = []
    while offset < len(data):
        if offset + 8 > len(data):
            raise ValueError("invalid WAV chunks")
        kind, size = struct.unpack("<4sI", data[offset:offset + 8])
        kinds.append(kind)
        offset += 8 + size + size % 2
        if offset > len(data):
            raise ValueError("truncated WAV")
    if kinds.count(b"fmt ") != 1 or kinds.count(b"data") != 1:
        raise ValueError("ambiguous WAV")
    try:
        with wave.open(io.BytesIO(data), "rb") as source:
            frames = source.getnframes()
            if (source.getnchannels() != 1 or source.getsampwidth() != 2
                    or source.getframerate() != 24000 or source.getcomptype() != "NONE"
                    or not 0 < frames <= 24000 * MAX_SECONDS):
                raise ValueError("unsupported WAV")
            pcm = source.readframes(frames + 1)
            if len(pcm) != frames * 2:
                raise ValueError("truncated PCM")
    except (wave.Error, EOFError, struct.error):
        raise ValueError("invalid WAV") from None
    return _wav(pcm), frames / 24000


def decode_response(result):
    """Only one complete AUDIO candidate; never URLs, text, tools, partials."""
    if not isinstance(result, dict):
        raise ValueError("invalid response")
    if len(json.dumps(result, allow_nan=False).encode("utf-8")) > MAX_RESPONSE_BYTES:
        raise ValueError("response too large")
    feedback = result.get("promptFeedback", {})
    if not isinstance(feedback, dict) or feedback.get("blockReason"):
        raise ValueError("blocked response")
    candidates = result.get("candidates")
    if not isinstance(candidates, list) or len(candidates) != 1:
        raise ValueError("ambiguous response")
    candidate = candidates[0]
    if not isinstance(candidate, dict) or candidate.get("finishReason") != "STOP":
        raise ValueError("incomplete response")
    content = candidate.get("content")
    if not isinstance(content, dict) or content.get("role") != "model":
        raise ValueError("invalid content")
    parts = content.get("parts")
    if (not isinstance(parts, list) or len(parts) != 1 or not isinstance(parts[0], dict)
            or set(parts[0]) != {"inlineData"}):
        raise ValueError("invalid audio parts")
    inline = parts[0]["inlineData"]
    if not isinstance(inline, dict) or set(inline) != {"mimeType", "data"}:
        raise ValueError("invalid inline audio")
    if not isinstance(inline["data"], str) or len(inline["data"]) > 4 * ((MAX_WAV_BYTES + 2) // 3):
        raise ValueError("audio too large")
    audio = base64.b64decode(inline["data"], validate=True)
    mime = inline["mimeType"]
    if mime == "audio/wav":
        decoded = validate_wav(audio)
    # Gemini's explicitly described legacy L16 is little-endian PCM16.
    # Reject RIFF even when it fits the raw shape: never wrap a WAV twice.
    elif mime in {"audio/L16;codec=pcm;rate=24000", "audio/L16;codec=pcm;rate=24000;channels=1"}:
        if not audio or len(audio) % 2 or len(audio) > 24000 * 2 * MAX_SECONDS or audio[:4] == b"RIFF":
            raise ValueError("invalid L16")
        decoded = validate_wav(_wav(audio))
    else:
        raise ValueError("unsupported audio MIME")
    # Ordinary malformed audio is a per-request failure. Only a complete valid
    # audio response with unaccountable usage trips the durable spending gate.
    usage = result.get("usageMetadata")
    if (not isinstance(usage, dict)
            or any(type(usage.get(k)) is not int for k in ("promptTokenCount", "candidatesTokenCount", "totalTokenCount"))
            or not 0 <= usage["promptTokenCount"] <= 8192
            or not 1 <= usage["candidatesTokenCount"] <= MAX_OUTPUT_TOKENS
            or type(usage.get("thoughtsTokenCount", 0)) is not int
            or not 0 <= usage.get("thoughtsTokenCount", 0) <= MAX_OUTPUT_TOKENS - usage["candidatesTokenCount"]
            or usage["totalTokenCount"] != usage["promptTokenCount"] + usage["candidatesTokenCount"] + usage.get("thoughtsTokenCount", 0)):
        raise UnverifiedUsage("unverified provider usage")
    return decoded


class TTSService:
    def __init__(self, root: Path, *, config=None, provider=None, cloud_config=None, cloud_provider=None):
        self.root = Path(root)
        self.config = _load_config(self.root / "tts-config.json") if config is None else _validate_config(config)
        self.cloud_config = (_load_cloud_config(self.root / "google-cloud-tts.json") if cloud_config is None
                             else google_cloud_tts.validate_config(cloud_config))
        # Cloud never gets a second budget. A valid old config retains its lower
        # limits. Missing Gemini config permits Cloud-only defaults; malformed or
        # unsafe existing config must not silently widen operator limits.
        self._default_budget = (dict(DEFAULT_LIMITS) if config is None and not os.path.lexists(self.root / "tts-config.json") else None)
        self._provider = provider or self._http_provider
        self._cloud_provider = cloud_provider or self._http_cloud_provider
        self._path = self.root / "tts-budget.sqlite3"
        self.audio_dir = self.root / "tts-audio"
        self._condition = threading.Condition(threading.RLock())
        self._active = set()
        self._closed = False
        self._storage_ok = False
        self._killed = False
        self.actor_key = b"disabled"
        if os.name == "nt":
            return
        try:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            if self.root.is_symlink():
                raise ValueError("unsafe root")
            self.audio_dir.mkdir(mode=0o700, exist_ok=True)
            info = self.audio_dir.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise ValueError("unsafe audio directory")
            fd = os.open(self._path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            with os.fdopen(fd, "rb") as handle:
                info = os.fstat(handle.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
                    raise ValueError("unsafe database")
            with self._db() as conn:
                conn.execute("CREATE TABLE IF NOT EXISTS quota (day TEXT NOT NULL, scope TEXT NOT NULL, identity TEXT NOT NULL, requests INTEGER NOT NULL, chars INTEGER NOT NULL, tokens INTEGER NOT NULL, PRIMARY KEY(day,scope,identity))")
                conn.execute("CREATE TABLE IF NOT EXISTS requests (workspace TEXT NOT NULL, request_id TEXT NOT NULL, script TEXT NOT NULL, voice_id TEXT NOT NULL, tempo REAL NOT NULL, status TEXT NOT NULL, audio_id TEXT UNIQUE, duration REAL, error TEXT, digest TEXT, PRIMARY KEY(workspace,request_id))")
                conn.execute("CREATE TABLE IF NOT EXISTS service_state (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
                conn.execute("INSERT OR IGNORE INTO service_state VALUES('actor_key',?)", (os.urandom(32).hex(),))
                self.actor_key = bytes.fromhex(conn.execute("SELECT value FROM service_state WHERE name='actor_key'").fetchone()[0])
                if len(self.actor_key) != 32:
                    raise ValueError("invalid network identity key")
                self._killed = conn.execute("SELECT 1 FROM service_state WHERE name='killed'").fetchone() is not None
                conn.execute("UPDATE requests SET status='failed',error=? WHERE status='pending'", (INTERRUPTED,))
            self._storage_ok = True
        except (OSError, ValueError, sqlite3.Error):
            self._storage_ok = False

    @contextmanager
    def _db(self):
        conn = sqlite3.connect(self._path, timeout=0.25)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA synchronous=FULL")
            with conn:
                yield conn
        finally:
            conn.close()

    def status(self):
        gemini = self._available("gemini")
        cloud = self._available("google_cloud")
        enabled = gemini or cloud
        providers = [{"id": "gemini", "name": "Google Gemini", "available": gemini,
                      "notice": "대본을 Gemini로 전송합니다." if gemini else "Gemini 음성 연결을 사용할 수 없습니다."},
                     {"id": "google_cloud", "name": "Google Cloud TTS", "available": cloud,
                      "notice": "대본을 Cloud TTS로 전송합니다. 같은 일일 한도를 공유합니다." if cloud else "Cloud TTS 연결 또는 카탈로그를 사용할 수 없습니다."}]
        return {"available": enabled,
                "default_voice_id": "Despina", "voices": [{**v, "available": gemini if v["provider"] == "gemini" else cloud} for v in VOICES.values()],
                "providers": providers, "catalog_updated_at": CATALOG_UPDATED,
                "catalog_scope": CATALOG_SCOPE + (" 일부 카탈로그를 불러오지 못했습니다." if not GEMINI_UPDATED or not CLOUD_UPDATED else ""),
                "tempos": list(TEMPOS), "limits": {"max_script_chars": MAX_SCRIPT_CHARS, "max_seconds": MAX_SECONDS},
                "notice": NOTICE if enabled else "Google 음성 연결을 사용할 수 없습니다. 음성 없이 제작할 수 있습니다. " + NOTICE}

    def _available(self, provider):
        healthy = bool(self._storage_ok and not self._closed and not self._killed and (self.config or self._default_budget))
        return healthy and bool(self.config if provider == "gemini" else self.cloud_config and CLOUD_UPDATED)

    @staticmethod
    def _record(row):
        return {"request_id": row["request_id"], "status": row["status"], "audio_id": row["audio_id"],
                "audio_url": "/api/tts/audio/" + row["audio_id"] if row["audio_id"] else None,
                "script": row["script"], "voice_id": row["voice_id"], "tempo": row["tempo"],
                "duration_seconds": row["duration"], "error": row["error"]}

    def get(self, workspace, rid):
        if not isinstance(rid, str) or not HEX.fullmatch(rid):
            raise HTTPException(404, "음성 요청을 찾을 수 없습니다.")
        try:
            with self._db() as conn:
                row = conn.execute("SELECT * FROM requests WHERE workspace=? AND request_id=?", (workspace, rid)).fetchone()
            if not row:
                raise HTTPException(404, "음성 요청을 찾을 수 없습니다.")
            return self._record(row)
        except sqlite3.Error:
            raise HTTPException(503, "음성 저장소를 사용할 수 없습니다.") from None

    def _reserve(self, conn, workspace, actor, chars):
        day = _day()
        settings = self.config or self._default_budget
        if settings is None:
            raise HTTPException(503, "Gemini 음성 연결을 사용할 수 없습니다.")
        scopes = (("global", "", settings["global_requests_per_day"]),
                  ("workspace", workspace, settings["session_requests_per_day"]),
                  ("actor", actor, settings["ip_requests_per_day"]))
        conn.execute("DELETE FROM quota WHERE day < ?", (day,))
        for scope, identity, cap in scopes:
            row = conn.execute("SELECT requests,chars,tokens FROM quota WHERE day=? AND scope=? AND identity=?", (day, scope, identity)).fetchone() or (0, 0, 0)
            if row[0] >= cap or scope == "global" and (row[1] + chars > settings["global_script_chars_per_day"] or row[2] + MAX_OUTPUT_TOKENS > settings["global_output_tokens_per_day"]):
                raise HTTPException(429, "오늘의 음성 생성 한도에 도달했습니다.")
        for scope, identity, _ in scopes:
            conn.execute("INSERT INTO quota VALUES(?,?,?,1,?,?) ON CONFLICT(day,scope,identity) DO UPDATE SET requests=requests+1,chars=chars+excluded.chars,tokens=tokens+excluded.tokens", (day, scope, identity, chars if scope == "global" else 0, MAX_OUTPUT_TOKENS if scope == "global" else 0))

    def attempt(self, workspace, actor, body):
        # Route validation is not the sole provider boundary.
        from .tts import TTSRequest
        body = TTSRequest.model_validate(body).model_dump()
        rid, script, voice, tempo = (body[k] for k in ("request_id", "script", "voice_id", "tempo"))
        selected = VOICES[voice]  # validated before any reservation or network
        if not isinstance(workspace, str) or not 1 <= len(workspace) <= 128 or not isinstance(actor, str) or not 1 <= len(actor) <= 128:
            raise HTTPException(400, "잘못된 음성 요청입니다.")
        key = (workspace, rid)
        with self._condition:
            try:
                with self._db() as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    row = conn.execute("SELECT * FROM requests WHERE workspace=? AND request_id=?", key).fetchone()
                    if row:
                        if (row["script"], row["voice_id"], row["tempo"]) != (script, voice, tempo):
                            raise HTTPException(409, "같은 요청 ID의 대본·음성·속도를 변경할 수 없습니다.")
                        return self._record(row)
                    if not self._available(selected["provider"]):
                        raise HTTPException(503, "선택한 Google 음성 연결을 사용할 수 없습니다.")
                    if len(self._active) >= 2 or conn.execute("SELECT count(*) FROM requests WHERE status='pending'").fetchone()[0] >= 2:
                        raise HTTPException(429, "음성을 만드는 중입니다. 잠시 후 다시 시도해 주세요.")
                    if conn.execute("SELECT count(*) FROM requests").fetchone()[0] >= MAX_RECORDS:
                        raise HTTPException(507, "음성 저장 개수 한도에 도달했습니다. 운영자에게 문의해 주세요.")
                    used = _audio_storage_bytes(self.audio_dir)
                    if used + (len(self._active) + 1) * WORK_RESERVE > MAX_DISK_BYTES or shutil.disk_usage(self.root).free < (len(self._active) + 1) * WORK_RESERVE:
                        raise HTTPException(507, "음성 저장 공간이 부족합니다. 운영자에게 문의해 주세요.")
                    self._reserve(conn, workspace, actor, len(script))
                    conn.execute("INSERT INTO requests(workspace,request_id,script,voice_id,tempo,status) VALUES(?,?,?,?,?,'pending')", (workspace, rid, script, voice, tempo))
                # The FULL-sync transaction above must precede the provider call.
                self._active.add(key)
            except (sqlite3.Error, OSError):
                self._storage_ok = False
                raise HTTPException(503, "음성 저장소를 사용할 수 없습니다.") from None
        audio_path = None
        try:
            try:
                if selected["provider"] == "google_cloud":
                    payload = {"input": {"text": script},
                               "voice": {"languageCode": selected["language_code"], "name": voice.removeprefix("gcloud:")},
                               "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": 24000}}
                    wav, duration = decode_cloud_response(self._cloud_provider(payload))
                else:
                    payload = {"contents": [{"role": "user", "parts": [{"text": script}]}],
                               "generationConfig": {"responseModalities": ["AUDIO"], "maxOutputTokens": MAX_OUTPUT_TOKENS,
                                                    "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
                    wav, duration = decode_response(self._provider(payload))
            except UnverifiedUsage:
                self._killed = True
                with self._db() as conn:
                    conn.execute("INSERT OR REPLACE INTO service_state VALUES('killed','unverified-usage')")
                raise
            if duration / tempo > MAX_SECONDS:
                raise ValueError("effective audio too long")
            if tempo != 1:
                from .media import _run, ffmpeg_executable
                with tempfile.TemporaryDirectory(prefix=".tempo-", dir=self.audio_dir) as tmp:
                    source, output = Path(tmp) / "source.wav", Path(tmp) / "output.wav"
                    source.write_bytes(wav)
                    os.chmod(source, 0o600)
                    _run([ffmpeg_executable(), "-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe", "-f", "wav", "-i", str(source), "-af", f"atempo={tempo}", "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", "-fs", str(MAX_WAV_BYTES + 1), "-n", str(output)], timeout=45)
                    # fs is a safety stop, not permission to publish truncated audio.
                    if output.stat().st_size >= MAX_WAV_BYTES:
                        raise ValueError("tempo output too large")
                    wav, duration = validate_wav(output.read_bytes())
            aid = uuid.uuid4().hex
            audio_path = self.audio_dir / (aid + ".wav")
            fd = os.open(audio_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as output:
                output.write(wav)
                output.flush()
                os.fsync(output.fileno())
            dirfd = os.open(self.audio_dir, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(dirfd)
            finally:
                os.close(dirfd)
            with self._db() as conn:
                conn.execute("UPDATE requests SET status='completed',audio_id=?,duration=?,digest=? WHERE workspace=? AND request_id=? AND status='pending'", (aid, duration, hashlib.sha256(wav).hexdigest(), workspace, rid))
        except Exception:
            # Retain orphan output on a metadata write failure. It counts against
            # the disk cap; never risk deleting an immutable ID collision.
            try:
                with self._db() as conn:
                    conn.execute("UPDATE requests SET status='failed',error=? WHERE workspace=? AND request_id=? AND status='pending'", (FAILURE, workspace, rid))
            except sqlite3.Error:
                self._storage_ok = False
        finally:
            with self._condition:
                self._active.discard(key)
                self._condition.notify_all()
        return self.get(workspace, rid)

    def audio(self, workspace, audio_id, *, script=None, voice=None, tempo=None, duration=None):
        if not isinstance(audio_id, str) or not HEX.fullmatch(audio_id):
            raise HTTPException(404, "음성을 찾을 수 없습니다.")
        try:
            with self._db() as conn:
                row = conn.execute("SELECT * FROM requests WHERE workspace=? AND audio_id=? AND status='completed'", (workspace, audio_id)).fetchone()
            if not row:
                raise HTTPException(404, "음성을 찾을 수 없습니다.")
            if script is not None and (row["script"], row["voice_id"], row["tempo"]) != (canonical_script(script), voice, tempo):
                raise HTTPException(409, "대본·음성·속도가 바뀌었습니다. 음성을 새로 만들어 주세요.")
            path = self.audio_dir / (audio_id + ".wav")
            data = _private_read(path, MAX_WAV_BYTES)
            wav, measured = validate_wav(data)
            if hashlib.sha256(data).hexdigest() != row["digest"] or measured != row["duration"] or wav != data:
                raise ValueError("audio changed")
            if duration is not None and measured > duration:
                raise HTTPException(400, "음성이 선택한 영상 구간보다 깁니다. 구간을 늘리거나 대본을 줄여 주세요.")
            return path, data, measured, row["digest"]
        except HTTPException:
            raise
        except (OSError, ValueError, sqlite3.Error):
            raise HTTPException(404, "저장된 음성을 확인할 수 없습니다. 새 음성을 만들어 주세요.") from None

    def _http_cloud_provider(self, payload):
        if self.cloud_config is None:
            raise ValueError("provider disabled")
        return google_cloud_tts.synthesize(self.cloud_config, payload, timeout=PROVIDER_TIMEOUT_SECONDS)

    def _http_provider(self, payload):
        if self.config is None:
            raise ValueError("provider disabled")
        # A socket inactivity timeout cannot bound DNS or trickling headers.
        # Keep the entire real transport in a killable, stdlib-only child; never
        # abandon a live thread/future and release its paid-request lease.
        deadline = time.monotonic() + PROVIDER_TIMEOUT_SECONDS
        message = json.dumps({"endpoint": ENDPOINT, "api_key": self.config["api_key"],
                              "payload": payload, "maximum": MAX_RESPONSE_BYTES,
                              "timeout": PROVIDER_TIMEOUT_SECONDS},
                             ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(message) > 65536:
            raise ValueError("provider request too large")
        # No secret-bearing argv, environment, temp files or stderr. -I ignores
        # PYTHONPATH and user-site imports; -B avoids source writes in
        # the read-only production sandbox. All non-IPC descriptors are closed.
        process = subprocess.Popen(
            [sys.executable, "-I", "-B", str(Path(__file__).with_name("_tts_transport.py"))],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={}, close_fds=True,
        )
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("provider deadline")
            raw, _ = process.communicate(message, timeout=remaining)
            if process.returncode != 0 or len(raw) > MAX_RESPONSE_BYTES:
                raise ValueError("provider transport failure")
        except subprocess.TimeoutExpired:
            raise TimeoutError("provider deadline") from None
        finally:
            # Covers timeout, cancellation/BaseException, pipe failure and exit.
            # Reap before attempt() records failure/releases the concurrency slot.
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdin.close()
            process.stdout.close()
        return _json(raw)

    def close(self, timeout: float = 110):
        if type(timeout) not in (float, int) or not math.isfinite(timeout) or timeout < 0:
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

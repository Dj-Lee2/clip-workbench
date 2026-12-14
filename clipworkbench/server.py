"""Authenticated loopback-only HTTP API for the local Clip Workbench."""
from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import math
import os
import platform
import re
import secrets
import shutil
import threading
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from starlette.concurrency import run_in_threadpool

from . import __version__
from .storage import DEFAULT_PRESETS, Store

UPLOAD_LIMIT = 300 * 1024 * 1024
AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".ogg"}
JSON_LIMIT = 128 * 1024
HEX_ID = re.compile(r"^[0-9a-f]{32}$")
VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
STATIC_DIR = Path(__file__).resolve().parent / "static"
COOKIE_NAME = "clip_workbench_session"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_home() -> Path:
    if os.environ.get("CLIP_WORKBENCH_HOME"):
        return Path(os.environ["CLIP_WORKBENCH_HOME"]).expanduser()
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "ClipWorkbench"
    xdg = os.environ.get("XDG_DATA_HOME", "")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".local/share"
    return base / "clip-workbench"


def detected_capcut_dir() -> str | None:
    if os.name != "nt":
        return None
    root = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local")))
    for candidate in (root / "CapCut/User Data/Projects/com.lveditor.draft", root / "CapCut/User Data/Projects/CapCut Drafts"):
        if candidate.is_dir():
            return str(candidate.resolve())
    return None


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ImportRequest(StrictModel):
    url: str = Field(min_length=8, max_length=2048)


class SearchRequest(StrictModel):
    query: str = Field(min_length=1, max_length=180)
    limit: int = Field(default=8, ge=1, le=12)
    order: Literal["relevance", "date", "views"] = "relevance"


class SaveVideoRequest(StrictModel):
    video: dict


class PresetRequest(StrictModel):
    id: str | None = None
    name: str = Field(min_length=1, max_length=50)
    description: str = Field(default="직접 만든 프리셋", max_length=200)
    background: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    title_color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    caption_color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    accent: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    caption_y: float = Field(ge=0.55, le=0.92)
    font_size: int = Field(ge=24, le=64)
    fit: Literal["contain", "cover"]
    caption_style: Literal["box", "outline", "plain"] = "box"
    title_style: Literal["banner", "plain", "hidden"] = "banner"
    font: Literal["gothic", "bold", "black-han-sans", "do-hyeon", "jua"] = "gothic"
    highlight_color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")

    @field_validator("name")
    @classmethod
    def nonblank_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("프리셋 이름을 입력해 주세요.")
        return value


class CueRequest(StrictModel):
    """One hand-timed caption; seconds are relative to the selected range start."""
    start: float = Field(ge=0, le=180)
    end: float = Field(gt=0, le=180.2)
    text: str = Field(min_length=1, max_length=120)


class SegmentRequest(StrictModel):
    """One range of the same upload; several are joined in this order."""
    start: float = Field(ge=0)
    end: float = Field(gt=0)


class AsrRequest(StrictModel):
    """Recognise speech in the selected range (or joined ranges) of one upload, on request only."""
    asset_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    start: float = Field(default=0, ge=0)
    end: float | None = Field(default=None, gt=0)
    segments: list[SegmentRequest] | None = Field(default=None, min_length=2, max_length=8)


class JobRequest(StrictModel):
    asset_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    project_name: str = Field(default="새 영상", max_length=100)
    title: str = Field(default="", max_length=120)
    script: str = Field(default="", max_length=6000)
    preset_id: str = Field(min_length=1, max_length=50)
    start: float = Field(default=0, ge=0)
    end: float | None = Field(default=None, gt=0)
    mute_original: bool = False
    tts_mode: Literal["none", "windows", "gemini"] = "none"
    voice_id: str | None = Field(default=None, max_length=1000)
    tts_audio_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$", strict=True)
    tts_tempo: float | None = Field(default=None, strict=True)
    quality: Literal["720p", "1080p"] = "720p"
    cues: list[CueRequest] | None = Field(default=None, min_length=1, max_length=300)
    segments: list[SegmentRequest] | None = Field(default=None, min_length=2, max_length=8)
    music_asset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    music_volume: int | None = Field(default=None, ge=0, le=100, strict=True)
    original_volume: int | None = Field(default=None, ge=0, le=100, strict=True)

    @field_validator("tts_tempo", mode="before")
    @classmethod
    def check_tempo(cls, value):
        if value is not None and (type(value) not in (float, int) or value not in (0.9, 1, 1.1, 1.2)):
            raise ValueError("올바른 음성 속도를 선택해 주세요.")
        return value

    @model_validator(mode="after")
    def check_times(self):
        if self.end is not None and self.end <= self.start:
            raise ValueError("종료 시각은 시작 시각보다 뒤여야 합니다.")
        if self.end is not None and self.end - self.start > 180:
            raise ValueError("한 번에 최대 180초까지 제작할 수 있습니다.")
        if self.tts_mode == "windows" and not self.script.strip():
            raise ValueError("음성으로 읽을 대본을 입력해 주세요.")
        if self.tts_mode == "windows" and self.cues is not None:
            raise ValueError("Windows 음성과 직접 맞춘 자막 시간은 함께 쓸 수 없습니다.")
        if self.tts_mode == "gemini":
            from .tts_service import canonical_script, VOICES
            canonical_script(self.script)
            if not self.tts_audio_id or self.tts_tempo is None or self.voice_id not in VOICES:
                raise ValueError("먼저 일치하는 Gemini 음성을 만들어 주세요.")
        elif self.tts_audio_id is not None or self.tts_tempo is not None:
            raise ValueError("저장된 음성은 Gemini 방식에서만 사용할 수 있습니다.")
        return self


class CapCutSetting(StrictModel):
    directory: str = Field(min_length=1, max_length=1000)


class BodyTooLarge(Exception):
    pass


class LocalBoundary:
    """ASGI body limiter also covers chunked multipart requests."""
    def __init__(self, app, *, token: str, allowed_hosts: set[str], allowed_port: int | None,
                 public_origin: str | None = None, frontend_origins: tuple[str, ...] = ()):
        self.app, self.token, self.allowed_hosts, self.allowed_port = app, token, allowed_hosts, allowed_port
        self.public_origin = public_origin
        self.frontend_origins = frontend_origins

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope.get("headers", [])}
        host = headers.get("host", "")
        try:
            parsed = urlsplit("//" + host)
            host_ok = parsed.hostname in self.allowed_hosts and parsed.username is None and parsed.password is None and (self.allowed_port is None or parsed.port == self.allowed_port)
        except ValueError:
            host_ok = False
        if self.public_origin is not None:
            host_ok = scope.get("scheme") == "https" and host == urlsplit(self.public_origin).netloc
        if not host_ok:
            await JSONResponse({"detail": "이 앱은 내 PC의 로컬 주소에서만 사용할 수 있습니다."}, status_code=403)(scope, receive, send)
            return
        origin = headers.get("origin")
        if origin is not None:
            try:
                op = urlsplit(origin)
                origin_ok = op.scheme == "http" and op.netloc == host and not op.path and not op.query and not op.fragment
                if self.public_origin is not None:
                    origin_ok = origin == self.public_origin or origin in self.frontend_origins
            except ValueError:
                origin_ok = False
            if not origin_ok:
                await JSONResponse({"detail": "다른 사이트의 요청은 허용하지 않습니다."}, status_code=403)(scope, receive, send)
                return
        if headers.get("sec-fetch-site") == "cross-site":
            await JSONResponse({"detail": "다른 사이트의 요청은 허용하지 않습니다."}, status_code=403)(scope, receive, send)
            return
        path = scope.get("path", "")
        if path.startswith("/api/") and path not in {"/api/session", "/api/health"}:
            header_token = headers.get("x-clip-token", "")
            cookies = {}
            for entry in headers.get("cookie", "").split(";"):
                if "=" in entry:
                    k, v = entry.strip().split("=", 1)
                    cookies[k] = v
            cookie_token = cookies.get(COOKIE_NAME, "")
            # Mutation endpoints require the non-simple header in addition to SameSite.
            provided = header_token if scope.get("method") not in {"GET", "HEAD"} else (header_token or cookie_token)
            if not provided or not hmac.compare_digest(provided, self.token):
                await JSONResponse({"detail": "앱 화면을 새로고침한 뒤 다시 시도해 주세요."}, status_code=401)(scope, receive, send)
                return
        from .chat import IMAGE_BODY_LIMIT
        limit = UPLOAD_LIMIT + 1024 * 1024 if path == "/api/media" and scope.get("method") == "POST" else JSON_LIMIT
        if path == "/api/chat/attachments" and scope.get("method") == "POST":
            limit = IMAGE_BODY_LIMIT
        try:
            length = int(headers.get("content-length", "0"))
        except ValueError:
            length = limit + 1
        if length < 0 or length > limit:
            await JSONResponse({"detail": "요청 또는 파일 크기가 허용 범위를 넘었습니다."}, status_code=413)(scope, receive, send)
            return
        received = 0
        started = False
        oversized = False

        async def limited_receive():
            nonlocal received, oversized
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    oversized = True
                    raise BodyTooLarge()
            return message

        async def bounded_send(message):
            nonlocal started
            # Multipart parsing can translate receive exceptions into HTTP400.
            # The byte limiter remains the authority and emits HTTP413 instead.
            if oversized:
                return
            if message["type"] == "http.response.start":
                started = True
                response_headers = list(message.get("headers", []))
                response_headers.extend([
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"cross-origin-resource-policy", b"same-origin"),
                    (b"content-security-policy", b"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https://i.ytimg.com https://img.youtube.com https://i9.ytimg.com https://yt3.ggpht.com; media-src 'self' blob:; font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),
                ])
                if path.startswith("/api/"):
                    response_headers.append((b"cache-control", b"no-store"))
                message["headers"] = response_headers
            await send(message)
        try:
            await self.app(scope, limited_receive, bounded_send)
            if oversized and not started:
                await JSONResponse({"detail": "요청 또는 파일 크기가 허용 범위를 넘었습니다."}, status_code=413)(scope, receive, send)
        except BodyTooLarge:
            if not started:
                await JSONResponse({"detail": "요청 또는 파일 크기가 허용 범위를 넘었습니다."}, status_code=413)(scope, receive, send)


def create_app(root: Path | None = None, *, allowed_hosts: set[str] | None = None, allowed_port: int | None = None,
               public_origin: str | None = None, session_token: str | None = None,
               external_executor: ThreadPoolExecutor | None = None, deployment_mode: str = "local",
               initialize_jobs: bool = True, resource_policy=None, chat_service=None, tts_service=None,
               frontend_origins: list[str] | tuple[str, ...] = ()) -> FastAPI:
    if deployment_mode not in {"local", "web"}:
        raise ValueError("Unknown deployment mode")
    if deployment_mode == "web" and (not public_origin or not session_token):
        raise ValueError("Web mode requires an explicit origin and session token")
    validated_frontend_origins: tuple[str, ...] = ()
    if frontend_origins != ():
        # Lazy import keeps the unchanged local path independent of web mode.
        # Validate before Store() creates any directories or SQLite state.
        from .web import validate_frontend_origins
        validated_frontend_origins = validate_frontend_origins(frontend_origins)
        if validated_frontend_origins and deployment_mode != "web":
            raise ValueError("Frontend origins require web deployment mode")
    store = Store(root or default_home())
    token = session_token if session_token is not None else secrets.token_urlsafe(32)
    executor = external_executor if external_executor is not None else ThreadPoolExecutor(max_workers=1, thread_name_prefix="clip-render")
    jobs_lock = threading.Lock()
    search_cache: dict[str, dict] = {}
    from .chat_service import ChatService
    owns_chat = chat_service is None
    chat_service = chat_service or ChatService(store.root)
    from .tts_service import TTSService
    owns_tts = tts_service is None
    tts_service = tts_service or TTSService(store.root)
    workspace_id = resource_policy.sid if resource_policy is not None else "local"

    @contextlib.asynccontextmanager
    async def lifespan(app):
        if initialize_jobs:
            store.interrupt_jobs()
        yield
        if owns_tts:
            if not await asyncio.to_thread(tts_service.close):
                raise RuntimeError("TTS requests did not drain")
        if owns_chat:
            if not await asyncio.to_thread(chat_service.close):
                raise RuntimeError("AI requests did not drain")
        if external_executor is None:
            executor.shutdown(wait=True, cancel_futures=True)

    app = FastAPI(title="클립작업실", version=__version__, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.store, app.state.token, app.state.executor, app.state.search_cache = store, token, executor, search_cache
    app.add_middleware(LocalBoundary, token=token, allowed_hosts=allowed_hosts or {"127.0.0.1", "localhost"},
                       allowed_port=allowed_port, public_origin=public_origin, frontend_origins=validated_frontend_origins)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _error: RequestValidationError):
        # Never reflect arbitrary input in validation errors. Python JSON can
        # decode overflow literals as infinity, which breaks default 422 JSON.
        return JSONResponse(status_code=422, content={"detail": "입력값의 형식이나 범위를 확인해 주세요."})

    def asset_or_404(asset_id):
        if not HEX_ID.fullmatch(asset_id):
            raise HTTPException(404, "영상을 찾을 수 없습니다.")
        asset = store.asset(asset_id)
        if not asset:
            raise HTTPException(404, "영상을 찾을 수 없습니다.")
        path = (store.root / asset["path"]).resolve()
        if not path.is_relative_to((store.root / "assets").resolve()) or not path.is_file():
            raise HTTPException(404, "원본 영상 파일을 찾을 수 없습니다.")
        return asset, path

    def job_or_404(job_id):
        if not HEX_ID.fullmatch(job_id):
            raise HTTPException(404, "작업을 찾을 수 없습니다.")
        job = store.job(job_id)
        if not job:
            raise HTTPException(404, "작업을 찾을 수 없습니다.")
        return job

    def job_sources(job):
        music = (job.get("options") or {}).get("music_asset_id")
        return {job["asset_id"], music} if music else {job["asset_id"]}

    def asset_public(asset):
        return {k: v for k, v in asset.items() if k != "path"}

    def job_public(job):
        # The list thumbnail is optional and absent for jobs made before it existed.
        if job.get("status") == "completed" and isinstance(job.get("downloads"), dict):
            poster = store.root / "jobs" / job["id"] / "poster.jpg"
            if poster.is_file() and not poster.is_symlink():
                return {**job, "downloads": {**job["downloads"], "poster": f"/api/jobs/{job['id']}/files/poster.jpg"}}
        return job

    def run_job(job_id: str, source: Path, options: dict, preset: dict):
        def update(progress: int, message: str = "영상을 만드는 중입니다.", *args, **kwargs):
            job = store.job(job_id)
            if job is not None:
                job.update(status="running", progress=max(0, min(99, int(progress))), message=str(message)[:300])
                store.save_job(job)
        try:
            from .media import render_project
            update(1, "편집을 준비하고 있습니다.")
            folder = store.root / "jobs" / job_id
            folder.mkdir(parents=True, exist_ok=False)
            renderer = resource_policy.render_project if resource_policy is not None else render_project
            result = renderer(source, folder, options, preset, progress=update)
            for key, expected in (("video_file", "video.mp4"), ("subtitles_file", "subtitles.srt"), ("capcut_folder", "capcut")):
                if result.get(key) != expected:
                    raise RuntimeError("출력 파일 구성이 올바르지 않습니다.")
            if not (folder / "video.mp4").is_file() or (folder / "video.mp4").stat().st_size == 0:
                raise RuntimeError("완성 영상 파일을 찾을 수 없습니다.")
            capcut = folder / "capcut"
            if not capcut.is_dir() or not (capcut / "draft_content.json").is_file():
                raise RuntimeError("캡컷 프로젝트 파일을 찾을 수 없습니다.")
            if resource_policy is not None:
                resource_policy.check_archive_budget(folder)
            with zipfile.ZipFile(folder / "capcut.zip", "x", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
                for path in sorted(capcut.rglob("*")):
                    if path.is_symlink():
                        raise RuntimeError("프로젝트에 허용되지 않는 파일 연결이 있습니다.")
                    if path.is_file():
                        archive.write(path, Path("clip-project") / path.relative_to(capcut))
            job = store.job(job_id)
            job.update(status="completed", progress=100, message="MP4와 캡컷 프로젝트가 준비되었습니다.", error=None, result=result, completed_at=utc_now(), downloads={"video": f"/api/jobs/{job_id}/files/video.mp4", "subtitles": f"/api/jobs/{job_id}/files/subtitles.srt", "capcut": f"/api/jobs/{job_id}/files/capcut.zip"})
            store.save_job(job)
        except Exception as exc:
            job = store.job(job_id)
            # Provider/library errors may contain local paths. Keep user error useful but bounded.
            if deployment_mode == "web":
                text = "출력을 완료하지 못했습니다. 영상 구간·파일 크기를 줄이고 잠시 후 다시 시도해 주세요."
            elif isinstance(exc, (ValueError, RuntimeError)):
                text = str(exc).replace(str(store.root), "[작업 폴더]")[:600]
            else:
                text = "영상 출력 중 오류가 발생했습니다. 입력 영상과 설치 상태를 확인해 주세요. (" + type(exc).__name__ + ")"
            job.update(status="failed", message="작업을 완료하지 못했습니다.", error=text, downloads=None)
            store.save_job(job)

    @app.get("/api/health")
    def health():
        return {"ok": True, "name": "클립작업실", "version": __version__}

    @app.get("/api/session")
    def session():
        result = JSONResponse({"token": token})
        result.set_cookie(COOKIE_NAME, token, httponly=True, samesite="strict", secure=deployment_mode == "web", path="/")
        return result

    @app.get("/api/bootstrap")
    def bootstrap():
        from .media import ffmpeg_executable
        from .speech import list_voices
        try:
            ready = bool(ffmpeg_executable())
        except Exception:
            ready = False
        voice_notice = None
        try:
            voices = list_voices()
        except Exception:
            voices = []
            voice_notice = "로컬 음성 목록을 확인하지 못했습니다. Windows 음성 설치와 실행 권한을 확인해 주세요."
        capdir = (store.setting("capcut_dir") or detected_capcut_dir()) if os.name == "nt" else None
        return {"app_name": "클립작업실", "version": __version__, "platform": platform.system(), "deployment_mode": deployment_mode,
                "storage_notice": ("선택한 영상은 VPS 서버에 업로드됩니다. 작업 기록은 이 브라우저의 쿠키로 분리되며, 쿠키를 지우거나 다른 브라우저를 쓰면 이전 작업에 접근할 수 없습니다. 파일은 자동 삭제되지 않습니다." if deployment_mode == "web" else "영상과 작업 기록은 이 PC의 작업 폴더에 저장됩니다."),
                "ffmpeg_ready": ready, "capcut_detected": bool(capdir and Path(capdir).is_dir()), "capcut_dir": capdir, "voices": voices, "voice_notice": voice_notice, "presets": store.presets(), "library": store.library(), "projects": [job_public(job) for job in store.jobs()], "limits": {"upload_mb": 300, "max_seconds": 180}, "asr": asr_status(), "notice": "AI 채팅은 메시지·편집 설정·선택한 참고 이미지를 바탕으로 편집안을 제안합니다. 원본 영상 분석·틱톡·인스타 탐색은 제공하지 않습니다. 음성 인식은 '말소리로 자막 만들기'를 눌렀을 때만 이 서버 안에서 합니다. AI 연결이 없어도 직접 편집은 사용할 수 있습니다."}

    @app.post("/api/explore")
    async def explore(body: SearchRequest):
        from .explorer import search_videos
        try:
            items = await run_in_threadpool(search_videos, body.query, body.limit, body.order)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(502, str(exc)[:500]) from exc
        for item in items:
            search_cache[item["id"]] = item
        while len(search_cache) > 250:
            search_cache.pop(next(iter(search_cache)))
        return {"items": items, "source": "YouTube 공개 검색", "notice": "검색으로 수집한 후보입니다. 전체 플랫폼의 실시간 인기 순위나 국내 미소개 여부를 뜻하지 않습니다.", "collected_at": utc_now()}

    @app.post("/api/library/import")
    async def import_video(body: ImportRequest):
        from .explorer import inspect_video
        try:
            value = await run_in_threadpool(inspect_video, body.url)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(502, str(exc)[:500]) from exc
        return store.save_video(value)

    @app.get("/api/library")
    def library():
        return {"items": store.library()}

    @app.post("/api/library")
    def save_video(body: SaveVideoRequest):
        video_id = body.video.get("id")
        if not isinstance(video_id, str) or video_id not in search_cache:
            raise HTTPException(400, "먼저 검색한 결과에서 영상을 선택하거나 URL로 불러와 주세요.")
        return store.save_video(search_cache[video_id])

    @app.delete("/api/library/{video_id}")
    def delete_video(video_id: str):
        if not VIDEO_ID.fullmatch(video_id):
            raise HTTPException(404, "영상을 찾을 수 없습니다.")
        store.remove_video(video_id)
        return {"ok": True}

    @app.post("/api/library/{video_id}/refresh")
    async def refresh_video(video_id: str):
        video = store.video(video_id)
        if not video or not VIDEO_ID.fullmatch(video_id):
            raise HTTPException(404, "영상을 찾을 수 없습니다.")
        from .explorer import inspect_video
        try:
            value = await run_in_threadpool(inspect_video, video["url"])
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(502, str(exc)[:500]) from exc
        return store.save_video(value)

    @app.get("/api/library/{video_id}/history")
    def history(video_id: str):
        if not VIDEO_ID.fullmatch(video_id) or not store.video(video_id):
            raise HTTPException(404, "영상을 찾을 수 없습니다.")
        return {"items": store.history(video_id), "notice": "수집한 시점의 관측값입니다. 수집 이전의 전체 조회수 기록은 포함하지 않습니다."}

    @app.get("/api/media")
    def media_list():
        # Uploaded sources of this workspace only; private paths never leave the server.
        busy = {source for job in store.jobs() if job["status"] in {"queued", "running"} for source in job_sources(job)}
        return {"items": [{**asset_public(asset), "in_use": asset["id"] in busy} for asset in store.assets()]}

    @app.get("/api/media/{asset_id}")
    def media_file(asset_id: str):
        _, path = asset_or_404(asset_id)
        return FileResponse(path, media_type="video/mp4" if path.suffix.lower() in {".mp4", ".m4v", ".mov"} else None)

    @app.delete("/api/media/{asset_id}")
    def delete_media(asset_id: str):
        """Remove one uploaded source the user explicitly chose. Finished jobs keep
        their own outputs and CapCut source copy, so they are not affected."""
        if not HEX_ID.fullmatch(asset_id):
            raise HTTPException(404, "영상을 찾을 수 없습니다.")
        with jobs_lock:
            asset = store.asset(asset_id)
            if not asset:
                raise HTTPException(404, "영상을 찾을 수 없습니다.")
            if any(asset_id in job_sources(job) and job["status"] in {"queued", "running"} for job in store.jobs()):
                raise HTTPException(409, "이 영상으로 만드는 작업이 끝난 뒤 삭제해 주세요.")
            assets_root = (store.root / "assets").resolve()
            path = store.root / asset["path"]
            # Only a regular file directly inside this workspace's asset folder.
            if path.parent.resolve() == assets_root and not path.is_symlink() and path.is_file():
                path.unlink()
            store.remove_asset(asset_id)
        return {"ok": True}

    @app.post("/api/media")
    async def upload(file: UploadFile = File(...)):
        name = Path((file.filename or "video.mp4").replace("\\", "/")).name
        extension = Path(name).suffix.lower()
        audio = extension in AUDIO_EXTENSIONS
        if extension not in {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"} and not audio:
            await file.close()
            raise HTTPException(400, "MP4, MOV, MKV, WEBM 또는 AVI 영상 파일을 선택해 주세요. 배경음악은 MP3, M4A, WAV, OGG 파일입니다.")
        asset_id = uuid.uuid4().hex
        destination = store.root / "assets" / (asset_id + extension)
        size = 0
        committed = False
        created = False
        try:
            with destination.open("xb") as output:
                created = True
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > UPLOAD_LIMIT:
                        raise HTTPException(413, "영상은 300MB 이하로 선택해 주세요.")
                    output.write(chunk)
            if size == 0:
                raise HTTPException(400, "빈 파일은 불러올 수 없습니다.")
            from .media import probe_audio, probe_media
            try:
                info = await run_in_threadpool(probe_audio if audio else probe_media, destination)
            except (ValueError, RuntimeError) as exc:
                raise HTTPException(400, "음악 파일을 읽을 수 없습니다. 재생 가능한 MP3·M4A·WAV·OGG인지 확인해 주세요." if audio else
                                    "영상을 읽을 수 없습니다. 재생 가능한 영상 파일인지 확인해 주세요.") from exc
            asset = {"id": asset_id, "name": name[:240], "path": str(destination.relative_to(store.root)), "size": size, "url": f"/api/media/{asset_id}", **info}
            store.save_asset(asset)
            committed = True
            return asset_public(asset)
        finally:
            if created and not committed:
                destination.unlink(missing_ok=True)
            await file.close()

    @app.post("/api/media/demo")
    async def demo_media():
        from .media import generate_demo_source, probe_media
        asset_id = uuid.uuid4().hex
        destination = store.root / "assets" / (asset_id + ".mp4")
        try:
            await run_in_threadpool(generate_demo_source, destination)
            info = await run_in_threadpool(probe_media, destination)
            asset = {"id": asset_id, "name": "기능 확인용 예제.mp4", "path": str(destination.relative_to(store.root)), "size": destination.stat().st_size, "url": f"/api/media/{asset_id}", **info}
            store.save_asset(asset)
            return asset_public(asset)
        except Exception as exc:
            destination.unlink(missing_ok=True)
            raise HTTPException(500, "예제 영상을 만들지 못했습니다. FFmpeg 설치 상태를 확인해 주세요.") from exc

    @app.get("/api/presets")
    def presets():
        return {"items": store.presets()}

    def preset_fields(body: PresetRequest) -> dict:
        # A client that predates the font choice keeps its exact stored/echoed
        # shape; an absent font always means the default OS gothic font.
        data = body.model_dump(exclude={"id"})
        if "font" not in body.model_fields_set:
            del data["font"]
        # Highlighting is opt-in: no colour means asterisks stay ordinary text.
        if data["highlight_color"] is None:
            del data["highlight_color"]
        return data

    @app.post("/api/presets")
    def save_preset(body: PresetRequest):
        saved = store.create_preset({**preset_fields(body), "id": uuid.uuid4().hex})
        if saved is None:
            raise HTTPException(400, "프리셋은 최대 100개까지 저장할 수 있습니다.")
        return saved

    def check_custom_preset_id(preset_id: str):
        if preset_id in {preset["id"] for preset in DEFAULT_PRESETS}:
            raise HTTPException(400, "기본 프리셋은 그대로 보관합니다. 복사해서 새 프리셋으로 저장해 주세요.")
        if not HEX_ID.fullmatch(preset_id):
            raise HTTPException(404, "프리셋을 찾을 수 없습니다.")

    @app.put("/api/presets/{preset_id}")
    def update_preset(preset_id: str, body: PresetRequest):
        check_custom_preset_id(preset_id)
        if body.id is not None and body.id != preset_id:
            raise HTTPException(422, "수정할 프리셋이 일치하지 않습니다.")
        saved = {**preset_fields(body), "id": preset_id}
        if not store.update_preset(saved):
            raise HTTPException(404, "프리셋을 찾을 수 없습니다. 목록을 다시 불러와 주세요.")
        return saved

    @app.delete("/api/presets/{preset_id}")
    def delete_preset(preset_id: str):
        check_custom_preset_id(preset_id)
        if not store.remove_preset(preset_id):
            raise HTTPException(404, "프리셋을 찾을 수 없습니다. 목록을 다시 불러와 주세요.")
        return {"ok": True}

    def asr_status():
        from .asr import status
        return status()

    @app.post("/api/asr")
    def recognize_speech(body: AsrRequest):
        """Explicit, local speech-to-text: returns editable caption lines, stores nothing."""
        from . import asr
        if not asr.status()["ready"]:
            raise HTTPException(503, "이 서버에는 음성 인식이 설치되어 있지 않습니다.")
        asset, source = asset_or_404(body.asset_id)
        if asset.get("kind") == "audio":
            raise HTTPException(400, "영상 파일을 골라 주세요.")
        if not asset.get("has_audio"):
            raise HTTPException(400, "이 영상에는 소리가 없습니다.")
        # Recognition and rendering share the service's 2 GiB memory limit: never both at once.
        if resource_policy is not None and resource_policy.owner.pending_jobs:
            raise HTTPException(429, "영상 제작이 진행 중입니다. 끝난 뒤 다시 시도해 주세요.")
        duration = float(asset["duration"])
        if body.segments is not None:
            ranges = [(segment.start, min(segment.end, duration)) for segment in body.segments]
        else:
            ranges = [(body.start, min(body.end if body.end is not None else duration, duration))]
        for number, (start, end) in enumerate(ranges, 1):
            if start >= duration or end - start < 0.5:
                raise HTTPException(400, f"{number}번째 구간이 영상 밖이거나 0.5초보다 짧습니다.")
        if sum(end - start for start, end in ranges) > 180.05:
            raise HTTPException(400, "음성 인식은 한 번에 180초까지 할 수 있습니다.")
        import tempfile
        try:
            with tempfile.TemporaryDirectory(prefix=".asr-", dir=store.root) as temporary:
                return asr.transcribe(source, ranges, Path(temporary))
        except BlockingIOError as exc:
            raise HTTPException(429, str(exc)) from None
        except (RuntimeError, ValueError) as exc:
            message = str(exc) if deployment_mode != "web" or str(exc).endswith("다.") else "음성 인식을 완료하지 못했습니다."
            raise HTTPException(503, message.replace(str(store.root), "[작업 폴더]")) from None

    @app.post("/api/jobs")
    def create_job(body: JobRequest):
        asset, source = asset_or_404(body.asset_id)
        if asset.get("kind") == "audio":
            raise HTTPException(400, "영상 파일을 골라 주세요. 음악 파일은 배경음악으로만 쓸 수 있습니다.")
        music = None
        if body.music_asset_id is not None:
            music_asset, music = asset_or_404(body.music_asset_id)
            if music_asset.get("kind") != "audio":
                raise HTTPException(400, "배경음악에는 음악 파일(MP3·M4A·WAV·OGG)을 골라 주세요.")
        elif body.music_volume is not None:
            raise HTTPException(400, "배경음악 파일을 선택해 주세요.")
        preset = store.preset(body.preset_id)
        if preset is None:
            raise HTTPException(400, "사용할 프리셋을 선택해 주세요.")
        duration = float(asset["duration"])
        end = body.end if body.end is not None else duration
        if body.start >= duration or end > duration + 0.05 or end - body.start > 180 or end <= body.start:
            raise HTTPException(400, "영상 안에서 180초 이하의 구간을 선택해 주세요.")
        selected_frames = math.floor((min(end, duration) - body.start) * 30 + 1e-6)
        if body.segments is not None:
            selected_frames = 0
            for number, segment in enumerate(body.segments, 1):
                if segment.start >= duration or segment.end > duration + 0.05 or segment.end <= segment.start:
                    raise HTTPException(400, f"{number}번째 구간이 영상 밖이거나 끝이 시작보다 앞입니다.")
                count = math.floor((min(segment.end, duration) - segment.start) * 30 + 1e-6)
                if count < 15:
                    raise HTTPException(400, f"{number}번째 구간은 0.5초 이상이어야 합니다.")
                selected_frames += count
            if selected_frames > 180 * 30:
                raise HTTPException(400, "이어 붙인 구간의 합은 180초 이하여야 합니다.")
        if body.tts_mode == "windows" and os.name != "nt":
            raise HTTPException(400, "Windows 음성은 윈도우 PC에서만 사용할 수 있습니다.")
        narration = None
        if body.tts_mode == "gemini":
            # Match the renderer's frame-quantized duration, not just requested end.
            selected = selected_frames / 30
            narration = tts_service.audio(workspace_id, body.tts_audio_id, script=body.script,
                                          voice=body.voice_id, tempo=body.tts_tempo, duration=selected)
        if body.cues is not None:
            # Reject with a specific message now; the worker revalidates the same rule.
            from .media import manual_cues
            try:
                manual_cues([cue.model_dump() for cue in body.cues], selected_frames)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        with jobs_lock:
            if sum(job["status"] in {"queued", "running"} for job in store.jobs()) >= 5:
                raise HTTPException(429, "대기 중인 작업이 많습니다. 현재 작업을 마친 후 다시 시도해 주세요.")
            job_id = uuid.uuid4().hex
            options = body.model_dump(exclude={"asset_id", "preset_id", "quality"})
            # Choices that were not made stay absent so default jobs keep their exact stored shape.
            for key in ("cues", "segments", "music_asset_id", "music_volume", "original_volume"):
                if options[key] is None:
                    del options[key]
            width, height = (1080, 1920) if body.quality == "1080p" else (720, 1280)
            options.update(end=end, width=width, height=height, fps=30)
            job = {"id": job_id, "status": "queued", "progress": 0, "message": "작업을 기다리고 있습니다.", "error": None, "result": None, "downloads": None, "created_at": utc_now(), "title": body.project_name or body.title or "새 영상", "asset_id": body.asset_id, "options": options, "preset": preset}
            # Internal trusted paths exist only in the worker payload, never in
            # SQLite/public job options or the chat job-link response.
            render_options = dict(options)
            if narration is not None:
                render_options.update(_tts_audio_path=str(narration[0]), _tts_audio_sha256=narration[3])
            if music is not None:
                render_options.update(_music_path=str(music))
            ticket = resource_policy.reserve_job() if resource_policy is not None else None
            try:
                store.save_job(job)
                future = executor.submit(run_job, job_id, source, render_options, preset)
            except Exception:
                if ticket is not None:
                    ticket.release()
                job.update(status="failed", message="작업을 시작하지 못했습니다.", error="잠시 후 새 작업을 만들어 주세요.")
                store.save_job(job)
                raise HTTPException(503, "작업을 시작하지 못했습니다. 잠시 후 다시 시도해 주세요.") from None
            if ticket is not None:
                future.add_done_callback(lambda _: ticket.release())
        return job

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        return job_public(job_or_404(job_id))

    @app.delete("/api/jobs/{job_id}")
    def delete_job(job_id: str):
        """Delete one finished or failed job and its outputs at the user's explicit
        request. Uploaded sources, presets and other jobs are untouched."""
        job_or_404(job_id)
        with jobs_lock:
            job = store.job(job_id)
            if not job:
                raise HTTPException(404, "작업을 찾을 수 없습니다.")
            if job["status"] in {"queued", "running"}:
                raise HTTPException(409, "만드는 중인 작업은 끝난 뒤 삭제할 수 있습니다.")
            jobs_root = (store.root / "jobs").resolve()
            folder = store.root / "jobs" / job_id
            if folder.is_symlink() or (folder.exists() and (not folder.is_dir() or folder.resolve().parent != jobs_root)):
                raise HTTPException(500, "작업 폴더를 확인할 수 없어 삭제하지 않았습니다.")
            if folder.is_dir():
                shutil.rmtree(folder)
            progress = store.root / "jobs" / (job_id + ".progress.json")
            if progress.is_file() and not progress.is_symlink():
                progress.unlink()
            store.remove_job(job_id)
        return {"ok": True}

    @app.get("/api/projects")
    def projects():
        return {"items": [job_public(job) for job in store.jobs()]}

    @app.get("/api/storage")
    def storage():
        """Actual bytes kept for this workspace, so the user can decide what to delete."""
        from .web import tree_bytes
        policy = resource_policy.usage_limits() if resource_policy is not None else None
        return {"used_bytes": tree_bytes(store.root), "limit_bytes": policy["bytes"] if policy else None,
                "assets": len(store.assets()), "jobs": len(store.jobs()), "library": len(store.library()),
                "max_assets": policy["assets"] if policy else None, "max_jobs": policy["jobs"] if policy else None}

    @app.get("/api/jobs/{job_id}/files/{filename}")
    def download(job_id: str, filename: str):
        job = job_or_404(job_id)
        if job["status"] != "completed" or filename not in {"video.mp4", "subtitles.srt", "capcut.zip", "poster.jpg"}:
            raise HTTPException(404, "완성된 출력 파일을 찾을 수 없습니다.")
        target = store.root / "jobs" / job_id / filename
        if not target.is_file() or target.is_symlink():
            raise HTTPException(404, "출력 파일을 찾을 수 없습니다.")
        if filename == "poster.jpg":
            return FileResponse(target, media_type="image/jpeg")
        media_type = {"video.mp4": "video/mp4", "subtitles.srt": "application/x-subrip", "capcut.zip": "application/zip"}[filename]
        return FileResponse(target, filename=filename, media_type=media_type)

    @app.post("/api/settings/capcut")
    def set_capcut(body: CapCutSetting):
        if os.name != "nt":
            raise HTTPException(400, "이 버전의 캡컷 폴더 연결은 Windows 전용입니다. Linux에서는 프로젝트 ZIP을 내려받아 옮겨 주세요.")
        path = Path(body.directory).expanduser()
        if path.is_symlink():
            raise HTTPException(400, "폴더 바로가기 대신 실제 캡컷 프로젝트 폴더를 선택해 주세요.")
        path = path.resolve()
        forbidden = {Path(path.anchor), Path.home().resolve(), store.root}
        if path in forbidden or not path.is_dir() or len(path.parts) < 3 or not os.access(path, os.W_OK):
            raise HTTPException(400, "존재하는 캡컷 프로젝트 폴더를 선택해 주세요. 드라이브 루트나 사용자 홈은 사용할 수 없습니다.")
        store.setting("capcut_dir", str(path))
        return {"capcut_dir": str(path), "capcut_detected": True}

    @app.post("/api/jobs/{job_id}/install-capcut")
    def install_capcut(job_id: str):
        if os.name != "nt":
            raise HTTPException(400, "캡컷으로 바로 보내기는 윈도우 PC에서 사용할 수 있습니다. 프로젝트 ZIP은 내려받을 수 있습니다.")
        job = job_or_404(job_id)
        if job["status"] != "completed":
            raise HTTPException(400, "먼저 영상 제작을 완료해 주세요.")
        directory = store.setting("capcut_dir") or detected_capcut_dir()
        if not directory or not Path(directory).is_dir():
            raise HTTPException(400, "설정에서 캡컷 프로젝트 폴더를 먼저 선택해 주세요.")
        source = store.root / "jobs" / job_id / "capcut"
        target = Path(directory) / ("ClipWorkbench_" + datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8])
        if target.exists():
            raise HTTPException(409, "같은 폴더가 있습니다. 다시 시도해 주세요.")
        from .capcut import relocate_project
        created = False
        try:
            # Reserve this exact new child before copying. A racing/pre-existing
            # directory is never considered ours and must never be cleaned up.
            target.mkdir(exist_ok=False)
            created = True
            shutil.copytree(source, target, symlinks=False, dirs_exist_ok=True)
            relocate_project(target)
            if not (target / "draft_content.json").is_file():
                raise RuntimeError("Missing CapCut draft")
        except Exception as exc:
            # Only this operation's unique child can be removed; never existing projects.
            if created and target.is_dir() and target.parent.resolve() == Path(directory).resolve():
                shutil.rmtree(target)
            raise HTTPException(500, "캡컷 프로젝트를 복사하지 못했습니다. 폴더와 실행 권한을 확인해 주세요.") from exc
        return {"folder_name": target.name, "path": str(target), "message": "새 프로젝트 폴더를 만들었습니다. 캡컷을 다시 열어 확인해 주세요. 실제 열림 여부는 캡컷 버전에 따라 확인이 필요합니다."}

    from .chat import install_chat
    from .tts import install_tts
    install_tts(app, tts_service, workspace_id=workspace_id,
                actor_key=resource_policy.owner._key if resource_policy is not None else tts_service.actor_key)
    install_chat(app, store, chat_service,
                 workspace_id=resource_policy.sid if resource_policy is not None else "local",
                 actor_key=resource_policy.owner._key if resource_policy is not None else token.encode(),
                 asset_lookup=asset_or_404, job_lookup=job_or_404)

    @app.get("/{path:path}")
    def static(path: str):
        if path.startswith("api/") or path == "api":
            raise HTTPException(404, "API를 찾을 수 없습니다.")
        if path in {"", "presets", "explore", "library", "studio", "voices", "guides", "projects", "settings"}:
            target = STATIC_DIR / "index.html"
        else:
            target = (STATIC_DIR / path).resolve()
            if not target.is_relative_to(STATIC_DIR.resolve()) or target.is_symlink():
                raise HTTPException(404, "파일을 찾을 수 없습니다.")
        if not target.is_file():
            raise HTTPException(404, "화면 파일이 없습니다. 빌드된 실행 패키지를 사용해 주세요.")
        return FileResponse(target)

    return app

"""Read-only, bounded YouTube public metadata adapter.

No media, subtitles, cookies, accounts, user yt-dlp configuration or plugins are
used. ``ytsearchN`` retrieves YouTube's public search candidates; date/views only
sort that same retrieved set, never the whole platform or a geographic market.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import unicodedata
from datetime import date, datetime, timezone
from typing import TypeGuard
from urllib.parse import unquote, unquote_plus, urlsplit


SOURCE_LABEL = "YouTube 공개 검색"
SEARCH_NOTICE = (
    "YouTube 공개 검색으로 수집한 제한된 후보입니다. 전체 YouTube 인기 순위가 아니며 "
    "국가별 인기나 Shorts 여부를 판정하지 않습니다."
)
_TIMEOUT_SECONDS = 45
_MAX_RESULTS = 12
_MAX_QUERY_LENGTH = 200
_MAX_DESCRIPTION_LENGTH = 4000
_MAX_RESPONSE_LENGTH = 8_000_000
_WINDOWS = sys.platform == "win32"
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}\Z")
_BAD_PERCENT = re.compile(r"%(?![0-9A-Fa-f]{2})")
_YOUTUBE_HOSTS = frozenset({
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be",
})
_URL_ERROR = "유효한 YouTube 영상 URL을 입력해 주세요. watch·shorts·youtu.be 주소만 지원합니다."
_RESPONSE_ERROR = "YouTube 공개 메타데이터 응답 형식을 확인할 수 없습니다. 잠시 후 다시 시도해 주세요."
_PROVIDER_WARNING = "조회 도구의 경고가 있었습니다. 일부 공개 메타데이터가 누락될 수 있습니다."
_REFERENCE_NOTICE = "참고용 공개 메타데이터이며 원본 영상 파일이나 이용 허락을 제공하지 않습니다."
_ORDER_NOTICES = {
    "relevance": "YouTube ytsearch가 반환한 수집 순서입니다. 별도의 인기도 점수를 만들지 않습니다.",
    "views": "수집한 후보 안에서 제공된 조회수만 내림차순으로 정렬합니다. 알 수 없는 값은 뒤에 둡니다.",
    "date": "수집한 후보 안에서 제공된 게시일만 최신순으로 정렬합니다. 알 수 없는 값은 뒤에 둡니다.",
}


def _has_controls(value: str) -> bool:
    return any(unicodedata.category(char) in {"Cc", "Cs"} for char in value)


def _safe_url_text(value: object) -> TypeGuard[str]:
    # Validate before urlsplit: it silently removes some leading/control bytes.
    if not isinstance(value, str) or not value or len(value) > 2048:
        return False
    if _BAD_PERCENT.search(value):
        return False
    decoded = unquote(value)
    return not any(
        _has_controls(text) or "\\" in text or any(char.isspace() for char in text)
        for text in (value, decoded)
    )


def _valid_id(value: object) -> bool:
    return isinstance(value, str) and _VIDEO_ID.fullmatch(value) is not None


def normalize_youtube_url(url: str) -> str:
    """Accept only the documented public video URL forms, not arbitrary URLs.

    IDs are validated *without decoding or repairing them*. Sharing parameters
    and fragments are discarded; none are forwarded to the subprocess.
    """
    if not _safe_url_text(url):
        raise ValueError(_URL_ERROR)
    try:
        parts = urlsplit(url)
    except ValueError:
        raise ValueError(_URL_ERROR) from None
    # Exact authority comparison also rejects ports (even :443), userinfo,
    # trailing dots, encoded hosts and deceptive subdomains without DNS lookups.
    host = parts.netloc.lower()
    if parts.scheme not in {"http", "https"} or host not in _YOUTUBE_HOSTS:
        raise ValueError(_URL_ERROR)
    pairs = [piece.partition("=") for piece in parts.query.split("&")]
    if any(unquote_plus(key) == "v" and key != "v" for key, _, _ in pairs):
        raise ValueError(_URL_ERROR)
    video_parameters = [value for key, _, value in pairs if key == "v"]
    if host == "youtu.be":
        video_id = parts.path.removeprefix("/")
        if not parts.path.startswith("/") or video_parameters:
            raise ValueError(_URL_ERROR)
    elif parts.path == "/watch":
        if len(video_parameters) != 1:
            raise ValueError(_URL_ERROR)
        video_id = video_parameters[0]
    elif parts.path.startswith("/shorts/"):
        if video_parameters:
            raise ValueError(_URL_ERROR)
        video_id = parts.path.removeprefix("/shorts/")
    else:
        raise ValueError(_URL_ERROR)
    if not _valid_id(video_id):
        raise ValueError(_URL_ERROR)
    return f"https://www.youtube.com/watch?v={video_id}"


def _provider_error(stderr: str) -> str:
    """Return fixed Korean messages; never leak provider text, paths or secrets."""
    message = stderr.lower()
    if "no module named" in message and "yt_dlp" in message:
        return "yt-dlp가 설치되지 않았습니다. 앱 설치를 다시 진행해 주세요."
    if "429" in message or "too many requests" in message:
        return "YouTube가 요청을 일시적으로 제한했습니다. 잠시 기다린 뒤 다시 시도해 주세요."
    if any(marker in message for marker in (
        "sign in", "login required", "not a bot", "age-restricted", "authentication required",
    )):
        return (
            "YouTube에서 로그인·연령 또는 자동 요청 확인을 요구해 조회하지 못했습니다. "
            "이 앱은 계정이나 쿠키를 사용하지 않습니다."
        )
    if any(marker in message for marker in (
        "private video", "video unavailable", "not available", "has been removed", "members-only",
    )):
        return "공개 영상 정보를 조회할 수 없습니다. 비공개·삭제·접근 제한 여부를 확인해 주세요."
    if any(marker in message for marker in (
        "timed out", "timeout", "unable to download", "connection", "network", "name resolution",
    )):
        return "YouTube에 연결하지 못했습니다. 네트워크 상태를 확인한 뒤 다시 시도해 주세요."
    return "YouTube 공개 정보 조회에 실패했습니다. 잠시 후 다시 시도해 주세요."


def _run_metadata(target: str, *, flat_limit: int | None = None) -> tuple[dict, bool]:
    # -I prevents user-site/PYTHONPATH import injection. -X utf8 works even with
    # isolated Python and a Windows console using a non-UTF-8 code page.
    command = [
        sys.executable, "-I", "-X", "utf8", "-m", "yt_dlp",
        "--ignore-config", "--no-config-locations", "--no-plugin-dirs",
        "--no-js-runtimes", "--no-remote-components",
        "--no-cookies", "--no-cookies-from-browser", "--no-cache-dir",
        "--no-exec", "--no-exec-before-download", "--no-mark-watched",
        "--skip-download", "--simulate", "--no-playlist", "--dump-single-json",
        "--no-write-info-json", "--no-write-subs", "--no-write-auto-subs", "--no-write-thumbnail",
        "--no-progress", "--color", "never", "--encoding", "utf-8",
        "--socket-timeout", "10", "--retries", "1", "--extractor-retries", "1",
        "--ignore-no-formats-error", "--extractor-args", "youtube:lang=ko;skip=dash,hls",
    ]
    if flat_limit is not None:
        # CLI --flat-playlist means in_playlist: the root remains a playlist
        # whose entries hold metadata. extract_flat=True at the wrong layer can
        # instead return only a search URL and masquerade as an empty search.
        command.extend(["--flat-playlist", "--playlist-end", str(flat_limit)])
    command.extend(["--", target])
    try:
        result = subprocess.run(
            command, shell=False, stdin=subprocess.DEVNULL, capture_output=True,
            text=True, encoding="utf-8", errors="replace", check=False,
            timeout=_TIMEOUT_SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if _WINDOWS else 0,
        )
    except subprocess.TimeoutExpired:
        # subprocess.run kills and reaps this process on timeout. Plugins and
        # JavaScript runtimes are disabled, so no executable children are needed.
        raise RuntimeError("YouTube 조회가 45초를 초과해 중단되었습니다. 잠시 후 다시 시도해 주세요.") from None
    except OSError:
        raise RuntimeError("메타데이터 조회 프로그램을 시작할 수 없습니다. 앱 설치 상태를 확인해 주세요.") from None
    if result.returncode != 0:
        raise RuntimeError(_provider_error(result.stderr or ""))
    if not result.stdout or len(result.stdout) > _MAX_RESPONSE_LENGTH:
        raise RuntimeError(_RESPONSE_ERROR)
    try:
        payload = json.loads(result.stdout)
    except (ValueError, RecursionError):
        raise RuntimeError(_RESPONSE_ERROR) from None
    if not isinstance(payload, dict):
        raise RuntimeError(_RESPONSE_ERROR)
    return payload, bool(result.stderr and result.stderr.strip())


def _text(value: object, limit: int) -> str | None:
    return value[:limit] if isinstance(value, str) and value.strip() else None


def _duration(value: object) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return None
    try:
        return value if math.isfinite(value) else None
    except OverflowError:
        return None


def _view_count(value: object) -> int | None:
    # bool is not a count; numeric strings and rounded human labels are not
    # independently parsed or promoted into observations by this adapter.
    return value if type(value) is int and value >= 0 else None


def _published_date(value: object) -> str | None:
    # Use an actual upload_date only. Do not derive dates from relative search
    # labels, release/stream dates, filesystem dates or this collection time.
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{8}", value):
        return None
    try:
        return date(int(value[:4]), int(value[4:6]), int(value[6:])).isoformat()
    except ValueError:
        return None


def _thumbnail(raw: dict) -> str | None:
    candidates = [raw.get("thumbnail")]
    thumbnails = raw.get("thumbnails")
    if isinstance(thumbnails, list):
        candidates.extend(entry.get("url") for entry in reversed(thumbnails) if isinstance(entry, dict))
    for candidate in candidates:
        if not _safe_url_text(candidate):
            continue
        try:
            parts = urlsplit(candidate)
        except ValueError:
            continue
        # No arbitrary Googleusercontent URLs, redirect endpoints, HTTP, ports
        # or credentials. Do not invent an image URL from the video ID.
        authority = parts.netloc.lower()
        trusted_host = (
            authority == "ytimg.com" or authority.endswith(".ytimg.com")
            or authority in {"img.youtube.com", "yt3.ggpht.com"}
        )
        if parts.scheme == "https" and trusted_host and parts.path and not (
            "@" in authority or ":" in authority
        ):
            return candidate
    return None


def _is_video(raw: object) -> bool:
    return (
        isinstance(raw, dict)
        and _valid_id(raw.get("id"))
        and raw.get("_type") in (None, "video", "url", "url_transparent")
        and raw.get("ie_key") in (None, "Youtube", "youtube")
    )


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _normalize_video(raw: dict, collected_at: str, warnings: list[str]) -> dict:
    description = raw.get("description")
    video = {
        "id": raw["id"],
        "url": f"https://www.youtube.com/watch?v={raw['id']}",
        "title": _text(raw.get("title"), 500),
        "channel": _text(raw.get("channel"), 200) or _text(raw.get("uploader"), 200),
        "thumbnail_url": _thumbnail(raw),
        "duration": _duration(raw.get("duration")),
        "view_count": _view_count(raw.get("view_count")),
        "published_at": _published_date(raw.get("upload_date")),
        "collected_at": collected_at,
        "platform": "youtube",
        "source": "youtube_public",
        "description": description[:_MAX_DESCRIPTION_LENGTH] if isinstance(description, str) else "",
        "warnings": list(warnings),
    }
    if any(video[key] is None for key in ("title", "channel", "duration", "view_count", "published_at")):
        video["warnings"].append("제공되지 않은 공개 항목은 비워 두었습니다. 누락된 값을 0이나 추정치로 채우지 않습니다.")
    if isinstance(description, str) and len(description) > _MAX_DESCRIPTION_LENGTH:
        video["warnings"].append("긴 영상 설명은 앞부분 4,000자만 표시합니다.")
    return video


def inspect_video(url: str) -> dict:
    """Fetch this exact public video's metadata, or raise a safe error."""
    canonical = normalize_youtube_url(url)
    expected_id = canonical.rsplit("=", 1)[1]
    payload, warned = _run_metadata(canonical)
    if not _is_video(payload) or payload["id"] != expected_id:
        raise RuntimeError(_RESPONSE_ERROR)
    warnings = [_REFERENCE_NOTICE]
    if warned:
        warnings.append(_PROVIDER_WARNING)
    return _normalize_video(payload, _utc_now(), warnings)


def search_videos(query: str, limit: int = 8, order: str = "relevance") -> list[dict]:
    """Retrieve at most twelve ytsearch candidates in one metadata-only process.

    ``date`` and ``views`` never change retrieval: stable sorting is applied to
    the returned subset, with unknown fields last. An explicitly empty entries
    list is a legitimate no-results response; missing/broken entries is an error.
    """
    if (
        not isinstance(query, str) or not query.strip()
        or len(query) > _MAX_QUERY_LENGTH or _has_controls(query)
    ):
        raise ValueError("검색어를 1~200자로 입력해 주세요. 제어 문자는 사용할 수 없습니다.")
    if type(limit) is not int or limit < 1:
        raise ValueError("검색 개수는 1 이상의 정수여야 합니다. 한 번에 최대 12개를 조회합니다.")
    if not isinstance(order, str) or order not in _ORDER_NOTICES:
        raise ValueError("정렬은 relevance·date·views 중 하나여야 합니다.")
    bounded_limit = min(limit, _MAX_RESULTS)
    payload, warned = _run_metadata(f"ytsearch{bounded_limit}:{query.strip()}", flat_limit=bounded_limit)
    entries = payload.get("entries")
    if not isinstance(entries, list):
        raise RuntimeError(_RESPONSE_ERROR)
    warnings = [
        SEARCH_NOTICE, _ORDER_NOTICES[order],
        "검색 결과의 조회수는 YouTube 표시값을 바탕으로 하며 반올림되거나 제공되지 않을 수 있습니다.",
        _REFERENCE_NOTICE,
    ]
    if warned:
        warnings.append(_PROVIDER_WARNING)
    collected_at = _utc_now()
    videos = []
    seen = set()
    discarded = False
    for raw in entries[:bounded_limit]:
        if not _is_video(raw) or raw["id"] in seen:
            discarded = True
            continue
        seen.add(raw["id"])
        videos.append(_normalize_video(raw, collected_at, warnings))
    if entries and not videos:
        raise RuntimeError("검색 응답에서 유효한 영상 후보를 확인하지 못했습니다. 다시 검색해 주세요.")
    if discarded:
        for video in videos:
            video["warnings"].append("중복되거나 유효한 영상 정보가 아닌 후보를 제외했습니다.")
    if order == "views":
        videos.sort(key=lambda video: (
            video["view_count"] is None,
            -video["view_count"] if video["view_count"] is not None else 0,
        ))
    elif order == "date":
        # ISO dates compare lexicographically; reverse still keeps equal-key
        # elements in the original retrieval order, including all unknown dates.
        videos.sort(key=lambda video: video["published_at"] or "", reverse=True)
    return videos

"""Actual local FFmpeg rendering and probing for Clip Workbench.

All subprocesses use argument arrays, bounded execution and local protocols.
Pillow supplies Unicode PNG overlays, so bundled FFmpeg need not have libass or
drawtext. Entered subtitles are explicitly estimated, not ASR. SAPI rows use
actual PCM durations. Originals are read-only and separately copied to drafts.
"""
from __future__ import annotations

import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from typing import Callable
import wave

from . import speech
from .media_text import (RENDER_FONTS, clean_text, font_path, prepare_visuals, strip_highlight,
                         save_caption_overlay, wrap_cue_text)

MAX_SECONDS = 180
WIDTH, HEIGHT, FPS = 720, 1280, 30
# 9:16 only. 720 remains the default; 1080 is an explicit per-job choice.
OUTPUT_SIZES = ((720, 1280), (1080, 1920))
MAX_CUES = 300
MAX_SEGMENTS = 8
MIN_SEGMENT_FRAMES = 15   # 0.5 s
CUE_TEXT_LIMIT = 120
# Deliberately exclude network/playlist/concat demuxers for uploaded input files.
_INPUT_FORMATS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpeg,mpegts,ogg,asf,flv,wav,mp3"
_INPUT_FLAGS = ["-protocol_whitelist", "file,pipe", "-format_whitelist", _INPUT_FORMATS]


def ffmpeg_executable() -> str:
    executable = shutil.which("ffmpeg")
    if executable:
        return executable
    try:
        import imageio_ffmpeg
        executable = imageio_ffmpeg.get_ffmpeg_exe()
        if Path(executable).is_file():
            return executable
    except (ImportError, OSError, RuntimeError):
        pass
    raise RuntimeError("FFmpeg 실행 파일이 없습니다. 프로그램의 설치를 확인해 주세요.")


def _ffprobe_executable() -> str | None:
    executable = shutil.which("ffprobe")
    if executable:
        return executable
    candidate = Path(ffmpeg_executable()).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
    return str(candidate) if candidate.is_file() else None


def _run(args: list[str], *, timeout: float, cwd: Path | None = None,
         error: str = "영상 처리에 실패했습니다.", check: bool = True) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=str(cwd) if cwd else None, timeout=timeout, shell=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("영상 처리 제한 시간이 초과되었습니다. 구간을 줄여 다시 시도해 주세요.") from None
    except OSError:
        raise RuntimeError(error) from None
    if check and result.returncode:
        # Native stderr often contains absolute private paths. Never expose it.
        raise RuntimeError(error) from None
    return result


def _local_file(path: Path) -> Path:
    try:
        resolved = Path(path).resolve(strict=True)
        if not resolved.is_file() or resolved.stat().st_size <= 0:
            raise ValueError("비어 있거나 사용할 수 없는 영상 파일입니다.")
        return resolved
    except (OSError, TypeError, RuntimeError):
        raise ValueError("영상 파일을 찾을 수 없습니다.") from None


def _finite_number(value: object, label: str, *, minimum: float = 0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label}은(는) 유효한 숫자여야 합니다.")
    number = float(value)
    if not math.isfinite(number) or number < minimum:
        raise ValueError(f"{label}은(는) {minimum:g} 이상의 유한한 숫자여야 합니다.")
    return number


def _positive_duration(*values) -> float:
    for value in values:
        try:
            number = float(value)
            if math.isfinite(number) and number > 0:
                return number
        except (TypeError, ValueError):
            pass
    raise ValueError("영상의 재생 길이를 확인할 수 없습니다.")


def _parse_ffmpeg_probe(stderr: str) -> dict:
    # Limit analysis to input stream diagnostics; '-i' without output never
    # encodes. Attached cover art is not accepted as a real video track.
    duration = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
    lines = [line for line in stderr.splitlines() if re.search(r"Stream #\d+:\d+.*Video:", line)
             and "attached pic" not in line.lower()]
    if not lines:
        raise ValueError("재생 가능한 비디오 트랙이 없는 파일입니다.")
    dimensions = re.search(r"(?:,|\s)(\d{2,6})x(\d{2,6})(?:[\s,\[]|$)", lines[0])
    if duration is None or dimensions is None:
        raise ValueError("영상의 길이 또는 해상도를 확인할 수 없습니다.")
    hours, minutes, seconds = duration.groups()
    width, height = map(int, dimensions.groups())
    rotation = re.search(r"rotation of\s+(-?\d+(?:\.\d+)?)\s+degrees", stderr)
    if rotation and abs(round(float(rotation[1]))) % 180 == 90:
        width, height = height, width
    return {"duration": _positive_duration(int(hours) * 3600 + int(minutes) * 60 + float(seconds)),
            "width": width, "height": height,
            "has_audio": bool(re.search(r"Stream #\d+:\d+.*Audio:", stderr))}


def probe_media(path: Path) -> dict:
    """Probe a real local video, using FFprobe or FFmpeg's input diagnostics."""
    source = _local_file(path)
    executable = _ffprobe_executable()
    if executable:
        result = _run([executable, "-v", "error", *_INPUT_FLAGS,
                       "-show_entries", "stream=codec_type,width,height,duration:stream_disposition=attached_pic:"
                       "stream_tags=rotate:stream_side_data=rotation:format=duration",
                       "-of", "json", str(source)],
                      timeout=30, check=False)
        if result.returncode:
            raise ValueError("지원되는 영상 형식이 아니거나 파일이 손상되었습니다.")
        try:
            data = json.loads(result.stdout)
            streams = data.get("streams", [])
            videos = [s for s in streams if s.get("codec_type") == "video"
                      and not s.get("disposition", {}).get("attached_pic")]
            if not videos:
                raise ValueError("재생 가능한 비디오 트랙이 없는 파일입니다.")
            video = videos[0]
            width, height = int(video["width"]), int(video["height"])
            rotation = float(video.get("tags", {}).get("rotate", 0))
            for side in video.get("side_data_list", []):
                if "rotation" in side:
                    rotation = float(side["rotation"])
            if abs(round(rotation)) % 180 == 90:
                width, height = height, width
            metadata = {"duration": _positive_duration(video.get("duration"), data.get("format", {}).get("duration")),
                        "width": width, "height": height,
                        "has_audio": any(s.get("codec_type") == "audio" for s in streams)}
        except (json.JSONDecodeError, KeyError, TypeError, OverflowError):
            raise ValueError("영상 정보를 읽을 수 없습니다.") from None
    else:
        result = _run([ffmpeg_executable(), "-hide_banner", "-nostdin", *_INPUT_FLAGS,
                       "-i", str(source)], timeout=30, check=False)
        metadata = _parse_ffmpeg_probe(result.stderr.decode("utf-8", errors="replace"))
    if metadata["width"] < 2 or metadata["height"] < 2 or max(metadata["width"], metadata["height"]) > 16384:
        raise ValueError("지원 범위를 벗어난 영상 해상도입니다.")
    return metadata


def probe_audio(path: Path) -> dict:
    """Probe an uploaded music file (no video track required)."""
    source = _local_file(path)
    executable = _ffprobe_executable()
    if executable:
        result = _run([executable, "-v", "error", *_INPUT_FLAGS, "-show_entries",
                       "stream=codec_type,duration:format=duration", "-of", "json", str(source)],
                      timeout=30, check=False)
        if result.returncode:
            raise ValueError("지원되는 음악 형식이 아니거나 파일이 손상되었습니다.")
        try:
            data = json.loads(result.stdout)
            audios = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
            if not audios:
                raise ValueError("재생 가능한 오디오 트랙이 없는 파일입니다.")
            duration = _positive_duration(audios[0].get("duration"), data.get("format", {}).get("duration"))
        except (json.JSONDecodeError, KeyError, TypeError, OverflowError):
            raise ValueError("음악 정보를 읽을 수 없습니다.") from None
    else:
        stderr = _run([ffmpeg_executable(), "-hide_banner", "-nostdin", *_INPUT_FLAGS, "-i", str(source)],
                      timeout=30, check=False).stderr.decode("utf-8", errors="replace")
        found = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
        if not found or not re.search(r"Stream #\d+:\d+.*Audio:", stderr):
            raise ValueError("재생 가능한 오디오 트랙이 없는 파일입니다.")
        hours, minutes, seconds = found.groups()
        duration = _positive_duration(int(hours) * 3600 + int(minutes) * 60 + float(seconds))
    if duration < 0.5:
        raise ValueError("배경음악은 0.5초 이상이어야 합니다.")
    return {"duration": duration, "width": 0, "height": 0, "has_audio": True, "kind": "audio"}


def _extract_music(music: Path, output: Path, opt: dict) -> None:
    """Background music for the selected range: looped when shorter, cut when longer,
    1.5 s fade-out at the end. Gain is applied in the mix (and on the draft track)."""
    duration = opt["duration"]
    fade = min(1.5, duration / 2)
    _run([ffmpeg_executable(), "-hide_banner", "-nostdin", "-v", "error", *_INPUT_FLAGS,
          "-stream_loop", "-1", "-i", str(music), "-map", "0:a:0", "-vn",
          "-af", f"asetpts=N/SR/TB,aresample=48000,apad=whole_dur={duration:.9f},"
                 f"afade=t=out:st={duration - fade:.6f}:d={fade:.6f}",
          "-t", f"{duration:.9f}", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", "-n", str(output)],
         timeout=max(60, duration * 3), error="배경음악을 처리할 수 없습니다.")


def _join_segments(source: Path, work: Path, segments: list[dict], has_audio: bool) -> tuple[Path, Path | None]:
    """Several ranges of one upload, joined in the user's order (no transitions).

    Each range is encoded on its own (bounded memory: one decoder at a time) to exactly its
    frame count at the 30 fps project rate, then the parts are joined by stream copy; the
    last part holds its final frame for a 1 s handle so the draft segment always fits.
    Sound is cut sample-exactly per range and joined as one WAV, so it never drifts.
    """
    parts = []
    for index, segment in enumerate(segments):
        frames = round((segment["end"] - segment["start"]) * FPS)
        last = index == len(segments) - 1
        part = work / f"segment-{index:02}.mp4"
        _run([ffmpeg_executable(), "-hide_banner", "-nostdin", "-v", "error", *_INPUT_FLAGS,
              "-ss", f"{segment['start']:.9f}", "-i", str(source), "-map", "0:v:0", "-an", "-sn", "-dn",
              "-vf", "scale=trunc(iw*sar/2)*2:ih,setsar=1,"
                     "scale=w='min(iw,1920)':h='min(ih,1920)':force_original_aspect_ratio=decrease:force_divisible_by=2,"
                     "fps=30,tpad=stop_mode=clone:stop_duration=2",
              "-frames:v", str(frames + (FPS if last else 0)), "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
              "-threads", "2", "-pix_fmt", "yuv420p", "-map_metadata", "-1", "-n", str(part)],
             timeout=max(120, frames / FPS * 20), error=f"{index + 1}번째 구간 영상을 만들지 못했습니다.")
        parts.append(part)
    listing = work / "segments.txt"
    listing.write_text("".join(f"file '{part.name}'\n" for part in parts), encoding="utf-8")
    joined = work / "joined-source.mp4"
    _run([ffmpeg_executable(), "-hide_banner", "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
          "-f", "concat", "-safe", "0", "-i", listing.name, "-c", "copy", "-movflags", "+faststart", "-n", joined.name],
         timeout=120, cwd=work, error="구간을 이어 붙이지 못했습니다.")
    for part in parts:
        part.unlink()
    listing.unlink()
    if not has_audio:
        return joined, None
    audio = work / "joined-audio.wav"
    with wave.open(str(audio), "wb") as output:
        output.setnchannels(2); output.setsampwidth(2); output.setframerate(48000)
        for index, segment in enumerate(segments):
            samples = round((segment["end"] - segment["start"]) * FPS) * (48000 // FPS)
            piece = work / f"segment-{index:02}.wav"
            _run([ffmpeg_executable(), "-hide_banner", "-nostdin", "-v", "error", *_INPUT_FLAGS,
                  "-ss", f"{segment['start']:.9f}", "-i", str(source), "-map", "0:a:0", "-vn",
                  "-af", f"aresample=48000,asetpts=N/SR/TB,apad,atrim=end_sample={samples}",
                  "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", "-n", str(piece)],
                 timeout=max(60, samples / 48000 * 3), error=f"{index + 1}번째 구간 소리를 처리하지 못했습니다.")
            with wave.open(str(piece), "rb") as part:
                data = part.readframes(part.getnframes())
            if len(data) != samples * 4:
                raise RuntimeError(f"{index + 1}번째 구간 소리 길이가 맞지 않습니다.")
            output.writeframes(data)
            piece.unlink()
    return joined, audio


def _volume_percent(value: object, label: str) -> int:
    if type(value) is not int or not 0 <= value <= 100:
        raise ValueError(f"{label}은(는) 0에서 100 사이의 정수여야 합니다.")
    return value


def _validated(options: dict, preset: dict, metadata: dict) -> tuple[dict, dict, list[str]]:
    if not isinstance(options, dict) or not isinstance(preset, dict):
        raise ValueError("영상 설정이 올바르지 않습니다.")
    opt = dict(options)
    opt["title"] = clean_text(opt.get("title", ""), 120, "제목")
    opt["script"] = clean_text(opt.get("script", ""), 6000, "대본")
    opt["project_name"] = clean_text(opt.get("project_name", "새 영상"), 100, "프로젝트 이름") or "새 영상"
    size = (opt.get("width", WIDTH), opt.get("height", HEIGHT))
    if (type(size[0]) is not int or type(size[1]) is not int or size not in OUTPUT_SIZES
            or type(opt.get("fps", FPS)) is not int or opt.get("fps", FPS) != FPS):
        raise ValueError("이 버전은 720×1280 또는 1080×1920, 30fps 출력만 지원합니다.")
    opt["width"], opt["height"], opt["fps"] = size[0], size[1], FPS
    if opt.get("tts_mode", "none") not in ("none", "windows", "gemini"):
        raise ValueError("음성 방식은 없음, Windows 로컬 음성 또는 저장된 Gemini 음성만 사용할 수 있습니다.")
    opt.setdefault("tts_mode", "none")
    opt.setdefault("mute_original", False)
    if type(opt["mute_original"]) is not bool:
        raise ValueError("원본 음소거 설정은 참 또는 거짓이어야 합니다.")
    if opt.get("voice_id") is not None:
        clean_text(opt["voice_id"], 2048, "음성 ID")
    opt["start"] = _finite_number(opt.get("start", 0), "시작 시간")
    end = metadata["duration"] if opt.get("end") is None else _finite_number(opt["end"], "종료 시간")
    warnings = []
    if end > metadata["duration"]:
        if end - metadata["duration"] > 0.1:
            raise ValueError("종료 시간이 원본 영상의 길이를 넘습니다.")
        end = metadata["duration"]
        warnings.append("파일의 실제 길이에 맞춰 종료 시간을 조정했습니다.")
    if opt.get("segments") is None:
        opt.pop("segments", None)
        duration = end - opt["start"]
        if duration <= 0:
            raise ValueError("종료 시간은 시작 시간보다 뒤여야 합니다.")
        if duration > MAX_SECONDS + 1e-7:
            raise ValueError("선택 구간은 최대 180초까지 사용할 수 있습니다.")
        # Never run a source range beyond the user's selected end; quantize down.
        frames = math.floor(duration * FPS + 1e-6)
        if frames < 3:
            raise ValueError("선택 구간은 최소 0.1초 이상이어야 합니다.")
        opt["duration"] = frames / FPS
        opt["end"] = opt["start"] + opt["duration"]
        opt["frames"] = frames
    else:
        value = opt["segments"]
        if not isinstance(value, list) or not 2 <= len(value) <= MAX_SEGMENTS:
            raise ValueError(f"이어 붙일 구간은 2개 이상 {MAX_SEGMENTS}개 이하여야 합니다.")
        segments, frames = [], 0
        for number, item in enumerate(value, 1):
            if not isinstance(item, dict) or set(item) != {"start", "end"}:
                raise ValueError("이어 붙일 구간의 형식이 올바르지 않습니다.")
            start = _finite_number(item["start"], f"{number}번째 구간 시작")
            stop = _finite_number(item["end"], f"{number}번째 구간 끝")
            if stop > metadata["duration"]:
                if stop - metadata["duration"] > 0.1:
                    raise ValueError(f"{number}번째 구간이 원본 영상 길이를 넘습니다.")
                stop = metadata["duration"]
            count = math.floor((stop - start) * FPS + 1e-6)
            if count < MIN_SEGMENT_FRAMES:
                raise ValueError(f"{number}번째 구간은 0.5초 이상이어야 합니다.")
            segments.append({"start": start, "end": start + count / FPS})
            frames += count
        if frames > MAX_SECONDS * FPS:
            raise ValueError("이어 붙인 구간의 합은 최대 180초까지 사용할 수 있습니다.")
        opt["segments"] = segments
        opt["start"] = segments[0]["start"]
        opt["duration"] = frames / FPS
        opt["end"] = opt["start"] + opt["duration"]
        opt["frames"] = frames
    if opt["tts_mode"] == "windows" and not opt["script"]:
        raise ValueError("Windows 음성 합성에 사용할 대본을 입력해 주세요.")
    if opt["tts_mode"] == "gemini" and not opt["script"]:
        raise ValueError("저장된 Gemini 음성에 해당하는 대본을 입력해 주세요.")
    for key in ("music_volume", "original_volume"):
        if opt.get(key) is None:
            opt.pop(key, None)
        else:
            _volume_percent(opt[key], "배경음악 음량" if key == "music_volume" else "원본 소리 음량")
    if opt.get("music_asset_id") is None:
        opt.pop("music_asset_id", None)
        if "_music_path" in opt or "music_volume" in opt:
            raise ValueError("배경음악 파일을 선택해 주세요.")
    elif "_music_path" not in opt:
        raise ValueError("배경음악 파일을 찾을 수 없습니다.")
    if opt.get("cues") is None:
        opt.pop("cues", None)
    else:
        if opt["tts_mode"] == "windows":
            raise ValueError("Windows 음성은 문장별 실제 길이로 자막을 맞춥니다. 직접 맞춘 자막 시간과 함께 쓸 수 없습니다.")
        opt["cues"] = manual_cues(opt["cues"], frames)
    style = dict(preset)
    for key in ("background", "title_color", "caption_color", "accent"):
        if not isinstance(style.get(key), str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", style[key]):
            raise ValueError("프리셋 색상은 #RRGGBB 형식이어야 합니다.")
    style["caption_y"] = _finite_number(style.get("caption_y"), "자막 위치", minimum=0.55)
    if style["caption_y"] > 0.92:
        raise ValueError("자막 위치는 0.55에서 0.92 사이여야 합니다.")
    if type(style.get("font_size")) is not int or not 24 <= style["font_size"] <= 64:
        raise ValueError("자막 크기는 24에서 64 사이의 정수여야 합니다.")
    if style.get("fit") not in ("contain", "cover"):
        raise ValueError("영상 맞춤 방식이 올바르지 않습니다.")
    for key, default, allowed in (
        ("caption_style", "box", ("box", "outline", "plain")),
        ("title_style", "banner", ("banner", "plain", "hidden")),
    ):
        value = style.get(key, default)
        if not isinstance(value, str) or value not in allowed:
            raise ValueError("제목 또는 자막 표시 방식이 올바르지 않습니다.")
        style[key] = value
    if style.get("highlight_color") is None:
        style.pop("highlight_color", None)
    elif not isinstance(style["highlight_color"], str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", style["highlight_color"]):
        raise ValueError("강조 단어 색은 #RRGGBB 형식이어야 합니다.")
    style["font"] = style.get("font", "gothic")
    if not isinstance(style["font"], str) or style["font"] not in RENDER_FONTS:
        raise ValueError("글꼴 선택이 올바르지 않습니다.")
    return opt, style, warnings


def manual_cues(value: object, frames: int) -> list[dict]:
    """Validate hand-timed captions against the frame-quantized output length.

    Times are seconds from the start of the selected range. They are the user's
    own values (typed or imported from an SRT), never speech recognition.
    """
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_CUES:
        raise ValueError(f"직접 맞춘 자막은 1줄 이상 {MAX_CUES}줄 이하여야 합니다.")
    cues = []
    cursor = 0
    for number, item in enumerate(value, 1):
        if not isinstance(item, dict) or set(item) != {"start", "end", "text"}:
            raise ValueError("자막 줄의 형식이 올바르지 않습니다.")
        text = clean_text(item["text"], CUE_TEXT_LIMIT, "자막 줄")
        text = "\n".join(" ".join(line.split()) for line in text.split("\n") if line.strip())
        if not text or text.count("\n") > 2:
            raise ValueError(f"{number}번째 자막은 내용이 있는 1~3행으로 입력해 주세요.")
        start = _finite_number(item["start"], "자막 시작 시간")
        end = _finite_number(item["end"], "자막 종료 시간")
        first, last = round(start * FPS), round(end * FPS)
        if first < cursor - 1:
            raise ValueError(f"{number}번째 자막이 앞 자막과 겹칩니다. 시작 시간을 확인해 주세요.")
        if last > frames + 3:
            raise ValueError(f"{number}번째 자막이 선택 구간보다 깁니다. 종료 시간을 확인해 주세요.")
        first, last = max(first, cursor), min(last, frames)
        if last - first < 2:
            raise ValueError(f"{number}번째 자막의 표시 시간이 너무 짧습니다. 종료 시간을 늘려 주세요.")
        cues.append({"text": text, "start": first / FPS, "end": last / FPS})
        cursor = last
    return cues


def _estimated_cues(lines: list[str], frames: int) -> list[dict]:
    if not lines:
        return []
    if len(lines) * 2 > frames:
        raise ValueError("선택 구간에 비해 대본이 너무 깁니다. 대본을 줄이거나 구간을 늘려 주세요.")
    weights = [max(1, len(line)) for line in lines]
    available = frames - 2 * len(lines)
    total = sum(weights)
    cursor = 0
    accumulated = 0
    cues = []
    for index, (line, weight) in enumerate(zip(lines, weights)):
        accumulated += weight
        boundary = 2 * (index + 1) + round(available * accumulated / total)
        cues.append({"text": line, "start": cursor / FPS, "end": boundary / FPS})
        cursor = boundary
    return cues


def _saved_narration(opt: dict, work: Path) -> tuple[Path, float]:
    """Revalidate the server-bound immutable WAV, then own a render-local copy.

    The API has already checked workspace ownership and exact script/voice/tempo.
    Read once so validation, checksum and the copied audio use identical bytes;
    never invoke a provider or re-open the private source after checking it.
    """
    private_path = opt.get("_tts_audio_path")
    expected_hash = opt.get("_tts_audio_sha256")
    if (not isinstance(private_path, (str, Path)) or not private_path
            or not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash)):
        raise ValueError("검증된 저장 음성이 없습니다. 음성 미리보기를 다시 확인해 주세요.")
    # A separate read ceiling protects the renderer even if the file changes
    # after submit. The shared validator applies the precise format/duration caps.
    limit = 64 * 1024 * 1024
    try:
        path = Path(private_path)
        if not path.is_file() or path.stat().st_size > limit:
            raise ValueError("저장 음성 파일을 사용할 수 없습니다.")
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
        if len(data) > limit or hashlib.sha256(data).hexdigest() != expected_hash:
            raise ValueError("저장 음성 파일이 변경되었습니다. 음성 미리보기를 다시 확인해 주세요.")
    except OSError:
        raise ValueError("저장 음성 파일을 읽을 수 없습니다. 음성 미리보기를 다시 확인해 주세요.") from None
    from .tts_service import validate_wav

    try:
        canonical, duration = validate_wav(data)
    except (ValueError, RuntimeError, OSError, EOFError, wave.Error):
        raise ValueError("저장 음성이 올바른 WAV 형식이 아닙니다.") from None
    if duration > opt["duration"]:
        raise ValueError("저장 음성이 선택 구간보다 깁니다. 대본을 줄이거나 구간을 늘려 주세요.")
    narration = work / "narration.wav"
    narration.write_bytes(canonical)
    return narration, duration


def _srt_timestamp(seconds: float) -> str:
    value = round(seconds * 1000)
    hours, remainder = divmod(value, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, milliseconds = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{milliseconds:03}"


def _write_srt(path: Path, cues: list[dict]) -> None:
    blocks = [f"{index}\n{_srt_timestamp(cue['start'])} --> {_srt_timestamp(cue['end'])}\n"
              f"{html.escape(cue['text'], quote=False)}\n" for index, cue in enumerate(cues, 1)]
    path.write_text("\n".join(blocks), encoding="utf-8-sig")


def _sha256(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def _concat_pcm(rows: list[dict], output: Path) -> None:
    with wave.open(str(output), "wb") as target:
        params = None
        for row in rows:
            with wave.open(str(row["path"]), "rb") as source:
                shape = (source.getnchannels(), source.getsampwidth(), source.getframerate())
                if params is None:
                    params = shape
                    target.setnchannels(shape[0])
                    target.setsampwidth(shape[1])
                    target.setframerate(shape[2])
                elif shape != params:
                    raise RuntimeError("합성한 문장별 음성 형식이 일치하지 않습니다.")
                while chunk := source.readframes(65536):
                    target.writeframes(chunk)


def _overlay_sequence(work: Path, cues: list[dict], visuals: dict, style: dict, duration: float,
                      width: int = WIDTH, height: int = HEIGHT) -> Path:
    timeline = []
    cursor = 0.0
    for cue in cues:
        if cue["start"] > cursor + 1e-7:
            timeline.append(("", cue["start"] - cursor))
        timeline.append((cue["text"], cue["end"] - cue["start"]))
        cursor = cue["end"]
    if cursor < duration - 1e-7:
        timeline.append(("", duration - cursor))
    if not timeline:
        timeline = [("", duration)]
    entries = ["ffconcat version 1.0"]
    for index, (text, length) in enumerate(timeline):
        filename = f"overlay-{index:04}.png"
        save_caption_overlay(work / filename, text, visuals, style, width, height)
        # Names are generated ASCII tokens, never filenames/text from a user.
        entries += [f"file '{filename}'", "option framerate 30", f"duration {length:.9f}"]
    # Concat needs the last image repeated for its final duration to be honored.
    entries += [f"file 'overlay-{len(timeline) - 1:04}.png'", "option framerate 30"]
    path = work / "overlays.ffconcat"
    path.write_text("\n".join(entries) + "\n", encoding="ascii")
    return path


def _extract_original_audio(source: Path, output: Path, opt: dict) -> None:
    # Count time by samples before padding/trimming. Audio that starts late or has timestamp
    # gaps (joined clips, some phone/screen recordings) otherwise reaches "-t" by timestamp with
    # fewer samples than the range, and the shorter WAV cannot fill the draft's audio segment.
    # Gap-free audio is unaffected (same samples as before).
    _run([ffmpeg_executable(), "-hide_banner", "-nostdin", "-v", "error", *_INPUT_FLAGS,
          "-ss", f"{opt['start']:.9f}", "-i", str(source), "-map", "0:a:0", "-vn",
          "-af", f"asetpts=N/SR/TB,apad=whole_dur={opt['duration']:.9f}", "-t", f"{opt['duration']:.9f}",
          "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", "-n", str(output)],
         timeout=max(60, opt["duration"] * 3), error="원본 오디오를 처리할 수 없습니다.")


def _extract_source_range(source: Path, output: Path, opt: dict) -> None:
    """Editable copy of only the selected range for the CapCut draft (video only).

    The draft used to carry a byte copy of the whole upload, so the job folder held the
    entire source even for a 10 s range and large uploads could never fit the per-job
    budget. The range is re-encoded once, frame-accurately from the range start, capped at
    1920 px on the long side (the largest output) and at the 30 fps project rate, with the
    last frame held for a short handle so the draft segment always fits inside the material.
    Original sound stays in the separate original-audio track exactly as before.
    """
    _run([ffmpeg_executable(), "-hide_banner", "-nostdin", "-v", "error", *_INPUT_FLAGS,
          "-ss", f"{opt['start']:.9f}", "-i", str(source), "-map", "0:v:0", "-an", "-sn", "-dn",
          "-vf", "scale=trunc(iw*sar/2)*2:ih,setsar=1,"
                 "scale=w='min(iw,1920)':h='min(ih,1920)':force_original_aspect_ratio=decrease:force_divisible_by=2,"
                 "fps=30,tpad=stop_mode=clone:stop_duration=1",
          "-t", f"{opt['duration'] + 0.5:.9f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
          "-threads", "2", "-pix_fmt", "yuv420p", "-map_metadata", "-1", "-movflags", "+faststart",
          "-n", str(output)],
         timeout=max(120, opt["duration"] * 20), error="편집용 구간 영상을 만들지 못했습니다.")


def _encode(source: Path, output: Path, overlays: Path, original_audio: Path | None,
            narration: Path | None, opt: dict, style: dict, original_volume: float,
            music: Path | None = None, music_volume: float = 0.0) -> None:
    executable = ffmpeg_executable()
    # Output -threads does not bound input decoders. Auto-threaded H264/PNG
    # inputs can prevent x264 initialization inside the web worker's 2 GiB
    # address-space limit; keep each decoder bounded without raising limits.
    args = [executable, "-hide_banner", "-nostdin", "-v", "error", "-filter_complex_threads", "1",
            *_INPUT_FLAGS, "-ss", f"{opt['start']:.9f}", "-threads", "2", "-i", str(source),
            "-protocol_whitelist", "file,pipe", "-f", "concat", "-safe", "0", "-threads", "2", "-i", overlays.name]
    audio_inputs = []
    next_input = 2
    if original_audio is not None and original_volume > 0:
        args += ["-threads", "2", "-i", str(original_audio)]
        audio_inputs.append((next_input, original_volume))
        next_input += 1
    if narration is not None:
        args += ["-threads", "2", "-i", str(narration)]
        audio_inputs.append((next_input, 1.0))
        next_input += 1
    if music is not None and music_volume > 0:
        args += ["-threads", "2", "-i", str(music)]
        audio_inputs.append((next_input, music_volume))
        next_input += 1
    if not audio_inputs:
        args += ["-f", "lavfi", "-threads", "2", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
        audio_inputs.append((next_input, 1.0))
    width, height = opt.get("width", WIDTH), opt.get("height", HEIGHT)
    if style["fit"] == "contain":
        fit = (f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
               f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={style['background']}")
    else:
        fit = (f"scale={width}:{height}:force_original_aspect_ratio=increase:force_divisible_by=2,"
               f"crop={width}:{height}")
    filters = [f"[0:v:0]setpts=PTS-STARTPTS,scale=trunc(iw*sar/2)*2:ih,setsar=1,{fit},fps={FPS}[base]",
               "[1:v:0]setpts=PTS-STARTPTS,format=rgba,fps=30[caption]",
               "[base][caption]overlay=0:0:eof_action=repeat:format=auto,format=yuv420p[v]"]
    for index, (input_index, volume) in enumerate(audio_inputs):
        filters.append(f"[{input_index}:a:0]asetpts=PTS-STARTPTS,aresample=48000,"
                       f"aformat=sample_fmts=fltp:channel_layouts=stereo,volume={volume:.6f},"
                       f"apad=whole_dur={opt['duration']:.9f}[a{index}]")
    if len(audio_inputs) == 1:
        audio_map = "[a0]"
    else:
        filters.append("".join(f"[a{index}]" for index in range(len(audio_inputs)))
                       + f"amix=inputs={len(audio_inputs)}:duration=longest:dropout_transition=0:normalize=0,"
                       "alimiter=level_in=1:level_out=1:limit=0.97:level=0:latency=1[a]")
        audio_map = "[a]"
    args += ["-filter_complex", ";".join(filters), "-map", "[v]", "-map", audio_map,
             "-t", f"{opt['duration']:.9f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "22" if width == WIDTH else "23", "-threads", "2", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "160k",
             "-ar", "48000", "-ac", "2", "-map_metadata", "-1", "-movflags", "+faststart", "-n", str(output)]
    _run(args, timeout=max(180, opt["duration"] * 30), cwd=overlays.parent,
         error="MP4 렌더링에 실패했습니다. 파일 형식과 FFmpeg 설치를 확인해 주세요.")


def render_project(source_path: Path, output_dir: Path, options: dict, preset: dict,
                   progress: Callable[[int, str], None] | None = None) -> dict:
    """Render, fully decode, and export an editable draft; publish only on success."""
    def report(value: int, message: str) -> None:
        if progress:
            progress(value, message)

    report(5, "원본 영상 확인")
    source = _local_file(source_path)
    metadata = probe_media(source)
    opt, style, warnings = _validated(options, preset, metadata)
    try:
        destination = Path(output_dir).resolve()
        destination.mkdir(parents=True, exist_ok=True)
        if any(destination.iterdir()):
            raise ValueError("출력 폴더가 비어 있지 않습니다. 새 프로젝트로 만들어 주세요.")
    except OSError:
        raise RuntimeError("출력 폴더를 준비할 수 없습니다.") from None
    source_hash = _sha256(source)
    from .capcut import export_project

    with tempfile.TemporaryDirectory(prefix=".render-", dir=destination) as temporary:
        work = Path(temporary)
        report(15, "제목과 자막 준비")
        width, height = opt["width"], opt["height"]
        manual = opt.pop("cues", None)
        visuals = prepare_visuals(work, opt["title"], opt["script"], style, width, height,
                                  extra_text="\n".join(cue["text"] for cue in manual or []))
        if visuals["font_warning"]:
            warnings.append(visuals["font_warning"])
        if manual:
            manual = [{**cue, "text": wrap_cue_text(cue["text"], visuals["caption_font"], visuals["wrap_width"])}
                      for cue in manual]
        rows = []
        narration = None
        timing_mode = "none"
        if opt["tts_mode"] == "windows":
            report(24, "Windows 로컬 음성 합성 및 길이 측정")
            rows = speech.synthesize_lines(visuals["lines"], work / "speech", opt.get("voice_id"))
            cursor = 0.0
            cues = []
            for row in rows:
                length = _positive_duration(row["duration"])
                row["start"] = cursor
                cues.append({"text": row["text"], "start": cursor, "end": cursor + length})
                cursor += length
            if cursor > opt["duration"] + 1e-6:
                raise ValueError("합성 음성이 선택 구간보다 깁니다. 대본을 줄이거나 구간을 늘려 주세요.")
            narration = work / "narration.wav"
            _concat_pcm(rows, narration)
            timing_mode = "tts_measured"
        elif opt["tts_mode"] == "gemini":
            report(24, "저장된 Gemini 음성 확인 및 길이 측정")
            narration, speech_duration = _saved_narration(opt, work)
            rows = [{"text": opt["script"], "path": narration,
                     "duration": speech_duration, "start": 0.0}]
            speech_frames = math.floor(speech_duration * FPS)
            if manual:
                cues = manual
                timing_mode = "manual"
                warnings.append("자막 시간은 자막 편집기의 값입니다(직접 입력·SRT·음성 인식 결과를 확인한 값). 렌더 중에 말소리에 다시 맞추지 않습니다.")
            else:
                cues = _estimated_cues(visuals["lines"], speech_frames)
                # Frame-derived relative weights, scaled to the actual WAV end,
                # not to the longer video end. These are NOT alignment timestamps.
                if cues:
                    scale = speech_duration / (speech_frames / FPS)
                    cues = [{**cue, "start": cue["start"] * scale, "end": cue["end"] * scale}
                            for cue in cues]
                    cues[-1]["end"] = speech_duration
                timing_mode = "estimated"
                warnings.append("Gemini 자막 시간은 측정한 전체 음성 길이에 대본을 배분한 추정값입니다. "
                                "단어별 음성 정렬이나 음성 인식 결과가 아닙니다.")
            if any(cue["end"] - cue["start"] < 0.8 for cue in cues):
                warnings.append("짧게 표시되는 자막이 있습니다. 읽기 편하도록 대본 또는 구간을 조정해 주세요.")
        elif manual:
            cues = manual
            timing_mode = "manual"
            warnings.append("자막 시간은 자막 편집기의 값입니다(직접 입력·SRT·음성 인식 결과를 확인한 값). 렌더 중에 말소리에 다시 맞추지 않습니다.")
            if any(cue["end"] - cue["start"] < 0.8 for cue in cues):
                warnings.append("짧게 표시되는 자막이 있습니다. 읽기 편하도록 대본 또는 구간을 조정해 주세요.")
        else:
            cues = _estimated_cues(visuals["lines"], opt["frames"])
            if cues:
                timing_mode = "estimated"
                warnings.append("자막 시간은 입력 대본을 구간에 배분한 추정값입니다. 원본 음성 인식 결과가 아닙니다.")
                if any(cue["end"] - cue["start"] < 0.8 for cue in cues):
                    warnings.append("짧게 표시되는 자막이 있습니다. 읽기 편하도록 대본 또는 구간을 조정해 주세요.")
        # Private source paths/hashes are consumed above; downstream encoding,
        # export adapters and receipts must never receive these internal fields.
        music_source = Path(opt["_music_path"]) if opt.get("_music_path") else None
        opt = {key: value for key, value in opt.items() if not key.startswith(("_tts_", "_music_"))}
        overlays = _overlay_sequence(work, cues, visuals, style, opt["duration"], width, height)
        if style.get("highlight_color"):
            # Markers only colour the burned-in captions; every text output stays plain.
            cues = [{**cue, "text": strip_highlight(cue["text"])} for cue in cues]
        _write_srt(work / "subtitles.srt", cues)
        segments = opt.get("segments")
        media_source, receipt_range, joined_audio = source, (opt["start"], opt["end"]), None
        if segments:
            report(30, "여러 구간 이어 붙이기")
            media_source, joined_audio = _join_segments(source, work, segments, metadata["has_audio"])
            # From here on the joined clip is the source and the timeline starts at 0.
            opt = {**opt, "start": 0.0, "end": opt["duration"]}
        original_audio = work / "original-audio.wav" if metadata["has_audio"] else None
        if original_audio:
            report(35, "원본 오디오 분리")
            if joined_audio is not None:
                os.replace(joined_audio, original_audio)
            else:
                _extract_original_audio(source, original_audio, opt)
        original_volume = (0.0 if opt["mute_original"] else opt["original_volume"] / 100 if "original_volume" in opt
                           else (0.18 if rows else 1.0))
        music_audio, music_volume = None, 0.0
        if music_source is not None:
            report(40, "배경음악 준비")
            music_audio = work / "music.wav"
            _extract_music(music_source, music_audio, opt)
            music_volume = opt.get("music_volume", 30) / 100
        if rows and not opt["mute_original"] and original_audio:
            warnings.append("Gemini 음성 사용 시 원본 오디오는 18%로 낮추고 저장 음성과 혼합합니다."
                            if opt["tts_mode"] == "gemini" else
                            "로컬 음성 사용 시 원본 오디오는 18%로 낮추고 합성 음성과 혼합합니다.")
        report(45, "세로 MP4 렌더링")
        # The draft's range clip is independent of the MP4; encode both at once (2 threads each).
        # Joined ranges already are the draft clip (video only, 30 fps, with a handle).
        range_clip = media_source if segments else work / "range-source.mp4"
        range_pool = None if segments else ThreadPoolExecutor(max_workers=1)
        pending_range = range_pool.submit(_extract_source_range, source, range_clip, opt) if range_pool else None
        try:
            _encode(media_source, work / "video.mp4", overlays, original_audio, narration, opt, style, original_volume,
                    music_audio, music_volume)
            report(78, "생성 영상 전체 디코드 검증")
            output_metadata = probe_media(work / "video.mp4")
            if ((output_metadata["width"], output_metadata["height"]) != (width, height)
                    or abs(output_metadata["duration"] - opt["duration"]) > 0.08):
                raise RuntimeError("생성 영상의 길이 또는 해상도 검증에 실패했습니다.")
            _run([ffmpeg_executable(), "-nostdin", "-v", "error", "-xerror", "-i", str(work / "video.mp4"),
                  "-f", "null", "-"], timeout=max(90, opt["duration"] * 8), error="생성 영상 디코드 검증에 실패했습니다.")
            # A small list thumbnail of the finished video. Optional: a failed
            # thumbnail never fails or alters the verified render.
            try:
                _run([ffmpeg_executable(), "-hide_banner", "-nostdin", "-v", "error",
                      "-ss", f"{min(1.0, opt['duration'] / 2):.3f}", "-i", str(work / "video.mp4"),
                      "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "4", "-n", str(work / "poster.jpg")],
                     timeout=30, error="미리보기 이미지를 만들지 못했습니다.")
            except RuntimeError:
                (work / "poster.jpg").unlink(missing_ok=True)
        except BaseException:
            if range_pool:
                range_pool.shutdown(wait=True)   # never leave the range encode writing into a folder being removed
            raise
        report(84, "편집용 구간 영상 준비")
        if range_pool:
            try:
                pending_range.result()
            finally:
                range_pool.shutdown(wait=True)
        range_info = probe_media(range_clip)
        if range_info["duration"] + 1e-6 < opt["duration"]:
            raise RuntimeError("편집용 구간 영상이 선택 구간보다 짧습니다.")
        report(88, "편집 가능한 CapCut 트랙 내보내기")
        exported = export_project(
            range_clip, work / "capcut", options=opt, preset=style, source_info=range_info, source_start=0.0, move_inputs=True,
            cues=cues, visuals=visuals, original_audio=original_audio, speech_rows=rows,
            original_volume=original_volume, timing_mode=timing_mode,
            music_audio=music_audio, music_volume=music_volume,
        )
        warnings.extend(exported["warnings"])
        if _sha256(source) != source_hash:
            raise RuntimeError("작업 중 원본 파일이 변경되어 결과를 저장하지 않았습니다.")
        receipt = {"source_sha256": source_hash, "source_info": metadata,
                   "duration": opt["duration"], "width": width, "height": height, "fps": FPS,
                   "start": receipt_range[0], "end": receipt_range[1], "timing_mode": timing_mode,
                   **({"segments": segments} if segments else {}),
                   "cues": cues, "font_name": visuals["font_name"],
                   "audio_policy": {"original_gain": original_volume if original_audio else 0,
                                    "tts_gain": 1.0 if rows else 0, "silence_when_absent": True,
                                    **({"music_gain": music_volume} if music_audio else {})},
                   "windows_capcut_open_verified": False, "warnings": warnings}
        (work / "render-info.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
        outputs = ["video.mp4", "subtitles.srt", "capcut", "render-info.json"]
        has_poster = (work / "poster.jpg").is_file() and (work / "poster.jpg").stat().st_size > 0
        if has_poster:
            outputs.append("poster.jpg")
        for name in outputs:
            if (destination / name).exists():
                raise RuntimeError("출력 파일 충돌이 발생해 저장을 중단했습니다.")
        for name in outputs:
            (work / name).rename(destination / name)
    report(100, "영상과 편집용 프로젝트 생성 완료")
    return {"video_file": "video.mp4", "subtitles_file": "subtitles.srt", "duration": opt["duration"],
            "width": width, "height": height, "timing_mode": timing_mode,
            "capcut_folder": "capcut", "warnings": warnings,
            "poster_file": "poster.jpg" if has_poster else None}


def generate_demo_source(path: Path) -> None:
    """Create an original 6-second moving synthetic test video and sine audio."""
    from PIL import Image, ImageDraw, ImageFont

    target = Path(path).resolve()
    if target.exists():
        raise ValueError("기존 예제 파일은 덮어쓰지 않습니다.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".demo-", dir=target.parent) as temporary:
        work = Path(temporary)
        overlay = Image.new("RGBA", (960, 540), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        draw.rounded_rectangle((58, 140, 902, 370), radius=24, fill=(12, 20, 36, 235))
        font = ImageFont.truetype(str(font_path("기능 확인용 예제")), 46)
        small = ImageFont.truetype(str(font_path()), 26)
        draw.text((480, 210), "기능 확인용 예제", font=font, fill="white", anchor="mm")
        draw.text((480, 280), "ORIGINAL SYNTHETIC DEMO · LOCAL ONLY", font=small, fill="#A6C7F0", anchor="mm")
        draw.text((480, 328), "움직이는 합성 화면 + 테스트 음", font=small, fill="white", anchor="mm")
        overlay.save(work / "label.png")
        result = work / "demo.mp4"
        _run([ffmpeg_executable(), "-hide_banner", "-nostdin", "-v", "error", "-filter_complex_threads", "1",
              "-f", "lavfi", "-i", "testsrc2=size=960x540:rate=30:duration=6",
              "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=6",
              "-loop", "1", "-i", "label.png",
              "-filter_complex", "[0:v][2:v]overlay=0:0:shortest=1[v]", "-map", "[v]", "-map", "1:a:0",
              "-t", "6", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-threads", "2",
              "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
              "-metadata", "title=Original synthetic test material - Clip Workbench", "-n", str(result)],
             timeout=180, cwd=work, error="기능 확인용 예제 영상을 만들지 못했습니다.")
        probe_media(result)
        try:
            with target.open("xb") as output, result.open("rb") as source:
                shutil.copyfileobj(source, output)
        except FileExistsError:
            raise ValueError("기존 예제 파일은 덮어쓰지 않습니다.") from None

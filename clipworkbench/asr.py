"""Explicit, local speech-to-text for caption timing (owner-approved 2026-11-17).

Nothing runs automatically: the user presses a button, the selected range's sound is cut to a
16 kHz mono WAV inside the workspace's temporary folder, and a separate interpreter
(`<ASR home>/venv/bin/python`, faster-whisper with an int8 Whisper model on the CPU) turns it
into timed text. The result is returned as ordinary hand-editable caption lines; the user
reviews them and nothing is stored until a video is made. No provider, no network, no
upload of audio. When the ASR home is not installed the feature reports itself unavailable.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import threading
import wave
from pathlib import Path

ASR_HOME = Path(os.environ.get("CLIP_WORKBENCH_ASR_HOME", "/nonexistent/clip-workbench-asr"))
MODEL_NAME = "small"
MAX_LINE = 18          # characters per caption line for vertical video
MAX_CUE_SECONDS = 4.5
MIN_CUE_SECONDS = 0.5
PAUSE_SPLIT = 0.6      # a silence this long starts a new caption
# One recognition at a time per process: the service's memory/CPU limits are shared with renders.
_LOCK = threading.Lock()


def busy() -> bool:
    return _LOCK.locked()


def paths() -> tuple[Path, Path]:
    return ASR_HOME / "venv" / "bin" / "python", ASR_HOME / "models" / MODEL_NAME


def status() -> dict:
    python, model = paths()
    ready = python.is_file() and (model / "model.bin").is_file()
    return {"ready": ready, "model": f"Whisper {MODEL_NAME} (faster-whisper, CPU)" if ready else None}


def _extract(source: Path, output: Path, ranges: list[tuple[float, float]]) -> float:
    from .media import _INPUT_FLAGS, _run, ffmpeg_executable
    total = 0
    with wave.open(str(output), "wb") as joined:
        joined.setnchannels(1); joined.setsampwidth(2); joined.setframerate(16000)
        for index, (start, end) in enumerate(ranges):
            samples = round((end - start) * 16000)
            piece = output.with_name(f"{output.stem}-{index:02}.wav")
            _run([ffmpeg_executable(), "-hide_banner", "-nostdin", "-v", "error", *_INPUT_FLAGS,
                  "-ss", f"{start:.9f}", "-i", str(source), "-map", "0:a:0", "-vn",
                  "-af", f"aresample=16000,asetpts=N/SR/TB,apad,atrim=end_sample={samples}",
                  "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-n", str(piece)],
                 timeout=max(60, (end - start) * 3), error="말소리를 분리하지 못했습니다.")
            try:
                with wave.open(str(piece), "rb") as part:
                    joined.writeframes(part.readframes(part.getnframes()))
            finally:
                piece.unlink(missing_ok=True)
            total += samples
    return total / 16000


def _lines(words: list[dict]) -> list[dict]:
    """Group recognised words into short caption lines (pauses, punctuation, length)."""
    cues, current = [], []

    def flush():
        if current:
            text = "".join(word["text"] for word in current).strip()
            text = re.sub(r"\s+", " ", text)
            if text:
                cues.append({"start": current[0]["start"], "end": current[-1]["end"], "text": text})
        current.clear()

    for word in words:
        # A token without a leading space continues the previous word ("$1" + ",745."); never split it.
        if current and word["text"][:1].isspace():
            text = "".join(item["text"] for item in current).strip()
            gap = word["start"] - current[-1]["end"]
            too_long = len(text) + len(word["text"].strip()) + 1 > MAX_LINE or word["end"] - current[0]["start"] > MAX_CUE_SECONDS
            if gap >= PAUSE_SPLIT or too_long or re.search(r"[.?!。？！,]$", text):
                flush()
        current.append(word)
    flush()
    return cues


def cues_from_result(result: dict, total: float) -> list[dict]:
    words = []
    for segment in result.get("segments", []):
        seg_words = segment.get("words") or []
        if not seg_words and segment.get("text"):
            seg_words = [{"start": segment["start"], "end": segment["end"], "text": " " + segment["text"]}]
        words.extend(word for word in seg_words if isinstance(word.get("text"), str))
    cues = []
    for cue in _lines(words):
        start = max(0.0, min(float(cue["start"]), total))
        end = max(0.0, min(float(cue["end"]), total))
        if cues and start < cues[-1]["end"]:
            start = cues[-1]["end"]
        if end - start < MIN_CUE_SECONDS:
            end = min(total, start + MIN_CUE_SECONDS)
        if end - start < 0.1:
            continue
        # Frame-aligned (30 fps) and within the editor's rules.
        start, end = math.ceil(start * 30 - 1e-6) / 30, math.floor(end * 30 + 1e-6) / 30
        if cues and start < cues[-1]["end"]:
            start = cues[-1]["end"]
        if end - start >= 0.1:
            cues.append({"start": round(start, 3), "end": round(end, 3), "text": cue["text"][:120]})
    return cues[:300]


def transcribe(source: Path, ranges: list[tuple[float, float]], workdir: Path) -> dict:
    python, model = paths()
    if not status()["ready"]:
        raise RuntimeError("이 서버에는 음성 인식이 설치되어 있지 않습니다.")
    if not _LOCK.acquire(timeout=1):
        raise BlockingIOError("다른 음성 인식이 진행 중입니다. 잠시 후 다시 시도해 주세요.")
    try:
        workdir.mkdir(parents=True, exist_ok=True)
        audio = workdir / "asr-input.wav"
        try:
            total = _extract(source, audio, ranges)
            worker = Path(__file__).with_name("asr_worker.py")
            request = {"audio": str(audio), "model": str(model), "language": "ko", "threads": 2}
            env = {"PATH": "/usr/bin:/bin", "HOME": str(workdir), "HF_HUB_OFFLINE": "1", "OMP_NUM_THREADS": "2",
                   "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
            done = subprocess.run([str(python), "-I", "-B", str(worker)], input=json.dumps(request).encode(),
                                  capture_output=True, timeout=max(120, total * 4), env=env, check=False)
            if done.returncode != 0:
                raise RuntimeError("음성 인식을 완료하지 못했습니다.")
            result = json.loads(done.stdout.decode("utf-8"))
        except subprocess.TimeoutExpired:
            raise RuntimeError("음성 인식 시간이 너무 오래 걸렸습니다. 구간을 줄여 다시 시도해 주세요.") from None
        finally:
            audio.unlink(missing_ok=True)
        cues = cues_from_result(result, total)
        return {"cues": cues, "model": status()["model"], "duration": total,
                "notice": "음성 인식 결과입니다. 틀린 글자나 시간이 있을 수 있으니 확인해 주세요."
                          if cues else "알아들을 수 있는 말소리를 찾지 못했습니다."}
    finally:
        _LOCK.release()

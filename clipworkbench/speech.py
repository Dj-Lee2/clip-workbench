"""Installed Windows SAPI voices; no network or cloud speech provider.

User text and voice IDs travel only in a UTF-8 JSON request file. The fixed
PowerShell helper uses System.Speech.Synthesis.SpeechSynthesizer.Speak(string),
not SSML, and writes one PCM WAV per input line. Durations are measured from
validated WAV frames, never estimated from text or trusted from the helper.

API reference:
https://learn.microsoft.com/en-us/dotnet/api/system.speech.synthesis.speechsynthesizer
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid
import wave

_LIST_TIMEOUT = 30
_SYNTHESIS_TIMEOUT = 240
_MAX_TEXT_CHARACTERS = 6000
_MAX_RESPONSE_BYTES = 1024 * 1024

_ERRORS = {
    "unavailable": "Windows 음성 합성 기능을 실행할 수 없습니다.",
    "no_voice": "사용 가능한 Windows 음성이 없습니다. 음성을 설치해 주세요.",
    "invalid_voice": "선택한 Windows 음성을 사용할 수 없습니다.",
    "synthesis_failed": "Windows 음성 합성에 실패했습니다.",
    "empty_output": "음성 합성 결과가 비어 있습니다.",
}
_PROTOCOL_ERROR = "Windows 음성 합성 응답을 확인할 수 없습니다."
_AUDIO_ERROR = "생성된 음성 파일이 올바른 PCM WAV가 아닙니다."
_STORAGE_ERROR = "음성 파일을 저장할 수 없습니다."

# Constant source: NEVER interpolate input, paths, or voice IDs into this script.
# Windows PowerShell 5.1 uses the installed .NET Framework System.Speech assembly.
_POWERSHELL_SCRIPT = r'''param(
    [Parameter(Mandatory = $true)][string]$RequestPath,
    [Parameter(Mandatory = $true)][string]$ResultPath
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-StrictMode -Version Latest
$utf8 = [System.Text.UTF8Encoding]::new($false)
$synth = $null
$failure = 'unavailable'
$exitCode = 1
try {
    $request = [System.IO.File]::ReadAllText($RequestPath, $utf8) | ConvertFrom-Json
    Add-Type -AssemblyName System.Speech
    $synth = [System.Speech.Synthesis.SpeechSynthesizer]::new()
    $installed = @($synth.GetInstalledVoices() | Where-Object { $_.Enabled })
    $failure = 'synthesis_failed'
    if ($request.mode -eq 'list') {
        $rows = @($installed | ForEach-Object {
            @{
                id = [string]$_.VoiceInfo.Id
                name = [string]$_.VoiceInfo.Name
                language = [string]$_.VoiceInfo.Culture.Name
            }
        })
        $result = @{ ok = $true; voices = $rows }
    } elseif ($request.mode -eq 'synthesize') {
        if ($installed.Count -eq 0) {
            $failure = 'no_voice'
            throw 'no_voice'
        }
        $chosen = $null
        if ($null -ne $request.voice_id) {
            foreach ($voice in $installed) {
                if ([string]::Equals([string]$voice.VoiceInfo.Id,
                        [string]$request.voice_id, [System.StringComparison]::Ordinal)) {
                    $chosen = $voice
                    break
                }
            }
            if ($null -eq $chosen) {
                $failure = 'invalid_voice'
                throw 'invalid_voice'
            }
        } else {
            foreach ($voice in $installed) {
                if ([string]::Equals([string]$voice.VoiceInfo.Id,
                        [string]$synth.Voice.Id, [System.StringComparison]::Ordinal)) {
                    $chosen = $voice
                    break
                }
            }
            if ($null -eq $chosen) { $chosen = $installed[0] }
        }
        $failure = 'invalid_voice'
        $synth.SelectVoice([string]$chosen.VoiceInfo.Name)
        # SelectVoice uses a name substring, so verify the exact chosen token.
        if (-not [string]::Equals([string]$synth.Voice.Id,
                [string]$chosen.VoiceInfo.Id, [System.StringComparison]::Ordinal)) {
            throw 'invalid_voice'
        }
        $failure = 'synthesis_failed'
        $format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
            24000,
            [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
            [System.Speech.AudioFormat.AudioChannel]::Mono
        )
        $count = 0
        foreach ($line in @($request.lines)) {
            $synth.SetOutputToWaveFile([string]$line.path, $format)
            try {
                $synth.Speak([string]$line.text)
            } finally {
                $synth.SetOutputToNull()
            }
            if (-not [System.IO.File]::Exists([string]$line.path)) {
                $failure = 'empty_output'
                throw 'empty_output'
            }
            $count++
        }
        $result = @{ ok = $true; count = $count }
    } else {
        throw 'invalid_mode'
    }
    $exitCode = 0
} catch {
    # Never return exception text: native errors can contain private local paths.
    $result = @{ ok = $false; error = $failure }
} finally {
    if ($null -ne $synth) {
        try { $synth.Dispose() } catch { }
    }
}
try {
    $json = ConvertTo-Json -InputObject $result -Depth 6 -Compress
    [System.IO.File]::WriteAllText($ResultPath, $json, $utf8)
} catch {
    exit 1
}
exit $exitCode
'''


def _is_windows() -> bool:
    return sys.platform == "win32"


def _powershell_executable() -> str:
    # Do not search the working directory or PATH for an arbitrary executable.
    root = os.environ.get("SystemRoot") or os.environ.get("WINDIR")
    if root:
        executable = Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        try:
            if executable.is_file():
                return str(executable)
        except OSError:
            pass
    raise RuntimeError(_ERRORS["unavailable"])


def _run_powershell(request: dict, directory: Path, timeout: int) -> dict:
    request_path = directory / "request.json"
    result_path = directory / "response.json"
    try:
        executable = _powershell_executable()
        # Requests use explicit UTF-8, independently of the console code page.
        request_path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
        # Execute a fixed command, not user-supplied code; do not change the
        # machine or process execution policy. Request paths are data in env.
        command = "& {\n" + _POWERSHELL_SCRIPT + "\n} -RequestPath $env:CWB_SPEECH_REQUEST -ResultPath $env:CWB_SPEECH_RESULT"
        environment = dict(os.environ, CWB_SPEECH_REQUEST=str(request_path), CWB_SPEECH_RESULT=str(result_path))
        completed = subprocess.run(
            [
                executable, "-NoLogo", "-NoProfile", "-NonInteractive",
                "-WindowStyle", "Hidden", "-Command", command,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=str(directory),
            env=environment,
            shell=False,
            check=False,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("Windows 음성 합성 시간이 초과되었습니다.") from None
    except (OSError, ValueError, UnicodeError):
        raise RuntimeError(_ERRORS["unavailable"]) from None

    try:
        if result_path.stat().st_size > _MAX_RESPONSE_BYTES:
            raise RuntimeError(_PROTOCOL_ERROR)
        response = json.loads(result_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, UnicodeError, RecursionError):
        raise RuntimeError(_PROTOCOL_ERROR) from None
    if not isinstance(response, dict):
        raise RuntimeError(_PROTOCOL_ERROR)
    if response.get("ok") is False:
        code = response.get("error")
        message = _ERRORS.get(code, _ERRORS["synthesis_failed"]) if isinstance(code, str) else _PROTOCOL_ERROR
        raise RuntimeError(message)
    if completed.returncode != 0 or response.get("ok") is not True:
        raise RuntimeError(_ERRORS["synthesis_failed"])
    return response


def list_voices() -> list[dict[str, str]]:
    """Return enabled installed SAPI voices, or [] on a non-Windows host.

    IDs are the exact VoiceInfo.Id tokens; synthesize_lines maps the selected ID
    to its installed VoiceInfo.Name, as required by SelectVoice. A Windows
    provider failure raises a safe RuntimeError, rather than hiding an error as
    a successful empty inventory.
    """
    if not _is_windows():
        return []
    try:
        with tempfile.TemporaryDirectory(prefix="clipworkbench-voices-", ignore_cleanup_errors=True) as work:
            response = _run_powershell({"mode": "list"}, Path(work), _LIST_TIMEOUT)
    except OSError:
        raise RuntimeError(_ERRORS["unavailable"]) from None
    voices = response.get("voices")
    if not isinstance(voices, list):
        raise RuntimeError(_PROTOCOL_ERROR)
    result = []
    for voice in voices:
        if not isinstance(voice, dict) or any(
            not _valid_string(voice.get(key))
            for key in ("id", "name", "language")
        ):
            raise RuntimeError(_PROTOCOL_ERROR)
        result.append({key: voice[key] for key in ("id", "name", "language")})
    return result


def _pcm_duration(path: Path) -> float:
    """Count actual PCM data and reject missing, empty or truncated WAV files."""
    try:
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(_ERRORS["empty_output"])
        with wave.open(str(path), "rb") as audio:
            frames = audio.getnframes()
            rate = audio.getframerate()
            frame_size = audio.getnchannels() * audio.getsampwidth()
            if audio.getcomptype() != "NONE" or rate <= 0 or frame_size <= 0:
                raise RuntimeError(_AUDIO_ERROR)
            if frames <= 0:
                raise RuntimeError(_ERRORS["empty_output"])
            actual_bytes = 0
            while chunk := audio.readframes(65536):
                actual_bytes += len(chunk)
            if actual_bytes != frames * frame_size:
                raise RuntimeError(_AUDIO_ERROR)
            return float(actual_bytes / frame_size / rate)
    except (OSError, EOFError, ValueError, wave.Error):
        raise RuntimeError(_AUDIO_ERROR) from None


def _valid_string(value: object) -> bool:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeError:
        return False
    return True


def synthesize_lines(
    lines: list[str], output_dir: Path, voice_id: str | None = None,
) -> list[dict]:
    """Synthesize each nonempty line locally and return text/path/duration rows.

    The text is preserved exactly, including Korean, quotes and markup-like
    strings. Each path is an absolute Path to a unique PCM WAV. All files are
    validated before publishing; a failed batch removes only its own files.
    No enabled voice, invalid voice, timeout, or malformed output is a Korean
    RuntimeError. Invalid input text/IDs are a Korean ValueError. Native SAPI
    execution requires Windows; there is intentionally no fallback provider.
    """
    if not _is_windows():
        raise RuntimeError("Windows에서만 로컬 음성 합성을 사용할 수 있습니다.")
    if not isinstance(lines, list) or not lines or any(not _valid_string(line) for line in lines):
        raise ValueError("비어 있지 않은 문장 목록을 입력해 주세요.")
    if sum(len(line) for line in lines) > _MAX_TEXT_CHARACTERS:
        raise ValueError("음성 합성 대본은 6,000자 이내로 입력해 주세요.")
    if voice_id is not None and not _valid_string(voice_id):
        raise ValueError("올바른 Windows 음성을 선택해 주세요.")

    try:
        destination = Path(output_dir).resolve()
    except (OSError, ValueError, TypeError, RuntimeError):
        raise RuntimeError(_STORAGE_ERROR) from None

    created: list[Path] = []
    succeeded = False
    try:
        destination.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".tts-", dir=destination, ignore_cleanup_errors=True) as work:
            directory = Path(work)
            sources = [directory / f"line-{index:04d}.wav" for index in range(len(lines))]
            response = _run_powershell(
                {
                    "mode": "synthesize",
                    "voice_id": voice_id,
                    "lines": [{"text": text, "path": str(path)} for text, path in zip(lines, sources)],
                },
                directory,
                _SYNTHESIS_TIMEOUT,
            )
            if type(response.get("count")) is not int or response["count"] != len(lines):
                raise RuntimeError(_PROTOCOL_ERROR)
            durations = [_pcm_duration(path) for path in sources]
            batch_id = uuid.uuid4().hex
            result = []
            for index, (text, source, duration) in enumerate(zip(lines, sources, durations)):
                target = destination / f"tts-{batch_id}-{index:04d}.wav"
                # Exclusive creation never overwrites an earlier batch, even if
                # IDs collide. Track only files this invocation actually owns.
                with target.open("xb") as output:
                    created.append(target)
                    with source.open("rb") as input_file:
                        shutil.copyfileobj(input_file, output)
                result.append({"text": text, "path": target, "duration": duration})
        succeeded = True
        return result
    except (OSError, ValueError, TypeError):
        raise RuntimeError(_STORAGE_ERROR) from None
    finally:
        if not succeeded:
            for path in created:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

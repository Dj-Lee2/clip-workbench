"""Speech-to-text worker for explicit user requests (run with the separate ASR interpreter).

Standalone on purpose: it imports only the standard library and faster-whisper, runs in its
own Python environment (never the web runtime), reads one JSON request on stdin and prints one
JSON result on stdout. The audio never leaves the server and no network access is used.
"""
import json
import os
import sys


def main() -> int:
    request = json.loads(sys.stdin.read())
    os.environ["HF_HUB_OFFLINE"] = "1"
    from faster_whisper import WhisperModel

    model = WhisperModel(request["model"], device="cpu", compute_type="int8",
                         cpu_threads=int(request.get("threads", 2)), num_workers=1)
    # The caller always provides 16 kHz mono 16-bit PCM; decode it here (no media library needed).
    import wave
    import numpy
    with wave.open(request["audio"], "rb") as audio:
        if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (16000, 1, 2):
            raise ValueError("expected 16 kHz mono 16-bit PCM")
        samples = numpy.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2").astype(numpy.float32) / 32768.0
    segments, info = model.transcribe(samples, language=request.get("language", "ko"),
                                      beam_size=5, vad_filter=True, word_timestamps=True,
                                      condition_on_previous_text=False)
    rows = []
    for segment in segments:
        words = [{"start": float(word.start), "end": float(word.end), "text": word.word}
                 for word in (segment.words or []) if word.word.strip()]
        rows.append({"start": float(segment.start), "end": float(segment.end), "text": segment.text.strip(), "words": words})
    json.dump({"language": info.language, "duration": float(info.duration), "segments": rows}, sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())

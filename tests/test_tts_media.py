"""Saved narration integration using synthetic PCM, never a speech provider."""
from __future__ import annotations

import array
import hashlib
import json
import math
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave
import zipfile

from clipworkbench import capcut, media, speech

PRESET = {
    "background": "#17243A", "title_color": "#FFFFFF", "caption_color": "#FFFFFF",
    "accent": "#8DB7E9", "caption_y": 0.82, "font_size": 42, "fit": "contain",
}
OPTIONS = {
    "title": "Saved narration", "script": "First caption.\nSecond caption.",
    "start": 0, "end": 1.5, "mute_original": True, "tts_mode": "gemini",
    "voice_id": "Despina", "tts_tempo": 1.0, "project_name": "Synthetic saved narration",
}


def make_wav(path: Path, duration: float = 1.11) -> bytes:
    rate = 24000
    samples = array.array("h", (round(6000 * math.sin(2 * math.pi * 880 * n / rate))
                               for n in range(round(rate * duration))))
    if sys.byteorder != "little":
        samples.byteswap()
    with wave.open(str(path), "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(rate)
        target.writeframes(samples.tobytes())
    return path.read_bytes()


def run(args):
    return subprocess.run(args, check=True, capture_output=True, timeout=180)


def amplitude(path: Path, frequency: int, start: float = 0.1, duration: float = 0.7) -> float:
    pcm = run([media.ffmpeg_executable(), "-v", "error", "-ss", str(start), "-i", str(path),
               "-map", "0:a:0", "-t", str(duration), "-f", "s16le", "-ac", "1", "-ar", "8000", "pipe:1"]).stdout
    samples = array.array("h", pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    real = sum(x * math.cos(2 * math.pi * frequency * n / 8000) for n, x in enumerate(samples))
    imag = sum(x * math.sin(2 * math.pi * frequency * n / 8000) for n, x in enumerate(samples))
    return 2 * math.hypot(real, imag) / len(samples)


class SavedNarrationIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="saved-tts-media-")
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        cls.source = cls.root / "source.mp4"
        run([media.ffmpeg_executable(), "-v", "error", "-f", "lavfi", "-i",
             "color=c=blue:s=320x180:r=30:d=2", "-f", "lavfi", "-i",
             "sine=frequency=440:sample_rate=48000:duration=2", "-t", "2", "-c:v", "libx264",
             "-threads", "2", "-pix_fmt", "yuv420p", "-c:a", "aac", str(cls.source)])
        cls.private = cls.root / "private-narration.wav"
        cls.wav = make_wav(cls.private)
        cls.options = {**OPTIONS, "_tts_audio_path": str(cls.private),
                       "_tts_audio_sha256": hashlib.sha256(cls.wav).hexdigest(),
                       "_tts_internal_future": "must-not-be-exported"}
        cls.exports = []
        original_export = capcut.export_project

        def export(*args, **kwargs):
            cls.exports.append(dict(kwargs["options"]))
            return original_export(*args, **kwargs)

        cls.output = cls.root / "muted"
        cls.mixed = cls.root / "mixed"
        with patch.object(capcut, "export_project", side_effect=export), \
                patch.object(speech, "synthesize_lines", side_effect=AssertionError("render synthesized speech")), \
                patch.object(socket, "create_connection", side_effect=AssertionError("render used network")):
            cls.result = media.render_project(cls.source, cls.output, cls.options, PRESET)
            media.render_project(cls.source, cls.mixed, {**cls.options, "mute_original": False}, PRESET)

    def test_actual_aac_has_saved_narration_and_respects_mute_mix(self):
        for output in (self.output, self.mixed):
            video = output / "video.mp4"
            self.assertGreater(amplitude(video, 880), 3000)
            self.assertLess(amplitude(video, 880, start=1.25, duration=0.2), 30)
            self.assertAlmostEqual(media.probe_media(video)["duration"], 1.5, delta=0.04)
            run([media.ffmpeg_executable(), "-v", "error", "-xerror", "-i", str(video), "-f", "null", "-"])
        self.assertLess(amplitude(self.output / "video.mp4", 440), 30)
        self.assertGreater(amplitude(self.mixed / "video.mp4", 440), 300)
        self.assertEqual(self.private.read_bytes(), self.wav)

    def test_estimated_captions_end_at_measured_narration_not_video(self):
        receipt = json.loads((self.output / "render-info.json").read_text())
        self.assertEqual(receipt["timing_mode"], "estimated")
        self.assertEqual(self.result["timing_mode"], "estimated")
        self.assertEqual(len(receipt["cues"]), 2)
        self.assertAlmostEqual(receipt["cues"][0]["start"], 0)
        self.assertAlmostEqual(receipt["cues"][-1]["end"], 1.11)
        self.assertLess(receipt["cues"][-1]["end"], receipt["duration"])
        self.assertTrue(any("추정" in warning and "Gemini" in warning for warning in receipt["warnings"]))
        self.assertEqual(receipt["audio_policy"]["tts_gain"], 1)
        self.assertEqual(receipt["audio_policy"]["original_gain"], 0)
        mixed = json.loads((self.mixed / "render-info.json").read_text())
        self.assertEqual(mixed["audio_policy"]["original_gain"], 0.18)

    def test_one_whole_narration_resource_survives_zip_and_relocation(self):
        project = self.output / "capcut"
        self.assertTrue(capcut.validate_project(project)["valid"])
        draft = json.loads((project / "draft_content.json").read_text())
        track = next(t for t in draft["tracks"] if t["name"] == "Gemini 음성 (전체 대본)")
        self.assertEqual(len(track["segments"]), 1)
        segment = track["segments"][0]
        self.assertEqual(segment["target_timerange"], {"start": 0, "duration": 1110000})
        material = next(a for a in draft["materials"]["audios"] if a["id"] == segment["material_id"])
        self.assertEqual(material["path"], "media/narration.wav")
        self.assertEqual((project / material["path"]).read_bytes(), self.wav)
        archive = shutil.make_archive(str(self.root / "portable"), "zip", project)
        with zipfile.ZipFile(archive) as bundle:
            self.assertEqual(bundle.read("media/narration.wav"), self.wav)
        copied = self.root / "relocated"
        shutil.copytree(project, copied)
        self.assertTrue(capcut.relocate_project(copied)["valid"])
        self.assertEqual((copied / "media/narration.wav").read_bytes(), self.wav)

    def test_no_internal_options_or_private_paths_exported(self):
        for options in self.exports:
            self.assertFalse(any(key.startswith("_tts_") for key in options))
        for path in self.output.rglob("*"):
            if path.suffix in (".json", ".txt", ".srt"):
                text = path.read_text(encoding="utf-8-sig")
                self.assertNotIn(str(self.private), text)
                self.assertNotIn("_tts_", text)
                self.assertNotIn("must-not-be-exported", text)

    def test_rejects_audio_longer_than_quantized_video_without_output(self):
        # 1.11 < selected 1.12, but 33 video frames are only 1.1 seconds.
        target = self.root / "overlong"
        with patch.object(media, "_encode") as encode, self.assertRaisesRegex(ValueError, "음성.*구간"):
            media.render_project(self.source, target, {**self.options, "end": 1.12}, PRESET)
        encode.assert_not_called()
        self.assertFalse((target / "video.mp4").exists())
        self.assertFalse((target / "capcut").exists())

    def test_missing_changed_invalid_and_unbound_audio_fail_closed(self):
        invalid = self.root / "invalid.wav"
        invalid.write_bytes(b"not a WAV")
        cases = [
            {"_tts_audio_path": None},
            {"_tts_audio_path": str(self.root / "missing-private.wav")},
            {"_tts_audio_sha256": "0" * 64},
            {"_tts_audio_sha256": None},
            {"_tts_audio_path": str(invalid), "_tts_audio_sha256": hashlib.sha256(invalid.read_bytes()).hexdigest()},
            {"script": ""},
        ]
        for index, change in enumerate(cases):
            with self.subTest(change=change), patch.object(media, "_encode") as encode:
                target = self.root / f"rejected-{index}"
                with self.assertRaises(ValueError) as caught:
                    media.render_project(self.source, target, {**self.options, **change}, PRESET)
                encode.assert_not_called()
                self.assertNotIn(str(self.root), str(caught.exception))
                self.assertFalse((target / "video.mp4").exists())


if __name__ == "__main__":
    unittest.main()

"""Real-media regressions. No network, fake video, or Windows success claims.

Run: .venv/bin/python -m unittest discover -s tests -p test_media.py -v
Generated outputs are retained under CLIP_TEST_FIXTURES/media-verified/ when
set, or tests/fixtures/media-verified/ for a writable developer checkout.
"""
from __future__ import annotations

import array
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid
import wave

from clipworkbench import capcut, media, speech

FIXTURES = Path(os.environ['CLIP_TEST_FIXTURES']) if os.environ.get('CLIP_TEST_FIXTURES') else Path(__file__).resolve().parent / "fixtures"
PRESET = {
    "id": "media-test", "name": "직접 만든 검증 스타일", "description": "기능 검증용",
    "background": "#17243A", "title_color": "#FFFFFF", "caption_color": "#FFFFFF",
    "accent": "#8DB7E9", "caption_y": 0.82, "font_size": 42, "fit": "contain",
}
OPTIONS = {
    "title": "기능 확인용 예제: '한글' 100% {text}",
    "script": "첫 번째 한글 자막입니다.\n둘째 줄 <b>원문</b> & Unicode Ω.",
    "start": 0.0, "end": 6.0, "mute_original": False, "tts_mode": "none",
    "voice_id": None, "project_name": "직접 만든 검증 프로젝트", "width": 720,
    "height": 1280, "fps": 30,
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(args: list[str], **kwargs):
    return subprocess.run(args, check=True, capture_output=True, timeout=180, **kwargs)


def pcm_rms(path: Path) -> float:
    result = command([media.ffmpeg_executable(), "-hide_banner", "-v", "error", "-i", str(path),
                      "-map", "0:a:0", "-t", "1", "-f", "s16le", "-ac", "1", "-ar", "8000", "pipe:1"])
    samples = array.array("h", result.stdout)
    if sys.byteorder != "little":
        samples.byteswap()
    return math.sqrt(sum(x * x for x in samples) / len(samples))


class MediaIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        FIXTURES.mkdir(exist_ok=True)
        cls.root = FIXTURES / "media-verified" / uuid.uuid4().hex
        cls.root.mkdir(parents=True)
        cls.source = cls.root / "원본 'quoted' 100% [demo].mp4"
        media.generate_demo_source(cls.source)
        cls.original_hash = digest(cls.source)
        cls.output = cls.root / "완성 'quotes' [100%]"
        cls.progress = []
        cls.result = media.render_project(cls.source, cls.output, OPTIONS, PRESET,
                                         lambda value, message: cls.progress.append((value, message)))
        cls.muted_output = cls.root / "mute-cover"
        cls.muted = media.render_project(cls.source, cls.muted_output,
                                        {**OPTIONS, "script": "", "title": "", "start": 1.0,
                                         "end": 2.2, "mute_original": True},
                                        {**PRESET, "fit": "cover"})
        (FIXTURES / "media-verified" / "latest.json").write_text(
            json.dumps({"root": str(cls.root), "source": str(cls.source),
                        "output": str(cls.output), "muted_output": str(cls.muted_output)},
                       ensure_ascii=False, indent=2), encoding="utf-8")

    def test_demo_original_source_and_decode(self):
        data = media.probe_media(self.source)
        self.assertAlmostEqual(data["duration"], 6, delta=0.05)
        self.assertTrue(data["has_audio"])
        self.assertEqual(digest(self.source), self.original_hash)
        command([media.ffmpeg_executable(), "-v", "error", "-i", str(self.source), "-f", "null", "-"])
        with self.assertRaises((ValueError, RuntimeError)):
            media.generate_demo_source(self.source)
        self.assertEqual(digest(self.source), self.original_hash)

    def test_output_h264_aac_portrait_and_full_decode(self):
        output = self.output / "video.mp4"
        data = media.probe_media(output)
        self.assertEqual((data["width"], data["height"]), (720, 1280))
        self.assertAlmostEqual(data["duration"], 6.0, delta=0.04)
        self.assertTrue(data["has_audio"])
        command([media.ffmpeg_executable(), "-v", "error", "-i", str(output), "-f", "null", "-"])
        if shutil.which("ffprobe"):
            details = json.loads(command([shutil.which("ffprobe"), "-v", "error", "-show_streams",
                                          "-of", "json", str(output)]).stdout)
            video = next(s for s in details["streams"] if s["codec_type"] == "video")
            audio = next(s for s in details["streams"] if s["codec_type"] == "audio")
            self.assertEqual(video["codec_name"], "h264")
            self.assertEqual(video["pix_fmt"], "yuv420p")
            self.assertEqual(video["avg_frame_rate"], "30/1")
            self.assertEqual(audio["codec_name"], "aac")

    def test_real_ffmpeg_stderr_probe_fallback(self):
        with patch.object(media, "_ffprobe_executable", return_value=None):
            data = media.probe_media(self.source)
        self.assertAlmostEqual(data["duration"], 6, delta=0.05)
        self.assertEqual((data["width"], data["height"]), (960, 540))
        self.assertTrue(data["has_audio"])

    def test_subtitles_utf8_escaped_and_estimated(self):
        srt = (self.output / "subtitles.srt").read_text(encoding="utf-8-sig")
        self.assertIn("한글", srt)
        self.assertIn("&lt;b&gt;", srt)
        self.assertIn("&amp;", srt)
        self.assertIn("Ω", srt)
        self.assertNotIn("<b>", srt)
        self.assertEqual(self.result["timing_mode"], "estimated")
        self.assertTrue(any("추정" in item for item in self.result["warnings"]))
        self.assertEqual(self.result["video_file"], "video.mp4")
        self.assertEqual(self.result["capcut_folder"], "capcut")
        self.assertEqual(self.muted["timing_mode"], "none")
        self.assertEqual((self.muted_output / "subtitles.srt").read_text(encoding="utf-8-sig"), "")

    def test_preserve_audio_and_explicit_muting(self):
        self.assertGreater(pcm_rms(self.output / "video.mp4"), 100)
        self.assertLess(pcm_rms(self.muted_output / "video.mp4"), 2)
        self.assertAlmostEqual(media.probe_media(self.muted_output / "video.mp4")["duration"], 1.2, delta=0.04)
        draft = json.loads((self.muted_output / "capcut" / "draft_content.json").read_text("utf-8"))
        track = next(t for t in draft["tracks"] if t["name"] == "원본 오디오")
        self.assertEqual(track["segments"][0]["volume"], 0.0)

    def test_capcut_graph_tracks_are_not_flattened(self):
        project = self.output / "capcut"
        validation = capcut.validate_project(project)
        self.assertTrue(validation["valid"])
        draft = json.loads((project / "draft_content.json").read_text("utf-8"))
        meta = json.loads((project / "draft_meta_info.json").read_text("utf-8"))
        self.assertEqual(meta["draft_id"], draft["id"])
        self.assertEqual(draft["duration"], 6_000_000)
        self.assertEqual(meta["tm_duration"], draft["duration"])
        self.assertEqual(draft["canvas_config"]["width"], 720)
        self.assertGreaterEqual(len(draft["tracks"]), 5)
        source_material = next(v for v in draft["materials"]["videos"] if v["type"] == "video")
        self.assertNotEqual(source_material["path"], "video.mp4")
        # The draft carries only the selected range (re-encoded, video only), trimmed from 0.
        self.assertNotEqual(digest(project / source_material["path"]), self.original_hash)
        source_track = next(t for t in draft["tracks"] if t["name"] == "원본 영상")
        self.assertEqual(source_track["segments"][0]["source_timerange"], {"start": 0, "duration": 6_000_000})
        self.assertGreaterEqual(source_material["duration"], 6_000_000)
        self.assertFalse(media.probe_media(project / source_material["path"])["has_audio"])
        self.assertTrue(any(v["type"] == "photo" for v in draft["materials"]["videos"]))
        texts = [json.loads(t["content"])["text"] for t in draft["materials"]["texts"]]
        self.assertTrue(any("한글" in t for t in texts))
        self.assertTrue(any("<b>" in t for t in texts))
        for rows in draft["materials"].values():
            for item in rows:
                if item.get("path"):
                    self.assertFalse(Path(item["path"]).is_absolute())
                    self.assertTrue((project / item["path"]).is_file())
        import pycapcut
        loaded = pycapcut.ScriptFile.load_template(str(project / "draft_content.json"))
        self.assertEqual(loaded.duration, draft["duration"])

    def test_relocate_after_copy_and_move_is_idempotent(self):
        with tempfile.TemporaryDirectory(dir=FIXTURES, prefix="relocate-") as temp:
            copied = Path(temp) / "복사한 프로젝트"
            shutil.copytree(self.output / "capcut", copied)
            before_id = json.loads((copied / "draft_content.json").read_text("utf-8"))["id"]
            capcut.relocate_project(copied)
            self.assertTrue(capcut.validate_project(copied)["valid"])
            data = json.loads((copied / "draft_content.json").read_text("utf-8"))
            self.assertNotEqual(data["id"], before_id)
            installed_id = data["id"]
            paths = [m["path"] for items in data["materials"].values() for m in items if m.get("path")]
            self.assertTrue(all(Path(p).is_absolute() and Path(p).is_file() for p in paths))
            moved = Path(temp) / "다시 이동"
            copied.rename(moved)
            capcut.relocate_project(moved)
            capcut.relocate_project(moved)
            self.assertTrue(capcut.validate_project(moved)["valid"])
            meta = json.loads((moved / "draft_meta_info.json").read_text("utf-8"))
            self.assertEqual(Path(meta["draft_fold_path"]), moved.resolve())
            self.assertEqual(meta["draft_id"], installed_id)

    def test_relocation_rejects_traversal_without_write(self):
        with tempfile.TemporaryDirectory(dir=FIXTURES, prefix="bad-manifest-") as temp:
            copied = Path(temp) / "bad"
            shutil.copytree(self.output / "capcut", copied)
            manifest_path = copied / "clipworkbench_manifest.json"
            manifest = json.loads(manifest_path.read_text("utf-8"))
            manifest["resources"][0]["path"] = "../outside.mp4"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            before = digest(copied / "draft_content.json")
            with self.assertRaises(ValueError):
                capcut.relocate_project(copied)
            self.assertEqual(digest(copied / "draft_content.json"), before)

    def test_no_existing_output_overwrite(self):
        before = digest(self.output / "video.mp4")
        with self.assertRaises((ValueError, RuntimeError)):
            media.render_project(self.source, self.output, OPTIONS, PRESET)
        self.assertEqual(before, digest(self.output / "video.mp4"))

    def test_progress_and_receipt(self):
        self.assertGreaterEqual(len(self.progress), 4)
        self.assertEqual(self.progress[-1][0], 100)
        values = [p[0] for p in self.progress]
        self.assertEqual(values, sorted(values))
        receipt = json.loads((self.output / "render-info.json").read_text("utf-8"))
        self.assertEqual(receipt["source_sha256"], self.original_hash)
        self.assertFalse(receipt["windows_capcut_open_verified"])

    def test_input_validation_before_expensive_work(self):
        cases = [{"start": float("nan")}, {"end": float("inf")}, {"start": -1},
                 {"start": 2, "end": 1}, {"end": 500}, {"title": "x" * 121},
                 {"script": "x" * 6001}, {"tts_mode": "cloud"}, {"width": 1080},
                 {"title": "bad\x00text"}, {"mute_original": "false"}]
        with tempfile.TemporaryDirectory(dir=FIXTURES, prefix="invalid-") as temp:
            for index, change in enumerate(cases):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    media.render_project(self.source, Path(temp) / str(index), {**OPTIONS, **change}, PRESET)

    def test_native_mediainfo_and_no_native_library_adapter_agree(self):
        import pycapcut as cc
        import pymediainfo
        source_info = media.probe_media(self.source)
        native, native_fallback = capcut._visual_material(cc, self.source, info=source_info)
        with patch.object(pymediainfo.MediaInfo, "can_parse", return_value=False):
            adapted, used_fallback = capcut._visual_material(cc, self.source, info=source_info)
            audio, audio_fallback = capcut._audio_material(
                cc, self.output / "capcut/media/original-audio.wav", "실측 오디오")
            photo, photo_fallback = capcut._visual_material(
                cc, self.output / "capcut/resources/header.png", photo=True)
        self.assertTrue(used_fallback and audio_fallback and photo_fallback)
        for key in ("duration", "width", "height", "type", "crop"):
            self.assertEqual(native.export_json()[key], adapted.export_json()[key])
        self.assertEqual(audio.duration, 6_000_000)
        self.assertEqual((photo.width, photo.height, photo.material_type), (720, 1280, "photo"))
        self.assertIsInstance(adapted, cc.VideoMaterial)
        self.assertIsInstance(audio, cc.AudioMaterial)

    def test_actual_pcm_fixture_drives_measured_tts_pipeline(self):
        # This is a provider-boundary test using real generated WAVs, NOT
        # evidence that Windows SAPI ran on Linux.
        def fixture_synthesizer(lines, output_dir, voice_id=None):
            output_dir.mkdir(parents=True, exist_ok=True)
            result = []
            for index, (line, length) in enumerate(zip(lines, (0.45, 0.7))):
                target = output_dir / f"fixture-{index}.wav"
                rate = 24000
                samples = array.array("h", (round(4000 * math.sin(2 * math.pi * 660 * n / rate))
                                             for n in range(round(rate * length))))
                if sys.byteorder != "little":
                    samples.byteswap()
                with wave.open(str(target), "wb") as handle:
                    handle.setnchannels(1)
                    handle.setsampwidth(2)
                    handle.setframerate(rate)
                    handle.writeframes(samples.tobytes())
                result.append({"text": line, "path": target, "duration": speech._pcm_duration(target)})
            return result

        output = self.root / "measured-pcm-fixture-not-native-sapi"
        options = {**OPTIONS, "title": "실측 파이프라인 테스트", "script": "첫 문장.\n두 문장.",
                   "end": 1.5, "tts_mode": "windows"}
        with patch.object(speech, "synthesize_lines", side_effect=fixture_synthesizer):
            result = media.render_project(self.source, output, options, PRESET)
        self.assertEqual(result["timing_mode"], "tts_measured")
        receipt = json.loads((output / "render-info.json").read_text("utf-8"))
        self.assertEqual(receipt["audio_policy"]["original_gain"], 0.18)
        self.assertAlmostEqual(receipt["cues"][0]["end"], 0.45)
        self.assertAlmostEqual(receipt["cues"][1]["start"], 0.45)
        self.assertAlmostEqual(receipt["cues"][1]["end"], 1.15)
        data = json.loads((output / "capcut/draft_content.json").read_text("utf-8"))
        track = next(t for t in data["tracks"] if t["name"] == "Windows 로컬 음성 (문장별)")
        self.assertEqual([s["target_timerange"]["duration"] for s in track["segments"]], [450000, 700000])
        self.assertGreater(pcm_rms(output / "video.mp4"), 100)
        self.assertTrue(capcut.validate_project(output / "capcut")["valid"])
        with patch.object(speech, "synthesize_lines", side_effect=fixture_synthesizer):
            with self.assertRaisesRegex(ValueError, "합성 음성"):
                media.render_project(self.source, self.root / "too-short", {**options, "end": 1}, PRESET)
        self.assertFalse((self.root / "too-short/video.mp4").exists())

    def test_caption_raster_is_actual_unicode_not_markup(self):
        from PIL import Image, ImageChops
        images = []
        for second in (1, 4):
            target = self.root / f"verified-frame-{second}.png"
            command([media.ffmpeg_executable(), "-v", "error", "-ss", str(second), "-i",
                     str(self.output / "video.mp4"), "-frames:v", "1", "-update", "1", "-n", str(target)])
            with Image.open(target) as frame:
                images.append(frame.convert("RGB").copy())
        # Title remains stable, captions switch, and the lower caption region
        # contains bright rendered pixels rather than only letterbox color.
        for frame in images:
            pixels = list(frame.crop((24, 1000, 696, 1100)).get_flattened_data())
            self.assertGreater(sum(min(pixel) > 180 for pixel in pixels), 500)
        self.assertIsNotNone(ImageChops.difference(images[0].crop((24, 1000, 696, 1100)),
                                                  images[1].crop((24, 1000, 696, 1100))).getbbox())

    def test_hash_or_graph_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory(dir=FIXTURES, prefix="graph-negative-") as temp:
            copied = Path(temp) / "project"
            shutil.copytree(self.output / "capcut", copied)
            content_file = copied / "draft_content.json"
            original = content_file.read_text("utf-8")
            data = json.loads(original)
            data["tracks"][0]["segments"][0]["material_id"] = "missing-id"
            content_file.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "참조"):
                capcut.validate_project(copied)
            content_file.write_text(original, encoding="utf-8")
            source = next((copied / "media").glob("source.*"))
            with source.open("ab") as handle:
                handle.write(b"tampered")
            with self.assertRaisesRegex(ValueError, "다릅니다"):
                capcut.relocate_project(copied)

    def test_bundled_ffmpeg_without_ffprobe_and_without_source_audio(self):
        import imageio_ffmpeg
        bundled = imageio_ffmpeg.get_ffmpeg_exe()
        silent_source = self.root / "silent-source.mp4"
        command([media.ffmpeg_executable(), "-v", "error", "-i", str(self.source),
                 "-map", "0:v:0", "-t", "1.2", "-an", "-c:v", "copy", "-n", str(silent_source)])
        self.assertFalse(media.probe_media(silent_source)["has_audio"])
        output = self.root / "bundled-ffmpeg-no-ffprobe"
        with patch.object(media, "ffmpeg_executable", return_value=bundled), \
                patch.object(media, "_ffprobe_executable", return_value=None):
            result = media.render_project(silent_source, output,
                                          {**OPTIONS, "end": 1, "title": "", "script": ""}, PRESET)
        self.assertEqual(result["duration"], 1)
        self.assertLess(pcm_rms(output / "video.mp4"), 2)
        draft = json.loads((output / "capcut/draft_content.json").read_text("utf-8"))
        self.assertEqual(draft["materials"]["audios"], [])
        self.assertTrue(capcut.validate_project(output / "capcut")["valid"])

    def test_timeouts_are_bounded_and_private_errors_not_returned(self):
        with patch.object(media.subprocess, "run", side_effect=subprocess.TimeoutExpired("private/path", 1)):
            with self.assertRaisesRegex(RuntimeError, "시간") as error:
                media.probe_media(self.source)
        self.assertNotIn("private", str(error.exception))

    def test_no_video_and_missing_source_errors_are_safe(self):
        with tempfile.TemporaryDirectory(dir=FIXTURES, prefix="invalid-source-") as temp:
            invalid = Path(temp) / "private-location.bin"
            invalid.write_bytes(b"This is not a movie.")
            for source in [invalid, invalid.with_suffix(".missing")]:
                with self.assertRaises((ValueError, RuntimeError)) as caught:
                    media.probe_media(source)
                self.assertNotIn(str(temp), str(caught.exception))
            audio = next((self.output / "capcut" / "media").glob("original-audio.wav"))
            with self.assertRaises(ValueError):
                media.probe_media(audio)


class SpeechPlatformTests(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "비Windows 분기 검증")
    def test_windows_only_is_explicit(self):
        self.assertEqual(speech.list_voices(), [])
        with self.assertRaisesRegex(RuntimeError, "Windows"):
            speech.synthesize_lines(["로컬 음성"], FIXTURES)

    @unittest.skipUnless(sys.platform == "win32", "Windows SAPI 실제 실행은 Windows에서만 검증")
    def test_native_windows_tts_measured_duration(self):
        voices = speech.list_voices()
        if not voices:
            self.skipTest("설치된 활성 SAPI 음성이 없음")
        FIXTURES.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=FIXTURES, prefix="native-tts-") as temp:
            rows = speech.synthesize_lines(["기능 확인용 로컬 음성입니다."], Path(temp), voices[0]["id"])
            self.assertGreater(rows[0]["duration"], 0)
            self.assertEqual(rows[0]["duration"], speech._pcm_duration(rows[0]["path"]))


if __name__ == "__main__":
    unittest.main()

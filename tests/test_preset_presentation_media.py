"""Real, offline presentation contracts; no native Windows editor claim.

Run with the project's dependency interpreter:
    python -m unittest discover -s tests -p test_preset_presentation_media.py -v
Set CLIP_PRESET_EVIDENCE_ROOT to retain unique run folders containing synthetic
source, seven actual MP4s, extracted PNGs, editable drafts and measurements.
Without that variable all artifacts use automatically cleaned temporary folders.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import uuid

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFont

from clipworkbench import capcut, media, media_text, speech

WIDTH, HEIGHT = 720, 1280
TITLE = "제목 보존 Title"
SCRIPT = "첫 번째 자막\n두 번째 자막"
OPTIONS = {"title": TITLE, "script": SCRIPT, "project_name": "Synthetic style verification",
           "start": 0.0, "end": 1.2, "tts_mode": "none", "mute_original": True,
           "width": WIDTH, "height": HEIGHT, "fps": 30}
BASE = {"id": "presentation-test", "name": "검증", "description": "Synthetic only",
        "fit": "cover", "background": "#101114", "title_color": "#FFFFFF",
        "caption_color": "#FFFFFF", "accent": "#FFE04A", "font_size": 42,
        "caption_y": 0.78}
# Final research-refinement recipes: proposed app defaults, not source-pixel
# measurements, copied typography, or platform-wide popularity/ranking claims.
RECIPES = {
    "mono-headline": {"background": "#000000", "title_color": "#FFFFFF",
                      "caption_color": "#FFFFFF", "accent": "#000000", "caption_y": .78,
                      "font_size": 42, "fit": "contain", "caption_style": "box", "title_style": "banner"},
    "white-dialogue": {"background": "#111111", "title_color": "#FFFFFF",
                       "caption_color": "#FFFFFF", "accent": "#111111", "caption_y": .64,
                       "font_size": 44, "fit": "cover", "caption_style": "outline", "title_style": "hidden"},
    "yellow-impact": {"background": "#101010", "title_color": "#FFFFFF",
                      "caption_color": "#FFE500", "accent": "#FFE500", "caption_y": .57,
                      "font_size": 54, "fit": "cover", "caption_style": "outline", "title_style": "hidden"},
    "minimal-interview": {"background": "#161616", "title_color": "#FFFFFF",
                          "caption_color": "#FFFFFF", "accent": "#161616", "caption_y": .62,
                          "font_size": 30, "fit": "cover", "caption_style": "plain", "title_style": "hidden"},
    "bottom-explainer": {"background": "#101010", "title_color": "#FFFFFF",
                         "caption_color": "#FFFFFF", "accent": "#101010", "caption_y": .80,
                         "font_size": 38, "fit": "cover", "caption_style": "box", "title_style": "hidden"},
    "center-focus": {"background": "#171717", "title_color": "#FFFFFF",
                     "caption_color": "#FFFFFF", "accent": "#171717", "caption_y": .55,
                     "font_size": 60, "fit": "cover", "caption_style": "outline", "title_style": "hidden"},
}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def command(args):
    result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=180, check=False)
    if result.returncode:
        raise AssertionError(f"Command failed ({result.returncode}): {args!r}\n"
                             + result.stderr.decode("utf-8", errors="replace"))
    return result


def rgba(path):
    with Image.open(path) as image:
        return image.convert("RGBA")


def pixel_colors(image):
    return {color for _, color in image.getcolors(maxcolors=WIDTH * HEIGHT)}


def decoded_frame(video, target, second):
    command([media.ffmpeg_executable(), "-hide_banner", "-nostdin", "-v", "error",
             "-threads", "1", "-ss", str(second), "-i", str(video),
             "-frames:v", "1", "-threads", "1", "-n", str(target)])
    return rgba(target)


def top_rgb(image):
    return image.crop((0, 0, WIDTH, 200)).convert("RGB")


def reference_encode(source, folder, mutation=None):
    """Independent no-header fixture: no application text/encode helpers.

    Match the cover, RGBA overlay conversion and delivery codec, not the title
    implementation under test. Even this transparent overlay has RGB variance
    after scaling, YUV conversion and lossy encoding on some FFmpeg builds.
    """
    folder.mkdir()
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    if mutation == "opaque":
        draw.rectangle((0, 0, WIDTH, 199), fill=(0, 0, 0, 255))
    elif mutation == "text":
        draw.text((80, 40), "Unexpected title", fill="white",
                  font=ImageFont.load_default(size=48), stroke_width=2,
                  stroke_fill="black")
    overlay.save(folder / "overlay.png")
    # Keep the intermediate RGBA conversion: omitting it would calibrate a
    # different color pipeline from the real PNG-compositing renderer.
    graph = (
        "[0:v:0]setpts=PTS-STARTPTS,scale=trunc(iw*sar/2)*2:ih,setsar=1,"
        f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase:force_divisible_by=2,"
        f"crop={WIDTH}:{HEIGHT},fps=30[base];"
        "[1:v:0]setpts=PTS-STARTPTS,format=rgba,fps=30[layer];"
        "[base][layer]overlay=0:0:eof_action=repeat:format=auto,format=yuv420p[v]"
    )
    args = [media.ffmpeg_executable(), "-hide_banner", "-nostdin", "-v", "error",
            "-filter_complex_threads", "1", "-threads", "2", "-i", str(source),
            "-loop", "1", "-framerate", "30", "-threads", "2",
            "-i", str(folder / "overlay.png"), "-filter_complex", graph,
            "-map", "[v]", "-an", "-t", "1.2", "-r", "30", "-c:v", "libx264",
            "-preset", "veryfast", "-crf", "22", "-threads", "2", "-pix_fmt", "yuv420p",
            "-n", str(folder / "video.mp4")]
    command(args)
    frames = [decoded_frame(folder / "video.mp4", folder / f"frame-{i}.png", t)
              for i, t in enumerate((.2, .8))]
    (folder / "reference-encode.json").write_text(json.dumps({
        "command": args, "mutation": mutation,
        "overlay_alpha_extrema": overlay.getchannel("A").getextrema(),
        "overlay_sha256": digest(folder / "overlay.png"),
        "video_sha256": digest(folder / "video.mp4"),
        "frames_sha256": [digest(folder / f"frame-{i}.png") for i in range(len(frames))],
    }, indent=2), encoding="utf-8")
    return frames


def legacy_overlay(title, text, preset):
    """Independent pre-feature pixel oracle: preserve legacy drawing operations."""
    chosen = media_text.font_path(title + SCRIPT)
    title_size = 48
    title_font = ImageFont.truetype(str(chosen), title_size)
    title_lines = media_text.wrap_lines(title, title_font, WIDTH - 96)
    while len(title_lines) > 4 and title_size > 20:
        title_size -= 2
        title_font = ImageFont.truetype(str(chosen), title_size)
        title_lines = media_text.wrap_lines(title, title_font, WIDTH - 96)
    title_height = len(title_lines) * (title_size + 12)
    header_height = title_height + 64 if title_lines else 0
    frame = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(frame)
    if title_lines:
        draw.rectangle((0, 0, WIDTH, header_height),
                       fill=(*ImageColor.getrgb(preset["background"]), 245))
        draw.rectangle((48, header_height - 13, WIDTH - 48, header_height - 8),
                       fill=preset["accent"])
        draw.multiline_text((WIDTH / 2, 26 + title_height / 2), "\n".join(title_lines),
                            font=title_font, fill=preset["title_color"], anchor="mm",
                            align="center", spacing=12)
    if text:
        font = ImageFont.truetype(str(chosen), preset["font_size"])
        center = (WIDTH / 2, HEIGHT * preset["caption_y"])
        bounds = draw.textbbox(center, text, font=font, anchor="mm", stroke_width=2)
        box = (max(24, bounds[0] - 18), bounds[1] - 14,
               min(WIDTH - 24, bounds[2] + 18), bounds[3] + 14)
        draw.rounded_rectangle(box, radius=12, fill=(12, 18, 28, 215))
        draw.text(center, text, font=font, anchor="mm", fill=preset["caption_color"],
                  stroke_width=1, stroke_fill=(0, 0, 0, 255))
    return frame


class PresentationValidationTests(unittest.TestCase):
    def test_missing_defaults_and_all_allowed_pairs_do_not_mutate_inputs(self):
        for caption in (None, "box", "outline", "plain"):
            for title in (None, "banner", "plain", "hidden"):
                with self.subTest(caption=caption, title=title):
                    preset = dict(BASE)
                    if caption is not None:
                        preset["caption_style"] = caption
                    if title is not None:
                        preset["title_style"] = title
                    options = deepcopy(OPTIONS)
                    before = deepcopy(preset)
                    opt, style, _ = media._validated(options, preset, {"duration": 1.2})
                    self.assertEqual(style.get("caption_style", "box"), caption or "box")
                    self.assertEqual(style.get("title_style", "banner"), title or "banner")
                    self.assertEqual(opt["title"], TITLE)
                    self.assertEqual(options, OPTIONS)
                    self.assertEqual(preset, before)

    def test_invalid_presentation_values_are_rejected_not_coerced(self):
        invalid = [None, [], ["box"], {}, {"mode": "plain"}, 0, 1, 1.5,
                   True, False, b"box", "", "BOX", " box", "plain ", "unknown",
                   float("nan"), float("inf")]
        for key, extra in (("caption_style", ["banner", "hidden"]),
                           ("title_style", ["box", "outline"])):
            for value in invalid + extra:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    media._validated(OPTIONS, {**BASE, key: value}, {"duration": 1.2})


class PresentationOverlayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="preset-overlays-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.serial = 0

    def overlay(self, preset, title=TITLE, text="자막 Caption"):
        self.serial += 1
        folder = self.root / str(self.serial)
        visuals = media_text.prepare_visuals(folder, title, SCRIPT, preset, WIDTH, HEIGHT)
        path = folder / "overlay.png"
        media_text.save_caption_overlay(path, text, visuals, preset, WIDTH, HEIGHT)
        return rgba(path), visuals

    def test_missing_and_explicit_box_banner_equal_legacy_pixels(self):
        for title in (TITLE, "", "긴 제목 " * 20):
            for text in ("자막 Caption", ""):
                with self.subTest(title=title, text=text):
                    missing, _ = self.overlay(BASE, title, text)
                    explicit, _ = self.overlay({**BASE, "caption_style": "box",
                                               "title_style": "banner"}, title, text)
                    self.assertEqual(missing.tobytes(), explicit.tobytes())
                    self.assertEqual(missing.tobytes(), legacy_overlay(title, text, BASE).tobytes())

    def test_caption_styles_have_distinct_alpha_and_exact_strokes(self):
        images = {}
        for mode in ("box", "outline", "plain"):
            preset = {**BASE, "caption_style": mode, "title_style": "hidden"}
            image, visuals = self.overlay(preset)
            images[mode] = image
            self.assertIsNone(image.crop((0, 0, WIDTH, 400)).getchannel("A").getbbox())
            if mode != "box":
                expected = Image.new("RGBA", image.size, (0, 0, 0, 0))
                ImageDraw.Draw(expected).text(
                    (WIDTH / 2, HEIGHT * preset["caption_y"]), "자막 Caption",
                    font=visuals["caption_font"], anchor="mm", fill=preset["caption_color"],
                    stroke_width=3 if mode == "outline" else 1, stroke_fill=(0, 0, 0, 255))
                self.assertEqual(image.tobytes(), expected.tobytes(), mode)
        alphas = {key: image.getchannel("A") for key, image in images.items()}
        self.assertEqual(len({alpha.tobytes() for alpha in alphas.values()}), 3)
        coverage = {key: sum(alpha.histogram()[1:]) for key, alpha in alphas.items()}
        self.assertGreater(coverage["box"], coverage["outline"])
        self.assertGreater(coverage["outline"], coverage["plain"])
        self.assertIn((12, 18, 28, 215), pixel_colors(images["box"]))
        self.assertNotIn((12, 18, 28, 215), pixel_colors(images["outline"]))
        self.assertNotIn((12, 18, 28, 215), pixel_colors(images["plain"]))

    def test_title_modes_have_real_alpha_difference_and_hidden_omits_title(self):
        layers = {}
        for mode in ("banner", "plain", "hidden"):
            preset = {**BASE, "title_style": mode, "caption_style": "plain"}
            image, visuals = self.overlay(preset, text="")
            layers[mode] = image
            header = rgba(visuals["header_path"])
            if mode == "banner":
                self.assertGreater(header.getchannel("A").getextrema()[1], 0)
                self.assertEqual(image.getpixel((0, 0))[3], 245)
                self.assertIn((*ImageColor.getrgb(BASE["accent"]), 255), pixel_colors(header))
            else:
                self.assertIsNone(header.getchannel("A").getbbox())
                self.assertEqual(image.getpixel((0, 0))[3], 0)
            if mode == "hidden":
                self.assertEqual(visuals["title_text"], "")
                self.assertIsNone(image.getchannel("A").getbbox())
            else:
                self.assertEqual(visuals["title_text"], TITLE)
                self.assertIsNotNone(image.getchannel("A").getbbox())
            if mode == "plain":
                expected = Image.new("RGBA", image.size, (0, 0, 0, 0))
                font = ImageFont.truetype(str(visuals["font_path"]), visuals["title_size"])
                ImageDraw.Draw(expected).multiline_text(
                    (WIDTH / 2, visuals["title_center_y"]), visuals["title_text"], font=font,
                    fill=BASE["title_color"], anchor="mm", align="center", spacing=12,
                    stroke_width=2, stroke_fill=(0, 0, 0, 255))
                self.assertEqual(image.tobytes(), expected.tobytes())
        self.assertEqual(len({image.getchannel("A").tobytes() for image in layers.values()}), 3)


class PresentationRealMediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        retained = os.environ.get("CLIP_PRESET_EVIDENCE_ROOT")
        if retained:
            cls.root = Path(retained).resolve() / ("run-" + uuid.uuid4().hex)
            cls.root.mkdir(parents=True)
            print(f"\nPRESENTATION_EVIDENCE_ROOT={cls.root}", flush=True)
        else:
            temporary = tempfile.TemporaryDirectory(prefix="preset-media-")
            cls.addClassCleanup(temporary.cleanup)
            cls.root = Path(temporary.name)
        cls.source = cls.root / "synthetic-safe-source.mp4"
        command([media.ffmpeg_executable(), "-hide_banner", "-nostdin", "-v", "error",
                 "-f", "lavfi", "-i", "color=c=0x356779:size=320x180:rate=30:duration=1.2",
                 "-an", "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p",
                 "-metadata", "title=Original local synthetic presentation fixture", "-n", str(cls.source)])
        cls.source_hash = digest(cls.source)
        cls.reference_frames = reference_encode(cls.source, cls.root / "no-header-reference")
        source_frame = decoded_frame(cls.source, cls.root / "source-frame.png", .2)
        cls.reference_evidence = {
            "source_rgb_extrema": source_frame.convert("RGB").getextrema(),
            "encoded_top_rgb_extrema": [top_rgb(f).getextrema() for f in cls.reference_frames],
            "encoded_video_sha256": digest(cls.root / "no-header-reference/video.mp4"),
        }
        (cls.root / "codec-reference.json").write_text(
            json.dumps(cls.reference_evidence, indent=2), encoding="utf-8")
        cls.results = {}
        (cls.root / "recipes.json").write_text(json.dumps(RECIPES, indent=2), encoding="utf-8")

    def assert_hidden_top(self, image, index):
        delta = ImageChops.difference(top_rgb(image), top_rgb(self.reference_frames[index]))
        self.assertIsNone(delta.getbbox(), f"hidden top differs from codec reference: {delta.getextrema()}")

    def test_hidden_oracle_rejects_encoded_opaque_and_text_headers(self):
        evidence = {}
        for mutation in ("opaque", "text"):
            frames = reference_encode(self.source, self.root / f"negative-{mutation}", mutation)
            evidence[mutation] = []
            for index, frame in enumerate(frames):
                with self.subTest(mutation=mutation, frame=index):
                    with self.assertRaisesRegex(AssertionError, "hidden top differs"):
                        self.assert_hidden_top(frame, index)
                    evidence[mutation].append({
                        "top_rgb_extrema": top_rgb(frame).getextrema(),
                        "reference_difference": ImageChops.difference(
                            top_rgb(frame), top_rgb(self.reference_frames[index])).getextrema(),
                        "rejected": True,
                    })
        (self.root / "negative-controls.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")

    def verify_recipe(self, name, changes):
        preset = {**BASE, **changes}
        options = deepcopy(OPTIONS)
        original_preset = deepcopy(preset)
        output = self.root / name
        with patch.object(speech, "synthesize_lines", side_effect=AssertionError("No TTS allowed")):
            result = media.render_project(self.source, output, options, preset)
        self.assertEqual(options, OPTIONS)
        self.assertEqual(preset, original_preset)
        self.assertEqual(digest(self.source), self.source_hash)
        video = output / "video.mp4"
        measured = media.probe_media(video)
        self.assertEqual((measured["width"], measured["height"]), (WIDTH, HEIGHT))
        self.assertAlmostEqual(measured["duration"], 1.2, delta=.04)
        decoded = command([media.ffmpeg_executable(), "-hide_banner", "-nostdin", "-v", "error",
                           "-xerror", "-threads", "1", "-i", str(video), "-f", "null", "-"])
        frames = []
        for index, second in enumerate((.2, .8)):
            frame = output / f"frame-{index}.png"
            command([media.ffmpeg_executable(), "-hide_banner", "-nostdin", "-v", "error",
                     "-threads", "1", "-ss", str(second), "-i", str(video),
                     "-frames:v", "1", "-threads", "1", "-n", str(frame)])
            image = rgba(frame)
            self.assertEqual(image.size, (WIDTH, HEIGHT))
            self.assertEqual(image.getchannel("A").getextrema(), (255, 255))
            # Compare against a separately encoded transparent-layer reference,
            # not an assumed RGB flatness of a lossy scaled source.
            top = top_rgb(image)
            top_contrast = max(high - low for low, high in top.getextrema())
            if preset["title_style"] == "hidden":
                self.assert_hidden_top(image, index)
            else:
                self.assertGreater(top_contrast, 25)
            if preset["title_style"] == "plain":
                # No opaque header: the corner retains the cyan source color.
                self.assertLess(max(abs(a - b) for a, b in
                                    zip(image.getpixel((5, 5))[:3], (53, 103, 121))), 8)
            # Caption region must contain actual marks rather than a blank encode.
            y = round(HEIGHT * preset["caption_y"])
            crop = image.crop((100, y - 60, WIDTH - 100, y + 60)).convert("RGB")
            self.assertGreater(max(high - low for low, high in crop.getextrema()), 25)
            frame_evidence = {"path": frame.name, "sha256": digest(frame),
                              "top_rgb_extrema": top.getextrema()}
            if preset["title_style"] == "hidden":
                frame_evidence["no_header_reference_difference"] = ImageChops.difference(
                    top, top_rgb(self.reference_frames[index])).getextrema()
            frames.append(frame_evidence)
        self.assertNotEqual(frames[0]["sha256"], frames[1]["sha256"])
        project = output / "capcut"
        validation = capcut.validate_project(project)
        self.assertTrue(validation["valid"])
        self.assertFalse(validation["windows_capcut_open_verified"])
        draft = json.loads((project / "draft_content.json").read_text("utf-8"))
        manifest = json.loads((project / "clipworkbench_manifest.json").read_text("utf-8"))
        receipt = json.loads((output / "render-info.json").read_text("utf-8"))
        evidence = {"preset": preset, "source_sha256": self.source_hash,
                    "video_sha256": digest(video), "measured": measured,
                    "full_decode_returncode": decoded.returncode, "frames": frames,
                    "capcut_validation": validation, "assertions_complete": False}
        evidence_path = output / "presentation-verification.json"
        evidence_path.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
        self.assertEqual(result["timing_mode"], "estimated")
        self.assertEqual(receipt["source_sha256"], self.source_hash)
        self.assertFalse(manifest["windows_capcut_open_verified"])
        self.assertEqual(draft["duration"], 1_200_000)
        self.assertEqual(draft["canvas_config"]["width"], WIDTH)
        self.assertEqual(draft["canvas_config"]["height"], HEIGHT)
        tracks = {track["name"]: track for track in draft["tracks"]}
        title_mode = preset["title_style"]
        self.assertEqual("제목 (텍스트 편집)" in tracks, title_mode != "hidden")
        self.assertEqual("제목 배경 오버레이" in tracks, title_mode == "banner")
        self.assertEqual((project / "resources/header.png").exists(), title_mode == "banner")
        self.assertEqual(any(row["path"] == "resources/header.png" for row in manifest["resources"]),
                         title_mode == "banner")
        texts = {row["id"]: row for row in draft["materials"]["texts"]}
        all_texts = [json.loads(row["content"])["text"] for row in texts.values()]
        self.assertEqual(TITLE in all_texts, title_mode != "hidden")
        captions = tracks["자막 (텍스트·시간 편집)"]["segments"]
        self.assertEqual(len(captions), 2)
        self.assertEqual(len({segment["material_id"] for segment in captions}), 2)
        self.assertEqual(len(texts), 2 + (title_mode != "hidden"))
        for segment, cue in zip(captions, receipt["cues"]):
            material = texts[segment["material_id"]]
            content = json.loads(material["content"])
            self.assertEqual(content["text"], cue["text"])
            self.assertEqual(segment["target_timerange"]["start"], round(cue["start"] * 1_000_000))
            self.assertEqual(segment["target_timerange"]["duration"],
                             round(cue["end"] * 1_000_000) - round(cue["start"] * 1_000_000))
            style = content["styles"][0]
            self.assertAlmostEqual(style["size"], preset["font_size"] / 6)
            self.assertEqual(style["fill"]["content"]["solid"]["color"],
                             [value / 255 for value in ImageColor.getrgb(preset["caption_color"])])
            self.assertEqual(len(style["strokes"]), 1)
            # Installed pyCapCut 0.0.4 maps width / 100 * .2.
            self.assertAlmostEqual(style["strokes"][0]["width"],
                                   .072 if preset["caption_style"] == "outline" else .024)
            self.assertEqual(style["strokes"][0]["content"]["solid"]["color"], [0, 0, 0])
            background_keys = {key for key in material if key.startswith("background_")}
            if preset["caption_style"] == "box":
                self.assertTrue(background_keys)
                self.assertEqual(material["background_color"], "#0C121C")
                self.assertAlmostEqual(material["background_alpha"], .84)
                self.assertTrue(material["check_flag"] & 16)
            else:
                self.assertFalse(background_keys)
                self.assertFalse(material["check_flag"] & 16)
        if title_mode != "hidden":
            title_segment = tracks["제목 (텍스트 편집)"]["segments"][0]
            title_material = texts[title_segment["material_id"]]
            title_style = json.loads(title_material["content"])["styles"][0]
            self.assertEqual(title_style["fill"]["content"]["solid"]["color"],
                             [value / 255 for value in ImageColor.getrgb(preset["title_color"])])
            if title_mode == "plain":
                self.assertAlmostEqual(title_style["strokes"][0]["width"], .048)
                self.assertFalse(any(key.startswith("background_") for key in title_material))
            else:
                self.assertEqual(title_style["strokes"], [])
        source_materials = [row for row in draft["materials"]["videos"] if row["type"] == "video"]
        self.assertEqual(len(source_materials), 1)
        self.assertNotEqual(source_materials[0]["path"], "video.mp4")
        # The draft carries only the selected range (re-encoded, video only), trimmed from 0.
        self.assertNotEqual(digest(project / source_materials[0]["path"]), self.source_hash)
        source_track = next(track for track in draft["tracks"] if track.get("name") == "원본 영상")
        self.assertEqual(source_track["segments"][0]["source_timerange"]["start"], 0)
        self.assertGreaterEqual(source_materials[0]["duration"], source_track["segments"][0]["source_timerange"]["duration"])
        # Validate independently that every editable segment resolves all graph references.
        all_ids = {row["id"] for rows in draft["materials"].values() for row in rows}
        for track in draft["tracks"]:
            for segment in track["segments"]:
                self.assertIn(segment["material_id"], all_ids)
                self.assertTrue(set(segment.get("extra_material_refs", [])).issubset(all_ids))
        import pycapcut
        loaded = pycapcut.ScriptFile.load_template(str(project / "draft_content.json"))
        self.assertEqual(loaded.duration, draft["duration"])
        preview = rgba(project / "resources/title-preview.png")
        self.assertEqual(preview.getchannel("A").getbbox() is None, title_mode == "hidden")
        evidence["assertions_complete"] = True
        evidence_path.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
        self.results[name] = evidence
        (self.root / "verified-recipes.json").write_text(json.dumps(self.results, indent=2), encoding="utf-8")

    def test_plain_title_separate_editable_stroked_text_without_banner(self):
        self.verify_recipe("plain-title", {"caption_style": "outline", "title_style": "plain",
                                           "title_color": "#FFE04A"})


def _recipe_test(name, recipe):
    def test(self):
        self.verify_recipe(name, recipe)
    test.__name__ = "test_recipe_" + name.replace("-", "_")
    return test


for _name, _recipe in RECIPES.items():
    setattr(PresentationRealMediaTests, "test_recipe_" + _name.replace("-", "_"),
            _recipe_test(_name, _recipe))


if __name__ == "__main__":
    unittest.main()

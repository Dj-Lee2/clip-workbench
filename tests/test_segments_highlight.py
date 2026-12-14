"""Joining several ranges of one upload, and opt-in emphasis colour for *marked* caption words.

Real FFmpeg/Pillow output under the unchanged web worker limits; no provider calls. Without
segments or a highlight colour, requests, stored shapes and output stay exactly as before.
"""
import copy
import dataclasses
import json
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from clipworkbench import media, media_text
from clipworkbench.storage import DEFAULT_PRESETS
from clipworkbench.web import WebLimits, create_web_app, supervised_render

ORIGIN = 'https://video.example.test'
OPTIONS = {'project_name': '이어 붙이기 검증', 'title': '이어 붙이기', 'script': '첫 줄\n둘째 줄',
           'start': 0.0, 'end': 2.0, 'mute_original': False, 'tts_mode': 'none', 'voice_id': None,
           'width': 720, 'height': 1280, 'fps': 30}


def colour_source(path: Path):
    """6 s: red 0-2 s (440 Hz), green 2-4 s (silence), blue 4-6 s (880 Hz) — each range is recognisable."""
    media._run([media.ffmpeg_executable(), '-nostdin', '-v', 'error', '-y',
                '-f', 'lavfi', '-i', 'color=c=red:size=320x180:rate=30:duration=2',
                '-f', 'lavfi', '-i', 'color=c=lime:size=320x180:rate=30:duration=2',
                '-f', 'lavfi', '-i', 'color=c=blue:size=320x180:rate=30:duration=2',
                '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=2',
                '-f', 'lavfi', '-i', 'anullsrc=channel_layout=mono:sample_rate=48000:d=2',
                '-f', 'lavfi', '-i', 'sine=frequency=880:sample_rate=48000:duration=2',
                '-filter_complex', '[0:v][1:v][2:v]concat=n=3:v=1:a=0[v];[3:a][4:a][5:a]concat=n=3:v=0:a=1[a]',
                '-map', '[v]', '-map', '[a]', '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p',
                '-c:a', 'aac', str(path)], timeout=120)


def frame_colour(video: Path, seconds: float) -> tuple:
    out = video.with_suffix(f'.{int(seconds * 1000)}.png')
    media._run([media.ffmpeg_executable(), '-nostdin', '-v', 'error', '-y', '-ss', f'{seconds:.3f}', '-i', str(video),
                '-frames:v', '1', str(out)], timeout=60)
    with Image.open(out) as image:
        return image.convert('RGB').resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))


class SegmentRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='clip-segments-')
        cls.root = Path(cls.tmp.name)
        cls.source = cls.root / 'colours.mp4'
        colour_source(cls.source)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def render(self, name, options, preset=None):
        folder = self.root / name
        folder.mkdir()
        result = supervised_render(self.source, folder, options, preset or DEFAULT_PRESETS[1], lambda *args: None,
                                   budget=255 * 1024 * 1024, timeout=180, disk_root=self.root, reserve_free=0)
        return folder, result

    def test_ranges_are_joined_in_the_given_order_with_exact_length_and_sound(self):
        segments = [{'start': 4.2, 'end': 5.2}, {'start': 0.5, 'end': 1.5}]   # blue then red
        folder, result = self.render('joined', {**copy.deepcopy(OPTIONS), 'segments': segments})
        info = media.probe_media(folder / 'video.mp4')
        self.assertAlmostEqual(info['duration'], 2.0, delta=0.05)
        first, second = frame_colour(folder / 'video.mp4', 0.5), frame_colour(folder / 'video.mp4', 1.5)
        self.assertGreater(first[2], first[0])     # blue part first ('화면에 집중' fills the frame)
        self.assertGreater(second[0], second[2])   # then red
        with wave.open(str(folder / 'capcut' / 'media' / 'original-audio.wav')) as audio:
            self.assertEqual(audio.getnframes(), 2 * 48000)
        draft_clip = media.probe_media(folder / 'capcut' / 'media' / 'source.mp4')
        self.assertGreaterEqual(draft_clip['duration'], 2.0)
        self.assertLess(draft_clip['duration'], 3.2)
        draft = json.loads((folder / 'capcut' / 'draft_content.json').read_text(encoding='utf-8'))
        track = next(t for t in draft['tracks'] if t.get('name') == '원본 영상')
        self.assertEqual(track['segments'][0]['source_timerange'], {'start': 0, 'duration': 2_000_000})
        receipt = json.loads((folder / 'render-info.json').read_text(encoding='utf-8'))
        self.assertEqual(receipt['segments'], segments)
        self.assertEqual(receipt['start'], 4.2)
        self.assertFalse(any(path.name.startswith(('segment-', 'joined-')) for path in folder.rglob('*')))

    def test_invalid_segments_are_rejected(self):
        meta = {'duration': 6.0}
        for segments in ([{'start': 0, 'end': 1}],
                         [{'start': 0, 'end': 1}] * 9,
                         [{'start': 0, 'end': 0.3}, {'start': 1, 'end': 2}],
                         [{'start': 0, 'end': 1}, {'start': 5, 'end': 7}],
                         [{'start': 0, 'end': 1}, {'start': 1, 'end': 2, 'x': 1}]):
            with self.subTest(segments=segments), self.assertRaises(ValueError):
                media._validated({**copy.deepcopy(OPTIONS), 'segments': segments}, DEFAULT_PRESETS[0], meta)

    def test_without_segments_the_single_range_path_is_unchanged(self):
        opt, _, _ = media._validated(copy.deepcopy(OPTIONS), DEFAULT_PRESETS[0], {'duration': 6.0})
        self.assertNotIn('segments', opt)
        self.assertEqual((opt['start'], opt['end'], opt['frames']), (0.0, 2.0, 60))


class HighlightTests(unittest.TestCase):
    def test_marked_words_are_drawn_in_the_highlight_colour_only(self):
        font = media_text.ImageFont.truetype(str(media_text.font_path('가')), 40)
        image = Image.new('RGBA', (600, 120), (0, 0, 0, 0))
        media_text.draw_marked_text(ImageDraw.Draw(image), (300, 60), '보통 *강조* 보통', font, {},
                                    fill='#FFFFFF', highlight='#FFE500', stroke_width=0)
        colours = {pixel[:3] for pixel in image.get_flattened_data() if pixel[3] == 255}
        self.assertIn((255, 229, 0), colours)
        self.assertIn((255, 255, 255), colours)
        self.assertEqual(media_text.strip_highlight('보통 *강조* 보통'), '보통 강조 보통')
        bounds = media_text.marked_bounds((300, 60), '*가나다*', font, {}, 0)
        self.assertLess(bounds[2] - bounds[0], font.getlength('*가나다*'))   # markers take no width

    def test_emphasis_carries_across_a_wrapped_line(self):
        font = media_text.ImageFont.truetype(str(media_text.font_path('가')), 40)
        lines, *_ = media_text._marked_layout((300, 60), '앞 *긴\n강조* 뒤', font, {}, 0)
        flags = [[flag for _, _, flag in line] for line in lines]
        self.assertEqual(flags, [[False, True], [True, False]])

    def test_render_colours_the_burned_caption_and_keeps_every_text_output_plain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'source.mp4'
            media.generate_demo_source(source)
            preset = {**DEFAULT_PRESETS[0], 'caption_style': 'outline', 'highlight_color': '#FFE500'}
            options = {**copy.deepcopy(OPTIONS), 'title': '', 'script': '정말 *대박* 상품'}
            folder = root / 'out'
            folder.mkdir()
            supervised_render(source, folder, options, preset, lambda *args: None, budget=255 * 1024 * 1024,
                              timeout=180, disk_root=root, reserve_free=0)
            srt = (folder / 'subtitles.srt').read_text(encoding='utf-8-sig')
            self.assertIn('정말 대박 상품', srt)
            self.assertNotIn('*', srt)
            draft = (folder / 'capcut' / 'draft_content.json').read_text(encoding='utf-8')
            self.assertIn('정말 대박 상품', draft)
            self.assertNotIn('*대박*', draft)
            frame = folder / 'frame.png'
            media._run([media.ffmpeg_executable(), '-nostdin', '-v', 'error', '-ss', '1', '-i', str(folder / 'video.mp4'),
                        '-frames:v', '1', str(frame)], timeout=60)
            with Image.open(frame) as image:
                pixels = image.convert('RGB').get_flattened_data()
                yellow = sum(1 for r, g, b in pixels if r > 220 and 190 < g < 245 and b < 70)
            self.assertGreater(yellow, 50)

    def test_without_a_highlight_colour_asterisks_stay_literal(self):
        opt, style, _ = media._validated({**copy.deepcopy(OPTIONS), 'script': '*별표*'}, DEFAULT_PRESETS[0], {'duration': 6.0})
        self.assertNotIn('highlight_color', style)
        with self.assertRaises(ValueError):
            media._validated(copy.deepcopy(OPTIONS), {**DEFAULT_PRESETS[0], 'highlight_color': 'yellow'}, {'duration': 6.0})


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = create_web_app(self.root / 'data', public_origin=ORIGIN, secret_file=self.root / 'key',
                                  limits=dataclasses.replace(WebLimits(), reserve_free_bytes=0,
                                                             job_reserve_bytes=64 * 1024 * 1024, renders_per_minute=100))
        self.client = TestClient(self.app, base_url=ORIGIN)
        self.headers = {'Origin': ORIGIN, 'X-Clip-Token': self.client.get('/api/session').json()['token']}
        source = self.root / 'colours.mp4'
        colour_source(source)
        self.asset = self.client.post('/api/media', files={'file': ('colours.mp4', source.read_bytes(), 'video/mp4')},
                                      headers=self.headers).json()

    def tearDown(self):
        self.client.close()
        self.app.close()
        self.tmp.cleanup()

    def job(self, **body):
        return self.client.post('/api/jobs', headers=self.headers,
                                json={'asset_id': self.asset['id'], 'preset_id': 'clean', 'start': 0, 'end': 1.0, **body})

    def test_segments_are_validated_and_stored_only_when_given(self):
        with patch.object(self.app.executor, 'submit'):
            plain = self.job()
            self.assertEqual(plain.status_code, 200, plain.text)
            self.assertNotIn('segments', plain.json()['options'])
            segments = [{'start': 4.0, 'end': 5.0}, {'start': 0.0, 'end': 1.0}]
            joined = self.job(segments=segments)
            self.assertEqual(joined.status_code, 200, joined.text)
            self.assertEqual(joined.json()['options']['segments'], segments)
            for body, status in (({'segments': [{'start': 0, 'end': 1}]}, 422),
                                 ({'segments': [{'start': 0, 'end': 1}] * 9}, 422),
                                 ({'segments': [{'start': 0, 'end': 0.2}, {'start': 1, 'end': 2}]}, 400),
                                 ({'segments': [{'start': 0, 'end': 1}, {'start': 5.5, 'end': 9}]}, 400),
                                 ({'segments': [{'start': 0, 'end': 1}, {'start': 2, 'end': 3}], 'cues': [{'start': 0, 'end': 2.5, 'text': '구간 합보다 긺'}]}, 400)):
                with self.subTest(body=body):
                    self.assertEqual(self.job(**body).status_code, status)

    def test_real_web_job_with_segments(self):
        response = self.job(segments=[{'start': 4.0, 'end': 5.0}, {'start': 0.0, 'end': 1.5}],
                            cues=[{'start': 0.1, 'end': 2.4, 'text': '합친 구간 전체'}])
        self.assertEqual(response.status_code, 200, response.text)
        job_id = response.json()['id']
        job = None
        for _ in range(360):
            job = self.client.get('/api/jobs/' + job_id).json()
            if job['status'] not in {'queued', 'running'}:
                break
            time.sleep(.25)
        self.assertEqual(job['status'], 'completed', job)
        self.assertAlmostEqual(job['result']['duration'], 2.5, delta=0.05)

    def test_preset_highlight_colour_is_optional(self):
        base = {k: v for k, v in DEFAULT_PRESETS[0].items() if k != 'id'}
        plain = self.client.post('/api/presets', headers=self.headers, json={**base, 'name': '강조 없음'}).json()
        self.assertNotIn('highlight_color', plain)
        marked = self.client.post('/api/presets', headers=self.headers, json={**base, 'name': '강조', 'highlight_color': '#FFE500'}).json()
        self.assertEqual(marked['highlight_color'], '#FFE500')
        bad = self.client.post('/api/presets', headers=self.headers, json={**base, 'name': '잘못', 'highlight_color': 'yellow'})
        self.assertEqual(bad.status_code, 422)


if __name__ == '__main__':
    unittest.main()

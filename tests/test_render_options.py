"""Explicit render choices: 1080p output, bundled display fonts, hand-timed captions.

Real FFmpeg/Pillow output under the unchanged web worker limits; no provider calls.
Defaults (720x1280, OS gothic font, estimated caption timing) must stay unchanged.
"""
import copy
import dataclasses
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from clipworkbench import media, media_text
from clipworkbench.storage import DEFAULT_PRESETS
from clipworkbench.web import WebLimits, create_web_app, supervised_render

ORIGIN = 'https://video.example.test'
OPTIONS = {'project_name': '출력 선택 검증', 'title': '출력 선택 검증', 'script': '첫 번째 자막입니다.\n두 번째 자막입니다.',
           'start': 0.0, 'end': 2.0, 'mute_original': False, 'tts_mode': 'none', 'voice_id': None,
           'width': 720, 'height': 1280, 'fps': 30}


class LayoutAndFontTests(unittest.TestCase):
    def test_reference_layout_scales_with_output_width(self):
        preset = {**DEFAULT_PRESETS[0], 'caption_style': 'box', 'title_style': 'banner'}
        boxes = {}
        with tempfile.TemporaryDirectory() as temporary:
            for width, height in media.OUTPUT_SIZES:
                folder = Path(temporary) / str(width)
                visuals = media_text.prepare_visuals(folder, '제목 한 줄', '자막 한 줄', preset, width, height)
                self.assertEqual(visuals['scale'], width / 720)
                self.assertEqual(visuals['title_size'], 48)  # CapCut text size stays on the reference canvas
                with Image.open(folder / 'header.png') as header:
                    self.assertEqual(header.size, (width, height))
                    boxes[width] = [header.getbbox()]
                with Image.new('RGBA', (width, height)) as blank:
                    visuals['title_layer'] = blank.copy()
                media_text.save_caption_overlay(folder / 'caption.png', '자막 한 줄', visuals, preset, width, height)
                with Image.open(folder / 'caption.png') as caption:
                    boxes[width].append(caption.getbbox())
        for small, large in zip(boxes[720], boxes[1080]):
            for a, b in zip(small, large):
                self.assertAlmostEqual(a * 1.5, b, delta=4)
        caption = boxes[1080][1]
        self.assertAlmostEqual((caption[1] + caption[3]) / 2, 1920 * preset['caption_y'], delta=8)

    def test_default_font_is_the_os_font_and_unknown_keys_fail(self):
        self.assertEqual(media_text.font_plan('gothic', '가나다'), (media_text.font_path('가나다'), {}, None))
        for value in ('Comic Sans', '', None, 3):
            with self.assertRaises(ValueError):
                media_text.font_plan(value, '가나다')
        with self.assertRaises(ValueError):
            media._validated({**OPTIONS}, {**DEFAULT_PRESETS[0], 'font': '../x'}, {'duration': 6.0})

    def test_bundled_fonts_exist_with_licenses_and_draw_distinct_glyphs(self):
        from PIL import ImageFont
        masks = set()
        for key, name in media_text.RENDER_FONTS.items():
            if name is None:
                continue
            self.assertEqual(media_text.font_plan(key, '가나다 ABC 123'), (media_text.FONT_DIR / name, {}, None))
            self.assertTrue((media_text.FONT_DIR / (name.split('-')[0] + '-OFL.txt')).is_file(), name)
            masks.add(bytes(ImageFont.truetype(str(media_text.FONT_DIR / name), 40).getmask('가나다')))
        self.assertEqual(len(masks), 4)
        self.assertTrue((media_text.FONT_DIR / 'PROVENANCE.md').is_file())

    def test_only_missing_characters_are_substituted_with_a_visible_warning(self):
        bold, system = media_text.FONT_DIR / 'Pretendard-Bold.otf', media_text.font_path('가')
        # Do Hyeon has the KS X 1001 syllables only; Pretendard has all modern Hangul.
        path, substitutes, warning = media_text.font_plan('do-hyeon', '똠방각하 · 끝')
        self.assertEqual((path, substitutes), (media_text.FONT_DIR / 'DoHyeon-Regular.ttf', {'똠': bold, '·': bold}))
        self.assertIn('도현', warning)
        self.assertIn('똠 ·', warning)
        # A Han character is in neither bundled face, but the OS font can draw it.
        path, substitutes, warning = media_text.font_plan('jua', '漢 표기')
        self.assertEqual((path, substitutes), (media_text.FONT_DIR / 'Jua-Regular.ttf', {'漢': system}))
        self.assertIn('漢', warning)
        # A glyph no available font has is left exactly as with the default font: no claim, no warning.
        self.assertEqual(media_text.font_plan('black-han-sans', '좋아요 \U0001F600'),
                         (media_text.FONT_DIR / 'BlackHanSans-Regular.ttf', {}, None))

    def test_substituted_characters_are_really_drawn_with_the_other_face(self):
        from PIL import ImageDraw, ImageFont
        preset = {**DEFAULT_PRESETS[0], 'font': 'black-han-sans', 'caption_style': 'outline', 'title_style': 'plain'}
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            visuals = media_text.prepare_visuals(folder, '가·나', '', preset, 720, 1280, extra_text='가·나\n둘째 줄')
            self.assertEqual(set(visuals['caption_substitutes']), {'·'})
            self.assertIn('·', visuals['font_warning'])
            with Image.new('RGBA', (720, 1280)) as blank:
                visuals['title_layer'] = blank.copy()
            for name, text in (('mixed.png', '가·나'), ('lines.png', '가·나\n둘째 줄')):
                media_text.save_caption_overlay(folder / name, text, visuals, preset, 720, 1280)
            with Image.open(folder / 'mixed.png') as mixed, Image.open(folder / 'lines.png') as lines:
                box, tall = mixed.getbbox(), lines.getbbox()
                # The middle dot is drawn (not a wide missing-glyph box) between both syllables.
                column = mixed.crop((box[0], box[1], box[2], box[3]))
                self.assertGreater(box[2] - box[0], 2 * preset['font_size'])
                self.assertAlmostEqual((box[0] + box[2]) / 2, 360, delta=3)
                self.assertAlmostEqual((box[1] + box[3]) / 2, 1280 * preset['caption_y'], delta=preset['font_size'] / 2)
                self.assertGreater(tall[3] - tall[1], 1.6 * (box[3] - box[1]))
                self.assertTrue(column.getchannel('A').getextrema()[1] == 255)
            # Without the substitute the same text draws the face's own missing-glyph box instead.
            face = ImageFont.truetype(str(media_text.FONT_DIR / 'BlackHanSans-Regular.ttf'), preset['font_size'])
            with Image.new('RGBA', (720, 1280)) as plain:
                media_text.draw_text(ImageDraw.Draw(plain), (360, 640), '가·나', face, {}, fill='#FFFFFF', stroke_width=3)
                with Image.new('RGBA', (720, 1280)) as fixed:
                    media_text.draw_text(ImageDraw.Draw(fixed), (360, 640), '가·나', face, visuals['caption_substitutes'], fill='#FFFFFF', stroke_width=3)
                    self.assertNotEqual(plain.tobytes(), fixed.tobytes())

    def test_missing_font_file_never_fails_the_render(self):
        with tempfile.TemporaryDirectory() as empty, patch.object(media_text, 'FONT_DIR', Path(empty)):
            path, substitutes, warning = media_text.font_plan('jua', '가나다')
        self.assertEqual((path, substitutes), (media_text.font_path('가나다'), {}))
        self.assertIn('기본 고딕', warning)


class ManualCueTests(unittest.TestCase):
    def test_quantizes_to_frames_and_keeps_explicit_lines(self):
        cues = media.manual_cues([{'start': 0, 'end': 0.5, 'text': '  첫   줄 \n\n 둘째 줄 '},
                                  {'start': 0.5, 'end': 1.234, 'text': '끝'}], 60)
        self.assertEqual(cues, [{'text': '첫 줄\n둘째 줄', 'start': 0.0, 'end': 0.5},
                                {'text': '끝', 'start': 0.5, 'end': 37 / 30}])
        # A float-noise end just past the clip is clamped, not rejected.
        self.assertEqual(media.manual_cues([{'start': 1.0, 'end': 2.04, 'text': '끝'}], 60)[0]['end'], 2.0)

    def test_rejects_overlap_out_of_range_short_blank_and_malformed(self):
        ok = {'start': 0, 'end': 1, 'text': '자막'}
        cases = {
            '겹칩니다': [ok, {'start': 0.5, 'end': 1.5, 'text': '겹침'}],
            '선택 구간보다': [{'start': 1, 'end': 2.5, 'text': '넘침'}],
            '너무 짧습니다': [{'start': 1, 'end': 1.02, 'text': '짧음'}],
            '1~3행': [{'start': 0, 'end': 1, 'text': '1\n2\n3\n4'}],
            '형식': [{'start': 0, 'end': 1}],
            '유효한 숫자': [{'start': '0', 'end': 1, 'text': '문자열 시간'}],
            '120': [{'start': 0, 'end': 1, 'text': '가' * 121}],
        }
        for expected, value in cases.items():
            with self.subTest(expected=expected), self.assertRaises(ValueError) as caught:
                media.manual_cues(value, 60)
            self.assertIn(expected, str(caught.exception))
        for value in (None, [], 'text', [ok] * (media.MAX_CUES + 1)):
            with self.assertRaises(ValueError):
                media.manual_cues(value, 60)
        with self.assertRaises(ValueError):
            media.manual_cues([{'start': 0, 'end': 1, 'text': ' \n '}], 60)

    def test_windows_speech_cannot_be_combined_with_manual_timing(self):
        with self.assertRaises(ValueError):
            media._validated({**OPTIONS, 'tts_mode': 'windows', 'voice_id': 'v', 'cues': [{'start': 0, 'end': 1, 'text': '자막'}]},
                             DEFAULT_PRESETS[0], {'duration': 6.0})


class RenderChoiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='clip-render-options-')
        cls.root = Path(cls.tmp.name)
        (cls.root / 'tmp').mkdir()
        cls.source = cls.root / 'source.mp4'
        media.generate_demo_source(cls.source)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def render(self, name, options, preset):
        folder = self.root / name
        folder.mkdir()
        result = supervised_render(self.source, folder, options, preset, lambda *args: None,
                                   budget=255 * 1024 * 1024, timeout=180, disk_root=self.root, reserve_free=0)
        media._run([media.ffmpeg_executable(), '-nostdin', '-v', 'error', '-xerror', '-threads', '2',
                    '-i', str(folder / 'video.mp4'), '-f', 'null', '-'], timeout=120)
        return folder, result

    def test_1080_render_with_display_font_under_unchanged_worker_limits(self):
        preset = {**DEFAULT_PRESETS[0], 'font': 'black-han-sans', 'caption_style': 'outline'}
        folder, result = self.render('full-hd', {**OPTIONS, 'width': 1080, 'height': 1920}, preset)
        self.assertEqual((result['width'], result['height'], result['timing_mode']), (1080, 1920, 'estimated'))
        info = media.probe_media(folder / 'video.mp4')
        self.assertEqual((info['width'], info['height'], info['has_audio']), (1080, 1920, True))
        self.assertAlmostEqual(info['duration'], 2.0, delta=0.08)
        self.assertEqual(result['poster_file'], 'poster.jpg')
        with Image.open(folder / 'poster.jpg') as poster:
            self.assertEqual(poster.size, (360, 640))
        self.assertTrue((folder / 'capcut' / 'draft_content.json').is_file())
        import json
        receipt = json.loads((folder / 'render-info.json').read_text(encoding='utf-8'))
        self.assertEqual((receipt['width'], receipt['height'], receipt['font_name']), (1080, 1920, 'Black Han Sans'))
        self.assertFalse(any('글꼴' in warning for warning in result['warnings']))

    def test_default_render_is_still_720_with_the_os_font(self):
        folder, result = self.render('default', copy.deepcopy(OPTIONS), DEFAULT_PRESETS[0])
        self.assertEqual((result['width'], result['height']), (720, 1280))
        info = media.probe_media(folder / 'video.mp4')
        self.assertEqual((info['width'], info['height']), (720, 1280))
        import json
        receipt = json.loads((folder / 'render-info.json').read_text(encoding='utf-8'))
        from PIL import ImageFont
        self.assertEqual(receipt['font_name'], ImageFont.truetype(str(media_text.font_path('가')), 20).getname()[0])

    def test_manual_cues_drive_srt_exactly_and_are_labelled(self):
        cues = [{'start': 0.2, 'end': 0.9, 'text': '직접 맞춘 첫 줄'}, {'start': 1.1, 'end': 1.9, 'text': '둘째 줄\n두 행 자막'}]
        folder, result = self.render('manual', {**OPTIONS, 'cues': cues}, DEFAULT_PRESETS[0])
        self.assertEqual(result['timing_mode'], 'manual')
        self.assertTrue(any('자막 편집기의 값' in warning for warning in result['warnings']))
        self.assertFalse(any('추정값' in warning for warning in result['warnings']))
        srt = (folder / 'subtitles.srt').read_text(encoding='utf-8-sig')
        self.assertIn('00:00:00,200 --> 00:00:00,900\n직접 맞춘 첫 줄\n', srt)
        self.assertIn('00:00:01,100 --> 00:00:01,900\n둘째 줄\n두 행 자막\n', srt)
        self.assertNotIn('첫 번째 자막입니다', srt)
        import json
        receipt = json.loads((folder / 'render-info.json').read_text(encoding='utf-8'))
        self.assertEqual([(cue['start'], cue['end']) for cue in receipt['cues']], [(0.2, 0.9), (1.1, 1.9)])
        self.assertNotIn('cues', json.loads((folder / 'capcut' / 'clipworkbench_manifest.json').read_text(encoding='utf-8')))

    def test_audio_that_starts_late_still_fills_the_selected_range(self):
        # Joined clips and some recordings carry audio whose first sample is later than the first
        # frame. The extracted range audio used to come out shorter than the range, and the whole
        # job then failed while building the editable draft (reproduced on release 2289c86).
        import wave
        late = self.root / 'late-audio.mp4'
        media._run([media.ffmpeg_executable(), '-nostdin', '-v', 'error', '-y',
                    '-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=30:duration=4',
                    '-itsoffset', '0.06', '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=44100:duration=3.9',
                    '-map', '0:v', '-map', '1:a', '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p',
                    '-c:a', 'aac', '-shortest', str(late)], timeout=120)
        legacy = self.root / 'legacy.wav'   # the previous extraction, to prove the fixture reproduces the fault
        media._run([media.ffmpeg_executable(), '-nostdin', '-v', 'error', '-y', '-ss', '0', '-i', str(late),
                    '-map', '0:a:0', '-vn', '-af', 'apad=whole_dur=2', '-t', '2', '-ac', '2', '-ar', '48000',
                    '-c:a', 'pcm_s16le', str(legacy)], timeout=60)
        with wave.open(str(legacy)) as audio:
            self.assertLess(audio.getnframes(), 96000, 'fixture must give short range audio without the fix')
        folder = self.root / 'late'
        folder.mkdir()
        result = supervised_render(late, folder, copy.deepcopy(OPTIONS), DEFAULT_PRESETS[0], lambda *args: None,
                                   budget=255 * 1024 * 1024, timeout=180, disk_root=self.root, reserve_free=0)
        self.assertEqual((result['width'], result['height']), (720, 1280))
        with wave.open(str(folder / 'capcut' / 'media' / 'original-audio.wav')) as audio:
            self.assertEqual((audio.getframerate(), audio.getnframes()), (48000, 96000))   # exactly the 2.0 s range
        info = media.probe_media(folder / 'video.mp4')
        self.assertTrue(info['has_audio'])
        self.assertAlmostEqual(info['duration'], 2.0, delta=0.08)

    def test_draft_carries_only_the_selected_range(self):
        import json
        folder, result = self.render('range-only', {**OPTIONS, 'start': 3.0, 'end': 5.0}, DEFAULT_PRESETS[0])
        clip = folder / 'capcut' / 'media' / 'source.mp4'
        info = media.probe_media(clip)
        self.assertFalse(info['has_audio'])                     # sound stays on the original-audio track
        self.assertGreaterEqual(info['duration'], 2.0)
        self.assertLess(info['duration'], 2.7)                  # the 2 s range + short handle, not the 6 s source
        self.assertNotEqual(media._sha256(clip), media._sha256(self.source))
        draft = json.loads((folder / 'capcut' / 'draft_content.json').read_text(encoding='utf-8'))
        track = next(t for t in draft['tracks'] if t.get('name') == '원본 영상')
        self.assertEqual(track['segments'][0]['source_timerange'], {'start': 0, 'duration': 2_000_000})
        self.assertFalse(any(path.name.startswith('range-source') for path in folder.rglob('*')))
        receipt = json.loads((folder / 'render-info.json').read_text(encoding='utf-8'))
        self.assertEqual((receipt['start'], receipt['source_sha256']), (3.0, media._sha256(self.source)))

    def test_source_larger_than_the_job_budget_renders_a_short_range(self):
        # The job folder no longer holds a whole copy of the upload, so a source bigger than
        # the per-job budget renders as long as the selected range fits.
        big = self.root / 'big-source.mp4'
        media._run([media.ffmpeg_executable(), '-nostdin', '-v', 'error', '-y', '-f', 'lavfi',
                    '-i', 'testsrc2=size=1280x720:rate=30:duration=8', '-f', 'lavfi', '-i', 'sine=duration=8',
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-b:v', '12M', '-pix_fmt', 'yuv420p',
                    '-c:a', 'aac', '-shortest', str(big)], timeout=120)
        budget = 6 * 1024 * 1024
        self.assertGreater(big.stat().st_size, budget)
        folder = self.root / 'big'
        folder.mkdir()
        result = supervised_render(big, folder, {**OPTIONS, 'start': 1.0, 'end': 2.0}, DEFAULT_PRESETS[0],
                                   lambda *args: None, budget=budget, timeout=180, disk_root=self.root, reserve_free=0)
        self.assertEqual((result['width'], result['height']), (720, 1280))
        self.assertTrue((folder / 'capcut' / 'draft_content.json').is_file())

    def test_unsupported_sizes_are_rejected(self):
        for size in ((1920, 1080), (1080, 1280), (720, 1920), (1440, 2560), ('1080', 1920)):
            with self.subTest(size=size), self.assertRaises(ValueError):
                media._validated({**OPTIONS, 'width': size[0], 'height': size[1]}, DEFAULT_PRESETS[0], {'duration': 6.0})


class RenderChoiceApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        # A mocked executor never releases its job reservation; keep each one small.
        # Validation cases exceed the normal three-renders-per-minute admission rate.
        self.app = create_web_app(self.root / 'data', public_origin=ORIGIN, secret_file=self.root / 'key',
                                  limits=dataclasses.replace(WebLimits(), reserve_free_bytes=0,
                                                             job_reserve_bytes=64 * 1024 * 1024,
                                                             renders_per_minute=100))
        self.client = TestClient(self.app, base_url=ORIGIN)
        self.headers = {'Origin': ORIGIN, 'X-Clip-Token': self.client.get('/api/session').json()['token']}
        source = self.root / 'demo.mp4'
        media.generate_demo_source(source)
        response = self.client.post('/api/media', files={'file': ('demo.mp4', source.read_bytes(), 'video/mp4')}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.asset = response.json()

    def tearDown(self):
        self.client.close()
        self.app.close()
        self.tmp.cleanup()

    def job(self, **body):
        return self.client.post('/api/jobs', headers=self.headers,
                                json={'asset_id': self.asset['id'], 'preset_id': 'clean', 'end': 1.0, **body})

    def test_job_quality_and_cues_are_validated_before_queueing(self):
        with patch.object(self.app.executor, 'submit') as submit:
            default = self.job()
            self.assertEqual(default.status_code, 200, default.text)
            options = default.json()['options']
            self.assertEqual((options['width'], options['height']), (720, 1280))
            self.assertNotIn('cues', options)
            self.assertNotIn('quality', options)
            cues = [{'start': 0, 'end': 0.5, 'text': '직접 자막'}]
            full = self.job(quality='1080p', cues=cues)
            self.assertEqual(full.status_code, 200, full.text)
            options = full.json()['options']
            self.assertEqual((options['width'], options['height'], options['cues']), (1080, 1920, cues))
            self.assertEqual(submit.call_args.args[3]['cues'], cues)
            self.assertEqual(submit.call_count, 2)
            for body in ({'quality': '4k'}, {'quality': 1080}, {'cues': []}, {'cues': [{'start': 0, 'end': 1}]},
                         {'cues': [{'start': 0, 'end': 1, 'text': '자막', 'style': 'x'}]},
                         {'cues': [{'start': -1, 'end': 1, 'text': '자막'}]},
                         {'cues': cues, 'tts_mode': 'windows', 'script': '대본', 'voice_id': 'v'}):
                with self.subTest(body=body):
                    self.assertEqual(self.job(**body).status_code, 422)
            overlap = self.job(cues=[{'start': 0, 'end': 0.6, 'text': '하나'}, {'start': 0.3, 'end': 0.9, 'text': '둘'}])
            self.assertEqual(overlap.status_code, 400)
            self.assertIn('겹칩니다', overlap.json()['detail'])
            beyond = self.job(cues=[{'start': 0.5, 'end': 3, 'text': '구간 밖'}])
            self.assertEqual(beyond.status_code, 400)
            self.assertIn('선택 구간보다', beyond.json()['detail'])
            self.assertEqual(submit.call_count, 2)

    def test_real_web_job_renders_1080_with_manual_cues(self):
        response = self.job(quality='1080p', title='웹 1080 출력', script='대본은 그대로 보관',
                            cues=[{'start': 0.1, 'end': 0.9, 'text': '직접 맞춘 자막'}])
        self.assertEqual(response.status_code, 200, response.text)
        job_id = response.json()['id']
        job = None
        for _ in range(360):
            job = self.client.get('/api/jobs/' + job_id).json()
            if job['status'] not in {'queued', 'running'}:
                break
            time.sleep(.25)
        self.assertEqual(job['status'], 'completed', job)
        self.assertEqual((job['result']['width'], job['result']['height'], job['result']['timing_mode']), (1080, 1920, 'manual'))
        srt = self.client.get(job['downloads']['subtitles']).content.decode('utf-8-sig')
        self.assertIn('00:00:00,100 --> 00:00:00,900\n직접 맞춘 자막', srt)

    def test_preset_font_is_optional_and_legacy_shape_is_preserved(self):
        legacy = copy.deepcopy(DEFAULT_PRESETS[0])
        legacy.pop('id')
        saved = self.client.post('/api/presets', json=legacy, headers=self.headers).json()
        self.assertNotIn('font', saved)
        chosen = self.client.post('/api/presets', json={**legacy, 'name': '검은고딕', 'font': 'black-han-sans'}, headers=self.headers).json()
        self.assertEqual(chosen['font'], 'black-han-sans')
        listed = {item['id']: item for item in self.client.get('/api/presets').json()['items']}
        self.assertEqual(listed[chosen['id']]['font'], 'black-han-sans')
        self.assertNotIn('font', listed[saved['id']])
        updated = self.client.put('/api/presets/' + chosen['id'], json={**legacy, 'name': '주아', 'font': 'jua'}, headers=self.headers)
        self.assertEqual((updated.status_code, updated.json()['font']), (200, 'jua'))
        for font in ('Arial', '', None, 3, '../x'):
            with self.subTest(font=font):
                self.assertEqual(self.client.post('/api/presets', json={**legacy, 'font': font}, headers=self.headers).status_code, 422)
        with patch.object(self.app.executor, 'submit') as submit:
            job = self.job(preset_id=chosen['id'])
            self.assertEqual(job.status_code, 200, job.text)
            self.assertEqual(submit.call_args.args[-1]['font'], 'jua')


if __name__ == '__main__':
    unittest.main()

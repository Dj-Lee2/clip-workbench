"""Background music and explicit volumes (user-uploaded music only; no library, no provider).

Real FFmpeg renders under the unchanged web worker limits. Without a music choice the job
request, stored options and audio mix stay exactly as before.
"""
import copy
import dataclasses
import json
import re
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from clipworkbench import media
from clipworkbench.storage import DEFAULT_PRESETS
from clipworkbench.web import WebLimits, create_web_app, supervised_render

ORIGIN = 'https://video.example.test'
OPTIONS = {'project_name': '배경음악 검증', 'title': '배경음악 검증', 'script': '첫 줄\n둘째 줄',
           'start': 0.0, 'end': 2.0, 'mute_original': False, 'tts_mode': 'none', 'voice_id': None,
           'width': 720, 'height': 1280, 'fps': 30}


def make_tune(path: Path, seconds: float = 3.0):
    media._run([media.ffmpeg_executable(), '-nostdin', '-v', 'error', '-y', '-f', 'lavfi',
                '-i', f'sine=frequency=523:duration={seconds}', '-c:a', 'libmp3lame', '-b:a', '128k', str(path)],
               timeout=60)


def mean_volume(path: Path) -> float:
    result = media._run([media.ffmpeg_executable(), '-nostdin', '-v', 'info', '-i', str(path), '-map', '0:a:0',
                         '-af', 'volumedetect', '-f', 'null', '-'], timeout=60)
    found = re.search(r'mean_volume:\s*(-?[\d.]+|-inf) dB', result.stderr.decode('utf-8', 'replace'))
    return float('-inf') if not found or found[1] == '-inf' else float(found[1])


class MusicRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='clip-music-')
        cls.root = Path(cls.tmp.name)
        cls.source = cls.root / 'source.mp4'
        media.generate_demo_source(cls.source)
        cls.tune = cls.root / 'tune.mp3'
        make_tune(cls.tune)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def render(self, name, options):
        folder = self.root / name
        folder.mkdir()
        result = supervised_render(self.source, folder, options, DEFAULT_PRESETS[0], lambda *args: None,
                                   budget=255 * 1024 * 1024, timeout=180, disk_root=self.root, reserve_free=0)
        return folder, result

    def music_options(self, **extra):
        return {**copy.deepcopy(OPTIONS), 'music_asset_id': 'a' * 32, '_music_path': str(self.tune), **extra}

    def draft_track(self, folder, name):
        draft = json.loads((folder / 'capcut' / 'draft_content.json').read_text(encoding='utf-8'))
        return next((track for track in draft['tracks'] if track.get('name') == name), None)

    def test_music_is_mixed_cut_to_the_range_and_kept_as_its_own_draft_track(self):
        folder, result = self.render('music', self.music_options(music_volume=40, original_volume=50))
        receipt = json.loads((folder / 'render-info.json').read_text(encoding='utf-8'))
        self.assertEqual(receipt['audio_policy']['music_gain'], 0.4)
        self.assertEqual(receipt['audio_policy']['original_gain'], 0.5)
        with wave.open(str(folder / 'capcut' / 'media' / 'music.wav')) as audio:
            self.assertEqual((audio.getframerate(), audio.getnframes()), (48000, 96000))   # 3 s tune cut to the 2 s range
        track = self.draft_track(folder, '배경음악')
        self.assertIsNotNone(track)
        self.assertAlmostEqual(track['segments'][0]['volume'], 0.4)
        self.assertAlmostEqual(self.draft_track(folder, '원본 오디오')['segments'][0]['volume'], 0.5)
        self.assertNotIn('_music_path', json.dumps(receipt, ensure_ascii=False))
        self.assertFalse((folder / 'music.wav').exists())

    def test_short_music_loops_to_fill_a_longer_range(self):
        folder, _ = self.render('loop', self.music_options(end=5.0))
        with wave.open(str(folder / 'capcut' / 'media' / 'music.wav')) as audio:
            self.assertEqual(audio.getnframes(), 5 * 48000)
            frames = audio.readframes(audio.getnframes())
        # The 3 s tune is repeated: the 4th second still carries sound (not padded silence).
        fourth = frames[3 * 48000 * 4: 4 * 48000 * 4]
        self.assertGreater(max(abs(int.from_bytes(fourth[i:i + 2], 'little', signed=True)) for i in range(0, len(fourth), 400)), 1000)

    def test_music_is_audible_even_when_the_original_is_muted(self):
        muted, _ = self.render('muted', {**copy.deepcopy(OPTIONS), 'mute_original': True})
        with_music, _ = self.render('muted-music', self.music_options(mute_original=True, music_volume=60))
        self.assertLess(mean_volume(muted / 'video.mp4'), -80)   # digital silence (AAC reports about -91 dB)
        self.assertGreater(mean_volume(with_music / 'video.mp4'), -40)

    def test_without_music_the_mix_and_draft_are_unchanged(self):
        folder, result = self.render('plain', copy.deepcopy(OPTIONS))
        receipt = json.loads((folder / 'render-info.json').read_text(encoding='utf-8'))
        self.assertNotIn('music_gain', receipt['audio_policy'])
        self.assertEqual(receipt['audio_policy']['original_gain'], 1.0)
        self.assertIsNone(self.draft_track(folder, '배경음악'))

    def test_invalid_music_options_are_rejected(self):
        meta = {'duration': 6.0}
        for options in ({**OPTIONS, 'music_volume': 30},
                        {**OPTIONS, 'music_asset_id': 'a' * 32},
                        self.music_options(music_volume=101),
                        self.music_options(original_volume=-1),
                        self.music_options(music_volume=0.5)):
            with self.subTest(options={k: v for k, v in options.items() if 'music' in k or 'volume' in k}), self.assertRaises(ValueError):
                media._validated(copy.deepcopy(options), DEFAULT_PRESETS[0], meta)

    def test_probe_audio_accepts_music_and_rejects_video_only_files(self):
        info = media.probe_audio(self.tune)
        self.assertEqual((info['kind'], info['width'], info['height'], info['has_audio']), ('audio', 0, 0, True))
        self.assertAlmostEqual(info['duration'], 3.0, delta=0.1)
        silent = self.root / 'silent.mp4'
        media._run([media.ffmpeg_executable(), '-nostdin', '-v', 'error', '-y', '-f', 'lavfi',
                    '-i', 'color=c=black:size=64x64:rate=30:duration=1', '-an', '-c:v', 'libx264', str(silent)], timeout=60)
        with self.assertRaises(ValueError):
            media.probe_audio(silent)


class MusicApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = create_web_app(self.root / 'data', public_origin=ORIGIN, secret_file=self.root / 'key',
                                  limits=dataclasses.replace(WebLimits(), reserve_free_bytes=0,
                                                             job_reserve_bytes=64 * 1024 * 1024,
                                                             renders_per_minute=100))
        self.client = TestClient(self.app, base_url=ORIGIN)
        self.headers = {'Origin': ORIGIN, 'X-Clip-Token': self.client.get('/api/session').json()['token']}
        source = self.root / 'demo.mp4'
        media.generate_demo_source(source)
        self.video = self.upload('demo.mp4', source.read_bytes())
        tune = self.root / 'tune.mp3'
        make_tune(tune)
        self.music = self.upload('노래.mp3', tune.read_bytes())

    def tearDown(self):
        self.client.close()
        self.app.close()
        self.tmp.cleanup()

    def upload(self, name, data):
        response = self.client.post('/api/media', files={'file': (name, data, 'application/octet-stream')}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def job(self, **body):
        return self.client.post('/api/jobs', headers=self.headers,
                                json={'asset_id': self.video['id'], 'preset_id': 'clean', 'end': 1.0, **body})

    def test_music_upload_is_an_audio_asset_without_a_server_path(self):
        self.assertEqual((self.music['kind'], self.music['width'], self.music['height']), ('audio', 0, 0))
        self.assertNotIn('path', self.music)
        items = {item['id']: item for item in self.client.get('/api/media').json()['items']}
        self.assertEqual(items[self.music['id']]['kind'], 'audio')
        self.assertNotIn('kind', items[self.video['id']])
        bad = self.client.post('/api/media', files={'file': ('노래.flac', b'fLaC', 'audio/flac')}, headers=self.headers)
        self.assertEqual(bad.status_code, 400)
        self.assertIn('MP3', bad.json()['detail'])
        broken = self.client.post('/api/media', files={'file': ('broken.mp3', b'not audio', 'audio/mpeg')}, headers=self.headers)
        self.assertEqual(broken.status_code, 400)
        self.assertIn('음악 파일을 읽을 수 없습니다', broken.json()['detail'])

    def test_music_choice_is_validated_and_stored_only_when_made(self):
        with patch.object(self.app.executor, 'submit') as submit:
            plain = self.job()
            self.assertEqual(plain.status_code, 200, plain.text)
            for key in ('music_asset_id', 'music_volume', 'original_volume'):
                self.assertNotIn(key, plain.json()['options'])
            self.assertNotIn('_music_path', submit.call_args.args[3])
            chosen = self.job(music_asset_id=self.music['id'], music_volume=35, original_volume=70)
            self.assertEqual(chosen.status_code, 200, chosen.text)
            options = chosen.json()['options']
            self.assertEqual((options['music_asset_id'], options['music_volume'], options['original_volume']),
                             (self.music['id'], 35, 70))
            self.assertNotIn('_music_path', json.dumps(chosen.json(), ensure_ascii=False))
            self.assertTrue(submit.call_args.args[3]['_music_path'].endswith('.mp3'))
            # The music is in use by the queued job (the mocked executor never runs it).
            self.assertTrue({item['id']: item for item in self.client.get('/api/media').json()['items']}[self.music['id']]['in_use'])
            self.assertEqual(self.client.delete('/api/media/' + self.music['id'], headers=self.headers).status_code, 409)
            for body, status in (({'asset_id': self.music['id']}, 400),
                                 ({'music_asset_id': self.video['id']}, 400),
                                 ({'music_volume': 30}, 400),
                                 ({'music_asset_id': self.music['id'], 'music_volume': 101}, 422),
                                 ({'music_asset_id': self.music['id'], 'music_volume': 0.5}, 422),
                                 ({'original_volume': '50'}, 422),
                                 ({'music_asset_id': 'b' * 32}, 404)):
                with self.subTest(body=body):
                    self.assertEqual(self.job(**body).status_code, status)
            self.assertEqual(submit.call_count, 2)

    def test_real_web_job_with_music(self):
        response = self.job(music_asset_id=self.music['id'], music_volume=50, mute_original=True)
        self.assertEqual(response.status_code, 200, response.text)
        job_id = response.json()['id']
        job = None
        for _ in range(360):
            job = self.client.get('/api/jobs/' + job_id).json()
            if job['status'] not in {'queued', 'running'}:
                break
            time.sleep(.25)
        self.assertEqual(job['status'], 'completed', job)
        video = self.client.get(job['downloads']['video'])
        path = self.root / 'out.mp4'
        path.write_bytes(video.content)
        self.assertGreater(mean_volume(path), -40)
        self.assertEqual(self.client.delete('/api/media/' + self.music['id'], headers=self.headers).status_code, 200)


if __name__ == '__main__':
    unittest.main()

"""Explicit local speech-to-text (owner-approved 2026-11-17).

The recogniser itself runs in a separate interpreter; these tests use a stand-in executable for
the API contract and run the real one only when it is installed on this machine.
"""
import dataclasses
import json
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from clipworkbench import asr, media
from clipworkbench.web import WebLimits, create_web_app

ORIGIN = 'https://video.example.test'
CANNED = {"language": "ko", "duration": 3.0, "segments": [
    {"start": 0.2, "end": 2.6, "text": "안녕하세요 반갑습니다. 오늘은 $1,745 이야기",
     "words": [{"start": 0.2, "end": 0.7, "text": " 안녕하세요"}, {"start": 0.75, "end": 1.2, "text": " 반갑습니다."},
               {"start": 1.9, "end": 2.1, "text": " 오늘은"}, {"start": 2.1, "end": 2.3, "text": " $1"},
               {"start": 2.3, "end": 2.4, "text": ",745"}, {"start": 2.4, "end": 2.6, "text": " 이야기"}]}]}


def fake_home(root: Path, output: dict, exit_code: int = 0) -> Path:
    home = root / 'asr'
    (home / 'venv' / 'bin').mkdir(parents=True)
    (home / 'models' / asr.MODEL_NAME).mkdir(parents=True)
    (home / 'models' / asr.MODEL_NAME / 'model.bin').write_bytes(b'stand-in')
    python = home / 'venv' / 'bin' / 'python'
    python.write_text('#!/bin/sh\ncat > "$HOME/request.json"\nprintf \'%s\' ' + "'" + json.dumps(output, ensure_ascii=False) + "'" + f'\nexit {exit_code}\n', encoding='utf-8')
    python.chmod(python.stat().st_mode | stat.S_IXUSR)
    return home


class CueGroupingTests(unittest.TestCase):
    def test_words_become_short_frame_aligned_lines(self):
        cues = asr.cues_from_result(CANNED, 3.0)
        self.assertEqual([cue['text'] for cue in cues], ['안녕하세요 반갑습니다.', '오늘은 $1,745 이야기'])
        for cue in cues:
            self.assertAlmostEqual(cue['start'] * 30, round(cue['start'] * 30), places=3)
            self.assertLessEqual(len(cue['text']), 120)
        self.assertLess(cues[0]['end'], cues[1]['start'] + 1e-9)

    def test_long_speech_is_split_and_kept_inside_the_range(self):
        words = [{"start": i * 0.3, "end": i * 0.3 + 0.25, "text": " 단어" + str(i)} for i in range(40)]
        cues = asr.cues_from_result({"segments": [{"start": 0, "end": 12, "text": "", "words": words}]}, 10.0)
        self.assertTrue(all(len(cue['text']) <= asr.MAX_LINE + 6 for cue in cues))
        self.assertTrue(all(cue['end'] <= 10.0 for cue in cues))
        self.assertTrue(all(b['start'] >= a['end'] for a, b in zip(cues, cues[1:])))
        self.assertEqual(asr.cues_from_result({"segments": []}, 5.0), [])


class AsrApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = create_web_app(self.root / 'data', public_origin=ORIGIN, secret_file=self.root / 'key',
                                  limits=dataclasses.replace(WebLimits(), reserve_free_bytes=0, renders_per_minute=100))
        self.client = TestClient(self.app, base_url=ORIGIN)
        self.headers = {'Origin': ORIGIN, 'X-Clip-Token': self.client.get('/api/session').json()['token']}
        source = self.root / 'demo.mp4'
        media.generate_demo_source(source)
        self.asset = self.client.post('/api/media', files={'file': ('demo.mp4', source.read_bytes(), 'video/mp4')}, headers=self.headers).json()

    def tearDown(self):
        self.client.close()
        self.app.close()
        self.tmp.cleanup()

    def post(self, **body):
        return self.client.post('/api/asr', headers=self.headers, json={'asset_id': self.asset['id'], **body})

    def test_unavailable_without_an_installed_recogniser(self):
        with patch.object(asr, 'ASR_HOME', self.root / 'missing'):
            self.assertEqual(self.client.get('/api/bootstrap').json()['asr'], {'ready': False, 'model': None})
            self.assertEqual(self.post(end=2.0).status_code, 503)

    def test_returns_editable_cues_and_validates_the_request(self):
        home = fake_home(self.root, CANNED)
        with patch.object(asr, 'ASR_HOME', home):
            self.assertTrue(self.client.get('/api/bootstrap').json()['asr']['ready'])
            response = self.post(start=1.0, end=4.0)
            self.assertEqual(response.status_code, 200, response.text)
            data = response.json()
            self.assertEqual([cue['text'] for cue in data['cues']], ['안녕하세요 반갑습니다.', '오늘은 $1,745 이야기'])
            self.assertIn('확인해 주세요', data['notice'])
            self.assertAlmostEqual(data['duration'], 3.0, places=3)
            self.assertEqual(list(self.root.joinpath('data').rglob('.asr-*')), [])   # temporary folder removed
            joined = self.post(start=0, end=1, segments=[{'start': 4, 'end': 5}, {'start': 0, 'end': 1}])
            self.assertEqual(joined.status_code, 200, joined.text)
            self.assertAlmostEqual(joined.json()['duration'], 2.0, places=3)
            for body, status in (({'start': 5.9, 'end': 6.0}, 400), ({'segments': [{'start': 0, 'end': 1}]}, 422),
                                 ({'asset_id': 'f' * 32}, 404), ({'start': 0, 'end': 1, 'extra': 1}, 422)):
                with self.subTest(body=body):
                    self.assertEqual(self.post(**body).status_code, status)

    def test_worker_failure_and_concurrency_are_reported(self):
        home = fake_home(self.root, {}, exit_code=3)
        with patch.object(asr, 'ASR_HOME', home):
            failed = self.post(end=2.0)
            self.assertEqual(failed.status_code, 503)
            self.assertNotIn(str(self.root), failed.text)
        home2 = self.root / 'second'
        home2.mkdir()
        with patch.object(asr, 'ASR_HOME', fake_home(home2, CANNED)):
            self.assertTrue(asr._LOCK.acquire())
            try:
                self.assertEqual(self.post(end=2.0).status_code, 429)
                job = self.client.post('/api/jobs', headers=self.headers, json={'asset_id': self.asset['id'], 'preset_id': 'clean', 'end': 1.0})
                self.assertEqual(job.status_code, 429)   # no render while recognising (shared memory limit)
            finally:
                asr._LOCK.release()

    def test_music_and_silent_sources_are_refused(self):
        silent = self.root / 'silent.mp4'
        media._run([media.ffmpeg_executable(), '-nostdin', '-v', 'error', '-y', '-f', 'lavfi',
                    '-i', 'color=c=black:size=64x64:rate=30:duration=2', '-an', '-c:v', 'libx264', str(silent)], timeout=60)
        asset = self.client.post('/api/media', files={'file': ('silent.mp4', silent.read_bytes(), 'video/mp4')}, headers=self.headers).json()
        with patch.object(asr, 'ASR_HOME', fake_home(self.root, CANNED)):
            response = self.client.post('/api/asr', headers=self.headers, json={'asset_id': asset['id']})
            self.assertEqual(response.status_code, 400)
            self.assertIn('소리가 없습니다', response.json()['detail'])


@unittest.skipUnless(asr.status()['ready'], 'local recogniser is not installed on this machine')
class InstalledRecogniserTests(unittest.TestCase):
    def test_real_recogniser_runs_end_to_end_on_a_tone(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'tone.mp4'
            media._run([media.ffmpeg_executable(), '-nostdin', '-v', 'error', '-y', '-f', 'lavfi',
                        '-i', 'color=c=black:size=64x64:rate=30:duration=3', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=3',
                        '-c:v', 'libx264', '-c:a', 'aac', '-shortest', str(source)], timeout=60)
            result = asr.transcribe(source, [(0.0, 3.0)], Path(tmp) / 'work')
            self.assertAlmostEqual(result['duration'], 3.0, places=3)
            self.assertIsInstance(result['cues'], list)
            self.assertFalse(asr.busy())


if __name__ == '__main__':
    unittest.main()

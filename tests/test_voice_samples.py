"""Public, fixed Gemini demos are static assets, never private narration."""
import dataclasses
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import wave
from unittest.mock import patch
from fastapi.testclient import TestClient
from clipworkbench.server import STATIC_DIR, create_app
from clipworkbench.web import create_web_app, WebLimits

ORIGIN = 'https://video.mnav.shop'
PREFIX = '/assets/voice-samples/v1/'
VOICES = ['Despina', 'Algieba', 'Kore']

class VoiceSamplesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = create_web_app(self.root/'data', public_origin=ORIGIN,
            secret_file=self.root/'key', limits=dataclasses.replace(WebLimits(), reserve_free_bytes=0))
        self.client = TestClient(self.app, base_url=ORIGIN)

    def tearDown(self):
        self.client.close()
        self.app.close()
        self.tmp.cleanup()

    def test_direct_gallery_entry_is_real_spa_and_private_routes_stay_private(self):
        self.assertEqual(self.client.get('/voices').status_code, 200)
        self.assertEqual(self.client.get('/voices').content, (STATIC_DIR/'index.html').read_bytes())
        self.assertEqual(self.app.workspace_count, 1)
        with TestClient(self.app, base_url=ORIGIN) as other:
            self.assertEqual(other.get('/api/tts/audio/'+'a'*32).status_code, 401)
            self.assertEqual(other.get('/voices-not-real').status_code, 401)
            self.assertFalse(other.cookies)

    def test_local_gallery_route_and_unknown_path(self):
        app = create_app(self.root/'local', allowed_hosts={'testserver'})
        with TestClient(app) as client:
            self.assertEqual(client.get('/voices').status_code, 200)
            self.assertEqual(client.get('/voices-not-real').status_code, 404)

    def test_all_fixed_samples_public_exact_range_and_no_inference(self):
        with patch('clipworkbench.tts_service.TTSService._http_provider', side_effect=AssertionError('No inference for samples')) as provider:
            response = self.client.get(PREFIX+'manifest.json')
            self.assertEqual(response.status_code, 200)
            manifest = response.json()
            self.assertEqual(manifest['schema_version'], 1)
            self.assertEqual(manifest['tempo'], 1)
            self.assertEqual(manifest['model'], 'gemini-3.8-flash-tts')
            self.assertEqual([row['id'] for row in manifest['voices']], VOICES)
            self.assertTrue(manifest['script'].startswith('안녕하세요. 클립작업실입니다.'))
            originals = Path(__file__).resolve().parents[1]/'frontend/public/assets/voice-samples/v1'
            self.assertEqual(json.loads((originals/'manifest.json').read_text()), manifest)
            for row in manifest['voices']:
                self.assertEqual(row['audio_url'], PREFIX+row['id']+'.wav')
                audio = self.client.get(row['audio_url'])
                self.assertEqual(audio.status_code, 200)
                self.assertTrue(audio.headers['content-type'].startswith('audio/'))
                self.assertIn('immutable', audio.headers['cache-control'])
                self.assertEqual(hashlib.sha256(audio.content).hexdigest(), row['sha256'])
                self.assertEqual(audio.content, (originals/(row['id']+'.wav')).read_bytes())
                with wave.open(io.BytesIO(audio.content), 'rb') as wav:
                    self.assertEqual((wav.getnchannels(), wav.getsampwidth(), wav.getframerate()), (1, 2, 24000))
                    self.assertAlmostEqual(wav.getnframes()/wav.getframerate(), row['duration_seconds'])
                    self.assertTrue(any(wav.readframes(wav.getnframes())))
                part = self.client.get(row['audio_url'], headers={'Range':'bytes=0-43'})
                self.assertEqual(part.status_code, 206)
                self.assertEqual(part.content, audio.content[:44])
            self.assertFalse(self.client.cookies)
            self.assertEqual(self.app.workspace_count, 0)
            with sqlite3.connect(self.root/'data/tts-budget.sqlite3') as conn:
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM requests').fetchone()[0], 0)
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM quota').fetchone()[0], 0)
            provider.assert_not_called()
            self.assertEqual(self.client.get(PREFIX+'unknown.wav').status_code, 404)

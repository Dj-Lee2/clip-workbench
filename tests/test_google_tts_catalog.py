"""Offline, collected stock catalog; synthetic provider integration only."""
import base64
import copy
import json
import io
from pathlib import Path
import subprocess
import struct
import tempfile
import time
import unittest
import zipfile
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from clipworkbench import tts_service as ts
from clipworkbench import media
from clipworkbench.server import create_app
from clipworkbench.tts import TTSRequest
from test_tts_service import CONFIG, body, result, wav


class CatalogTests(unittest.TestCase):
    def test_complete_catalog_canonical_ids_metadata(self):
        with tempfile.TemporaryDirectory() as root:
            service = ts.TTSService(Path(root), config=CONFIG)
            try:
                status = service.status()
                rows = status['voices']; ids = [v['id'] for v in rows]
                self.assertEqual(len(rows), 4150)
                self.assertEqual(len(set(ids)), 4150)
                self.assertEqual(sum(v['provider'] == 'gemini' for v in rows), 2114)
                self.assertEqual(sum(v['provider'] == 'google_cloud' for v in rows), 2036)
                for old in ['Despina', 'Algieba', 'Kore', 'Achernar']:
                    self.assertIn(old, ids); self.assertNotIn(old.lower(), ids)
                    self.assertNotIn('gcloud:' + old, ids)
                self.assertIn('ko-kr-advisor-1', ids)
                self.assertIn('gcloud:en-US-Casual-K', ids)
                self.assertTrue(all(set(v) == {'id', 'name', 'provider', 'family', 'language_code', 'gender', 'description', 'available', 'model'} for v in rows))
                self.assertTrue(all(v['available'] == (v['provider'] == 'gemini') for v in rows))
                self.assertEqual(status['default_voice_id'], 'Despina')
                self.assertEqual(status['tempos'], [0.9, 1.0, 1.1, 1.2])
                self.assertEqual(status['limits'], {'max_script_chars': 600, 'max_seconds': 180})
                self.assertEqual(len(status['providers']), 2)
                self.assertNotIn(CONFIG['api_key'], json.dumps(status))
            finally:
                service.close()

    def test_unknown_aliases_and_malformed_reject_before_accounting(self):
        with tempfile.TemporaryDirectory() as root:
            calls = []
            service = ts.TTSService(Path(root), config=CONFIG, provider=lambda p: calls.append(p))
            try:
                for voice in ['despina', 'ko-kr-unknown-999', 'gcloud:ko-KR-Unknown-A', 'gcloud:Achernar', '../Kore', '', 'Kore\n']:
                    with self.subTest(voice=voice), self.assertRaises(ValueError):
                        service.attempt('w', 'a', body(voice_id=voice))
                with service._db() as conn:
                    self.assertEqual(conn.execute('SELECT count(*) FROM requests').fetchone()[0], 0)
                    self.assertEqual(conn.execute('SELECT count(*) FROM quota').fetchone()[0], 0)
                self.assertEqual(calls, [])
            finally:
                service.close()

    def test_extended_provider_payload_and_private_saved_audio(self):
        with tempfile.TemporaryDirectory() as root:
            calls = []
            def provider(payload):
                calls.append(payload)
                return result()
            service = ts.TTSService(Path(root), config=CONFIG, provider=provider)
            try:
                b = body(voice_id='ko-kr-advisor-1')
                record = service.attempt('w', 'a', b)
                self.assertEqual(record['status'], 'completed')
                self.assertEqual(calls[0]['generationConfig']['speechConfig']['voiceConfig']['prebuiltVoiceConfig']['voiceName'], b['voice_id'])
                self.assertEqual(service.attempt('w', 'a', b), record)
                self.assertEqual(len(calls), 1)
                self.assertEqual(service.audio('w', record['audio_id'], script=b['script'], voice=b['voice_id'], tempo=1)[1], wav())
                with self.assertRaises(HTTPException): service.audio('other', record['audio_id'])
            finally:
                service.close()

    def test_catalog_validator_rejects_duplicates_and_invalid_records(self):
        from clipworkbench.tts_catalog import validate_catalog, CATALOG_DIR
        value = json.loads((CATALOG_DIR / 'gemini-voices.json').read_text())
        self.assertEqual(len(validate_catalog(value, 'gemini')), 2114)
        bad = copy.deepcopy(value); bad['voices'][1] = bad['voices'][0]
        with self.assertRaises(ValueError): validate_catalog(bad, 'gemini')
        for changes in ({'id': '../Kore'}, {'id': 'despina'}, {'provider': 'google_cloud'}, {'name': 'bad\x00'}, {'available': True}, {'model': 'other'}):
            bad = copy.deepcopy(value); bad['voices'][0].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError): validate_catalog(bad, 'gemini')

    def test_private_config_read_fail_closed(self):
        from test_google_cloud_transport import fixture
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'google-cloud-tts.json'
            _, config = fixture()
            path.write_text(json.dumps(config))
            path.chmod(0o644)
            service = ts.TTSService(Path(root), config=CONFIG)
            try:
                self.assertIsNone(service.cloud_config)
                self.assertTrue(service.status()['available'])
                self.assertNotIn(config['client_email'], json.dumps(service.status()))
            finally: service.close()
            path.chmod(0o600)
            self.assertIsNotNone(ts._load_cloud_config(path))
            path.write_text('{"type":"service_account","type":"other"}')
            self.assertIsNone(ts._load_cloud_config(path))
            path.unlink(); path.symlink_to(Path(root) / 'tts-budget.sqlite3')
            self.assertIsNone(ts._load_cloud_config(path))


class CloudIntegrationTests(unittest.TestCase):
    def setUp(self):
        # Deliberately synthetic; cryptographic/auth tests are separate.
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.calls = []
        self.response = {'audioContent': base64.b64encode(wav()).decode()}
        def provider(payload):
            self.calls.append(payload)
            if isinstance(self.response, Exception): raise self.response
            return self.response
        self.cloud_provider = provider
        self.validator = patch('clipworkbench.google_cloud_tts.validate_config', return_value={'test': 'synthetic'})
        self.validator.start()
        self.service = ts.TTSService(self.root, config=CONFIG, cloud_config={'test': 'synthetic'}, cloud_provider=provider, provider=lambda _: result())

    def tearDown(self):
        self.service.close(); self.validator.stop(); self.tmp.cleanup()

    def test_cloud_payload_canonicalization_receipt_and_shared_budget(self):
        original = wav(); ancillary = b'JUNK' + struct.pack('<I', 2) + b'xx'
        unusual = original[:4] + struct.pack('<I', len(original) + len(ancillary) - 8) + original[8:12] + ancillary + original[12:]
        self.response = {'audioContent': base64.b64encode(unusual).decode()}
        b = body(voice_id='gcloud:ko-KR-Chirp3-HD-Despina')
        record = self.service.attempt('w', 'a', b)
        self.assertEqual(record['status'], 'completed')
        self.assertEqual(self.calls, [{'input': {'text': b['script']}, 'voice': {'languageCode': 'ko-KR', 'name': 'ko-KR-Chirp3-HD-Despina'}, 'audioConfig': {'audioEncoding': 'LINEAR16', 'sampleRateHertz': 24000}}])
        self.assertEqual(self.service.audio('w', record['audio_id'])[1], original)
        self.assertEqual(self.service.attempt('w', 'a', b), record)
        self.service.attempt('w', 'a', body())
        with self.service._db() as conn:
            self.assertEqual(tuple(conn.execute("SELECT requests,tokens FROM quota WHERE scope='global'").fetchone()), (2, 8192))
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(all(v['available'] for v in self.service.status()['voices']))

    def test_cloud_all_nine_families_and_local_tempo(self):
        voices = ['ko-KR-Chirp3-HD-Despina', 'ko-KR-Neural2-A', 'ko-KR-Wavenet-A', 'ko-KR-Standard-A', 'en-US-Studio-O', 'en-US-Chirp-HD-F', 'en-US-Polyglot-1', 'en-US-News-K', 'en-US-Casual-K']
        for i, voice in enumerate(voices):
            record = self.service.attempt(str(i), str(i), body(voice_id='gcloud:' + voice, tempo=1.2))
            self.assertEqual(record['status'], 'completed', voice)
            self.assertLess(record['duration_seconds'], 1)
            self.assertNotIn('speakingRate', self.calls[-1]['audioConfig'])
        self.assertEqual(len(self.calls), 9)

    def test_shared_limits_block_cross_provider(self):
        self.service.config['session_requests_per_day'] = 1
        self.service.attempt('w', 'a', body())
        with self.assertRaises(HTTPException) as cm:
            self.service.attempt('w', 'b', body(voice_id='gcloud:en-US-Casual-K'))
        self.assertEqual(cm.exception.status_code, 429)
        self.assertFalse(self.calls)

    def test_disabled_cloud_no_charge_and_existing_receipt_survives(self):
        b = body(voice_id='gcloud:en-US-Casual-K')
        record = self.service.attempt('w', 'a', b)
        self.service.cloud_config = None
        self.assertEqual(self.service.attempt('w', 'a', b), record)
        with self.assertRaises(HTTPException) as cm:
            self.service.attempt('w', 'a', body(voice_id='gcloud:en-US-Casual-K'))
        self.assertEqual(cm.exception.status_code, 503)
        self.assertEqual(len(self.calls), 1)

    def test_cloud_failure_no_retry_no_usage_kill(self):
        for index, response in enumerate([TimeoutError('SYNTHETIC-SECRET'), {'audioContent': '!!!'}, {'audioContent': base64.b64encode(b'not-wav').decode()}]):
            self.response = response
            b = body(voice_id='gcloud:en-US-Casual-K')
            record = self.service.attempt(str(index), 'a', b)
            self.assertEqual(record['status'], 'failed')
            self.assertEqual(self.service.attempt(str(index), 'a', b), record)
            self.assertNotIn('SYNTHETIC', json.dumps(record))
            self.assertTrue(self.service.status()['available'])
        self.assertEqual(len(self.calls), 3)

    def test_cloud_only_defaults_and_invalid_gemini_config_fail_closed(self):
        service = ts.TTSService(self.root / 'only', cloud_config={'test':'synthetic'}, cloud_provider=self.cloud_provider)
        try:
            self.assertTrue(service.status()['available'])
            self.assertEqual(service.attempt('w', 'a', body(voice_id='gcloud:en-US-Casual-K'))['status'], 'completed')
            with self.assertRaises(HTTPException): service.attempt('w', 'a', body())
        finally: service.close()
        target = self.root / 'invalid'; target.mkdir(); (target / 'tts-config.json').write_text('invalid')
        service = ts.TTSService(target, cloud_config={'test':'synthetic'}, cloud_provider=self.cloud_provider)
        try: self.assertFalse(service.status()['available'])
        finally: service.close()

    def test_cloud_private_api_actual_render_and_portable_resource(self):
        # Real local WAV/video/render/export; synthetic paid-provider response.
        app = create_app(self.root/'workspace', allowed_hosts={'testserver'}, tts_service=self.service)
        client = TestClient(app)
        try:
            headers = {'X-Clip-Token': client.get('/api/session').json()['token']}
            self.assertEqual(len(client.get('/api/tts/status').json()['voices']), 4150)
            self.assertEqual(self.calls, [])
            b = body(voice_id='gcloud:en-US-Casual-K')
            response = client.post('/api/tts/requests', json=b, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            record = response.json(); self.assertEqual(record['status'], 'completed')
            self.assertEqual(client.get(record['audio_url']).content, wav())
            source = self.root/'source.mp4'
            subprocess.run([media.ffmpeg_executable(), '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=160x90:r=30:d=1.5', '-c:v', 'libx264', '-threads', '2', '-pix_fmt', 'yuv420p', str(source)], check=True, capture_output=True, timeout=30)
            upload = client.post('/api/media', files={'file': ('source.mp4', source.read_bytes(), 'video/mp4')}, headers=headers)
            self.assertEqual(upload.status_code, 200, upload.text)
            job = client.post('/api/jobs', json={'asset_id': upload.json()['id'], 'preset_id': app.state.store.presets()[0]['id'], 'script': b['script'], 'tts_mode': 'gemini', 'voice_id': b['voice_id'], 'tts_tempo': 1, 'tts_audio_id': record['audio_id'], 'end': 1.5, 'mute_original': True}, headers=headers)
            self.assertEqual(job.status_code, 200, job.text)
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                completed = client.get('/api/jobs/' + job.json()['id']).json()
                if completed['status'] in ('completed', 'failed'): break
                time.sleep(.05)
            self.assertEqual(completed['status'], 'completed', completed)
            output = self.root/'rendered.mp4'; output.write_bytes(client.get(completed['downloads']['video']).content)
            self.assertTrue(media.probe_media(output)['has_audio'])
            subprocess.run([media.ffmpeg_executable(), '-v', 'error', '-i', str(output), '-f', 'null', '-'], capture_output=True, check=True, timeout=30)
            with zipfile.ZipFile(io.BytesIO(client.get(completed['downloads']['capcut']).content)) as archive:
                narration = [n for n in archive.namelist() if n.endswith('/narration.wav')]
                self.assertEqual(len(narration), 1); self.assertEqual(archive.read(narration[0]), wav())
            self.assertEqual(len(self.calls), 1)
        finally:
            client.close(); app.state.executor.shutdown(wait=True)


if __name__ == '__main__': unittest.main()

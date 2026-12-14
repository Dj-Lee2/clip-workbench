"""Synthetic provider only; native WAV/tempo processing and durable admission."""
import base64
import copy
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib import error
import uuid
import wave

from fastapi import HTTPException
from clipworkbench import tts_service as ts
from clipworkbench import _tts_transport as transport
from clipworkbench.tts import TTSRequest

CONFIG = {"api_key": "synthetic-key-not-real", "model": ts.MODEL, **ts.DEFAULT_LIMITS}


def wav(seconds=1):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
        w.writeframes(b"\x01\x08\xff\xf7" * round(12000 * seconds))
    return out.getvalue()


def result(data=None, mime="audio/wav"):
    return {"usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 25, "totalTokenCount": 34}, "candidates": [{"finishReason": "STOP", "content": {"role": "model", "parts": [{"inlineData": {"mimeType": mime, "data": base64.b64encode(wav() if data is None else data).decode()}}]}}]}


def body(**changes):
    return {"request_id": uuid.uuid4().hex, "script": "첫 문장입니다.\n둘째 문장입니다.", "voice_id": "Despina", "tempo": 1, "consent": True, **changes}


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.calls = []
        self.response = result()
        def provider(payload):
            self.calls.append(payload)
            if isinstance(self.response, Exception):
                raise self.response
            return copy.deepcopy(self.response)
        self.provider = provider
        self.service = ts.TTSService(self.root, config=CONFIG, provider=provider)

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def send(self, b=None, workspace="one", actor="actor"):
        return self.service.attempt(workspace, actor, b or body())

    def test_complete_replay_exact_payload_whole_script_one_call(self):
        b = body()
        r = self.send(b)
        self.assertEqual(r["status"], "completed")
        self.assertEqual(r, self.send(b))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]["contents"], [{"role": "user", "parts": [{"text": b["script"]}]}])
        self.assertEqual(self.calls[0]["generationConfig"]["maxOutputTokens"], 4096)
        path, data, duration, _ = self.service.audio("one", r["audio_id"])
        self.assertEqual(data, wav())
        self.assertEqual(duration, 1)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        for change in ({"script": b["script"] + " "}, {"voice_id": "Kore"}, {"tempo": 1.1}):
            with self.assertRaises(HTTPException) as cm: self.send({**b, **change})
            self.assertEqual(cm.exception.status_code, 409)
        with self.assertRaises(HTTPException) as cm: self.service.get("other", b["request_id"])
        self.assertEqual(cm.exception.status_code, 404)

    def test_failure_and_restart_never_retry_or_refund(self):
        self.response = TimeoutError("SECRET key /private/path")
        b = body()
        r = self.send(b)
        self.assertEqual(r["status"], "failed")
        self.assertNotIn("SECRET", json.dumps(r))
        self.assertEqual(self.send(b), r)
        self.service.close()
        self.service = ts.TTSService(self.root, config=CONFIG, provider=self.provider)
        self.assertEqual(self.send(b), r)
        self.assertEqual(len(self.calls), 1)
        with self.service._db() as conn:
            self.assertEqual(tuple(conn.execute("SELECT requests,chars,tokens FROM quota WHERE scope='global'").fetchone()), (1, len(b["script"]), 4096))

    def test_restart_pending_is_terminal_and_id_immutable(self):
        b = body()
        with self.service._db() as conn:
            conn.execute("INSERT INTO requests(workspace,request_id,script,voice_id,tempo,status) VALUES(?,?,?,?,?,'pending')", ("one", b["request_id"], b["script"], b["voice_id"], b["tempo"]))
        self.service.close()
        self.service = ts.TTSService(self.root, config=CONFIG, provider=self.provider)
        self.assertEqual(self.send(b)["status"], "failed")
        self.assertEqual(len(self.calls), 0)

    def test_pending_replay_two_global_inflight_close_drains(self):
        started = threading.Barrier(3); release = threading.Event(); output = []
        def provider(payload):
            # Reservation is externally visible before the provider is entered.
            with self.service._db() as conn:
                self.assertGreaterEqual(conn.execute("SELECT requests FROM quota WHERE scope='global'").fetchone()[0], 1)
            started.wait(5); release.wait(5)
            return result()
        self.service._provider = provider
        a, b = body(), body()
        threads = [threading.Thread(target=lambda x=x: output.append(self.send(x))) for x in (a,b)]
        for thread in threads: thread.start()
        try:
            started.wait(5)
            self.assertEqual(self.send(a)["status"], "pending")
            with self.assertRaises(HTTPException) as cm: self.send()
            self.assertEqual(cm.exception.status_code, 429)
            self.assertFalse(self.service.close(0.01))
        finally:
            release.set()
            for thread in threads: thread.join(5)
        self.assertTrue(self.service.close())
        self.assertEqual([r["status"] for r in output], ["completed", "completed"])

    def test_scope_character_output_limits_restart_session_rotation(self):
        for cap, config, attempts, chars in [
            ("session", {"session_requests_per_day": 1}, [("w", "a"),("w","b")], "x"),
            ("network", {"ip_requests_per_day": 1}, [("w", "a"),("v","a")], "x"),
            ("global", {"global_requests_per_day": 1}, [("w", "a"),("v","b")], "x"),
            ("chars", {"global_script_chars_per_day": 3}, [("w", "a"),("v","b")], "xx"),
            ("tokens", {"global_output_tokens_per_day": 4096}, [("w", "a"),("v","b")], "x"),
        ]:
            with self.subTest(cap=cap):
                service = ts.TTSService(self.root / cap, config={**CONFIG, **config}, provider=lambda _: result())
                service.attempt(*attempts[0], body(script=chars)); service.close()
                service = ts.TTSService(self.root / cap, config={**CONFIG, **config}, provider=lambda _: self.fail("quota reached provider"))
                with self.assertRaises(HTTPException) as cm: service.attempt(*attempts[1], body(script=chars))
                self.assertEqual(cm.exception.status_code, 429); service.close()

    def test_korean_day_rollover_allows_new_id_not_old_inference(self):
        b = body()
        with patch.object(ts, "_day", return_value="2026-11-14"):
            first = self.send(b)
        with patch.object(ts, "_day", return_value="2026-11-15"):
            self.assertEqual(self.send(b), first)
            self.send()
        self.assertEqual(len(self.calls), 2)

    def test_strict_validation_no_charge(self):
        for changes in ({"consent": False}, {"consent": 1}, {"tempo": True}, {"tempo": "1"}, {"tempo": float('nan')}, {"tempo": 0.8}, {"voice_id": "remote"}, {"script": " "}, {"script": "x"*601}, {"script": "\ud800"}, {"request_id": "A"*32}, {"extra": "/path"}):
            with self.subTest(changes=repr(changes)):
                with self.assertRaises(ValueError): self.send(body(**changes))
        self.assertFalse(self.calls)

    def test_invalid_provider_results_terminal(self):
        bad = [None, result(b""), result(b"not a wave"), result(wav()[:-1]), result(wav(), "audio/mp3"), result(wav(), "audio/L16;codec=pcm;rate=24000")]
        x = result(); x["candidates"][0]["finishReason"] = "MAX_TOKENS"; bad.append(x)
        x = result(); x["candidates"][0]["content"]["parts"].append({"text": "not audio"}); bad.append(x)
        x = result(); x["candidates"][0]["content"]["parts"][0]["inlineData"]["data"] = "!!!"; bad.append(x)
        x = result(); x["promptFeedback"] = {"blockReason": "SAFETY"}; bad.append(x)
        for index, response in enumerate(bad):
            with self.subTest(index=index):
                self.response = response
                r = self.send(workspace=str(index), actor=str(index))
                self.assertEqual(r["status"], "failed")

    def test_l16_native_wav_and_real_local_tempo(self):
        self.response = result(b"\x01\x08"*24000, "audio/L16;codec=pcm;rate=24000")
        r = self.send(body(tempo=1.2))
        self.assertEqual(r["status"], "completed")
        self.assertTrue(0.75 < r["duration_seconds"] < 0.9)
        self.assertEqual(len(self.calls), 1)

    def test_duration_raw_and_effective_bounds(self):
        for seconds, tempo in [(180.1, 1), (170, .9)]:
            self.response = result(wav(seconds))
            self.assertEqual(self.send(body(tempo=tempo))["status"], "failed")

    def test_ownership_tamper_symlink_and_job_matching(self):
        b = body(); r = self.send(b); aid = r["audio_id"]
        for kwargs in ({"script": "different", "voice":"Despina", "tempo":1}, {"script":b["script"], "voice":"Kore", "tempo":1}, {"duration": .9}):
            with self.assertRaises(HTTPException): self.service.audio("one", aid, **kwargs)
        with self.assertRaises(HTTPException): self.service.audio("two", aid)
        path = self.service.audio_dir / (aid + '.wav')
        path.write_bytes(wav(0.5))
        with self.assertRaises(HTTPException): self.service.audio("one", aid)
        path.unlink(); target = self.root / "other.wav"; target.write_bytes(wav()); target.chmod(0o600); path.symlink_to(target)
        with self.assertRaises(HTTPException): self.service.audio("one", aid)

    def test_storage_caps_reject_before_provider(self):
        for constant in ('MAX_RECORDS', 'MAX_DISK_BYTES'):
            with patch.object(ts, constant, 0), self.assertRaises(HTTPException) as cm: self.send()
            self.assertEqual(cm.exception.status_code, 507)
        self.assertFalse(self.calls)

    def test_private_config_fail_closed_permissions_duplicates_and_limits(self):
        path = self.root / 'tts-config.json'
        for config in [CONFIG, {**CONFIG, "model":"other"}, {**CONFIG,"session_requests_per_day":6}, {**CONFIG,"global_requests_per_day":True}, {**CONFIG,"api_key":"secret\n"}]:
            path.write_text(json.dumps(config)); path.chmod(0o600)
            self.assertEqual(ts._load_config(path) is not None, config == CONFIG)
        path.write_text(json.dumps(CONFIG)); path.chmod(0o644)
        self.assertIsNone(ts._load_config(path))
        path.chmod(0o600); path.write_text('{"model":"x","model":"y"}')
        self.assertIsNone(ts._load_config(path))
        path.unlink(); path.symlink_to(self.root / 'tts-budget.sqlite3')
        self.assertIsNone(ts._load_config(path))
        for key in ts.DEFAULT_LIMITS:
            self.assertIsNone(ts._validate_config({**CONFIG,key:ts.DEFAULT_LIMITS[key]+1}))

    def test_http_fixed_endpoint_header_no_redirect_and_response_bound(self):
        captured = {}
        class Sock:
            def settimeout(self, value): captured['timeout'] = value
        class Raw: _sock = Sock()
        class FP: raw = Raw()
        class Response:
            status = 200; fp = FP()
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def isclosed(self): return False
            def read1(self, size): return b'x'*size
        class Opener:
            def open(self, req, timeout): captured.update(url=req.full_url, headers=dict(req.header_items()), body=json.loads(req.data)); return Response()
        # Exercise the worker exchange directly so this synthetic opener never
        # disappears across exec and silently turns into a real provider call.
        with patch.object(transport.request,'build_opener',return_value=Opener()):
            with self.assertRaises(ValueError): transport._exchange(ts.ENDPOINT, CONFIG['api_key'], {'contents':[]}, 32, 60)
        self.assertEqual(captured['url'],ts.ENDPOINT)
        self.assertEqual(captured['headers']['X-goog-api-key'],CONFIG['api_key'])
        self.assertNotIn(CONFIG['api_key'], captured['url'])
        req = transport.request.Request(ts.ENDPOINT)
        with self.assertRaises(error.HTTPError): transport._NoRedirect().redirect_request(req,None,302,'redirect',{},'https://evil.example')

    def test_invalid_audio_not_global_kill_but_valid_unverified_usage_kills(self):
        invalid = [result(b'bad'), result(wav(), 'audio/mp3')]
        bad64 = result(); bad64['candidates'][0]['content']['parts'][0]['inlineData']['data'] = '!!!'
        invalid.append(bad64)
        for index, response in enumerate(invalid):
            for missing in (True, False):
                candidate = copy.deepcopy(response)
                if missing: candidate.pop('usageMetadata')
                else: candidate['usageMetadata']['candidatesTokenCount'] = 4097
                self.response = candidate
                self.assertEqual(self.send(workspace=str(index), actor=str(index))['status'], 'failed')
                self.assertTrue(self.service.status()['available'])
        for index, change in enumerate(({}, {'candidatesTokenCount':4097}, {'candidatesTokenCount':True}, {'totalTokenCount':999}, {'thoughtsTokenCount':4096})):
            response = result()
            if not change: response.pop('usageMetadata')
            else: response['usageMetadata'].update(change)
            path = self.root / ('usage-'+str(index))
            service = ts.TTSService(path, config=CONFIG, provider=lambda _:response)
            b = body()
            self.assertEqual(service.attempt('w','a',b)['status'],'failed')
            self.assertFalse(service.status()['available']); service.close()
            service = ts.TTSService(path, config=CONFIG, provider=lambda _:self.fail('restarted killed provider'))
            self.assertFalse(service.status()['available'])
            self.assertEqual(service.attempt('w','a',b)['status'],'failed')
            with self.assertRaises(HTTPException): service.attempt('w','a',body())
            service.close()

    def test_private_network_identity_key_survives_restart(self):
        key = self.service.actor_key
        self.assertEqual(len(key),32)
        self.service.close()
        self.service = ts.TTSService(self.root,config=CONFIG,provider=self.provider)
        self.assertEqual(self.service.actor_key,key)

    def test_wav_shape_and_chunk_boundaries_fail_closed(self):
        import struct
        invalid = []
        for channels, width, rate in ((2,2,24000),(1,1,24000),(1,2,48000)):
            out=io.BytesIO()
            with wave.open(out,'wb') as w:
                w.setnchannels(channels);w.setsampwidth(width);w.setframerate(rate);w.writeframes(b'\0'*rate*channels*width)
            invalid.append(out.getvalue())
        invalid.append(wav()+b'trailer')
        invalid.append(wav()[:40]+struct.pack('<I',1)+wav()[44:45]+b'\0')
        for data in invalid:
            with self.assertRaises(ValueError):ts.validate_wav(data)

    def test_unsafe_storage_disabled_and_db_failure_prevents_call(self):
        root=self.root/'unsafe';root.mkdir();(root/'tts-audio').mkdir(mode=0o755)
        service=ts.TTSService(root,config=CONFIG,provider=lambda _:self.fail('unsafe provider'))
        self.assertFalse(service.status()['available']);service.close()
        with patch.object(self.service,'_db',side_effect=sqlite3.OperationalError('SECRET')):
            with self.assertRaises(HTTPException) as cm:self.send()
            self.assertNotIn('SECRET',str(cm.exception.detail))
        self.assertFalse(self.calls);self.assertFalse(self.service.status()['available'])

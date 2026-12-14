"""Authenticated TTS API, durable replay and actual saved-audio render routes."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import dataclasses
import io
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid
import zipfile

from fastapi.testclient import TestClient
from clipworkbench import media
from clipworkbench.server import create_app
from clipworkbench.tts_service import TTSService
from clipworkbench.web import create_web_app, WebLimits, COOKIE_NAME
from test_tts_service import CONFIG, body, result, wav

ORIGIN = 'https://tts.example'


class TTSRoutes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.calls = []
        self.service = TTSService(self.root, config=CONFIG, provider=lambda p: (self.calls.append(p) or result()))
        self.app = create_app(self.root/'workspace', allowed_hosts={'testserver'}, tts_service=self.service)
        self.client = TestClient(self.app)
        self.headers = {'X-Clip-Token': self.client.get('/api/session').json()['token']}

    def tearDown(self):
        self.client.close(); self.app.state.executor.shutdown(wait=True)
        self.service.close(); self.tmp.cleanup()

    def send(self, b=None):
        return self.client.post('/api/tts/requests',json=b or body(),headers=self.headers)

    def test_status_preview_without_source_and_exact_replay(self):
        status = self.client.get('/api/tts/status').json()
        self.assertTrue(status['available']); self.assertEqual(status['default_voice_id'],'Despina')
        self.assertEqual(status['limits'], {'max_script_chars':600,'max_seconds':180})
        self.assertNotIn('api_key', json.dumps(status))
        b=body(); response=self.send(b)
        self.assertEqual(response.status_code,200,response.text)
        r=response.json(); self.assertEqual(r['status'],'completed')
        self.assertEqual(self.client.get('/api/tts/requests/'+b['request_id']).json(),r)
        self.assertEqual(self.send(b).json(),r)
        audio=self.client.get(r['audio_url'])
        self.assertEqual(audio.status_code,200); self.assertEqual(audio.content,wav())
        self.assertEqual(audio.headers['cache-control'],'no-store')
        self.assertEqual(audio.headers['content-type'],'audio/wav')
        self.assertEqual(self.client.get(r['audio_url'],headers={'Range':'bytes=0-99'}).content,wav())
        self.assertEqual(len(self.calls),1)
        self.assertEqual(self.send({**b,'voice_id':'Kore'}).status_code,409)

    def test_invalid_consent_duplicate_extra_strict_unknown_never_charged(self):
        for change in ({'consent':False},{'consent':'true'},{'tempo':True},{'tempo':'1'}, {'voice_id':'url'}, {'script':'x'*601}, {'request_id':'ABC'}, {'path':'/tmp/secret'}):
            self.assertEqual(self.send(body(**change)).status_code,422)
        encoded=json.dumps(body())
        for payload in ('{"consent":true,'+encoded[1:], encoded.replace('"tempo": 1','"tempo": NaN')):
            self.assertEqual(self.client.post('/api/tts/requests',content=payload,headers=self.headers).status_code,422)
        self.assertFalse(self.calls)

    def test_job_matching_before_persist_or_submit(self):
        b=body(); r=self.send(b).json()
        asset_id='a'*32
        path=self.app.state.store.root/'assets'/'synthetic.mp4'; path.write_bytes(b'test-only-not-rendered')
        self.app.state.store.save_asset({'id':asset_id,'path':'assets/synthetic.mp4','duration':2})
        request={'asset_id':asset_id,'preset_id':self.app.state.store.presets()[0]['id'], 'script':b['script'], 'tts_mode':'gemini', 'voice_id':b['voice_id'], 'tts_tempo':b['tempo'], 'tts_audio_id':r['audio_id'],'end':2}
        for changes,code in [({'script':'changed'},409),({'voice_id':'Kore'},409),({'tts_tempo':1.1},409),({'end':.9},400),({'end':.999},400),({'tts_audio_id':'b'*32},404),({'tts_audio_id':None},422),({'tts_tempo':True},422),({'_tts_audio_path':'/secret'},422),({'tts_mode':'none'},422)]:
            with self.subTest(changes=changes), patch.object(self.app.state.executor,'submit') as submit:
                response=self.client.post('/api/jobs',json={**request,**changes},headers=self.headers)
                self.assertEqual(response.status_code,code,response.text)
                submit.assert_not_called(); self.assertEqual(self.app.state.store.jobs(),[])
        with patch.object(self.app.state.executor,'submit') as submit:
            response=self.client.post('/api/jobs',json=request,headers=self.headers)
            self.assertEqual(response.status_code,200,response.text)
            self.assertIn('_tts_audio_path',submit.call_args.args[3])
            self.assertNotIn('_tts_',response.text)
        for endpoint in ('/api/bootstrap','/api/projects','/api/jobs/'+response.json()['id']):
            self.assertNotIn('_tts_',self.client.get(endpoint).text)
            self.assertNotIn(str(self.root),self.client.get(endpoint).text)
        self.assertEqual(len(self.calls),1)

    def test_real_preview_job_mp4_capcut_preserves_saved_audio(self):
        # Synthetic fixture provider, but actual native encoding/export pipeline.
        b=body(script='Saved narration.'); r=self.send(b).json()
        source=self.root/'source.mp4'
        subprocess.run([media.ffmpeg_executable(),'-v','error','-f','lavfi','-i','color=c=blue:s=160x90:r=30:d=1.5','-c:v','libx264','-threads','2','-pix_fmt','yuv420p',str(source)],check=True,capture_output=True,timeout=30)
        upload=self.client.post('/api/media',files={'file':('source.mp4',source.read_bytes(),'video/mp4')},headers=self.headers)
        self.assertEqual(upload.status_code,200,upload.text)
        job=self.client.post('/api/jobs',json={'asset_id':upload.json()['id'],'preset_id':self.app.state.store.presets()[0]['id'],'script':b['script'],'tts_mode':'gemini','voice_id':'Despina','tts_tempo':1,'tts_audio_id':r['audio_id'],'end':1.5,'mute_original':True},headers=self.headers)
        self.assertEqual(job.status_code,200,job.text)
        deadline=time.monotonic()+45
        while time.monotonic()<deadline:
            completed=self.client.get('/api/jobs/'+job.json()['id']).json()
            if completed['status'] in ('completed','failed'):break
            time.sleep(.05)
        self.assertEqual(completed['status'],'completed',completed)
        self.assertEqual(completed['result']['timing_mode'],'estimated')
        movie=self.client.get(completed['downloads']['video']).content
        output=self.root/'rendered.mp4'; output.write_bytes(movie)
        self.assertTrue(media.probe_media(output)['has_audio'])
        subprocess.run([media.ffmpeg_executable(),'-v','error','-i',str(output),'-f','null','-'],capture_output=True,check=True,timeout=30)
        archive=self.client.get(completed['downloads']['capcut']).content
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            narration=[n for n in z.namelist() if n.endswith('/narration.wav')]
            self.assertEqual(len(narration),1); self.assertEqual(z.read(narration[0]),wav())
            for name in z.namelist():
                if name.endswith('.json'):
                    self.assertNotIn(str(self.root).encode(),z.read(name))
        self.service.audio_dir.joinpath(r['audio_id']+'.wav').unlink()
        self.assertEqual(self.client.get(completed['downloads']['capcut']).content,archive)
        self.assertEqual(len(self.calls),1)

    def test_disabled_status_none_manual_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp),allowed_hosts={'testserver'})
            with TestClient(app) as client:
                h={'X-Clip-Token':client.get('/api/session').json()['token']}
                self.assertFalse(client.get('/api/tts/status').json()['available'])
                self.assertEqual(client.post('/api/tts/requests',json=body(),headers=h).status_code,503)
                self.assertEqual(client.get('/api/presets').status_code,200)
                self.assertEqual(client.get('/api/bootstrap').status_code,200)


class TTSWeb(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.app=create_web_app(self.root/'data',public_origin=ORIGIN,secret_file=self.root/'signing',limits=WebLimits(reserve_free_bytes=0))
        self.app.tts_service.close(); self.calls=[]
        self.app.tts_service=TTSService(self.root/'data',config={**CONFIG,'ip_requests_per_day':1},provider=lambda p:(self.calls.append(p) or result()))
        self.a=TestClient(self.app,base_url=ORIGIN,client=('192.0.2.1',1234))
        self.b=TestClient(self.app,base_url=ORIGIN,client=('192.0.2.1',1235))
        self.ha=self.auth(self.a); self.hb=self.auth(self.b)

    def auth(self,client):return {'Origin':ORIGIN,'X-Clip-Token':client.get('/api/session').json()['token']}
    def tearDown(self):self.a.close();self.b.close();self.app.close();self.tmp.cleanup()
    def send(self,client=None,headers=None,b=None):return (client or self.a).post('/api/tts/requests',json=b or body(),headers=headers or self.ha)

    def test_isolation_csrf_origin_and_cookie_rotation_xff_quota(self):
        b=body(); r=self.send(b=b).json()
        for endpoint in (r['audio_url'],'/api/tts/requests/'+b['request_id']):
            self.assertEqual(self.b.get(endpoint).status_code,404)
        self.assertEqual(self.a.get(r['audio_url']).status_code,200)
        self.assertEqual(self.a.post('/api/tts/requests',json=body()).status_code,403)
        self.assertEqual(self.send(headers={**self.ha,'Origin':'https://evil.example'}).status_code,403)
        self.assertEqual(self.send(self.b,{**self.hb,'X-Forwarded-For':'203.0.113.99'}).status_code,429)
        self.assertEqual(len(self.calls),1)
        for entry in self.app.apps.values():self.assertIs(entry.app.state.tts_service,self.app.tts_service)
        self.assertEqual(self.app.chat_service.status('unused')['remaining']['global_requests'],100)

    def test_restart_replay_and_network_budget_stable(self):
        b=body(); response=self.send(b=b).json()
        cookies=dict(self.a.cookies); self.app.close()
        self.app=create_web_app(self.root/'data',public_origin=ORIGIN,secret_file=self.root/'signing',limits=WebLimits(reserve_free_bytes=0))
        self.app.tts_service.close()
        self.app.tts_service=TTSService(self.root/'data',config={**CONFIG,'ip_requests_per_day':1},provider=lambda _:self.fail('retry after restart'))
        self.a.close();self.b.close()
        self.a=TestClient(self.app,base_url=ORIGIN,client=('192.0.2.1',1234));self.a.cookies.update(cookies)
        self.b=TestClient(self.app,base_url=ORIGIN,client=('192.0.2.1',1235))
        self.ha=self.auth(self.a);self.hb=self.auth(self.b)
        self.assertEqual(self.send(b=b).json(),response)
        self.assertEqual(self.a.get(response['audio_url']).content,wav())
        self.assertEqual(self.send(self.b,self.hb).status_code,429)

    def test_pending_replay_lru_no_false_interruption_and_drain(self):
        entered,release=threading.Event(),threading.Event()
        def provider(p):
            self.calls.append(p);entered.set();release.wait(5);return result()
        self.app.tts_service._provider=provider;b=body()
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(self.send,b=b)
            try:
                self.assertTrue(entered.wait(3))
                response=self.send(b=b)
                self.assertEqual(response.status_code,202,response.text)
                self.assertEqual(response.json()['status'],'pending')
                self.assertEqual(self.a.get('/api/tts/requests/'+b['request_id']).json()['status'],'pending')
                self.assertEqual(len(self.calls),1)
                sid=self.a.cookies[COOKIE_NAME].split('.')[0]
                self.assertEqual(self.app.apps[sid].references,1)
                self.assertGreater(self.app.reserved_bytes,0)
            finally:release.set()
            completed=future.result(5)
        self.assertEqual(completed.json()['status'],'completed')
        self.assertEqual(self.app.reserved_bytes,0)
        sid=self.a.cookies[COOKIE_NAME].split('.')[0]
        del self.app.apps[sid]
        self.assertEqual(self.a.get('/api/tts/requests/'+b['request_id']).json()['status'],'completed')

    def test_cancelled_request_retains_leases_and_result_recoverable(self):
        entered,release=threading.Event(),threading.Event()
        def provider(p):self.calls.append(p);entered.set();release.wait(5);return result()
        self.app.tts_service._provider=provider;b=body();payload=json.dumps(b).encode()
        scope={'type':'http','asgi':{'version':'3.0'},'http_version':'1.1','scheme':'https','method':'POST','path':'/api/tts/requests','raw_path':b'/api/tts/requests','query_string':b'','root_path':'','server':('tts.example',443),'client':('192.0.2.1',1234),'headers':[(b'host',b'tts.example'),(b'origin',ORIGIN.encode()),(b'content-type',b'application/json'),(b'x-clip-token',self.ha['X-Clip-Token'].encode()),(b'cookie',(COOKIE_NAME+'='+self.a.cookies[COOKIE_NAME]).encode())]}
        async def scenario():
            sent=[]
            async def receive():return {'type':'http.request','body':payload,'more_body':False}
            async def send(value):sent.append(value)
            task=asyncio.create_task(self.app(scope,receive,send))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait,3));task.cancel();await asyncio.sleep(.05)
                self.assertFalse(task.done());self.assertEqual(self.app.requests,1)
                self.assertEqual(len(self.app.tts_service._active),1);self.assertGreater(self.app.reserved_bytes,0)
            finally:release.set()
            with self.assertRaises(asyncio.CancelledError):await task
            self.assertEqual(sent,[])
        asyncio.run(scenario())
        self.assertEqual(self.app.requests,0);self.assertEqual(self.app.reserved_bytes,0)
        r=self.a.get('/api/tts/requests/'+b['request_id']).json()
        self.assertEqual(r['status'],'completed');self.assertEqual(self.send(b=b).json(),r)
        self.assertEqual(len(self.calls),1)

    def test_request_timeout_drains_and_recovers_without_second_call(self):
        entered,release=threading.Event(),threading.Event()
        def provider(p):self.calls.append(p);entered.set();release.wait(5);return result()
        self.app.tts_service._provider=provider;b=body()
        self.app.limits=dataclasses.replace(self.app.limits,request_timeout=1)
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(self.send,b=b)
            try:
                self.assertTrue(entered.wait(3));time.sleep(1.1)
                self.assertFalse(future.done());self.assertGreater(self.app.reserved_bytes,0)
            finally:release.set()
            response=future.result(5)
        self.assertEqual(response.status_code,408,response.text)
        r=self.a.get('/api/tts/requests/'+b['request_id']).json()
        self.assertEqual(r['status'],'completed');self.assertEqual(self.send(b=b).json(),r)
        self.assertEqual(len(self.calls),1)

    def test_native_supervised_web_render_copies_whole_narration(self):
        b=body(script='Saved web narration.')
        record=self.send(b=b).json()
        source=self.root/'web-source.mp4'
        subprocess.run([media.ffmpeg_executable(),'-v','error','-f','lavfi','-i','color=c=blue:s=160x90:r=30:d=1.5','-c:v','libx264','-threads','2','-pix_fmt','yuv420p',str(source)],check=True,capture_output=True,timeout=30)
        upload=self.a.post('/api/media',files={'file':('source.mp4',source.read_bytes(),'video/mp4')},headers=self.ha)
        self.assertEqual(upload.status_code,200,upload.text)
        preset=self.a.get('/api/presets').json()['items'][0]['id']
        response=self.a.post('/api/jobs',json={'asset_id':upload.json()['id'],'preset_id':preset,'script':b['script'],'tts_mode':'gemini','voice_id':'Despina','tts_tempo':1,'tts_audio_id':record['audio_id'],'end':1.5,'mute_original':True},headers=self.ha)
        self.assertEqual(response.status_code,200,response.text)
        job=response.json();deadline=time.monotonic()+45
        while job['status'] not in ('completed','failed') and time.monotonic()<deadline:
            time.sleep(.1)
            job=self.a.get('/api/jobs/'+job['id']).json()
        self.assertEqual(job['status'],'completed',job)
        self.assertNotIn('_tts_',json.dumps(job));self.assertNotIn(str(self.root),json.dumps(job))
        output=self.root/'web-rendered.mp4';output.write_bytes(self.a.get(job['downloads']['video']).content)
        subprocess.run([media.ffmpeg_executable(),'-v','error','-i',str(output),'-f','null','-'],capture_output=True,check=True,timeout=30)
        archive=self.a.get(job['downloads']['capcut']).content
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            self.assertEqual(z.read('clip-project/media/narration.wav'),wav())
        self.assertEqual(self.b.get(job['downloads']['capcut']).status_code,404)
        self.assertEqual(len(self.calls),1)
        self.assertEqual(self.app.reserved_bytes,0)

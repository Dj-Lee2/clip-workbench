"""Synthetic provider fixtures; never network or real provider credentials."""
import asyncio
import copy
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image
from clipworkbench.chat import ChatStore, IMAGE_BODY_LIMIT, actor_hash
from clipworkbench.chat_service import ChatService, DEFAULT_LIMITS
from clipworkbench.server import create_app
from clipworkbench.storage import DEFAULT_PRESETS
from clipworkbench.web import create_web_app, WebLimits, COOKIE_NAME

ORIGIN = "https://chat.example"
CONFIG = {"api_key": "synthetic-only", "model": "gpt-6-luna", **DEFAULT_LIMITS}
CONTEXT = {"preset": {k: v for k, v in DEFAULT_PRESETS[0].items() if k != "id"}, "title": "", "script": "", "project_name": "", "start": 0, "end": None, "mute_original": False, "asset_id": None}


def provider_result(value=None):
    value = value or {"assistant_text": "밝은 배경을 제안합니다. 제안 반영을 눌러 확인해 주세요.", "proposal": {"preset_patch": {"background": "#FFFFFF"}, "draft_patch": {}, "suggest_render": False}}
    return {"status": "completed", "usage": {"input_tokens": 20, "output_tokens": 20}, "output": [{"type": "message", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": json.dumps(value)}]}]}


def png(size=(30, 20)):
    out = io.BytesIO()
    Image.new("RGB", size, "blue").save(out, "PNG")
    return out.getvalue()


class ChatRoutes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.calls = []
        self.result = provider_result()
        def provider(payload):
            self.calls.append(payload)
            if isinstance(self.result, Exception):
                raise self.result
            return copy.deepcopy(self.result)
        self.service = ChatService(self.root, config=CONFIG, provider=provider)
        self.app = create_app(self.root / "workspace", allowed_hosts={"testserver"}, chat_service=self.service)
        self.client = TestClient(self.app)
        self.token = self.client.get("/api/session").json()["token"]
        self.headers = {"X-Clip-Token": self.token}

    def tearDown(self):
        self.client.close()
        self.service.close()
        self.tmp.cleanup()

    def new(self):
        result = self.client.post("/api/chat/conversations", headers=self.headers, json={"mode": "preset"})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def body(self, **changes):
        return {"request_id": uuid.uuid4().hex, "expected_revision": 0, "message": "배경을 밝게", "consent": True, "context": copy.deepcopy(CONTEXT), "attachment_ids": [], **changes}

    def send(self, cid, body):
        return self.client.post(f"/api/chat/conversations/{cid}/messages", json=body, headers=self.headers)

    def test_real_route_shape_replay_stale_and_no_native_mutation(self):
        c = self.new(); body = self.body()
        result = self.send(c["id"], body)
        self.assertEqual(result.status_code, 200, result.text)
        response = result.json()
        self.assertEqual(response["turn"]["state"], "completed")
        self.assertEqual(response["conversation"]["revision"], 2)
        self.assertEqual(self.send(c["id"], body).json(), response)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.send(c["id"], {**body, "message": "different"}).status_code, 409)
        self.assertEqual(self.send(c["id"], self.body()).status_code, 409)
        self.assertEqual(self.client.get(f'/api/chat/conversations/{c["id"]}').json(), response["conversation"])
        self.assertEqual(self.app.state.store.presets(), DEFAULT_PRESETS)
        self.assertEqual(self.app.state.store.jobs(), [])
        payload = self.calls[0]
        self.assertIs(payload["store"], False)
        self.assertNotIn("tools", payload)
        self.assertEqual(payload["max_output_tokens"], 1200)

    def test_failed_provider_is_persisted_charged_and_never_retried(self):
        c = self.new(); body = self.body()
        self.result = RuntimeError("SECRET-exception")
        response = self.send(c["id"], body).json()
        self.assertEqual(response["turn"]["state"], "failed")
        self.assertNotIn("SECRET", json.dumps(response))
        self.assertEqual(self.send(c["id"], body).json(), response)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.client.get('/api/chat/status').json()["remaining"]["global_requests"], 99)

    def test_validation_rejects_boolean_numeric_extra_consent_nonfinite(self):
        c = self.new()
        mutations = [lambda b: b.update(consent=1), lambda b: b.update(actor="forged"), lambda b: b["context"].update(start=True), lambda b: b["context"]["preset"].update(font_size=True), lambda b: b["context"].update(start=float("inf")), lambda b: b.update(message="  "), lambda b: b.update(expected_revision=True)]
        for mutate in mutations:
            body = self.body(); mutate(body)
            response = self.client.post(f'/api/chat/conversations/{c["id"]}/messages', headers={**self.headers, "Content-Type": "application/json"}, content=json.dumps(body))
            self.assertEqual(response.status_code, 422, response.text)
        self.assertFalse(self.calls)

    def test_duplicate_json_keys_rejected(self):
        response = self.client.post('/api/chat/conversations', content='{"mode":"preset","mode":"studio"}', headers={**self.headers, "Content-Type":"application/json"})
        self.assertEqual(response.status_code, 422)

    def test_malicious_output_is_failed(self):
        cases = []
        for pp, dp in [({"id": "hijack"}, {}), ({"font_size": True}, {}), ({"caption_y": 12}, {}), ({}, {"asset_id": "f"*32}), ({}, {"end": 1, "start": 2})]:
            cases.append(provider_result({"assistant_text":"제안입니다", "proposal":{"preset_patch": pp, "draft_patch":dp, "suggest_render": False}}))
        refused = provider_result(); refused["output"][0]["content"] = [{"type":"refusal", "refusal":"no"}]; cases.append(refused)
        incomplete = provider_result(); incomplete["status"] = "incomplete"; cases.append(incomplete)
        duplicate = provider_result(); duplicate["output"][0]["content"][0]["text"] = '{"assistant_text":"a","assistant_text":"b","proposal":{}}'; cases.append(duplicate)
        claim = provider_result({"assistant_text":"저장했습니다", "proposal":{"preset_patch":{}, "draft_patch":{}, "suggest_render":False}}); cases.append(claim)
        for value in cases:
            self.result = value
            response = self.send(self.new()["id"], self.body())
            self.assertEqual(response.json()["turn"]["state"], "failed", response.text)

    def test_completion_claim_particles_and_noun_phrases_fail_closed(self):
        claims = [
            "프리셋 저장이 완료되었습니다. 영상 제작도 완료되었습니다.",
            "영상의 렌더링은 성공적으로 완료되었습니다.",
            "프리셋 저장 작업이 정상적으로 끝났습니다.",
            "변경 사항 반영 처리가 완료됐습니다.",
            "영상이 만들어졌습니다.",
            "프리셋을 생성했습니다.",
            "Video rendering is complete.",
            "Preset saving has been completed.",
        ]
        before = self.app.state.store.presets()
        for text in claims:
            with self.subTest(text=text):
                self.result = provider_result({"assistant_text": text, "proposal": {"preset_patch": {}, "draft_patch": {}, "suggest_render": False}})
                conversation = self.new(); body = self.body()
                response = self.send(conversation["id"], body)
                self.assertEqual(response.status_code, 200)
                turn = response.json()["turn"]
                self.assertEqual(turn["state"], "failed")
                self.assertEqual(turn["assistant_text"], "")
                self.assertIsNone(turn["proposal"])
                self.assertEqual(self.send(conversation["id"], body).json(), response.json())
        self.assertEqual(self.app.state.store.presets(), before)
        self.assertEqual(self.app.state.store.jobs(), [])
        self.assertEqual(len(self.calls), len(claims))

    def test_future_user_actions_are_not_completion_claims(self):
        for text in ["배경색을 제안합니다. 반영하려면 제안 반영을 눌러 주세요.",
                     "저장 버튼을 눌러야 프리셋으로 보관됩니다. 아직 저장하지 않았습니다.",
                     "영상 제작은 사용자가 영상 만들기를 눌러 시작해야 합니다."]:
            with self.subTest(text=text):
                self.result = provider_result({"assistant_text": text, "proposal": {"preset_patch": {}, "draft_patch": {}, "suggest_render": False}})
                self.assertEqual(self.send(self.new()["id"], self.body()).json()["turn"]["state"], "completed")

    def test_nullable_patch_normalization(self):
        self.result = provider_result({"assistant_text":"제안입니다", "proposal":{"preset_patch":{"name":None}, "draft_patch":{"end":None}, "suggest_render":False}})
        turn = self.send(self.new()["id"], self.body()).json()["turn"]
        self.assertEqual(turn["state"], "completed")
        self.assertEqual(turn["proposal"]["draft_patch"], {})

    def test_image_normalized_private_and_selected_only(self):
        result = self.client.post('/api/chat/attachments', files={"file":("../ref.png",png(),"image/png")}, headers=self.headers)
        self.assertEqual(result.status_code,200,result.text)
        descriptor = result.json()
        self.assertEqual(descriptor["name"], "ref.png")
        data = self.client.get(descriptor["url"])
        self.assertEqual(data.status_code,200)
        self.assertEqual(data.headers["content-type"], "image/jpeg")
        with Image.open(io.BytesIO(data.content)) as image:
            self.assertEqual(image.format,"JPEG"); self.assertFalse(image.getexif())
        response = self.send(self.new()["id"],self.body(attachment_ids=[descriptor["id"]]))
        self.assertEqual(response.json()["turn"]["state"],"completed",response.text)
        self.assertEqual(self.calls[0]["input"][0]["content"][1]["detail"],"low")
        self.assertTrue(self.calls[0]["input"][0]["content"][1]["image_url"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(self.client.get('/assets/'+descriptor["id"]+'.jpg').status_code,404)
        self.assertEqual(self.send(self.new()["id"],self.body(attachment_ids=['f'*32])).status_code,404)

    def test_image_bad_format_size_and_pixel_limit(self):
        for data in (b'<svg></svg>', b'GIF89a', png((3000,3000))):
            self.assertEqual(self.client.post('/api/chat/attachments',files={"file":("bad.png",data)},headers=self.headers).status_code,422)
        self.assertEqual(self.client.post('/api/chat/attachments',content=b'x'*(IMAGE_BODY_LIMIT+1),headers=self.headers).status_code,413)

    def test_storage_caps_and_private_image_symlink(self):
        store=self.app.state.chat_store
        c=self.new()
        with store.connect() as cx:
            for index in range(49):
                value={**c,"id":uuid.uuid4().hex};store.save(cx,value)
        self.assertEqual(self.client.post('/api/chat/conversations',json={"mode":"preset"},headers=self.headers).status_code,429)
        c["turns"]=[{"id":uuid.uuid4().hex,"state":"completed"} for _ in range(50)]
        with store.connect() as cx:store.save(cx,c)
        self.assertEqual(self.send(c["id"],self.body()).status_code,429)
        image=self.client.post('/api/chat/attachments',files={"file":("ref.png",png())},headers=self.headers).json()
        target=store.images/(image["id"]+'.jpg')
        target.unlink(); target.symlink_to(self.app.state.store.db)
        self.assertEqual(self.client.get(image["url"]).status_code,404)
        with store.connect() as cx:
            for _ in range(31):cx.execute('INSERT INTO attachments VALUES(?,?)',(uuid.uuid4().hex,'{}'))
        self.assertEqual(self.client.post('/api/chat/attachments',files={"file":("ref.png",png())},headers=self.headers).status_code,429)

    def test_inner_chunked_image_and_surrogate_input(self):
        prefix=b'--CHAT\r\nContent-Disposition: form-data; name="file"; filename="x.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'
        response=self.client.post('/api/chat/attachments',content=iter([prefix,b'x'*IMAGE_BODY_LIMIT,b'\r\n--CHAT--\r\n']),headers={**self.headers,'Content-Type':'multipart/form-data; boundary=CHAT'})
        self.assertEqual(response.status_code,413,response.text)
        response=self.client.post('/api/chat/conversations',content=b'{"mode":"preset","title":"\\ud800"}',headers={**self.headers,'Content-Type':'application/json'})
        self.assertEqual(response.status_code,422)

    def test_asset_owned_and_actual_duration(self):
        c = self.new(); body = self.body(); body["context"]["asset_id"]='a'*32
        self.assertEqual(self.send(c["id"],body).status_code,404)
        path=self.app.state.store.root/'assets'/'test.mp4'; path.write_bytes(b'synthetic')
        self.app.state.store.save_asset({"id":'a'*32,"path":"assets/test.mp4","duration":5})
        body["context"]["end"]=6
        self.assertEqual(self.send(c["id"],body).status_code,422)
        body["context"]["end"]=4
        self.assertEqual(self.send(c["id"],body).json()["turn"]["state"],"completed")
        text=self.calls[-1]["input"][0]["content"][0]["text"]
        self.assertEqual(json.loads(text)["source_duration"],5)
        self.assertNotIn("assets/test.mp4",text)

    def test_job_link_idempotent_owned(self):
        c=self.new(); jid='a'*32; body={"request_id":uuid.uuid4().hex,"job_id":jid}
        url=f'/api/chat/conversations/{c["id"]}/jobs'
        self.assertEqual(self.client.post(url,json=body,headers=self.headers).status_code,404)
        self.app.state.store.save_job({"id":jid,"status":"completed"})
        first=self.client.post(url,json=body,headers=self.headers)
        self.assertEqual(first.status_code,200,first.text)
        self.assertEqual(first.json()["job_ids"],[jid])
        self.assertEqual(self.client.post(url,json=body,headers=self.headers).json(),first.json())
        self.assertEqual(self.client.get(f'/api/chat/conversations/{c["id"]}').json()["job_ids"],[jid])

    def test_restart_pending_and_lru_no_false_interruption(self):
        c=self.new(); c["turns"]=[{"id":"a"*32,"state":"pending"}]
        with self.app.state.chat_store.connect() as cx:self.app.state.chat_store.save(cx,c)
        same=ChatStore(self.app.state.store.root,self.service)
        self.assertEqual(same.get(c["id"])["turns"][0]["state"],"pending")
        new_service=ChatService(self.root,config=CONFIG,provider=lambda _:provider_result())
        restarted=ChatStore(self.app.state.store.root,new_service)
        self.assertEqual(restarted.get(c["id"])["turns"][0]["state"],"failed")
        new_service.close()

    def test_no_config_disabled_manual_still_works(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp),allowed_hosts={"testserver"})
            with TestClient(app) as client:
                client.get('/api/session')
                self.assertFalse(client.get('/api/chat/status').json()["enabled"])
                self.assertEqual(client.get('/api/presets').status_code,200)

    def test_history_bounded_eight(self):
        c=self.new(); revision=0
        for index in range(10):
            response=self.send(c["id"],self.body(expected_revision=revision,message=str(index))).json()
            revision=response["conversation"]["revision"]
        context=json.loads(self.calls[-1]["input"][0]["content"][0]["text"])
        self.assertEqual(len(context["history"]),8)
        self.assertEqual(context["history"][0]["user"],"1")


class ChatWeb(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.app=create_web_app(self.root/'data',public_origin=ORIGIN,secret_file=self.root/'signing',limits=WebLimits(reserve_free_bytes=0))
        self.app.chat_service.close()
        self.calls=[]
        self.app.chat_service=ChatService(self.root/'data',config={**CONFIG,"ip_requests_per_day":1},provider=lambda p:(self.calls.append(p) or provider_result()))
        self.a=TestClient(self.app,base_url=ORIGIN,client=('192.0.2.1',1234))
        self.b=TestClient(self.app,base_url=ORIGIN,client=('192.0.2.1',1235))
        self.ha=self.auth(self.a);self.hb=self.auth(self.b)

    def auth(self,client):return {"Origin":ORIGIN,"X-Clip-Token":client.get('/api/session').json()["token"]}
    def tearDown(self):self.a.close();self.b.close();self.app.close();self.tmp.cleanup()
    def new(self,client,headers):return client.post('/api/chat/conversations',json={"mode":"studio"},headers=headers).json()
    def send(self,client,headers,c):return client.post(f'/api/chat/conversations/{c["id"]}/messages',json={"request_id":uuid.uuid4().hex,"expected_revision":0,"message":"hi","consent":True,"context":CONTEXT,"attachment_ids":[]},headers=headers)

    def test_signed_browser_isolation_csrf_origin_image_job(self):
        c=self.new(self.a,self.ha)
        self.assertEqual(self.b.get(f'/api/chat/conversations/{c["id"]}').status_code,404)
        self.assertEqual(self.b.get('/api/chat/conversations?mode=studio').json()["items"],[])
        self.assertEqual(self.a.post('/api/chat/conversations',json={"mode":"studio"}).status_code,403)
        self.assertEqual(self.a.post('/api/chat/conversations',json={"mode":"studio"},headers={**self.ha,"Origin":"https://evil.example"}).status_code,403)
        image=self.a.post('/api/chat/attachments',files={"file":("ref.png",png())},headers=self.ha).json()
        self.assertEqual(self.b.get(image["url"]).status_code,404)
        sid=self.a.cookies[COOKIE_NAME].split('.')[0]
        self.app.apps[sid].app.state.store.save_job({"id":'a'*32})
        bc=self.new(self.b,self.hb)
        self.assertEqual(self.b.post(f'/api/chat/conversations/{bc["id"]}/jobs',json={"request_id":uuid.uuid4().hex,"job_id":'a'*32},headers=self.hb).status_code,404)
        self.assertEqual(self.a.post('/api/chat/attachments',content=b'x'*(IMAGE_BODY_LIMIT+1),headers=self.ha).status_code,413)

    def test_cookie_rotation_xff_cannot_bypass_actor_quota(self):
        self.assertEqual(self.send(self.a,self.ha,self.new(self.a,self.ha)).json()["turn"]["state"],"completed")
        conversation=self.new(self.b,self.hb)
        result=self.send(self.b,{**self.hb,"X-Forwarded-For":"203.0.113.55"},conversation)
        self.assertEqual(result.status_code,429)
        self.assertEqual(self.b.get(f'/api/chat/conversations/{conversation["id"]}').json()["turns"][0]["state"],"failed")
        self.assertEqual(len(self.calls),1)
        self.assertIs(self.app.apps[self.a.cookies[COOKIE_NAME].split('.')[0]].app.state.chat_service,self.app.apps[self.b.cookies[COOKIE_NAME].split('.')[0]].app.state.chat_service)

    def test_different_verified_transport_actor_has_separate_allowance(self):
        self.assertEqual(self.send(self.a,self.ha,self.new(self.a,self.ha)).json()["turn"]["state"],"completed")
        with TestClient(self.app,base_url=ORIGIN,client=('192.0.2.2',1234)) as client:
            headers=self.auth(client)
            self.assertEqual(self.send(client,headers,self.new(client,headers)).json()["turn"]["state"],"completed")
        self.assertEqual(len(self.calls),2)

    def test_pending_replay_does_not_dispatch_or_interrupt(self):
        from concurrent.futures import ThreadPoolExecutor
        entered, release = threading.Event(), threading.Event()
        def blocked(payload):
            self.calls.append(payload); entered.set()
            if not release.wait(5): raise RuntimeError('test timeout')
            return provider_result()
        self.app.chat_service._provider = blocked
        c = self.new(self.a, self.ha)
        body = {"request_id":uuid.uuid4().hex,"expected_revision":0,"message":"hi","consent":True,"context":CONTEXT,"attachment_ids":[]}
        url = f'/api/chat/conversations/{c["id"]}/messages'
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.a.post,url,json=body,headers=self.ha)
            try:
                self.assertTrue(entered.wait(3))
                pending = self.a.post(url,json=body,headers=self.ha)
                self.assertEqual(pending.status_code,200,pending.text)
                self.assertEqual(pending.json()["turn"]["state"],"pending")
                self.assertEqual(len(self.calls),1)
                sid=self.a.cookies[COOKIE_NAME].split('.')[0]
                self.assertEqual(self.app.apps[sid].references,1)
                self.assertIn(sid,self.app.chat_service._active)
            finally: release.set()
            completed=future.result(5)
        self.assertEqual(completed.json()["turn"]["state"],"completed")
        self.assertEqual(self.a.post(url,json=body,headers=self.ha).json(),completed.json())
        self.assertEqual(self.app.reserved_bytes,0)

    def test_cancelled_chat_holds_provider_and_request_leases(self):
        entered, release = threading.Event(), threading.Event()
        def blocked(payload):
            self.calls.append(payload); entered.set()
            if not release.wait(5): raise RuntimeError('test timeout')
            return provider_result()
        self.app.chat_service._provider=blocked
        c=self.new(self.a,self.ha)
        sid=self.a.cookies[COOKIE_NAME].split('.')[0]
        body=json.dumps({"request_id":uuid.uuid4().hex,"expected_revision":0,"message":"hi","consent":True,"context":CONTEXT,"attachment_ids":[]}).encode()
        scope={"type":"http","asgi":{"version":"3.0"},"http_version":"1.1","scheme":"https","method":"POST","path":f'/api/chat/conversations/{c["id"]}/messages',"raw_path":b'/',"query_string":b'',"root_path":"","server":('chat.example',443),"client":('192.0.2.1',1234),"headers":[(b'host',b'chat.example'),(b'origin',ORIGIN.encode()),(b'content-type',b'application/json'),(b'x-clip-token',self.ha['X-Clip-Token'].encode()),(b'cookie',(COOKIE_NAME+'='+self.a.cookies[COOKIE_NAME]).encode())]}
        async def scenario():
            sent=[]
            async def receive():return {"type":"http.request","body":body,"more_body":False}
            async def send(value):sent.append(value)
            task=asyncio.create_task(self.app(scope,receive,send))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait,3))
                task.cancel(); await asyncio.sleep(.05)
                self.assertFalse(task.done())
                self.assertEqual(self.app.requests,1)
                self.assertIn(sid,self.app.chat_service._active)
                self.assertGreater(self.app.reserved_bytes,0)
            finally:release.set()
            with self.assertRaises(asyncio.CancelledError):await task
            self.assertEqual(sent,[])
        asyncio.run(scenario())
        self.assertEqual(self.app.requests,0)
        self.assertEqual(self.app.reserved_bytes,0)
        self.assertEqual(self.a.get(f'/api/chat/conversations/{c["id"]}').json()['turns'][0]['state'],'completed')
        self.assertEqual(self.a.get('/api/chat/status').json()['remaining']['global_requests'],99)

    def test_chunked_image_limits_inner_and_outer_and_disk_reservation(self):
        import dataclasses
        for client,headers in ((self.a,self.ha),):
            boundary='CHATTEST'
            prefix=b'--CHATTEST\r\nContent-Disposition: form-data; name="file"; filename="x.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'
            content=iter([prefix,b'x'*IMAGE_BODY_LIMIT,b'\r\n--CHATTEST--\r\n'])
            response=client.post('/api/chat/attachments',content=content,headers={**headers,'Content-Type':'multipart/form-data; boundary='+boundary})
            self.assertEqual(response.status_code,413,response.text)
        self.assertEqual(self.app.reserved_bytes,0)
        self.app.limits=dataclasses.replace(self.app.limits,session_bytes=1)
        self.assertEqual(self.a.post('/api/chat/attachments',files={'file':('ref.png',png())},headers=self.ha).status_code,507)

    def test_actor_ipv6_subnet_and_invalid_group(self):
        key=b'synthetic'
        self.assertEqual(actor_hash(('2001:db8::1',1),key),actor_hash(('2001:db8::2',2),key))
        self.assertEqual(actor_hash(('bad',1),key),actor_hash(None,key))
        self.assertNotEqual(actor_hash(('192.0.2.1',1),key),actor_hash(('192.0.2.2',1),key))


if __name__=='__main__': unittest.main()

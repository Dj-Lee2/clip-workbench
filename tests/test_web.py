"""Anonymous web boundary regressions. Fixtures are synthetic, not provider data."""
import asyncio
import concurrent.futures
import dataclasses
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from clipworkbench.server import create_app

ORIGIN = "https://video.mnav.shop"
PRESET = {"name": "private preset", "background": "#172131", "title_color": "#FFFFFF",
          "caption_color": "#FFFFFF", "accent": "#123456", "caption_y": 0.8,
          "font_size": 42, "fit": "contain"}


class WebIntegrationContract(unittest.TestCase):
    def test_explicit_web_mode_preserves_local_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(Path(tmp), public_origin=ORIGIN, session_token="test-token", deployment_mode="web")
            with TestClient(app, base_url=ORIGIN) as client:
                response = client.get("/api/session")
                self.assertEqual(response.status_code, 200)
                self.assertIn("Secure", response.headers["set-cookie"])
                body = client.get("/api/bootstrap").json()
                self.assertEqual(body["deployment_mode"], "web")
                self.assertIn("VPS", body["storage_notice"])
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(Path(tmp), allowed_hosts={"testserver"})
            with TestClient(app) as client:
                self.assertNotIn("Secure", client.get("/api/session").headers["set-cookie"])
                self.assertEqual(client.get("/api/bootstrap").json()["deployment_mode"], "local")
                self.assertEqual(client.get("/api/session", headers={"Origin": "https://testserver"}).status_code, 403)


class WebTests(unittest.TestCase):
    def setUp(self):
        from clipworkbench.web import create_web_app, WebLimits, COOKIE_NAME
        self.make_app, self.Limits, self.cookie_name = create_web_app, WebLimits, COOKIE_NAME
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.key = self.root / "signing"
        self.apps = []
        self.clients = []
        self.app = self.build()

    def build(self, **overrides):
        limits = dataclasses.replace(self.Limits(), reserve_free_bytes=0, **overrides)
        app = self.make_app(self.root / "data", public_origin=ORIGIN, secret_file=self.key, limits=limits)
        self.apps.append(app)
        return app

    def client(self, app=None):
        client = TestClient(app or self.app, base_url=ORIGIN)
        self.clients.append(client)
        return client

    def auth(self, client):
        response = client.get("/api/session")
        self.assertEqual(response.status_code, 200, response.text)
        return {"X-Clip-Token": response.json()["token"], "Origin": ORIGIN}

    def entry(self, client):
        sid = client.cookies[self.cookie_name].split(".")[0]
        return self.app.apps[sid]

    def rebuild(self, **limits):
        self.app.close()
        self.app = self.build(**limits)
        return self.app

    def tearDown(self):
        for client in self.clients:
            client.close()
        for app in self.apps:
            app.close()
        self.tmp.cleanup()

    def test_public_health_never_creates_namespace_or_cookie(self):
        client = self.client()
        self.assertEqual(client.get("/api/health").status_code, 200)
        self.assertEqual(list((self.root / "data/workspaces").iterdir()), [])
        self.assertFalse(client.cookies)
        self.assertNotIn("token", client.get("/api/health").json())

    def test_only_real_initial_get_paths_mint_workspaces(self):
        client = self.client()
        for path in ("/api/library", "/api/bootstrap", "/api/media/" + "a" * 32,
                     "/api/jobs/" + "a" * 32, "/random"):
            self.assertEqual(client.get(path).status_code, 401, path)
        self.assertEqual(client.get('/assets/unknown.js').status_code, 404)
        self.assertEqual(client.post("/api/session").status_code, 401)
        self.assertEqual(client.head("/").status_code, 401)
        self.assertFalse(client.cookies)
        self.assertEqual(self.app.workspace_count, 0)
        self.assertEqual(client.get("/studio").status_code, 200)
        self.assertEqual(self.app.workspace_count, 1)

    def test_public_build_assets_do_not_use_private_request_slots(self):
        # A font burst must not starve the initial /api/session request.
        asset = next((Path(__file__).resolve().parents[1] / 'clipworkbench/static/assets').glob('index-*.js'))
        client = self.client()
        self.app.requests = self.app.limits.max_requests
        try:
            response = client.get('/assets/' + asset.name)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content, asset.read_bytes())
            self.assertIn('immutable', response.headers['cache-control'])
            self.assertFalse(client.cookies)
            self.assertEqual(self.app.workspace_count, 0)
            self.assertIn(client.get('/assets/%2e%2e/%2e%2e/web.py').status_code, (401,404))
            self.assertEqual(client.get('/api/health', headers={'Origin':'https://other.example'}).status_code,403)
        finally:
            self.app.requests = 0

    def test_cookie_attributes_and_distinct_stable_tokens(self):
        first, second = self.client(), self.client()
        response = first.get("/api/session")
        header = response.headers.get("set-cookie", "")
        for marker in ("Secure", "HttpOnly", "SameSite=strict", "Path=/", "Max-Age=15552000"):
            self.assertIn(marker, header)
        self.assertNotIn("Domain=", header)
        token = response.json()["token"]
        self.assertEqual(token, self.auth(first)["X-Clip-Token"])
        self.assertNotEqual(token, self.auth(second)["X-Clip-Token"])
        self.assertNotEqual(first.cookies[self.cookie_name], second.cookies[self.cookie_name])
        self.assertEqual(stat.S_IMODE(self.key.stat().st_mode), 0o600)

    def test_isolation_presets_and_cross_session_token(self):
        first, second = self.client(), self.client()
        h1, h2 = self.auth(first), self.auth(second)
        self.assertEqual(first.post("/api/presets", json=PRESET, headers=h1).status_code, 200)
        self.assertEqual(len(first.get("/api/presets").json()["items"]), 4)
        self.assertEqual(len(second.get("/api/presets").json()["items"]), 3)
        self.assertEqual(second.post("/api/presets", json=PRESET, headers=h1).status_code, 401)
        self.assertEqual(first.post("/api/presets", json=PRESET, headers={"Origin": ORIGIN}).status_code, 401)
        self.assertEqual(first.post("/api/presets", json=PRESET, headers={"X-Clip-Token": h1["X-Clip-Token"]}).status_code, 403)
        self.assertEqual(second.post("/api/presets", json=PRESET, headers=h2).status_code, 200)
        self.assertEqual(first.get("/api/projects", headers={"X-Clip-Token": "malformed"}).status_code, 401)
        self.assertEqual(first.post("/api/presets", json=PRESET, headers={**h1, "X-Clip-Token": "malformed"}).status_code, 401)

    def test_cross_user_media_job_and_output_ids_are_not_authority(self):
        first, second, anonymous = self.client(), self.client(), self.client()
        self.auth(first)
        self.auth(second)
        store = self.entry(first).app.state.store
        asset_id, job_id = "a" * 32, "b" * 32
        (store.root / "assets/private.mp4").write_bytes(b"private-source")
        store.save_asset({"id": asset_id, "path": "assets/private.mp4"})
        folder = store.root / "jobs" / job_id
        folder.mkdir()
        (folder / "video.mp4").write_bytes(b"private-output")
        store.save_job({"id": job_id, "status": "completed"})
        for path in (f"/api/media/{asset_id}", f"/api/jobs/{job_id}", f"/api/jobs/{job_id}/files/video.mp4"):
            self.assertEqual(first.get(path).status_code, 200)
            self.assertEqual(second.get(path).status_code, 404)
            self.assertEqual(anonymous.get(path).status_code, 401)
        self.assertEqual(second.get("/api/projects").json()["items"], [])

    def test_forged_cookie_and_duplicate_cookie_fail_closed(self):
        first, second = self.client(), self.client()
        self.auth(first)
        self.auth(second)
        one, two = first.cookies[self.cookie_name], second.cookies[self.cookie_name]
        forged = one.split(".")[0] + "." + ".".join(two.split(".")[1:])
        response = first.get("/api/projects", headers={"Cookie": f"{self.cookie_name}={forged}"})
        self.assertEqual(response.status_code, 401)
        for value in ("../escape", "a" * 32, "x" * 5000):
            self.assertEqual(first.get("/api/session", headers={"Cookie": f"{self.cookie_name}={value}"}).status_code, 401)
        self.assertEqual(first.get("/api/session", headers={"Cookie": f"{self.cookie_name}={one}; {self.cookie_name}={two}"}).status_code, 401)
        self.assertEqual(self.app.workspace_count, 2)

    def test_cookie_and_history_survive_restart(self):
        first = self.client()
        token = self.auth(first)["X-Clip-Token"]
        first.post("/api/presets", json=PRESET, headers={"X-Clip-Token": token, "Origin": ORIGIN})
        cookie = first.cookies[self.cookie_name]
        self.rebuild()
        new = self.client()
        new.cookies.set(self.cookie_name, cookie)
        self.assertEqual(self.auth(new)["X-Clip-Token"], token)
        self.assertEqual(len(new.get("/api/presets").json()["items"]), 4)
        self.assertEqual(self.app.workspace_count, 1)

    def test_origin_host_https_fetch_metadata_before_creation(self):
        client = self.client()
        for headers in ({"Host": "evil.example"}, {"Host": "video.mnav.shop:443"},
                        {"Origin": "https://evil.example"}, {"Origin": "null"},
                        {"Origin": ORIGIN + "/"}, {"Sec-Fetch-Site": "cross-site"},
                        {"Sec-Fetch-Site": "same-site"}, {"Host": "video.mnav.shop@evil.example"}):
            self.assertEqual(client.get("/api/session", headers=headers).status_code, 403, headers)
        self.assertEqual(client.get(ORIGIN.replace("https:", "http:") + "/api/session",
                                    headers={"X-Forwarded-Proto": "https"}).status_code, 403)
        self.assertEqual(self.app.workspace_count, 0)
        self.assertFalse(client.cookies)

    def test_workspace_cap_and_creation_rate(self):
        self.rebuild(max_workspaces=2, new_sessions_per_minute=1)
        self.auth(self.client())
        self.assertEqual(self.client().get("/api/session").status_code, 429)
        self.rebuild(max_workspaces=1)
        self.assertEqual(self.client().get("/api/session").status_code, 503)
        self.assertEqual(self.app.workspace_count, 1)

    def test_idle_cache_eviction_does_not_lose_rate_or_history(self):
        self.rebuild(max_active_apps=1, requests_per_minute=4)
        one = self.client()
        self.auth(one)
        cookie = one.cookies[self.cookie_name]
        two = self.client()
        self.auth(two)
        self.assertEqual(len(self.app.apps), 1)
        self.assertEqual(one.get("/api/projects").status_code, 200)
        self.assertEqual(one.cookies[self.cookie_name], cookie)
        for _ in range(2):
            self.assertEqual(one.get("/api/projects").status_code, 200)
        self.assertEqual(one.get("/api/projects").status_code, 429)
        self.assertEqual(len(self.app.apps), 1)

    def test_search_rate_and_global_search_bound(self):
        self.rebuild(searches_per_minute=1)
        client = self.client()
        h = self.auth(client)
        with patch("clipworkbench.explorer.search_videos", return_value=[]):
            self.assertEqual(client.post("/api/explore", json={"query": "test"}, headers=h).status_code, 200)
            self.assertEqual(client.post("/api/explore", json={"query": "test"}, headers=h).status_code, 429)

    def test_session_global_and_free_disk_quotas_reject_before_writes(self):
        client = self.client()
        h = self.auth(client)
        self.app.limits = dataclasses.replace(self.app.limits, session_bytes=1)
        self.assertEqual(client.post("/api/presets", json=PRESET, headers=h).status_code, 507)
        self.app.limits = dataclasses.replace(self.app.limits, session_bytes=1024**3, global_bytes=1)
        self.assertEqual(client.post("/api/media/demo", json={}, headers=h).status_code, 507)
        self.app.limits = dataclasses.replace(self.app.limits, global_bytes=10*1024**3, reserve_free_bytes=10**30)
        self.assertEqual(client.post("/api/media/demo", json={}, headers=h).status_code, 507)
        self.assertEqual(list((self.entry(client).app.state.store.root / "assets").iterdir()), [])
        self.assertEqual(len(client.get("/api/presets").json()["items"]), 3)

    def seed_asset(self, client):
        store = self.entry(client).app.state.store
        asset_id = "a" * 32
        path = store.root / "assets/source.mp4"
        path.write_bytes(b"synthetic")
        store.save_asset({"id": asset_id, "path": "assets/source.mp4", "duration": 1, "size": 9})
        return {"asset_id": asset_id, "preset_id": "clean", "end": 1}

    def test_shared_worker_pending_cap_and_running_app_not_evicted(self):
        self.rebuild(max_active_apps=2, max_pending_jobs=2)
        one, two = self.client(), self.client()
        h1, h2 = self.auth(one), self.auth(two)
        body1, body2 = self.seed_asset(one), self.seed_asset(two)
        self.assertIs(self.entry(one).app.state.executor, self.entry(two).app.state.executor)
        self.assertEqual(self.app.executor._max_workers, 1)
        entered, release = threading.Event(), threading.Event()
        def render(*args, **kwargs):
            entered.set()
            release.wait(10)
            raise RuntimeError("synthetic renderer stopped")
        with patch("clipworkbench.web.WorkspaceResources.render_project", side_effect=render):
            try:
                self.assertEqual(one.post("/api/jobs", json=body1, headers=h1).status_code, 200)
                self.assertTrue(entered.wait(5))
                self.assertEqual(two.post("/api/jobs", json=body2, headers=h2).status_code, 200)
                self.assertEqual(one.post("/api/jobs", json=body1, headers=h1).status_code, 429)
                self.assertEqual(self.client().get("/api/session").status_code, 503)
                self.assertEqual(self.app.workspace_count, 2)
                self.assertEqual(len(one.get("/api/projects").json()["items"]), 1)
            finally:
                release.set()
                self.app.executor.shutdown(wait=True)
        self.assertEqual(self.app.pending_jobs, 0)

    def test_recovered_jobs_only_interrupted_once_per_process(self):
        self.rebuild(max_active_apps=1)
        one = self.client()
        self.auth(one)
        store = self.entry(one).app.state.store
        store.save_job({"id": "a" * 32, "status": "queued"})
        self.auth(self.client())
        self.assertEqual(one.get("/api/jobs/" + "a" * 32).json()["status"], "queued")
        cookie = one.cookies[self.cookie_name]
        self.rebuild()
        restarted = self.client()
        restarted.cookies.set(self.cookie_name, cookie)
        self.assertEqual(restarted.get("/api/jobs/" + "a" * 32).json()["status"], "failed")

    def test_upload_size_limit_and_chunked_limit(self):
        client = self.client()
        h = self.auth(client)
        self.assertEqual(client.post("/api/media", content=b"x", headers={**h, "Content-Length": str(400*1024**2)}).status_code, 413)
        self.assertEqual(client.post("/api/presets", content=iter([b"x"*70000, b"x"*70000]),
                                     headers={**h, "Content-Type": "application/json"}).status_code, 413)
        self.assertEqual(self.app.pending_jobs, 0)
        self.assertEqual(self.app.reserved_bytes, 0)

    def test_storage_record_caps_and_render_quota(self):
        self.rebuild(max_assets=1, max_projects=1)
        client = self.client()
        h = self.auth(client)
        body = self.seed_asset(client)
        self.assertEqual(client.post("/api/media/demo", json={}, headers=h).status_code, 429)
        self.app.limits = dataclasses.replace(self.app.limits, session_bytes=1)
        self.assertEqual(client.post("/api/jobs", json=body, headers=h).status_code, 507)
        self.assertEqual(client.get("/api/projects").json()["items"], [])

    def test_root_lock_and_restricted_key(self):
        from clipworkbench.instance import WorkspaceBusy
        with self.assertRaises(WorkspaceBusy):
            self.build()
        self.app.close()
        self.key.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "signing"):
            self.build()
        self.key.chmod(0o600)
        self.app = self.build()

    def test_origin_cli_parser(self):
        from clipworkbench.web import validate_public_origin
        self.assertEqual(validate_public_origin(ORIGIN), ORIGIN)
        for bad in ("http://example.com", "https://user:pass@example.com", "https://example.com/",
                    "https://example.com/path", "https://example.com?x=1", "https://example.com#f",
                    "https://example.com:443", "https://example.com\\evil", "https://EXAMPLE.COM"):
            with self.assertRaises(ValueError, msg=bad):
                validate_public_origin(bad)

    def test_timeout_keeps_write_lease_until_thread_really_finishes(self):
        self.rebuild(request_timeout=1)
        first, other = self.client(), self.client()
        headers = self.auth(first)
        other.cookies.update(first.cookies)
        store = self.entry(first).app.state.store
        started, finish = threading.Event(), threading.Event()
        original = store.create_preset
        def delayed(value):
            started.set()
            finish.wait(8)
            return original(value)
        with patch.object(store, "create_preset", side_effect=delayed):
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as worker:
                future = worker.submit(first.post, "/api/presets", json=PRESET, headers=headers)
                try:
                    self.assertTrue(started.wait(3))
                    time.sleep(1.1)
                    self.assertFalse(future.done())
                    self.assertEqual(self.entry(first).references, 1)
                    self.assertGreater(self.app.reserved_bytes, 0)
                    self.assertEqual(other.post("/api/presets", json=PRESET, headers=headers).status_code, 429)
                finally:
                    finish.set()
                self.assertEqual(future.result(timeout=5).status_code, 408)
        self.assertEqual(self.app.reserved_bytes, 0)
        self.assertEqual(self.entry(first).references, 0)
        self.assertEqual(len(first.get("/api/presets").json()["items"]), 4)

    def test_cancelled_request_retains_operation_lease(self):
        client = self.client()
        headers = self.auth(client)
        sid = client.cookies[self.cookie_name].split(".")[0]
        store = self.entry(client).app.state.store
        started, finish = threading.Event(), threading.Event()
        original = store.create_preset
        def delayed(value):
            started.set()
            finish.wait(8)
            return original(value)
        async def scenario():
            payload = json.dumps(PRESET).encode()
            scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
                     "scheme": "https", "method": "POST", "http_version": "1.1",
                     "path": "/api/presets", "raw_path": b"/api/presets", "query_string": b"",
                     "server": ("test", 443), "client": ("127.0.0.1", 1),
                     "headers": [(b"host", ORIGIN.removeprefix("https://").encode()),
                                 (b"origin", ORIGIN.encode()), (b"x-clip-token", headers["X-Clip-Token"].encode()),
                                 (b"cookie", (self.cookie_name + "=" + client.cookies[self.cookie_name]).encode()),
                                 (b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())]}
            async def receive():
                return {"type": "http.request", "body": payload, "more_body": False}
            async def send(message):
                pass
            request = asyncio.create_task(self.app(scope, receive, send))
            try:
                for _ in range(300):
                    if started.is_set():
                        break
                    await asyncio.sleep(.01)
                self.assertTrue(started.is_set())
                request.cancel()
                await asyncio.sleep(.05)
                self.assertEqual(self.app.sessions[sid].writes, 1)
                self.assertEqual(self.app.apps[sid].references, 1)
                self.assertGreater(self.app.reserved_bytes, 0)
            finally:
                finish.set()
            with self.assertRaises(asyncio.CancelledError):
                await request
        with patch.object(store, "create_preset", side_effect=delayed):
            asyncio.run(scenario())
        self.assertEqual(self.app.sessions[sid].writes, 0)
        self.assertEqual(self.app.reserved_bytes, 0)

    def test_cross_session_upload_and_search_inflight_caps(self):
        self.rebuild(max_uploads=1, max_searches=1)
        one, two = self.client(), self.client()
        h1, h2 = self.auth(one), self.auth(two)
        started, finish = threading.Event(), threading.Event()
        def blocked(*args):
            started.set()
            finish.wait(5)
            raise RuntimeError("synthetic provider failure")
        for target, path, body in (("clipworkbench.explorer.search_videos", "/api/explore", {"query": "x"}),
                                   ("clipworkbench.media.generate_demo_source", "/api/media/demo", {})):
            started.clear()
            finish.clear()
            with patch(target, side_effect=blocked), concurrent.futures.ThreadPoolExecutor(max_workers=1) as worker:
                future = worker.submit(one.post, path, json=body, headers=h1)
                try:
                    self.assertTrue(started.wait(3))
                    self.assertEqual(two.post(path, json=body, headers=h2).status_code, 429)
                finally:
                    finish.set()
                    future.result(timeout=5)
        self.assertEqual(self.app.uploads, 0)
        self.assertEqual(self.app.searches, 0)
        self.assertEqual(self.app.reserved_bytes, 0)

    def test_request_and_per_session_caps(self):
        client = self.client()
        self.auth(client)
        self.app.requests = self.app.limits.max_requests
        try:
            self.assertEqual(client.get("/api/projects").status_code, 503)
        finally:
            self.app.requests = 0
        entry = self.entry(client)
        entry.references = self.app.limits.max_session_requests
        try:
            self.assertEqual(client.get("/api/projects").status_code, 429)
        finally:
            entry.references = 0

    def test_expired_cookie_and_symlink_workspace_denied(self):
        client = self.client()
        self.auth(client)
        sid = client.cookies[self.cookie_name].split(".")[0]
        issued = str(int(time.time()) - 180 * 24 * 3600 - 1)
        expired = sid + "." + issued + "." + self.app.mac("workspace", sid + "." + issued)
        self.assertEqual(client.get("/api/session", headers={"Cookie": self.cookie_name + "=" + expired}).status_code, 401)
        self.app.close()
        (self.root / "data/workspaces" / ("f" * 32)).symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "unexpected"):
            self.build()

    def test_existing_binary_key_and_symlink_key_rejection(self):
        self.app.close()
        self.assertEqual(self.key.stat().st_size, 32)
        key_path = self.root / "link"
        key_path.symlink_to(self.key)
        with self.assertRaises(ValueError):
            self.make_app(self.root / "data", public_origin=ORIGIN, secret_file=key_path)
        self.app = self.build()

    def test_real_isolated_render_upload_and_download(self):
        from clipworkbench.media import generate_demo_source, ffmpeg_executable
        client, other = self.client(), self.client()
        headers = self.auth(client)
        self.auth(other)
        source = self.root / "native-demo.mp4"
        generate_demo_source(source)
        response = client.post("/api/media", files={"file": ("native-demo.mp4", source.read_bytes(), "video/mp4")}, headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        asset = response.json()
        self.assertEqual(other.get(asset["url"]).status_code, 404)
        job = client.post("/api/jobs", json={"asset_id": asset["id"], "preset_id": "clean", "end": .3,
                                            "title": "실제 웹 출력", "script": "검증"}, headers=headers)
        self.assertEqual(job.status_code, 200, job.text)
        job_id = job.json()["id"]
        result = None
        for _ in range(120):
            result = client.get("/api/jobs/" + job_id).json()
            if result["status"] not in {"running", "queued"}:
                break
            time.sleep(.25)
        self.assertEqual(result["status"], "completed", result)
        for name, url in result["downloads"].items():
            self.assertEqual(client.get(url).status_code, 200, name)
            self.assertEqual(other.get(url).status_code, 404)
        movie = self.entry(client).app.state.store.root / "jobs" / job_id / "video.mp4"
        decoded = subprocess.run([ffmpeg_executable(), "-v", "error", "-xerror", "-i", str(movie), "-f", "null", "-"], capture_output=True, timeout=30)
        self.assertEqual(decoded.returncode, 0, "native generated MP4 failed whole-file decode")
        self.app.executor.shutdown(wait=True)
        self.assertEqual(self.app.pending_jobs, 0)


    @unittest.skipUnless(os.environ.get("CLIP_WEB_BROWSER_MODULE") and os.environ.get("CLIP_WEB_CHROMIUM"),
                         "native browser gate requires explicit existing Playwright/Chromium paths")
    def test_native_https_browser_context_isolation(self):
        import uvicorn
        cert, key = self.root / "tls-cert.pem", self.root / "tls-private.pem"
        generated = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                                    "-subj", "/CN=" + ORIGIN.removeprefix("https://"),
                                    "-keyout", str(key), "-out", str(cert)], capture_output=True, timeout=20)
        self.assertEqual(generated.returncode, 0)
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        sock.listen(16)
        port = sock.getsockname()[1]
        config = uvicorn.Config(self.app, host="127.0.0.1", port=port, ssl_keyfile=str(key), ssl_certfile=str(cert),
                                access_log=False, log_level="error", proxy_headers=False)
        server = uvicorn.Server(config)
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        script = r'''
const assert = require('node:assert/strict');
const {chromium} = require(process.env.CLIP_WEB_BROWSER_MODULE);
(async () => {
 const origin = process.env.CLIP_TEST_ORIGIN, host = new URL(origin).hostname;
 const browser = await chromium.launch({executablePath:process.env.CLIP_WEB_CHROMIUM, headless:true,
  args:['--no-sandbox','--no-proxy-server',`--host-resolver-rules=MAP ${host} 127.0.0.1:${process.env.CLIP_TEST_PORT}`]});
 const checks=[];
 try {
  const a=await browser.newContext({ignoreHTTPSErrors:true}), b=await browser.newContext({ignoreHTTPSErrors:true});
  const pa=await a.newPage(), pb=await b.newPage();
  await pa.goto(origin+'/studio'); await pb.goto(origin+'/projects');
  const token=async page=>page.evaluate(async()=>{const r=await fetch('/api/session');if(!r.ok)throw Error('session '+r.status+' '+await r.text());const data=await r.json();if(typeof data.token!=='string')throw Error('missing session token');return data.token;});
  const ta=await token(pa);
  const tb=await token(pb);
  assert.notEqual(ta,tb); checks.push('distinct browser namespace tokens');
  const ca=(await a.cookies()).find(c=>c.name==='__Host-clip_workspace');
  const cb=(await b.cookies()).find(c=>c.name==='__Host-clip_workspace');
  assert(ca && cb); assert.notEqual(ca.value,cb.value);
  assert(ca.secure && ca.httpOnly && ca.sameSite==='Strict' && ca.path==='/');
  assert(ca.expires>Date.now()/1000+170*86400); checks.push('native persistent secure HttpOnly Strict cookie');
  assert(!(await pa.evaluate(()=>document.cookie)).includes('__Host-clip_workspace')); checks.push('cookie inaccessible to page JS');
  const asset=await pa.evaluate(async token=>{
   const r=await fetch('/api/media/demo',{method:'POST',headers:{'X-Clip-Token':token,'Content-Type':'application/json'},body:'{}'});
   if(!r.ok) throw Error('demo '+r.status); return r.json();
  },ta);
  assert.equal(await pb.evaluate(async url=>(await fetch(url)).status,asset.url),404); checks.push('other context media denied');
  const job=await pa.evaluate(async ({token,id})=>{
   const r=await fetch('/api/jobs',{method:'POST',headers:{'X-Clip-Token':token,'Content-Type':'application/json'},
    body:JSON.stringify({asset_id:id,preset_id:'clean',end:.3,title:'브라우저 출력'})});
   if(!r.ok) throw Error('job '+r.status); return r.json();
  },{token:ta,id:asset.id});
  assert.equal(await pb.evaluate(async id=>(await fetch('/api/jobs/'+id)).status,job.id),404); checks.push('other context job denied');
  let result;
  for(let i=0;i<100;i++){
   result=await pa.evaluate(async id=>(await (await fetch('/api/jobs/'+id)).json()),job.id);
   if(!['running','queued'].includes(result.status)) break;
   await new Promise(r=>setTimeout(r,500));
  }
  assert.equal(result.status,'completed'); checks.push('native browser real render completed');
  for(const url of Object.values(result.downloads)){
   assert.equal(await pa.evaluate(async u=>(await fetch(u)).status,url),200);
   assert.equal(await pb.evaluate(async u=>(await fetch(u)).status,url),404);
  }
  checks.push('all three output downloads isolated');
  assert.equal(await pb.evaluate(async token=>(await fetch('/api/media/demo',{method:'POST',headers:{'X-Clip-Token':token,'Content-Type':'application/json'},body:'{}'})).status,ta),401);
  checks.push('other browser token rejected');
  console.log(JSON.stringify({native_browser:browser.version(),checks,count:checks.length}));
 } finally {await browser.close();}
})().catch(e=>{console.error(e.message);process.exitCode=1;});
'''
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            self.assertTrue(server.started)
            env = {**os.environ, "CLIP_TEST_ORIGIN": ORIGIN, "CLIP_TEST_PORT": str(port)}
            result = subprocess.run(["node", "-e", script], env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            observed = json.loads(result.stdout)
            self.assertEqual(observed["count"], len(observed["checks"]))
            self.assertEqual(observed["count"], 8)
            print("NATIVE_BROWSER " + result.stdout.strip())
        finally:
            server.should_exit = True
            worker.join(timeout=20)
            sock.close()
            self.assertFalse(worker.is_alive())


class WebLauncherTests(unittest.TestCase):
    def test_immediate_restart_after_served_keepalive_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with socket.socket() as reserve:
                reserve.bind(('127.0.0.1',0));port=reserve.getsockname()[1]
            command=[sys.executable,'-I',str(Path(__file__).resolve().parents[1]/'web_launcher.py'),
                     '--origin',ORIGIN,'--port',str(port),'--data-dir',str(root/'data'),
                     '--secret-file',str(root/'private')]
            children=[];peer=None
            request=('GET /api/health HTTP/1.1\r\nHost: '+ORIGIN.removeprefix('https://')+
                     '\r\nX-Forwarded-Proto: https\r\nConnection: keep-alive\r\n\r\n').encode()
            try:
                for iteration in range(2):
                    child=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                    children.append(child)
                    deadline=time.monotonic()+8
                    while time.monotonic()<deadline and child.poll() is None:
                        try:peer=socket.create_connection(('127.0.0.1',port),timeout=.3);break
                        except OSError:time.sleep(.05)
                    if peer is None:
                        self.fail('same-port restart failed on iteration '+str(iteration))
                    peer.settimeout(5);peer.sendall(request);data=b''
                    while b'\r\n\r\n' not in data:data+=peer.recv(4096)
                    head,body=data.split(b'\r\n\r\n',1)
                    self.assertIn(b'200 OK',head)
                    length=int(next(row.split(b':',1)[1] for row in head.split(b'\r\n') if row.lower().startswith(b'content-length:')))
                    while len(body)<length:body+=peer.recv(4096)
                    child.terminate();child.wait(timeout=10)
                    self.assertEqual(peer.recv(1),b'')
                    peer.close();peer=None
            finally:
                if peer is not None:peer.close()
                for child in children:
                    if child.poll() is None:child.terminate()
                    child.communicate(timeout=15)

    def test_real_isolated_launcher_proxy_and_untrusted_forwarding(self):
        import httpx
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with socket.socket() as reservation:
                reservation.bind(("127.0.0.1", 0))
                port = reservation.getsockname()[1]
            script = Path(__file__).resolve().parents[1] / "web_launcher.py"
            env = {**os.environ, "PYTHONPATH": str(root / "unrelated"), "TMPDIR": str(root)}
            command = [sys.executable, "-I", str(script), "--origin", ORIGIN, "--port", str(port),
                       "--data-dir", str(root / "data"), "--secret-file", str(root / "private")]
            child = subprocess.Popen(command, cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                url = f"http://127.0.0.1:{port}/api/health"
                headers = {"Host": ORIGIN.removeprefix("https://"), "X-Forwarded-Proto": "https"}
                with httpx.Client(trust_env=False, timeout=1) as client:
                    for _ in range(80):
                        try:
                            response = client.get(url, headers=headers)
                            if response.status_code == 200:
                                break
                        except httpx.HTTPError:
                            pass
                        time.sleep(.05)
                    else:
                        self.fail("isolated launcher did not become ready")
                    self.assertEqual(response.json()["deployment_mode"], "web")
                    self.assertEqual(client.get(url, headers={"Host": headers["Host"]}).status_code, 403)
                    self.assertEqual(client.get(url, headers={**headers, "Host": "evil.example"}).status_code, 403)
                    self.assertEqual(client.get(url.replace("/api/health", "/api/projects"), headers=headers).status_code, 401)
                with httpx.Client(transport=httpx.HTTPTransport(local_address="127.0.0.2"), trust_env=False) as untrusted:
                    self.assertEqual(untrusted.get(url, headers=headers).status_code, 403)
                self.assertTrue((root / "data/tmp").is_dir())
                self.assertEqual(stat.S_IMODE((root / "private").stat().st_mode), 0o600)
                conflict = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=15)
                self.assertEqual(conflict.returncode, 1)
                self.assertNotIn(str(root).encode(), conflict.stderr)
            finally:
                child.terminate()
                try:
                    child.communicate(timeout=15)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.communicate(timeout=5)
            with socket.socket() as check:
                check.settimeout(1)
                self.assertNotEqual(check.connect_ex(("127.0.0.1", port)), 0)


if __name__ == "__main__":
    unittest.main()

"""Explicit proxy frontend origins; example hosts and media are synthetic."""
import contextlib
import dataclasses
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from clipworkbench.server import create_app
from clipworkbench.web import COOKIE_NAME, WebApp, WebLimits, create_web_app
import web_launcher

PUBLIC = "https://video.mnav.shop"
FRONTEND = "https://clip-workbench.sites.example"
OTHER = "https://untrusted.sites.example"
ENV_NAME = "CLIP_WORKBENCH_FRONTEND_ORIGINS_JSON"
PRESET = {"name": "origin regression", "background": "#172131", "title_color": "#FFFFFF",
          "caption_color": "#FFFFFF", "accent": "#123456", "caption_y": 0.8,
          "font_size": 42, "fit": "contain"}


def invalid_origin_collections():
    return [None, FRONTEND, b"https://bytes.example", {}, {FRONTEND}, iter([FRONTEND]), 1, False,
            [None], [1], [False], [[]], [{}], [FRONTEND, FRONTEND],
            [f"https://site-{n}.example" for n in range(9)],
            *[[value] for value in (
                "", "*", "null", "http://site.example", "https://*.example",
                "https://user:secret-marker@site.example", FRONTEND + "/",
                FRONTEND + "/path", FRONTEND + "?query", FRONTEND + "#fragment",
                FRONTEND + ":443", FRONTEND + "\\path", FRONTEND.upper(),
                " " + FRONTEND, FRONTEND + " ", FRONTEND + "\n", "https://[bad]",
                "https://" + "a" * 254, "https://-bad.example", "https://bad..example")]]


class FrontendOriginTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.key = self.root / "signing"

    def build(self, **kwargs):
        limits = kwargs.pop("limits", WebLimits(reserve_free_bytes=0))
        app = create_web_app(self.root / "data", public_origin=PUBLIC,
                             secret_file=self.key, limits=limits, **kwargs)
        self.addCleanup(app.close)
        return app

    def client(self, app):
        client = TestClient(app, base_url=PUBLIC)
        self.addCleanup(client.close)
        return client

    def test_configured_origin_reaches_inner_session_and_authenticated_mutation(self):
        app = self.build(frontend_origins=[FRONTEND])
        client = self.client(app)
        response = client.get("/api/session", headers={"Origin": FRONTEND, "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(response.status_code, 200, response.text)
        headers = {"Origin": FRONTEND, "X-Clip-Token": response.json()["token"], "Sec-Fetch-Site": "same-origin"}
        cookie_header = next(value for value in response.headers.get_list("set-cookie") if value.startswith(COOKIE_NAME + "="))
        for attribute in ("Secure", "HttpOnly", "SameSite=strict", "Path=/"):
            self.assertIn(attribute, cookie_header)
        self.assertNotIn("Domain=", cookie_header)
        created = client.post("/api/presets", json=PRESET, headers=headers)
        self.assertEqual(created.status_code, 200, created.text)
        self.assertIn(created.json()["id"], [item["id"] for item in client.get("/api/presets", headers=headers).json()["items"]])
        self.assertEqual(app.workspace_count, 1)
        for response in (response, created):
            self.assertNotIn("access-control-allow-origin", response.headers)
            self.assertNotIn("access-control-allow-credentials", response.headers)
        # Observe the actual child ASGI scope: the proxy origin is not rewritten.
        sid = client.cookies[COOKIE_NAME].split(".")[0]
        child = app.apps[sid].app
        original = child.middleware_stack
        observed = []
        async def observe(scope, receive, send):
            observed.append(dict(scope["headers"])[b"origin"])
            await original(scope, receive, send)
        child.middleware_stack = observe
        self.assertEqual(client.get("/api/session", headers=headers).status_code, 200)
        self.assertEqual(observed, [FRONTEND.encode()])

    def test_token_and_origin_remain_required_for_mutations(self):
        app = self.build(frontend_origins=[FRONTEND])
        first, second = self.client(app), self.client(app)
        token = first.get("/api/session", headers={"Origin": FRONTEND}).json()["token"]
        second.get("/api/session", headers={"Origin": FRONTEND})
        for headers, expected in (({"Origin": FRONTEND}, 401),
                                  ({"Origin": FRONTEND, "X-Clip-Token": "0" * 64}, 401),
                                  ({"Origin": FRONTEND, "X-Clip-Token": "malformed"}, 401),
                                  ({"X-Clip-Token": token}, 403),
                                  ({"Origin": OTHER, "X-Clip-Token": token}, 403)):
            with self.subTest(expected=expected, fields=tuple(headers)):
                self.assertEqual(first.post("/api/presets", json=PRESET, headers=headers).status_code, expected)
        headers = {"Origin": FRONTEND, "X-Clip-Token": token}
        self.assertEqual(second.post("/api/presets", json=PRESET, headers=headers).status_code, 401)
        self.assertEqual(len(first.get("/api/presets", headers={"Origin": FRONTEND}).json()["items"]), 3)
        self.assertEqual(first.post("/api/presets", json=PRESET, headers=headers).status_code, 200)
        self.assertEqual(len(second.get("/api/presets", headers={"Origin": FRONTEND}).json()["items"]), 3)

    def test_untrusted_or_decorated_origin_rejected_before_workspace_creation(self):
        app = self.build(frontend_origins=[FRONTEND])
        client = self.client(app)
        for origin in (OTHER, "null", "", FRONTEND + "/", FRONTEND + ":443",
                       FRONTEND + "?q", FRONTEND + "#f", FRONTEND + ".evil",
                       FRONTEND + "@evil.example", FRONTEND.upper(), " " + FRONTEND,
                       "http://clip-workbench.sites.example", FRONTEND + ", " + PUBLIC):
            with self.subTest(origin=origin):
                self.assertEqual(client.get("/api/session", headers={"Origin": origin}).status_code, 403)
                self.assertEqual(client.post("/api/presets", json=PRESET, headers={"Origin": origin}).status_code, 403)
        for headers in ([('Origin', FRONTEND), ('Origin', PUBLIC)],
                        [('Origin', FRONTEND), ('Host', app.host), ('Host', app.host)],
                        [('Origin', FRONTEND), ('Sec-Fetch-Site', 'same-origin'), ('Sec-Fetch-Site', 'none')]):
            self.assertEqual(client.get("/api/session", headers=headers).status_code, 403)
        self.assertEqual(app.workspace_count, 0)
        self.assertEqual(list(app.workspaces.iterdir()), [])
        self.assertEqual(len(app.apps), 0)
        self.assertFalse(client.cookies)

    def test_trusted_origin_cannot_bypass_host_https_or_fetch_metadata(self):
        app = self.build(frontend_origins=[FRONTEND])
        client = self.client(app)
        for extra in ({"Host": FRONTEND.removeprefix("https://")}, {"Host": app.host + ":443"},
                      {"Host": "evil.example"}, {"Sec-Fetch-Site": "cross-site"},
                      {"Sec-Fetch-Site": "same-site"}, {"Sec-Fetch-Site": "unknown"}):
            with self.subTest(extra=extra):
                self.assertEqual(client.get("/api/session", headers={"Origin": FRONTEND, **extra}).status_code, 403)
        self.assertEqual(client.get(PUBLIC.replace("https:", "http:") + "/api/session",
                                    headers={"Origin": FRONTEND, "X-Forwarded-Proto": "https"}).status_code, 403)
        self.assertEqual(app.workspace_count, 0)
        self.assertFalse(client.cookies)
        token = client.get("/api/session", headers={"Origin": FRONTEND}).json()["token"]
        for fetch_site in ("cross-site", "same-site"):
            self.assertEqual(client.post("/api/presets", json=PRESET, headers={"Origin": FRONTEND,
                             "X-Clip-Token": token, "Sec-Fetch-Site": fetch_site}).status_code, 403)
        response = client.options("/api/presets", headers={"Origin": FRONTEND,
                                  "Access-Control-Request-Method": "POST"})
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("access-control-allow-origin", response.headers)

    def test_default_still_denies_extra_origin_without_creating_workspace(self):
        app = self.build()
        client = self.client(app)
        self.assertEqual(client.get("/api/session", headers={"Origin": FRONTEND}).status_code, 403)
        self.assertEqual(app.workspace_count, 0)
        self.assertEqual(client.get("/api/session").status_code, 200)
        self.assertEqual(client.get("/api/session", headers={"Origin": PUBLIC}).status_code, 200)

    def test_existing_cookie_and_token_survive_allowlist_enable_and_disable(self):
        original = self.build()
        old_client = self.client(original)
        token = old_client.get("/api/session").json()["token"]
        original_headers = {"Origin": PUBLIC, "X-Clip-Token": token}
        self.assertEqual(old_client.post("/api/presets", json=PRESET, headers=original_headers).status_code, 200)
        cookie = old_client.cookies[COOKIE_NAME]
        key_before = self.key.read_bytes()
        original.close()
        for configuration in ([FRONTEND], []):
            app = self.build(frontend_origins=configuration)
            client = self.client(app)
            client.cookies.set(COOKIE_NAME, cookie)
            origin = FRONTEND if configuration else PUBLIC
            response = client.get("/api/session", headers={"Origin": origin})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["token"], token)
            self.assertEqual(client.cookies[COOKIE_NAME], cookie)
            self.assertTrue(self.key.read_bytes() == key_before)
            self.assertEqual(len(client.get("/api/presets", headers={"Origin": origin}).json()["items"]), 4)
            self.assertEqual(app.workspace_count, 1)
            self.assertEqual(app.public_origin, PUBLIC)
            if not configuration:
                self.assertEqual(client.get("/api/session", headers={"Origin": FRONTEND}).status_code, 403)
            app.close()

    def test_invalid_collection_fails_before_key_lock_or_storage(self):
        for factory in (WebApp, create_web_app):
            for index, origins in enumerate(invalid_origin_collections()):
                with self.subTest(factory=factory.__name__, case=index):
                    with self.assertRaises(ValueError):
                        factory(self.root / "data", public_origin=PUBLIC, secret_file=self.key,
                                frontend_origins=origins)
                    self.assertEqual(list(self.root.iterdir()), [])

    def test_bounded_list_is_snapshotted_and_canonical_origin_is_retained(self):
        origins = [f"https://site-{n}.example" for n in range(8)]
        app = self.build(frontend_origins=origins)
        origins[0] = OTHER
        client = self.client(app)
        for origin in (PUBLIC, *[f"https://site-{n}.example" for n in range(8)]):
            self.assertEqual(client.get("/api/session", headers={"Origin": origin}).status_code, 200)
        self.assertEqual(client.get("/api/session", headers={"Origin": OTHER}).status_code, 403)
        self.assertEqual(app.workspace_count, 1)

    def test_trusted_origin_does_not_bypass_existing_resource_limits(self):
        app = self.build(frontend_origins=(FRONTEND,))
        client = self.client(app)
        token = client.get("/api/session", headers={"Origin": FRONTEND}).json()["token"]
        app.limits = dataclasses.replace(app.limits, session_bytes=1)
        self.assertEqual(client.post("/api/presets", json=PRESET,
                                    headers={"Origin": FRONTEND, "X-Clip-Token": token}).status_code, 507)
        app.limits = dataclasses.replace(app.limits, requests_per_minute=1)
        self.assertEqual(client.get("/api/session", headers={"Origin": PUBLIC}).status_code, 429)

    def test_child_web_boundary_accepts_only_validated_extra_origins(self):
        app = create_app(self.root / "child", public_origin=PUBLIC, deployment_mode="web",
                         session_token="test-token", frontend_origins=(FRONTEND,))
        with TestClient(app, base_url=PUBLIC) as client:
            self.assertEqual(client.get("/api/session", headers={"Origin": FRONTEND}).status_code, 200)
            self.assertEqual(client.post("/api/presets", json=PRESET,
                                        headers={"Origin": FRONTEND, "X-Clip-Token": "test-token"}).status_code, 200)
            self.assertEqual(client.post("/api/presets", json=PRESET, headers={"Origin": FRONTEND}).status_code, 401)
            for extra in ({"Origin": OTHER}, {"Origin": FRONTEND + "/"}, {"Sec-Fetch-Site": "cross-site"},
                          {"Host": FRONTEND.removeprefix("https://")}):
                self.assertEqual(client.get("/api/session", headers={"Origin": FRONTEND, **extra}).status_code, 403)
            self.assertEqual(client.get(PUBLIC.replace("https:", "http:") + "/api/session",
                                        headers={"Origin": FRONTEND}).status_code, 403)

    def test_child_hook_rejects_malformed_values_or_local_mode_before_storage(self):
        for index, origins in enumerate(invalid_origin_collections()):
            with self.subTest(case=index), self.assertRaises(ValueError):
                create_app(self.root / "child", public_origin=PUBLIC, deployment_mode="web",
                           session_token="test-token", frontend_origins=origins)
            self.assertEqual(list(self.root.iterdir()), [])
        with self.assertRaises(ValueError):
            create_app(self.root / "local", allowed_hosts={"testserver"}, frontend_origins=[FRONTEND])
        self.assertEqual(list(self.root.iterdir()), [])


class FrontendOriginLauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.old_tempdir = tempfile.tempdir
        self.addCleanup(setattr, tempfile, "tempdir", self.old_tempdir)
        self.old_umask = os.umask(0o077)
        self.addCleanup(os.umask, self.old_umask)

    def arguments(self):
        return ["--origin", PUBLIC, "--data-dir", str(self.root / "data"),
                "--secret-file", str(self.root / "private"), "--port", "0"]

    def launch_with_mock_listener(self, raw, serve=None):
        env = dict(os.environ)
        env.pop(ENV_NAME, None)
        if raw is not None:
            env[ENV_NAME] = raw
        output, errors = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(output), \
                contextlib.redirect_stderr(errors), patch.object(web_launcher, "socket") as socket_module, \
                patch("uvicorn.Server.run", autospec=True, side_effect=serve) as run:
            socket_module.socket.return_value.getsockname.return_value = ("127.0.0.1", 8768)
            try:
                code = web_launcher.main(self.arguments())
            except SystemExit as exc:
                code = exc.code
            return code, output.getvalue(), errors.getvalue(), socket_module.socket.call_count, run.call_count

    def test_configured_env_reaches_real_session_and_mutation(self):
        def serve(server, sockets):
            with TestClient(server.config.app, base_url=PUBLIC) as client:
                response = client.get("/api/session", headers={"Origin": FRONTEND})
                self.assertEqual(response.status_code, 200, response.text)
                mutation = client.post("/api/presets", json=PRESET,
                                       headers={"Origin": FRONTEND, "X-Clip-Token": response.json()["token"]})
                self.assertEqual(mutation.status_code, 200, mutation.text)
        code, _, _, socket_calls, run_calls = self.launch_with_mock_listener(json.dumps([FRONTEND]), serve)
        self.assertEqual((code, socket_calls, run_calls), (0, 1, 1))

    def test_invalid_env_fails_before_filesystem_socket_or_serving(self):
        # Values are intentionally synthetic; do not include raw env input in errors.
        invalid = ["not-json-secret-marker", "", "null", "{}", '"secret-marker"', "false", "1", "[NaN]",
                   "[Infinity]", "[", '["https://site.example",]', "[[]]", "[{}]",
                   json.dumps([FRONTEND, FRONTEND]), json.dumps([f"https://s{n}.example" for n in range(9)]),
                   json.dumps(["https://user:secret-marker@site.example"]), json.dumps([FRONTEND + "/"]),
                   " " * 8193 + "[]", "[" * 1500 + "0" + "]" * 1500]
        generic_error = None
        for index, raw in enumerate(invalid):
            with self.subTest(case=index):
                code, output, errors, socket_calls, run_calls = self.launch_with_mock_listener(raw)
                self.assertEqual(list(self.root.iterdir()), [], "invalid configuration touched storage")
                self.assertEqual((code, socket_calls, run_calls), (2, 0, 0))
                self.assertNotIn("secret-marker", output + errors)
                self.assertEqual(output, "")
                self.assertIn(ENV_NAME, errors)
                if generic_error is None:
                    generic_error = errors
                self.assertEqual(errors, generic_error)

    def test_missing_or_empty_env_preserves_canonical_only_default(self):
        def serve(server, sockets):
            with TestClient(server.config.app, base_url=PUBLIC) as client:
                before = server.config.app.workspace_count
                self.assertEqual(client.get("/api/session", headers={"Origin": FRONTEND}).status_code, 403)
                self.assertEqual(server.config.app.workspace_count, before)
                self.assertEqual(client.get("/api/session", headers={"Origin": PUBLIC}).status_code, 200)
        for raw in (None, "[]"):
            with self.subTest(configured=raw is not None):
                code, _, _, _, _ = self.launch_with_mock_listener(raw, serve)
                self.assertEqual(code, 0)

    def test_invalid_env_real_isolated_entrypoint_has_no_storage_side_effects(self):
        script = Path(__file__).resolve().parents[1] / "web_launcher.py"
        env = {**os.environ, ENV_NAME: '["https://user:secret-marker@invalid.example"]',
               "PYTHONPATH": str(self.root / "unrelated")}
        result = subprocess.run([sys.executable, "-I", "-B", str(script), *self.arguments()],
                                cwd=self.root, env=env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertNotIn("secret-marker", result.stdout + result.stderr)
        self.assertNotIn(str(self.root), result.stdout + result.stderr)

    def test_valid_env_real_isolated_entrypoint_preserves_true_proxy_origin(self):
        import httpx
        script = Path(__file__).resolve().parents[1] / "web_launcher.py"
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        arguments = self.arguments()
        arguments[-1] = str(port)
        env = {**os.environ, ENV_NAME: json.dumps([FRONTEND]),
               "PYTHONPATH": str(self.root / "unrelated"), "TMPDIR": str(self.root)}
        child = subprocess.Popen([sys.executable, "-I", "-B", str(script), *arguments],
                                 cwd=self.root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            headers = {"Host": PUBLIC.removeprefix("https://"), "X-Forwarded-Proto": "https",
                       "Origin": FRONTEND, "Sec-Fetch-Site": "same-origin"}
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=2) as client:
                for _ in range(100):
                    try:
                        if client.get("/api/health", headers=headers).status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    if child.poll() is not None:
                        self.fail("configured launcher exited before readiness")
                    time.sleep(.05)
                else:
                    self.fail("configured launcher did not become ready")
                response = client.get("/api/session", headers=headers)
                self.assertEqual(response.status_code, 200)
                token = response.json()["token"]
                # Model the Worker's selected-cookie forwarding over loopback;
                # a secure cookie is not auto-sent on this internal HTTP hop.
                headers["Cookie"] = COOKIE_NAME + "=" + client.cookies[COOKIE_NAME]
                self.assertEqual(client.post("/api/presets", json=PRESET, headers=headers).status_code, 401)
                headers["X-Clip-Token"] = token
                self.assertEqual(client.post("/api/presets", json=PRESET, headers=headers).status_code, 200)
                self.assertEqual(len(client.get("/api/presets", headers=headers).json()["items"]), 4)
                for override in ({"Origin": OTHER}, {"Sec-Fetch-Site": "cross-site"},
                                 {"Host": FRONTEND.removeprefix("https://")}, {"X-Forwarded-Proto": "http"}):
                    self.assertEqual(client.get("/api/session", headers={**headers, **override}).status_code, 403)
        finally:
            child.terminate()
            try:
                child.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                child.kill()
                child.communicate(timeout=5)


if __name__ == "__main__":
    unittest.main()

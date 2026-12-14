"""Real local ASGI route/session checks; no network/provider calls."""
import dataclasses
from pathlib import Path
import tempfile
import unittest
from fastapi.testclient import TestClient
from clipworkbench.server import create_app
from clipworkbench.web import create_web_app, WebLimits, COOKIE_NAME

ORIGIN = "https://guide-fixture.example"


class GuideRouteTests(unittest.TestCase):
    def test_direct_local_guide_get_serves_spa_not_missing_asset(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(Path(tmp), allowed_hosts={"testserver"})
            with TestClient(app) as client:
                # Local app requires its established session before SPA routing.
                client.get("/api/session")
                response = client.get("/guides")
                self.assertEqual(response.status_code, 200)
                self.assertIn('id="root"', response.text)
                self.assertIn("text/html", response.headers["content-type"])
                self.assertEqual(client.get("/guides/unknown").status_code, 404)

    def test_persisted_capacity_expansion_is_bounded_and_preserves_existing(self):
        self.assertEqual(WebLimits().max_workspaces, 500)
        # Storage/rate/concurrency budgets remain independent of this count.
        self.assertEqual(WebLimits().global_bytes, 10 * 1024 * 1024 * 1024)
        self.assertEqual(WebLimits().session_bytes, 1024 * 1024 * 1024)
        self.assertEqual(WebLimits().max_pending_jobs, 3)
        self.assertEqual(WebLimits().new_sessions_per_minute, 10)
        for count, status in ((200, 200), (500, 503)):
            with self.subTest(persisted=count), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'data').mkdir(mode=0o700)
                workspaces = root / 'data' / 'workspaces'
                workspaces.mkdir(mode=0o700)
                sentinels = []
                for index in range(count):
                    folder = workspaces / f'{index:032x}'
                    folder.mkdir(mode=0o700)
                    sentinel = folder / 'preserved-fixture.txt'
                    sentinel.write_text('untouched-existing-workspace')
                    sentinels.append(sentinel)
                app = create_web_app(root / 'data', public_origin=ORIGIN,
                                     secret_file=root / 'signing',
                                     limits=dataclasses.replace(WebLimits(), reserve_free_bytes=0))
                try:
                    with TestClient(app, base_url=ORIGIN) as client:
                        response = client.get('/guides')
                        self.assertEqual(response.status_code, status)
                        self.assertEqual(app.workspace_count, count + (status == 200))
                        self.assertEqual(COOKIE_NAME in client.cookies, status == 200)
                        if status == 200:
                            self.assertEqual(client.get('/guides').status_code, 200)
                            self.assertEqual(app.workspace_count, count + 1)
                        for sentinel in sentinels:
                            self.assertEqual(sentinel.read_text(), 'untouched-existing-workspace')
                finally:
                    app.close()

    def test_fresh_anonymous_guide_get_mints_only_its_private_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = create_web_app(root / "data", public_origin=ORIGIN,
                                 secret_file=root / "signing",
                                 limits=dataclasses.replace(WebLimits(), reserve_free_bytes=0))
            try:
                with TestClient(app, base_url=ORIGIN) as client:
                    self.assertEqual(client.post("/guides").status_code, 401)
                    self.assertEqual(client.get("/guides/unknown").status_code, 401)
                    self.assertEqual(app.workspace_count, 0)
                    self.assertFalse(client.cookies)
                    response = client.get("/guides")
                    self.assertEqual(response.status_code, 200)
                    self.assertIn('id="root"', response.text)
                    self.assertIn("Secure", response.headers["set-cookie"])
                    self.assertIn("HttpOnly", response.headers["set-cookie"])
                    self.assertIn(COOKIE_NAME, client.cookies)
                    self.assertEqual(app.workspace_count, 1)
                    identity = client.cookies[COOKIE_NAME]
                    self.assertEqual(client.get("/guides").status_code, 200)
                    self.assertEqual(client.cookies[COOKIE_NAME], identity)
                    self.assertEqual(app.workspace_count, 1)
                    self.assertEqual(client.get("/api/bootstrap").status_code, 200)
            finally:
                app.close()


if __name__ == "__main__":
    unittest.main()

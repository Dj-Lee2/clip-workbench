import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from clipworkbench.server import create_app


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = create_app(self.root, allowed_hosts={"testserver"})
        self.client = TestClient(self.app)

    def tearDown(self):
        self.client.close()
        self.app.state.executor.shutdown(wait=True, cancel_futures=True)
        self.tmp.cleanup()

    def auth(self):
        r = self.client.get("/api/session")
        self.assertEqual(r.status_code, 200)
        return {"X-Clip-Token": r.json()["token"]}

    def test_auth_and_origin(self):
        self.assertEqual(self.client.get("/api/library").status_code, 401)
        self.assertEqual(self.client.get("/api/session", headers={"Origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(self.client.get("/api/session", headers={"Host": "evil.example"}).status_code, 403)
        self.assertEqual(self.client.get("/api/session", headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)
        h = self.auth()
        self.assertEqual(self.client.get("/api/library", headers=h).status_code, 200)
        self.assertEqual(self.client.get("/api/library", headers={**h, "Origin": "null"}).status_code, 403)

    def test_json_body_limit_and_unknown_api(self):
        h = self.auth()
        r = self.client.post("/api/library/import", content=b"x" * 140000, headers={**h, "Content-Type": "application/json"})
        self.assertEqual(r.status_code, 413)
        self.assertEqual(self.client.get("/api/not-real", headers=h).status_code, 404)

    def test_library_only_accepts_observed_search_not_user_metadata(self):
        h = self.auth()
        fabricated = {"id": "2q3VqV3fINM", "view_count": 9999999999}
        r = self.client.post("/api/library", json={"video": fabricated}, headers=h)
        self.assertEqual(r.status_code, 400)
        video = {"id": "2q3VqV3fINM", "url": "https://www.youtube.com/watch?v=2q3VqV3fINM", "title": "실제 검색 경로 테스트용 합성 응답", "view_count": 31, "collected_at": "2026-11-07T01:00:00Z", "platform": "youtube"}
        self.app.state.search_cache[video["id"]] = video
        r = self.client.post("/api/library", json={"video": fabricated}, headers=h)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["view_count"], 31)
        self.assertEqual(len(self.client.get("/api/library", headers=h).json()["items"]), 1)
        self.assertEqual(self.client.delete("/api/library/2q3VqV3fINM", headers=h).status_code, 200)
        self.assertEqual(self.client.get("/api/library", headers=h).json()["items"], [])

    def test_settings_and_preset_validation(self):
        h = self.auth()
        self.assertEqual(self.client.post("/api/settings/capcut", json={"directory": "/"}, headers=h).status_code, 400)
        r = self.client.post("/api/presets", json={"name": "내 스타일", "background": "red;evil", "title_color": "#FFFFFF", "caption_color": "#FFFFFF", "accent": "#123456", "caption_y": 0.8, "font_size": 42, "fit": "contain"}, headers=h)
        self.assertEqual(r.status_code, 422)
        r = self.client.post("/api/presets", json={"name": "내 스타일", "description": "직접 만든 설정", "background": "#172131", "title_color": "#FFFFFF", "caption_color": "#FFFFFF", "accent": "#123456", "caption_y": 0.8, "font_size": 42, "fit": "contain"}, headers=h)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["name"], "내 스타일")

    def test_voice_inventory_failure_is_not_reported_as_no_voices(self):
        headers = self.auth()
        with patch('clipworkbench.speech.list_voices', side_effect=RuntimeError('/private/path')):
            response = self.client.get('/api/bootstrap', headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['voices'], [])
        self.assertIn('확인하지 못했습니다', response.json()['voice_notice'])
        self.assertNotIn('/private/path', response.text)

    def test_media_paths_and_invalid_input(self):
        h = self.auth()
        self.assertEqual(self.client.get("/api/media/unknown", headers=h).status_code, 404)
        self.assertEqual(self.client.get("/api/jobs/" + "a" * 32 + "/files/secret.txt", headers=h).status_code, 404)
        self.assertEqual(self.client.post("/api/media", files={"file": ("../bad.txt", b"not video", "text/plain")}, headers=h).status_code, 400)
        self.assertEqual(self.client.post("/api/jobs", json={"asset_id": "a" * 32, "preset_id": "clean", "start": -1}, headers=h).status_code, 422)
        self.assertEqual(self.client.post("/api/jobs", json={"asset_id": "a" * 32, "preset_id": "clean"}, headers=h).status_code, 404)


if __name__ == "__main__":
    unittest.main()

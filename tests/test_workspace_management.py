"""Workspace housekeeping: list/delete uploads, delete jobs, storage usage.

Real isolated SQLite, files and HTTP through the web boundary; real FFmpeg for
the one rendered job. No provider calls.
"""
import dataclasses
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from clipworkbench.media import generate_demo_source
from clipworkbench.web import COOKIE_NAME, WebLimits, create_web_app

ORIGIN = 'https://video.example.test'


class WorkspaceManagementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.media = tempfile.TemporaryDirectory()
        cls.source = Path(cls.media.name) / 'demo.mp4'
        generate_demo_source(cls.source)
        cls.video = cls.source.read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls.media.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = create_web_app(self.root / 'data', public_origin=ORIGIN, secret_file=self.root / 'key',
                                  limits=dataclasses.replace(WebLimits(), reserve_free_bytes=0))
        self.clients = []
        self.a, self.ha = self.browser()
        self.b, self.hb = self.browser()

    def browser(self):
        client = TestClient(self.app, base_url=ORIGIN)
        self.clients.append(client)
        token = client.get('/api/session').json()['token']
        return client, {'Origin': ORIGIN, 'X-Clip-Token': token}

    def tearDown(self):
        for client in self.clients:
            client.close()
        self.app.close()
        self.tmp.cleanup()

    def workspace(self, client):
        return self.app.workspaces / client.cookies[COOKIE_NAME].split('.')[0]

    def upload(self, client, headers, name='내 영상.mp4'):
        response = client.post('/api/media', files={'file': (name, self.video, 'video/mp4')}, headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def render(self, client, headers, asset_id, **extra):
        response = client.post('/api/jobs', headers=headers,
                               json={'asset_id': asset_id, 'preset_id': 'clean', 'end': .4, 'title': '정리 검증', **extra})
        self.assertEqual(response.status_code, 200, response.text)
        job_id = response.json()['id']
        for _ in range(240):
            job = client.get('/api/jobs/' + job_id).json()
            if job['status'] not in {'queued', 'running'}:
                return job
            time.sleep(.25)
        self.fail('render did not finish')

    def test_upload_list_is_private_and_hides_server_paths(self):
        self.assertEqual(self.a.get('/api/media').json(), {'items': []})
        first = self.upload(self.a, self.ha, '첫 영상.mp4')
        second = self.upload(self.a, self.ha, '둘째 영상.mp4')
        items = self.a.get('/api/media').json()['items']
        self.assertEqual([item['id'] for item in items], [second['id'], first['id']])
        self.assertEqual(items[0], {**second, 'in_use': False})
        self.assertTrue(all('path' not in item for item in items))
        self.assertEqual(self.b.get('/api/media').json(), {'items': []})

    def test_delete_upload_requires_owner_origin_and_token(self):
        asset = self.upload(self.a, self.ha)
        path = '/api/media/' + asset['id']
        self.assertEqual(self.b.delete(path, headers=self.hb).status_code, 404)
        self.assertEqual(self.a.delete(path, headers={'Origin': ORIGIN}).status_code, 401)
        self.assertEqual(self.a.delete(path, headers={**self.ha, 'Origin': 'https://evil.example'}).status_code, 403)
        self.assertEqual(self.a.delete('/api/media/not-an-id', headers=self.ha).status_code, 404)
        self.assertEqual(len(self.a.get('/api/media').json()['items']), 1)
        stored = list((self.workspace(self.a) / 'assets').iterdir())
        self.assertEqual(len(stored), 1)
        self.assertEqual(self.a.delete(path, headers=self.ha).json(), {'ok': True})
        self.assertEqual(self.a.get('/api/media').json(), {'items': []})
        self.assertEqual(list((self.workspace(self.a) / 'assets').iterdir()), [])
        self.assertEqual(self.a.get(asset['url']).status_code, 404)
        self.assertEqual(self.a.delete(path, headers=self.ha).status_code, 404)

    def test_upload_used_by_pending_job_is_protected(self):
        asset = self.upload(self.a, self.ha)
        store = self.app.apps[self.workspace(self.a).name].app.state.store
        store.save_job({'id': 'a' * 32, 'status': 'running', 'progress': 10, 'message': '', 'error': None,
                        'result': None, 'downloads': None, 'created_at': '2026-11-16T00:00:00+00:00',
                        'title': '진행 중', 'asset_id': asset['id'], 'options': {}, 'preset': {}})
        self.assertTrue(self.a.get('/api/media').json()['items'][0]['in_use'])
        response = self.a.delete('/api/media/' + asset['id'], headers=self.ha)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.a.get(asset['url']).status_code, 200)
        blocked = self.a.delete('/api/jobs/' + 'a' * 32, headers=self.ha)
        self.assertEqual(blocked.status_code, 409, blocked.text)
        self.assertIsNotNone(store.job('a' * 32))

    def test_delete_finished_job_removes_only_its_outputs(self):
        asset = self.upload(self.a, self.ha)
        keep = self.render(self.a, self.ha, asset['id'])
        gone = self.render(self.a, self.ha, asset['id'])
        self.assertEqual((keep['status'], gone['status']), ('completed', 'completed'))
        self.assertEqual(gone['downloads']['poster'], f"/api/jobs/{gone['id']}/files/poster.jpg")
        poster = self.a.get(gone['downloads']['poster'])
        self.assertEqual((poster.status_code, poster.headers['content-type']), (200, 'image/jpeg'))
        self.assertEqual(self.b.get(gone['downloads']['poster']).status_code, 404)
        jobs = self.workspace(self.a) / 'jobs'
        self.assertTrue((jobs / gone['id'] / 'video.mp4').is_file())
        path = '/api/jobs/' + gone['id']
        self.assertEqual(self.b.delete(path, headers=self.hb).status_code, 404)
        self.assertEqual(self.a.delete(path, headers={'Origin': ORIGIN}).status_code, 401)
        self.assertTrue((jobs / gone['id'] / 'video.mp4').is_file())
        before = self.a.get('/api/storage').json()
        self.assertEqual(self.a.delete(path, headers=self.ha).json(), {'ok': True})
        self.assertFalse((jobs / gone['id']).exists())
        self.assertFalse((jobs / (gone['id'] + '.progress.json')).exists())
        self.assertEqual(self.a.get(path).status_code, 404)
        self.assertEqual(self.a.get(gone['downloads']['video']).status_code, 404)
        self.assertEqual([job['id'] for job in self.a.get('/api/projects').json()['items']], [keep['id']])
        self.assertEqual(self.a.get(keep['downloads']['video']).status_code, 200)
        self.assertEqual(self.a.get(asset['url']).status_code, 200)
        after = self.a.get('/api/storage').json()
        self.assertLess(after['used_bytes'], before['used_bytes'])
        self.assertEqual((before['jobs'], after['jobs'], after['assets']), (2, 1, 1))
        # Deleting the source afterwards leaves the finished job downloadable.
        self.assertEqual(self.a.delete('/api/media/' + asset['id'], headers=self.ha).status_code, 200)
        self.assertEqual(self.a.get(keep['downloads']['capcut']).status_code, 200)
        self.assertEqual(self.a.delete(path, headers=self.ha).status_code, 404)

    def test_storage_reports_real_bytes_and_configured_limits(self):
        empty = self.a.get('/api/storage').json()
        self.assertEqual((empty['assets'], empty['jobs'], empty['library']), (0, 0, 0))
        self.assertEqual((empty['limit_bytes'], empty['max_assets'], empty['max_jobs']), (1024 ** 3, 100, 100))
        self.upload(self.a, self.ha)
        used = self.a.get('/api/storage').json()
        self.assertGreaterEqual(used['used_bytes'] - empty['used_bytes'], len(self.video))
        self.assertEqual(used['assets'], 1)
        self.assertEqual(self.b.get('/api/storage').json()['assets'], 0)

    def test_local_mode_has_the_same_routes_without_a_quota(self):
        from clipworkbench.server import create_app
        app = create_app(self.root / 'local', allowed_port=8765)
        with TestClient(app, base_url='http://127.0.0.1:8765') as client:
            headers = {'X-Clip-Token': client.get('/api/session').json()['token'], 'Origin': 'http://127.0.0.1:8765'}
            storage = client.get('/api/storage', headers=headers).json()
            self.assertIsNone(storage['limit_bytes'])
            self.assertEqual(client.get('/api/media', headers=headers).json(), {'items': []})
            self.assertEqual(client.delete('/api/jobs/' + 'b' * 32, headers=headers).status_code, 404)


if __name__ == '__main__':
    unittest.main()

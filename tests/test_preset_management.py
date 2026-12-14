"""Manual preset lifecycle: real isolated SQLite and HTTP, no provider calls."""
import concurrent.futures
import copy
import dataclasses
import tempfile
import unittest
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from clipworkbench.storage import DEFAULT_PRESETS, Store
from clipworkbench.web import WebLimits, create_web_app

ORIGIN = 'https://video.example.test'


def payload(name='내 프리셋'):
    value = copy.deepcopy(DEFAULT_PRESETS[0])
    value.pop('id')
    value['name'] = name
    return value


class PresetManagementTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = create_web_app(self.root / 'data', public_origin=ORIGIN,
                                  secret_file=self.root / 'key',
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

    def create(self):
        response = self.a.post('/api/presets', json=payload(), headers=self.ha)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_create_update_reload_delete(self):
        saved = self.create()
        path = '/api/presets/' + saved['id']
        update = {**payload('수정한 프리셋'), 'font_size': 58, 'caption_y': .73, 'fit': 'cover'}
        response = self.a.put(path, json=update, headers=self.ha)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {**update, 'id': saved['id'],
                                          'caption_style': 'box', 'title_style': 'banner'})
        self.assertIn(response.json(), self.a.get('/api/bootstrap').json()['presets'])
        self.assertEqual(self.a.delete(path, headers=self.ha).json(), {'ok': True})
        self.assertNotIn(saved['id'], [p['id'] for p in self.a.get('/api/presets').json()['items']])
        self.assertEqual(self.a.delete(path, headers=self.ha).status_code, 404)
        self.assertEqual(self.a.put(path, json=update, headers=self.ha).status_code, 404)

    def test_another_workspace_cannot_update_or_delete(self):
        saved = self.create()
        path = '/api/presets/' + saved['id']
        self.assertEqual(self.b.put(path, json=payload('침범'), headers=self.hb).status_code, 404)
        self.assertEqual(self.b.delete(path, headers=self.hb).status_code, 404)
        self.assertIn(saved, self.a.get('/api/presets').json()['items'])

    def test_csrf_origin_and_wrong_token_remain_enforced(self):
        saved = self.create()
        path = '/api/presets/' + saved['id']
        for method in ('put', 'delete'):
            extra = {'json': payload()} if method == 'put' else {}
            for headers, expected in (({}, 403), ({'Origin': ORIGIN}, 401),
                                      ({**self.ha, 'Origin': 'https://evil.test'}, 403),
                                      (self.hb, 401)):
                with self.subTest(method=method, headers_kind=expected):
                    self.assertEqual(getattr(self.a, method)(path, headers=headers, **extra).status_code, expected)
        self.assertIn(saved, self.a.get('/api/presets').json()['items'])

    def test_defaults_are_immutable_and_bad_ids_are_not_upserts(self):
        for id_ in ('clean', 'focus', 'note', 'bad', 'A' * 32, 'a' * 32):
            expected = 400 if id_ in {'clean', 'focus', 'note'} else 404
            path = '/api/presets/' + id_
            self.assertEqual(self.a.put(path, json=payload(), headers=self.ha).status_code, expected)
            self.assertEqual(self.a.delete(path, headers=self.ha).status_code, expected)
        self.assertEqual(self.a.get('/api/presets').json()['items'], DEFAULT_PRESETS)

    def test_blank_name_and_invalid_settings_leave_state_unchanged(self):
        saved = self.create()
        for delta in ({'name': '   '}, {'caption_y': .99}, {'font_size': 65},
                      {'background': '#fff'}, {'fit': 'stretch'}, {'extra': 'unexpected'},
                      {'id': 'b' * 32}):
            with self.subTest(delta=delta):
                response = self.a.put('/api/presets/' + saved['id'], json={**payload(), **delta}, headers=self.ha)
                self.assertEqual(response.status_code, 422)
        self.assertEqual(self.a.post('/api/presets', json=payload('   '), headers=self.ha).status_code, 422)
        self.assertIn(saved, self.a.get('/api/presets').json()['items'])

    def test_nonfinite_validation_is_json_422_without_writes(self):
        import json
        saved = self.create()
        before = self.a.get('/api/presets').json()
        for method, path in (('post', '/api/presets'), ('put', '/api/presets/' + saved['id'])):
            for value in ('1e309', '-1e309', 'NaN', 'Infinity', '-Infinity'):
                raw = json.dumps({**payload(), 'caption_y': 'NUMERIC_VALUE'}).replace('"NUMERIC_VALUE"', value)
                with self.subTest(method=method, value=value):
                    response = getattr(self.a, method)(path, content=raw,
                        headers={**self.ha, 'Content-Type': 'application/json'})
                    self.assertEqual(response.status_code, 422)
                    self.assertIsInstance(response.json()['detail'], str)
                    self.assertNotIn(value, response.text)
                    self.assertEqual(self.a.get('/api/presets').json(), before)

    def test_names_are_trimmed(self):
        response = self.a.post('/api/presets', json=payload('  내 설정  '), headers=self.ha)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['name'], '내 설정')

    def test_page_is_an_initial_workspace_route(self):
        anonymous = TestClient(self.app, base_url=ORIGIN)
        self.clients.append(anonymous)
        self.assertEqual(anonymous.get('/presets').status_code, 200)
        self.assertTrue(anonymous.cookies)


class PresetStoreTests(unittest.TestCase):
    def test_update_delete_preserve_job_snapshots_and_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            preset = {**payload(), 'id': uuid.uuid4().hex}
            store.save_preset(preset)
            job = {'id': uuid.uuid4().hex, 'preset': copy.deepcopy(preset), 'status': 'completed'}
            asset = {'id': uuid.uuid4().hex, 'name': 'owned.mp4'}
            store.save_job(job)
            store.save_asset(asset)
            self.assertTrue(store.update_preset({**preset, 'name': '수정'}))
            self.assertTrue(store.remove_preset(preset['id']))
            self.assertEqual(store.job(job['id']), job)
            self.assertEqual(store.asset(asset['id']), asset)
            self.assertFalse(store.update_preset(preset))
            self.assertIsNone(store.preset(preset['id']))

    def test_atomic_create_cap_and_update_at_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            for _ in range(96):
                store.save_preset({**payload(), 'id': uuid.uuid4().hex})
            def attempt(_):
                return store.create_preset({**payload(), 'id': uuid.uuid4().hex})
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(attempt, range(4)))
            self.assertEqual(sum(result is not None for result in results), 1)
            self.assertEqual(len(store.presets()), 100)
            custom = next(p for p in store.presets() if len(p['id']) == 32)
            self.assertTrue(store.update_preset({**custom, 'name': '한도에서도 수정'}))
            self.assertEqual(len(store.presets()), 100)

    def test_lifecycle_persists_on_store_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = Store(root)
            preset = {**payload(), 'id': uuid.uuid4().hex}
            self.assertEqual(store.create_preset(preset), preset)
            self.assertEqual(Store(root).preset(preset['id']), preset)
            self.assertTrue(store.update_preset({**preset, 'font_size': 48}))
            self.assertEqual(Store(root).preset(preset['id'])['font_size'], 48)
            self.assertTrue(store.remove_preset(preset['id']))
            self.assertIsNone(Store(root).preset(preset['id']))
            self.assertEqual(Store(root).presets(), DEFAULT_PRESETS)

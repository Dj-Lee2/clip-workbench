"""Isolated real SQLite/ASGI presentation compatibility; no provider calls."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError
from clipworkbench.chat import Context, Message, Preset, encode, proposal_schema, validate_output
from clipworkbench.server import PresetRequest, create_app
from clipworkbench.storage import DEFAULT_PRESETS, Store


LEGACY = {k: v for k, v in DEFAULT_PRESETS[0].items() if k != 'id'}
CONTEXT = {'preset': LEGACY, 'title': '저장된 제목', 'script': '저장된 대본', 'project_name': '검증',
           'start': 0.0, 'end': None, 'mute_original': False, 'asset_id': None}


class PresentationApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.app = create_app(self.root, allowed_hosts={'testserver'})
        self.client = TestClient(self.app)
        self.headers = {'X-Clip-Token': self.client.get('/api/session').json()['token']}

    def tearDown(self):
        self.client.close()
        self.app.state.executor.shutdown(wait=True, cancel_futures=True)
        self.temp.cleanup()

    def test_all_modes_create_update_readback_reopen_without_seeding(self):
        store = self.app.state.store
        old = {**LEGACY, 'id': uuid.uuid4().hex}
        store.save_preset(old)
        job = {'id': uuid.uuid4().hex, 'preset': copy.deepcopy(old), 'status': 'completed'}
        store.save_job(job)
        for caption in ('box', 'outline', 'plain'):
            for title in ('banner', 'plain', 'hidden'):
                body = {**LEGACY, 'caption_style': caption, 'title_style': title}
                result = self.client.post('/api/presets', json=body, headers=self.headers)
                self.assertEqual(result.status_code, 200, result.text)
                saved = result.json()
                self.assertEqual(saved, {**body, 'id': saved['id']})
                self.assertIn(saved, self.client.get('/api/presets').json()['items'])
                self.assertEqual(Store(self.root).preset(saved['id']), saved)
                body['description'] = '수정 후에도 모드 유지'
                updated = self.client.put('/api/presets/' + saved['id'], json=body, headers=self.headers)
                self.assertEqual(updated.status_code, 200)
                self.assertEqual(Store(self.root).preset(saved['id']), updated.json())
        self.assertEqual(store.preset(old['id']), old)
        self.assertEqual(store.job(job['id']), job)
        for default in DEFAULT_PRESETS:
            self.assertEqual(store.preset(default['id']), default)

    def test_invalid_api_chat_modes_rejected_with_no_write(self):
        before = self.client.get('/api/presets').json()
        for key in ('caption_style', 'title_style'):
            for bad in (None, True, 0, 1.5, [], {}, 'bad', 'PLAIN', ' plain', 'plain '):
                with self.subTest(key=key, bad=bad):
                    body = {**LEGACY, key: bad}
                    result = self.client.post('/api/presets', json=body, headers=self.headers)
                    self.assertEqual(result.status_code, 422)
                    with self.assertRaises(ValidationError):
                        Preset.model_validate(body)
        self.assertEqual(self.client.get('/api/presets').json(), before)
        self.assertEqual(PresetRequest.model_validate(LEGACY).caption_style, 'box')
        self.assertEqual(Preset.model_validate(LEGACY).title_style, 'banner')

    def test_real_job_snapshot_retains_modes_and_hidden_draft_title(self):
        body = {**LEGACY, 'caption_style': 'outline', 'title_style': 'hidden'}
        preset = self.client.post('/api/presets', json=body, headers=self.headers).json()
        asset_id = uuid.uuid4().hex
        source = self.root / 'assets' / (asset_id + '.mp4')
        source.parent.mkdir(exist_ok=True)
        source.write_bytes(b'synthetic path-only API fixture; worker not run')
        self.app.state.store.save_asset({'id': asset_id, 'path': str(source), 'duration': 1.2})
        with patch.object(self.app.state.executor, 'submit') as submit:
            result = self.client.post('/api/jobs', json={'asset_id': asset_id, 'preset_id': preset['id'],
                'title': '제목은 보존', 'script': '자막도 보존', 'end': 1.2}, headers=self.headers)
        self.assertEqual(result.status_code, 200, result.text)
        job = result.json()
        self.assertEqual(job['preset'], preset)
        self.assertEqual(job['options']['title'], '제목은 보존')
        self.assertEqual(submit.call_args.args[-1], preset)
        self.assertEqual(self.client.get('/api/jobs/' + job['id']).json(), job)
        changed = self.client.put('/api/presets/' + preset['id'], headers=self.headers,
            json={**body, 'title_style': 'plain', 'caption_style': 'plain'})
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(Store(self.root).job(job['id']), job)

    def test_legacy_pending_message_replay_uses_exact_original_hash(self):
        result = self.client.post('/api/chat/conversations', headers=self.headers, json={'mode': 'preset'})
        self.assertEqual(result.status_code, 200)
        conversation = result.json()
        body = {'request_id': uuid.uuid4().hex, 'expected_revision': 0, 'message': '제안 요청',
                'consent': True, 'context': copy.deepcopy(CONTEXT), 'attachment_ids': []}
        # Reproduce the exact old model dump/order, before these fields existed.
        old_canonical = Message.model_validate(body).model_dump()
        for key in ('caption_style', 'title_style', 'font', 'highlight_color'):
            old_canonical['context']['preset'].pop(key)
        old_hash = hashlib.sha256(encode(old_canonical).encode()).hexdigest()
        turn = {'id': body['request_id'], 'state': 'pending', 'context': copy.deepcopy(CONTEXT),
                'user_text': body['message'], 'assistant_text': '', 'error': None,
                'proposal': None, 'attachments': [], 'created_at': conversation['created_at']}
        conversation['turns'] = [turn]
        conversation['revision'] = 1
        chat = self.app.state.chat_store
        with chat.connect() as cx:
            chat.save(cx, conversation)
            cx.execute('INSERT INTO requests VALUES(?,?,?,?)', (body['request_id'], conversation['id'], old_hash, 'message'))
        path = '/api/chat/conversations/' + conversation['id'] + '/messages'
        before = chat.db.read_bytes()
        with patch.object(self.app.state.chat_service, 'attempt', side_effect=AssertionError('No provider call')):
            for explicit in (False, True):
                replay = copy.deepcopy(body)
                if explicit:
                    replay['context']['preset'].update(caption_style='box', title_style='banner')
                response = self.client.post(path, json=replay, headers=self.headers)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json(), {'conversation': conversation, 'turn': turn})
            for key, value in (('caption_style', 'outline'), ('title_style', 'hidden'), ('font', 'bold')):
                altered = copy.deepcopy(body)
                altered['context']['preset'][key] = value
                self.assertEqual(self.client.post(path, json=altered, headers=self.headers).status_code, 409)
        self.assertEqual(chat.db.read_bytes(), before)

    def test_proposal_merges_preserve_modes_and_schema_does_not_offer_them(self):
        context = copy.deepcopy(CONTEXT)
        context['preset'].update(caption_style='plain', title_style='hidden')
        Context.model_validate(context)
        checked = []
        value = {'assistant_text': '색상을 제안합니다.', 'proposal': {
            'preset_patch': {'background': '#FFEEAA'}, 'draft_patch': {}, 'suggest_render': False}}
        result = {'status': 'completed', 'output': [{'type': 'message', 'role': 'assistant', 'status': 'completed',
                  'content': [{'type': 'output_text', 'text': json.dumps(value)}]}]}
        validate_output(result, context, lambda merged: checked.append(merged.model_dump()))
        self.assertEqual(checked[0]['preset']['caption_style'], 'plain')
        self.assertEqual(checked[0]['preset']['title_style'], 'hidden')
        self.assertEqual(checked[0]['title'], CONTEXT['title'])
        properties = proposal_schema()['properties']['proposal']['properties']['preset_patch']['properties']
        self.assertNotIn('caption_style', properties)
        self.assertNotIn('title_style', properties)

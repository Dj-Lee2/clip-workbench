"""Linux protocol tests, not proof of native Windows SAPI synthesis."""
from __future__ import annotations

import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

SOURCE = Path(__file__).resolve().parents[1] / 'clipworkbench' / 'speech.py'
SCRATCH = Path(tempfile.gettempdir()) / 'clip-speech-protocol-tests'
SCRATCH.mkdir(parents=True, exist_ok=True)
tempfile.tempdir = str(SCRATCH)

spec = importlib.util.spec_from_file_location('speech_under_test', SOURCE)
speech = importlib.util.module_from_spec(spec)
spec.loader.exec_module(speech)


class SpeechProtocolTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='case-', dir=SCRATCH)
        self.addCleanup(self.directory.cleanup)
        self.output = Path(self.directory.name) / '한글 폴더 공백'
        self.seen = []

    def fake_run(self, payload=None, audio='valid', returncode=0):
        def run(args, **kwargs):
            self.assertIsInstance(args, list)
            self.assertFalse(kwargs.get('shell', False))
            self.assertTrue(kwargs['timeout'] > 0)
            self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
            self.assertEqual(kwargs['stdout'], subprocess.DEVNULL)
            self.assertEqual(kwargs['stderr'], subprocess.DEVNULL)
            self.assertIn('-NoProfile', args)
            self.assertIn('-NonInteractive', args)
            self.assertEqual(args[args.index('-WindowStyle') + 1], 'Hidden')
            self.assertNotIn('-ExecutionPolicy', args)
            self.assertNotIn('-EncodedCommand', args)
            script = args[args.index('-Command') + 1]
            self.assertEqual(script, '& {\n' + speech._POWERSHELL_SCRIPT + '\n} -RequestPath $env:CWB_SPEECH_REQUEST -ResultPath $env:CWB_SPEECH_RESULT')
            request_path = Path(kwargs['env']['CWB_SPEECH_REQUEST'])
            result_path = Path(kwargs['env']['CWB_SPEECH_RESULT'])
            raw = request_path.read_bytes()
            request = json.loads(raw.decode('utf-8'))
            self.seen.append((args, kwargs, script, raw, request))
            if request['mode'] == 'synthesize':
                for index, line in enumerate(request['lines']):
                    self.assertNotIn(line['text'], args)
                    self.assertNotIn(line['text'], script)
                    path = Path(line['path'])
                    if audio == 'missing':
                        continue
                    if audio == 'empty':
                        path.write_bytes(b'')
                        continue
                    if audio == 'garbage':
                        path.write_bytes(b'not a wave file')
                        continue
                    with wave.open(str(path), 'wb') as wav:
                        wav.setnchannels(1)
                        wav.setsampwidth(2)
                        wav.setframerate(24000)
                        frames = 0 if audio == 'zero_frames' else 12000 * (index + 1)
                        wav.writeframes(b'\x00\x01' * frames)
                    if audio == 'truncated':
                        path.write_bytes(path.read_bytes()[:-200])
                result = payload if payload is not None else {'ok': True, 'count': len(request['lines']), 'duration': 9999}
            else:
                result = payload if payload is not None else {'ok': True, 'voices': []}
            if result == 'MISSING':
                pass
            elif isinstance(result, bytes):
                result_path.write_bytes(result)
            else:
                result_path.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8-sig')
            return subprocess.CompletedProcess(args, returncode, stdout=b'/private/path', stderr=b'C:\\secret\\user')
        return run

    def mock_windows(self, fake):
        stack = __import__('contextlib').ExitStack()
        stack.enter_context(patch.object(speech, '_is_windows', return_value=True))
        stack.enter_context(patch.object(speech, '_powershell_executable', return_value='powershell.exe'))
        stack.enter_context(patch.object(speech.subprocess, 'run', side_effect=fake))
        return stack

    def assert_safe_error(self, call, contains=None, exc_type=RuntimeError):
        with self.assertRaises(exc_type) as caught:
            call()
        text = str(caught.exception)
        self.assertRegex(text, '[가-힣]')
        self.assertNotIn(str(SCRATCH), text)
        self.assertNotIn('/private', text)
        self.assertNotIn('secret', text)
        self.assertNotIn('C:\\', text)
        self.assertIsNone(caught.exception.__cause__)
        if contains:
            self.assertIn(contains, text)

    def test_non_windows_voices_and_rejection_without_process(self):
        with patch.object(speech, '_is_windows', return_value=False), patch.object(speech.subprocess, 'run') as run:
            self.assertEqual(speech.list_voices(), [])
            self.assert_safe_error(lambda: speech.synthesize_lines(['안녕하세요'], self.output), 'Windows')
            run.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_voice_shape_and_unicode(self):
        voices = [{'id': 'voice-ko', 'name': '한국어 음성', 'language': 'ko-KR'}, {'id': 'voice-en', 'name': 'English', 'language': 'en-US'}]
        with self.mock_windows(self.fake_run({'ok': True, 'voices': voices})):
            self.assertEqual(speech.list_voices(), voices)

    def test_windows_no_voices_list_is_empty(self):
        with self.mock_windows(self.fake_run({'ok': True, 'voices': []})):
            self.assertEqual(speech.list_voices(), [])

    def test_single_voice_stays_array(self):
        voice = {'id': 'one', 'name': 'One', 'language': 'en-US'}
        with self.mock_windows(self.fake_run({'ok': True, 'voices': [voice]})):
            self.assertEqual(speech.list_voices(), [voice])

    def test_actual_pcm_durations_and_utf8_protocol(self):
        lines = ['한글 "인용" \'작은따옴표\' ; $(whoami) ` <speak>문자 그대로</speak> 😀', '  두 번째 문장\n다음 줄  ']
        voice_id = 'voice-한글-\"; $(ignored)'
        with self.mock_windows(self.fake_run()):
            result = speech.synthesize_lines(lines, self.output, voice_id)
        self.assertEqual([item['text'] for item in result], lines)
        self.assertEqual([item['duration'] for item in result], [0.5, 1.0])
        for item in result:
            self.assertEqual(set(item), {'text', 'path', 'duration'})
            self.assertIsInstance(item['path'], Path)
            self.assertTrue(item['path'].is_file())
            self.assertEqual(item['path'].parent, self.output.resolve())
            self.assertIsInstance(item['duration'], float)
        args, _, script, raw, request = self.seen[0]
        self.assertIn('한글'.encode('utf-8'), raw)
        self.assertEqual(request['voice_id'], voice_id)
        self.assertNotIn(voice_id, args)
        self.assertNotIn(voice_id, script)
        self.assertIn('GetInstalledVoices', script)
        self.assertIn('SelectVoice', script)
        self.assertIn('SetOutputToWaveFile', script)
        self.assertIn('SetOutputToNull', script)
        self.assertIn('.Speak([string]', script)
        self.assertNotIn('SpeakSsml', script)
        self.assertNotIn('Invoke-Expression', script)
        self.assertFalse(list(self.output.glob('*.json')))
        self.assertFalse(list(self.output.glob('*.ps1')))
        self.assertFalse(list(self.output.glob('.tts-*')))

    def test_script_bytes_do_not_depend_on_input(self):
        with self.mock_windows(self.fake_run()):
            speech.synthesize_lines(['첫 번째 입력'], self.output)
            speech.synthesize_lines(['다른 입력'], self.output, 'some-other-id')
        self.assertEqual(self.seen[0][2], self.seen[1][2])

    def test_repeated_calls_do_not_overwrite_audio(self):
        with self.mock_windows(self.fake_run()):
            first = speech.synthesize_lines(['첫 문장'], self.output)
            before = first[0]['path'].read_bytes()
            second = speech.synthesize_lines(['둘째 문장'], self.output)
        self.assertNotEqual(first[0]['path'], second[0]['path'])
        self.assertEqual(first[0]['path'].read_bytes(), before)

    def test_invalid_lines_and_voice_input(self):
        invalid = [[], [''], ['  \n '], ['좋음', ''], ['문자', 1], '문자열', ['a' * 6001], ['NUL\x00문자'], ['\ud800']]
        with self.mock_windows(self.fake_run()):
            for lines in invalid:
                with self.subTest(lines=repr(lines)[:60]):
                    self.assert_safe_error(lambda: speech.synthesize_lines(lines, self.output), exc_type=ValueError)
            for voice in ('', '  ', 3, '\ud800', 'bad\x00id'):
                with self.subTest(voice=repr(voice)):
                    self.assert_safe_error(lambda: speech.synthesize_lines(['문장'], self.output, voice), exc_type=ValueError)
        self.assertEqual(self.seen, [])

    def test_safe_provider_errors(self):
        expected = {'no_voice': '음성', 'invalid_voice': '선택', 'synthesis_failed': '실패', 'empty_output': '비어'}
        for code, word in expected.items():
            with self.subTest(code=code), self.mock_windows(self.fake_run({'ok': False, 'error': code}, returncode=1)):
                self.assert_safe_error(lambda: speech.synthesize_lines(['문장'], self.output), word)
        self.assertFalse(list(self.output.glob('*.wav')))
        self.assertFalse(list(self.output.glob('.tts-*')))

    def test_unknown_provider_error_is_not_exposed(self):
        with self.mock_windows(self.fake_run({'ok': False, 'error': '/private/secret/output.wav'}, returncode=1)):
            self.assert_safe_error(lambda: speech.synthesize_lines(['문장'], self.output))

    def test_malformed_responses_are_safe(self):
        payloads = [b'not JSON C:\\secret', b'\xff', 'MISSING', [], {'ok': 'yes'}, {'ok': True, 'count': 2}, {'ok': True, 'count': True}]
        for payload in payloads:
            with self.subTest(payload=repr(payload)), self.mock_windows(self.fake_run(payload)):
                self.assert_safe_error(lambda: speech.synthesize_lines(['문장'], self.output))
        self.assertFalse(list(self.output.glob('*.wav')))

    def test_malformed_voice_rows_are_safe(self):
        payloads = [None, {}, [{'id': 3, 'name': 'Voice', 'language': 'ko-KR'}], [{'id': 'v', 'name': '', 'language': 'ko-KR'}]]
        for voices in payloads:
            with self.subTest(voices=voices), self.mock_windows(self.fake_run({'ok': True, 'voices': voices})):
                self.assert_safe_error(speech.list_voices)

    def test_nonzero_exit_does_not_accept_success_payload(self):
        with self.mock_windows(self.fake_run(returncode=7)):
            self.assert_safe_error(lambda: speech.synthesize_lines(['문장'], self.output))
        self.assertFalse(list(self.output.glob('*.wav')))

    def test_empty_missing_corrupt_and_truncated_wav(self):
        for audio in ['missing', 'empty', 'zero_frames', 'garbage', 'truncated']:
            with self.subTest(audio=audio), self.mock_windows(self.fake_run(audio=audio)):
                self.assert_safe_error(lambda: speech.synthesize_lines(['문장'], self.output))
        self.assertFalse(list(self.output.glob('*.wav')))
        self.assertFalse(list(self.output.glob('.tts-*')))

    def test_timeout_and_missing_executable(self):
        for error in [subprocess.TimeoutExpired(['C:\\secret\\powershell.exe'], 1), FileNotFoundError('/private/secret'), PermissionError('/private/secret')]:
            with self.subTest(error=type(error).__name__), self.mock_windows(error):
                self.assert_safe_error(lambda: speech.synthesize_lines(['문장'], self.output), '시간' if isinstance(error, subprocess.TimeoutExpired) else None)
        self.assertFalse(list(self.output.glob('.tts-*')))

    def test_output_directory_errors_do_not_expose_path(self):
        self.output.parent.mkdir(parents=True, exist_ok=True)
        self.output.write_text('not a directory')
        with self.mock_windows(self.fake_run()):
            self.assert_safe_error(lambda: speech.synthesize_lines(['문장'], self.output))

    def test_windows_process_has_no_console_window(self):
        with patch.object(speech.subprocess, 'CREATE_NO_WINDOW', 0x08000000, create=True), self.mock_windows(self.fake_run()):
            speech.synthesize_lines(['숨김 창 테스트'], self.output)
        self.assertEqual(self.seen[0][1]['creationflags'], 0x08000000)

    def test_copy_failure_rolls_back_only_owned_files(self):
        self.output.mkdir(parents=True)
        sentinel = self.output / 'original.wav'
        sentinel.write_bytes(b'original content')
        with self.mock_windows(self.fake_run()), patch.object(speech.shutil, 'copyfileobj', side_effect=OSError('/private/secret')):
            self.assert_safe_error(lambda: speech.synthesize_lines(['첫 문장', '둘째 문장'], self.output))
        self.assertEqual(sentinel.read_bytes(), b'original content')
        self.assertEqual(list(self.output.iterdir()), [sentinel])

    def test_target_collision_does_not_overwrite_existing_file(self):
        self.output.mkdir(parents=True)
        sentinel = self.output / 'tts-fixed-0000.wav'
        sentinel.write_bytes(b'original content')
        with self.mock_windows(self.fake_run()), patch.object(speech.uuid, 'uuid4') as make_id:
            make_id.return_value.hex = 'fixed'
            self.assert_safe_error(lambda: speech.synthesize_lines(['첫 문장'], self.output))
        self.assertEqual(sentinel.read_bytes(), b'original content')
        self.assertEqual(list(self.output.iterdir()), [sentinel])

    def test_resolve_failure_has_safe_message(self):
        with self.mock_windows(self.fake_run()), patch.object(Path, 'resolve', side_effect=RuntimeError('Symlink loop /private/secret')):
            self.assert_safe_error(lambda: speech.synthesize_lines(['첫 문장'], self.output))

    def test_invalid_unicode_voice_metadata_is_rejected(self):
        payload = json.dumps({'ok': True, 'voices': [{'id': 'v', 'name': chr(0xD800), 'language': 'ko-KR'}]}).encode('ascii')
        with self.mock_windows(self.fake_run(payload)):
            self.assert_safe_error(speech.list_voices)

    def test_maximum_script_length_is_accepted(self):
        with self.mock_windows(self.fake_run()):
            result = speech.synthesize_lines(['가' * 6000], self.output)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['text'], '가' * 6000)

    @unittest.skipUnless(sys.platform == 'win32', 'Native SAPI synthesis requires Windows; Linux protocol mocks are not native verification.')
    def test_native_windows_synthesis(self):
        voices = speech.list_voices()
        if not voices:
            self.skipTest('No installed/enabled Windows SAPI voices')
        result = speech.synthesize_lines(['This is a local speech test.'], self.output, voices[0]['id'])
        self.assertEqual(len(result), 1)
        self.assertGreater(result[0]['duration'], 0)
        self.assertTrue(result[0]['path'].is_file())


if __name__ == '__main__':
    unittest.main(verbosity=2)

"""Synthetic only: no installed credentials or external provider requests."""
import base64
import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock
from urllib import error, request

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from clipworkbench import google_cloud_tts as cloud
from clipworkbench import _cloud_tts_transport as worker


def fixture(key=None):
    key = key or rsa.generate_private_key(public_exponent=65537, key_size=2048)
    email = 'synthetic-tts@synthetic-project.iam.gserviceaccount.com'
    return key, {
        'type': 'service_account', 'project_id': 'synthetic-project',
        'private_key_id': 'a' * 40,
        'private_key': key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode(),
        'client_email': email, 'client_id': '123456789012345678901',
        'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
        'token_uri': 'https://oauth2.googleapis.com/token',
        'auth_provider_x509_cert_url': 'https://www.googleapis.com/oauth2/v1/certs',
        'client_x509_cert_url': 'https://www.googleapis.com/robot/v1/metadata/x509/' + email.replace('@', '%40'),
        'universe_domain': 'googleapis.com',
    }


def payload():
    return {'input': {'text': 'synthetic script'},
            'voice': {'languageCode': 'ko-KR', 'name': 'ko-KR-Standard-A'},
            'audioConfig': {'audioEncoding': 'LINEAR16', 'sampleRateHertz': 24000}}


class Response(io.BytesIO):
    status = 200
    def isclosed(self):
        return self.closed


class CloudTransportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key, cls.config = fixture()

    def test_standard_config_copy_and_optional_universe(self):
        self.assertEqual(cloud.validate_config(self.config), self.config)
        self.assertIsNot(cloud.validate_config(self.config), self.config)
        legacy = {k: v for k, v in self.config.items() if k != 'universe_domain'}
        self.assertEqual(cloud.validate_config(legacy), legacy)

    def test_config_rejects_untrusted_endpoints_and_metadata(self):
        mutations = {
            'type': 'authorized_user', 'token_uri': 'https://attacker.invalid/token',
            'auth_uri': 'http://accounts.google.com/o/oauth2/auth',
            'auth_provider_x509_cert_url': 'https://attacker.invalid/certs',
            'client_x509_cert_url': 'https://www.googleapis.com.evil.invalid/cert',
            'universe_domain': 'evil.invalid', 'client_email': 'x\r\nInjected: yes',
            'private_key_id': 'bad key', 'private_key': 'secret-sentinel',
            'project_id': '../bad', 'client_id': 'bad',
        }
        for field, value in mutations.items():
            with self.subTest(field=field):
                self.assertIsNone(cloud.validate_config(dict(self.config, **{field: value})))
        self.assertIsNone(cloud.validate_config(dict(self.config, endpoint='https://evil.invalid')))
        for value in (None, [], '', {}, dict(self.config, private_key='x' * 65537)):
            self.assertIsNone(cloud.validate_config(value))
        for field in set(self.config) - {'universe_domain'}:
            self.assertIsNone(cloud.validate_config({k: v for k, v in self.config.items() if k != field}))

    def test_config_rejects_wrong_key_type_size_and_encrypted_key(self):
        for key in (ec.generate_private_key(ec.SECP256R1()),
                    rsa.generate_private_key(public_exponent=65537, key_size=1024)):
            self.assertIsNone(cloud.validate_config(fixture(key)[1]))
        encrypted = self.key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.BestAvailableEncryption(b'synthetic-only'))
        self.assertIsNone(cloud.validate_config(dict(self.config, private_key=encrypted.decode())))

    def test_jwt_signature_claims_and_fixed_audience(self):
        with mock.patch.object(worker.time, 'time', return_value=1800000000):
            token = worker._signed_jwt(self.config)
        header, claims, signature = token.split('.')
        decode = lambda item: base64.urlsafe_b64decode(item + '=' * (-len(item) % 4))
        self.assertEqual(json.loads(decode(header)), {'alg': 'RS256', 'typ': 'JWT', 'kid': 'a' * 40})
        self.assertEqual(json.loads(decode(claims)), {
            'iss': self.config['client_email'], 'sub': self.config['client_email'],
            'aud': 'https://texttospeech.googleapis.com/', 'iat': 1800000000, 'exp': 1800003600})
        self.key.public_key().verify(decode(signature), (header + '.' + claims).encode(),
                                     padding.PKCS1v15(), hashes.SHA256())

    def test_one_request_fixed_endpoint_and_proxy_disabled(self):
        opener = mock.Mock()
        opener.open.return_value = Response(b'{"audioContent":"UklGRg=="}')
        with mock.patch.object(worker.request, 'build_opener', return_value=opener) as build:
            result = worker._exchange(self.config, payload(), 2)
        self.assertEqual(json.loads(result), {'audioContent': 'UklGRg=='})
        opener.open.assert_called_once()
        req = opener.open.call_args.args[0]
        self.assertEqual(req.full_url, 'https://texttospeech.googleapis.com/v1/text:synthesize')
        self.assertEqual(req.method, 'POST')
        self.assertEqual(json.loads(req.data), payload())
        self.assertTrue(req.get_header('Authorization').startswith('Bearer '))
        self.assertEqual(req.get_header('Accept-encoding'), 'identity')
        handlers = build.call_args.args
        self.assertEqual(next(h for h in handlers if isinstance(h, request.ProxyHandler)).proxies, {})
        self.assertTrue(any(isinstance(h, worker._NoRedirect) for h in handlers))
        self.assertNotIn(self.config['private_key'], repr(req.headers))

    def test_http_error_is_closed_private_and_not_retried(self):
        for code in (301, 302, 307, 308, 401, 403, 429, 500, 503):
            with self.subTest(code=code):
                body = io.BytesIO(b'private-provider-body-sentinel')
                exc = error.HTTPError('https://secret-sentinel.invalid', code, 'secret-reason', {}, body)
                opener = mock.Mock()
                opener.open.side_effect = exc
                with mock.patch.object(worker.request, 'build_opener', return_value=opener):
                    with self.assertRaisesRegex(ValueError, '^provider transport failure$') as raised:
                        worker._exchange(self.config, payload(), 1)
                self.assertNotIn('secret', str(raised.exception))
                self.assertTrue(body.closed)
                opener.open.assert_called_once()

    def test_redirect_handler_never_follows(self):
        for code in (301, 302, 303, 307, 308):
            with self.assertRaises(error.HTTPError):
                worker._NoRedirect().redirect_request(request.Request(worker.ENDPOINT), io.BytesIO(),
                    code, 'redirect', {}, 'https://attacker.invalid')

    def test_response_bound_and_invalid_json_are_private(self):
        for raw in (b'x' * (worker.MAX_RESPONSE_BYTES + 1), b'private-secret', b'[]',
                    b'{"error":{"message":"secret"}}', b'{"audioContent":12}',
                    b'{"audioContent":"a","audioContent":"b"}', b'{"audioContent":NaN}'):
            opener = mock.Mock()
            response = Response(raw)
            opener.open.return_value = response
            with mock.patch.object(worker.request, 'build_opener', return_value=opener):
                with self.assertRaisesRegex(ValueError, '^provider transport failure$'):
                    worker._exchange(self.config, payload(), 1)
            self.assertTrue(response.closed)
            opener.open.assert_called_once()

    def test_success_response_drops_unexpected_private_metadata(self):
        opener = mock.Mock()
        opener.open.return_value = Response(b'{"audioContent":"UklGRg==","private":"secret"}')
        with mock.patch.object(worker.request, 'build_opener', return_value=opener):
            self.assertEqual(json.loads(worker._exchange(self.config, payload(), 1)), {'audioContent': 'UklGRg=='})

    def test_synthesize_rejects_input_before_spawn(self):
        cases = [(self.config, payload(), x) for x in (True, 0, -1, 61, float('nan'), float('inf'))]
        cases += [(None, payload(), 1), (self.config, [], 1), (self.config, {'text': 'a' * 65536}, 1),
                  (self.config, {'value': float('nan')}, 1)]
        with mock.patch.object(cloud.subprocess, 'Popen') as spawn:
            for config, data, timeout in cases:
                with self.subTest(timeout=timeout):
                    with self.assertRaises(ValueError):
                        cloud.synthesize(config, data, timeout)
            spawn.assert_not_called()

    def test_parent_pipes_only_credentials_and_reaps_success(self):
        proc = mock.Mock()
        proc.communicate.return_value = (b'{"audioContent":"UklGRg=="}', None)
        proc.returncode = 0
        proc.poll.return_value = 0
        with mock.patch.object(cloud.subprocess, 'Popen', return_value=proc) as spawn:
            self.assertEqual(cloud.synthesize(self.config, payload()), {'audioContent': 'UklGRg=='})
        args, kwargs = spawn.call_args
        self.assertEqual(args[0][1:3], ['-I', '-B'])
        self.assertEqual(kwargs['env'], {})
        self.assertEqual(kwargs['stderr'], subprocess.DEVNULL)
        self.assertTrue(kwargs['close_fds'])
        self.assertNotIn(self.config['client_email'], repr(args))
        self.assertEqual(json.loads(proc.communicate.call_args.args[0])['config'], self.config)
        proc.wait.assert_called_once()
        proc.stdin.close.assert_called_once()
        proc.stdout.close.assert_called_once()

    def test_parent_failure_and_baseexception_reap_and_close(self):
        for exception in (subprocess.TimeoutExpired(['safe'], 1), OSError('private error'), KeyboardInterrupt()):
            proc = mock.Mock()
            proc.communicate.side_effect = exception
            proc.poll.return_value = None
            with mock.patch.object(cloud.subprocess, 'Popen', return_value=proc):
                expected = KeyboardInterrupt if isinstance(exception, KeyboardInterrupt) else (TimeoutError if isinstance(exception, subprocess.TimeoutExpired) else ValueError)
                with self.assertRaises(expected):
                    cloud.synthesize(self.config, payload(), 1)
            proc.kill.assert_called_once()
            proc.wait.assert_called_once()
            proc.stdin.close.assert_called_once()
            proc.stdout.close.assert_called_once()

    def test_parent_spawn_failure_and_invalid_worker_results_private(self):
        with mock.patch.object(cloud.subprocess, 'Popen', side_effect=OSError('private-path-sentinel')) as spawn:
            with self.assertRaisesRegex(ValueError, '^provider transport failure$'):
                cloud.synthesize(self.config, payload())
            spawn.assert_called_once()
        for code, raw in ((1, b'private-data'), (0, b'private-json'), (0, b'[]'),
                          (0, b'{"audioContent":"x","unexpected":"secret"}'),
                          (0, b'{"audioContent":"x","audioContent":"y"}'),
                          (0, b'x' * (cloud.MAX_RESPONSE_BYTES + 1))):
            proc = mock.Mock()
            proc.communicate.return_value = (raw, None)
            proc.returncode = code
            proc.poll.return_value = code
            with mock.patch.object(cloud.subprocess, 'Popen', return_value=proc) as spawn:
                with self.assertRaisesRegex(ValueError, '^provider transport failure$'):
                    cloud.synthesize(self.config, payload())
                spawn.assert_called_once()
            proc.wait.assert_called_once()
            proc.stdin.close.assert_called_once()
            proc.stdout.close.assert_called_once()

    def test_spawn_time_is_in_same_absolute_deadline(self):
        proc = mock.Mock()
        proc.poll.return_value = None
        with mock.patch.object(cloud.subprocess, 'Popen', return_value=proc), mock.patch.object(cloud.time, 'monotonic', side_effect=[0, 0.1, 2]):
            with self.assertRaisesRegex(TimeoutError, '^provider deadline$'):
                cloud.synthesize(self.config, payload(), timeout=1)
        proc.communicate.assert_not_called()
        proc.kill.assert_called_once()
        proc.wait.assert_called_once()
        proc.stdin.close.assert_called_once()
        proc.stdout.close.assert_called_once()

    def test_missing_crypto_dependency_fails_closed(self):
        with mock.patch.object(cloud, '_load_private_key', side_effect=ImportError('private-module-path')):
            self.assertIsNone(cloud.validate_config(self.config))

    def test_real_isolated_worker_invalid_input_has_no_output(self):
        for raw in (b'private-invalid-json', b'x' * (65536 + 1), b'{"config":{}}'):
            proc = subprocess.run([sys.executable, '-I', '-B', str(cloud.WORKER_PATH)],
                input=raw, capture_output=True, env={}, timeout=5)
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout, b'')
            self.assertEqual(proc.stderr, b'')

    def _loopback(self, mode, *, default_deadline=False):
        """Only the test child rewrites the fixed endpoint to local synthetic I/O."""
        listener = socket.socket()
        listener.bind(('127.0.0.1', 0))
        listener.listen(2)
        listener.settimeout(4)
        port = listener.getsockname()[1]
        completed = threading.Event()
        observed = {'requests': 0, 'disconnected': False, 'headers': b''}
        def peer():
            try:
                connection, _ = listener.accept()
                with connection:
                    connection.settimeout(65 if default_deadline else 4)
                    observed['requests'] += 1
                    if mode == 'tls':
                        connection.recv(8192)  # Receive ClientHello; never answer.
                    else:
                        data = b''
                        while b'\r\n\r\n' not in data:
                            chunk = connection.recv(8192)
                            if not chunk:
                                return
                            data += chunk
                        headers, body = data.split(b'\r\n\r\n', 1)
                        observed['headers'] = headers
                        length = int(next(line.split(b':', 1)[1] for line in headers.split(b'\r\n') if line.lower().startswith(b'content-length:')))
                        while len(body) < length:
                            body += connection.recv(length - len(body))
                        observed['payload'] = json.loads(body)
                        if mode == 'success':
                            raw = b'{"audioContent":"UklGRg=="}'
                            connection.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: ' + str(len(raw)).encode() + b'\r\nConnection: close\r\n\r\n' + raw)
                            return
                        if mode == 'redirect':
                            connection.sendall(b'HTTP/1.1 307 Temporary Redirect\r\nLocation: http://127.0.0.1:' + str(port).encode() + b'/redirected\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
                            return
                        if mode == 'headers':
                            connection.sendall(b'HTTP/1.1 200 OK\r\nX-Synthetic: ')
                        if mode == 'body':
                            connection.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 999999\r\n\r\n{')
                    # A disconnected peer proves no live socket survived lease release.
                    while connection.recv(8192):
                        pass
                    observed['disconnected'] = True
            except ConnectionResetError:
                observed['disconnected'] = True
            except Exception as exc:
                observed['error'] = type(exc).__name__
            finally:
                completed.set()
        thread = threading.Thread(target=peer, daemon=True)
        thread.start()
        real_popen = subprocess.Popen
        children = []
        scheme = 'https' if mode == 'tls' else 'http'
        script = ('import importlib.util,sys; '
                  's=importlib.util.spec_from_file_location("worker",sys.argv[1]); '
                  'w=importlib.util.module_from_spec(s);s.loader.exec_module(w); '
                  'w.ENDPOINT=sys.argv[2];sys.exit(w.main())')
        def spawn(command, **kwargs):
            child = real_popen([sys.executable, '-I', '-B', '-c', script, str(cloud.WORKER_PATH),
                               f'{scheme}://127.0.0.1:{port}/synthesize'], **kwargs)
            children.append(child)
            return child
        started = time.monotonic()
        try:
            with mock.patch.object(cloud.subprocess, 'Popen', side_effect=spawn):
                if mode == 'success':
                    result = cloud.synthesize(self.config, payload(), timeout=3)
                    self.assertEqual(result, {'audioContent': 'UklGRg=='})
                elif mode == 'redirect':
                    with self.assertRaisesRegex(ValueError, '^provider transport failure$'):
                        cloud.synthesize(self.config, payload(), timeout=3)
                elif default_deadline:
                    with self.assertRaises(TimeoutError):
                        cloud.synthesize(self.config, payload())
                else:
                    with self.assertRaises(TimeoutError):
                        cloud.synthesize(self.config, payload(), timeout=0.8)
            elapsed = time.monotonic() - started
            self.assertLess(elapsed, 63 if default_deadline else 4)
            if default_deadline:
                self.assertGreaterEqual(elapsed, 59)
            self.assertTrue(completed.wait(2))
            self.assertNotIn('error', observed)
            self.assertEqual(observed['requests'], 1)
            self.assertEqual(len(children), 1)
            self.assertIsNotNone(children[0].returncode)
            self.assertTrue(children[0].stdin.closed)
            self.assertTrue(children[0].stdout.closed)
            if mode not in ('success', 'redirect'):
                self.assertTrue(observed['disconnected'])
            if os.name == 'posix':
                with self.assertRaises(ChildProcessError):
                    os.waitpid(children[0].pid, os.WNOHANG)
            if mode == 'success':
                self.assertEqual(observed['payload'], payload())
                bearer = next(line.split(b': ', 1)[1] for line in observed['headers'].split(b'\r\n') if line.startswith(b'Authorization: '))
                signed, signature = bearer.removeprefix(b'Bearer ').rsplit(b'.', 1)
                signature = base64.urlsafe_b64decode(signature + b'=' * (-len(signature) % 4))
                self.key.public_key().verify(signature, signed, padding.PKCS1v15(), hashes.SHA256())
            if mode == 'redirect':
                listener.settimeout(0.1)
                with self.assertRaises(TimeoutError):
                    listener.accept()
        finally:
            listener.close()
            thread.join(5)

    def test_real_isolated_signed_success_and_redirect_no_retry(self):
        for mode in ('success', 'redirect'):
            with self.subTest(mode=mode):
                self._loopback(mode)

    def test_real_loopback_status_headers_body_tls_deadlines(self):
        for mode in ('status', 'headers', 'body', 'tls'):
            with self.subTest(mode=mode):
                self._loopback(mode)

    @unittest.skipUnless(os.environ.get('CLOUD_TTS_FULL_DEADLINE') == '1', 'opt-in exact 60-second deadline witness')
    def test_real_default_60_second_deadline(self):
        self._loopback('headers', default_deadline=True)

    def test_real_child_absolute_deadline_kills_and_reaps(self):
        real_popen = subprocess.Popen
        children = []
        # The real worker module is imported under isolated Python; only its
        # network/signing function is stalled in this test-only child wrapper.
        script = ('import importlib.util,time,sys; '
                  's=importlib.util.spec_from_file_location("worker",sys.argv[1]); '
                  'w=importlib.util.module_from_spec(s);s.loader.exec_module(w); '
                  'w._exchange=lambda *a:time.sleep(30);sys.exit(w.main())')
        def spawn(command, **kwargs):
            child = real_popen([sys.executable, '-I', '-B', '-c', script, str(cloud.WORKER_PATH)], **kwargs)
            children.append(child)
            return child
        start = time.monotonic()
        with mock.patch.object(cloud.subprocess, 'Popen', side_effect=spawn):
            with self.assertRaises(TimeoutError):
                cloud.synthesize(self.config, payload(), timeout=0.3)
        self.assertLess(time.monotonic() - start, 2)
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].returncode)
        self.assertTrue(children[0].stdin.closed)
        self.assertTrue(children[0].stdout.closed)
        if os.name == 'posix':
            with self.assertRaises(ChildProcessError):
                os.waitpid(children[0].pid, os.WNOHANG)


if __name__ == '__main__':
    unittest.main()

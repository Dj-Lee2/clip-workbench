"""Real loopback transport regressions: no paid provider or external network."""
from contextlib import contextmanager, nullcontext
import json
import os
import socket
import socketserver
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from clipworkbench import tts_service as ts
from test_tts_service import CONFIG, body, result, wav


@contextmanager
def server(mode):
    entered = threading.Event()
    disconnected = threading.Event()
    release = threading.Event()
    calls = []

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            sock = self.request
            sock.settimeout(3)
            try:
                if mode == "tls":
                    sock.recv(8192)
                else:
                    data = b""
                    while b"\r\n\r\n" not in data:
                        data += sock.recv(8192)
                    head, data = data.split(b"\r\n\r\n", 1)
                    length = int(next(line.split(b":", 1)[1] for line in head.split(b"\r\n") if line.lower().startswith(b"content-length:")))
                    while len(data) < length:
                        data += sock.recv(8192)
                    calls.append((head, json.loads(data)))
                entered.set()
                if mode in {"success", "duplicate"}:
                    raw = json.dumps(result()).encode() if mode == 'success' else b'{"x":1,"x":2}'
                    sock.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(raw)).encode() + b"\r\n\r\n" + raw)
                    return
                if mode == "redirect":
                    sock.sendall(b"HTTP/1.1 302 Found\r\nLocation: /redirected\r\nContent-Length: 0\r\n\r\n")
                    return
                if mode == "oversize":
                    sock.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000000\r\n\r\n" + b"x" * 4096)
                elif mode == "status":
                    sock.sendall(b"HTTP/1.1 200 ")
                elif mode == "header":
                    sock.sendall(b"HTTP/1.1 200 OK\r\nX-Drip: ")
                elif mode == "body":
                    sock.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000000\r\n\r\n")
                while not release.wait(.03):
                    if mode != "tls":
                        sock.sendall(b"x")
                    # Observe actual peer teardown, not only a returned future.
                    sock.settimeout(.01)
                    try:
                        if sock.recv(1) == b"":
                            disconnected.set()
                            return
                    except socket.timeout:
                        pass
            except (OSError, ValueError):
                disconnected.set()

    class Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    http = Server(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=http.serve_forever, kwargs={"poll_interval": .02})
    thread.start()
    try:
        scheme = "https" if mode == "tls" else "http"
        yield f"{scheme}://127.0.0.1:{http.server_address[1]}/synthetic", entered, disconnected, calls, release
    finally:
        release.set()
        http.shutdown()
        http.server_close()
        thread.join(3)


class DeadlineTests(unittest.TestCase):
    def check_deadline(self, mode, seconds=.6):
        with tempfile.TemporaryDirectory() as tmp, server(mode) as (endpoint, entered, disconnected, calls, release):
            service = ts.TTSService(Path(tmp), config=CONFIG)
            request = body()
            output = []
            children = []
            popen = subprocess.Popen
            def launch(*args, **kwargs):
                child = popen(*args, **kwargs)
                children.append(child)
                self.assertEqual(kwargs['env'], {})
                self.assertTrue(kwargs['close_fds'])
                self.assertEqual(kwargs['stderr'], subprocess.DEVNULL)
                self.assertNotIn(CONFIG['api_key'], repr(args))
                return child
            # create=True permits the same test to witness the original defect.
            deadline_patch = nullcontext() if seconds == 60 else patch.object(ts, "PROVIDER_TIMEOUT_SECONDS", seconds, create=True)
            with patch.object(ts, "ENDPOINT", endpoint), deadline_patch, patch.object(ts.subprocess, 'Popen', side_effect=launch):
                start = time.monotonic()
                worker = threading.Thread(target=lambda: output.append(service.attempt("w", "a", request)))
                worker.start()
                try:
                    self.assertTrue(entered.wait(3))
                    self.assertEqual(service.attempt("w", "a", request)["status"], "pending")
                    self.assertEqual(len(children), 1)
                    pid = children[0].pid
                    for name in ('cmdline', 'environ'):
                        observed = Path(f'/proc/{pid}/{name}').read_bytes()
                        self.assertNotIn(CONFIG['api_key'].encode(), observed)
                        self.assertNotIn(request['script'].encode(), observed)
                    child_status = Path(f'/proc/{pid}/status').read_text()
                    own_status = Path('/proc/self/status').read_text()
                    def no_new_privs(status):
                        return next(line for line in status.splitlines() if line.startswith('NoNewPrivs:'))
                    self.assertEqual(no_new_privs(child_status), no_new_privs(own_status))
                    self.assertIn(f'Uid:\t{os.getuid()}\t', child_status)
                    worker.join(seconds + .8)
                    self.assertFalse(worker.is_alive(), "transport exceeded absolute deadline")
                    elapsed = time.monotonic() - start
                    self.assertLess(elapsed, seconds + .8)
                    self.assertIsNotNone(children[0].returncode)
                    with self.assertRaises(ChildProcessError):
                        os.waitpid(pid, os.WNOHANG)
                    self.assertTrue(disconnected.wait(.5), "transport socket remained alive")
                    self.assertEqual(output[0]["status"], "failed")
                    self.assertFalse(service._active)
                    self.assertTrue(service.close(.1))
                    self.assertEqual(service.attempt("w", "a", request), output[0])
                    restarted = ts.TTSService(Path(tmp), config=CONFIG)
                    try:
                        self.assertEqual(restarted.attempt("w", "a", request), output[0])
                        with restarted._db() as conn:
                            self.assertEqual(tuple(conn.execute("SELECT requests,chars,tokens FROM quota WHERE scope='global'").fetchone()), (1, len(request["script"]), 4096))
                    finally:
                        restarted.close()
                    self.assertEqual(len(calls), 0 if mode == "tls" else 1)
                    return {'mode': mode, 'deadline': seconds, 'elapsed': elapsed,
                            'child_pid': pid, 'returncode': children[0].returncode,
                            'reaped': True, 'socket_closed': True, 'status': output[0]['status'],
                            'active_slots': len(service._active), 'calls': len(calls),
                            'restart_replay_no_retry': True, 'quota_retained': True}
                finally:
                    # On RED, terminate only the fixture socket to drain baseline.
                    # No artificial timeout is used to claim product success.
                    release.set()
                    worker.join(3)
                    service.close(0)

    def test_slow_status_deadline(self):
        self.check_deadline("status")

    def test_slow_header_deadline(self):
        self.check_deadline("header")

    def test_slow_body_deadline(self):
        self.check_deadline("body")

    def test_blocked_tls_deadline(self):
        self.check_deadline("tls")

    def test_success_exact_audio_payload_and_no_secret_in_process(self):
        with tempfile.TemporaryDirectory() as tmp, server('success') as (endpoint, _, _, calls, _):
            service = ts.TTSService(Path(tmp), config=CONFIG)
            request = body()
            with patch.object(ts, 'ENDPOINT', endpoint):
                response = service.attempt('w', 'a', request)
                self.assertEqual(response['status'], 'completed')
                self.assertEqual(service.attempt('w', 'a', request), response)
            self.assertEqual(len(calls), 1)
            headers = dict(line.split(b': ', 1) for line in calls[0][0].split(b'\r\n')[1:])
            self.assertEqual({key.lower(): value for key, value in headers.items()}[b'x-goog-api-key'], CONFIG['api_key'].encode())
            self.assertEqual(calls[0][1]['contents'][0]['parts'], [{'text': request['script']}])
            audio = service.audio('w', response['audio_id'])
            self.assertEqual(audio[1], wav())
            self.assertEqual(audio[2], 1)
            self.assertTrue(service.close())

    def test_redirect_oversize_duplicate_json_no_retry(self):
        for mode in ('redirect', 'oversize', 'duplicate'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp, server(mode) as (endpoint, _, _, calls, _):
                service = ts.TTSService(Path(tmp), config=CONFIG)
                request = body()
                with patch.object(ts, 'ENDPOINT', endpoint), patch.object(ts, 'MAX_RESPONSE_BYTES', 1024):
                    response = service.attempt('w', 'a', request)
                    self.assertEqual(response['status'], 'failed')
                    self.assertEqual(service.attempt('w', 'a', request), response)
                self.assertEqual(len(calls), 1)
                self.assertFalse(service._active)
                self.assertTrue(service.close())

    def test_spawn_failure_charged_once_and_no_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = ts.TTSService(Path(tmp), config=CONFIG)
            request = body()
            with patch.object(ts.subprocess, 'Popen', side_effect=OSError('synthetic private spawn failure')) as spawn:
                response = service.attempt('w', 'a', request)
                self.assertEqual(response['status'], 'failed')
                self.assertNotIn('private', response['error'])
                self.assertEqual(service.attempt('w', 'a', request), response)
                self.assertEqual(spawn.call_count, 1)
                self.assertTrue(service.close())
                restarted = ts.TTSService(Path(tmp), config=CONFIG)
                self.assertEqual(restarted.attempt('w', 'a', request), response)
                with restarted._db() as conn:
                    self.assertEqual(conn.execute("SELECT requests FROM quota WHERE scope='global'").fetchone()[0], 1)
                self.assertTrue(restarted.close())

    def test_blocked_dns_and_connect_killed_and_reaped(self):
        # Deterministic faults inside the actual isolated worker, not an abandoned
        # mock future. No public DNS/network: each function blocks before I/O.
        for phase in ('getaddrinfo', 'connect'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as tmp:
                marker = Path(tmp) / 'entered'
                service = ts.TTSService(Path(tmp) / 'service', config=CONFIG)
                popen = subprocess.Popen
                children = []
                def launch(command, **kwargs):
                    code = ("import socket,time,runpy,pathlib; "
                            f"marker=pathlib.Path({str(marker)!r}); "
                            "block=lambda *a,**k:(marker.write_text('entered'),time.sleep(30))[1]; "
                            + ("socket.getaddrinfo=block; " if phase == 'getaddrinfo' else "socket.socket.connect=block; ")
                            + f"runpy.run_path({command[-1]!r},run_name='__main__')")
                    child = popen([*command[:-1], '-c', code], **kwargs)
                    children.append(child)
                    return child
                with patch.object(ts.subprocess, 'Popen', side_effect=launch), patch.object(ts, 'ENDPOINT', 'http://127.0.0.1:9/'), patch.object(ts, 'PROVIDER_TIMEOUT_SECONDS', .6):
                    start = time.monotonic()
                    request = body()
                    response = service.attempt('w', 'a', request)
                    self.assertLess(time.monotonic() - start, 1.4)
                    self.assertTrue(marker.exists(), 'worker did not reach injected phase')
                    self.assertEqual(response['status'], 'failed')
                    self.assertEqual(children[0].returncode, -9)
                    with self.assertRaises(ChildProcessError):
                        os.waitpid(children[0].pid, os.WNOHANG)
                    self.assertEqual(service.attempt('w', 'a', request), response)
                    self.assertEqual(len(children), 1)
                self.assertTrue(service.close(.1))

    def test_shutdown_waits_for_actual_transport_then_drains(self):
        with tempfile.TemporaryDirectory() as tmp, server('header') as (endpoint, entered, disconnected, calls, release):
            service = ts.TTSService(Path(tmp), config=CONFIG)
            request = body()
            with patch.object(ts, 'ENDPOINT', endpoint), patch.object(ts, 'PROVIDER_TIMEOUT_SECONDS', .6):
                worker = threading.Thread(target=lambda: service.attempt('w', 'a', request))
                worker.start()
                try:
                    self.assertTrue(entered.wait(3))
                    self.assertFalse(service.close(.01))
                    self.assertEqual(len(service._active), 1)
                    self.assertTrue(service.close(1.4))
                    worker.join(1)
                    self.assertFalse(worker.is_alive())
                    self.assertTrue(disconnected.wait(.5))
                    self.assertEqual(service.get('w', request['request_id'])['status'], 'failed')
                    self.assertEqual(len(calls), 1)
                finally:
                    release.set()
                    worker.join(3)
                    service.close(0)

    def test_both_slots_recover_for_new_request_after_deadline(self):
        with tempfile.TemporaryDirectory() as tmp, server('header') as (endpoint, entered, _, calls, release):
            service = ts.TTSService(Path(tmp), config=CONFIG)
            requests = [body(), body()]
            with patch.object(ts, 'ENDPOINT', endpoint), patch.object(ts, 'PROVIDER_TIMEOUT_SECONDS', 1):
                workers = [threading.Thread(target=lambda b=b: service.attempt('w', 'a', b)) for b in requests]
                for worker in workers:
                    worker.start()
                try:
                    self.assertTrue(entered.wait(3))
                    self.assertEqual(len(service._active), 2)
                    from fastapi import HTTPException
                    with self.assertRaises(HTTPException) as caught:
                        service.attempt('w', 'a', body())
                    self.assertEqual(caught.exception.status_code, 429)
                    for worker in workers:
                        worker.join(2)
                        self.assertFalse(worker.is_alive())
                    self.assertFalse(service._active)
                    self.assertEqual(len(calls), 2)
                    for request in requests:
                        self.assertEqual(service.attempt('w', 'a', request)['status'], 'failed')
                    with server('success') as (success_endpoint, _, _, success_calls, _), patch.object(ts, 'ENDPOINT', success_endpoint):
                        self.assertEqual(service.attempt('w', 'a', body())['status'], 'completed')
                        self.assertEqual(len(success_calls), 1)
                    with service._db() as conn:
                        self.assertEqual(conn.execute("SELECT requests FROM quota WHERE scope='global'").fetchone()[0], 3)
                finally:
                    release.set()
                    for worker in workers:
                        worker.join(3)
                    service.close(0)

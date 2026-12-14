"""Synthetic-only service tests: no credentials and no external network."""
from __future__ import annotations

import copy
from contextlib import closing
import io
from http.client import HTTPMessage, HTTPResponse
import json
import socket
from types import SimpleNamespace
from urllib import error, request
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from clipworkbench.chat_service import ChatService, input_units


CONFIG = {
    "api_key": "synthetic-not-a-real-key", "model": "gpt-6-luna",
    "global_requests_per_day": 100, "session_requests_per_day": 20,
    "ip_requests_per_day": 30, "global_input_units_per_day": 500000,
    "global_output_tokens_per_day": 100000, "max_output_tokens": 1200,
}
PAYLOAD = {"instructions": "Synthetic system", "input": [{"role": "user", "content": [
    {"type": "input_text", "text": "한글 요청"}]}], "text": {"format": {"type": "json_schema", "schema": {"type": "object"}}}}
RESPONSE = {"status": "completed", "output": [], "usage": {"input_tokens": 10, "output_tokens": 5}}


class ChatServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.services = []
        self.calls = []

    def tearDown(self):
        for service in self.services:
            service.close(timeout=1)
        self.temp.cleanup()

    def service(self, config=None, provider=None):
        def synthetic(payload):
            self.calls.append(payload)
            return copy.deepcopy(RESPONSE)
        service = ChatService(self.root, config=copy.deepcopy(CONFIG if config is None else config), provider=provider or synthetic)
        self.services.append(service)
        return service

    def assertHTTP(self, status, operation):
        with self.assertRaises(HTTPException) as caught:
            operation()
        self.assertEqual(status, caught.exception.status_code)
        self.assertNotIn(CONFIG["api_key"], str(caught.exception.detail))
        return caught.exception

    def test_disabled_without_config_has_stable_status(self):
        service = ChatService(self.root)
        self.services.append(service)
        status = service.status("workspace")
        self.assertEqual(set(status), {"enabled", "provider", "model", "limits", "remaining", "privacy_notice"})
        self.assertFalse(status["enabled"])
        self.assertHTTP(503, lambda: service.attempt("workspace", "actor", PAYLOAD, 0))

    def test_private_config_exact_schema_and_modes(self):
        path = self.root / "ai-config.json"
        path.write_text(json.dumps(CONFIG))
        path.chmod(0o600)
        service = ChatService(self.root)
        self.services.append(service)
        self.assertTrue(service.status("a")["enabled"])
        path.chmod(0o644)
        self.assertIsNone(ChatService(self.root).config)
        path.chmod(0o600)
        path.rename(self.root / "real-config")
        path.symlink_to(self.root / "real-config")
        self.assertIsNone(ChatService(self.root).config)

    def test_invalid_config_fails_closed(self):
        for updates in ({"model": "other"}, {"global_requests_per_day": 101},
                        {"session_requests_per_day": 21}, {"ip_requests_per_day": 31},
                        {"max_output_tokens": 1201}, {"api_key": "bad\nheader"},
                        {"extra": True}, {"global_requests_per_day": True}):
            with self.subTest(updates=updates):
                self.assertIsNone(self.service(dict(CONFIG, **updates)).config)

    def test_provider_payload_enforced_and_original_unchanged(self):
        service = self.service()
        payload = dict(PAYLOAD, model="bad", store=True, max_output_tokens=999999)
        before = copy.deepcopy(payload)
        self.assertEqual(service.attempt("a", "actor", payload, 0), RESPONSE)
        self.assertEqual(payload, before)
        self.assertEqual(self.calls[0]["model"], "gpt-6-luna")
        self.assertIs(self.calls[0]["store"], False)
        self.assertEqual(self.calls[0]["max_output_tokens"], 1200)
        self.assertNotIn("tools", self.calls[0])
        self.assertEqual(service.status("a")["remaining"], {"global_requests": 99, "session_requests": 19})

    def test_tools_rejected_without_charge(self):
        service = self.service()
        self.assertHTTP(400, lambda: service.attempt("a", "actor", dict(PAYLOAD, tools=[{"type": "web_search"}]), 0))
        self.assertEqual(service.status("a")["remaining"]["global_requests"], 100)

    def test_text_bytes_include_schema_and_exclude_data_url(self):
        plain = input_units(PAYLOAD, 0)
        image = copy.deepcopy(PAYLOAD)
        image["input"][0]["content"].append({"type": "input_image", "image_url": "data:image/jpeg;base64," + "A" * 100000, "detail": "low"})
        units = input_units(image, 1)
        self.assertGreaterEqual(units, plain + 32768)
        self.assertLess(units, plain + 34000)
        self.assertGreaterEqual(plain, len(json.dumps(PAYLOAD, ensure_ascii=False).encode()))

    def test_failure_charged_and_restart_persists(self):
        def failure(_):
            raise RuntimeError(CONFIG["api_key"])
        service = self.service(provider=failure)
        self.assertHTTP(502, lambda: service.attempt("a", "actor", PAYLOAD, 0))
        service.close()
        next_service = self.service()
        self.assertEqual(next_service.status("a")["remaining"], {"global_requests": 99, "session_requests": 19})

    def test_each_quota_and_unit_cap(self):
        for field in ("global_requests_per_day", "session_requests_per_day", "ip_requests_per_day"):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as temporary:
                service = ChatService(Path(temporary), config=dict(CONFIG, **{field: 1}), provider=lambda _: copy.deepcopy(RESPONSE))
                self.services.append(service)
                service.attempt("a", "actor", PAYLOAD, 0)
                workspace = "b" if field != "session_requests_per_day" else "a"
                actor = "other" if field != "ip_requests_per_day" else "actor"
                self.assertHTTP(429, lambda: service.attempt(workspace, actor, PAYLOAD, 0))
                service.close()
        for field in ("global_input_units_per_day", "global_output_tokens_per_day"):
            service = self.service(dict(CONFIG, **{field: 1}))
            self.assertHTTP(429, lambda: service.attempt("a", "actor", PAYLOAD, 0))
        self.assertEqual(self.calls, [])

    def test_usage_overrun_permanent_kill(self):
        response = copy.deepcopy(RESPONSE)
        response["usage"]["output_tokens"] = 1201
        service = self.service(provider=lambda _: response)
        self.assertHTTP(502, lambda: service.attempt("a", "actor", PAYLOAD, 0))
        self.assertFalse(service.status("a")["enabled"])
        service.close()
        next_service = self.service()
        self.assertFalse(next_service.status("b")["enabled"])
        self.assertHTTP(503, lambda: next_service.attempt("b", "other", PAYLOAD, 0))

    def test_nonblocking_concurrency_and_close_actual_drain(self):
        entered = threading.Barrier(3)
        release = threading.Event()
        failures = []
        def provider(_):
            entered.wait(timeout=3)
            release.wait(timeout=3)
            return copy.deepcopy(RESPONSE)
        service = self.service(provider=provider)
        def run(workspace):
            try:
                service.attempt(workspace, "actor", PAYLOAD, 0)
            except BaseException as error:
                failures.append(error)
        threads = [threading.Thread(target=run, args=(workspace,)) for workspace in ("a", "b")]
        for thread in threads:
            thread.start()
        try:
            entered.wait(timeout=3)
            self.assertHTTP(429, lambda: service.attempt("a", "actor", PAYLOAD, 0))
            self.assertHTTP(429, lambda: service.attempt("c", "actor", PAYLOAD, 0))
            self.assertFalse(service.close(timeout=0.01))
            self.assertFalse(service.status("a")["enabled"])
            self.assertHTTP(503, lambda: service.attempt("c", "actor", PAYLOAD, 0))
        finally:
            release.set()
            for thread in threads:
                thread.join(timeout=4)
        self.assertEqual(failures, [])
        self.assertTrue(service.close(timeout=1))
        self.assertEqual(service.status("c")["remaining"]["global_requests"], 98)

    def test_korean_day_boundary_and_expiration(self):
        service = self.service(dict(CONFIG, global_requests_per_day=1))
        with patch("clipworkbench.chat_service._day", return_value="2026-11-14"):
            service.attempt("a", "actor", PAYLOAD, 0)
            self.assertHTTP(429, lambda: service.attempt("b", "actor", PAYLOAD, 0))
        with patch("clipworkbench.chat_service._day", return_value="2026-11-15"):
            service.attempt("a", "actor", PAYLOAD, 0)
            self.assertEqual(service.status("a")["remaining"]["global_requests"], 0)
        with closing(sqlite3.connect(self.root / "ai-budget.sqlite3")) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(DISTINCT day) FROM quota").fetchone()[0], 1)


    def test_config_oversize_duplicates_missing_fields(self):
        path = self.root / "ai-config.json"
        for content in (json.dumps(CONFIG) + " " * 16384,
                        json.dumps(CONFIG)[:-1] + ',"model":"gpt-6-luna"}', '{}'):
            path.write_text(content)
            path.chmod(0o600)
            service = ChatService(self.root)
            self.services.append(service)
            self.assertIsNone(service.config)

    def test_invalid_input_rejected_without_charge(self):
        service = self.service()
        cases = [(dict(PAYLOAD, instructions="x" * 131073), 0, 413),
                 (dict(PAYLOAD, instructions=float("nan")), 0, 400),
                 (PAYLOAD, 1, 400), (PAYLOAD, True, 400)]
        for payload, image_count, status in cases:
            self.assertHTTP(status, lambda: service.attempt("a", "actor", payload, image_count))
        self.assertEqual(self.calls, [])
        self.assertEqual(service.status("a")["remaining"]["global_requests"], 100)

    def test_malformed_usage_and_input_overrun_kill(self):
        for usage in (None, {"input_tokens": 999999, "output_tokens": 1},
                      {"input_tokens": True, "output_tokens": 1},
                      {"input_tokens": 1, "output_tokens": -1}):
            with self.subTest(usage=usage), tempfile.TemporaryDirectory() as temporary:
                service = ChatService(Path(temporary), config=CONFIG, provider=lambda _: dict(RESPONSE, usage=usage))
                self.assertHTTP(502, lambda: service.attempt("a", "actor", PAYLOAD, 0))
                self.assertFalse(service.status("a")["enabled"])
                service.close()

    def test_timeout_is_charged_without_retry(self):
        calls = []
        def timeout(payload):
            calls.append(payload)
            raise TimeoutError("synthetic provider error")
        service = self.service(provider=timeout)
        self.assertHTTP(504, lambda: service.attempt("a", "actor", PAYLOAD, 0))
        self.assertEqual(len(calls), 1)
        self.assertEqual(service.status("a")["remaining"]["global_requests"], 99)

    def test_sqlite_atomic_reservation_across_instances(self):
        config = dict(CONFIG, global_requests_per_day=1)
        first, second = self.service(config), self.service(config)
        barrier = threading.Barrier(3)
        outcomes = []
        def run(service, name):
            barrier.wait()
            try:
                service.attempt(name, "actor", PAYLOAD, 0)
                outcomes.append(200)
            except HTTPException as exc:
                outcomes.append(exc.status_code)
        threads = [threading.Thread(target=run, args=(service, name)) for service, name in ((first, "a"), (second, "b"))]
        for thread in threads:
            thread.start()
        barrier.wait(timeout=3)
        for thread in threads:
            thread.join(timeout=3)
        self.assertEqual(sorted(outcomes), [200, 429])
        self.assertEqual(len(self.calls), 1)

    def test_actual_http_transport_contract_with_synthetic_stream(self):
        from clipworkbench.chat_service import ENDPOINT, MAX_RESPONSE_BYTES, _NoRedirect
        service = ChatService(self.root, config=CONFIG)
        self.services.append(service)
        timeouts = []
        class Response:
            status = 200
            def __init__(self, raw):
                self.stream = io.BytesIO(raw)
                self.fp = SimpleNamespace(raw=SimpleNamespace(_sock=SimpleNamespace(settimeout=timeouts.append)))
                self.closed = False
            def isclosed(self):
                return self.closed
            def read1(self, length):
                data = self.stream.read(length)
                if not data or self.stream.tell() == len(self.stream.getvalue()):
                    self.closed = True
                    self.fp = None  # http.client clears fp on content-length EOF.
                return data
            def __enter__(self):
                return self
            def __exit__(self, *args):
                self.stream.close()
        sent = []
        raw = json.dumps(RESPONSE).encode()
        def open_synthetic(req, timeout):
            sent.append((req, timeout))
            return Response(raw)
        with patch("clipworkbench.chat_service.request.build_opener", return_value=SimpleNamespace(open=open_synthetic)) as build:
            self.assertEqual(service.attempt("a", "actor", PAYLOAD, 0), RESPONSE)
            req, timeout = sent[0]
            self.assertEqual(req.full_url, ENDPOINT)
            self.assertEqual(req.method, "POST")
            self.assertEqual(timeout, 60)
            self.assertIs(json.loads(req.data)["store"], False)
            self.assertEqual(build.call_args.args[0].proxies, {})
            self.assertIsInstance(build.call_args.args[1], _NoRedirect)
            self.assertTrue(all(0 < value <= 60 for value in timeouts))
            raw = b"x" * (MAX_RESPONSE_BYTES + 1)
            self.assertHTTP(502, lambda: service.attempt("a", "actor", PAYLOAD, 0))
            raw = b'{"usage": NaN}'
            self.assertHTTP(502, lambda: service.attempt("a", "actor", PAYLOAD, 0))
        self.assertEqual(len(sent), 3)
        with self.assertRaises(error.HTTPError) as caught:
            _NoRedirect().redirect_request(request.Request(ENDPOINT), io.BytesIO(), 302, "redirect", HTTPMessage(), "https://example.invalid")
        caught.exception.close()


    def test_httpresponse_content_length_eof_real_local_socket(self):
        # A Unix socketpair exercises stdlib HTTPResponse, not external networking.
        service = ChatService(self.root, config=CONFIG)
        self.services.append(service)
        raw = json.dumps(RESPONSE).encode()
        client, peer = socket.socketpair()
        try:
            peer.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(raw)).encode() + b"\r\n\r\n" + raw)
            response = HTTPResponse(client)
            response.begin()
            with patch("clipworkbench.chat_service.request.build_opener", return_value=SimpleNamespace(open=lambda *args, **kwargs: response)):
                self.assertEqual(service.attempt("a", "actor", PAYLOAD, 0), RESPONSE)
        finally:
            client.close()
            peer.close()

    def test_workspace_admission_one_before_global_ceiling(self):
        entered, release = threading.Event(), threading.Event()
        def provider(_):
            entered.set()
            release.wait(timeout=3)
            return copy.deepcopy(RESPONSE)
        service = self.service(provider=provider)
        thread = threading.Thread(target=lambda: service.attempt("a", "actor", PAYLOAD, 0))
        thread.start()
        try:
            self.assertTrue(entered.wait(timeout=3))
            self.assertHTTP(429, lambda: service.attempt("a", "actor", PAYLOAD, 0))
            self.assertEqual(service.status("a")["remaining"]["global_requests"], 99)
        finally:
            release.set()
            thread.join(timeout=3)
        self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()

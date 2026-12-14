"""Private, stdlib-only, one-shot Gemini transport worker.

Launched by tts_service with isolated Python. Credentials and request data arrive
only on stdin. stdout is either a bounded complete response or empty on failure;
never print exceptions. The supervising process kills AND reaps this worker on
its absolute deadline, including DNS, connect, TLS and status/header reads.
"""
from __future__ import annotations

import json
import sys
from urllib import error, request

MAX_RESPONSE_BYTES = 12 * 1024 * 1024
MAX_INPUT_BYTES = 65536


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise error.HTTPError(req.full_url, code, "redirect refused", headers, fp)


def _exchange(endpoint, api_key, payload, maximum, timeout):
    """Exactly one HTTP request. Socket timeout is only a secondary safety cap."""
    req = request.Request(endpoint, data=json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8"), method="POST", headers={"x-goog-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json", "Accept-Encoding": "identity"})
    opener = request.build_opener(request.ProxyHandler({}), _NoRedirect())
    try:
        response = opener.open(req, timeout=timeout)
    except error.HTTPError as exc:
        exc.close()
        raise ValueError("provider HTTP failure") from None
    with response:
        if response.status != 200:
            raise ValueError("unexpected provider status")
        raw = bytearray()
        while len(raw) <= maximum:
            if response.isclosed():
                break
            chunk = response.read1(min(8192, maximum + 1 - len(raw)))
            if not chunk:
                break
            raw.extend(chunk)
        if len(raw) > maximum:
            raise ValueError("provider response too large")
    return raw


def main():
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
        if len(raw) > MAX_INPUT_BYTES:
            return 1
        message = json.loads(raw)
        maximum = message["maximum"]
        timeout = message["timeout"]
        if (type(maximum) is not int or not 1 <= maximum <= MAX_RESPONSE_BYTES
                or type(timeout) not in (int, float) or not 0 < timeout <= 60):
            return 1
        response = _exchange(message["endpoint"], message["api_key"], message["payload"], maximum, timeout)
        sys.stdout.buffer.write(response)
        sys.stdout.buffer.flush()
        return 0
    except Exception:
        # URL, key, script, TLS details and provider body must never reach logs.
        return 1


if __name__ == "__main__":
    sys.exit(main())

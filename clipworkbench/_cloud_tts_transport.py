"""One-shot private Google Cloud TTS worker, invoked with Python -I -B.

Only bounded stdin carries credentials. stdout contains audioContent only, and
all errors are silent. The parent kills/reaps this process at its absolute
60-second deadline, including key signing, DNS, connect, TLS, headers and body.

Google documents direct RS256 service-account JWT authorization at
https://developers.google.com/identity/protocols/oauth2/service-account#jwt-auth
The official Cloud TTS clients specify the audience used below and support JWT
access. No OAuth exchange, ADC discovery, token cache, retry or fallback occurs.
"""
from __future__ import annotations

import base64
import json
import math
from pathlib import Path
import sys
import time
from urllib import error, request

# -I excludes the script directory; restore only the trusted sibling source
# directory, never CWD, PYTHONPATH, user-site or a config-supplied path.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from google_cloud_tts import MAX_INPUT_BYTES, MAX_RESPONSE_BYTES, _config_shape, _json_object, _load_private_key
else:
    from .google_cloud_tts import MAX_INPUT_BYTES, MAX_RESPONSE_BYTES, _config_shape, _json_object, _load_private_key

ENDPOINT = 'https://texttospeech.googleapis.com/v1/text:synthesize'
AUDIENCE = 'https://texttospeech.googleapis.com/'


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise error.HTTPError(req.full_url, code, 'redirect refused', headers, fp)


def _signed_jwt(config):
    """Official service-account RS256 JWT bearer; never returned to parent."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    key = _load_private_key(config)
    now = int(time.time())
    header = {'alg': 'RS256', 'typ': 'JWT', 'kid': config['private_key_id']}
    claims = {'iss': config['client_email'], 'sub': config['client_email'],
              'aud': AUDIENCE, 'iat': now, 'exp': now + 3600}
    def encode(value):
        return base64.urlsafe_b64encode(value).rstrip(b'=')
    signing_input = b'.'.join(encode(json.dumps(part, separators=(',', ':'), allow_nan=False).encode('utf-8'))
                              for part in (header, claims))
    signature = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return (signing_input + b'.' + encode(signature)).decode('ascii')


def _exchange(config, payload, timeout):
    """Exactly one fixed-endpoint HTTPS POST, including signing; no retry."""
    try:
        if _config_shape(config) is None or type(payload) is not dict:
            raise ValueError('invalid provider input')
        deadline = time.monotonic() + timeout
        authorization = _signed_jwt(config)
        data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
        if len(data) > MAX_INPUT_BYTES:
            raise ValueError('provider request too large')
        req = request.Request(ENDPOINT, data=data, method='POST', headers={
            'Authorization': 'Bearer ' + authorization,
            'Content-Type': 'application/json', 'Accept': 'application/json',
            'Accept-Encoding': 'identity',
        })
        opener = request.build_opener(request.ProxyHandler({}), _NoRedirect())
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('provider deadline')
        try:
            response = opener.open(req, timeout=remaining)
        except error.HTTPError as exc:
            exc.close()
            raise ValueError('provider transport failure') from None
        with response:
            if response.status != 200:
                raise ValueError('provider transport failure')
            raw = bytearray()
            while len(raw) <= MAX_RESPONSE_BYTES:
                if time.monotonic() >= deadline:
                    raise TimeoutError('provider deadline')
                if response.isclosed():
                    break
                chunk = response.read1(min(8192, MAX_RESPONSE_BYTES + 1 - len(raw)))
                if not chunk:
                    break
                raw.extend(chunk)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ValueError('provider response too large')
        parsed = _json_object(raw)
        audio = parsed.get('audioContent')
        if type(audio) is not str or not audio:
            raise ValueError('invalid provider response')
        # Do not relay unexpected success metadata, error bodies or token-like
        # fields through stdout. The caller validates actual base64/WAV bytes.
        result = json.dumps({'audioContent': audio}, ensure_ascii=True, allow_nan=False,
                            separators=(',', ':')).encode('ascii')
        if len(result) > MAX_RESPONSE_BYTES:
            raise ValueError('provider response too large')
        return result
    except Exception:
        raise ValueError('provider transport failure') from None


def main():
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
        if len(raw) > MAX_INPUT_BYTES:
            return 1
        message = _json_object(raw)
        if set(message) != {'config', 'payload', 'timeout'}:
            return 1
        timeout = message['timeout']
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 60:
            return 1
        response = _exchange(message['config'], message['payload'], timeout)
        if len(response) > MAX_RESPONSE_BYTES:
            return 1
        sys.stdout.buffer.write(response)
        sys.stdout.buffer.flush()
        return 0
    except Exception:
        # No tracebacks, URLs, account identifiers, keys, JWTs or script text.
        return 1


if __name__ == '__main__':
    sys.exit(main())

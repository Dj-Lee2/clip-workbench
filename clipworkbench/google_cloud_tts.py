"""Private service-account configuration and supervised Cloud TTS transport.

No files, ADC, environment credentials, token caches or network are consulted by
this module. The caller owns private config-file permissions, quota reservation,
voice admission and audio validation. Never include the returned config in a
public status response: *every* field is private account metadata.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import quote

MAX_INPUT_BYTES = 65536
MAX_RESPONSE_BYTES = 12 * 1024 * 1024
WORKER_PATH = Path(__file__).with_name('_cloud_tts_transport.py')
_REQUIRED = frozenset({
    'type', 'project_id', 'private_key_id', 'private_key', 'client_email',
    'client_id', 'auth_uri', 'token_uri', 'auth_provider_x509_cert_url',
    'client_x509_cert_url',
})


def _config_shape(value) -> dict | None:
    """Bounded structural check; expensive key parsing happens in the worker."""
    if type(value) is not dict or not _REQUIRED <= value.keys():
        return None
    if value.keys() - (_REQUIRED | {'universe_domain'}):
        return None
    for name, item in value.items():
        if type(item) is not str or not item or len(item) > (8192 if name == 'private_key' else 1024):
            return None
    if (value['type'] != 'service_account'
            or value['auth_uri'] != 'https://accounts.google.com/o/oauth2/auth'
            or value['token_uri'] != 'https://oauth2.googleapis.com/token'
            or value['auth_provider_x509_cert_url'] != 'https://www.googleapis.com/oauth2/v1/certs'
            or value.get('universe_domain', 'googleapis.com') != 'googleapis.com'):
        return None
    if (not re.fullmatch(r'[a-z][a-z0-9-]{4,61}[a-z0-9]', value['project_id'])
            or not re.fullmatch(r'[0-9a-f]{40}', value['private_key_id'])
            or not re.fullmatch(r'[0-9]{1,32}', value['client_id'])
            or not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,126}@(?:[a-z0-9][a-z0-9-]{0,62}\.iam|developer)\.gserviceaccount\.com', value['client_email'])):
        return None
    cert_base = 'https://www.googleapis.com/robot/v1/metadata/x509/'
    if value['client_x509_cert_url'] not in (
            cert_base + quote(value['client_email'], safe=''), cert_base + value['client_email']):
        return None
    if not re.fullmatch(r'-----BE' + r'GIN PRIVATE KEY-----\r?\n[A-Za-z0-9+/=\r\n]+-----END PRIVATE KEY-----\r?\n?', value['private_key']):
        return None
    return dict(value)


def _load_private_key(config):
    # Lazy import: Gemini and the rest of the app still work if an operator has
    # not installed the optional Cloud transport dependency yet. No weak-RSA,
    # encrypted-key prompts, custom algorithms or skipped RSA validation.
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = serialization.load_pem_private_key(config['private_key'].encode('ascii'), password=None)
    if not isinstance(key, rsa.RSAPrivateKey) or not 2048 <= key.key_size <= 4096:
        raise ValueError('invalid provider configuration')
    return key


def validate_config(value) -> dict | None:
    """Return a private copy of a valid downloaded service account, else None.

    Offline only. Missing cryptography, malformed/non-RSA/encrypted keys and
    nonstandard endpoints fail closed. This is not proof of live IAM/API access.
    """
    config = _config_shape(value)
    if config is None:
        return None
    try:
        _load_private_key(config)
    except Exception:
        return None
    return config


def _json_object(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('invalid provider response')
            result[key] = value
        return result
    def constant(_):
        raise ValueError('invalid provider response')
    value = json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)
    if type(value) is not dict:
        raise ValueError('invalid provider response')
    return value


def synthesize(config, payload, timeout: float = 60) -> dict:
    """One isolated auth+synthesis attempt; return parsed JSON or generic error.

    timeout is an absolute wall-clock budget in (0, 60], not a socket inactivity
    timeout. Both RSA parsing/signing and all DNS/TLS/HTTP work run in the child.
    There is no retry, credential discovery, OAuth exchange or fallback.
    """
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 60:
        raise ValueError('invalid provider timeout')
    deadline = time.monotonic() + timeout
    config = _config_shape(config)
    if config is None or type(payload) is not dict:
        raise ValueError('invalid provider input')
    try:
        message = json.dumps({'config': config, 'payload': payload, 'timeout': timeout},
                             ensure_ascii=False, allow_nan=False).encode('utf-8')
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ValueError('invalid provider input') from None
    if len(message) > MAX_INPUT_BYTES:
        raise ValueError('provider request too large')
    if time.monotonic() >= deadline:
        raise TimeoutError('provider deadline')
    try:
        process = subprocess.Popen(
            [sys.executable, '-I', '-B', str(WORKER_PATH)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={}, close_fds=True,
        )
    except (OSError, ValueError):
        raise ValueError('provider transport failure') from None
    try:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('provider deadline')
        raw, _ = process.communicate(message, timeout=remaining)
        if process.returncode != 0 or len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError('provider transport failure')
    except subprocess.TimeoutExpired:
        raise TimeoutError('provider deadline') from None
    except TimeoutError:
        raise TimeoutError('provider deadline') from None
    except OSError:
        raise ValueError('provider transport failure') from None
    finally:
        # Reap before the caller can release its paid-request lease, including
        # BaseException/cancellation. No thread/future survives the deadline.
        try:
            if process.poll() is None:
                process.kill()
            process.wait()
        finally:
            if process.stdin is not None:
                process.stdin.close()
            if process.stdout is not None:
                process.stdout.close()
    try:
        result = _json_object(raw)
        if set(result) != {'audioContent'} or type(result['audioContent']) is not str or not result['audioContent']:
            raise ValueError('invalid provider response')
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ValueError('provider transport failure') from None
    if time.monotonic() >= deadline:
        raise TimeoutError('provider deadline')
    return result

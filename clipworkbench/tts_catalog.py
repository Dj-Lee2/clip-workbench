"""Validated, offline Google stock voice snapshots; never a public API proxy."""
from __future__ import annotations

import json
from pathlib import Path
import re
from types import MappingProxyType

CATALOG_DIR = Path(__file__).with_name('data')
MODEL = 'gemini-3.8-flash-tts'
LEGACY_VOICES = frozenset(('Achernar', 'Achird', 'Algenib', 'Algieba', 'Alnilam', 'Aoede', 'Autonoe', 'Callirrhoe', 'Charon', 'Despina', 'Enceladus', 'Erinome', 'Fenrir', 'Gacrux', 'Iapetus', 'Kore', 'Laomedeia', 'Leda', 'Orus', 'Puck', 'Pulcherrima', 'Rasalgethi', 'Sadachbia', 'Sadaltager', 'Schedar', 'Sulafat', 'Umbriel', 'Vindemiatrix', 'Zephyr', 'Zubenelgenubi'))
CLOUD_FAMILIES = frozenset(('Chirp3-HD', 'Chirp-HD', 'Neural2', 'Wavenet', 'Standard', 'Studio', 'Polyglot', 'News', 'Casual'))
FIELDS = frozenset(('id', 'name', 'provider', 'family', 'language_code', 'gender', 'description', 'model'))


def valid_voice_syntax(value):
    return isinstance(value, str) and len(value) <= 128 and re.fullmatch(r'(?:[A-Z][A-Za-z]+|[a-z]{2,3}-[a-z0-9]{2,3}-[a-z0-9-]+|gcloud:[a-z]{2,3}-[A-Za-z0-9]{2,3}-[A-Za-z0-9-]+)', value) is not None


def validate_catalog(value, provider):
    """Reject a whole malformed snapshot rather than admitting a partial list."""
    if (provider not in ('gemini', 'google_cloud') or type(value) is not dict
            or set(value) != {'schema_version', 'updated_at', 'source', 'count', 'voices'}
            or type(value['schema_version']) is not int or value['schema_version'] != 1
            or type(value['updated_at']) is not str or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value['updated_at'])
            or value['source'] != ('GET /v1beta/voices?type=prebuilt' if provider == 'gemini' else 'GET https://texttospeech.googleapis.com/v1/voices')
            or type(value['count']) is not int or not 1 <= value['count'] <= 10000
            or type(value['voices']) is not list or len(value['voices']) != value['count']):
        raise ValueError('invalid voice catalog')
    seen = set(); rows = []
    for item in value['voices']:
        if (type(item) is not dict or set(item) != FIELDS
                or any(type(v) is not str or not v or len(v) > 1024 or any(ord(c) < 32 for c in v) for v in item.values())
                or not valid_voice_syntax(item['id']) or item['id'] in seen
                or item['provider'] != provider
                or not re.fullmatch(r'[a-z]{2,3}-[A-Z0-9]{2,3}', item['language_code'])
                or item['gender'] not in ('female', 'male', 'neutral')):
            raise ValueError('invalid voice catalog record')
        if provider == 'gemini':
            if item['model'] != MODEL:
                raise ValueError('invalid Gemini model')
            if item['family'] == 'Gemini prebuilt':
                if item['id'] not in LEGACY_VOICES or item['id'] != item['name']:
                    raise ValueError('invalid prebuilt voice')
            elif (item['family'] != 'Gemini extended'
                  or not re.fullmatch(re.escape(item['language_code'].lower()) + r'-[a-z0-9]+(?:-[a-z0-9]+)*', item['id'])):
                raise ValueError('invalid extended voice')
        elif (item['family'] not in CLOUD_FAMILIES or item['model'] != item['family']
              or item['id'] != 'gcloud:' + item['name']
              or not re.fullmatch('(?i:' + re.escape(item['language_code']) + ')-' + re.escape(item['family']) + r'-[A-Za-z0-9]+', item['name'])):
            raise ValueError('invalid Cloud stock voice')
        seen.add(item['id']); rows.append(dict(item))
    return rows


def _load(filename, provider):
    try:
        path = CATALOG_DIR / filename
        if path.is_symlink() or path.stat().st_size > 4 * 1024 * 1024:
            raise ValueError('invalid catalog file')
        from .chat_service import _json
        value = _json(path.read_bytes())
        return validate_catalog(value, provider), value['updated_at']
    except (OSError, ValueError, TypeError, RecursionError):
        return [], None


GEMINI_VOICES, GEMINI_UPDATED = _load('gemini-voices.json', 'gemini')
CLOUD_VOICES, CLOUD_UPDATED = _load('google-cloud-voices.json', 'google_cloud')
# Original saved narration remains usable even if a deployment loses its bundle.
# Missing catalogs are reported explicitly; no invented extended/Cloud voices.
if not GEMINI_VOICES:
    GEMINI_VOICES = [dict(id=v, name=v, provider='gemini', family='Gemini prebuilt',
                          language_code='en-US', gender='neutral',
                          description='기존 음성 (전체 카탈로그를 불러오지 못했습니다.)', model=MODEL)
                      for v in ('Despina', 'Algieba', 'Kore')]
VOICES = MappingProxyType({v['id']: MappingProxyType(v) for v in (*GEMINI_VOICES, *CLOUD_VOICES)})
CATALOG_UPDATED = min(GEMINI_UPDATED, CLOUD_UPDATED) if GEMINI_UPDATED and CLOUD_UPDATED else GEMINI_UPDATED or CLOUD_UPDATED
CATALOG_SCOPE = ('공개 Gemini 사전 제작·확장 음성과 Google Cloud 단일 화자 기본 음성. '
                 'Cloud의 공통 Gemini 30개는 Gemini 항목으로 중복 제거했습니다. '
                 '사용자 제작·복제·다중 화자 음성은 제외하며 미리듣기 예시 3개와 전체 목록은 별개입니다.')

"""Strict cookie-bound routes for saved Gemini narration."""
from __future__ import annotations

import hashlib
import hmac

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool

from .chat import actor_hash, body_as
from .tts_service import canonical_script
from .tts_catalog import VOICES


class TTSRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    request_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    script: str = Field(min_length=1, max_length=600)
    voice_id: str = Field(min_length=1, max_length=128)
    tempo: float
    consent: bool

    @field_validator("voice_id")
    @classmethod
    def voice_value(cls, value):
        if value not in VOICES:
            raise ValueError("unknown voice")
        return value

    @field_validator("script")
    @classmethod
    def script_value(cls, value):
        return canonical_script(value)

    @field_validator("tempo", mode="before")
    @classmethod
    def tempo_value(cls, value):
        if type(value) not in (int, float) or value not in (0.9, 1, 1.1, 1.2):
            raise ValueError("unsupported tempo")
        return float(value)

    @field_validator("consent")
    @classmethod
    def consent_value(cls, value):
        if value is not True:
            raise ValueError("consent required")
        return value


def install_tts(app, service, *, workspace_id, actor_key):
    app.state.tts_service = service
    # Domain-separate the stable web signing key without exposing raw IPs.
    key = hmac.new(actor_key, b"tts-network-key", hashlib.sha256).digest()

    @app.get("/api/tts/status")
    def status():
        return service.status()

    @app.get("/api/tts/requests/{request_id}")
    def get_request(request_id: str):
        return service.get(workspace_id, request_id)

    @app.post("/api/tts/requests")
    async def create_request(request: Request):
        body = await body_as(request, TTSRequest)
        record = await run_in_threadpool(service.attempt, workspace_id,
                                        actor_hash(request.scope.get("client"), key), body.model_dump())
        return JSONResponse(record, status_code=202 if record["status"] == "pending" else 200)

    @app.get("/api/tts/audio/{audio_id}")
    def audio(audio_id: str):
        _, data, _, _ = service.audio(workspace_id, audio_id)
        # Bounded whole response deliberately ignores Range; no file-path race or
        # unbounded multi-range expansion, and native players can read the WAV.
        # LocalBoundary and WebApp apply no-store/nosniff to every API response.
        return Response(data, media_type="audio/wav", headers={
                        "Content-Disposition": "inline; filename=\"narration.wav\""})

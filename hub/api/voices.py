"""(88.2) «Свой голос»: the person's own voices - made of a recording with their consent, listened to, deleted
(hub/voices.py)."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from common.i18n import tr

from ..auth import Client
from ..voices import CONSENT, READ_THIS, VoiceError
from .deps import require_client

router = APIRouter(prefix="/v1/voices")


class NewVoice(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    name: str = Field(min_length=1, max_length=40)
    consent: bool = False


def _refused(exc: VoiceError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


@router.get("")
async def all_of(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return {"voices": await request.app.state.voices.all(), "consent": tr(CONSENT), "read": tr(READ_THIS)}


@router.post("", status_code=201)
async def add(body: NewVoice, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.voices.add(body.path, body.name, body.consent)
    except VoiceError as exc:
        raise _refused(exc) from exc
    except Exception as exc:  # ffmpeg failed: said in words
        raise HTTPException(status_code=502, detail=str(exc)[:300]) from exc


@router.delete("/{voice_id}")
async def remove(voice_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.voices.remove(voice_id)
    except VoiceError as exc:
        raise _refused(exc) from exc


@router.get("/{voice_id}/clip")
async def clip(voice_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> Response:
    try:
        path = request.app.state.voices.clip(voice_id)
    except VoiceError as exc:
        raise _refused(exc) from exc
    return Response(await asyncio.to_thread(path.read_bytes), media_type="audio/wav")

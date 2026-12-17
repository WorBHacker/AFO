"""(74.2) /v1/speech - reading aloud (hub/speech.py): a reading begun, stopped, its pieces as they are ready; (74.8)
the reader's voice. Only the window."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from common.i18n import tr

from .. import speech
from ..auth import Client
from .llama import require_app

router = APIRouter(prefix="/v1/speech")


class Reading(BaseModel):
    text: str
    voice: str = ""
    conversation_id: str = ""


class Voice(BaseModel):
    voice: str = ""


@router.post("", status_code=201)
async def start(request: Request, body: Reading, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        return await request.app.state.speech.start(body.text, voice=body.voice, conversation_id=body.conversation_id)
    except speech.SpeechError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@router.get("/settings")
async def settings(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    return await request.app.state.db.acall(speech.shown)


@router.put("/settings")
async def set_settings(request: Request, body: Voice, client: Annotated[Client, Depends(require_app)]) -> dict:
    def put(conn):
        speech.save(conn, voice=body.voice)
        return speech.shown(conn)

    try:
        found = await request.app.state.db.acall(put)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await request.app.state.bus.publish("speech.settings", found, persist=False)
    return found


@router.post("/{reading}/cancel")
async def cancel(request: Request, reading: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    return {"stopped": await request.app.state.speech.stop(reading)}


@router.get("/{reading}/pieces/{n}")
async def piece(
    request: Request, reading: str, n: int, client: Annotated[Client, Depends(require_app)]
) -> FileResponse:
    path = request.app.state.speech.piece(reading, n)
    if path is None:
        raise HTTPException(status_code=404, detail=tr("нет такого куска"))
    return FileResponse(path, media_type="audio/wav")

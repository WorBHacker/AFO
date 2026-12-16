"""/v1/sound - the sound added to a film (stage 53; hub/sound.py): the engine and its parts. The desktop app's.

GET / - the engine's build and whether it is here, the parts (voice, music, effects, listener, words: ready, loading -
how far, missing - its size), each with its `models` the same way (64.1), the voices; POST /parts/<id> - «Скачать»: the
engine the first time, and the model, in the background; POST /parts/<id>/stop - the download stopped, what came
stays; DELETE /parts/<id> - the model gone from the disk. <id> - a model's, or a part's: its first model then.
Event: sound.changed (the same as GET /).

(«Стабилизация», portion 5) The Studio's «Аудио» - pieces of sound of their own (hub/sound_pieces.py): GET /pieces -
the latest, the newest first; POST /pieces {kind, words, voice, seconds, model} - one into the queue; POST
/pieces/<id>/cancel - ✕; DELETE /pieces/<id> - gone for good, its file too; GET /pieces/<id>/file - its WAV. Event:
sound.piece {piece} - one asked for, going on, done, failed, removed (status «removed»). («Доделки» П11) A piece's
`waits` - "chat" while it waits for a local chat's answer to end, before the models are unloaded.

(68.2) POST /transcribe {data (a WAV, base64), language} - the words of a recording the person made: {text,
language, model}; text '' - nothing heard. The window's alone: a recording of the person is not another program's
to send. On the processor; the recording is not kept. (68.6) No language asked - the dictation's (below), else the
window's; the person's own words are written their way.

(68.6) GET /dictation - the dictation's language ('' - the window's) and the person's own words {heard, written}, and
the languages to choose, each with the part that hears it; PUT /dictation {language?, words?} - changed (the words
whole), checked first: 422 with the words why. The window's alone (hub/dictation.py).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from common.i18n import tr

from .. import dictation, hf
from .. import sound as s
from .. import sound_pieces as sp
from ..auth import Client
from ..gpu_card import STUDIO, ask_as
from .enhance import Agreed
from .llama import require_app

router = APIRouter(prefix="/v1/sound")


def _sound(request: Request) -> s.Sound:
    return request.app.state.sound


def _pieces(request: Request) -> sp.Pieces:
    return request.app.state.pieces


class Piece(BaseModel):
    kind: Literal["voice", "music", "effect"]
    words: str = Field(min_length=1, max_length=sp.WORDS)
    voice: str = Field(default="", max_length=40)
    seconds: float | None = None
    model: str = Field(default="", max_length=60)  # (64.1) which model makes it; '' - the first that is here


@router.get("/pieces")
async def pieces(request: Request, client: Annotated[Client, Depends(require_app)], limit: int = 50) -> dict:
    found = await request.app.state.db.acall(lambda conn: sp.pieces(conn, max(1, min(limit, 200))))
    return {"pieces": [_pieces(request).shown(p) for p in found]}  # («доделки» П11) with what one waits for


@router.post("/pieces")
async def make_piece(request: Request, body: Piece, client: Annotated[Client, Depends(require_app)]) -> dict:
    ask_as(STUDIO)  # the person's, in the Studio
    try:
        return {"piece": await _pieces(request).make(body.model_dump(), client.name)}
    except sp.PieceError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@router.post("/pieces/{piece_id}/cancel")
async def cancel_piece(request: Request, piece_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        return {"piece": await _pieces(request).cancel(piece_id)}
    except sp.PieceError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@router.delete("/pieces/{piece_id}")
async def remove_piece(request: Request, piece_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        await _pieces(request).remove(piece_id)
    except sp.PieceError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    return {"removed": piece_id}


@router.get("/pieces/{piece_id}/file")
async def piece_file(request: Request, piece_id: str, client: Annotated[Client, Depends(require_app)]):
    found = await request.app.state.db.acall(lambda conn: sp.piece(conn, piece_id))
    path = _pieces(request).file(found) if found is not None else None
    if path is None:
        raise HTTPException(status_code=404, detail=tr("нет такого звука"))
    return FileResponse(path, media_type="audio/wav")


def _refusal(exc: s.SoundError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


class Recording(BaseModel):
    data: str = Field(max_length=8 * 1024 * 1024)  # base64 of a WAV: two minutes of 16 kHz mono and room to spare
    language: str = Field(default="", max_length=8)  # a code of common/tongues.py; '' - the window's


@router.post("/transcribe")
async def transcribe(request: Request, body: Recording, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        data = base64.b64decode(body.data, validate=True)
    except binascii.Error, ValueError:
        raise HTTPException(status_code=422, detail=tr("запись пришла повреждённой")) from None
    kept = await request.app.state.db.acall(dictation.saved)  # (68.6) the person's language and own words
    try:
        return await _sound(request).transcribe(data, asyncio.Event(), body.language or kept["language"],
                                                kept["words"])  # fmt: skip
    except s.SoundError as exc:
        raise _refusal(exc) from exc


class OwnWord(BaseModel):
    heard: str = Field(max_length=1000)  # the hub's own limit is said in words (common/own_words.py)
    written: str = Field(max_length=1000)


class Dictating(BaseModel):
    language: str | None = Field(default=None, max_length=8)  # a code of common/tongues.py; '' - the window's
    words: list[OwnWord] | None = Field(default=None, max_length=5000)


@router.get("/dictation")
async def dictation_state(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    return await request.app.state.db.acall(dictation.shown)


@router.put("/dictation")
async def set_dictation(request: Request, body: Dictating, client: Annotated[Client, Depends(require_app)]) -> dict:
    words = None if body.words is None else [w.model_dump() for w in body.words]

    def put(conn):
        dictation.save(conn, language=body.language, words=words)
        return dictation.shown(conn)

    try:
        return await request.app.state.db.acall(put)
    except ValueError as exc:  # a language not heard, a word wrong: its words
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("")
async def state(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    return await _sound(request).state()


@router.post("/parts/{part}")
async def install(request: Request, part: str, client: Annotated[Client, Depends(require_app)],
                  body: Agreed | None = None) -> dict:  # fmt: skip
    try:
        return await _sound(request).install(part, agreed=bool(body and body.licence_ok))
    except hf.NotForWork as exc:  # (62) the window asks the person and sends it again with `licence_ok`
        raise HTTPException(status_code=409, detail=exc.detail()) from exc
    except s.SoundError as exc:
        raise _refusal(exc) from exc


@router.post("/parts/{part}/stop")
async def stop(request: Request, part: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        return await _sound(request).stop(part)
    except s.SoundError as exc:
        raise _refusal(exc) from exc


@router.delete("/parts/{part}")
async def remove(request: Request, part: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    needed = await request.app.state.db.acall(lambda conn: sp.needs(conn, part))  # a piece waits for it (С5)
    try:
        return await _sound(request).remove(part, needed=needed)
    except s.SoundError as exc:
        raise _refusal(exc) from exc

"""(87.2) «Перевести ролик»: a person's own video given subtitles and a voice in another language (hub/dubbing.py)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..auth import Client
from ..dubbing import DubError
from .deps import require_client

router = APIRouter(prefix="/v1/dubs")


class NewDub(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    language: str = Field(min_length=2, max_length=12)
    mode: Literal["subtitles", "voice"] = "subtitles"
    voice: str = Field("", max_length=200)
    model_id: str = Field(min_length=1, max_length=200)


class Line(BaseModel):
    number: int = Field(ge=0)
    text: str = Field(max_length=500)


class Lines(BaseModel):
    lines: list[Line] = Field(max_length=5000)


def _refused(exc: DubError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


@router.get("")
async def all_of(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return {"dubs": await request.app.state.dubs.all()}


@router.post("", status_code=201)
async def make(body: NewDub, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.dubs.make(body.path, body.language, mode=body.mode, voice=body.voice,
                                                 model_id=body.model_id)  # fmt: skip
    except DubError as exc:
        raise _refused(exc) from exc


@router.get("/{dub_id}")
async def one(dub_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.dubs.get(dub_id)
    except DubError as exc:
        raise _refused(exc) from exc


@router.put("/{dub_id}/lines")
async def set_lines(dub_id: str, body: Lines, request: Request,
                    client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    try:
        return await request.app.state.dubs.set_lines(dub_id, [line.model_dump() for line in body.lines])
    except DubError as exc:
        raise _refused(exc) from exc


@router.post("/{dub_id}/start", status_code=202)
async def start(dub_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        await request.app.state.dubs.start(dub_id)
    except DubError as exc:
        raise _refused(exc) from exc
    return {"making": True}


@router.post("/{dub_id}/stop")
async def stop(dub_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    await request.app.state.dubs.stop(dub_id)
    return {"stopped": True}


@router.delete("/{dub_id}")
async def remove(dub_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    await request.app.state.dubs.remove(dub_id)
    return {"removed": True}

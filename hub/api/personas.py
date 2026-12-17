"""(90.1) «Персонажи»: characters with a nature, a greeting, a voice, a portrait and their own memory; a card of the
common format read and shown before it is kept; a new chat with one (hub/personas.py)."""

from __future__ import annotations

import asyncio
import base64
import binascii
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from common.i18n import tr

from .. import personas as ps
from ..auth import Client
from .deps import require_client

router = APIRouter(prefix="/v1/personas")


class PersonaFields(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    nature: str | None = Field(default=None, max_length=ps.NATURE_CHARS)
    greeting: str | None = Field(default=None, max_length=2000)
    voice: str | None = Field(default=None, max_length=80)
    remember: bool | None = None


class Picture(BaseModel):
    data: str = Field(min_length=8, max_length=20_000_000)  # base64


class Card(BaseModel):
    name: str = Field("", max_length=300)
    data: str = Field(min_length=8, max_length=20_000_000)  # base64 of the PNG or the JSON


def _refused(exc: ps.PersonaError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


def _bytes(data: str) -> bytes:
    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail="not base64") from exc


@router.get("")
async def all_of(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return {"personas": await request.app.state.personas.all(), "cloud_note": tr(ps.CLOUD_NOTE)}


@router.post("", status_code=201)
async def make(body: PersonaFields, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.personas.save(None, body.model_dump())
    except ps.PersonaError as exc:
        raise _refused(exc) from exc


@router.post("/import/preview")
async def import_preview(body: Card, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """(90.6) What the card would make - whole, before it is kept."""
    try:
        return ps.preview(_bytes(body.data), body.name)
    except ps.PersonaError as exc:
        raise _refused(exc) from exc


@router.post("/import", status_code=201)
async def import_card(body: Card, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    data = _bytes(body.data)
    try:
        seen = ps.preview(data, body.name)
        made = await request.app.state.personas.save(None, {k: seen[k] for k in ("name", "nature", "greeting")})
        if seen["portrait"]:
            await request.app.state.personas.set_portrait(made["id"], data)
        return await request.app.state.personas.one(made["id"])
    except ps.PersonaError as exc:
        raise _refused(exc) from exc


@router.get("/{persona_id}")
async def one(persona_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.personas.one(persona_id)
    except ps.PersonaError as exc:
        raise _refused(exc) from exc


@router.put("/{persona_id}")
async def change(persona_id: str, body: PersonaFields, request: Request,
                 client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    try:
        await request.app.state.personas.one(persona_id)
        return await request.app.state.personas.save(persona_id, body.model_dump())
    except ps.PersonaError as exc:
        raise _refused(exc) from exc


@router.delete("/{persona_id}")
async def remove(persona_id: str, request: Request, client: Annotated[Client, Depends(require_client)],
                 memory: bool = False) -> dict:  # fmt: skip
    """Its chats stay, plain chats now; `memory` - its facts go too, else they become the person's own."""
    try:
        return await request.app.state.personas.remove(persona_id, memory_too=memory)
    except ps.PersonaError as exc:
        raise _refused(exc) from exc


@router.put("/{persona_id}/portrait")
async def set_portrait(persona_id: str, body: Picture, request: Request,
                       client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    try:
        await request.app.state.personas.set_portrait(persona_id, _bytes(body.data))
        return await request.app.state.personas.one(persona_id)
    except ps.PersonaError as exc:
        raise _refused(exc) from exc


@router.get("/{persona_id}/portrait")
async def portrait(persona_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> Response:
    try:
        path = request.app.state.personas.portrait(persona_id)
    except ps.PersonaError as exc:
        raise _refused(exc) from exc
    data = await asyncio.to_thread(path.read_bytes)
    return Response(data, media_type="image/png" if data.startswith(b"\x89PNG") else "image/jpeg")


@router.post("/{persona_id}/chat", status_code=201)
async def chat(persona_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """A new chat with the persona - the knowledge of it, and its memory, come to a new chat."""
    try:
        return {"conversation_id": await request.app.state.personas.start_chat(persona_id)}
    except ps.PersonaError as exc:
        raise _refused(exc) from exc

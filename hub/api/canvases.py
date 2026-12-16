"""(72.2) /v1/canvases - a chat's canvases (hub/canvas.py): listed by chat, created, read, changed from the version
named (`base`; another came meanwhile - 409 «Текст уже изменился — перечитайте», code `stale`), renamed, deleted; its
versions, one of them read, an older one brought back; (72.5) a selection rewritten by the chat's model.

A client other than the window reaches only the canvases of a chat it began, as the chat itself. A change says
`canvas.changed` (the chat's id, the canvas, its version, who): the window shows it wherever the chat is open;
`canvas.deleted` when it goes. Neither is kept in the feed: a hand's edits come every few seconds."""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from common.i18n import tr

from .. import canvas as cv
from .. import privacy
from ..auth import Client
from ..gateway.base import GatewayError
from ..gpu_card import BUTTON, ask_as
from ..rewrite import Refused, rewrite_canvas
from .deps import own_conversation, require_client

router = APIRouter(prefix="/v1/canvases")


class NewCanvas(BaseModel):
    conversation_id: str = Field(max_length=64)
    content: str = Field(default="", max_length=cv.MOST_CHARS + 1)  # past MOST_CHARS - refused in words
    title: str = Field(default="", max_length=200)
    kind: str = Field(default="text", max_length=10)


class Change(BaseModel):
    content: str = Field(max_length=cv.MOST_CHARS + 1)
    base: int = Field(ge=1)
    note: str = Field(default="", max_length=300)
    by: str = Field(default="person", pattern="^(person|rewrite)$")  # rewrite: a model's rewrite the person took


class Rewrite(BaseModel):
    start: int = Field(ge=0)  # characters, as Python counts them (the window turns its own into these)
    end: int = Field(ge=0)
    selected: str = Field(max_length=cv.MOST_CHARS)  # what the person saw there: the text changed meanwhile - 409
    instruction: str = Field(min_length=1, max_length=2000)
    base: int = Field(ge=1)
    model_id: str = Field(default="", max_length=300)  # the chat's model in the window; "" - its last answer's


class Rename(BaseModel):
    title: str = Field(max_length=200)


class Restore(BaseModel):
    number: int = Field(ge=1)
    base: int = Field(ge=1)


def refused(exc: cv.CanvasError) -> HTTPException:
    if isinstance(exc, cv.Stale):
        return HTTPException(status_code=409, detail={"message": str(exc), "code": "stale", "live": exc.live})
    return HTTPException(status_code=exc.status, detail=str(exc))


async def changed(request: Request, found: dict[str, Any], by: str) -> dict[str, Any]:
    await request.app.state.bus.publish("canvas.changed", {
        "conversation_id": found["conversation_id"], "canvas_id": found["id"], "version": found["version"],
        "title": found["title"], "kind": found["kind"], "by": by}, persist=False)  # fmt: skip
    return found


async def _canvas(request: Request, client: Client, canvas_id: str) -> dict[str, Any]:
    """The canvas, if the client may see it."""
    found = await request.app.state.db.acall(lambda conn: cv.get(conn, canvas_id))
    if found is None:
        raise HTTPException(status_code=404, detail="no such canvas")
    await own_conversation(request, client, found["conversation_id"])
    return found


async def _run(request: Request, work) -> dict[str, Any]:
    try:
        return await request.app.state.db.acall(work)
    except cv.CanvasError as exc:
        raise refused(exc) from exc


@router.get("")
async def list_canvases(conversation_id: str, request: Request,
                        client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    await own_conversation(request, client, conversation_id)
    return {"canvases": await request.app.state.db.acall(lambda conn: cv.of_conversation(conn, conversation_id))}


@router.post("", status_code=201)
async def create_canvas(body: NewCanvas, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    await own_conversation(request, client, body.conversation_id)
    found = await _run(request, lambda conn: cv.create(conn, body.conversation_id, body.content, title=body.title,
                                                       kind=body.kind))  # fmt: skip
    return await changed(request, found, "person")


@router.get("/{canvas_id}")
async def read_canvas(canvas_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return await _canvas(request, client, canvas_id)


@router.put("/{canvas_id}")
async def save_canvas(canvas_id: str, body: Change, request: Request,
                      client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    before = await _canvas(request, client, canvas_id)
    found = await _run(request, lambda conn: cv.save(conn, canvas_id, body.content, body.base, by=body.by,
                                                     note=body.note))  # fmt: skip
    return await changed(request, found, body.by) if found["version"] != before["version"] else found


@router.patch("/{canvas_id}")
async def rename_canvas(canvas_id: str, body: Rename, request: Request,
                        client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    await _canvas(request, client, canvas_id)
    found = await _run(request, lambda conn: cv.rename(conn, canvas_id, body.title))
    return await changed(request, found, "person")


@router.delete("/{canvas_id}")
async def delete_canvas(canvas_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    found = await _canvas(request, client, canvas_id)
    await request.app.state.db.acall(lambda conn: cv.delete(conn, canvas_id))
    await request.app.state.bus.publish("canvas.deleted", {"conversation_id": found["conversation_id"],
                                                           "canvas_id": canvas_id}, persist=False)  # fmt: skip
    return {"deleted": canvas_id}


@router.get("/{canvas_id}/versions")
async def canvas_versions(canvas_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    await _canvas(request, client, canvas_id)
    return {"versions": await request.app.state.db.acall(lambda conn: cv.versions(conn, canvas_id))}


@router.get("/{canvas_id}/versions/{number}")
async def canvas_version(canvas_id: str, number: int, request: Request,
                         client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    await _canvas(request, client, canvas_id)
    content = await _run(request, lambda conn: cv.version(conn, canvas_id, number))
    return {"number": number, "content": content}


@router.post("/{canvas_id}/restore")
async def restore_canvas(canvas_id: str, body: Restore, request: Request,
                         client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    await _canvas(request, client, canvas_id)
    found = await _run(request, lambda conn: cv.restore(conn, canvas_id, body.number, body.base))
    return await changed(request, found, "restore")


def _chat_model(conn, conversation_id: str) -> str:
    row = conn.execute("SELECT model_id FROM messages WHERE conversation_id = ? AND role = 'assistant' AND model_id IS"
                       " NOT NULL ORDER BY seq DESC LIMIT 1", (conversation_id,)).fetchone()  # fmt: skip
    return row["model_id"] if row else ""


@router.post("/{canvas_id}/rewrite")
async def rewrite_selection(canvas_id: str, body: Rewrite, request: Request,
                            client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    """(72.5) The selection rewritten by the chat's model: {replacement, model, start, end, base} - nothing is changed
    until the person takes it (a PUT with `by: rewrite`). The text changed meanwhile - 409, as a change's."""
    found = await _canvas(request, client, canvas_id)
    text = found["content"]
    if body.base != found["version"] or text[body.start : body.end] != body.selected:
        raise refused(cv.Stale(found["version"]))
    if not 0 <= body.start < body.end <= len(text):
        raise HTTPException(status_code=422, detail=tr("выделите кусок текста, который изменить"))
    state, cid = request.app.state, found["conversation_id"]
    model_id = body.model_id or await state.db.acall(lambda conn: _chat_model(conn, cid))
    cloud_ok = not await state.db.acall(lambda conn: privacy.closed(conn, cid))
    ask_as(BUTTON)  # the person's: a local model may be loaded for it, as for Ctrl+I
    try:
        made = await rewrite_canvas(state.db, state.gateway, model_id, cloud_ok, found["title"], body.selected,
                                    text[: body.start], text[body.end :], body.instruction)  # fmt: skip
    except Refused as exc:
        raise HTTPException(status_code=409, detail={"reason": exc.reason, "message": str(exc)}) from exc
    except GatewayError as exc:  # «Только локальные модели», a model gone
        raise HTTPException(status_code=409, detail={"reason": "gateway", "message": str(exc)}) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=tr("модель не ответила за 2 минуты")) from exc
    return {**made, "start": body.start, "end": body.end, "base": found["version"]}


@router.get("/{canvas_id}/snapshot")
async def canvas_snapshot(canvas_id: str, request: Request, client: Annotated[Client, Depends(require_client)],
                          width: int = 1280, height: int = 900) -> Response:  # fmt: skip
    """(72.10) A page canvas's picture (PNG), as Edge draws it without a window and without the internet."""
    from .. import snapshot

    found = await _canvas(request, client, canvas_id)
    if found["kind"] != "html":
        raise HTTPException(status_code=422, detail=tr("снимок есть только у холста-страницы"))
    try:
        width, height = snapshot.size({"width": width, "height": height})
        own = set(getattr(request.app.state.chat, "own_ports", set()) or set())
        data = await asyncio.to_thread(cv.snapshot_of, found["content"], width, height, own)
    except snapshot.SnapshotError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return Response(content=data, media_type="image/png")

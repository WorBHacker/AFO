"""(72.2) /v1/canvases - a chat's canvases (hub/canvas.py): listed by chat, created, read, changed from the version
named (`base`; another came meanwhile - 409 «Текст уже изменился — перечитайте», code `stale`), renamed, deleted; its
versions, one of them read, an older one brought back; (72.5) a selection rewritten by the chat's model.

A client other than the window reaches only the canvases of a chat it began, as the chat itself. A change says
`canvas.changed` (the chat's id, the canvas, its version, who): the window shows it wherever the chat is open;
`canvas.deleted` when it goes. Neither is kept in the feed: a hand's edits come every few seconds."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import canvas as cv
from ..auth import Client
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
    found = await _run(request, lambda conn: cv.save(conn, canvas_id, body.content, body.base, by="person",
                                                     note=body.note))  # fmt: skip
    return await changed(request, found, "person") if found["version"] != before["version"] else found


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

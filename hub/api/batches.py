"""(79.6) «Пачка»: made from a folder or a table and a request for each item; paused, continued, stopped; its items
(hub/batch.py). Only the window makes one."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import batch as bt
from ..auth import Client
from .connections import _app_only
from .deps import require_client

router = APIRouter(prefix="/v1/batches")


class NewBatch(BaseModel):
    name: str = Field("", max_length=200)
    model_id: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=bt.PROMPT_CHARS)
    source: str = Field(min_length=1, max_length=2000)
    output: str = Field("", max_length=2000)
    limit_usd: float | None = None
    wait_still: bool = True
    night_only: bool = False


def _refused(exc: bt.BatchError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


@router.get("")
async def list_batches(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return {"batches": await request.app.state.db.acall(bt.listed)}


@router.post("", status_code=201)
async def make(body: NewBatch, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    _app_only(client)
    try:
        return await request.app.state.batches.make(body.model_dump())
    except bt.BatchError as exc:
        raise _refused(exc) from exc


@router.get("/{batch_id}")
async def get_batch(batch_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    found = await request.app.state.db.acall(lambda conn: bt.get(conn, batch_id))
    if found is None:
        raise HTTPException(status_code=404, detail="no such batch")
    return found


@router.get("/{batch_id}/items")
async def batch_items(batch_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return {"items": await request.app.state.db.acall(lambda conn: bt.items(conn, batch_id))}


@router.post("/{batch_id}/pause")
async def pause(batch_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.batches.pause(batch_id)
    except bt.BatchError as exc:
        raise _refused(exc) from exc


@router.post("/{batch_id}/resume")
async def resume(batch_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    _app_only(client)
    try:
        return await request.app.state.batches.resume(batch_id)
    except bt.BatchError as exc:
        raise _refused(exc) from exc


@router.post("/{batch_id}/stop")
async def stop(batch_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.batches.stop(batch_id)
    except bt.BatchError as exc:
        raise _refused(exc) from exc

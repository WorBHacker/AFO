"""(94.1) «Запросы»: frequent requests with fields, called by «/» (hub/prompts.py)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import prompts
from ..auth import Client
from .deps import require_client

router = APIRouter(prefix="/v1/prompts")


class PromptBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    title: str = Field("", max_length=120)
    text: str = Field(min_length=1, max_length=prompts.TEXT_CHARS)


class Values(BaseModel):
    values: dict[str, str] = Field(default_factory=dict)


async def _done(request: Request, work):
    try:
        found = await request.app.state.db.acall(work)
    except prompts.PromptError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    await request.app.state.bus.publish("prompts.changed", {}, persist=False)
    return found


@router.get("")
async def all_of(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return {"prompts": await request.app.state.db.acall(prompts.all_of)}


@router.post("", status_code=201)
async def make(body: PromptBody, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return await _done(request, lambda conn: prompts.save(conn, None, name=body.name, title=body.title, text=body.text))


@router.put("/{prompt_id}")
async def change(prompt_id: str, body: PromptBody, request: Request,
                 client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    return await _done(request, lambda conn: prompts.save(conn, prompt_id, name=body.name, title=body.title,
                                                          text=body.text))  # fmt: skip


@router.delete("/{prompt_id}")
async def remove(prompt_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    gone = await _done(request, lambda conn: prompts.remove(conn, prompt_id))
    if not gone:
        raise HTTPException(status_code=404, detail="no such prompt")
    return {"removed": True}


@router.post("/{prompt_id}/fill")
async def fill(prompt_id: str, body: Values, request: Request,
               client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    """The request's text with its fields put in - a field without a value refused in words."""
    try:
        found = await request.app.state.db.acall(lambda conn: prompts.get(conn, prompt_id))
        return {"text": prompts.fill(found["text"], body.values)}
    except prompts.PromptError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc

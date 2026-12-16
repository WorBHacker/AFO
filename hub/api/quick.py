"""/v1/quick - (67.2) a question asked once, no chat kept (hub/quick.py): POST {text, action, words, model} - begun:
{id, model_id, name}, its answer in events (`quick.delta` {id, text}, `quick.loading` {id}, `quick.done` {id, text,
model_id, name, cost_usd, cancelled}, `quick.error` {id, detail}; none kept); a new question stops the one before.
POST /{id}/cancel - stopped. POST /{id}/chat - (67.6) «Открыть в чате». The desktop app's alone: it is the person's
own button (48.9а)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import quick as q
from ..auth import Client
from ..gpu_card import BUTTON, ask_as
from .llama import require_app

router = APIRouter(prefix="/v1/quick")


def _quick(request: Request) -> q.Quick:
    return request.app.state.quick


class Question(BaseModel):
    text: str = Field(default="", max_length=4 * q.LONGEST)  # longer than the hub takes: said by it, in words
    action: str = Field(default="", max_length=20)  # explain, translate, rewrite, answer; '' - the words alone
    words: str = Field(default="", max_length=q.WORDS)
    model: str = Field(default="", max_length=200)


@router.post("")
async def ask(request: Request, body: Question, client: Annotated[Client, Depends(require_app)]) -> dict:
    ask_as(BUTTON)  # the person's button, as Ctrl+I: its local request too (48.9а)
    try:
        return await _quick(request).ask(text=body.text, action=body.action, words=body.words, model_id=body.model)
    except q.QuickError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@router.post("/{quick_id}/cancel")
async def cancel(request: Request, quick_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    return {"cancelled": _quick(request).cancel(quick_id)}


@router.post("/{quick_id}/chat")
async def chat(request: Request, quick_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    """(67.6) «Открыть в чате»: {conversation_id, created} - made once, the model not asked again."""
    try:
        return await _quick(request).chat(quick_id)
    except q.QuickError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc

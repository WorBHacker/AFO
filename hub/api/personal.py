"""(Stage 83) «Фильтр личного»: its switch for all chats and a chat's own, the person's words hidden and let go, and
what went to the cloud for a chat's message - the text with labels and what each stands for (hub/personal.py)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import model_settings, personal, store
from ..auth import Client
from .deps import own_conversation, require_client

router = APIRouter(prefix="/v1")


class Switch(BaseModel):
    all: bool


class Words(BaseModel):
    words: list[str] | None = Field(default=None, max_length=500)
    keep: list[str] | None = Field(default=None, max_length=500)


class ChatSwitch(BaseModel):
    own: bool | None = None  # None - as for all chats


def _state(conn) -> dict:
    roles = model_settings.current(conn, model_settings.ALL)[1].get("roles") or {}
    finder = personal.finder(conn, roles, store.list_models(conn))
    name = (store.get_model(conn, finder) or {}).get("name") if finder else None
    return {"all": personal.on_for(conn, None), **personal.words(conn), "finder": name}


@router.get("/personal")
async def state(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return await request.app.state.db.acall(_state)


@router.put("/personal")
async def set_switch(body: Switch, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    def write(conn):
        personal.set_all(conn, body.all)
        return _state(conn)

    return await request.app.state.db.acall(write)


@router.get("/personal/words")
async def get_words(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return await request.app.state.db.acall(personal.words)


@router.put("/personal/words")
async def set_words(body: Words, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return await request.app.state.db.acall(lambda conn: personal.set_words(conn, body.words, body.keep))


@router.get("/conversations/{conversation_id}/personal")
async def chat_state(conversation_id: str, request: Request,
                     client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    await own_conversation(request, client, conversation_id)
    return await request.app.state.db.acall(lambda conn: personal.chat_state(conn, conversation_id))


@router.put("/conversations/{conversation_id}/personal")
async def set_chat(conversation_id: str, body: ChatSwitch, request: Request,
                   client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    await own_conversation(request, client, conversation_id)

    def write(conn):
        personal.set_chat(conn, conversation_id, body.own)
        return personal.chat_state(conn, conversation_id)

    return await request.app.state.db.acall(write)


@router.get("/conversations/{conversation_id}/sent")
async def sent_list(conversation_id: str, request: Request,
                    client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    """(83.4) The messages of the chat whose requests to the cloud are kept (the last 20)."""
    await own_conversation(request, client, conversation_id)
    return {"messages": await request.app.state.db.acall(lambda conn: personal.sent(conn, conversation_id))}


@router.get("/conversations/{conversation_id}/sent/{message_id}")
async def sent_one(conversation_id: str, message_id: int, request: Request,
                   client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    """(83.4) «Что ушло в облако» for this message: the text with labels, and what each label stands for."""
    await own_conversation(request, client, conversation_id)
    found = await request.app.state.db.acall(lambda conn: personal.sent(conn, conversation_id, message_id))
    if found is None:
        raise HTTPException(status_code=404, detail="nothing of this message went to the cloud with the filter on")
    return found


class Find(BaseModel):
    text: str = Field(min_length=1, max_length=personal.MODEL_CHARS)


@router.post("/personal/find")
async def find(body: Find, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """(83.7) What the local model of «Фильтр личного» finds in a text - the measure's way to it; nothing is kept."""

    def pick(conn):
        roles = model_settings.current(conn, model_settings.ALL)[1].get("roles") or {}
        return personal.finder(conn, roles, store.list_models(conn))

    finder = await request.app.state.db.acall(pick)
    if finder is None:
        raise HTTPException(status_code=409, detail="no local model here to look for names")
    try:
        found = await request.app.state.judge.complete(
            finder, personal.FIND_SYSTEM, body.text, personal.read_found(body.text), conversation_id=None,
            meta={"kind": "personal"}, form='{"names": [...], "addresses": [...]}', max_tokens=600)  # fmt: skip
    except Exception as exc:  # the model failed: said, not «internal error»
        raise HTTPException(status_code=502, detail=str(exc)[:300]) from exc
    return {"names": found.get("names") or [], "addresses": found.get("addresses") or []}

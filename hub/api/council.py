"""(81.2) «Совет моделей»: another model's answer beside an answer, its stop, the council's summary, and the price of
a council's question before it starts (hub/council.py)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import council as cl
from ..auth import Client
from .connections import _app_only
from .deps import own_conversation, require_client

router = APIRouter()


class Ask(BaseModel):
    model_id: str = Field(min_length=1, max_length=200)
    force: bool = False  # (81.3) the person said «Отправить» past the budget


class Estimate(BaseModel):
    model_ids: list[str] = Field(min_length=1, max_length=cl.MOST)
    text: str = Field("", max_length=200_000)


def _refused(exc: cl.CouncilError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


async def _message_chat(request: Request, client: Client, message_id: int) -> str:
    row = await request.app.state.db.acall(lambda conn: conn.execute(
        "SELECT conversation_id FROM messages WHERE id = ?", (message_id,)).fetchone())  # fmt: skip
    if row is None:
        raise HTTPException(status_code=404, detail="no such message")
    await own_conversation(request, client, row[0])
    return row[0]


@router.post("/v1/messages/{message_id}/council", status_code=201)
async def ask(message_id: int, body: Ask, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """«Спросить ещё у…»: the model answers that answer's question, beside it."""
    _app_only(client)
    await _message_chat(request, client, message_id)
    try:
        return await request.app.state.council.ask(message_id, body.model_id, force=body.force)
    except cl.CouncilError as exc:
        raise _refused(exc) from exc


@router.get("/v1/messages/{message_id}/council")
async def of_message(message_id: int, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    await _message_chat(request, client, message_id)

    def read(conn):
        return {"answers": cl.answers_of(conn, message_id), "summary": cl.summary_of(conn, message_id)}

    return await request.app.state.db.acall(read)


@router.get("/v1/conversations/{conversation_id}/council")
async def of_chat(conversation_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    await own_conversation(request, client, conversation_id)
    return {"messages": await request.app.state.db.acall(lambda conn: cl.of_chat(conn, conversation_id))}


@router.post("/v1/council/{answer_id}/cancel")
async def cancel(answer_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return {"cancelled": await request.app.state.council.cancel(answer_id)}


@router.post("/v1/messages/{message_id}/council/summary")
async def summary(message_id: int, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """(81.5) What the answers agree on and where they differ."""
    _app_only(client)
    await _message_chat(request, client, message_id)
    try:
        return await request.app.state.council.summarize(message_id)
    except cl.CouncilError as exc:
        raise _refused(exc) from exc
    except Exception as exc:  # the summarizing model failed: said in words, not «internal error»
        raise HTTPException(status_code=502, detail=str(exc)[:300]) from exc


@router.post("/v1/conversations/{conversation_id}/estimate")
async def estimate(conversation_id: str, body: Estimate, request: Request,
                   client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    """(81.3) The council's next question priced before it starts, model by model, and the budgets it would cross."""
    await own_conversation(request, client, conversation_id)
    return await request.app.state.council.estimate(conversation_id, body.model_ids, body.text)

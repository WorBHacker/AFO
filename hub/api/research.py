"""(77.1) «Исследование»: a chat's research made and its plan drafted, the plan changed, «Начать», «Стоп», a report
from what was found (hub/research.py). Only the window starts one: «Начать» is the person's one permission for all its
searches and pages."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import research as rs
from .. import store
from ..auth import Client
from .connections import _app_only
from .deps import own_conversation, require_client

router = APIRouter(prefix="/v1/research")


class NewResearch(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=64)
    topic: str = Field(min_length=1, max_length=rs.TOPIC_CHARS)
    model_id: str = Field("", max_length=200)


class Plan(BaseModel):
    questions: list[str] = Field(max_length=rs.QUESTIONS_MOST * 2)
    limits: dict[str, int] | None = None


def _refused(exc: rs.ResearchError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


async def _found(request: Request, client: Client, research_id: str) -> dict[str, Any]:
    found = await request.app.state.db.acall(lambda conn: rs.get(conn, research_id))
    if found is None:
        raise HTTPException(status_code=404, detail="no such research")
    await own_conversation(request, client, found["conversation_id"])
    return found


@router.post("", status_code=201)
async def begin(body: NewResearch, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """A research of the chat's topic, its plan drafted by the chat's model (or the one given)."""
    _app_only(client)
    await own_conversation(request, client, body.conversation_id)
    state = request.app.state

    def model_of(conn):
        if body.model_id:
            return body.model_id
        row = conn.execute("SELECT model_id FROM messages WHERE conversation_id = ? AND model_id IS NOT NULL ORDER BY"
                           " seq DESC LIMIT 1", (body.conversation_id,)).fetchone()  # fmt: skip
        return row["model_id"] if row else (store.list_models(conn) or [{"id": ""}])[0]["id"]

    model_id = await state.db.acall(model_of)
    if not model_id:
        raise HTTPException(status_code=409, detail="no model to plan the research")
    try:
        return await state.research.begin(body.conversation_id, body.topic, model_id)
    except rs.ResearchError as exc:
        raise _refused(exc) from exc


@router.get("")
async def of_chat(conversation_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    await own_conversation(request, client, conversation_id)

    def read(conn):
        found = rs.of_chat(conn, conversation_id)
        return rs.shown(conn, found["id"]) if found else None

    return {"research": await request.app.state.db.acall(read)}


@router.get("/{research_id}")
async def get_research(research_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    await _found(request, client, research_id)
    return await request.app.state.db.acall(lambda conn: rs.shown(conn, research_id))


@router.put("/{research_id}/plan")
async def set_plan(research_id: str, body: Plan, request: Request,
                   client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    _app_only(client)
    await _found(request, client, research_id)
    state = request.app.state
    try:
        await state.db.acall(lambda conn: rs.set_plan(conn, research_id, body.questions, body.limits))
    except rs.ResearchError as exc:
        raise _refused(exc) from exc
    found = await state.db.acall(lambda conn: rs.shown(conn, research_id))
    await state.bus.publish("research.changed", {"research": found}, persist=False)
    return found


@router.post("/{research_id}/start")
async def start(research_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """«Начать»: the person's one permission for the research's searches and pages, within its limits."""
    _app_only(client)
    await _found(request, client, research_id)
    try:
        return await request.app.state.research.start(research_id)
    except rs.ResearchError as exc:
        raise _refused(exc) from exc


@router.post("/{research_id}/stop")
async def stop(research_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    await _found(request, client, research_id)
    try:
        return await request.app.state.research.stop(research_id)
    except rs.ResearchError as exc:
        raise _refused(exc) from exc


@router.post("/{research_id}/report")
async def report(research_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """A report from what was found - after «Стоп» too."""
    _app_only(client)
    await _found(request, client, research_id)
    try:
        return await request.app.state.research.report(research_id)
    except rs.ResearchError as exc:
        raise _refused(exc) from exc

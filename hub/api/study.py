"""(93.2) «Учёба»: sets of cards and tests made of a document or a lecture, answers checked, the cards' repetition
(hub/study.py)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..auth import Client
from ..study import StudyError
from .deps import require_client

router = APIRouter(prefix="/v1/study")


class NewSet(BaseModel):
    source: str = Field(min_length=1, max_length=4096)  # a file's path, or «transcript:<id>»
    model_id: str = Field("", max_length=300)


class Answer(BaseModel):
    card_id: int
    choice: int | None = None
    text: str = Field("", max_length=4000)
    known: bool | None = None


class Reminder(BaseModel):
    enabled: bool = True
    hour: int = 19


def _refused(exc: StudyError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


@router.get("/sets")
async def sets(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return {"sets": await request.app.state.study.all()}


@router.post("/sets", status_code=201)
async def make(body: NewSet, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.study.make(body.source, body.model_id)
    except StudyError as exc:
        raise _refused(exc) from exc
    except OSError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/due")
async def due(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return await request.app.state.study.due()


@router.get("/reminder")
async def reminder(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return await request.app.state.db.acall(request.app.state.study.reminder)


@router.put("/reminder")
async def set_reminder(body: Reminder, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.study.set_reminder(body.enabled, body.hour)
    except StudyError as exc:
        raise _refused(exc) from exc


@router.get("/sets/{set_id}")
async def one(set_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.study.one(set_id)
    except StudyError as exc:
        raise _refused(exc) from exc


@router.post("/sets/{set_id}/answer")
async def answer(
    set_id: str, body: Answer, request: Request, client: Annotated[Client, Depends(require_client)]
) -> dict:
    try:
        return await request.app.state.study.answer(set_id, body.card_id, choice=body.choice, text=body.text,
                                                    known=body.known)  # fmt: skip
    except StudyError as exc:
        raise _refused(exc) from exc


@router.get("/sets/{set_id}/export")
async def export(set_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> Response:
    """«Выгрузить для Anki»: the cards as a table of two columns."""
    try:
        title, table = await request.app.state.study.export(set_id)
    except StudyError as exc:
        raise _refused(exc) from exc
    return Response(table, media_type="text/tab-separated-values; charset=utf-8", headers={"X-Title": title.encode(
        "ascii", "ignore").decode() or "study"})  # fmt: skip

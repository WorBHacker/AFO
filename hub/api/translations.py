"""(92.5) «Перевести…»: documents put into another language with a glossary of terms (hub/translate.py)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..auth import Client
from ..translate import TranslateError
from .deps import require_client

router = APIRouter(prefix="/v1/translations")


class NewTranslation(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    language: str = Field(min_length=2, max_length=10)
    model_id: str = Field("", max_length=300)


class Glossary(BaseModel):
    terms: list[dict] = Field(default_factory=list, max_length=200)


def _refused(exc: TranslateError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


@router.get("")
async def all_of(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return {"translations": await request.app.state.translations.all()}


@router.post("", status_code=201)
async def make(body: NewTranslation, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.translations.make(body.path, body.language, body.model_id)
    except TranslateError as exc:
        raise _refused(exc) from exc
    except OSError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/{translation_id}")
async def one(translation_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.translations.one(translation_id)
    except TranslateError as exc:
        raise _refused(exc) from exc


@router.put("/{translation_id}/glossary")
async def glossary(translation_id: str, body: Glossary, request: Request,
                   client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    try:
        return await request.app.state.translations.set_glossary(translation_id, body.terms)
    except TranslateError as exc:
        raise _refused(exc) from exc


@router.post("/{translation_id}/start")
async def start(translation_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.translations.start(translation_id)
    except TranslateError as exc:
        raise _refused(exc) from exc


@router.post("/{translation_id}/stop")
async def stop(translation_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.translations.stop(translation_id)
    except TranslateError as exc:
        raise _refused(exc) from exc

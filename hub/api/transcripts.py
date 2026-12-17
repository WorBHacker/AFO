"""(86.3) «Расшифровка»: a recording made text with times, its stop and going on, `.txt` and `.srt`, the summary with
decisions and tasks, a video with the subtitles in it (hub/transcripts.py)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from ..auth import Client
from ..transcripts import TranscriptError
from .deps import require_client

router = APIRouter(prefix="/v1/transcripts")


class NewTranscript(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    language: str = Field("", max_length=12)


class Summary(BaseModel):
    model_id: str = Field(min_length=1, max_length=200)


class Subtitled(BaseModel):
    video: str = Field(min_length=1, max_length=4096)


def _refused(exc: TranscriptError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


@router.get("")
async def all_of(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return {"transcripts": await request.app.state.transcripts.all()}


@router.post("", status_code=201)
async def make(body: NewTranscript, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.transcripts.make(body.path, body.language)
    except TranscriptError as exc:
        raise _refused(exc) from exc


@router.get("/{transcript_id}")
async def one(transcript_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.transcripts.get(transcript_id)
    except TranscriptError as exc:
        raise _refused(exc) from exc


@router.post("/{transcript_id}/stop")
async def stop(transcript_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    await request.app.state.transcripts.stop(transcript_id)
    return {"stopped": True}


@router.post("/{transcript_id}/resume")
async def resume(transcript_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    await request.app.state.transcripts.resume(transcript_id)
    return {"queued": True}


@router.delete("/{transcript_id}")
async def remove(transcript_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    await request.app.state.transcripts.remove(transcript_id)
    return {"removed": True}


@router.get("/{transcript_id}/file", response_class=PlainTextResponse)
async def file(transcript_id: str, request: Request, client: Annotated[Client, Depends(require_client)],
               kind: Literal["srt", "txt"] = "txt") -> str:  # fmt: skip
    try:
        return await request.app.state.transcripts.file(transcript_id, kind)
    except TranscriptError as exc:
        raise _refused(exc) from exc


@router.post("/{transcript_id}/summary")
async def summary(transcript_id: str, body: Summary, request: Request,
                  client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    """(86.5) The summary, the decisions and the tasks - by the model the person picked."""
    try:
        return await request.app.state.transcripts.summarize(transcript_id, body.model_id)
    except TranscriptError as exc:
        raise _refused(exc) from exc
    except Exception as exc:  # the model failed: said in words
        raise HTTPException(status_code=502, detail=str(exc)[:300]) from exc


@router.post("/{transcript_id}/subtitles")
async def subtitles(transcript_id: str, body: Subtitled, request: Request,
                    client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    """(86.7) The video with the subtitles in it as a track - a new file beside it."""
    try:
        return {"path": await request.app.state.transcripts.subtitled(transcript_id, body.video)}
    except TranscriptError as exc:
        raise _refused(exc) from exc
    except Exception as exc:  # ffmpeg failed: said in words
        raise HTTPException(status_code=502, detail=str(exc)[:300]) from exc

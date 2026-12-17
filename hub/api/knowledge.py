"""(84.5) «База знаний»: the folders, their reading, the search, a page whole and drawn (hub/knowledge.py)."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import documents
from ..auth import Client
from ..knowledge import KnowledgeError
from .deps import require_client

router = APIRouter(prefix="/v1/knowledge")


class NewFolder(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    name: str = Field("", max_length=80)
    cloud_ok: bool = False


class FolderPatch(BaseModel):
    cloud_ok: bool | None = None
    paused: bool | None = None


def _refused(exc: KnowledgeError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


@router.get("")
async def folders(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return {"folders": await request.app.state.knowledge.folders()}


@router.post("", status_code=201)
async def add(body: NewFolder, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    try:
        return await request.app.state.knowledge.add(body.path, cloud_ok=body.cloud_ok, name=body.name)
    except KnowledgeError as exc:
        raise _refused(exc) from exc


@router.put("/{folder_id}")
async def change(folder_id: str, body: FolderPatch, request: Request,
                 client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    knowledge = request.app.state.knowledge
    if body.cloud_ok is not None:
        await knowledge.set_cloud(folder_id, body.cloud_ok)
    if body.paused is not None:
        knowledge.pause(folder_id, body.paused)
    found = next((f for f in await knowledge.folders() if f["id"] == folder_id), None)
    if found is None:
        raise HTTPException(status_code=404, detail="no such folder")
    return found


@router.delete("/{folder_id}")
async def remove(folder_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    if not await request.app.state.knowledge.remove(folder_id):
        raise HTTPException(status_code=404, detail="no such folder")
    return {"removed": True}


@router.post("/{folder_id}/rescan", status_code=202)
async def rescan(folder_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    request.app.state.knowledge.kick(folder_id)
    return {"reading": True}


@router.get("/search")
async def search(request: Request, client: Annotated[Client, Depends(require_client)], q: str = "",
                 folder: str = "") -> dict:  # fmt: skip
    return await request.app.state.knowledge.search(q, folder=folder)


@router.get("/page")
async def page(request: Request, client: Annotated[Client, Depends(require_client)], file: str, number: int = 1,
               picture: bool = False) -> dict:  # fmt: skip
    """(84.6) A page whole - and, for a PDF, drawn as a picture (base64 PNG) when asked."""
    try:
        found = await request.app.state.knowledge.page(file, number)
    except KnowledgeError as exc:
        raise _refused(exc) from exc
    full = Path(found["folder_path"]) / found["path"]
    found["full_path"] = str(full)
    if picture and full.suffix.lower() == ".pdf":
        try:
            data = await asyncio.to_thread(full.read_bytes)
            png = await asyncio.to_thread(documents.picture, data, number)
            found["picture"] = base64.b64encode(png).decode()
        except (OSError, documents.DocumentError) as exc:
            found["picture_error"] = str(exc)
    return found

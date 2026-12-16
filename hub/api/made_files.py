"""(73.3) /v1/files/{chat}/{name} - a file a model made in a chat (hub/made_files.py), for the window: «Открыть» and
«Сохранить как…» of the card when the window is not on the hub's computer. Only the window, only the chat's owner."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from common.i18n import tr

from .. import made_files
from ..auth import Client
from .deps import own_conversation
from .llama import require_app

router = APIRouter(prefix="/v1/files")


@router.get("/{conversation_id}/{name}")
async def made_file(request: Request, conversation_id: str, name: str,
                    client: Annotated[Client, Depends(require_app)]) -> FileResponse:  # fmt: skip
    await own_conversation(request, client, conversation_id)
    root = getattr(request.app.state.chat, "files", None)
    path = made_files.path_of(root, conversation_id, name) if root is not None else None
    if path is None:
        raise HTTPException(status_code=404, detail=tr("нет такого файла"))
    kind = path.suffix.lstrip(".").lower()
    return FileResponse(path, media_type=made_files.MEDIA.get(kind, "application/octet-stream"), filename=path.name)

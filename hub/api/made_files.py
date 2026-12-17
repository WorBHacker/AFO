"""(73.3-73.6) Files out, for the window: a file a model made in a chat (hub/made_files.py) - `GET
/v1/files/{chat}/{name}`, for «Открыть» and «Сохранить как…» of its card when the window is not on the hub's computer;
any answer as a file - `POST /v1/conversations/{chat}/messages/{message}/export` (73.5: old chats, models that call no
tools); a canvas as a file - `POST /v1/canvases/{id}/export` (73.6: a document to Word, PDF, Markdown; a table to
Excel). The file is kept in the chat's folder, as the model's are; the answer is its record. Only the window, only the
chat's owner."""

from __future__ import annotations

import asyncio
import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from common.i18n import tr

from .. import canvas, exporters, made_files
from ..auth import Client
from ..gateway.base import blocks_to_prompt_text
from .deps import own_conversation
from .llama import require_app

router = APIRouter()


class ExportBody(BaseModel):
    kind: str


@router.get("/v1/files/{conversation_id}/{name}")
async def made_file(request: Request, conversation_id: str, name: str,
                    client: Annotated[Client, Depends(require_app)]) -> FileResponse:  # fmt: skip
    await own_conversation(request, client, conversation_id)
    root = getattr(request.app.state.chat, "files", None)
    path = made_files.path_of(root, conversation_id, name) if root is not None else None
    if path is None:
        raise HTTPException(status_code=404, detail=tr("нет такого файла"))
    kind = path.suffix.lstrip(".").lower()
    return FileResponse(path, media_type=made_files.MEDIA.get(kind, "application/octet-stream"), filename=path.name)


async def _written(request: Request, conversation_id: str, text: str, kind: str, title: str) -> dict[str, Any]:
    """The text as a file of `kind` in the chat's folder; its record. Refused - 422 with the words why."""
    chat = request.app.state.chat
    if kind not in exporters.KINDS:
        raise HTTPException(status_code=422, detail=tr("нет такого вида файла: {kind}", kind=kind))
    if getattr(chat, "files", None) is None:
        raise HTTPException(status_code=409, detail=tr("файлы в этом хабе не хранятся"))
    try:
        data = await asyncio.to_thread(exporters.export, text, kind, title)
    except exporters.ExportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    made = await asyncio.to_thread(made_files.write, chat.files, chat.blobs, conversation_id, title, kind, data)
    return {"file": made}


@router.post("/v1/conversations/{conversation_id}/messages/{message_id}/export")
async def export_answer(request: Request, conversation_id: str, message_id: int, body: ExportBody,
                        client: Annotated[Client, Depends(require_app)]) -> dict:  # fmt: skip
    """(73.5) «Скачать как…» under an answer: its visible text (never its reasoning, D14) as a file."""
    await own_conversation(request, client, conversation_id)

    def read(conn):
        return conn.execute("SELECT role, content FROM messages WHERE id = ? AND conversation_id = ?",
                            (message_id, conversation_id)).fetchone()  # fmt: skip

    row = await request.app.state.db.acall(read)
    if row is None or row["role"] != "assistant":
        raise HTTPException(status_code=404, detail=tr("нет такого ответа"))
    text = blocks_to_prompt_text(json.loads(row["content"]))
    if not text.strip():
        raise HTTPException(status_code=422, detail=tr("в ответе нет текста"))
    return await _written(request, conversation_id, text, body.kind.strip().lower(), exporters.name_of(text))


@router.post("/v1/canvases/{canvas_id}/export")
async def export_canvas(request: Request, canvas_id: str, body: ExportBody,
                        client: Annotated[Client, Depends(require_app)]) -> dict:  # fmt: skip
    """(73.6) A canvas as a file: a document - Word, PDF, Markdown; a table - Excel (and the others, as its text)."""
    found = await request.app.state.db.acall(lambda conn: canvas.get(conn, canvas_id))
    if found is None:
        raise HTTPException(status_code=404, detail=tr("нет такого холста"))
    await own_conversation(request, client, found["conversation_id"])
    kind = body.kind.strip().lower()
    if found["kind"] in ("svg", "html"):
        raise HTTPException(
            status_code=422, detail=tr("рисунок и страницу не выгрузить в документ — скопируйте их текст")
        )
    text = found["content"]
    if found["kind"] == "table" and kind != "xlsx":
        rows = exporters.table_rows(text)
        text = exporters.markdown_table(rows) if rows else text
    return await _written(request, found["conversation_id"], text, kind, found["title"] or exporters.name_of(text))

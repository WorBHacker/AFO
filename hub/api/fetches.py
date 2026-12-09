"""/v1/fetches - a file by its link (stage 63.5; hub/fetched.py). The desktop app's.

POST / {url, kind: file | picture | music, id} - a fetch begun, in the background: {fetch}; `kind` says how large
the file may be, `id` (32 hex) - the window's own name for it, so that its row is there before the answer. What is no
link to a file is refused at once, 422 in words. GET /<id> - the fetch as it is now: id, url, kind, name, got, total
(bytes; 0 - the site did not say), state - loading | done | failed -, error, path - the file on this computer, once
done -, picture. DELETE /<id> - taken away: one going on is stopped, the file gone with its folder; the same answer
twice. Event: fetch.changed {fetch}.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from common.i18n import tr

from .. import fetched as f
from ..auth import Client
from .llama import require_app

router = APIRouter(prefix="/v1/fetches")


def _fetched(request: Request) -> f.Fetched:
    return request.app.state.fetched


class New(BaseModel):
    url: str = Field(min_length=1, max_length=4000)
    kind: Literal["file", "picture", "music"] = "file"  # what it is for: how large it may be (fetched.LIMITS)
    id: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")  # the window's own; '' - the hub's


@router.post("")
async def begin(request: Request, body: New, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        return {"fetch": await _fetched(request).begin(body.url, body.kind, body.id)}
    except f.FetchError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@router.get("/{fetch_id}")
async def one(request: Request, fetch_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    found = _fetched(request).state(fetch_id)
    if found is None:
        raise HTTPException(status_code=404, detail=tr("нет такой загрузки"))
    return {"fetch": found}


@router.delete("/{fetch_id}")
async def remove(request: Request, fetch_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    await _fetched(request).remove(fetch_id)
    return {"deleted": fetch_id}

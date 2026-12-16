"""/v1/privacy - (67.0) «Только локальные модели» (hub/privacy.py): GET - whether it is on; PUT {local_only} - turned on
or off, the desktop app's alone (a program over the hub's address does not let itself to the cloud). At once for every
request after it; the windows hear `privacy.changed` {local_only}."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from .. import privacy
from ..auth import Client
from .llama import require_app

router = APIRouter(prefix="/v1/privacy")


class Choice(BaseModel):
    local_only: bool


@router.get("")
async def state(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    return {"local_only": request.app.state.gateway.local_only}


@router.put("")
async def choose(request: Request, body: Choice, client: Annotated[Client, Depends(require_app)]) -> dict:
    await request.app.state.db.acall(lambda conn: privacy.store(conn, body.local_only))
    request.app.state.gateway.local_only = body.local_only
    await request.app.state.bus.publish("privacy.changed", {"local_only": body.local_only})
    return {"local_only": body.local_only}

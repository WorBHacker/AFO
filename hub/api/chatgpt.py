"""/v1/chatgpt - OpenAI's models on the person's ChatGPT subscription (hub/gateway/chatgpt_provider.py): is Codex, the
program they come through, here and signed in, and how much of the subscription is spent. The window's alone.

The sign-in is done in Codex itself: the hub neither does it nor sees it - after it, `look` finds the models.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from ..auth import Client
from ..gateway.chatgpt_provider import NAME
from .deps import require_client

router = APIRouter(prefix="/v1/chatgpt")


@router.get("")
async def status(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """{installed, signed_in, plan, detail, limits: [{window, used (0-1), status, resets_at, seen_at}]} as Codex was
    last asked; the event `chatgpt.limits` says the limits when they change."""
    return request.app.state.chatgpt.status()


@router.post("/look")
async def look(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """Codex is asked anew - installed or signed in to a moment ago -, and the catalog has its models."""
    state = request.app.state
    state.chatgpt.look_again()
    await state.bus.publish("models.synced", await state.gateway.sync_catalog(only=NAME))
    return state.chatgpt.status()

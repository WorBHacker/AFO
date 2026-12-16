"""(70.1) /v1/scenarios - what can be done here right now: the empty chat's cards (hub/scenarios.py). The window
only."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from .. import scenarios
from ..auth import Client
from .llama import require_app

router = APIRouter(prefix="/v1/scenarios")


@router.get("")
async def list_scenarios(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    return {"scenarios": await scenarios.offers(request.app.state)}

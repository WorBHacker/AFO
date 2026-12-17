"""/v1/advice - which model for this chat, and what an agent's task may cost (stage 6, D11, D12). Open to every
client; the hub only advises - nothing is switched (D11)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import advisor, agents
from ..agents import AgentError
from ..auth import Client
from .deps import require_client

router = APIRouter(prefix="/v1")


def _loaded(request: Request) -> set[str]:
    """The local models in video memory now, as the status monitor last saw them."""
    latest = getattr(request.app.state.status, "latest", None) or {}
    running = (latest.get("local") or {}).get("running") or []
    return {item["model"] for item in running if item.get("state") in ("ready", "")}


def _unified(request: Request) -> bool:
    """A Mac's chip (M2.2), as the status monitor last saw the machine: its models are in its one memory."""
    monitor = request.app.state.status
    seen = getattr(monitor, "latest", None) or getattr(monitor, "machine", None) or {}
    return bool((seen.get("gpu") or {}).get("unified"))


@router.get("/advice")
async def advice(
    request: Request,
    client: Annotated[Client, Depends(require_client)],
    conversation_id: str | None = None,
    project_ids: str = "",  # a new chat's projects, comma separated
    priority: str = "balanced",
) -> dict:
    loaded, unified = _loaded(request), _unified(request)
    ids = [p for p in project_ids.split(",") if p]
    local_only = request.app.state.gateway.local_only

    def read(conn):
        found = advisor.advise(conn, conversation_id=conversation_id, project_ids=ids, priority=priority,
                               loaded=loaded, unified=unified)  # fmt: skip
        try:  # (82.3) what «Авто» would take now - the picker says it at its row
            found["auto"] = advisor.pick(conn, conversation_id=conversation_id, project_ids=ids, loaded=loaded,
                                         unified=unified, local_only=local_only)  # fmt: skip
        except advisor.AutoError as exc:
            found["auto"] = {"error": str(exc)}
        return found

    return await request.app.state.db.acall(read)


class Pick(BaseModel):
    conversation_id: str | None = None
    project_ids: list[str] = Field(default_factory=list, max_length=50)
    pictures: bool = False
    text: str = Field("", max_length=400_000)


@router.post("/advice/pick")
async def pick(body: Pick, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """(82) What «Авто» would take for this message - before it is sent."""
    from .. import fit

    loaded, unified = _loaded(request), _unified(request)
    local_only = request.app.state.gateway.local_only

    tokens = fit.estimate([{"role": "user", "content": body.text}]) if body.text else 0

    def choose(conn):
        return advisor.pick(conn, conversation_id=body.conversation_id, project_ids=body.project_ids, loaded=loaded,
                            unified=unified, pictures=body.pictures, local_only=local_only,
                            prompt_tokens=tokens)  # fmt: skip

    try:
        return await request.app.state.db.acall(choose)
    except advisor.AutoError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


class AutoDay(BaseModel):
    day_usd: float | None = Field(default=None, ge=0, le=10_000)


@router.get("/advice/auto")
async def auto_budget(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """(82.4) What «Авто» may spend a day on paid cloud models, and what it spent today."""

    def read(conn):
        return {"day_usd": advisor.auto_day(conn), "spent_usd": round(advisor.auto_spent(conn), 6)}

    return await request.app.state.db.acall(read)


@router.put("/advice/auto")
async def set_auto_budget(body: AutoDay, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    await request.app.state.db.acall(lambda conn: advisor.set_auto_day(conn, body.day_usd))
    return await auto_budget(request, client)


@router.get("/agents/{agent_id}/estimate")
async def estimate(agent_id: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    def read(conn):
        return advisor.run_estimate(conn, agents.get_profile(conn, agent_id))

    try:
        return await request.app.state.db.acall(read)
    except AgentError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

"""(75.1, 75.2) /v1/skills - the agent's skills (hub/skills.py): plans kept from finished tasks, folders with SKILL.md.
Every client may read the list; only the window adds one - a task's plan, or a folder after its preview -, turns one
on or off, deletes. (The addresses lived in /v1/memory's module till stage 75.)"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import skills
from ..auth import Client
from .deps import require_client
from .llama import require_app

router = APIRouter(prefix="/v1/skills")


class NewSkill(BaseModel):
    run_id: str
    name: str = ""


class Folder(BaseModel):
    path: str


class Changed(BaseModel):
    enabled: bool


async def _db(request: Request, fn) -> Any:
    try:
        return await request.app.state.db.acall(fn)
    except skills.SkillError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


async def _told(request: Request, **payload: Any) -> None:
    await request.app.state.bus.publish("memory.changed", payload, persist=False)


@router.get("")
async def listed(request: Request, client: Annotated[Client, Depends(require_client)], q: str = "") -> dict:
    return {"skills": await _db(request, lambda conn: skills.skills(conn, q))}


@router.post("", status_code=201)
async def add_skill(body: NewSkill, request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    """A finished task's plan kept as a skill - the user chose to."""
    found = await _db(request, lambda conn: skills.add_skill(conn, body.run_id, body.name))
    await _told(request, skill_id=found["id"])
    return found


@router.post("/preview")
async def preview(body: Folder, request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    """(75.2) What a folder would add: its files, scripts, hidden characters, the name it would have. Nothing is
    copied."""
    folder = Path(body.path).expanduser()
    return await _db(request, lambda conn: skills.preview(conn, folder))


@router.post("/install", status_code=201)
async def install(body: Folder, request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    """(75.2) The folder copied into data/skills as an outside skill; nothing in it runs."""
    root: Path = request.app.state.skills_root
    await asyncio.to_thread(root.mkdir, parents=True, exist_ok=True)
    folder = Path(body.path).expanduser()
    found = await _db(request, lambda conn: skills.install(conn, folder, root))
    await _told(request, skill_id=found["id"])
    return found


@router.put("/{skill_id}")
async def change(skill_id: int, body: Changed, request: Request,
                 client: Annotated[Client, Depends(require_app)]) -> dict:  # fmt: skip
    found = await _db(request, lambda conn: skills.set_enabled(conn, skill_id, body.enabled))
    await _told(request, skill_id=skill_id)
    return found


@router.delete("/{skill_id}", status_code=204)
async def delete_skill(skill_id: int, request: Request, client: Annotated[Client, Depends(require_app)]) -> None:
    root: Path = request.app.state.skills_root
    if not await _db(request, lambda conn: skills.delete_skill(conn, skill_id, root)):
        raise HTTPException(status_code=404, detail="no such skill")
    await _told(request, skill_id=skill_id, deleted=True)

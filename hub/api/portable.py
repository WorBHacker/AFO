"""/v1/settings - all of the hub's settings as one file, and the file back after a preview (D46, step 13.10;
hub/portable.py). The desktop app's alone: the file holds what every model is told, the projects and what agents may
do there. The parts behind the connections' password load with its ticket (X-LocalChat-Unlock), as their own
changes do.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import autostart, packs, portable
from ..auth import Client
from ..projects import get_project
from .connections import Ticket, _app_only
from .deps import require_client

router = APIRouter(prefix="/v1/settings")
log = logging.getLogger(__name__)


class Loaded(BaseModel):
    data: dict[str, Any] = Field(default_factory=dict)
    parts: list[str] | None = Field(default=None, max_length=20)  # the parts to load; None - all the file holds
    builtin: str = Field("", max_length=40)  # (80.4) one of AFO's own packs: the hub's own copy, not one sent


class NewPack(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    version: str = Field("1.0", max_length=20)
    about: str = Field("", max_length=300)
    skills: list[int] = Field(default_factory=list, max_length=200)
    schedules: list[str] = Field(default_factory=list, max_length=200)
    presets: list[str] = Field(default_factory=list, max_length=200)
    connectors: list[str] = Field(default_factory=list, max_length=20)


class Presets(BaseModel):
    presets: list[dict[str, str]] = Field(max_length=200)


@router.get("/packs")
async def builtin_packs(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """(80.4) AFO's own packs: «Разработчик», «Ролики», «Документы» - what each holds."""
    return {"packs": await asyncio.to_thread(packs.builtin)}


@router.post("/pack")
async def build_pack(body: NewPack, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """(80.2) A pack of the chosen skills, errands and presets - a settings file with no secret in it."""
    _app_only(client)
    try:
        return await request.app.state.db.acall(lambda conn: packs.build(conn, body.model_dump()))
    except (packs.PackError, portable.PortableError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/presets")
async def get_presets(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """(80.1) The named instruction presets for chats."""
    return {"presets": await request.app.state.db.acall(lambda conn: portable._presets_out(conn, {}))}


@router.put("/presets")
async def set_presets(body: Presets, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    _app_only(client)
    kept = [{"name": " ".join(str(p.get("name") or "").split())[:80], "text": str(p.get("text") or "")[:20_000]}
            for p in body.presets if str(p.get("name") or "").strip() and str(p.get("text") or "").strip()]  # fmt: skip

    def write(conn):
        conn.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
                     " value = excluded.value, updated_at = excluded.updated_at",
                     (portable.PRESETS_KEY, json.dumps(kept, ensure_ascii=False), portable.utc_now()))  # fmt: skip

    await request.app.state.db.acall(write)
    await request.app.state.bus.publish("presets.changed", {"presets": kept}, persist=False)
    return {"presets": kept}


@router.get("/export")
async def export(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """Every setting as it is now, no secret among them: a file to keep or to take to another hub."""
    _app_only(client)
    return await request.app.state.db.acall(portable.export)


@router.post("/import/preview")
async def preview(body: Loaded, request: Request, client: Annotated[Client, Depends(require_client)],
                  ticket: Ticket = None) -> dict:  # fmt: skip
    """What loading the file would do, line by line - loaded and taken back, nothing written."""
    return await _load(request, body, client, ticket, apply=False)


@router.post("/import")
async def import_settings(body: Loaded, request: Request, client: Annotated[Client, Depends(require_client)],
                          ticket: Ticket = None) -> dict:  # fmt: skip
    """The file loaded: it adds and changes, never removes; an MCP server and a schedule come in turned off."""
    state = request.app.state
    result = await _load(request, body, client, ticket, apply=True)
    for project_id in result.pop("added_projects"):
        project = await state.db.acall(lambda conn, p=project_id: get_project(conn, p))
        state.watcher.watch(project)
        await state.bus.publish("project.added", {"project": project.to_json()}, project_id=project.id)
    for name in result.pop("forget"):  # the mailbox moved (Р1): its password is not sent to the new servers
        await asyncio.to_thread(state.secrets.delete, name)
    state.processes.soon()
    await state.db.acall(autostart.load_choices)
    if result.pop("catalog"):
        try:  # loaded already (the settings' audit, beside Н1): a sync that fails does not say «не загружено»
            await state.bus.publish("models.synced", await state.gateway.sync_catalog())
        except Exception:
            log.exception("the catalog's sync after a file of settings was loaded failed")
    counts = {a: sum(1 for p in result["parts"] for i in p["items"] if i["action"] == a) for a in ("add", "change")}
    await state.bus.publish("settings.imported", {"parts": [p["id"] for p in result["parts"]], **counts})
    return result


async def _load(request: Request, body: Loaded, client: Client, ticket: str | None, *, apply: bool) -> dict:
    _app_only(client)
    state = request.app.state
    unlocked = state.lock.is_open(ticket)
    chosen = set(body.parts) if body.parts is not None else None
    by = f"{client.name} (импорт)"  # stored as who made the change  # i18n: keep
    data, builtin = body.data, False
    if body.builtin:  # (80.4) AFO's own pack: read from its own folder, never taken as the window sent it
        data, builtin = await asyncio.to_thread(packs.builtin_data, body.builtin), True
        if data is None:
            raise HTTPException(status_code=404, detail="no such pack")
    root = getattr(state, "skills_root", None)
    try:
        result = await state.db.acall(
            lambda conn: portable.load(conn, data, apply=apply, unlocked=unlocked, chosen=chosen, by=by,
                                       skills_root=root, builtin=builtin))  # fmt: skip
    except portable.PortableError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(data.get("pack"), dict):  # (80.2) what the pack needs that this computer lacks
        result["pack"] = packs.shown(data["pack"], await packs.missing(state, data["pack"]), builtin)
    if not apply:
        del result["added_projects"], result["catalog"], result["forget"]
    return result

"""(76.1) The catalog of connections (hub/connectors.py) - what each is and whether it is here - and connecting one:
the calendar's private link (a secret, kept as a key: the Connections' lock open), an outside server of the catalog
started by AFO itself with its version pinned; a personal one opened to cloud models (В4); a catalog server's writing
turned on (76.6); a chat's own connections (76.7)."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from common.i18n import tr

from .. import calendar as cal
from .. import connectors as cx
from .. import mail, telegram, web, websearch
from .. import mcp_client as mc
from ..auth import Client
from .connections import Ticket, _app_only, _open
from .deps import own_conversation, require_client

router = APIRouter()


class Connect(BaseModel):
    link: str = Field("", max_length=4000)  # the calendar's private link
    folder: str = Field("", max_length=1000)  # the repository «Git» reads


class Switch(BaseModel):
    allowed: bool


class ChatSwitch(BaseModel):
    enabled: bool


async def views(state: Any) -> list[dict[str, Any]]:
    """Every catalog entry as the window shows it: here or what it needs, connected, opened to the cloud."""
    secrets = state.secrets

    def read(conn):
        servers = {s["catalog"]: s for s in mc.servers(conn) if s.get("catalog")}
        classes = {cid: mc.tool_classes(conn, s["name"]) for cid, s in servers.items()}
        return mail.account(conn) is not None, telegram.linked_chat(conn) is not None, cx.cloud_allowed(conn), \
            servers, classes  # fmt: skip

    has_mail, linked, cloud, servers, classes = await state.db.acall(read)
    engine = await websearch.engine(secrets, state.db) if secrets is not None else None
    out = []
    for entry in cx.CATALOG:
        cid, server, missing = entry["id"], None, []
        if cid == "mail":
            connected = has_mail and bool(secrets is not None and secrets.get(mail.PASSWORD))
        elif cid == "calendar":
            connected = state.calendar.connected()
        elif cid == "web":
            connected = engine is not None
        elif cid == "telegram":
            connected = linked and bool(secrets is not None and secrets.get(telegram.TOKEN))
        else:
            server = servers.get(cid)
            connected = server is not None
            missing = await asyncio.to_thread(cx.missing_runner, entry)
        if entry["kind"] == "builtin" and not connected:
            missing = [entry["needs"]]
        shown = cx.shown(entry, ready=not missing, connected=connected, missing=missing, cloud=cloud.get(cid, False))
        if server is not None:
            writing = [t for t, c in entry["tools"].items() if c not in cx.READING_CLASSES]
            shown |= {"server": server["name"], "state": state.mcp.status.get(server["name"], {}).get("state", ""),
                      "writing": any(classes[cid].get(t, "off") != "off" for t in writing),
                      "folder": server["args"][-1] if cid == "git" and server["args"] else ""}  # fmt: skip
        out.append(shown)
    return out


def _entry(connector_id: str) -> dict[str, Any]:
    entry = cx.get(connector_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=tr("нет такого подключения"))
    return entry


async def _said(state: Any) -> dict[str, Any]:
    found = await views(state)
    await state.bus.publish("connectors.changed", {"connectors": [c["id"] for c in found if c["connected"]]},
                            persist=False)  # fmt: skip
    return {"connectors": found}


@router.get("/v1/connectors")
async def list_connectors(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    return {"connectors": await views(request.app.state)}


@router.post("/v1/connectors/{connector_id}")
async def connect(connector_id: str, body: Connect, request: Request,
                  client: Annotated[Client, Depends(require_client)], ticket: Ticket = None) -> dict:  # fmt: skip
    """Connected - or what it needs, in words. A link or a program started: only with the Connections open."""
    await _open(request, client, ticket)
    state, entry = request.app.state, _entry(connector_id)
    if connector_id == "calendar":
        try:
            link = cal.check_link(body.link)
            cal.parse(await cal.fetch(link))  # a link that gives no calendar is said now, not at the first question
        except (cal.CalendarError, web.Refused) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        state.secrets.set(cal.LINK, link)
        state.calendar.forget()
        return await _said(state)
    if entry["kind"] == "builtin":  # mail, the web search, Telegram: set up in their own cards; here - whether they are
        shown = next(c for c in await views(state) if c["id"] == connector_id)
        if not shown["connected"]:
            raise HTTPException(status_code=422, detail=shown["missing"][0])
        return {"connectors": await views(state)}
    missing = await asyncio.to_thread(cx.missing_runner, entry)
    if missing:
        raise HTTPException(status_code=422, detail=tr(cx.NEEDS[missing[0]]))
    folder = ""
    if "{folder}" in entry["args"]:
        folder = body.folder.strip()
        if not folder or not cx.repository(Path(folder)):
            raise HTTPException(status_code=422, detail=tr("нужна папка репозитория Git"))
    argv = cx.command_of(entry, folder, str(state.browser_profile))

    def add(conn):
        if any(s.get("catalog") == connector_id for s in mc.servers(conn)):
            raise mc.McpError(tr("уже подключено"))
        taken = {s["name"] for s in mc.servers(conn)}
        name = next(n for n in (connector_id, *(f"{connector_id}-{i}" for i in range(2, 50))) if n not in taken)
        return mc.add_server(conn, {"name": name, "argv": argv, "catalog": connector_id})

    try:
        server = await state.db.acall(add)
    except mc.McpError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await state.bus.publish("mcp.added", {"server": server["name"], "target": mc.target_text(server)})
    await state.mcp.connect(server)
    return await _said(state)


@router.delete("/v1/connectors/{connector_id}")
async def disconnect(connector_id: str, request: Request, client: Annotated[Client, Depends(require_client)],
                     ticket: Ticket = None) -> dict:  # fmt: skip
    await _open(request, client, ticket)
    state, entry = request.app.state, _entry(connector_id)
    if connector_id == "calendar":
        state.secrets.delete(cal.LINK)
        state.calendar.forget()
    elif entry["kind"] == "builtin":
        raise HTTPException(status_code=422, detail=tr("это подключение выключается в своём разделе «Подключений»"))
    else:
        found = await state.db.acall(lambda conn: [s["name"] for s in mc.servers(conn)
                                                   if s.get("catalog") == connector_id])  # fmt: skip
        for name in found:
            await state.mcp.disconnect(name)
            await state.db.acall(lambda conn, name=name: mc.remove_server(conn, name))
    return await _said(state)


def _browser_server(conn) -> dict[str, Any] | None:
    return next((s for s in mc.servers(conn) if s.get("catalog") == "browser"), None)


@router.post("/v1/connectors/browser/login")
async def browser_login(request: Request, client: Annotated[Client, Depends(require_client)],
                        ticket: Ticket = None) -> dict:  # fmt: skip
    """(78.3) «Войти самому»: the agent's browser's own profile in a window of its own - the person signs in to their
    sites there; the agent's browser waits while the window is open (one profile, one browser) and goes on after."""
    await _open(request, client, ticket)
    state = request.app.state
    program = await asyncio.to_thread(cx.browser_program)
    if program is None:
        raise HTTPException(status_code=422, detail=tr(cx.NEEDS["edge"]))
    going = getattr(state, "browser_login", None)
    if going is not None and going.poll() is None:
        raise HTTPException(status_code=409, detail=tr("окно для входа уже открыто"))
    server = await state.db.acall(_browser_server)
    if server is not None:
        await state.mcp.disconnect(server["name"])
    window = await asyncio.to_thread(cx.open_profile, program, state.browser_profile)
    state.browser_login = window

    async def back() -> None:  # the window closed: the agent's browser takes its profile again
        await asyncio.to_thread(window.wait)
        if server is not None and server["enabled"]:
            await state.mcp.connect(server)
        await _said(state)

    state.browser_back = asyncio.create_task(back())
    return {**await _said(state), "opened": True}


@router.post("/v1/connectors/browser/clear")
async def browser_clear(request: Request, client: Annotated[Client, Depends(require_client)],
                        ticket: Ticket = None) -> dict:  # fmt: skip
    """(78.3) «Очистить профиль»: every sign-in of the agent's browser gone - its profile's folder deleted."""
    await _open(request, client, ticket)
    state = request.app.state
    going = getattr(state, "browser_login", None)
    if going is not None and going.poll() is None:
        raise HTTPException(status_code=409, detail=tr("закройте окно браузера, где вы входили, и повторите"))
    server = await state.db.acall(_browser_server)
    if server is not None:
        await state.mcp.disconnect(server["name"])
    try:
        if state.browser_profile.exists():
            await asyncio.to_thread(shutil.rmtree, state.browser_profile)
    except OSError as exc:
        raise HTTPException(status_code=409, detail=tr("профиль занят: закройте окна браузера и повторите")) from exc
    finally:
        if server is not None and server["enabled"]:
            await state.mcp.connect(server)
    return await _said(state)


@router.put("/v1/connectors/{connector_id}/cloud")
async def set_cloud(connector_id: str, body: Switch, request: Request,
                    client: Annotated[Client, Depends(require_client)], ticket: Ticket = None) -> dict:  # fmt: skip
    """(В4) A personal connection opened to cloud models - or closed again (the default)."""
    await _open(request, client, ticket)
    state = request.app.state
    _entry(connector_id)
    await state.db.acall(lambda conn: cx.set_cloud(conn, connector_id, body.allowed))
    return await _said(state)


@router.put("/v1/connectors/{connector_id}/writing")
async def set_writing(connector_id: str, body: Switch, request: Request,
                      client: Annotated[Client, Depends(require_client)], ticket: Ticket = None) -> dict:  # fmt: skip
    """(76.6) A catalog server's writing tools turned on - each then asked as its class says - or off again."""
    await _open(request, client, ticket)
    state, entry = request.app.state, _entry(connector_id)
    server = await state.db.acall(lambda conn: next((s for s in mc.servers(conn) if s.get("catalog") == connector_id),
                                                    None))  # fmt: skip
    if entry["kind"] != "mcp" or server is None:
        raise HTTPException(status_code=409, detail=tr("подключение не запущено"))
    for tool, cls in entry["tools"].items():
        if cls not in cx.READING_CLASSES:
            await state.mcp.set_class(server["name"], tool, cls if body.allowed else "off")
    return await _said(state)


@router.get("/v1/conversations/{conversation_id}/connectors")
async def chat_connectors(conversation_id: str, request: Request,
                          client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    """(76.7) The connections this chat may use - each on or off for it; a personal one closed to the cloud says so."""
    await own_conversation(request, client, conversation_id)
    state = request.app.state
    connected = [c for c in await views(state) if c["connected"] and (c["tools"] or c["kind"] == "mcp")]
    off = await state.db.acall(lambda conn: cx.chat_off(conn, conversation_id))
    own = [{"id": s, "name": s, "on": s not in off, "personal": False, "cloud": True}
           for s in state.mcp.ready() if s not in {c.get("server") for c in connected}]  # fmt: skip
    return {"connectors": [{"id": c.get("server") or c["id"], "name": c["name"], "on": (c.get("server") or c["id"])
                            not in off, "personal": c["personal"], "cloud": c["cloud"] or not c["personal"]}
                           for c in connected] + own}  # fmt: skip


@router.put("/v1/conversations/{conversation_id}/connectors/{connector}")
async def set_chat_connector(conversation_id: str, connector: str, body: ChatSwitch, request: Request,
                             client: Annotated[Client, Depends(require_client)]) -> dict:  # fmt: skip
    _app_only(client)
    await own_conversation(request, client, conversation_id)
    state = request.app.state
    await state.db.acall(lambda conn: cx.set_chat(conn, conversation_id, connector, body.enabled))
    await state.bus.publish("connectors.chat", {"conversation_id": conversation_id, "connector": connector,
                                                "enabled": body.enabled}, persist=False)  # fmt: skip
    return await chat_connectors(conversation_id, request, client)

"""/v1/programs - the programs of this computer and what the autonomous agent may control (D43). The desktop app's
alone: an agent or an MCP client neither reads the list nor decides for itself."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from common.i18n import tr

from .. import programs
from ..auth import APP_CLIENT, Client
from ..db.database import utc_now
from .deps import require_client

router = APIRouter(prefix="/v1")


def require_app(client: Annotated[Client, Depends(require_client)]) -> Client:
    if client.name != APP_CLIENT:
        raise HTTPException(status_code=403, detail="only the desktop app decides which programs the agent may use")
    return client


class Change(BaseModel):
    decision: str | None = None  # allow / deny / null - not decided (no)
    later: bool = False  # "decide later": stop asking, still not allowed


class Added(BaseModel):
    path: str


@router.get("/programs")
async def list_all(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict[str, Any]:
    catalog = request.app.state.programs
    found, offer = await request.app.state.db.acall(lambda conn: (programs.list_programs(conn), programs.offer(conn)))
    return {
        "programs": found,
        "scanning": catalog.scanning,
        "scanned_at": catalog.scanned_at,
        "error": catalog.error,
        "offer": offer,
    }


@router.post("/programs/scan", status_code=202)
async def scan(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict[str, bool]:
    """A look now; what it finds comes as `programs.scanned` (and `programs.found` for new programs)."""
    catalog = request.app.state.programs
    if not catalog.scanning:
        asyncio.create_task(catalog.scan())  # noqa: RUF006 - the catalog's lock keeps it to one; the bus reports it
    return {"scanning": True}


@router.put("/programs/{pid}")
async def change(pid: str, body: Change, request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    db, bus = request.app.state.db, request.app.state.bus
    if body.later:
        found = await db.acall(lambda conn: programs.put_off(conn, pid))
        if found is None:
            raise HTTPException(status_code=404, detail="no such program")
        return found
    if body.decision is not None and body.decision not in programs.DECISIONS:
        raise HTTPException(status_code=422, detail="decision is allow, deny or null")
    now = utc_now()
    found = await db.acall(lambda conn: programs.decide(conn, pid, body.decision, client.name, now))
    if found is None:
        raise HTTPException(status_code=404, detail="no such program")
    await bus.publish("program.decided", {"id": pid, "name": found["name"], "decision": body.decision})
    return found


@router.post("/programs", status_code=201)
async def add(body: Added, request: Request, response: Response, client: Annotated[Client, Depends(require_app)]):
    """A program the look does not see (portable, without a shortcut): an .exe the user picked; on a Mac its .app -
    known then by its executable, named as the Mac names it (M5.2в)."""
    path = os.path.normpath(body.path)
    if sys.platform == "darwin" and path.lower().endswith(".app"):
        from ..programs_mac import languages, mac_app

        found = await asyncio.to_thread(lambda: mac_app(Path(path), languages()))
        if found is None:
            raise HTTPException(status_code=422, detail=tr("это не программа: выберите программу .app"))
        if programs.system_part(found.exe):  # never the agent's (M5.4): the window says what it is, by its name
            raise HTTPException(status_code=422, detail={
                "code": "system_part", "name": found.name,
                "message": f"«{found.name}» is a part of macOS itself, not a program for the agent"})  # fmt: skip
        path, name = found.exe, found.name
    else:
        if not path.lower().endswith(".exe") or not os.path.isfile(path):
            raise HTTPException(status_code=422, detail=tr("это не программа: выберите файл .exe"))
        name = (await asyncio.to_thread(programs.file_info, path)).get("FileDescription") or os.path.splitext(
            os.path.basename(path)
        )[0]
    now = utc_now()
    found, new = await request.app.state.db.acall(lambda conn: programs.add_manual(conn, path, name, now))
    if not new:
        response.status_code = 200
    else:
        await request.app.state.bus.publish("programs.scanned", {"added": found["id"]}, persist=False)
    return found


@router.delete("/programs/{pid}", status_code=204)
async def remove(pid: str, request: Request, client: Annotated[Client, Depends(require_app)]) -> Response:
    """Only a program added by hand; the ones the look finds are decided, not removed."""
    if not await request.app.state.db.acall(lambda conn: programs.remove_manual(conn, pid)):
        raise HTTPException(status_code=404, detail="no hand-added program with that id")
    await request.app.state.bus.publish("programs.scanned", {"removed_manual": pid}, persist=False)
    return Response(status_code=204)


@router.get("/computer/access")
async def computer_access(client: Annotated[Client, Depends(require_app)]) -> dict[str, Any]:
    """What the agent at the desktop needs of this computer's own settings (M5.3б): on a Mac its two permissions,
    each as the Mac names it, given or not; Windows needs none."""
    if sys.platform != "darwin":
        return {"needed": False, "permissions": []}
    from .. import computer_mac

    return {"needed": True, "permissions": await asyncio.to_thread(computer_mac.access_now)}


@router.post("/computer/access/{kind}", status_code=204)
async def ask_computer_access(kind: str, client: Annotated[Client, Depends(require_app)]) -> Response:
    """The person's click in the window: the Mac's own question (AFO put in the setting's list), then the pane."""
    if sys.platform != "darwin":
        raise HTTPException(status_code=404, detail="this computer needs no permission for that")
    from .. import computer_mac

    if kind not in computer_mac.PANES:
        raise HTTPException(status_code=404, detail=f"no such permission: {kind}")
    await asyncio.to_thread(computer_mac.ask_access, kind)
    return Response(status_code=204)


@router.post("/programs/offer/dismiss", status_code=204)
async def dismiss_offer(request: Request, client: Annotated[Client, Depends(require_app)]) -> Response:
    """The list was offered after the first look: not again."""
    await request.app.state.db.acall(programs.dismiss_offer)
    return Response(status_code=204)

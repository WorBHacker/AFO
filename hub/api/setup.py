"""/v1/setup - the first-run wizard (stage 10.2, D37; hub/setup.py). The desktop app only: it puts programs on the
computer.

GET - this computer (graphics cards, the build it wants, RAM and page file) and whether the engine is there; GET
/models - the first model to offer for each purpose; POST /engine - llama.cpp and llama-swap from GitHub (the build
named, or the one recommended), progress as `setup.progress` events; POST /engine/cancel; POST /check - the window
has come: what local models need looked at, AFO's own engine fetched when it lacks something (39.1).
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from pydantic import BaseModel

from common.i18n import tr

from .. import engines, hf
from .. import model_install as mi
from ..auth import Client
from ..setup import BUILDS
from .llama import require_app

router = APIRouter(prefix="/v1/setup")


class Engine(BaseModel):
    build: str = ""  # '' - the one this computer's card wants


@router.get("")
async def state(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    return await request.app.state.setup.state()


@router.post("/check")
async def check(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    """The window has come (39.1): what local models need looked at again; AFO's own engine missing - fetched."""
    found = await request.app.state.resources.check()
    return {"resources": found, "job": dict(request.app.state.setup.job)}


@router.get("/models")
async def first_models(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        return {"models": await request.app.state.setup.first_models()}
    except (hf.HubError, mi.InstallError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/engine")
async def engine(request: Request, body: Engine, client: Annotated[Client, Depends(require_app)]) -> dict:
    setup = request.app.state.setup
    wanted = await setup.wanted()
    build = body.build or wanted["build"]
    why = (wanted.get("options") or {}).get(build, "")
    if why:  # (95.3) a build this card cannot run: its models would not start
        raise HTTPException(status_code=422, detail=why)
    try:
        return {"job": setup.start(build)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class Update(BaseModel):
    target: Literal["checked", "newest"] = "checked"  # 12б: the build AFO was checked on, or the newest
    build: str = ""  # (95.4) another build of it - «Настройки → Модели» → «Движок моделей»; '' - the running one's


@router.get("/update")
async def update_info(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    """The llama.cpp build running against the one AFO was checked on, and the newest of its kind (10.4, 12а)."""
    try:
        return await request.app.state.setup.update_info()
    except engines.EngineError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/update")
async def update(request: Request, client: Annotated[Client, Depends(require_app)],
                 body: Annotated[Update | None, Body()] = None) -> dict:  # fmt: skip
    """Another llama.cpp beside the running one (12б): the checked build («Поставить проверенную», «Обновить»), or
    the newest by the person's word; 409 when there is nothing to change."""
    setup = request.app.state.setup
    target = (body or Update()).target
    try:
        found = await setup.update_info()
    except engines.EngineError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if not found["build"]:
        raise HTTPException(status_code=409, detail=tr("не найден llama-server, который можно обновить"))
    build = (body.build if body else "") or found["build"]
    if build != found["build"]:  # (95.4) another build of the checked version, chosen by the person
        why = ((await setup.wanted()).get("options") or {}).get(build)
        if why is None:
            raise HTTPException(status_code=422, detail=tr("сборка — одна из {builds}", builds=", ".join(BUILDS)))
        if why:
            raise HTTPException(status_code=422, detail=why)
        return {"job": setup.start(build, update=True)}
    if target == "checked" and found["state"] == "checked":
        raise HTTPException(status_code=409, detail=tr("проверенная сборка уже стоит"))
    if target == "newest" and found["latest"] and not found["newest_newer"]:  # GitHub silent: the job will say why
        raise HTTPException(status_code=409, detail=tr("новее сборки нет"))
    return {"job": setup.start(found["build"], update=True, newest=target == "newest")}


@router.post("/engine/cancel")
async def cancel(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    request.app.state.setup.cancel()
    return {"job": dict(request.app.state.setup.job)}

"""/v1/autostart - starting by itself (Q8): the hub at Windows login, llama-swap with the hub; and where things are
(10.3): llama-swap's config and what starts it - chosen in the window, or the defaults - and LocalChat's own folders.
The desktop app only."""

from __future__ import annotations

import asyncio
import os
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from common.i18n import tr
from common.paths import app_home

from .. import autostart, llama_config
from ..auth import APP_CLIENT, Client
from .deps import require_client

router = APIRouter(prefix="/v1")


class Change(BaseModel):
    login: bool | None = None
    llama_swap: bool | None = None
    llama_swap_config: str | None = Field(default=None, max_length=400)  # '' - back to the default
    llama_swap_start: str | None = Field(default=None, max_length=400)


def _app_only(client: Client) -> None:
    if client.name != APP_CLIENT:
        raise HTTPException(status_code=403, detail="only the desktop app changes how AFO starts")


def _looked(state) -> dict:
    """What the state says of the disk, the registry and the running llama-swap - read in a thread (the settings'
    audit, Н56: a config on a sleeping disk or a network folder, the registry, held the hub's loop)."""
    script = autostart.llama_swap_script()
    config = llama_config.config_path()
    other = autostart.login_other(state.run_store.get())  # another AFO copy starts at login (2026-11-27)
    url = state.settings.llama_swap_url
    running = autostart.running_llama_swap(url) if autostart.local_port(url) is not None else None
    # (the settings' audit, Н10) the config llama-swap runs with, when it is not the one chosen: it reads its config
    # only when it starts, and the hub reads and writes the chosen one
    other_config = running is not None and os.path.normcase(str(running[1])) != os.path.normcase(str(config))
    return {
        "login": autostart.login_enabled(state.run_store),
        "login_command": autostart.login_command(),
        "login_other": str(other) if other is not None else "",
        "login_other_gone": other is not None and not other.is_dir(),
        "llama_swap_config_running": str(running[1]) if other_config else "",
        "llama_swap_script": str(script),
        "llama_swap_found": script.is_file(),
        "llama_swap_script_source": autostart.start_source(),
        "llama_swap_config": str(config),
        "llama_swap_config_found": config.is_file(),
        "llama_swap_config_source": llama_config.config_source(),
        "data_dir": str(state.settings.paths.root),
        "home": str(app_home()),
    }


async def _state(request: Request) -> dict:
    state = request.app.state
    await autostart.find_running(state.db, state.settings.llama_swap_url)  # a llama-swap started since: its paths
    found = await asyncio.to_thread(_looked, state)
    found["llama_swap"] = await state.db.acall(autostart.llama_swap_wanted)
    running = found["llama_swap_config_running"]
    # why AFO may not start llama-swap again itself (step О8 г): the window said only «перезапустите его» - by hand,
    # with no word why its own button was not there
    why = await state.swap_keeper.not_restartable() if running else ""
    found["llama_swap_restart"] = bool(running) and not why
    found["llama_swap_restart_why"] = why
    return found


def _not_overridden(variable: str, what: str) -> None:
    """(The settings' audit, Н47) a choice an environment variable overrides is refused: it was saved, did nothing,
    and lay hidden in the settings to take over the day the variable goes."""
    if os.environ.get(variable):
        said = tr("{what} задан переменной окружения {name} — выбор здесь не действует, пока она задана", what=what,
                  name=variable)  # fmt: skip
        raise HTTPException(status_code=409, detail=said)


async def _checked(path: str, kinds: tuple[str, ...], what: str) -> str:
    """A chosen file: it exists and is of its kind, a config parses ('' passes - the default comes back) - as a file
    of settings is checked (hub/portable.py), off the hub's loop."""
    try:
        return await asyncio.to_thread(autostart.checked_choice, path, kinds, what)
    except autostart.ChoiceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/autostart")
async def get_autostart(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    _app_only(client)
    return await _state(request)


@router.put("/autostart")
async def set_autostart(body: Change, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    _app_only(client)
    state = request.app.state
    # before anything is changed; a choice taken back ('') goes: it clears what would take over without the variable
    if body.llama_swap_config:
        _not_overridden(llama_config.CONFIG_ENV, tr("Конфиг llama-swap"))
    if body.llama_swap_start:
        _not_overridden(autostart.LLAMA_SWAP_START_ENV, tr("Запуск llama-swap"))
    if body.login is not None:  # the registry (a LaunchAgent's file on a Mac), off the hub's loop (N1 г)
        await asyncio.to_thread(autostart.set_login, state.run_store, body.login)
    if body.llama_swap is not None:
        await state.db.acall(lambda conn: autostart.set_llama_swap_wanted(conn, body.llama_swap))
        if body.llama_swap:  # (the settings' audit, Н46) turned on: brought up now, not at the hub's next start
            state.swap_keeper.soon("the switch turned on")
    if body.llama_swap_config is not None:
        chosen = await _checked(body.llama_swap_config, autostart.CONFIG_KINDS, tr("Конфиг llama-swap"))
        await state.db.acall(lambda conn: autostart.set_choice(conn, llama_config.CONFIG_SETTING, chosen))
        await state.gateway.sync_catalog()  # the models of that config
    if body.llama_swap_start is not None:
        chosen = await _checked(body.llama_swap_start, autostart.START_KINDS, tr("Запуск llama-swap"))
        await state.db.acall(lambda conn: autostart.set_choice(conn, autostart.START_SETTING, chosen))
    found = await _state(request)
    await state.bus.publish("autostart.changed", {"login": found["login"], "llama_swap": found["llama_swap"]})
    return found


@router.post("/autostart/llama-swap/restart")
async def restart_llama_swap(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """llama-swap started again with the config chosen (the settings' audit, Н10): it reads its config only when it
    starts. 409 in words when AFO does not start it, or another AFO hub goes through it."""
    _app_only(client)
    state = request.app.state
    try:
        await state.swap_keeper.restart()
    except autostart.ChoiceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    found = await _state(request)
    await state.bus.publish("autostart.changed", {"login": found["login"], "llama_swap": found["llama_swap"]})
    return found

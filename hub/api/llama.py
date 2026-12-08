"""/v1/llama - a local model's launch settings in llama-swap's config.yaml (stage 8.5, D39, Q25; hub/llama_config.py).
The desktop app's alone: it decides how the user's models start.

GET lists the models with their settings, files and a memory estimate's inputs; PUT changes one model (a copy of the
file first, then the check that llama-swap reads it again - or the copy back); POST .../trial loads the model and asks
it one short question, and takes its last write back when it does not start - the whole copy while nobody else has
written the file since, else only the model's own lines (`_take_back`); POST /restore takes back any copy.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from common.gguf import GGUFError, model_info
from common.i18n import tr
from common.llama_memory import draft_load, estimate, moe_load

from .. import llama_config, store
from ..auth import APP_CLIENT, Client
from ..gpu_card import BUTTON, ask_as
from ..tuning import RELOADING, server_path
from .deps import require_client
from .model_settings import run_check

log = logging.getLogger("hub.llama")
router = APIRouter(prefix="/v1/llama")
PROVIDER = "llama-swap"
TRIAL_RETRY_S = 2.0  # a trial that met llama-swap stopping its models is asked again after this long, once (ВО18)


def require_app(client: Annotated[Client, Depends(require_client)]) -> Client:
    if client.name != APP_CLIENT:
        raise HTTPException(status_code=403, detail="only the desktop app changes how local models start")
    return client


def _read(path: Path) -> str:
    """The config for a change of it: one not in UTF-8 is not changed - 422, in words (ВО16: it was a 500)."""
    try:
        return llama_config.read(path)
    except OSError as exc:
        raise HTTPException(status_code=404, detail=f"llama-swap's config is not readable: {exc}") from exc
    except llama_config.ConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _shown(path: Path) -> tuple[str, str]:
    """The config for the list, and what is wrong with the file ('' - nothing): one not in UTF-8 is shown too."""
    try:
        return llama_config.shown(path)
    except OSError as exc:
        raise HTTPException(status_code=404, detail=f"llama-swap's config is not readable: {exc}") from exc


def _files(view: dict[str, Any]) -> dict[str, Any]:
    """What the window's memory estimate needs from the model's files (their headers only)."""
    out: dict[str, Any] = {}
    if view.get("file"):
        try:
            out["info"] = model_info(Path(view["file"]))
        except (OSError, GGUFError) as exc:
            out["file_error"] = str(exc)
    if view.get("mmproj"):
        try:
            out["mmproj_bytes"] = Path(view["mmproj"]).stat().st_size
        except OSError:
            out["mmproj_bytes"] = 0
    if (view.get("spec") or {}).get("draft"):  # the draft model guessing ahead takes its share too (42.2)
        try:
            out["draft_info"] = model_info(Path(view["spec"]["draft"]))
        except (OSError, GGUFError) as exc:
            out["draft_error"] = str(exc)
    return out


async def _listing(request: Request) -> dict[str, Any]:
    path = llama_config.config_path()
    text, problem = await asyncio.to_thread(_shown, path)  # (models step 12d) a file on a slow disk holds no loop
    try:
        ids = list(llama_config.model_blocks(text))
    except llama_config.ConfigError as exc:  # a file in another encoding altogether: that is what is wrong with it
        raise HTTPException(status_code=422, detail=problem or str(exc)) from exc
    views = []
    for model_id in ids:  # a block the hub cannot read is said on its own row; the others still show (2026-10-28)
        try:
            views.append(llama_config.model_view(text, model_id))
        except llama_config.ConfigError as exc:
            views.append({"id": model_id, "name": model_id, "engine": "other", "editable": False, "ttl": 0,
                          "command": "", "problem": str(exc)})  # fmt: skip
    for view in views:
        view.update(await asyncio.to_thread(_files, view))
    status = request.app.state.status.latest or {}
    unified = bool((status.get("gpu") or {}).get("unified"))
    for view in views:
        view["unified"] = unified  # a Mac's chip (M2.2): the window's estimate says its graphics and processor
    copies = await asyncio.to_thread(llama_config.backups, path)  # the folder, off the hub's loop (N1 г)
    return {"path": str(path), "models": views, "vram_total_mib": (status.get("gpu") or {}).get("vram_total_mib"),
            # the user's (38.3); on a Mac's chip the RAM's too (M2.2)
            "vram_reserve_gib": request.app.state.installer.card_reserve(status or None),
            "backups": [p.name for p in copies],
            **({"problem": problem} if problem else {})}  # the whole file's: it is shown, and not changed  # fmt: skip


@router.get("/models")
async def models(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    return await _listing(request)


async def _verify(request: Request, ids: list[str], context: tuple[str, str] | None) -> tuple[bool, str]:
    """Whether llama-swap read the file just written. A write that changed no context it tells - a flag, the ttl, a
    copy put back - has no sign of its own in llama-swap's list: it counts as read not sooner than llama-swap could
    have looked at the file (ВО18: `WATCH_S`, the tuning's own wait). Said «verified» at once, a trial right after the
    save met llama-swap stopping its models - and the good change went back - or the model still loaded with the old
    settings: a false «ok»."""
    watch_s = 0.0 if context else llama_config.WATCH_S
    return await llama_config.reloaded(request.app.state.settings.llama_swap_url, ids, context, watch_s=watch_s)


class Change(BaseModel):
    changes: dict[str, Any]


@router.put("/models/{model_id}")
async def change(request: Request, model_id: str, body: Change, client: Annotated[Client, Depends(require_app)]):
    path = llama_config.config_path()
    async with llama_config.writing():  # 34.4: an install or the tuning does not write in between
        text = await asyncio.to_thread(_read, path)
        build = None
        if body.changes.get("moe_cache_mib"):  # 44.5: only for a build that has --moe-cache-mib - its --help says
            build = await asyncio.to_thread(llama_config.server_flags, server_path(text))
        try:
            new = llama_config.edit(text, model_id, body.changes, build=build)
        except llama_config.ConfigError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if new == text:
            return {"changed": False, "verified": True, "backup": "", **await _listing(request)}
        backup = await asyncio.to_thread(llama_config.write, path, new)
        ids = list(llama_config.model_blocks(new))
        # the sign that llama-swap read this write: the context it tells of the model, where the write changed it -
        # what the block's metadata says now, not what was asked for (ВО17: it tells nothing of the command's `-c`)
        told = llama_config.told_context(new, model_id)
        context = (model_id, told) if told is not None and told != llama_config.told_context(text, model_id) else None
        verified, problem = await _verify(request, ids, context)
        if not verified and problem != tr(llama_config.NOT_ANSWERING):  # it read the file, something is wrong: undo
            await asyncio.to_thread(llama_config.restore, path, backup)
            raise HTTPException(status_code=502, detail=tr("llama-swap не принял правку ({problem}) — конфиг возвращён",
                                                           problem=problem))  # fmt: skip
    # a failed trial of this model takes this write back (`_take_back`): its copy, and the file as this write left it
    request.app.state.llama_trial = (model_id, backup, llama_config.fingerprint(new))
    await request.app.state.bus.publish("llama.config", {"model_id": model_id, "changes": body.changes,
                                                         "backup": backup.name, "verified": verified})  # fmt: skip
    await request.app.state.gateway.sync_catalog()  # the catalog shows the new context
    return {"changed": True, "verified": verified, "problem": problem, "backup": backup.name,
            **await _listing(request)}  # fmt: skip


@router.post("/models/{model_id}/trial")
async def trial(request: Request, model_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    """The model started with its settings and asked one short question. When it does not answer and its settings
    were changed by the last write, that write is taken back (Q25; `_take_back`: `restored` - the copy's name, or
    `not_restored` - why nothing came back, in words); when it answers, that write's copy is let go - a later failure
    is not those settings'. When it answers with settings the memory estimate says do not fit, `over` says so: the
    video card's driver lent it shared memory, it is several times slower (stage 28). A trial that meets llama-swap
    stopping its models («group is shutting down»: it rereads the file, or lets another model go) is not these
    settings failing (ВО18): it is asked once more after a pause, and only then judged."""
    state = request.app.state
    model = await state.db.acall(lambda conn: store.get_model(conn, f"{PROVIDER}/{model_id}"))
    if model is None or not model["enabled"]:
        raise HTTPException(status_code=404, detail=f"llama-swap does not offer {model_id} now")
    tried = getattr(state, "llama_trial", None)  # the write this trial tries: read before the check's minutes
    ask_as(BUTTON)  # the settings' trial: the person's (48.9а)
    result = await run_check(state, model, client)
    if not result.get("ok") and RELOADING in (result.get("error") or ""):
        await asyncio.sleep(TRIAL_RETRY_S)
        result = await run_check(state, model, client)
    if result.get("ok") and (judged := await _estimate(request, model_id)) and judged["verdict"] == "over":
        result["over"] = judged["text"]  # it answered from the shared memory the driver lent it: slower (stage 28)
    if tried and tried[0] == model_id:
        if not result.get("ok"):
            result.update(await _take_back(request, tried))
        elif getattr(state, "llama_trial", None) is tried:  # it starts with them (no newer write came meanwhile)
            state.llama_trial = None
    return result


async def _take_back(request: Request, tried: tuple[str, Path, str]) -> dict[str, str]:
    """A model's settings that did not start, taken back from the copy their write left - `tried`: the model, the
    copy, the file as that write left it (`llama_config.fingerprint`). What the trial's answer says of it: {restored:
    the copy's name}, {not_restored: why, in words}, or {} - nothing is this trial's to take back (another trial did
    it, a newer write of the sheet came while this one went on, or the model's lines are the copy's already).

    The file as that write left it - the whole copy comes back. Written since by another (an install, the tuning,
    another model's sheet) - only this model's own lines from the copy, the rest as it is now (the audit of internal
    errors, ВО15: the whole copy took a model installed meanwhile out of the file). The copy gone - ten later writes
    pushed it out - nothing is put back (it was a 500)."""
    state = request.app.state
    model_id, backup, left = tried
    path = llama_config.config_path()
    async with llama_config.writing():  # no other writer between the look at the file and its write
        if getattr(state, "llama_trial", None) is not tried:
            return {}
        state.llama_trial = None
        try:
            copy = await asyncio.to_thread(llama_config.read, backup)
        except OSError:
            return {"not_restored": tr("копии прежних настроек ({backup}) уже нет — настройки модели остались как "
                                       "записаны", backup=backup.name)}  # fmt: skip
        except llama_config.ConfigError:  # (models step 12c) a copy not in UTF-8: said, not a 500
            return {"not_restored": tr("копия прежних настроек ({backup}) сохранена не в UTF-8 — настройки модели "
                                       "остались как записаны", backup=backup.name)}  # fmt: skip
        try:
            now = await asyncio.to_thread(llama_config.read, path)
        except OSError:  # no file to keep anything of: the copy, as before
            now = None
        except llama_config.ConfigError as exc:  # saved since in another encoding: AFO does not change it
            return {"not_restored": tr("прежние настройки не возвращены: {error}", error=exc)}
        if now is None or llama_config.fingerprint(now) == left:
            await asyncio.to_thread(llama_config.restore, path, backup)
            back = copy
        else:
            try:
                back = llama_config.with_block(now, model_id, copy)
            except llama_config.ConfigError as exc:
                return {"not_restored": tr("прежние настройки не возвращены: {error}", error=exc)}
            if back == now:
                return {}
            await asyncio.to_thread(llama_config.write, path, back)  # with a copy of the file as it was, as any write
        await _verify(request, list(llama_config.model_blocks(back)), None)
    await state.bus.publish("llama.config", {"model_id": model_id, "restored": backup.name})
    await state.gateway.sync_catalog()
    return {"restored": backup.name}


async def _estimate(request: Request, model_id: str) -> dict[str, Any] | None:
    """The window's memory estimate (8.5) of the model's settings as the config has them now; None when there is
    nothing to estimate - not llama.cpp's, its file not read, no video card known."""
    try:
        view = llama_config.model_view(await asyncio.to_thread(_read, llama_config.config_path()), model_id)
    except HTTPException, llama_config.ConfigError:
        return None
    view.update(await asyncio.to_thread(_files, view))
    status = request.app.state.status.latest or {}
    total = (status.get("gpu") or {}).get("vram_total_mib")
    if not view.get("editable") or not view.get("info") or not total:
        return None
    return estimate(view["info"], context=view.get("context") or 4096, cache_type=view.get("cache_type") or "f16",
                    gpu_layers=view.get("gpu_layers") or "all", mmproj_bytes=view.get("mmproj_bytes") or 0,
                    mmproj_on_gpu=bool(view.get("mmproj_on_gpu")), vram_total_mib=total,
                    reserve_gib=request.app.state.installer.card_reserve(status), draft=draft_load(view),
                    moe=moe_load(view), unified=bool(status["gpu"].get("unified")))  # fmt: skip


class Restore(BaseModel):
    backup: str


@router.post("/restore")
async def restore(request: Request, body: Restore, client: Annotated[Client, Depends(require_app)]) -> dict:
    path = llama_config.config_path()
    found = next((p for p in await asyncio.to_thread(llama_config.backups, path) if p.name == body.backup), None)
    if found is None:
        raise HTTPException(status_code=404, detail=f"no copy {body.backup!r} beside the config")
    async with llama_config.writing():
        # the copy's text as it is - the mark it may begin with too (ВО23): `write` puts no second one; its line ends
        # too (ВО85). One not in UTF-8 is refused in words (models step 12c: it was a 500)
        try:
            copy = (await asyncio.to_thread(found.read_bytes)).decode("utf-8")
        except OSError as exc:
            raise HTTPException(status_code=404, detail=f"the copy {body.backup!r} is not readable: {exc}") from exc
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=422, detail=tr("копия {backup} сохранена не в UTF-8 — AFO её не "
                                                           "возвращает", backup=body.backup)) from exc  # fmt: skip
        await asyncio.to_thread(llama_config.write, path, copy)  # the current one kept
        request.app.state.llama_trial = None  # the person's own choice of the file: no trial takes a write back now
        text = await asyncio.to_thread(_read, path)
        verified, problem = await _verify(request, list(llama_config.model_blocks(text)), None)
    await request.app.state.bus.publish("llama.config", {"restored": body.backup, "verified": verified})
    await request.app.state.gateway.sync_catalog()
    return {"verified": verified, "problem": problem, **await _listing(request)}

"""/v1/install - local models from Hugging Face into llama-swap (stage 10.1, D37; hub/model_install.py). The desktop
app's alone, like the launch settings (hub/api/llama.py): it decides what runs on the user's computer.

GET /system - this computer as an install sees it (video memory and RAM for a new model, the drives, how many
parameters fit, the memory reserves); PUT /reserve - the user's memory reserves (38.3); GET /catalog - the curated
list with the variant recommended here; GET /search - Hugging Face at large, by words, what for, size and order
(32.5); GET /repo/<a>/<b> - one repository's variants judged. POST /
starts an install; GET /jobs lists them (`lost` - its block is gone from llama-swap's config, 34.4; `forcible` - a
trial waiting for a game, a program or the quiet, «Стабилизация» portion 11); POST
/jobs/<id>/<pause|resume|cancel|trial|sound|now> (resume a lost one - its block written again; trial - one model added
and not tried; now - «Запустить сейчас», a `forcible` trial goes at once); DELETE /jobs/<id> takes an unfinished one
off the list (its files too); DELETE /models/<id> removes an installed model. POST /trial tries the models added
from the drives, one after another in the order added (34.5); POST /trial/stop takes back those not begun.
GET /pictures - the curated picture models (D55, 29.3) with how each runs here; POST /pictures starts one's install
(the picture engine comes with the first); GET /pictures/repo/<a>/<b> - a found model that draws, of a family AFO
knows (47.5): its variants judged with the family's encoders and VAE.
GET /strata - AFO's own Strata and the models it installs through it (45.2в); POST /strata starts one's install.
PUT /strata/<id> - an installed one's Strata settings (45.1в): prepared again and tried.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from common.i18n import tr

from .. import hf, llama_config
from .. import model_install as mi
from ..auth import Client
from .llama import require_app

router = APIRouter(prefix="/v1/install")
MAC = sys.platform == "darwin"


def _installer(request: Request) -> mi.Installer:
    return request.app.state.installer


def _refusal(exc: Exception) -> HTTPException:
    if isinstance(exc, hf.NotForWork):  # (62) the window asks the person and sends it again with `licence_ok`
        return HTTPException(status_code=409, detail=exc.detail())
    status = getattr(exc, "status", 422 if isinstance(exc, llama_config.ConfigError) else 409)
    return HTTPException(status_code=status, detail=str(exc))


class Reserve(BaseModel):
    vram_gib: float
    ram_gib: float


@router.get("/system")
async def system(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    return await _system(request)


@router.put("/reserve")
async def set_reserve(body: Reserve, request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    """The memory a model may not count on (38.3): the user's own; this computer as an install sees it after."""
    try:
        await _installer(request).set_reserve(body.vram_gib, body.ram_gib)
    except mi.InstallError as exc:
        raise _refusal(exc) from exc
    return await _system(request)


def _free_gib(folder: Path) -> float | None:
    try:
        return round(mi._usage(mi._real_place(folder))[1] / mi.GIB, 1)
    except OSError:
        return None


async def _system(request: Request) -> dict:
    installer = _installer(request)
    drives = await asyncio.to_thread(installer.drives)
    try:
        text = await asyncio.to_thread(mi.config_text)
        server = llama_config.server_command(text)
        problem = ""
    except (mi.InstallError, llama_config.ConfigError) as exc:
        server, problem = "", str(exc)
    home = mi.models_home()
    on = next((d for d in drives if str(home).upper().startswith(str(d["root"]).upper()[:2])), None)
    if on is None and MAC:  # no drive letters (M2.4): the free room of the disk the folder really lies on
        on = {"letter": "", "free_gib": await asyncio.to_thread(_free_gib, home)}
    space = installer.space()
    return {"space": space, "fits_params": mi.fits_params(space),  # the search's «поместится» (32.5)
            "reserve": installer.reserve_view(),  # what a model may not count on, the user's (38.3)
            "drives": [{**d, "folder": str(mi.models_root(d))} for d in drives],
            "server": server, "problem": problem, "folder": str(home),  # where a model goes unless told otherwise
            "home": {"folder": str(home), "letter": on["letter"] if on else "", "words": on.get("words", "") if on
                     else "", "kind": on.get("kind", "") if on else "", "free_gib": on["free_gib"] if on else None},
            "token": bool(installer.token()), "purposes": {k: tr(v) for k, v in mi.PURPOSES.items()}}  # fmt: skip


@router.get("/catalog")
async def catalog(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    return {"models": await _installer(request).catalog()}


@router.get("/search")
async def search(request: Request, client: Annotated[Client, Depends(require_app)], q: str = "",
                 task: Literal["", "chat", "code", "vision", "image", "video"] = "",
                 size: Literal["", "fits", "small", "medium", "large", "huge"] = "",
                 sort: Literal["downloads", "trending", "likes", "updated", "new"] = "downloads",
                 plain: bool = False, language: Literal["", "ru", "en"] = "",
                 author: Literal["", "ggml-org", "unsloth", "bartowski", "lmstudio-community", "mradermacher"] = "",
                 build: Literal["", "moe", "dense"] = "",
                 license: Literal["", "free", "work"] = "") -> dict:  # fmt: skip
    """GGUF models on Hugging Face (32.5): by words (none: the most popular), what for, size («fits» - what this
    computer holds), order, and `plain` - none whose refusals were taken out; (41.2) language, who put the files
    there, how the model is built (a mixture of experts or not), its licence (free; or for work, on its terms too)."""
    try:
        found = await _installer(request).search(q.strip()[:100], task=task, size=size, sort=sort, plain=plain,
                                                 language=language, author=author, build=build,
                                                 licence=license)  # fmt: skip
    except hf.HubError as exc:
        raise _refusal(exc) from exc
    return {"models": found}


@router.get("/repo/{author}/{name}")
async def repository(request: Request, author: str, name: str, client: Annotated[Client, Depends(require_app)],
                     fresh: bool = False) -> dict:  # fmt: skip
    installer = _installer(request)
    repo = f"{author}/{name}"
    try:
        if fresh:
            await installer.repository(repo, fresh=True)
        entry = next((e for e in mi.curated() if e["repo"] == repo), None)
        found = await installer.details(repo, entry)
        return {**found, **await installer.closed_of(found, fresh=fresh)}  # (portion 7) closed: said before a click
    except (hf.HubError, mi.InstallError) as exc:
        raise _refusal(exc) from exc


class Install(BaseModel):
    repo: str = Field(min_length=3, max_length=200)
    quant: str = Field(min_length=1, max_length=40)
    projector: bool | None = None  # None: as the model is offered (the catalog's pictures, else none)
    drive: str = Field(default="", max_length=3)
    folder: str = Field(default="", max_length=400)
    name: str = Field(default="", max_length=120)
    licence_ok: bool = False  # (62) the person's «Понимаю, скачать» for a licence that forbids commercial use


@router.post("")
async def install(request: Request, body: Install, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        return {"job": await _installer(request).install(body.model_dump(), client)}
    except (hf.HubError, hf.NotForWork, mi.InstallError, llama_config.ConfigError) as exc:
        raise _refusal(exc) from exc


@router.get("/pictures")
async def pictures(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    installer = _installer(request)
    machine = await asyncio.to_thread(installer.machine)
    return {"models": await installer.picture_catalog(), "machine": machine}


@router.get("/pictures/repo/{author}/{name}")
async def picture_repository(request: Request, author: str, name: str,
                             client: Annotated[Client, Depends(require_app)], fresh: bool = False) -> dict:  # fmt: skip
    """A found model that draws (47.5): its family, its variants judged with the family's encoders and VAE; `fresh`
    («Проверить снова», portion 7) - whether a part is closed, asked again."""
    try:
        return await _installer(request).picture_details(f"{author}/{name}", fresh=fresh)
    except (hf.HubError, mi.InstallError) as exc:
        raise _refusal(exc) from exc


class Pictures(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    repo: str = Field(default="", max_length=200)  # a found model of the set's family and its variant (47.6)
    quant: str = Field(default="", max_length=40)
    drive: str = Field(default="", max_length=3)
    folder: str = Field(default="", max_length=400)
    licence_ok: bool = False  # (62) as Install's


@router.post("/pictures")
async def install_pictures(request: Request, body: Pictures, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        return {"job": await _installer(request).install_pictures(body.model_dump(), client)}
    except (hf.HubError, hf.NotForWork, mi.InstallError, llama_config.ConfigError) as exc:
        raise _refusal(exc) from exc


@router.get("/strata")
async def strata_models(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    """(45.2в) AFO's own Strata and its models, judged for this computer."""
    return await _installer(request).strata_catalog()


class Strata(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    drive: str = Field(default="", max_length=3)
    folder: str = Field(default="", max_length=400)


@router.post("/strata")
async def install_strata(request: Request, body: Strata, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        return {"job": await _installer(request).install_strata(body.model_dump(), client)}
    except (mi.InstallError, llama_config.ConfigError) as exc:
        raise _refusal(exc) from exc


class StrataSettings(BaseModel):
    changes: dict[str, Any]


@router.put("/strata/{model_id}")
async def strata_settings(request: Request, model_id: str, body: StrataSettings,
                          client: Annotated[Client, Depends(require_app)]) -> dict:  # fmt: skip
    """(45.1в) Other settings of a model AFO installed through its Strata: prepared again and tried as an install."""
    try:
        return {"job": await _installer(request).strata_settings(model_id, body.changes, client)}
    except mi.InstallError as exc:
        raise _refusal(exc) from exc


class Local(BaseModel):
    path: str = Field(max_length=600)
    projector: str = Field(default="", max_length=600)
    name: str = Field(default="", max_length=120)


@router.get("/found")
async def found(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    """The models found on the drives (15.1): each with whether it would fit, and its id when the config runs it."""
    installer, scanner = _installer(request), request.app.state.scanner
    space, running = installer.space(), await installer.config_files()
    models = []
    for model in scanner.models:
        shown = {k: v for k, v in model.items() if k != "info"}
        shown["verdict"] = mi.verdict(model["size"], model.get("info"), space)
        shown["words"] = mi.verdict_words(shown["verdict"], space)
        shown["in_config"] = running.get(os.path.normcase(os.path.normpath(model["path"])), "")
        models.append(shown)
    return {"job": dict(scanner.job), "at": scanner.at, "models": models}


@router.post("/found/scan")
async def scan(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    request.app.state.scanner.scan()
    return await found(request, client)


@router.post("/found/cancel")
async def stop_scan(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    request.app.state.scanner.cancel()
    return await found(request, client)


@router.post("/local")
async def add_local(request: Request, body: Local, client: Annotated[Client, Depends(require_app)]) -> dict:
    """A model already on this computer into llama-swap's config, where it lies (15.1)."""
    try:
        return {"job": await _installer(request).add_local(body.model_dump(), client)}
    except (mi.InstallError, llama_config.ConfigError) as exc:
        raise _refusal(exc) from exc


@router.get("/jobs")
async def jobs(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    installer = _installer(request)
    found = await installer.mark_lost(await request.app.state.db.acall(mi.jobs))  # gone from the config (34.4)
    installer.mark_sound(found)  # a video model whose sound can be added (52.4), a Mac's small decoder (64.8)
    for job in found:
        job["speed"] = round(installer.speed.get(job["id"], 0.0))
        job["forcible"] = job["id"] in installer.forcible  # «Запустить сейчас» (portion 11)
    return {"jobs": found}


@router.post("/jobs/{job_id}/{action}")
async def act(request: Request, job_id: str, action: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    installer = _installer(request)
    try:
        if action == "pause":
            return {"job": await installer.pause(job_id)}
        if action == "resume":
            return {"job": await installer.resume(job_id, client)}
        if action == "cancel":
            return {"job": await installer.cancel(job_id)}
        if action == "trial":  # one model added and not tried (34.5)
            return {"job": (await installer.try_added(client, job_id))[0]}
        if action == "sound":  # «Добавить звук» (52.4): a video model's audio VAE, fetched and written into its block
            return {"job": await installer.add_sound(job_id, client)}
        if action == "decoder":  # «Снимать быстрее» (64.8): the small decoder of a Mac's video model, the same way
            return {"job": await installer.add_decoder(job_id, client)}
        if action == "now":  # «Запустить сейчас» («Стабилизация», portion 11): a trial waiting for a game goes at once
            return {"job": await installer.now(job_id)}
    except (hf.HubError, mi.InstallError, llama_config.ConfigError) as exc:  # ВО33: «sound» asks Hugging Face
        raise _refusal(exc) from exc
    raise HTTPException(status_code=404, detail="pause, resume, cancel, trial, sound, decoder or now")


@router.post("/trial")
async def trial(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    """«Пробный запуск» (34.5, D57): the models added and not tried, one after another in the order they were added."""
    return {"jobs": await _installer(request).try_added(client)}


@router.post("/trial/stop")
async def stop_trials(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    """«Остановить»: those whose trial has not begun are added and not tried again; one being tried finishes."""
    return {"jobs": await _installer(request).stop_trials()}


@router.delete("/jobs/{job_id}")
async def forget(request: Request, job_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        await _installer(request).forget(job_id)
    except mi.InstallError as exc:
        raise _refusal(exc) from exc
    return {"forgotten": job_id}


@router.delete("/models/{model_id}")
async def remove(request: Request, model_id: str, client: Annotated[Client, Depends(require_app)]) -> dict[str, Any]:
    try:
        return {"job": await _installer(request).remove(model_id)}
    except (mi.InstallError, llama_config.ConfigError) as exc:
        raise _refusal(exc) from exc


@router.get("/speedup")
async def drafting(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    """The draft model on its way (42.5): {model_id, name, done, total}, its error, or {} - nothing; `draftings` -
    each model's own (portion 2, step 6), `drafting` - the latest, as older windows read it."""
    return _installer(request).drafting_state()


@router.post("/speedup/{model_id}")
async def speed_up(request: Request, model_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    """«Ускорить» (42.5): the draft model paired with this one downloaded, if there is one and a graphics card, then
    the model's tuning at once - guessing ahead measured; in the background."""
    try:
        text = await asyncio.to_thread(mi.config_text)
        llama_config.model_view(text, model_id)
    except (mi.InstallError, llama_config.ConfigError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _installer(request).speed_up(model_id)

"""The first run (stage 10.2, D37, Q19): a computer with no local models gets them without a console.

What the window's wizard shows and does:
- this computer: its graphics cards (common/hardware.py) and so the llama.cpp build it wants (CUDA 13 or 12 for
  NVIDIA, Vulkan for AMD and Intel, the processor's otherwise - the person may pick another; a Mac: Metal on its chip),
  RAM, the page file (Windows');
- the engine: when llama-swap neither answers nor has a config with llama-server, the build and llama-swap come from
  their GitHub releases into LocalChat's engines folder (hub/engines.py, sha256 checked), llama-swap gets a config of
  its own, both become the window's choice (10.3) and the hub starts llama-swap;
- the first model: for each purpose («Разговоры», «Код», «Картинки») the curated model that runs best here - it is
  installed by the model installer (10.1).
A computer that already has its llama-swap (the first one LocalChat was built on) needs none of it.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from common import hardware
from common.i18n import N_, decimal, tr
from common.paths import engines_home

from . import autostart, engines, llama_config, resources
from . import model_install as mi
from .system_status import memory_sample

log = logging.getLogger("hub.setup")
WINDOWS_BUILDS = {"cuda-13": "NVIDIA, CUDA 13", "cuda-12": "NVIDIA, CUDA 12", "vulkan": "Vulkan (AMD, Intel, NVIDIA)",
                  "cpu": N_("только процессор")}  # fmt: skip
# a Mac's llama.cpp is one program (M2.1): Metal on the chip's graphics, the processor where there is none (a virtual
# Mac) - the build says which of them the models are put on
MAC_BUILDS = {"metal": "Apple Silicon, Metal", "cpu": N_("только процессор")}
BUILDS = MAC_BUILDS if sys.platform == "darwin" else WINDOWS_BUILDS
PAGEFILE_GIB = 16.0  # below this a model partly in RAM may meet «not enough memory» (the commit limit, Q11)
PROGRESS_S = 1.0


def server_path() -> Path | None:
    """The llama-server llama-swap's config starts (its macro's path, or the models' own); None - none named."""
    config = llama_config.config_path()
    try:
        text = llama_config.shown(config)[0]
        command = llama_config.server_command(text)
    except OSError, llama_config.ConfigError:
        return None
    if command.startswith("${"):
        command = llama_config.macros(text).get(command.strip("${}"), "")
    return Path(command.strip("'\"")) if command else None


def running_build_now() -> str:
    """(95.6) The kind of the llama.cpp llama-swap starts (cuda-13 | cuda-12 | vulkan | cpu | metal); '' - not known."""
    server = server_path()
    found = engines.running_build(server) if server else None
    return (found or {}).get("build", "")


def page_file(memory: dict[str, Any] | None) -> dict[str, Any]:
    """The page file's size (the commit limit over the RAM) and a word on it. A Mac has none to set: its swap grows
    itself (M2.1)."""
    if not memory or "commit_limit_gib" not in memory:
        return {"gib": None, "advice": ""}
    size = max(round((memory.get("commit_limit_gib") or 0) - (memory.get("ram_total_gib") or 0), 1), 0.0)
    shown = decimal(f"{size:g}")
    advice = "" if size >= PAGEFILE_GIB else tr(
        "Файл подкачки — {size} ГБ. Большой модели, которая не помещается в видеопамять, может не хватить памяти: "
        "в «Параметры → Система → О системе → Дополнительные параметры → Быстродействие → Виртуальная память» "
        "поставьте «Размер по выбору системы» или не меньше 16 ГБ.", size=shown)  # fmt: skip
    return {"gib": size, "advice": advice}


def suggestions(models: list[dict[str, Any]]) -> dict[str, dict[str, Any] | None]:
    """For each purpose, the curated model to offer first: the strongest that fits the video memory, else the
    smallest that runs at all."""
    out: dict[str, dict[str, Any] | None] = {}
    for purpose in ("chat", "code", "vision"):
        fitting = [m for m in models if purpose in m.get("purposes", []) and m.get("recommended")]
        fast = [m for m in fitting if m["recommended"]["verdict"] == "gpu"]
        if fast:
            out[purpose] = max(fast, key=lambda m: m["recommended"]["size"])
        else:
            out[purpose] = min(fitting, key=lambda m: m["recommended"]["size"]) if fitting else None
    return out


class Setup:
    """The first-run wizard's hub side: what this computer has, and the engine's download and start."""

    def __init__(self, db, bus, gateway, installer, *, llama_swap_url: str, logs: Path,
                 starting: asyncio.Lock | None = None):  # fmt: skip
        self._db = db
        self._bus = bus
        self._gateway = gateway
        self._installer = installer
        self._url = llama_swap_url
        self._logs = logs
        self._starting = starting  # the hub's lock on starting llama-swap (the settings' audit, Н46)
        self.last_offers: dict[str, Any] = {}  # (70.1) the models the wizard offered last, with their sizes
        self._task: asyncio.Task | None = None
        self._cancel = threading.Event()
        self.job: dict[str, Any] = {"status": "idle"}  # idle | downloading | starting | done | failed | cancelled
        self.on_updated: Callable[[], Any] | None = None  # a newer llama.cpp in place: the models' tuning (15.2)
        self.on_finished: Callable[[dict[str, Any]], Any] | None = None  # the engine's download ended (39.1)
        self.finished_at: float | None = None  # when (time.monotonic): a failed one is tried again later
        self._shown = 0.0

    def _engine(self) -> dict[str, Any]:
        """Whether llama-swap and a config with llama-server are there."""
        config = llama_config.config_path()
        server = ""
        if config.is_file():
            with contextlib.suppress(OSError, llama_config.ConfigError):
                server = llama_config.server_command(llama_config.shown(config)[0])
        start = autostart.llama_swap_script()
        return {"config": str(config), "config_found": config.is_file(), "server": server, "start": str(start),
                "start_found": start.is_file()}  # fmt: skip

    async def state(self) -> dict[str, Any]:
        cards = await asyncio.to_thread(hardware.adapters)
        nvidia = await asyncio.to_thread(hardware.nvidia_driver)
        vulkan = await asyncio.to_thread(hardware.vulkan_devices)  # (95.1) a device that speaks it, asked aside
        build = hardware.build_for(cards, nvidia, vulkan)
        cards = hardware.running_first(cards, build["card"])  # the card AFO runs on first (the fix after 0.1.15)
        memory = await asyncio.to_thread(memory_sample)
        pictures = await asyncio.to_thread(hardware.pictures_here, (memory or {}).get("ram_total_gib") or 0)
        engine = await asyncio.to_thread(self._engine)
        found = await asyncio.to_thread(resources.scan)  # the files, not who answers on the port (39.1)
        answering = await resources.llama_swap_answers(self._url)
        ready = found["ready"] or answering
        return {"needed": not ready, "answering": answering, "resources": found, "engine": engine, "cards": cards,
                "nvidia": nvidia, "build": build, "builds": {k: tr(v) for k, v in BUILDS.items()}, "memory": memory,
                "page_file": page_file(memory), "pictures": pictures, "job": dict(self.job),
                "folder": str(engines_home())}  # fmt: skip

    async def first_models(self) -> dict[str, Any]:
        found = suggestions(await self._installer.catalog())
        pictures = await self._installer.picture_catalog()  # «Рисовать» (29.3): the tier this computer draws on
        best = next((p for p in pictures if p["recommended"] and not p.get("error")), None)
        found["image"] = mi.picture_offer(best) if best else None
        self.last_offers = found  # (70.1) the empty chat's cards say these sizes, without asking the network again
        return found

    # --- the engine ---

    async def recommended_build(self) -> str:
        """The llama.cpp build this computer's graphics card wants."""
        return (await self.wanted())["build"]

    async def wanted(self) -> dict[str, Any]:
        """(stage 95.2) hardware.build_for of this computer, Vulkan's devices asked: the build, the card, why, and
        each build's word of why it cannot run here."""
        cards = await asyncio.to_thread(hardware.adapters)
        nvidia = await asyncio.to_thread(hardware.nvidia_driver)
        vulkan = await asyncio.to_thread(hardware.vulkan_devices)
        return hardware.build_for(cards, nvidia, vulkan)

    async def unfit(self) -> dict[str, str] | None:
        """(stage 95.4) The llama.cpp build running, when this card cannot run it - {running, wanted, why}: AFO puts the
        build that fits beside it (Resources.check, by itself; «Настройки → Модели», by the person); None - it fits,
        or nothing is known of it."""
        server = await asyncio.to_thread(self._server)
        running = await asyncio.to_thread(engines.running_build, server) if server else None
        if running is None or running["build"] not in BUILDS:
            return None
        wanted = await self.wanted()
        why = (wanted.get("options") or {}).get(running["build"], "")
        if not why or wanted["build"] == running["build"]:
            return None
        return {"running": running["build"], "wanted": wanted["build"], "why": why}

    async def audio_build(self) -> str:
        """(stage 95.2) audio.cpp's build for this card - by its own table, not llama.cpp's (hardware.audio_build)."""
        cards = await asyncio.to_thread(hardware.adapters)
        nvidia = await asyncio.to_thread(hardware.nvidia_driver)
        return hardware.audio_build(cards, nvidia)

    def start(self, build: str, *, update: bool = False, auto: bool = False, newest: bool = False) -> dict[str, Any]:
        """The engine's download (or another llama.cpp's); the one going on when there is one. The build AFO was
        checked on (12а), `newest` - the newest one, by the person's word (an update only). `auto` - the scanner
        started it, not the person (39.1): the window shows it in the status line, not in the wizard."""
        if build not in BUILDS:
            raise ValueError(tr("сборка — одна из {builds}", builds=", ".join(BUILDS)))
        if self._task is not None and not self._task.done():
            return dict(self.job)
        self._cancel = threading.Event()
        self.job = {"status": "downloading", "build": build, "done": 0, "total": 0, "error": "", "step": "",
                    "update": update, "auto": auto, "checked": engines.LLAMA_TAG, "unchecked": False}  # fmt: skip
        self._task = asyncio.create_task(self._update(build, newest) if update else self._run(build))
        return dict(self.job)

    def _took(self, cpp: dict[str, Any], newest: bool = False) -> None:
        """The build that came: `unchecked` - the checked one was wanted and GitHub has it no more (or not for this
        card): the newest is put, AFO was not checked on it (12а; the window's words - 12в)."""
        self.job.update(tag=cpp["tag"], unchecked=not newest and not cpp["checked"])
        if self.job["unchecked"]:
            log.warning("llama.cpp %s is not on GitHub for %s: %s is put", engines.LLAMA_TAG, cpp["build"], cpp["tag"])

    # --- another llama.cpp (10.4; 12а: the checked one, the newest by the person's word): beside the old build, the
    # config's macro pointed at it ---

    def _server(self) -> Path | None:
        return server_path()

    async def update_info(self) -> dict[str, Any]:
        """The build running now against the one AFO was checked on (12а: by its number, GitHub is not asked) and
        the newest of its kind on GitHub (`latest`; '' when GitHub does not answer - the rest holds all the same).
        `state`: checked | older | newer (AFO was not checked on it) | unknown; `newer` - an update to the checked
        one is there (the field the window had before 12в); `newest_newer` - the newest is newer than the running."""
        server = await asyncio.to_thread(self._server)
        running = await asyncio.to_thread(engines.running_build, server) if server else None
        checked = engines.LLAMA_TAG
        if running is None:
            return {"current": "", "build": "", "checked": checked, "latest": "", "state": "unknown", "newer": False,
                    "newest_newer": False, "server": str(server or "")}  # fmt: skip
        state = engines.build_state(running["tag"], checked)
        latest = ""
        try:
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as http:
                latest = (await engines.llama_cpp_release(http, running["build"], newest=True))["tag"]
        except engines.EngineError as exc:  # its hour's limit, no network: the newest is not known now
            log.info("the newest llama.cpp is not known: %s", exc)
        return {"current": running["tag"], "build": running["build"], "checked": checked, "latest": latest,
                "state": state, "newer": state == "older", "newest_newer": engines.newer(latest, running["tag"]),
                "server": str(server)}  # fmt: skip

    async def _update(self, build: str, newest: bool = False) -> None:
        loop = asyncio.get_running_loop()

        def report(done: int, total: int) -> None:
            self.job.update(done=done, total=total)
            now = time.monotonic()
            if now - self._shown >= PROGRESS_S:
                self._shown = now
                asyncio.run_coroutine_threadsafe(self._publish("setup.progress", False), loop)

        try:
            await self._publish()
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as http:
                cpp = await engines.llama_cpp_release(http, build, newest=newest)
            self._took(cpp, newest)
            folder = engines_home() / "llama.cpp" / f"{cpp['tag']}-{build}"
            await _room(engines_home(), cpp["assets"])
            self.job.update(total=sum(a["size"] for a in cpp["assets"]),
                            step=f"llama.cpp {cpp['tag']} ({tr(BUILDS[build])})")  # fmt: skip
            await self._publish()
            await asyncio.to_thread(self._fetch, cpp["assets"], engines_home() / "downloads", folder, 0, report)
            server = engines.server_in(folder)
            # what the new build takes (42.1): a flag of guessing ahead it took away would stop the model's start
            build = await asyncio.to_thread(llama_config.server_flags, server)
            path = llama_config.config_path()
            async with llama_config.writing():  # 34.4: an install or the tuning does not write in between
                text = await asyncio.to_thread(llama_config.read, path)
                command = llama_config.server_command(text)
                if not command.startswith("${"):
                    raise engines.EngineError(tr("в config.yaml llama-server указан в каждой модели, а не в макросе — "
                                                 "поменяйте путь на {server} сами", server=server))  # fmt: skip
                new = llama_config.set_macro(text, command.strip("${}"), engines.macro_of(server))
                if build is not None:
                    new = llama_config.match_build(new, build)
                backup = await asyncio.to_thread(llama_config.write, path, new)
                ok, problem = await llama_config.reloaded(self._url, list(llama_config.model_blocks(new)))
                if not ok and problem != tr(llama_config.NOT_ANSWERING):
                    await asyncio.to_thread(llama_config.restore, path, backup)
                    raise engines.EngineError(tr("llama-swap не принял новый конфиг ({problem}) — возвращён прежний",
                                                 problem=problem))  # fmt: skip
            self.job.update(status="done", step="", backup=backup.name)
            if self.on_updated is not None:
                self.on_updated()
        except engines.EngineError as exc:
            self.job.update(status="failed", error=str(exc))
        except Exception as exc:
            if self._cancel.is_set():
                self.job.update(status="cancelled", error="")
            else:
                log.exception("the engine's update failed")
                self.job.update(status="failed", error=tr("не вышло: {error}", error=exc))
        await self._publish()

    def cancel(self) -> None:
        self._cancel.set()

    async def stop(self) -> None:
        self._cancel.set()
        if self._task is not None:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(self._task, 10.0)

    async def _publish(self, kind: str = "setup.changed", persist: bool = True) -> None:
        await self._bus.publish(kind, {"job": dict(self.job)}, persist=persist)

    async def _run(self, build: str) -> None:
        home = engines_home()
        loop = asyncio.get_running_loop()

        def report(done: int, total: int) -> None:  # in the download's thread
            self.job.update(done=done, total=total)
            now = time.monotonic()
            if now - self._shown >= PROGRESS_S:
                self._shown = now
                asyncio.run_coroutine_threadsafe(self._publish("setup.progress", False), loop)

        try:
            await self._publish()
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as http:
                cpp = await engines.llama_cpp_release(http, build)
                swap = await engines.llama_swap_release(http)
            self._took(cpp)
            cpp_folder = home / "llama.cpp" / f"{cpp['tag']}-{build}"
            swap_folder = home / "llama-swap"
            assets = [*cpp["assets"], *swap["assets"]]
            await _room(home, assets)
            self.job.update(total=sum(a["size"] for a in assets), swap=swap["tag"],
                            step=tr("llama.cpp {tag} ({build}) и llama-swap {swap}", tag=cpp["tag"],
                                    build=tr(BUILDS[build]), swap=swap["tag"]))  # fmt: skip
            await self._publish()
            downloads = home / "downloads"
            await asyncio.to_thread(self._fetch, cpp["assets"], downloads, cpp_folder, 0, report)
            await asyncio.to_thread(self._fetch, swap["assets"], downloads, swap_folder,
                                    sum(a["size"] for a in cpp["assets"]), report)  # fmt: skip
            server = engines.server_in(cpp_folder)
            exe = engines.swap_in(swap_folder)  # llama-swap.exe; a Mac's without `.exe` (M2.3)
            config = swap_folder / "config.yaml"
            async with llama_config.writing():  # 39.1: as every write of the config - an install does not meet it
                if not config.exists():
                    await asyncio.to_thread(engines.write_config, config, server)
            self.job.update(status="starting", step=tr("запускаю llama-swap"))
            await self._publish()

            def choose(conn) -> None:
                autostart.set_choice(conn, llama_config.CONFIG_SETTING, str(config))
                autostart.set_choice(conn, autostart.START_SETTING, str(exe))
                autostart.set_llama_swap_wanted(conn, True)

            await self._db.acall(choose)
            async with self._starting or contextlib.nullcontext():
                started = await autostart.ensure_llama_swap(self._url, exe, True, self._logs / "llama-swap.out.log")
            with contextlib.suppress(Exception):
                await self._gateway.sync_catalog()
            if started in ("running", "started", "slow"):
                self.job.update(status="done", step="", started=started)
            elif (taken := await asyncio.to_thread(autostart.port_taken, self._url)) is not None:  # 23.4
                self.job.update(status="failed", error=tr(
                    "порт {port} занят: {name} (pid {pid}) — закройте эту программу, и хаб запустит llama-swap сам",
                    port=taken["port"], name=taken["name"], pid=taken["pid"]))  # fmt: skip
            elif started == "exited":  # N1 в: it fell at once - not waited for a minute
                self.job.update(status="failed", error=autostart.exited_words(self._logs / "llama-swap.out.log"))
            else:
                # («доделки» П14) why, in words: the state's English word was shown («remote»)
                self.job.update(status="failed", error=tr("llama-swap не запустился: {why}",
                                                          why=autostart.state_words(started)))  # fmt: skip
        except engines.EngineError as exc:
            self.job.update(status="failed", error=str(exc))
        except Exception as exc:
            if self._cancel.is_set():
                self.job.update(status="cancelled", error="")
            else:
                log.exception("the engine's install failed")
                self.job.update(status="failed", error=tr("не вышло: {error}", error=exc))
        self.finished_at = time.monotonic()  # with the job's end, before any wait: a look meanwhile sees both
        await self._publish()
        if self.on_finished is not None:
            self.on_finished(dict(self.job))

    def _fetch(self, assets, downloads: Path, folder: Path, base: int, report) -> None:
        engines.fetch(assets, downloads, folder, report=lambda n, _t: report(base + n, self.job["total"]),
                      cancel=self._cancel)  # fmt: skip


async def _room(folder: Path, assets: list[dict[str, Any]]) -> None:
    """Room on the disk for the archives and what they unpack to, said before the download (39.1)."""
    try:
        await asyncio.to_thread(mi._check_room, folder, 2 * sum(a["size"] for a in assets))
    except mi.InstallError as exc:
        raise engines.EngineError(str(exc)) from exc

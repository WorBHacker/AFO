"""(68.7) audio.cpp's own server for talk - reading aloud (stage 74): one voice model kept loaded, each line asked over
HTTP. A film's sound still runs the engine once for each piece (hub/sound.py): a server would keep the card's memory
between a film's pieces.

On the card when there is room beside the chat's model - 74.1 measured: the 1.7B voice takes 2.7 GB of it, a line of
5-7 s is made in 0.5-0.8 s once loaded, the first in about 7 s. The server refuses a load that would leave less than
LEFT_FREE_MB free; it is started on the processor then (74.1: about the pace of speech). On the processor too while
the card is taken - a film's sound, the Studio, a trial, tuning - or given to the person; a server on the card goes at
once when one of them takes it (`GpuCard.on_take`). The model leaves memory after IDLE_UNLOAD_MS without a line; the
process goes with the hub - a job of Windows (hub/winjob.py), a Mac's own session."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import socket
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from common.i18n import tr

from . import audio_cpp, winjob
from .gpu_card import SOUND, STUDIO, TRIAL, TUNE, GpuCard

if TYPE_CHECKING:
    from .sound import Sound

log = logging.getLogger(__name__)
TAKERS = (SOUND, STUDIO, TRIAL, TUNE)  # who fills the card: the talk's server is not on it then
IDLE_UNLOAD_MS = 120_000  # the voice leaves memory after two minutes without a line; the next one loads it again
LEFT_FREE_MB = 1024  # on the card: a load refused unless this much stays free beside it (the chat's model)
UP_S = 30.0  # the server answers its health by then
LINE_S = 300.0  # the longest one line may take


class TalkError(Exception):
    """A line not made; the message is for the window."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


class _NoRoom(Exception):
    """The server on the card refused to load the voice: too little free memory beside what is there."""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TalkServer:
    """The server for talk: `speech(model, body, cancel)` - the WAV of one line; `close()` - the process gone."""

    def __init__(self, sound: Sound, card: GpuCard, folder: Path):
        self._sound, self._card, self._folder = sound, card, folder
        self._process: subprocess.Popen | None = None
        self._job: winjob.Job | None = None
        self._port = 0
        self.backend = ""  # where the running server works: cuda | vulkan | metal | cpu; "" - none runs
        self._model = ""
        self._lock = asyncio.Lock()  # one line at a time
        self.starts = 0  # how many servers were started (what tests count)
        card.on_take.append(self._taken)

    def _taken(self, holder: str) -> None:
        """Somebody takes the card: a server on it goes at once - its memory is theirs."""
        if holder in TAKERS and self.backend not in ("", "cpu"):
            log.info("the talk's server leaves the card for %s", holder)
            self._kill()

    def _kill(self) -> None:
        process, job = self._process, self._job
        self._process = self._job = None
        self.backend, self._model = "", ""
        if process is not None and process.poll() is None:
            with contextlib.suppress(OSError):
                process.kill()
        if job is not None:
            job.close()  # killed on close: whatever it started goes too

    async def close(self) -> None:
        self._kill()

    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    async def _where(self) -> str:
        """Where a line is made now: the card when nobody holds it and the build has one, else the processor."""
        backend = audio_cpp.backend_of(await self._sound.build())
        if backend == "cpu" or self._card.holder in TAKERS or self._card.given:
            return "cpu"
        return backend

    async def speech(self, model: str, body: dict[str, Any], cancel: asyncio.Event) -> bytes:
        """One line's WAV, made by the server with `model` loaded (started, or moved to the processor, as needed).
        `cancel` - «Стоп»: the wait ends at once."""
        async with self._lock:
            backend = await self._where()
            for _try in range(3):
                await self._ensure(model, backend)
                try:
                    return await self._ask(body, cancel)
                except _NoRoom:
                    log.info("no room for the voice on the card: the processor")
                    backend = "cpu"
                except httpx.TransportError:
                    if cancel.is_set():
                        raise TalkError(tr("остановлено")) from None
                    if self.running():  # it runs and does not answer: not a server killed for the card
                        raise TalkError(tr("сервер движка звука не отвечает"), 502) from None
                    backend = await self._where()  # killed for the card meanwhile: on the processor now
            raise TalkError(tr("сервер движка звука не сделал звук"), 502)

    async def _ensure(self, model: str, backend: str) -> None:
        if self.running() and (self._model, self.backend) == (model, backend):
            return
        self._kill()
        build = await self._sound.build()
        program = await asyncio.to_thread(audio_cpp.find, self._sound.tools, build)
        command = audio_cpp.server_command(program) if program is not None else None
        if program is None or command is None:
            raise TalkError(tr("в движке звука нет сервера — скачайте движок заново в «Звук фильма»"), 422)
        await asyncio.to_thread(self._start, command, program, model, backend)
        await self._up()

    def _start(self, command: list[str], program: Path, model: str, backend: str) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        port = free_port()
        threads = max(4, (os.cpu_count() or 8) // 2)
        config = self._folder / "server.json"
        config.write_text(json.dumps({
            "host": "127.0.0.1", "port": port, "backend": backend, "threads": threads, "lazy_load": True,
            "max_loaded_models": 1, "idle_unload_ms": IDLE_UNLOAD_MS,
            "models": [audio_cpp.server_model(self._sound.models, model)],
        }), encoding="utf-8")  # fmt: skip
        args = [*command, "--config", str(config), "--no-ui", "--idle-unload-ms", str(IDLE_UNLOAD_MS)]
        if backend != "cpu":
            args += ["--min-free-memory-mb", str(LEFT_FREE_MB)]
        job = winjob.Job(None)
        with open(self._folder / "server.log", "wb") as said:
            process = subprocess.Popen(args, stdout=said, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                       cwd=str(program.parent), start_new_session=os.name != "nt",
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                       env=audio_cpp.engine_env(program))  # fmt: skip
        with contextlib.suppress(OSError):  # ended already: nothing to take into the job
            job.add(process)
        self._process, self._job, self._port, self.backend, self._model = process, job, port, backend, model
        self.starts += 1

    def said(self) -> str:
        with contextlib.suppress(OSError):
            return " ".join((self._folder / "server.log").read_text("utf-8", "replace").split())[-300:]
        return ""

    async def _up(self) -> None:
        deadline = time.monotonic() + UP_S
        async with httpx.AsyncClient(timeout=2.0) as http:
            while time.monotonic() < deadline:
                if not self.running():
                    break
                with contextlib.suppress(httpx.HTTPError):
                    if (await http.get(f"http://127.0.0.1:{self._port}/health")).status_code == 200:
                        return
                await asyncio.sleep(0.1)
        said = self.said()
        self._kill()
        raise TalkError(tr("сервер движка звука не запустился: {said}", said=said or "?"), 502)

    async def _ask(self, body: dict[str, Any], cancel: asyncio.Event) -> bytes:
        async with httpx.AsyncClient(timeout=httpx.Timeout(LINE_S, connect=3.0)) as http:
            asking = asyncio.ensure_future(http.post(f"http://127.0.0.1:{self._port}/v1/audio/speech", json=body))
            waiting = asyncio.ensure_future(cancel.wait())
            stopped = True
            try:
                await asyncio.wait({asking, waiting}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                waiting.cancel()
                stopped = not asking.done()
                if stopped:  # «Стоп» came first - or the hub closes
                    asking.cancel()
                    with contextlib.suppress(asyncio.CancelledError, httpx.HTTPError):
                        await asking
            if stopped:
                raise TalkError(tr("остановлено"))
            answer = asking.result()
        if answer.status_code == 200 and answer.content[:4] == b"RIFF":
            return answer.content
        words = answer.text[:300]
        if self.backend != "cpu" and "memory" in words.lower():
            raise _NoRoom(words)
        raise TalkError(tr("движок звука: {said}", said=words or answer.status_code), 502)

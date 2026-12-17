"""The sound added to a film (stage 53): the narrator's voice, music, a scene's sounds - made by audio.cpp
(hub/audio_cpp.py), a program the hub runs once for each piece. Three parts make nothing and take no card: the
listener (53.11) says what is heard in a sound, and the checks of the voice (64.10; 64.11) - Russian's and the other
languages' - which words a line was read with.

Each part is made by one of its models (64.1: `audio_cpp.MODELS`), fetched when the user asks for it (`install`): the
engine's build for this computer the first time - with any model - and the model, a GGUF file of some gigabytes into
<models>/audio. What is on the disk is the state: nothing is kept in the database; a download a stopped hub left goes
on from where it was when asked again. The window is told by `sound.changed`. Which of a part's models makes a piece -
`makes`: the one the film or the piece names, else one that is here.

A piece is made on the graphics card (the processor's build - on the processor), one at a time. The card is taken
as any holder takes it (hub/gpu_card.py, SOUND), local chats waiting; the models llama-swap holds are unloaded
first - a video model fills the card, and audio.cpp runs past llama-swap. The one who asks holds the card for all
its pieces in a row (`working`) and gives it when they are made.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shutil
import tempfile
import threading
import time
import wave
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

import httpx

from common import i18n, own_words, spoken, tongues
from common.i18n import decimal, tr

from . import audio_cpp, ffmpeg, hearing, hf
from .engines import EngineError
from .events import EventBus
from .gpu_card import ASKER, SOUND, GpuCard, rank

log = logging.getLogger(__name__)
ROOM = 1 << 30  # left free on the disk after a download
TICK_S = 0.5  # how often a download is told to the window
HEARERS = ("listener", "words", "words_all")  # the parts that make no sound: they hear one, on the processor


DICTATION_S = 120.0  # (68.2) the longest recording heard at once: the engine's own wait for an answer (HEAR_TIMEOUT_S)


class SoundError(Exception):
    """A piece of sound that cannot be made, a part that cannot be fetched; the message is for the window."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


# (64.5а) a piece as `Sound.ahead` is asked for it: its model, and the command that makes it on a backend
Ask = tuple[str, Callable[[str], list[str]]]


def not_here(part: str, named: str = "") -> str:
    """The words of a piece that cannot be made: nothing that makes this part is on the disk - or (64.1) not the model
    the person has chosen for it."""
    if named in audio_cpp.MODELS:
        return tr("модель «{model}» не установлена: «Модели фильма…» → «Скачать»",
                  model=audio_cpp.MODELS[named]["name"])  # fmt: skip
    return tr("«{part}» не установлено: «Звук фильма» → «Скачать»", part=tr(audio_cpp.PARTS[part]))


def seconds_of(path: Path) -> float:
    """How long a WAV the engine made is (blocking)."""
    with contextlib.closing(wave.open(str(path), "rb")) as sound:
        return sound.getnframes() / float(sound.getframerate() or 1)


class Sound:
    """The engine's parts (`state`, `install`, `stop`, `remove`) and its pieces: `speak`, `music`, `effect` -
    inside `working`, which holds the card; `listen` - what is heard in a sound, without the card."""

    def __init__(self, bus: EventBus, *, card: GpuCard, llama_swap_url: str, tools: Path, models: Path,
                 build: Callable[[], Awaitable[str]]):  # fmt: skip
        self._bus = bus
        self._card = card
        self._url = llama_swap_url.rstrip("/")
        self.tools = tools
        self.models = models
        # the build this computer's card wants (the setup's): cuda-13 | cuda-12 | vulkan | cpu; tests give their own
        self.machine = build
        self._build: str | None = None
        # (64.5) what is told of each piece made - its model, the seconds the program took (the hub's server gives it);
        # `worked` - those of all the pieces so far: a joining counts its own by the difference
        self.measured: Callable[[str, float], Awaitable[Any]] | None = None
        self.worked = 0.0
        self._ahead: dict[tuple[str, ...], Path] = {}  # (64.5а) pieces made already, by the commands that make them
        self._one = asyncio.Lock()  # one holder of the engine at a time
        self._listens = 0  # («доделки» П9) the listener's runs going on now: they need no holder (`listen`)
        self._engine = asyncio.Lock()  # one fetch of the engine
        self._loads: dict[str, dict[str, Any]] = {}  # model -> its download: got, total, going, error...

    async def build(self) -> str:
        if self._build is None:
            self._build = audio_cpp.build_of(await self.machine())
        return self._build

    # --- the parts ---

    def _model(self, model: str, engine: bool) -> dict[str, Any]:
        spec, load = audio_cpp.MODELS[model], self._loads.get(model) or {}
        going = bool(load.get("going"))
        ready = engine and audio_cpp.has(self.models, model)
        return {"id": model, "name": spec["name"], "about": tr(spec["about"]), "size": spec["size"],
                "licence": spec["licence"], "terms": tr(spec["terms"]) if spec.get("terms") else "",
                "tones": list(spec.get("tones") or ()),  # (64.7) a voice's: what it reads in, asked to
                "toned": list(spec.get("toned") or ()),  # (64.11) ...in which languages, and those it knows
                "languages": list(spec.get("languages") or ()),
                "weak": list(spec.get("weak") or ()),  # (64.12) ...and reads worse than the others
                "state": "loading" if going else "ready" if ready else "missing",
                "got": load.get("got", 0) if going else 0, "total": load.get("total", spec["size"]),
                "speed": round(load.get("speed", 0)) if going else 0,
                "error": "" if going else load.get("error", "")}  # fmt: skip

    def _part(self, part: str, engine: bool) -> dict[str, Any]:
        """A part, its `models` (64.1), and for whoever asks of the part alone - how it stands: as the model that is
        here, else the one on its way, else its first; `model` - which that is."""
        models = [self._model(m, engine) for m in audio_cpp.models_of(part)]
        stands = next((m for state in ("ready", "loading") for m in models if m["state"] == state), models[0])
        return {**stands, "id": part, "model": stands["id"], "name": tr(audio_cpp.PARTS[part]),
                "about": f"{stands['name']}: {stands['about']}", "models": models}  # fmt: skip

    async def state(self) -> dict[str, Any]:
        """What the window shows: the engine's build and whether it is here, each part - ready, loading (how far),
        missing (its size) - with its models, each the same way, and the voices."""
        build = await self.build()
        engine = await asyncio.to_thread(audio_cpp.find, self.tools, build) is not None
        parts = await asyncio.to_thread(lambda: [self._part(p, engine) for p in audio_cpp.PARTS])
        return {"engine": {"tag": audio_cpp.TAG, "build": build, "ready": engine}, "parts": parts,
                "voices": [{"id": k, "name": tr(v) if k in audio_cpp.VOICES else v, "own": k in audio_cpp.OWN}
                           for k, v in audio_cpp.voices().items()],  # fmt: skip - (88.1) the person's own too
                "tones": [{"id": k, "name": tr(name), "longer": longer}
                          for k, (name, longer) in audio_cpp.TONES.items()],
                # (64.12) `hears` - the part that checks a line's words by ear in this language; '' - none does
                "tongues": [{"id": k, "name": tongues.name(k), "hears": audio_cpp.hears(k)}
                            for k in tongues.NAMES]}  # fmt: skip

    async def here(self, part: str) -> list[str]:
        """(64.2) The models of a part on this computer, in the part's order; [] - the engine is not here."""
        build = await self.build()

        def look() -> list[str]:
            if audio_cpp.find(self.tools, build) is None:
                return []
            return [m for m in audio_cpp.models_of(part) if audio_cpp.has(self.models, m)]

        return await asyncio.to_thread(look)

    async def makes(self, part: str, named: str = "") -> str:
        """(64.1) The model that makes this part now; '' - none is here. `named` - the person's choice: that one and no
        other; else the part's first that is."""
        found = await self.here(part)
        if named:
            return named if named in found else ""
        return found[0] if found else ""

    async def ready(self, part: str) -> bool:
        return bool(await self.makes(part))

    async def _changed(self) -> dict[str, Any]:
        state = await self.state()
        await self._bus.publish("sound.changed", state, persist=False)
        return state

    def _known(self, name: str) -> str:
        """A model by its id, or by its part's - that part's first."""
        if (model := audio_cpp.model_named(name)) is None:
            raise SoundError(tr("нет такой части звука"), 404)
        return model

    async def install(self, name: str, *, agreed: bool = False) -> dict[str, Any]:
        """«Скачать»: the engine, if it is not here, and the model - in the background. The state as it begins; no
        room on the disk - refused at once. (62) A model whose licence forbids commercial use - or (64.1) asks
        something of who earns by it - not without the person's `agreed` (hf.NotForWork); a download stopped and asked
        again goes on without it."""
        model = self._known(name)
        spec = audio_cpp.MODELS[model]
        load = self._loads.get(model)
        if load is not None and load["going"]:
            return await self.state()
        if await self.makes(spec["part"], model):
            return await self.state()
        if load is None and not agreed and (spec.get("terms") or hf.not_for_work(spec["licence"])):
            title = f"{tr(audio_cpp.PARTS[spec['part']])} — {spec['name']}"
            raise hf.NotForWork(title, spec["licence"], tr(spec["terms"]) if spec.get("terms") else "")
        size = spec["size"]
        await asyncio.to_thread((self.models / "audio").mkdir, parents=True, exist_ok=True)
        free = (await asyncio.to_thread(shutil.disk_usage, self.models / "audio")).free
        if free < size + ROOM:
            raise SoundError(tr("на диске мало места: нужно {need} ГБ, свободно {free} ГБ",
                                need=decimal(f"{(size + ROOM) / 2**30:.1f}"),
                                free=decimal(f"{free / 2**30:.1f}")), 507)  # fmt: skip
        # (the Studio's audit, Б19) looked at again, with no `await` before the download is begun: a second «Скачать»
        # in the same instant saw «not fetched» too - two downloads into one file, «Стоп» reaching only the second
        if (going := self._loads.get(model)) is not None and going["going"]:
            return await self.state()
        load = self._loads[model] = {"got": 0, "total": size, "stage": "engine", "error": "", "going": True,
                                     "cancel": threading.Event()}  # fmt: skip
        load["task"] = asyncio.create_task(self._install(model, load))
        return await self._changed()

    async def _told(self, work: Awaitable[Any], load: dict[str, Any]) -> Any:
        """A download in a thread, told to the window as it goes - with its speed."""
        task = asyncio.ensure_future(work)
        while not task.done():
            await asyncio.wait({task}, timeout=TICK_S)
            hf.measure(load)
            await self._changed()
        return task.result()

    async def _engine_here(self, load: dict[str, Any]) -> None:
        build = await self.build()
        # (the Studio's audit, Б8) another model fetches the engine: this one's «Стоп» is looked at while it waits -
        # it answered only when the engine had come. A lock nobody holds is taken with no pause: nothing slips in
        while self._engine.locked():
            if load["cancel"].is_set():
                raise hf.Cancelled()
            await asyncio.sleep(0.1)
        async with self._engine:
            if await asyncio.to_thread(audio_cpp.find, self.tools, build) is not None:
                return
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as http:
                found = await audio_cpp.latest(http, build)

            def report(got: int, total: int) -> None:
                load["got"], load["total"] = got, total

            await self._told(asyncio.to_thread(audio_cpp.install, found, self.tools, load["cancel"], report), load)

    async def _install(self, model: str, load: dict[str, Any]) -> None:
        try:
            await self._engine_here(load)
            load |= {"stage": "model", "got": 0, "total": audio_cpp.MODELS[model]["size"]}
            if not await asyncio.to_thread(audio_cpp.has, self.models, model):
                await self._told(asyncio.to_thread(
                    audio_cpp.fetch_model, self.models, model, load["cancel"],
                    lambda got: load.__setitem__("got", got)), load)  # fmt: skip
        except hf.Cancelled:
            pass  # «Стоп»: what came stays on the disk for the next time
        except (EngineError, hf.HubError, httpx.HTTPError, OSError) as exc:
            load["error"] = str(exc) or type(exc).__name__
        except Exception:
            log.exception("sound model %s", model)
            load["error"] = tr("внутренняя ошибка хаба — подробности в журнале")
        finally:
            load["going"] = False  # before the window is told: the last word is not «loading»
            await self._changed()

    async def stop(self, name: str) -> dict[str, Any]:
        """A model's download stopped; what came stays for the next time."""
        if (load := self._loads.get(self._known(name))) is not None and load["going"]:
            load["cancel"].set()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await load["task"]
        return await self.state()

    async def remove(self, name: str, *, needed: bool = False) -> dict[str, Any]:
        """A model gone from the disk (the engine stays: it is small and the other models' too). («Мелочи» С5) Not
        while a piece is being made - its model would go from under it - nor while one waits for this model (`needed`,
        the caller's look at the queue): refused in words. («Доделки» П9) Nor the listener while it listens - a film's
        join hears its sounds without the engine's holder."""
        model = self._known(name)
        if needed or self._one.locked() or (audio_cpp.MODELS[model]["part"] in HEARERS and self._listens):
            raise SoundError(tr("звук сейчас делается — дождитесь конца или нажмите «Стоп», потом удалите"))
        await self.stop(model)
        self._loads.pop(model, None)
        await asyncio.to_thread(audio_cpp.remove, audio_cpp.model_file(self.models, model))
        return await self._changed()

    async def close(self) -> None:
        for model in list(self._loads):
            await self.stop(model)

    # --- the pieces ---

    def busy(self) -> bool:
        """(74.2) A film's sound or the Studio's piece holds the engine now: reading aloud waits."""
        return self._one.locked()

    def persons(self) -> None:
        """A sound the person asked for themselves (the Studio's «Аудио», a film's «Собрать»): the card given away
        by «Выгрузить» is theirs again (48.9г), as with a picture or a video of the Studio's (`Visual._persons`). It
        was not (the Studio's audit, Б2): the piece stayed «в очереди» and the film «собирается» until
        «Продолжить». Said where the work is asked for, not where it takes the card: a piece waiting in the queue
        does not take the card back by itself after «Выгрузить»."""
        if rank(ASKER.get()) == 1:
            self._card.take_back()

    async def _unload(self) -> None:
        """The models llama-swap holds leave the card: the engine runs past it and needs the room."""
        with contextlib.suppress(httpx.HTTPError):
            async with httpx.AsyncClient(timeout=60.0) as http:
                await http.post(f"{self._url}/api/models/unload")

    async def _turn(self, cancel: asyncio.Event) -> None:
        """The engine's one holder: this work's turn, or SoundError when `cancel` comes first («мелочи» С2: a film's
        «Стоп» while a piece of «Аудио» was being made answered when the piece was made - tens of seconds)."""
        turn = asyncio.ensure_future(self._one.acquire())
        waiting = asyncio.ensure_future(cancel.wait())
        mine = False
        try:
            await asyncio.wait({turn, waiting}, return_when=asyncio.FIRST_COMPLETED)
            mine = turn.done()
        finally:
            waiting.cancel()
            if not mine:  # «Стоп» came first - or the hub closes
                turn.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await turn
                if not turn.cancelled():  # the turn came in that very instant
                    self._one.release()
        if not mine:
            raise SoundError(tr("остановлено"))

    @contextlib.asynccontextmanager
    async def working(self, cancel: asyncio.Event,
                      told: Callable[[bool], Awaitable[None]] | None = None) -> AsyncIterator[None]:  # fmt: skip
        """The card for the pieces made inside: taken once, the models unloaded, given at the end. `cancel` - the
        work's «Стоп»: set by whoever takes the card from it («Выгрузить»), and it ends the wait for the card too -
        a film waiting behind the Studio's video stops at once; and the wait for the engine's turn (`_turn`).
        («Доделки» П11) `told` - whether it waits for a local answer going on to end, before the unload
        (`GpuCard.after_answers`)."""
        await self._turn(cancel)
        try:
            taking = asyncio.ensure_future(self._card.take(SOUND, chats=True, stop=cancel.set))
            waiting = asyncio.ensure_future(cancel.wait())
            try:
                await asyncio.wait({taking, waiting}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                waiting.cancel()
                if not taking.done():  # «Стоп» came first - or the hub closes
                    taking.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await taking
                    if not taking.cancelled():  # the card came in that very instant
                        self._card.give(SOUND)
            if taking.cancelled():
                raise SoundError(tr("остановлено"))
            try:
                if audio_cpp.backend_of(await self.build()) != "cpu":
                    # (the Studio's audit, Б11) a local answer going on is not cut by the unload: waited for - new
                    # ones wait at the card's gate already -, and the work's «Стоп» ends the wait
                    await self._card.after_answers(cancel, told)
                    if cancel.is_set():
                        raise SoundError(tr("остановлено"))
                    await self._unload()
                yield
            finally:
                self._card.give(SOUND)
        finally:
            self._one.release()

    async def _run[T](self, model: str, cancel: asyncio.Event,
                      work: Callable[[Path, str, threading.Event], T]) -> T:  # fmt: skip
        """The engine's program at a model's work, in a thread: `work(program, backend, halt)`; `cancel` kills it."""
        build = await self.build()
        program = await asyncio.to_thread(audio_cpp.find, self.tools, build)
        if program is None or not await asyncio.to_thread(audio_cpp.has, self.models, model):
            part = audio_cpp.MODELS[model]["part"]
            raise SoundError(not_here(part, "" if model == audio_cpp.first_of(part) else model), 422)
        halt = threading.Event()
        going = asyncio.ensure_future(asyncio.to_thread(work, program, audio_cpp.backend_of(build), halt))
        waiting = asyncio.ensure_future(cancel.wait())
        try:
            await asyncio.wait({going, waiting}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            waiting.cancel()
            if not going.done():
                halt.set()  # «Стоп», or the hub closes: the program is killed, its thread ends
        try:
            return await going
        except audio_cpp.Stopped as exc:
            raise SoundError(str(exc)) from None
        except EngineError as exc:
            raise SoundError(str(exc), 502) from None

    def line(self, *, text: str, voice: str, take: int = 0, model: str = "", tone: str = "",
             tongue: str = "") -> Ask:  # fmt: skip
        """(64.5а) What `speak` asks first for this line - for `ahead`."""
        model = model or audio_cpp.first_of("voice")
        return model, lambda b: audio_cpp.speak_args(self.models, b, text=text, voice=voice,
                                                     take=take * audio_cpp.SAY_TAKES, model=model,
                                                     tone=tone, tongue=tongue)  # fmt: skip

    def noise(self, *, words: str, seconds: float, take: int = 0, model: str = "") -> Ask:
        """(64.5а) What `effect` asks for this sound - for `ahead`."""
        model = model or audio_cpp.first_of("effects")
        return model, lambda b: audio_cpp.effect_args(self.models, b, words=words, seconds=seconds, take=take,
                                                      model=model)  # fmt: skip

    @contextlib.asynccontextmanager
    async def ahead(self, asks: list[Ask], cancel: asyncio.Event) -> AsyncIterator[None]:
        """(64.5а; DirectorIssues, recommendation Т32) These pieces made at once, the model of each loaded once for all
        of its own: `speak` and `effect`, asked for them inside, take them ready. Inside `working`. A model asked for
        one piece is left to make it in its turn; a list the engine did not make - its words in the log - is made piece
        by piece, as it always was. Two pieces asked for by the same words, length and seed - two scenes with one
        sound - are one sound: it is made once, and each has a copy."""
        by: dict[str, list[Ask]] = {}
        for ask in asks:
            by.setdefault(ask[0], []).append(ask)
        with tempfile.TemporaryDirectory(prefix="afo-sound-", ignore_cleanup_errors=True) as place:
            try:
                for k, (model, mine) in enumerate(by.items()):
                    if len(mine) < 2:
                        continue
                    began, folder = time.monotonic(), Path(place) / str(k)
                    commands: list[list[str]] = []

                    def work(program: Path, backend: str, halt: threading.Event, mine: list[Ask] = mine,
                             commands: list[list[str]] = commands, folder: Path = folder) -> list[Path]:  # fmt: skip
                        commands[:] = [list(c) for c in dict.fromkeys(tuple(args(backend)) for _model, args in mine)]
                        return audio_cpp.run_all(program, commands, folder, halt)

                    try:
                        made = await self._run(model, cancel, work)
                    except SoundError as exc:
                        if cancel.is_set() or exc.status != 502:
                            raise
                        log.warning("%s: %s pieces are made one by one: %s", model, len(mine), exc)
                        continue
                    self._ahead |= {tuple(args): path for args, path in zip(commands, made, strict=True)}
                    await self._took(model, time.monotonic() - began, len(made))
                yield
            finally:
                self._ahead.clear()

    async def _took(self, model: str, seconds: float, pieces: int = 1) -> None:
        self.worked += seconds
        if self.measured is not None:
            for _ in range(pieces):
                await self.measured(model, seconds / pieces)

    async def _make(self, model: str, target: Path, cancel: asyncio.Event, args: Callable[[str], list[str]]) -> Path:
        ready = self._ahead.get(tuple(args(audio_cpp.backend_of(await self.build()))))
        if ready is not None:
            await asyncio.to_thread(target.parent.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(shutil.copyfile, ready, target)
        else:
            began = time.monotonic()
            await self._run(
                model, cancel, lambda program, backend, halt: audio_cpp.run(program, args(backend), target, halt)
            )
            await self._took(model, time.monotonic() - began)
        # («мелочи» С5) the engine said it did well, and its file is no WAV: a failure of the engine, in words - it
        # went on as a piece made, and whoever read its length failed «внутренняя ошибка хаба»
        try:
            await asyncio.to_thread(seconds_of, target)
        except (wave.Error, EOFError, OSError) as exc:
            with contextlib.suppress(OSError):
                await asyncio.to_thread(target.unlink, True)
            raise SoundError(tr("движок звука записал нечитаемый файл: {error}", error=exc), 502) from None
        return target

    async def transcribe(self, data: bytes, cancel: asyncio.Event, tongue: str = "",
                         words: Iterable[Mapping[str, Any]] = ()) -> dict[str, str]:  # fmt: skip
        """(68.2) The words of a recording the person made (a WAV - the window's: 16 kHz mono) - {text, language,
        model}; '' - nothing was heard. `tongue` - its language, '' - the window's: Russian is heard by GigaAM, the
        others by the recogniser of many, told which. On the processor, as the narrator's lines are checked: the card
        is not taken. The recording is written for the engine and removed once heard - nothing of it is kept.
        (68.6) `words` - the person's own (hub/dictation.py): what is heard of them is written their way."""
        tongue = tongue or i18n.language()
        try:
            with contextlib.closing(wave.open(__import__("io").BytesIO(data), "rb")) as sound:
                seconds = sound.getnframes() / float(sound.getframerate() or 1)
        except (wave.Error, EOFError) as exc:
            raise SoundError(tr("запись не читается ({error})", error=exc), 422) from None
        if seconds > DICTATION_S:
            raise SoundError(tr("запись длиннее {minutes} мин — продиктуйте её частями",
                                minutes=round(DICTATION_S / 60)), 413)  # fmt: skip
        if not (part := audio_cpp.hears(tongue)):
            raise SoundError(tr("язык «{language}» диктовка не распознаёт", language=tongues.name(tongue)), 422)
        model = await self.makes(part)
        if not model:
            size = audio_cpp.MODELS[audio_cpp.first_of(part)]["size"]
            weight = (tr("{size} МБ", size=round(size / 2**20)) if size < 2**30
                      else tr("{size} ГБ", size=decimal(f"{size / 2**30:.1f}")))  # fmt: skip
            raise SoundError(tr("Для диктовки нужна часть «{part}» ({size}): скачайте её в «Настройки» → «Голос»",
                                part=tr(audio_cpp.PARTS[part]), size=weight), 422)  # fmt: skip
        folder = self.models / "audio" / ".heard"  # beside the models: the hub's own folder, not a shared temp
        await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
        place = folder / f"{os.urandom(8).hex()}.wav"
        await asyncio.to_thread(place.write_bytes, data)
        args = audio_cpp.words_args(self.models, audio=place, tongue=tongue)
        self._listens += 1  # its model is not removed meanwhile (`remove`)
        try:
            work = lambda program, _backend, halt: audio_cpp.read_back(program, args, halt)  # noqa: E731
            text = await self._run(model, cancel, work)
        finally:
            self._listens -= 1
            with contextlib.suppress(OSError):
                await asyncio.to_thread(place.unlink, True)
        return {"text": own_words.fix(" ".join(text.split()), words), "language": tongue, "model": model}

    async def hear_piece(self, path: Path, cancel: asyncio.Event, tongue: str = "") -> str:
        """(86.2) The words of a piece of a long recording (a WAV of 16 kHz, one channel) - '' when none is heard; on
        the processor, as the dictation. SoundError - no recogniser of this language here."""
        tongue = tongue or i18n.language()
        if not (part := audio_cpp.hears(tongue)):
            raise SoundError(tr("язык «{language}» расшифровка не распознаёт", language=tongues.name(tongue)), 422)
        model = await self.makes(part)
        if not model:
            raise SoundError(tr("Для расшифровки нужна часть «{part}»: скачайте её в «Настройки» → «Голос»",
                                part=tr(audio_cpp.PARTS[part])), 422)  # fmt: skip
        args = audio_cpp.words_args(self.models, audio=path, tongue=tongue)
        self._listens += 1  # its model is not removed meanwhile (`remove`)
        try:
            work = lambda program, _backend, halt: audio_cpp.read_back(program, args, halt)  # noqa: E731
            return " ".join((await self._run(model, cancel, work)).split())
        finally:
            self._listens -= 1

    async def listen(self, path: Path, cancel: asyncio.Event) -> list[tuple[str, float]]:
        """What is heard in a sound file (a WAV): the listener's labels, the surest first - [(AudioSet's name, how
        sure: 0..1)]. On the processor: the card is not taken, and `working` is not needed."""
        args = audio_cpp.listen_args(self.models, audio=path)
        self._listens += 1  # («доделки» П9) its model is not removed meanwhile (`remove`)
        try:
            return await self._run(audio_cpp.first_of("listener"), cancel,
                                   lambda program, _backend, halt: audio_cpp.hear(program, args, halt))  # fmt: skip
        finally:
            self._listens -= 1

    async def _words(self, path: Path, text: str, cancel: asyncio.Event, tongue: str = "") -> str | None:
        """(64.10) The words heard in a reading of this line; None - not known: the recogniser is not here, it does not
        know the line's language, or did not answer - and the reading is taken as it is."""
        tongue = audio_cpp.language_of(text, tongue)
        if not (part := audio_cpp.hears(tongue)) or not await self.ready(part):
            return None
        args = audio_cpp.words_args(self.models, audio=path, tongue=tongue)
        self._listens += 1
        try:
            work = lambda program, _backend, halt: audio_cpp.read_back(program, args, halt)  # noqa: E731
            return await self._run(audio_cpp.first_of(part), cancel, work)
        except SoundError as exc:
            if cancel.is_set():
                raise
            log.warning("a line read is not checked by its words: %s", exc)
            return None
        finally:
            self._listens -= 1

    async def speak(self, target: Path, cancel: asyncio.Event, *, text: str, voice: str, take: int = 0,
                    model: str = "", tone: str = "", tongue: str = "",
                    told: Callable[[str], None] | None = None) -> Path:  # fmt: skip
        """A line read by a voice into `target` (WAV). Inside `working`. `model` (64.1; in `music` and `effect` too) -
        which of the part's models makes it, '' - its first. (53.8) A reading that came in another
        voice than the clip's, or did not end by itself, is not the line: it is read again by the next seed,
        `SAY_TAKES` times at most - the nearest to the voice is kept. `take` - which reading of these words by this
        voice it is (the Studio's audit, Б7: «Прочитать» once more gave the same reading): its seeds are its own,
        `SAY_TAKES` of them, shared with no other reading. `tone` (64.7) - audio_cpp.TONES, `tongue`
        (64.11) - the language chosen for the line, '' - as its letters tell.
        (64.10; DirectorIssues, problem 280) With the recogniser here each reading is read back: one with a word
        spoilt is not the line either. Asked for a tone and spoilt by every seed, it is read with none: a tone spoils
        short lines most; (64.12) asked for none - `SAY_MORE` seeds more, while none is clear. `told` - what was heard
        of the reading kept, when even that one is not clear; '' - it is."""
        takes: list[tuple[tuple[bool, bool, float, float], Path, str]] = []
        model = model or audio_cpp.first_of("voice")
        seeds = take * audio_cpp.SAY_TAKES  # this reading's first: `take` below is a try's file
        reads = [(tone, seeds + n) for n in range(audio_cpp.SAY_TAKES)]
        tongue = audio_cpp.language_of(text, tongue)
        if audio_cpp.tone_of(model, tone, tongue):
            reads += [("", seeds + n) for n in range(audio_cpp.SAY_TAKES)]
        else:
            reads += [(tone, audio_cpp.MORE_SEEDS + take * audio_cpp.SAY_MORE + n) for n in range(audio_cpp.SAY_MORE)]
        try:
            for n, (how, seed) in enumerate(reads):
                if n >= audio_cpp.SAY_TAKES and not all(mark[1] for mark, *_rest in takes):
                    break  # the line is clear in one of them: only its pitch is off, and the nearest of them is kept
                take = target.with_name(f"{target.stem}.take{n}{target.suffix}")
                args = lambda b, s=seed, t=how: audio_cpp.speak_args(  # noqa: E731
                    self.models, b, text=text, voice=voice, take=s, model=model, tone=t, tongue=tongue)  # fmt: skip
                await self._make(model, take, cancel, args)
                far = await asyncio.to_thread(audio_cpp.amiss, take, text=text, voice=voice)
                heard = await self._words(take, text, cancel, tongue)
                like = 1.0 if heard is None else spoken.alike(text, heard, tongue)
                unclear = like < audio_cpp.CLEAR_OF.get(tongue, audio_cpp.CLEAR)
                # no voice at all is the worst, then a word spoilt, then a voice that is another's
                takes.append(((far >= 1, unclear, -like if unclear else 0.0, far), take, heard or ""))
                if far <= audio_cpp.PITCH_OFF and not unclear:
                    break
            (_none, unclear, *_), best, heard = min(takes, key=lambda t: t[0])
            await asyncio.to_thread(audio_cpp.without_edges, best)
            await asyncio.to_thread(os.replace, best, target)
            if told is not None:
                told((heard or "…") if unclear else "")
        finally:
            for _mark, take, _heard in takes:
                with contextlib.suppress(OSError):
                    await asyncio.to_thread(take.unlink, True)
        return target

    async def music(self, target: Path, cancel: asyncio.Event, *, words: str, seconds: float,
                    take: int = 0, model: str = "") -> Path:  # fmt: skip
        """Music without words by its description into `target` (WAV), `seconds` long. Inside `working`. `take` -
        which making of it: each is another piece. (63.8; DirectorIssues: problem 237) The engine's music ends by
        itself before the length asked, the rest of its file silence: it is asked longer (`music_over`), where its
        sound ends is measured, and it is cut to the length, going out. One that still ends before the length is
        asked once more, longer yet; the one that sounds the longest is the piece."""
        tries: list[tuple[float, float, Path]] = []  # sounds until, asked for, the file
        model = model or audio_cpp.first_of("music")
        try:
            for n, over in enumerate(audio_cpp.music_over(model)):
                asked = min(audio_cpp.MUSIC_S[1], max(audio_cpp.MUSIC_S[0], seconds * over))
                if tries and asked <= tries[-1][1] + 0.05:
                    break  # the engine's longest was asked already
                piece = target.with_name(f"{target.stem}.long{n}{target.suffix}")
                args = lambda b, s=asked: audio_cpp.music_args(self.models, b, words=words, seconds=s,  # noqa: E731
                                                                  take=take, model=model)  # fmt: skip
                await self._make(model, piece, cancel, args)
                until = await asyncio.to_thread(audio_cpp.sounds_until, piece)
                tries.append((asked if until is None else until, asked, piece))
                if until is None or until >= seconds:
                    break
            piece = max(tries, key=lambda t: t[0])[2]
            await asyncio.to_thread(audio_cpp.cut_to, piece, seconds, audio_cpp.MUSIC_END_S)
            await asyncio.to_thread(os.replace, piece, target)
        finally:
            for _until, _asked, piece in tries:
                with contextlib.suppress(OSError):
                    await asyncio.to_thread(piece.unlink, True)
        return target

    async def effect(self, target: Path, cancel: asyncio.Event, *, words: str, seconds: float,
                     take: int = 0, model: str = "") -> Path:  # fmt: skip
        """What is heard in a scene, by its description, into `target` (WAV). Inside `working`. `take` (53.13) -
        which making of it: each is another sound. (64.10; DirectorIssues, problem 281) One that crackles, where what
        was asked for does not, is smoothed (`ffmpeg.smoothed`)."""
        model = model or audio_cpp.first_of("effects")
        args = lambda b: audio_cpp.effect_args(self.models, b, words=words, seconds=seconds, take=take,  # noqa: E731
                                               model=model)  # fmt: skip
        await self._make(model, target, cancel, args)
        # ffmpeg as it lies in the same folder of programs; not fetched for this: the Studio's sounds do without it
        if (program := await asyncio.to_thread(ffmpeg.find, self.tools)) is not None:

            def smooth() -> None:
                if hearing.crackles({"crackle": ffmpeg.crackle(program, target)}, words):
                    ffmpeg.smoothed(program, target, target)

            try:
                await asyncio.to_thread(smooth)
            except EngineError as exc:
                log.warning("a sound that crackles is left as it was made: %s", exc)
        return target

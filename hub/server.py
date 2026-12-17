"""The hub's web application: database, event bus and API in one process (D28)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.routing import Route

from common import __version__
from common.i18n import N_, tr
from common.paths import models_home

from . import autostart, cancelling, language, mcp_server, paces, privacy
from .agent_tools import AgentToolbox
from .agents import AgentRunner
from .api import (
    advice,
    agents,
    approvals,
    budgets,
    canvases,
    cards,
    changes,
    chatgpt,
    claude_code,
    connections,
    conversations,
    editor,
    enhance,
    events_ws,
    fetches,
    films,
    goals,
    gpu,
    history,
    install,
    links,
    llama,
    made_files,
    mail,
    mcp_servers,
    memory,
    model_settings,
    models,
    notes,
    openai,
    portable,
    processes,
    programs,
    projects,
    proving,
    release,
    sandbox,
    scenarios,
    schedules,
    setup,
    skills,
    sound,
    speech,
    stats,
    support,
    system,
    terminals,
    tuning,
    visual,
)
from .api import (
    autostart as autostart_api,
)
from .api import (
    batches as batches_api,
)
from .api import (
    connectors as connectors_api,
)
from .api import (
    council as council_api,
)
from .api import (
    dubs as dubs_api,
)
from .api import (
    knowledge as knowledge_api,
)
from .api import (
    language as language_api,
)
from .api import (
    personal as personal_api,
)
from .api import (
    personas as personas_api,
)
from .api import (
    privacy as privacy_api,
)
from .api import (
    prompts as prompts_api,
)
from .api import (
    quick as quick_api,
)
from .api import (
    research as research_api,
)
from .api import (
    study as study_api,
)
from .api import (
    transcripts as transcripts_api,
)
from .api import (
    translations as translations_api,
)
from .api import (
    voices as voices_api,
)
from .api.model_settings import run_check
from .approvals import ApprovalQueue
from .audio_server import TalkServer
from .auth import ensure_app_token, load_token_files
from .autonomous import Autonomy
from .backup import DailyBackup, migrate_keeping_a_copy
from .batch import Batches
from .calendar import Calendar
from .chat import ChatService
from .claude_code import ClaudeCodeRunner
from .completion import Completions
from .computer import Computer, vision_eyes
from .connections import ConnectionLock
from .connections import kept as kept_secrets
from .council import Council
from .db import Database, SchemaMismatch
from .director import Director
from .dubbing import Dubs
from .editor import Editor
from .enhance import Enhance
from .events import EventBus
from .fetched import Fetched
from .gateway.chatgpt_provider import NAME as CHATGPT
from .gateway.registry import build_default_gateway
from .goals import Goals
from .gpu_card import MAC, GpuCard
from .gpu_prefs import Prefs as GpuPrefs
from .gpu_prefs import Watcher as GpuWatcher
from .gpu_prefs import on_card as gpu_on_card
from .gpu_prefs import own_pids
from .history import History
from .judge import Judge
from .knowledge import Knowledge
from .links import Rescanner
from .mail import MailTools
from .mcp_client import McpServers
from .model_install import Installer
from .model_scan import Scanner
from .personas import Personas
from .processes import ProcessMonitor
from .programs import ProgramCatalog
from .projects import keep_private, list_projects, set_path
from .proving import ProvingGround
from .quick import Quick
from .release import Releases
from .research import Researcher
from .resources import FETCHING, Resources
from .retention import Keeper
from .review import Reviews
from .ripgrep import Fetcher
from .sandbox import orphans as sandbox_orphans
from .schedule import Scheduler
from .secrets import Masking, SecretStore, default_secret_store
from .security import BodyLimit, LocalOnlyMiddleware
from .settings import HubSettings
from .setup import Setup
from .sound import Sound
from .sound_pieces import Pieces
from .speech import Speech
from .study import Study
from .system_status import StatusMonitor, StillCard
from .telegram import TelegramBot
from .telegram_commands import Commands
from .terminals import TerminalManager
from .transcripts import Transcripts
from .translate import Translations
from .tuning import Tuner
from .utf8 import whole as _whole
from .visual import Visual
from .voices import Voices
from .watch import ProjectWatcher

log = logging.getLogger("hub")

# The hub's end (ВО89). Each part's stop waited for its background task without a limit, and a cancel may be lost
# (hub/cancelling.py): one part that did not come back left the process running for ever with hub.lock held - «Хаб
# не остановился за 20 с», and the next hub leaving at once. The whole end is meant to fit `hub stop`'s 20 s, so no
# part that stops as it should is cut short by STOP_S.
STOP_S = 30.0  # how long one part may take to stop
LEFT_S = 5.0  # and how long it is told to stop again after that, before it is left behind


MISFITS = {  # (the settings' audit, Н32) what pydantic says of a value that does not fit, in the person's words
    "missing": N_("не задано"),
    "string_too_long": N_("не длиннее {max_length} знаков"),
    "string_too_short": N_("не короче {min_length} знаков"),
    "string_type": N_("нужен текст"),
    "int_parsing": N_("нужно целое число"),
    "int_type": N_("нужно целое число"),
    "int_from_float": N_("нужно целое число"),
    "float_parsing": N_("нужно число"),
    "float_type": N_("нужно число"),
    "bool_parsing": N_("нужно «да» или «нет»"),
    "bool_type": N_("нужно «да» или «нет»"),
    "greater_than_equal": N_("не меньше {ge}"),
    "less_than_equal": N_("не больше {le}"),
    "greater_than": N_("больше {gt}"),
    "less_than": N_("меньше {lt}"),
    "too_long": N_("не больше {max_length} элементов"),
    "list_type": N_("нужен список"),
    "dict_type": N_("нужен набор полей"),
    "json_invalid": N_("это не JSON"),
}


def _misfit(error: dict[str, Any]) -> str:
    """What is wrong with a value, in the person's language where pydantic's kind of error is known (Н32): its
    English («String should have at most 20000 characters») came to the window as it was."""
    kind, ctx = str(error.get("type", "")), error.get("ctx") or {}
    if kind == "string_too_short" and ctx.get("min_length") == 1:
        kind = "missing"  # an empty line is not given
    said = MISFITS.get(kind)
    if said is not None:
        try:
            return tr(said, **{k: v for k, v in ctx.items() if isinstance(v, int | float | str)})
        except KeyError, IndexError, ValueError:
            pass
    return _whole(str(error.get("msg", "")))


async def invalid_request(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """The answer to a request that does not fit its route: where and what is wrong - never the value sent (the audit
    of internal errors, ВО56). FastAPI's own answer repeats it (`input`): a secret typed into a wrong field came back
    and went into the client's log; and half a smiley in it could not be written at all - 500 with a stack instead
    of 422, the request's sender told nothing."""
    said = [{"type": str(error.get("type", "")),
             "loc": [part if isinstance(part, int) else _whole(str(part)) for part in error.get("loc", ())],
             "msg": _misfit(error)} for error in exc.errors()]  # fmt: skip
    return JSONResponse({"detail": said}, status_code=422)


async def _stopped(name: str, stopping: Awaitable[Any]) -> None:
    """One part's stop at the hub's end, in a task of its own: its failure is the end's as before; past STOP_S the
    part is named in the log, told to stop until LEFT_S is over (a second cancel ends what lost its first) and left
    behind."""
    task = asyncio.ensure_future(stopping)
    try:
        done, _ = await asyncio.wait({task}, timeout=STOP_S)
    except asyncio.CancelledError:
        task.cancel()  # the end itself is cancelled: so is what it waited for, as when it was awaited here
        raise
    if done:
        if not task.cancelled():
            task.result()
        return
    log.error("the hub's end: %s did not stop in %g s - it is told again, and the end goes on", name, STOP_S)
    await cancelling.ended(task, limit_s=LEFT_S)


def create_app(settings: HubSettings, secret_store: SecretStore | None = None) -> FastAPI:
    """`secret_store` defaults to the OS store (Windows Credential Manager); tests pass their own."""
    requested = settings.llama_swap_url  # llama-swap's address as asked; its port may move at each start (39.2)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        nonlocal settings
        paths = settings.paths.ensure()
        keep_private(paths.root)  # the data folder is never served through a project, even LocalChat's own (D46)
        db = Database(paths.db)
        try:
            applied = migrate_keeping_a_copy(db, paths.backups)  # a copy of the database first (D46)
        except SchemaMismatch as exc:  # a newer AFO's database, or another build's (ВО110): not used, said why
            log.error("the database %s is not this program's: %s", paths.db, exc)
            db.close()
            with contextlib.suppress(OSError):
                paths.refused.write_bytes(str(exc).encode("utf-8"))  # the window waiting for the hub says it at once
            raise
        paths.refused.unlink(missing_ok=True)
        if applied:
            log.info("database %s: applied migrations %s", paths.db, applied)
        token_file = db.call(lambda conn: ensure_app_token(conn, paths.tokens))
        load_token_files(paths.tokens)  # masked in all a model sees, by value (D46)
        db.call(autostart.load_choices)  # llama-swap's config and its start, as chosen in the window (10.3)
        # where the hub moved off a port another program holds - it stays there next time (43.9)
        db.call(lambda conn: autostart.keep_hub_port(conn, settings.wanted_port, settings.port))
        if settings.move_llama_swap:  # another program on its port: AFO's own llama-swap on a free one (39.2) -
            # before all that talks to llama-swap is built with its address
            settings = replace(settings, llama_swap_url=await autostart.llama_swap_url(db, requested))
        if await autostart.find_running(db, settings.llama_swap_url):  # one the person runs already (10.4)
            log.info("llama-swap's paths: those of the one running")
        log.info("language: %s", db.call(language.load))  # what the hub writes for people (10.5)
        bus = EventBus(db)
        # what the hub keeps is masked by its value in all a model sees and in the logs, from the start (22.1)
        secrets_store = Masking(secret_store if secret_store is not None else default_secret_store())
        db.call(lambda conn: secrets_store.load(kept_secrets(conn)))
        gateway = build_default_gateway(db, settings.llama_swap_url, secrets_store)
        gateway.local_only = db.call(privacy.saved)  # (67.0) «Только локальные модели», from the first request on
        app.state.settings = settings
        # llama-swap while the hub runs - brought up when gone, started again with a new config (the settings'
        # audit, Н46, Н10); its lock is the hub's start's and the wizard's
        swap_log = paths.logs / "llama-swap.out.log"
        app.state.swap_keeper = autostart.SwapKeeper(settings.llama_swap_url, db, bus, swap_log,
                                                     catalog=gateway.sync_catalog,
                                                     manage=settings.manage_llama_swap)  # fmt: skip
        app.state.secrets = secrets_store
        app.state.lock = ConnectionLock(secrets_store)  # the connections' password (D13)
        app.state.run_store = autostart.default_run_store()  # the hub at Windows login (Q8)
        autostart.renamed(app.state.run_store, [autostart.default_run_store(name)
                                                for name in autostart.OLD_RUN_VALUES])  # 10.4b, 43.4  # fmt: skip
        app.state.db = db
        app.state.bus = bus
        app.state.gateway = gateway
        app.state.chatgpt = by_subscription = gateway.provider(CHATGPT)  # OpenAI's models, through its Codex

        async def chatgpt_limits(limits: list[dict]) -> None:
            await bus.publish("chatgpt.limits", {"limits": limits}, persist=False)

        by_subscription.on_limits = chatgpt_limits
        app.state.chat = ChatService(db, bus, gateway)
        app.state.chat.secrets = secrets_store
        app.state.editor = app.state.chat.editor = Editor(db, bus)  # VS Code's open file and commands (stage 6.6)
        app.state.approvals = ApprovalQueue(db, bus)
        app.state.completions = Completions(db, gateway, settings.llama_swap_url)  # the editor's grey text (D47)
        app.state.quick = Quick(db, bus, gateway, llama_swap_url=settings.llama_swap_url)  # (67.2) the overlay's
        # Claude Code (D8, D18): the user's CLI in a chat's project, with the hub's MCP and its approval queue
        app.state.hub_url = hub_url = f"http://{settings.host}:{settings.port}"  # where it listens (43.9)
        app.state.claude_code = ClaudeCodeRunner(db, bus, paths, lambda: hub_url)
        app.state.chat.claude_code, app.state.chat.approvals = app.state.claude_code, app.state.approvals
        app.state.approvals.reads = app.state.chat.read_the_web  # a card says the chat read what others wrote (D19)
        app.state.chat.snapshots = paths.snapshots  # the files before and after each write (stage 5, D17)
        app.state.chat.sandboxes = paths.root / "worktrees"  # «Песочница» chats' worktrees (D17, 9.4b)
        app.state.chat.blobs = paths.blobs  # files and pictures sent with messages (2026-10-29)
        app.state.chat.files = paths.made_files  # (73.3) the files a model made: data/files/<chat>
        app.state.skills_root = paths.root / "skills"  # (75.2) installed skills' folders
        app.state.autonomy = app.state.chat.autonomy = Autonomy(db, bus, app.state.approvals)  # D40
        app.state.toolbox = app.state.chat.toolbox = AgentToolbox(db, bus, app.state.approvals, paths.root / "sandbox",
                                                                  secrets=secrets_store)  # fmt: skip
        app.state.mcp = app.state.chat.mcp = McpServers(db, bus, secrets_store)  # outside MCP servers (9.5, D42)
        app.state.computer = app.state.chat.computer = Computer(  # the agent's hands on the desktop (9.6, D41)
            db,
            bus,
            paths.root / "computer",
            see=vision_eyes(db, gateway),
            still_running=lambda run: run in app.state.chat.busy,
            watched=lambda: getattr(app.state, "app_windows", 0) > 0,  # the window draws the frame and «stop»
        )
        app.state.agents = AgentRunner(db, bus, app.state.chat)  # the hub's own agents (stage 5, D16)
        app.state.chat.agents = app.state.agents  # a coordinator gives tasks to other agents (D20)
        app.state.judge = Judge(db, bus, gateway, paths.snapshots)  # checks goals and agents' reports (D44, 11.2)
        app.state.research = Researcher(db, bus, app.state.judge, secrets_store)  # (77) «Исследование»
        app.state.council = Council(db, bus, gateway, app.state.judge, app.state.chat)  # (81) «Совет моделей»
        app.state.knowledge = Knowledge(db, bus, paths.root / "knowledge.db")  # (84) «База знаний»: its own index
        app.state.knowledge.chat = app.state.chat
        app.state.chat.knowledge = app.state.knowledge
        app.state.goals = app.state.chat.goals = Goals(db, bus, app.state.chat, app.state.judge)  # D44, 11.1
        app.state.agents.goals = app.state.goals  # a coordinator's tasks are checked as goals are (16.3, D50)
        app.state.proving = ProvingGround(db, bus, app.state.chat, app.state.goals, paths.root / "proving")  # D45
        app.state.autonomy.judge = app.state.judge
        app.state.chat.judge = app.state.judge  # a scan's page is read by a model that sees (71.5)
        # approvals from the phone (D21): talks to Telegram only once the user has set the bot's token
        app.state.mail = app.state.chat.mail = MailTools(db, secrets_store)  # the user's mailbox (9.4b, Q21)
        app.state.calendar = app.state.chat.calendar = Calendar(secrets_store)  # (76.2) by its private link
        app.state.browser_profile = paths.root / "browser" / "profile"  # (78.1) the agent's browser's own profile
        app.state.scheduler = Scheduler(db, bus, app.state.agents,  # goals on a schedule and on events (9.7)
                                        tick_s=settings.schedule_tick_s or 20.0, mail=app.state.mail)  # fmt: skip
        state = app.state  # (69.3, 69.5) the bot's commands: agents, chats, schedules, the agents' questions
        commands = Commands(db, state.approvals, state.agents, state.chat, state.scheduler, autonomy=state.autonomy)
        app.state.telegram = TelegramBot(db, bus, app.state.approvals, secrets_store,
                                         quiet=app.state.scheduler.quiet_now, commands=commands,
                                         chat=app.state.chat)  # (69.4) the person's words - questions  # fmt: skip
        # another program let llama-swap's port go: llama-swap starts, as the hub's start does it (23.4)
        # the tests' hub sees a card at rest with nothing of others on it (Т2): the person's game holds no test
        app.state.status = StatusMonitor(bus, settings.llama_swap_url, settings.status_interval_s,
                                         gpu=None if settings.real_gpu else StillCard(),
                                         freed=lambda: _initial_sync(app))  # fmt: skip
        app.state.chat.status = app.state.status  # (82.1) «Авто» sees the local models in memory
        app.state.card = GpuCard()  # who holds the graphics card: the Studio, an install's trial (48's review)
        app.state.status.on_local = app.state.card.observed
        # (79) «Пачка»: one request for each of many files or rows, while the computer is free
        app.state.batches = Batches(db, bus, app.state.judge, app.state.card, paths.root / "batches")
        app.state.batches.chat = app.state.chat
        # who asks its local models (48.9а): a local model's turn and the editor's completion count as a whole
        app.state.chat.card = app.state.completions.card = app.state.quick.card = app.state.card
        app.state.installer = Installer(
            db,
            bus,
            gateway,
            secrets_store,
            llama_swap_url=settings.llama_swap_url,
            status=lambda: app.state.status.latest or app.state.status.machine,
            computer=paths.computer,
            answers=paths.hf_answers,
        )  # local models (10.1, D37)
        app.state.status.on_machine = app.state.installer.note_machine  # computer.json (35.2, D58)
        app.state.chat.memory_now = app.state.installer.memory_now  # «сейчас свободно…» while a model loads (38.2)
        app.state.installer.trial = lambda model, client: run_check(app.state, model, client)
        app.state.scanner = Scanner(db, bus)  # models already on the drives (15.1)
        # launch settings by measurement (15.2): after an install, after llama.cpp's update, on the window's word
        # it holds the card while it measures (48.9б1): it waits for the Studio and a trial, a senior stops it
        app.state.tuner = Tuner(db, bus, app.state.card, url=settings.llama_swap_url, space=app.state.installer.space,
                                drafts=app.state.installer.draft_paths)  # fmt: skip
        # guessing ahead (42.5): after an install its draft model comes by itself, then the tuning measures with it;
        # a draft that gave nothing goes once no model uses it
        app.state.installer.on_done = lambda model_id: app.state.installer.speed_up(model_id, automatic=True)
        app.state.installer.on_speed_up = lambda model_id, auto: app.state.tuner.request(model_id, auto=auto)
        app.state.tuner.on_tuned = app.state.installer.tuned
        app.state.installer.on_renamed = app.state.tuner.rename  # what was measured stays the model's (36.1)
        # programs on the graphics card go to the integrated graphics, its memory stays the models' (43.6)
        app.state.gpu = GpuWatcher(
            db,
            bus,
            GpuPrefs(db),
            interval_s=settings.gpu_interval_s,
            own=lambda: own_pids(settings.llama_swap_url),
            look=None if settings.real_gpu else (lambda luids: []),  # the tests' hub: no programs of others (Т2)
        )  # AFO's own on the card (after 45.5)
        # the card is still (48.9б2): its load low - the status monitor's look - and no game on it, even at low load,
        # nor another program's model (after 45.5): what the card holds, by the same look, says it is real
        app.state.card.load = lambda: ((app.state.status.latest or {}).get("gpu") or {}).get("util_pct")
        if MAC and settings.real_gpu:
            app.state.card.fresh_load = app.state.status.fresh_load
        app.state.card.other = lambda: gpu_on_card(
            app.state.gpu.state, ((app.state.status.latest or {}).get("gpu") or {}).get("vram_used_mib"),
            app.state.installer.reserve.get("vram_gib", 1.0))  # fmt: skip
        app.state.card.looked = lambda: app.state.gpu.looked  # when that state was looked at (the live check)
        # the card given by «Выгрузить», the Studio's queue held - in the hub's status, at once when it changes (48.9д)
        app.state.status.card = lambda: {**app.state.card.state(), "studio_held": app.state.visual.held}
        app.state.card_news = set()
        app.state.card.on_change = lambda: _keep(app.state.card_news, app.state.status.card_changed())
        # one at a time on the graphics card (34.4): a trial waits for the local requests (the card's count, 48.9а) and
        # while the Studio holds the card (47.1), stops tuning (48.9б1), then holds it to its end (48's review)
        app.state.installer.card = app.state.card
        app.state.releases = Releases(db, bus, paths.root / "updates")  # AFO's own updates (10.4d)
        app.state.setup = Setup(
            db,
            bus,
            gateway,
            app.state.installer,
            llama_swap_url=settings.llama_swap_url,
            logs=paths.logs,
            starting=app.state.swap_keeper.lock,
        )  # the first-run wizard (10.2)
        app.state.setup.on_updated = lambda: app.state.tuner.request_all(auto=True)  # a newer llama.cpp: measured anew
        app.state.installer.engine_coming = lambda: app.state.setup.job.get("status") in FETCHING  # 39.3
        app.state.installer.engine_unfit = app.state.setup.unfit  # (95.5) a start that failed: was it the card?
        # what local models need, on the disk: AFO's own engine missing - fetched at the start and when the window
        # comes (39.1); the person's own llama-swap never touched
        app.state.resources = Resources(
            db, app.state.setup, url=settings.llama_swap_url, enabled=settings.fetch_engines
        )
        app.state.visual = Visual(db, bus, llama_swap_url=settings.llama_swap_url, media=paths.media,
                                  machine=lambda: app.state.installer.machine(),
                                  card=app.state.card)  # pictures (29.4, D55)  # fmt: skip
        app.state.chat.visual = app.state.visual  # a chat's model draws too (29.6)
        swap = urlsplit(settings.llama_swap_url)  # AFO's own ports: no page of them for page_snapshot (61.7)
        app.state.chat.own_ports = {settings.port, swap.port or (443 if swap.scheme == "https" else 80)}
        # a film's added sound (53): audio.cpp beside ffmpeg, its models beside the others'
        app.state.sound = Sound(bus, card=app.state.card, llama_swap_url=settings.llama_swap_url,
                                tools=app.state.visual.tools, models=models_home(),
                                build=app.state.setup.audio_build)  # fmt: skip
        app.state.telegram.sound = app.state.sound  # (69.7) a voice message from the phone heard here
        # (86) «Расшифровка»: a long recording heard piece by piece by the dictation's recogniser
        app.state.transcripts = Transcripts(db, bus, app.state.visual.tools, app.state.judge)
        app.state.transcripts.recognize = app.state.sound.hear_piece
        # (87) «Перевести ролик»: its words by the transcripts, its lines by the judge's way, its voice by the hub's
        app.state.dubs = Dubs(db, bus, app.state.visual.tools, app.state.transcripts, app.state.judge)

        async def dub_voice(target, cancel, text, voice, language):
            return await app.state.sound.speak(target, cancel, text=text, voice=voice, tongue=language)

        app.state.dubs.speak = dub_voice
        # (88) the person's own voices: their clips in AFO's data, read by every model of voice
        app.state.voices = Voices(db, bus, paths.root / "voices", app.state.visual.tools)
        app.state.voices.on_change = app.state.sound._changed
        # (90) «Персонажи»: their portraits in AFO's data, their chats put into their own memory
        app.state.personas = Personas(db, bus, paths.root / "personas", app.state.judge)
        app.state.reviews = Reviews(db, bus, app.state.judge)  # (91) «Проверить изменения»
        app.state.translations = Translations(db, bus, app.state.judge)  # (92) «Перевести…» документы
        app.state.study = Study(db, bus, app.state.judge)  # (93) «Учёба»: cards, tests, repetition
        app.state.telegram.files = paths.made_files  # (73.7) a task's made files sent with its report
        # (68.7, 74.2) reading aloud: the engine's own server keeps the voice loaded; the chat's model stays
        app.state.talk = TalkServer(app.state.sound, app.state.card, paths.root / "speech" / "server")
        app.state.speech = Speech(bus, db, app.state.sound, app.state.talk, paths.root / "speech" / "pieces")
        app.state.pieces = Pieces(db, bus, app.state.sound, paths.media)  # the Studio's «Аудио» (portion 5)
        # «Улучшить ролик» (54): its programs beside ffmpeg, RelayVSR's weights beside the models
        app.state.enhance = Enhance(bus, tools=app.state.visual.tools, models=models_home(),
                                    machine=lambda: app.state.installer.machine())  # fmt: skip
        app.state.visual.enhance = app.state.enhance  # its jobs run in the Studio's queue (54.5)
        app.state.director = Director(db, bus, app.state.judge, app.state.visual,
                                      app.state.sound)  # the Studio's films (50)  # fmt: skip
        app.state.director.space = app.state.installer.space  # what «Авто» may take here (64.2)
        # (64.5) how long this computer takes over a piece of sound: what the window says before «Собрать ролик»
        app.state.sound.measured = lambda model, took: db.acall(
            lambda conn: paces.note(conn, f"sound:{model}", took))  # fmt: skip
        app.state.visual.blobs = paths.blobs  # a chat's pictures: sources for «По картинке» (29.6б)
        app.state.fetched = Fetched(bus, paths.root / "fetched")  # a file by its link (63.5)
        app.state.visual.missing = app.state.installer.missing  # a model's file deleted by hand (48's review)
        if (swap := app.state.gateway.provider("llama-swap")) is not None:  # a video holds the card (29.8а)
            swap.gate = app.state.card.gate
            swap.gate_words = app.state.card.words
            swap.asking = app.state.card.asking  # each request counted on the card, with who asks (48.9а)
            swap.answering = app.state.card.answering  # and its answer going on, past the gate (the Studio's audit)
            swap.unreachable = lambda: app.state.swap_keeper.soon("a local request did not reach it")  # (Н46)
        app.state.started_monotonic = time.monotonic()
        app.state.card_drafts = set()  # projects whose card a model is drafting now
        # the hub's own data may sit inside a project (this repository): its writes are not project changes
        app.state.history = History(db, bus, paths.snapshots)  # each new version of a project's file (stage 26)
        app.state.watcher = ProjectWatcher(
            bus, ignore=[paths.root], listed=lambda: db.acall(list_projects),
            relocate=lambda pid, folder: db.acall(lambda conn: set_path(conn, pid, folder)),
            check_s=settings.folder_check_s, keep=app.state.history.keep,
        )  # fmt: skip
        app.state.processes = ProcessMonitor(bus, db, settings.process_interval_s)
        app.state.rescanner = Rescanner(bus, db, app.state.processes, settings.links_quiet_s)
        app.state.ripgrep = Fetcher(bus, enabled=settings.fetch_ripgrep)
        app.state.programs = ProgramCatalog(bus, db, settings.programs_interval_s)
        app.state.backup = DailyBackup(paths.db, paths.backups, settings.backup_interval_s)
        app.state.keeper = Keeper(db, paths.root, bus)  # what the hub keeps on disk within D30's limits
        app.state.terminals = TerminalManager(bus, db, paths.terminals)
        app.state.chat.terminals, app.state.chat.processes = app.state.terminals, app.state.processes
        app.state.symbols = app.state.chat.symbols  # one index for the window's queries and the models' tools
        await bus.publish("hub.started", {"version": __version__, "migrations_applied": applied})
        # the catalog syncs in the background: the hub answers at once even if llama-swap or the network is slow
        catalog = app.state.initial_sync = asyncio.create_task(_initial_sync(app))
        app.state.status.start()
        app.state.watcher.start(db.call(list_projects))
        app.state.processes.start()
        app.state.rescanner.start()
        app.state.ripgrep.start()
        app.state.programs.start()
        app.state.backup.start()
        await app.state.terminals.start(prune=False)  # its logs are pruned with the rest (hub/retention.py)
        app.state.keeper.start()
        expired = await app.state.approvals.start()
        if expired:
            log.info("%s approval requests left open by the last hub expired", expired)
        app.state.telegram.start()
        await app.state.scanner.start()  # what the last search found
        await app.state.tuner.start()
        app.state.gpu.start()  # the graphics card for models (43.6): not in tests
        await app.state.releases.start()  # says how the last update went, then checks now and then
        if await app.state.installer.start():
            log.info("model installs left going by the last hub wait for «Продолжить»")
        if await app.state.visual.start():
            log.info("pictures left going by the last hub failed")
        if await app.state.pieces.start():
            log.info("pieces of sound left going by the last hub failed")
        if await app.state.director.start():
            log.info("films left going by the last hub wait for «Продолжить»")
        if await app.state.fetched.start():
            log.info("files the last hub left half fetched are gone")
        app.state.scheduler.start(clock=settings.schedule_tick_s > 0)
        servers = asyncio.create_task(app.state.mcp.start())  # in the background: a slow server holds nothing up
        if kept := await app.state.chat.recover():  # (П4) before a goal or an agent goes on: it sees them
            log.info("answers the last hub was writing when it stopped all at once, kept as broken off: %d", kept)
        if await app.state.autonomy.expire_all():  # questions the last hub left open: the agents ask again
            log.info("open questions of autonomous runs expired")
        resumed = await app.state.agents.start()
        if resumed:
            log.info("agent runs going on after a restart: %s", resumed)
        if researching := await app.state.research.resume():  # (77.7) from the same question, pages not fetched again
            log.info("researches going on after a restart: %s", researching)
        if batching := await app.state.batches.start():  # (79.1) from the first item not done
            log.info("batches going on after a restart: %s", batching)
        await app.state.knowledge.start()  # (84.4) its folders watched, a pass over each
        await app.state.voices.load()  # (88.1) the person's own voices beside the built-in ones
        await app.state.personas.start()  # (90.4) quiet chats of the personas put into their memory
        await app.state.translations.start_up()  # (92.1) one cut off by a stop goes on when asked
        await app.state.study.start()  # (93.3) the daily reminder of the cards to repeat
        if hearing := await app.state.transcripts.start():  # (86.2) from the first piece not heard
            log.info("transcripts going on after a restart: %s", hearing)
        if await app.state.proving.start():  # before the goals go on: the proving ground's do not
            log.info("runs of the proving ground left going by the last hub are stopped")
        # the goals the last hub left at work, read before anybody is served (ВО68); they go on once the catalog is
        # read: their models must be known
        goals_on = asyncio.create_task(_resume_goals(app, await app.state.goals.left()))
        sweep = asyncio.create_task(_sweep_sandboxes(app))  # sandboxes of chats gone while the hub was off (D46)
        log.info("hub ready, app token in %s", token_file)
        try:
            # the MCP app is mounted, not run: its session manager lives in the hub's lifespan
            async with mcp.session_manager.run():
                yield
        finally:
            catalog.cancel()
            servers.cancel()
            goals_on.cancel()
            sweep.cancel()
            # each part's stop within STOP_S (`_stopped`, ВО89): one that does not come back is named in the log and
            # left behind, the rest of the hub ends
            await _stopped("the MCP servers' start", servers)
            await _stopped("the goals' going on", goals_on)
            await _stopped("the sandboxes' sweep", sweep)
            # the answers first, as «Стоп» ends them, while their tools, terminals and the database still work
            # (2026-11-11): their goals and agents go on after the restart; the goals' resuming is cancelled above,
            # so none of them is refused a turn and blocked. POST /v1/shutdown has done it already; a stop that came
            # another way (Ctrl+C) gets here once the server's time for its requests is over
            await release_waiting(app)
            await _stopped("mcp", app.state.mcp.stop())
            await _stopped("keeper", app.state.keeper.stop())
            app.state.computer.close()
            await _stopped("the catalog's first reading", catalog)
            await _stopped("status", app.state.status.stop())
            await _stopped("watcher", app.state.watcher.stop())
            await _stopped("processes", app.state.processes.stop())
            await _stopped("rescanner", app.state.rescanner.stop())
            await _stopped("ripgrep", app.state.ripgrep.stop())
            await _stopped("programs", app.state.programs.stop())
            await _stopped("backup", app.state.backup.stop())
            await _stopped("scheduler", app.state.scheduler.stop())
            await _stopped("installer", app.state.installer.stop())
            await _stopped("gpu", app.state.gpu.stop())
            await _stopped("fetched", app.state.fetched.close())  # a file coming by its link: no half of it left
            await _stopped("research", app.state.research.close())  # (77.7) it goes on at the next start
            await _stopped("batches", app.state.batches.close())  # (79.1) it goes on at the next start
            await _stopped("council", app.state.council.close())  # (81) a council's answers end with the hub
            await _stopped("knowledge", app.state.knowledge.close())  # (84) its readers and its watcher
            await _stopped("transcripts", app.state.transcripts.close())  # (86) it goes on at the next start
            await _stopped("dubs", app.state.dubs.close())  # (87) a video being made stops
            await _stopped("personas", app.state.personas.close())  # (90.4)
            await _stopped("reviews", app.state.reviews.close())  # (91) a check going stops
            await _stopped("translations", app.state.translations.close())  # (92) its pieces done stay
            await _stopped("study", app.state.study.close())  # (93)
            await _stopped("director", app.state.director.close())  # a film being shot: before the Studio's queue
            await _stopped("pieces", app.state.pieces.stop())  # the Studio's piece of sound: before the engine's parts
            await _stopped("speech", app.state.speech.close())  # (74.2) a reading, and the talk's server, end
            await _stopped("sound", app.state.sound.close())  # a part's download: what came stays
            await _stopped("enhance", app.state.enhance.close())
            await _stopped("visual", app.state.visual.stop())
            await _stopped("resources", app.state.resources.stop())  # a failed fetch's next try (39.1)
            await _stopped("setup", app.state.setup.stop())
            await _stopped("releases", app.state.releases.stop())
            await _stopped("scanner", app.state.scanner.stop())
            await _stopped("tuner", app.state.tuner.stop())
            await _stopped("telegram", app.state.telegram.stop())
            await _stopped("claude_code", app.state.claude_code.stop())
            await _stopped("chatgpt", by_subscription.stop())  # after the answers: its Codex writes none now
            await _stopped("terminals", app.state.terminals.stop())
            await bus.publish("hub.stopping", {})
            db.close()
            log.info("hub stopped")

    # the interactive docs pages are for browsers, which this hub does not serve (D31)
    app = FastAPI(
        title="AFO hub", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.add_middleware(BodyLimit)  # a file of settings of a gigabyte, refused by its length (the settings' audit, Н69)
    app.add_middleware(
        LocalOnlyMiddleware, allowed_hostnames=settings.allowed_hostnames, allowed_origins=settings.allowed_origins
    )
    app.add_exception_handler(RequestValidationError, invalid_request)
    # set by `python -m hub` once the server object exists; POST /v1/shutdown calls it - after release_waiting
    app.state.request_shutdown = None
    app.state.release_waiting = lambda: release_waiting(app)
    app.include_router(system.router)
    app.include_router(language_api.router)
    app.include_router(privacy_api.router)
    app.include_router(quick_api.router)
    app.include_router(events_ws.router)
    app.include_router(models.router)
    app.include_router(model_settings.router)
    app.include_router(portable.router)
    app.include_router(llama.router)
    app.include_router(install.router)
    app.include_router(visual.router)
    app.include_router(films.router)
    app.include_router(fetches.router)
    app.include_router(sound.router)
    app.include_router(enhance.router)
    app.include_router(setup.router)
    app.include_router(release.router)
    app.include_router(tuning.router)
    app.include_router(gpu.router)
    app.include_router(support.router)
    app.include_router(memory.router)
    app.include_router(schedules.router)
    app.include_router(scenarios.router)  # (70.1) the empty chat's cards
    app.include_router(made_files.router)  # (73.3-73.6) the files a model made, an answer or a canvas as a file
    app.include_router(speech.router)  # (74.2) reading aloud
    app.include_router(skills.router)  # (75.2) the agent's skills: plans and folders with SKILL.md
    app.include_router(mcp_servers.router)
    app.include_router(mail.router)
    app.include_router(sandbox.router)
    app.include_router(conversations.router)
    app.include_router(canvases.router)  # (72.2) a chat's canvases
    app.include_router(goals.router)
    app.include_router(proving.router)
    app.include_router(connections.router)
    app.include_router(autostart_api.router)
    app.include_router(editor.router)
    app.include_router(budgets.router)
    app.include_router(projects.router)
    app.include_router(programs.router)
    app.include_router(processes.router)
    app.include_router(terminals.router)
    app.include_router(cards.router)
    app.include_router(notes.router)
    app.include_router(links.router)
    app.include_router(approvals.router)
    app.include_router(claude_code.router)
    app.include_router(chatgpt.router)
    app.include_router(changes.router)
    app.include_router(history.router)
    app.include_router(agents.router)
    app.include_router(stats.router)
    app.include_router(advice.router)
    app.include_router(connectors_api.router)  # (76.1) the catalog of connections
    app.include_router(research_api.router)  # (77) «Исследование»
    app.include_router(batches_api.router)  # (79) «Пачка»
    app.include_router(council_api.router)  # (81) «Совет моделей»
    app.include_router(personal_api.router)  # (83) «Фильтр личного»
    app.include_router(knowledge_api.router)  # (84) «База знаний»
    app.include_router(transcripts_api.router)  # (86) «Расшифровка»
    app.include_router(dubs_api.router)  # (87) «Перевести ролик»
    app.include_router(voices_api.router)  # (88) «Свой голос»
    app.include_router(personas_api.router)  # (90) «Персонажи»
    app.include_router(translations_api.router)  # (92) «Перевести…»
    app.include_router(study_api.router)  # (93) «Учёба»
    app.include_router(prompts_api.router)  # (94) «Запросы»
    app.include_router(openai.router)
    # MCP for Cline, Claude Code and the like (D32): /mcp, with a client token
    mcp, mcp_app = mcp_server.build(app)
    app.router.routes.append(Route("/mcp", endpoint=mcp_app))
    return app


async def release_waiting(app: FastAPI) -> None:
    """The hub stops: what its requests wait for is let go before the server is told to end (the audit of internal
    errors, ВО43). The server waits for the requests in work, and Claude Code's approval_prompt waits for a person up
    to a day, its AskUserQuestion as long - the hub stopped listening and stayed, with hub.lock held, and the next
    hub left at once. The answers first, as «Стоп» ends them (ChatService.stop); then every open card and question
    expires, and whoever asked hears a «no» that says the hub is stopping. Called again, it finds nothing to do."""
    app.state.approvals.stop_waiting()  # a card closed by its run's end says the hub is stopping too
    await app.state.chat.stop()
    await app.state.agents.stopping()  # (A5) what of the agents waits aside of the answers: before the database closes
    cards = await app.state.approvals.release()
    questions = await app.state.autonomy.expire_all()
    if cards or questions:
        log.info("the hub stops: %s approval request(s), %s question(s) nobody answered are closed", cards, questions)


async def _sweep_sandboxes(app: FastAPI) -> None:
    """«Песочница» worktrees whose chat is gone - deleted while the hub was off, or before a sandbox went with its
    chat - removed with their branches and refs (D46). Git in a thread: the hub answers meanwhile."""

    def read(conn):
        return {r["id"] for r in conn.execute("SELECT id FROM conversations")}, {p.id: p for p in list_projects(conn)}

    try:
        live, by_id = await app.state.db.acall(read)
        gone = await asyncio.to_thread(sandbox_orphans, app.state.chat.sandboxes, live, by_id)
    except Exception:
        log.exception("left sandboxes were not swept")
        return
    if gone:
        log.info("sandboxes of chats that are gone, removed: %s", ", ".join(gone))


async def _resume_goals(app: FastAPI, left: list[tuple[str, str]]) -> None:
    """Chats' goals the last hub left at work (`left`) go on (D44, D16) - after the first catalog sync."""
    with contextlib.suppress(Exception):
        await app.state.initial_sync
    try:
        resumed = await app.state.goals.start(left)
    except Exception:
        log.exception("chats' goals did not go on after the restart")
        return
    if resumed:
        log.info("chats' goals going on after a restart: %s", resumed)


def _keep(tasks: set[asyncio.Task], work: Coroutine[Any, Any, Any]) -> None:
    """`work` in the background, kept till it ends: a task nobody holds may vanish."""
    task = asyncio.ensure_future(work)
    tasks.add(task)
    task.add_done_callback(tasks.discard)


async def _initial_sync(app: FastAPI) -> None:
    settings = app.state.settings
    try:  # AFO's own engine missing: fetched now, the wizard's Setup starts llama-swap when it is in (39.1)
        found = await app.state.resources.check()
        log.info("local models' programs: %s %s", found["status"], found.get("words", ""))
    except Exception:
        log.exception("looking at the local models' programs failed")
    if settings.manage_llama_swap:  # llama-swap down: the hub starts it first (Q8), then reads its models
        try:
            async with app.state.swap_keeper.lock:  # one start at a time (the settings' audit, Н46)
                wanted = await app.state.db.acall(autostart.llama_swap_wanted)
                swap_log = settings.paths.logs / "llama-swap.out.log"
                started = await autostart.ensure_llama_swap(settings.llama_swap_url, autostart.llama_swap_script(),
                                                            wanted, swap_log)  # fmt: skip
            log.info("llama-swap: %s", started)
            if started in ("started", "slow"):
                await app.state.bus.publish("llama_swap.started", {"ready": started == "started"})
        except Exception:
            log.exception("starting llama-swap failed")
    try:
        result = await app.state.gateway.sync_catalog()  # best effort: llama-swap or the network may be down
    except Exception:
        log.exception("startup catalog sync failed")
        return
    log.info("model catalog: %s", result)
    await app.state.bus.publish("models.synced", result)

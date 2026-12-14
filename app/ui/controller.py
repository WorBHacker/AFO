"""The window's logic for the QML view: talks to the hub, keeps what the view shows, takes the view's commands.

Everything goes through the hub (D2, D31): REST calls run off the GUI thread (Background), answers stream in as
events (EventThread). Streamed deltas are kept for every chat, so switching chats mid-answer loses nothing.
"""

from __future__ import annotations

import base64
import json
import logging
import math
import re
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from PySide6.QtCore import Property, QObject, QSettings, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication

from common import i18n
from common.i18n import N_, tr
from common.paths import DataPaths
from common.plain_errors import plain

from .. import palette, presenter
from ..events import EventThread
from ..hub_client import HubClient, HubError, connect, wanted_port
from ..tasks import Background
from . import commands, graphics, mentions, pictures, rows
from .activity import Activity
from .agent_keys_view import AgentKeys
from .agents import Agents
from .approvals import Approvals
from .attach_reader import DONE, FileReader
from .audio_view import AudioView
from .autonomy import AutonomyView
from .chat_folder import ChatFolder
from .check_view import CheckView
from .composer import Mentions
from .computer_view import ComputerView
from .connections import Connections
from .editor import EditorView
from .enhance_view import EnhanceView
from .feed import Feed
from .film_view import FilmView
from .goal_view import GoalView
from .gpu_view import GpuView
from .history_view import HistoryView
from .install_view import InstallView
from .link_files import LinkFiles, site_of
from .mail_view import MailView
from .mcp_view import McpView
from .memory_view import MemoryView
from .model_setup import ModelSetup
from .models import ATTACH_ROLES, CHAT_ROLES, RowModel
from .programs import Programs
from .projects import Projects
from .proving_view import ProvingView
from .reader import Readers
from .release_view import ReleaseView
from .sandbox_view import SandboxView
from .scenes import Scenes
from .schedule_view import SchedulesView
from .setup_view import SetupView
from .subscriptions import Subscriptions
from .tasks_view import TasksView
from .terminals import Terminals
from .theme import MOTIONS, Theme, glass_share
from .transfer_view import TransferView
from .translator import LANGUAGE_KEY
from .visual_view import VisualView

log = logging.getLogger("app.ui")

ANTHROPIC_KEY = "anthropic_api_key"
RENDER_INTERVAL_MS = 80  # a streamed answer is re-rendered at most ~12 times a second
RENDER_SHARE = 4  # ...and a render takes at most a quarter of the GUI thread: a long answer renders less often
RENDER_INTERVAL_MAX_MS = 1000
THINK_TICK_MS = 100
FLASH_MS = 6000
BATTERY_HINT_MS = 9000  # (63.4е) «подключите зарядку» in the capsule: a sentence longer than the usual word
MOVED_FLASH_MS = 20000  # the hub on another port (43.9): long enough to read and note the address
FELL_FLASH_MS = 15000  # the window fell back to the processor (Design.md, Д6.3)
GLASS_HINT_MS = 15000  # where the glass is switched on, said once (Д15.5)
GLASS_HINT_KEY = "ui/glass_hint"  # app.ini: said on this computer - not a setting, «Перенос» does not carry it
# «Настройки → Вид → Отрисовка» (Design.md, Д6.4): what draws the window, and why the window says it does
RENDER_NAMES = {"auto": N_("Авто"), "cpu": N_("Процессор"), "integrated": N_("Встроенная графика"),
                "card": N_("Видеокарта")}  # fmt: skip
if sys.platform == "darwin":  # a Mac (Д8.3): its graphics is the chip's, drawn by Metal; it has no card
    RENDER_NAMES = {"auto": N_("Авто"), "cpu": N_("Процессор"), "integrated": N_("Графика чипа")}
RENDER_WHY = {
    "chip": N_("память у Mac одна: моделям окно на графике не мешает"),
    "screens-integrated": N_("экраны подключены к ней, видеокарта остаётся моделям"),
    "screens-card": N_("экраны подключены к видеокарте, её память остаётся моделям"),
    "none": N_("выбранной графики на этом компьютере нет"),
    "fell": N_("прошлый запуск на графике не показал окно"),
}
RENDER_ABSENT = {"integrated": N_("Встроенной графики на этом компьютере нет"),
                 "card": N_("Видеокарты на этом компьютере нет")}  # fmt: skip
FELL_SAID = {  # the way the last start was drawn with and never showed the window
    "card": N_(
        "Прошлый запуск на видеокарте не показал окно — теперь рисует процессор. Попробовать снова: "
        "«Настройки → Вид → Отрисовка»"
    ),
    "integrated": N_(
        "Прошлый запуск на встроенной графике не показал окно — теперь рисует процессор. Попробовать "
        "снова: «Настройки → Вид → Отрисовка»"
    ),
}
if sys.platform == "darwin":
    FELL_SAID["integrated"] = N_(
        "Прошлый запуск на графике чипа не показал окно — теперь рисует процессор. Попробовать снова: "
        "«Настройки → Вид → Отрисовка»"
    )
    RENDER_ABSENT["integrated"] = N_("Metal на этом Mac не отвечает: рисует процессор")
MODES = ("chats", "projects", "agent", "studio")  # «Студия» (48.7а): pictures and videos on a screen of their own
DRAFTS_KEY = "chat/drafts"  # app.ini: what was typed in each chat and not sent - kept across switches and crashes
NEW_CHAT = "new"  # the drafts' key of a chat not made yet; a project's session not made yet: "new:<project>" (Ч46)
# the events that change what a chat's history says - its rows, whether it answers: a history read before one of them
# reached the window is older than what the window shows (Ч3)
CHAT_TURNS = ("chat.run_started", "chat.message", "chat.done", "chat.error")
PROJECT_CONTEXT = 16384  # less context than this in a chat with a project: said (portion 6)
DRAFT_SAVE_MS = 700  # typing is saved this long after the last key
NOT_CONNECTED = N_("Хаб ещё не подключён")
LANGUAGE_WAIT_S = 3.0  # the language switch tells the hub on the window's thread: this long at most (Н20)
# opens the goal's card
GOAL_COMMAND = re.compile(r"^/(?:цель|goal)(?:\s+(.*))?$", re.IGNORECASE | re.DOTALL)  # i18n: keep
HUB_STATES = {
    "connecting": N_("подключение…"),
    "up": N_("подключён"),
    "lost": N_("нет связи, переподключение…"),
    "down": N_("недоступен"),
    "stopped": N_("остановлен"),
}


def written_on(row: dict[str, Any]) -> dict[str, Any]:
    """A broken-off answer's row as the row of the answer being written on from it (Э2): its words, then what comes."""
    return {**row, "key": "live", "streaming": True, "footer": "", "broken": False}


@dataclass
class LiveRun:
    """An answer being streamed: what arrived so far, and when it started thinking and answering."""

    model_id: str
    text: str = ""
    reasoning: str = ""
    before: str = ""  # the broken-off answer it writes on (Э2): its words stand before these
    text_at: int = 0  # where in the answer (its thinking) the words here begin: past its start in a window that came
    reasoning_at: int = 0  # in the middle of it, until the chat's read gives what was said before (Ч63)
    loading: str = ""
    memory: str = ""  # while it loads: other programs hold the memory the model needs (38.2)
    clock_from: float = field(default_factory=time.monotonic)
    answer_at: float | None = None

    @property
    def think_elapsed(self) -> float:
        return (self.answer_at or time.monotonic()) - self.clock_from

    @property
    def whole(self) -> str:
        return self.before + self.text

    @property
    def thinking(self) -> bool:
        return bool(self.reasoning) and not self.whole

    def add(self, what: str, piece: str, at: int | None) -> None:
        """A piece of the answer's `text` or its `reasoning`, at its place in it (`at`, the hub's word): one that is
        here already - the chat's read brought it first - is not written twice, and past a gap the words begin
        anew, until the read."""
        had, start = getattr(self, what), getattr(self, f"{what}_at")
        if at is not None and not start <= at <= start + len(had):
            had, start = "", at
        kept = had if at is None or at == start + len(had) else had[: at - start]
        setattr(self, what, kept + piece)
        setattr(self, f"{what}_at", start)

    def catch_up(self, said: dict[str, Any]) -> None:
        """What the hub's read of the chat says was written by then, and after it what has come here since."""
        for what in ("text", "reasoning"):
            whole, had, start = said.get(what) or "", getattr(self, what), getattr(self, f"{what}_at")
            if start <= len(whole):
                setattr(self, what, whole + had[len(whole) - start :])
                setattr(self, f"{what}_at", 0)


# the sidebar: as it was, and how far it may go - no narrower than its four tabs with their names (Design.md, Д3.3)
SIDEBAR_WIDTH, SIDEBAR_MIN, SIDEBAR_MAX = 264, 232, 560  # «Проекты» in bold: 49 points
# a mode whose sidebar holds more (Design.md, Д4.1): its usual width and its narrowest - the Studio's form, as wide as
# it was beside the navigator (320, and 280 in a narrow Studio)
MODE_SIDEBAR = {"studio": (320, 280)}
MAX_FILES, MAX_FILE_BYTES = 10, 20 * 1024 * 1024  # with one message, as the hub takes them (hub/attachments.py)
MAX_TOTAL_BYTES, TEXT_CHARS = 40 * 1024 * 1024, 200_000  # of one message's files, and of a file's text (the same)
PICTURE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
# (Ч43) what the hub would say of a file once the message went, said in its row as it is read (FileReader.looked)
WONT_GO = {"empty": N_("пустой файл — не отправится"), "blank": N_("в файле нет текста — не отправится"),
           "unknown": N_("не текст и не картинка — не отправится"),
           "word": N_("документ Word не читается — не отправится"),
           "photo": N_("снимок HEIC или AVIF — сохраните его как JPEG")}  # fmt: skip


def file_size(size: int) -> str:
    """«840 Б», «12 КБ», «1,4 МБ»."""
    if size < 1024:
        return tr("{size} Б", size=size)
    if size < 1024 * 1024:
        return tr("{size:.0f} КБ", size=size / 1024)
    return tr("{size} МБ", size=rows.decimal(f"{size / (1024 * 1024):.1f}"))


def read_files(files: list[dict[str, Any]]) -> list[dict[str, str]] | None:
    """The files for the hub: {name, data (base64)} (blocking: off the window's thread). A picture goes the size a
    model's service takes (app/ui/pictures.py): a phone's photograph as it is would be refused by a cloud service."""
    if not files:
        return None
    out = []
    for f in files:
        data, name = pictures.fitted(Path(f["path"]).read_bytes(), f["name"])
        out.append({"name": name, "data": base64.b64encode(data).decode("ascii")})
    return out


def kept_open(row: dict[str, Any], shown: dict[str, Any] | None) -> dict[str, Any]:
    """(step О3 г) A row made anew from the history, with the thinking and the tool calls the reader had opened in
    its copy on the screen (`shown`) open still - the history makes them closed."""
    if shown is None:
        return row
    think = row.get("thinking")
    if think and (shown.get("thinking") or {}).get("open"):
        row = {**row, "thinking": {**think, "open": True}}
    opened = {tool.get("id") for tool in shown.get("tools") or [] if tool.get("open")}
    if opened and row.get("tools"):
        row = {**row, "tools": [{**tool, "open": True} if tool.get("id") in opened else tool for tool in row["tools"]]}
    return row


def _read_drafts(settings: QSettings) -> dict[str, str]:
    try:
        found = json.loads(str(settings.value(DRAFTS_KEY) or "{}"))
    except ValueError:
        return {}
    return {str(k): v for k, v in found.items() if isinstance(v, str) and v} if isinstance(found, dict) else {}


TRAY_ITEMS = ("projects", "model", "quiet", "gpu")  # the tray menu's optional items (43.7)


class Controller(QObject):
    chatsChanged = Signal()
    currentChanged = Signal()  # another chat (or a new one) is open
    # the open chat's id is another: with `currentChanged`, and when a new chat is made by its first message - the
    # same chat, so no `currentChanged` (the view keeps its place, the goal's card its text), but an id at last (Ч20)
    currentIdChanged = Signal()
    headerChanged = Signal()  # its title or the line under it: not a switch, the view keeps its place
    modelChanged = Signal()
    effortChanged = Signal()
    attachmentsChanged = Signal()  # the files going with the next message
    busyChanged = Signal()
    hubChanged = Signal()
    noticed = Signal(str, str)  # the hub moved off its port: a notice outside the window too (the tray, 43.9)
    statusChanged = Signal()
    subscriptionChanged = Signal()  # Claude Code's subscription limits (20.3)
    sessionChanged = Signal()
    flashChanged = Signal()
    # a theme switch left the messages' HTML with the old colours: the chat view asks for its rows in sight (24.3)
    restyling = Signal()
    questionChanged = Signal()
    budgetsChanged = Signal()
    keyChanged = Signal()
    autostartChanged = Signal()
    modeChanged = Signal()
    chatProjectsChanged = Signal()
    contextChanged = Signal()
    fillChanged = Signal()  # how full the chosen model's window is, under the input (stage 40)
    chatRefusalChanged = Signal()  # the chat's model or its own choice of Strata's refusal vector
    chatQuestionChanged = Signal()  # the open chat's model asks (ask_user, Claude Code's AskUserQuestion)
    projectChatChanged = Signal()  # «Проекты»: the project's sessions, and whether one is open in the main area
    projectChatsHeightChanged = Signal()  # the line over «Чаты проекта», dragged
    sidebarWidthChanged = Signal()  # the sidebar's right edge, dragged
    trayChanged = Signal()  # the tray: there or not, what the cross does, «Выход» going on (43.2)
    retentionChanged = Signal()  # how long and how much the hub keeps (D30)
    doingChanged = Signal()  # «Очистить старое сейчас», «Перезапустить llama-swap» on their way (Н51, Н10)
    claudeCodeChanged = Signal()
    statsChanged = Signal()
    draftRestored = Signal(str)  # a message that did not go out comes back to the composer
    messageSent = Signal()  # the open chat's message went to the hub
    uiRequested = Signal(str)  # the view should open something: "models", "budgets", "settings", "rename", ...
    budgetError = Signal(str)  # the hub refused a budget (e.g. a warning above the limit)
    restartRequested = Signal()  # another language: the window opens again in it (10.5)

    def __init__(self, paths: DataPaths, settings: QSettings, theme: Theme, parent: QObject | None = None):
        super().__init__(parent)
        self.paths = paths
        self.settings = settings
        self.theme = theme
        # the scenes' one clock (Design.md, Д5.2) and the person's «Уютные сценки» (Д5.3)
        shown = str(settings.value("ui/scenes", "on")).strip().lower() not in ("off", "false")  # a file's word too
        self.scenes = Scenes(shown=shown, parent=self)
        self.graphics_fell = ""  # set by `python -m app`: the drawing this start fell back from, told once (Д6.3)
        # what draws this run and the adapters it was chosen from (`use_drawing`); the tests' window - the processor
        self._drawing = graphics.Drawing("cpu", why="the tests", reason="elsewhere")
        self._adapters: list[dict] = []
        self.bg = Background(self)
        self.bg.error.connect(self.show_error)
        self.client: HubClient | None = None
        self.events: EventThread | None = None
        self.models: dict[str, dict[str, Any]] = {}
        self.roles: dict[str, str] = {}  # the general settings' roles (D39): chat, cards, agents, fallback...
        self.model_list: list[dict[str, Any]] = []
        self.conversations: list[dict[str, Any]] = []
        self.busy: set[str] = set()
        self._stale_runs: set[str] = set()  # answers streaming when the link to the hub broke (_on_connected)
        self._interrupted: set[str] = set()  # chats whose answer the hub lost, not yet shown so (_end_dead_run)
        self.live: dict[str, LiveRun] = {}
        self._run_models: dict[str, str] = {}  # each running chat's model: a run's answers after tool steps, too
        self.llama_reachable: bool | None = None  # llama-swap answers, by the hub's last system.status (None: not yet)
        self.current: str | None = None
        self._shown: str | None = None  # the chat whose history the rows hold (None: the open one is not read yet)
        self._chat_seen = 0  # the open chat's turns so far (CHAT_TURNS, a message sent): `_read_chat` notes it (Ч3)
        self.messages = RowModel(self)
        self.session = presenter.Session()
        self.totals: dict[str, Any] | None = None
        self.budgets: list[dict[str, Any]] = []
        self._key_set = False
        self._autostart: dict[str, Any] = {}
        self._retention: dict[str, Any] = {}
        self._doing: set[str] = set()  # "prune", "restart": asked of the hub, not answered (Н51, Н10)
        self._status = rows.status_parts(None)
        self._battery_said = False  # (63.4е) the hint of a laptop on its battery: once each time it is unplugged
        self._limits: list[dict[str, Any]] = []  # Claude Code's subscription limits, as it last told them (20.3)
        self._hub_state = "connecting"
        self._title = tr("Новый чат")
        self._meta = ""
        self._count = 0  # the open chat: messages, money spent, the model of its last answer
        self._answer_counted = False  # ...and whether the answer going on is in the count already (Ч61)
        self._spent = 0.0
        self._last_author = ""
        self._flash = ""
        self._flash_error = False
        self._question: dict[str, str] = {}
        self._pending = None
        self._errors = 0
        self._link: bool | None = None  # events connection: never up yet / up / lost
        # the open chat's model. «chat/model» of the settings is another thing: the one the person chose last by hand,
        # which a new chat begins with when «Модель нового чата» names none (Ч40)
        self._model_id = str(settings.value("chat/model") or "")
        self._lost_model = ""  # (Ч41) the chat's model, not offered now: another stands in for it till it is back
        self._told_lost = ""  # the one the person was told of
        self._model_names: dict[str, str] = {}  # every model's name seen so far: one not offered is named by it too
        self._new_chosen = 0  # `_chosen` as the new chat began: a model chosen in it since stays
        self._roles_read = False  # what a new chat begins with is not known before
        self._effort = str(settings.value("chat/effort", "medium"))
        mode = str(settings.value("ui/mode", "chats"))
        self._mode = mode if mode in MODES else "chats"
        self._render_timer = self._timer(RENDER_INTERVAL_MS, self._render_live, single=True)
        self._think_timer = self._timer(THINK_TICK_MS, self._render_live)
        self._flash_timer = self._timer(FLASH_MS, lambda: self._set_flash(""), single=True)
        self._drafts = _read_drafts(settings)  # chat id (NEW_CHAT for one not made yet) -> its unsent text
        self._drafts_timer = self._timer(DRAFT_SAVE_MS, self._save_drafts, single=True)
        # (Ч11) the chats a message is on its way to the hub from, by the drafts' keys - NEW_CHAT: the chat is being
        # made, for its first message or for `ensure_chat`; and those who wait for that chat: (done, failed), by its key
        self._sending: set[str] = set()
        self._chat_waiters: dict[str, list[tuple[Callable[[str], None], Callable[[Exception], None]]]] = {}
        self._chosen = 0  # (step О3 е) the models chosen so far: one chosen while a chat is read stays
        # (step О2 а) the chats' turns ended so far, and each chat's last end by that count: a message whose turn ended
        # before the hub's answer to its POST came does not make the chat busy again
        self._ends = 0
        self._ended_at: dict[str, int] = {}
        self._over: set[str] = set()  # chats whose last turn the window saw end (Ч58)
        # (step О2 в) the files of a message that did not go out, by the drafts' keys: back when their chat is opened
        self._held_files: dict[str, list[dict[str, Any]]] = {}
        theme.changed.connect(self._restyle)
        self.projects = Projects(self)
        self.terminals = Terminals(self)
        self.projects.projectChanged.connect(lambda: self.terminals.set_project(self.projects.currentId))
        self.feed = Feed(self)
        self._chat_projects: list[str] = []  # the open chat's projects (a new chat's, until its first message)
        self._context_messages: list[dict[str, Any]] = []  # the open chat's stored context (system messages)
        self._fill: dict[str, Any] | None = None  # how full the model's window is after the chat's last answer (40)
        self._context_settings: dict[str, Any] = {"map": True, "live": True, "pinned": []}
        self._context_sent = 0  # changes of a chat's settings sent so far, and the last one to send each setting
        self._context_latest: dict[str, int] = {}
        self._context_rows: list[dict[str, Any]] = []
        self._chat_ask: dict[str, Any] = {}  # the open chat's question waiting for the user: {id, question, options}
        # chats whose broken-off answer is written on now (Э2): its row as it was - the run's text starts with it
        self._going_on: dict[str, dict[str, Any]] = {}
        # files for the next message: {path, name, size, picture, key, state, got, why} - the state "reading" (read in
        # a thread: how far, `got`), "ready", "failed" (`why`; it can be read again), "big" (over MAX_FILE_BYTES, or
        # one the hub takes in no chat - `verdict`, Ч43: it stays a row that says so, and does not go) (Design.md,
        # Д10.7)
        # (63.5) a file by its link is a row too: "loading" while the hub fetches it (`link` - its address, no `path`
        # yet: it does not go with a message), then a file on this computer as the others - "ready", or "failed"
        self._files: list[dict[str, Any]] = []
        self._reader = FileReader(self)
        self._reader.read.connect(self._file_read)
        self._reader.looked.connect(self._file_looked)
        self.links = LinkFiles(self)  # the files fetched by their links: the composer's, the Studio's, a film's
        self.attached = RowModel(self, ATTACH_ROLES)  # the same rows for the composer, kept in place
        self.attachmentsChanged.connect(lambda: self.attached.sync(self.attachments))
        self.modelChanged.connect(self.attachmentsChanged)  # «sees pictures?» is the model's
        self._project_chat = False  # «Проекты»: the open session in the main area instead of the project's overview
        self._new_home = ""  # a session not made yet: its project (it is made with its first message)
        self.modelChanged.connect(self.chatProjectsChanged)  # a cloud model sees local-only projects by name
        for signal in (self.chatsChanged, self.currentChanged, self.modeChanged, self.projects.projectChanged):
            signal.connect(self.projectChatChanged)
        # (Ч21) the sidebar's chats and the open project's sessions, row by row: a list given to the view anew with
        # every change took it back to its top
        self.chat_list = RowModel(self, CHAT_ROLES)
        self.session_list = RowModel(self, CHAT_ROLES)
        self.chatsChanged.connect(lambda: self.chat_list.arrange(self.chats))
        self.projectChatChanged.connect(lambda: self.session_list.arrange(self.projectChats))
        # (step О3 д) which chats answer changes with `busyChanged` alone too (the hub's status, a chat's read): the dot
        self.busyChanged.connect(lambda: self.chat_list.arrange(self.chats))
        self.busyChanged.connect(lambda: self.session_list.arrange(self.projectChats))
        self.projects.projectChanged.connect(self._project_switched)
        self.modelChanged.connect(self.chatRefusalChanged)  # the refusal switch: only a model with Strata's vector
        self.modelChanged.connect(self.fillChanged)  # another model: another window («из»)
        self.contextChanged.connect(self.chatRefusalChanged)
        self.projects.listChanged.connect(self.chatProjectsChanged)
        self.projects.projectChanged.connect(lambda: self.feed.set_project(self.projects.currentId))
        self.mentions = Mentions(self)
        self.approvals = Approvals(self)
        self.approvals.changed.connect(self._mark_waiting)
        self.chatQuestionChanged.connect(self._mark_waiting)
        self.agents = Agents(self)  # the hub's own agents (stage 5, D16)
        self.connections = Connections(self)  # keys and tokens behind the password (D13)
        self.programs = Programs(self)  # which programs the autonomous agent may control (D43)
        self.model_setup = ModelSetup(self)  # the models' settings (stage 8, D39)
        self.autonomy_view = AutonomyView(self)  # the Agent mode: the autonomous agent's tasks (stage 9, D40)
        self.autonomy_view.selectionChanged.connect(self.approvals._refresh)  # its approvals card follows the task
        self.memory_view = MemoryView(self)  # the agent's memory: facts and skills (stage 9.3)
        self.mcp_view = McpView(self)  # outside MCP servers, a section of Connections (9.5, D42)
        self.computer_view = ComputerView(self)  # the agent at the desktop: frame and «Стоп» (9.6, D41)
        self.schedules_view = SchedulesView(self)  # goals on a schedule and on events (9.7, Q23)
        self.gpu_view = GpuView(self)  # programs on the graphics card to the integrated graphics (43.7)
        self.mail_view = MailView(self)  # the agent's mailbox, a section of Connections (9.4b, Q21)
        self.agent_keys = AgentKeys(self)  # the user's API keys for the agent's requests (9.4b)
        self.subscriptions = Subscriptions(self)  # ChatGPT's and Claude Code's, a section of Connections
        self.sandbox_view = SandboxView(self)  # «Песочница»: a chat's changes in its worktree (D17, 9.4b)
        self.chat_folder = ChatFolder(self)  # Claude Code's folder in a chat with no project (31.7)
        self.install_view = InstallView(self)  # local models from Hugging Face (10.1, D37)
        self.setup_view = SetupView(self)  # the first-run wizard (10.2)
        self.release_view = ReleaseView(self)  # AFO's own updates (10.4d)
        self.check_view = CheckView(self)  # «Проверить систему» and the logs for support (10.6)
        self.transfer_view = TransferView(self)  # all the settings into a file and back (D46, 13.10)
        self.editor = EditorView(self)  # the code editor, one file at a time (D47, 14.2)
        self._tray = False  # the notification area has AFO's icon (app/ui/notify.py; not offscreen)
        self._quitting = False  # «Выход» in the tray goes on: the window closes for good (43.2)
        self.editor.closeCancelled.connect(lambda: self.set_quitting(False))  # the person kept the window
        self.readers = Readers(self)  # the viewer's text and its colours (24.1)
        self.history_view = HistoryView(self)  # «История файла»: a project file's versions (stage 26)
        self.visual_view = VisualView(self)  # «Нарисовать»: pictures (29.5, D55)
        self.film_view = FilmView(self)  # «Режиссёр» in the Studio: a film of scenes (50.9)
        self.audio_view = AudioView(self)  # «Аудио» in the Studio: pieces of sound of their own (portion 5)
        self.enhance_view = EnhanceView(self)  # «Улучшить ролик»: a video of the Studio's or a film's (54.6)
        for parts in (self.enhance_view.partsChanged, self.film_view.partsChanged):  # their downloads in «Установки»
            parts.connect(self.install_view.partsChanged)
        self.setup_view.openRequested.connect(lambda: self.uiRequested.emit("setup-first-run"))
        self.setup_view.modelsRequested.connect(lambda: self.uiRequested.emit("setup-first-model"))  # 39.3
        self.contextChanged.connect(self.sandbox_view.load)  # another chat, or its mode changed
        self.goal_view = GoalView(self)  # a chat's goal: its bar, its contract card, steering (D44, 11.3)
        self.currentChanged.connect(self.currentIdChanged)
        self.currentChanged.connect(self.goal_view.load)
        self.currentChanged.connect(self.chat_folder.load)
        self.tasks_view = TasksView(self)  # a coordinator's board: its tasks, live (16.4, D50)
        self.currentChanged.connect(self.tasks_view.load)
        self.modelChanged.connect(self.goal_view.editorChanged)  # the card names the model, its price; Claude Code
        self.proving_view = ProvingView(self)  # the proving ground and the models' exam (D45, 12.2)
        self.modelChanged.connect(self.proving_view.changed)  # «пробует …»: the chat's model
        self._claude_code: dict[str, Any] = {}  # is the user's Claude Code CLI there (stage 4, D8)
        self._stats: dict[str, Any] = {}  # what the hub learnt about its models and spending (stage 6, D11, D12)
        self._advice: dict[str, Any] = {}  # which model for the open chat (D11): shown, never switched to by itself
        self._priority = str(settings.value("chat/priority", "balanced"))
        self.activity = Activity(self)  # the title bar's capsule (Design.md, Д3.2): it listens to the views above

    def _timer(self, interval: int, slot, *, single: bool = False) -> QTimer:
        timer = QTimer(self)
        timer.setInterval(interval)
        timer.setSingleShot(single)
        timer.timeout.connect(slot)
        return timer

    # ================= properties for QML =================

    @Property(QObject, constant=True)
    def messageModel(self) -> RowModel:
        return self.messages

    @Property(QObject, constant=True)
    def chatModel(self) -> RowModel:
        return self.chat_list

    @Property(QObject, constant=True)
    def projectChatModel(self) -> RowModel:
        return self.session_list

    @Property(list, notify=chatsChanged)
    def chats(self) -> list:
        """«Чаты»: the ordinary chats - a project's sessions live in «Проекты» (2026-10-28, the user's word)."""
        return rows.chat_rows([c for c in self.conversations if not c.get("home_project")], self.busy, self.models)

    @Property(bool, notify=headerChanged)
    def chatReading(self) -> bool:
        """The open chat has not been read yet: its empty feed is no new conversation (Ч73)."""
        return self.current is not None and self._shown != self.current

    # ---------- a project's sessions: its chats, in «Проекты» (2026-10-28, the user's word) ----------

    @Property(list, notify=projectChatChanged)
    def projectChats(self) -> list:
        pid = self.projects.currentId
        return rows.chat_rows([c for c in self.conversations if pid and c.get("home_project") == pid], self.busy,
                              self.models) if pid else []  # fmt: skip

    @Property(bool, notify=projectChatChanged)
    def showProjectChat(self) -> bool:
        """«Проекты» shows the open session (or a new one being written) instead of the project's overview."""
        return self._mode == "projects" and self._project_chat and bool(self.projects.currentId)

    def _home_of(self, conversation_id: str | None) -> str:
        return next((c.get("home_project") or "" for c in self.conversations if c["id"] == conversation_id), "")

    def sidebar_start(self) -> int:
        """The width a mode not dragged on its own has: the one width of before Д3.3, or the usual."""
        return max(SIDEBAR_MIN, int(self.settings.value("ui/sidebarWidth", SIDEBAR_WIDTH) or SIDEBAR_WIDTH))

    @staticmethod
    def sidebar_least(mode: str) -> int:
        """The narrowest a mode's sidebar goes: the Studio's holds its form (Д4.1), the others 232."""
        return MODE_SIDEBAR.get(mode, (SIDEBAR_WIDTH, SIDEBAR_MIN))[1]

    def sidebar_width_of(self, mode: str) -> int | None:
        """A mode's own width (Design.md, Д3.3: the Studio's form wants room the chats do not); None - not dragged."""
        found = self.settings.value(f"ui/sidebarWidth/{mode}")
        return max(self.sidebar_least(mode), int(found)) if found not in (None, "") else None

    def set_sidebar_width_of(self, mode: str, width: int) -> None:
        """0: the usual width back for it (a double click on the edge)."""
        if width:
            self.settings.setValue(f"ui/sidebarWidth/{mode}", max(self.sidebar_least(mode), min(width, SIDEBAR_MAX)))
        else:
            self.settings.remove(f"ui/sidebarWidth/{mode}")
        self.sidebarWidthChanged.emit()

    def set_sidebar_start(self, width: int) -> None:
        self.settings.setValue("ui/sidebarWidth", max(SIDEBAR_MIN, min(width, SIDEBAR_MAX)))
        self.sidebarWidthChanged.emit()

    @Property(int, notify=sidebarWidthChanged)
    def sidebarWidth(self) -> int:
        """The sidebar's width in the mode shown, as the user dragged its right edge (2026-10-28, the user's word) -
        each mode its own (Д3.3); kept between runs."""
        own = self.sidebar_width_of(self._mode)
        if own is not None:
            return own
        start = self.sidebar_start()
        return max(start, MODE_SIDEBAR[self._mode][0]) if self._mode in MODE_SIDEBAR else start

    @Property(int, notify=sidebarWidthChanged)
    def sidebarMin(self) -> int:
        """The narrowest the sidebar goes in the mode shown (Д4.1: the Studio's form is in it)."""
        return self.sidebar_least(self._mode)

    @Slot(int)
    def setSidebarWidth(self, width: int) -> None:
        """The mode shown; 0: the usual width back (a double click on the edge)."""
        if width:
            self.set_sidebar_width_of(self._mode, width)
        else:
            usual = MODE_SIDEBAR.get(self._mode, (SIDEBAR_WIDTH, SIDEBAR_MIN))[0]
            self.settings.setValue(f"ui/sidebarWidth/{self._mode}", usual)
            self.sidebarWidthChanged.emit()

    @Property(bool, notify=trayChanged)
    def closeToTray(self) -> bool:
        """The window's cross hides it in the tray (43.2, the user's word); off - it closes the window, as before."""
        return self.settings.value("ui/close_to_tray", True) not in (False, "false")

    @Slot(bool)
    def setCloseToTray(self, on: bool) -> None:
        self.settings.setValue("ui/close_to_tray", bool(on))
        self.trayChanged.emit()

    @Property("QVariantMap", notify=trayChanged)
    def trayItems(self) -> dict:
        """Which of the tray menu's optional items it shows (43.7): projects, model, quiet, gpu - all by default."""
        return {name: self.settings.value(f"tray/{name}", True) not in (False, "false") for name in TRAY_ITEMS}

    @Slot(str, bool)
    def setTrayItem(self, name: str, on: bool) -> None:
        if name in TRAY_ITEMS:
            self.settings.setValue(f"tray/{name}", bool(on))
            self.trayChanged.emit()

    @Property(bool, notify=trayChanged)
    def hasTray(self) -> bool:
        return self._tray

    @Property(bool, notify=trayChanged)
    def hidesOnClose(self) -> bool:
        """The cross hides the window now: there is a tray to find AFO in, the switch is on, «Выход» is not going on."""
        return self._tray and self.closeToTray and not self._quitting

    def set_tray(self, available: bool) -> None:
        self._tray = available
        self.trayChanged.emit()

    @property
    def quitting(self) -> bool:
        return self._quitting

    def set_quitting(self, on: bool) -> None:
        self._quitting = on
        self.trayChanged.emit()

    @Property(int, notify=projectChatsHeightChanged)
    def projectChatsHeight(self) -> int:
        """How tall «Чаты проекта» is, as the user dragged its line (0: as tall as its chats need)."""
        return int(self.settings.value("projects/chatsHeight", 0) or 0)

    @Slot(int)
    def setProjectChatsHeight(self, height: int) -> None:
        self.settings.setValue("projects/chatsHeight", max(0, min(height, 4000)))
        self.projectChatsHeightChanged.emit()

    @Slot()
    def newProjectChat(self) -> None:
        """«Новый сеанс»: a chat of the open project - it stays in «Проекты»."""
        pid = self.projects.currentId
        if not pid:
            return
        self._new_chat(pid)

    @Slot(str)
    def openProjectChat(self, conversation_id: str) -> None:
        self._project_chat = True
        self.openChat(conversation_id)
        self.projectChatChanged.emit()

    @Slot()
    def showProjectOverview(self) -> None:
        """«Обзор проекта»: the overview - an open file closes."""
        self.projects.closeFile()
        self.show_project_view()

    def show_project_view(self) -> None:
        """The project's view (its overview or the open file) in the main area instead of a session: a file chosen
        in the tree or found by search shows (2026-10-29: it opened behind the session, unseen)."""
        if self._project_chat:
            self._project_chat = False
            self.projectChatChanged.emit()

    def _project_switched(self) -> None:
        """Another project chosen: its overview, unless the open session is its own."""
        if self._project_chat and self._home_of(self.current) != self.projects.currentId:
            self._project_chat = False

    @Property(str, notify=currentIdChanged)
    def currentId(self) -> str:
        return self.current or ""

    @Property(str, notify=headerChanged)
    def currentTitle(self) -> str:
        return self._title

    @Property(str, notify=headerChanged)
    def currentMeta(self) -> str:
        return self._meta

    @Property(str, notify=modelChanged)
    def modelId(self) -> str:
        return self._model_id

    @Property(str, notify=modelChanged)
    def modelName(self) -> str:
        if self._model_id in self.models:
            return rows.model_name(self.models, self._model_id)
        return tr("Выберите модель") if self.models else tr("Нет моделей")

    @Property(bool, notify=modelChanged)
    def modelCloud(self) -> bool:
        return self._model_id in self.models and not rows.is_local(self.models, self._model_id)

    @Property(list, notify=modelChanged)
    def pickerItems(self) -> list:
        return rows.picker_items(self.model_list, set(self._status["loaded"]), self._model_id, self._advice,
                                 subscription=presenter.subscription(self._limits)[0],
                                 chatgpt=self.subscriptions.line, unified=self._status["unified"])  # fmt: skip

    @Property(str, notify=subscriptionChanged)
    def subscriptionLine(self) -> str:
        return presenter.subscription(self._limits)[0]

    @Property(str, notify=subscriptionChanged)
    def subscriptionText(self) -> str:
        line = self.subscriptionLine
        return tr("Claude Code: {line}", line=line) if line else ""

    @Property(str, notify=subscriptionChanged)
    def subscriptionTip(self) -> str:
        return presenter.subscription(self._limits)[1]

    @Property(bool, notify=subscriptionChanged)
    def subscriptionWarn(self) -> bool:
        return presenter.subscription(self._limits)[2]

    def load_limits(self) -> None:
        self._call(lambda: self.client.claude_code_limits(), lambda found: self._set_limits(found.get("limits") or []),
                   lambda _e: None)  # fmt: skip

    def _set_limits(self, limits: list[dict[str, Any]]) -> None:
        self._limits = limits
        self.subscriptionChanged.emit()
        self.modelChanged.emit()  # the picker says it at Claude Code's models

    @Property(str, notify=modelChanged)
    def modelCountText(self) -> str:
        n = len(self.model_list)
        return f"{n} {presenter.plural(n, 'модель', 'модели', 'моделей')}"

    def _depth(self) -> str:
        """The depth a message goes with (0.1.13): the one chosen, or the nearest the chat's model takes at or below
        it - the choice itself stays for the next model."""
        return presenter.effort_for(self.models.get(self._model_id), self._effort)

    @Property(str, notify=effortChanged)
    def effort(self) -> str:
        return self._depth()

    @Property(str, notify=effortChanged)
    def effortLabel(self) -> str:
        return dict(presenter.efforts()).get(self._depth(), self._depth())

    @Property(list, notify=effortChanged)
    def efforts(self) -> list:
        """The depths the chat's model takes (0.1.13: Qwen3.8 - three of the five)."""
        only = presenter.model_efforts(self.models.get(self._model_id))
        return [{"value": v, "label": label} for v, label in presenter.efforts(only)]

    @Property(bool, notify=busyChanged)
    def busyNow(self) -> bool:
        return self.current is not None and self.current in self.busy

    @Property(bool, notify=busyChanged)
    def sendingNow(self) -> bool:
        """(Ч11) A message of the open chat is on its way to the hub - for a new chat, the chat is being made: the
        next message waits in the input till the hub has answered."""
        return self._here() in self._sending

    @Property(str, notify=hubChanged)
    def hubState(self) -> str:
        return self._hub_state

    @Property(list, notify=statsChanged)
    def statsRows(self) -> list:
        names = {m["id"]: m["name"] for m in self.model_list}
        return rows.stats_rows(self._stats.get("models") or [], names)

    @Property(str, notify=statsChanged)
    def forecastText(self) -> str:
        return rows.forecast_text(self._stats.get("spending"))

    @Slot()
    def loadStats(self) -> None:
        def show(found: dict[str, Any]) -> None:
            self._stats = found
            self.statsChanged.emit()

        self._call(lambda: self.client.stats(), show, lambda _e: None)

    @Property(bool, notify=claudeCodeChanged)
    def claudeCodeInstalled(self) -> bool:
        return bool(self._claude_code.get("installed"))

    @Property(str, notify=hubChanged)
    def hubPort(self) -> str:
        return presenter.hub_port(self.client.base_url if self.client else None)

    @Property(str, notify=hubChanged)
    def hubMoved(self) -> str:
        """43.9: another program holds the hub's own port, the hub listens on another one - where its address was
        typed by hand, the new one goes. Empty while it is on its own port."""
        parts = urlsplit(self.client.base_url) if self.client else None
        if parts is None or parts.port in (None, wanted_port()):
            return ""
        return tr("Порт {wanted} занят другой программой — хаб AFO теперь на {address}. Где адрес хаба вписан руками "
                  "(Cline, расширение VS Code), впишите новый", wanted=wanted_port(),
                  address=f"{parts.hostname}:{parts.port}")  # fmt: skip

    def _tell_moved(self) -> None:
        """Once for each new port: the flash, and a notice for a window hidden in the tray (43.9)."""
        said, port = self.hubMoved, presenter.hub_port(self.client.base_url if self.client else None)
        if not said:
            self.settings.remove("hub/told_port")
        elif str(self.settings.value("hub/told_port", "")) != port:
            self.settings.setValue("hub/told_port", port)
            self.flash(said, ms=MOVED_FLASH_MS)
            self.noticed.emit("AFO", said)

    def _tell_fell(self) -> None:
        """Once, as the window has its hub: the last start on graphics never showed the window (Д6.3)."""
        if self.graphics_fell in FELL_SAID:
            self.flash(tr(FELL_SAID[self.graphics_fell]), ms=FELL_FLASH_MS)
        self.graphics_fell = ""

    def _tell_glass(self) -> None:
        """Once on this computer (Design.md, Д15.5; the user's answer, 2026-12-10: «Оставить и подсказать»): the
        processor draws the window though the computer has graphics - «Авто» leaves a card to the models -, so the
        glass of the panel, the windows and the menus is not there at all. The window says where it is switched on.
        Not over another word of this start, and not when the person chose the processor themselves."""
        if self._drawing.way != "cpu" or self._drawing.reason == "word" or self._flash:
            return
        if self.settings.value(GLASS_HINT_KEY) or not {"integrated", "card"} & graphics.present(self._adapters):
            return
        self.settings.setValue(GLASS_HINT_KEY, "said")
        self.settings.sync()
        self.flash(tr("Стекло панели, окон и меню рисует только графика. Включить: «Настройки → Вид → Отрисовка»"),
                   ms=GLASS_HINT_MS)  # fmt: skip

    @Property(str, notify=hubChanged)
    def hubTooltip(self) -> str:
        where = self.client.base_url if self.client else tr("адрес ещё не известен")
        return tr("Хаб: {state}\n{where}", state=tr(HUB_STATES[self._hub_state]), where=where)

    @Property("QVariantMap", notify=statusChanged)
    def status(self) -> dict:
        return self._status

    @Property(str, notify=sessionChanged)
    def sessionText(self) -> str:
        return self.session.text()

    @Property(str, notify=sessionChanged)
    def sessionTooltip(self) -> str:
        tooltip = self.session.tooltip(self.totals)
        if self.budgets:
            tooltip += tr("\n\nБюджеты:\n{lines}", lines="\n".join(presenter.budget_line(b) for b in self.budgets))
        return tooltip

    @Property(bool, notify=sessionChanged)
    def sessionWarn(self) -> bool:
        return presenter.budgets_state(self.budgets) != "ok"

    @Property(str, notify=flashChanged)
    def flashText(self) -> str:
        return self._flash

    @Property(bool, notify=flashChanged)
    def flashError(self) -> bool:
        return self._flash_error

    @Property("QVariantMap", notify=questionChanged)
    def question(self) -> dict:
        return self._question

    @Property(list, notify=budgetsChanged)
    def budgetItems(self) -> list:
        return commands.budget_items(self.budgets)

    @Property(list, notify=budgetsChanged)
    def budgetScopes(self) -> list:
        return commands.budget_scopes(self.model_list, self.budgets)

    @Property(list, constant=True)
    def budgetPeriods(self) -> list:
        return [{"id": v, "name": label} for v, label in presenter.periods()]

    @Property(list, constant=True)
    def budgetActions(self) -> list:
        return [{"id": v, "name": label} for v, label in presenter.hard_actions()]

    @Property(bool, notify=keyChanged)
    def keySet(self) -> bool:
        return self._key_set

    @Property(str, notify=modeChanged)
    def mode(self) -> str:
        return self._mode

    @Property(list, notify=chatProjectsChanged)
    def chatProjects(self) -> list:
        """The chat's projects: {id, name, hidden} - hidden when the chosen model is a cloud one and the project
        is local-only (the model then gets its name and nothing more, D10)."""
        known = {p["id"]: p for p in self.projects.items}
        cloud = self.modelCloud
        return [
            {"id": pid, "name": known[pid]["name"], "hidden": cloud and not known[pid].get("cloud_ok")}
            for pid in self._chat_projects
            if pid in known
        ]

    @Property(str, notify=chatProjectsChanged)
    def projectWarning(self) -> str:
        """(«Стабилизация», portion 6, the user's words: «В режиме проекта предупреждать, если выбранная модель не
        умеет») A chat with a project and a local model that takes no tools - or has less context than a project's
        tools leave room in (their definitions take some 2K before the first message)."""
        model = self.models.get(self._model_id) or {}
        if not self._chat_projects or model.get("locality") != "local":
            return ""
        caps, name = model.get("capabilities") or {}, model.get("name") or self._model_id
        if caps.get("tools") is False:
            return tr("«{name}» не умеет вызывать инструменты — в проекте она сможет только отвечать текстом. "
                      "Выберите другую модель или включите «Инструменты» в её настройках", name=name)  # fmt: skip
        context = caps.get("context")
        if isinstance(context, int) and 0 < context < PROJECT_CONTEXT:
            return tr("У «{name}» {size} тыс. контекста — описание инструментов проекта займёт около 2 тыс. из "
                      "них. Для проекта лучше «Баланс» в настройках модели — 32 тыс.", name=name,
                      size=round(context / 1024))  # fmt: skip
        return ""

    # ---------- the model's question in this chat, the chat's rights (2026-10-28) ----------

    @Property("QVariantMap", notify=chatQuestionChanged)
    def chatQuestion(self) -> dict:
        return self._chat_ask

    def _set_chat_question(self, question: dict[str, Any] | None) -> None:
        self._chat_ask = dict(question or {})
        self.chatQuestionChanged.emit()

    @Slot(str)
    def answerChat(self, text: str) -> None:
        """The answer to the open chat's question by one of its buttons."""
        self._answer_chat(text, typed=False)

    def _answer_chat(self, text: str, *, typed: bool) -> None:
        """The answer to the open chat's question: an option picked, or the person's own words from the input
        (`typed`). The card goes at once. When the hub does not take the answer (the «Чаты» audit of 2026-12-14,
        Ч27) nothing is lost: typed words come back to the input of their chat, and the card stands again - unless
        the hub says the question waits no more, and then the words can go as a message."""
        cid, asked, text = self.current, dict(self._chat_ask), text.strip()
        qid = asked.get("id")
        if not (cid and qid and text):
            return
        self._set_chat_question(None)

        def refused(error: Exception) -> None:
            self.show_error(tr("Ответ не принят: {error}", error=error))
            if typed:
                self.restore_draft(cid, text)
            if cid == self.current and not self._chat_ask.get("id"):  # no later question has come meanwhile
                self._set_chat_question(asked)
                self._load_chat_question(cid)  # the hub's word: it waits still, or it is over

        self._call(lambda: self.client.answer_question(cid, qid, text),
                   lambda _r: self.flash(tr("Ответ передан модели")), refused)  # fmt: skip

    def _load_chat_question(self, cid: str) -> None:
        def show(data: dict[str, Any]) -> None:
            if cid == self.current:
                pending = data.get("questions") or []
                self._set_chat_question(pending[-1] if pending else None)

        self._call(lambda: self.client.chat_questions(cid), show, lambda _e: None)

    @Property(str, notify=contextChanged)
    def chatModeName(self) -> str:
        return tr(dict((m, n) for m, n, _h in rows.CHAT_MODES).get(self._context_settings.get("mode") or "ask", ""))

    @Property(list, notify=contextChanged)
    def chatModeItems(self) -> list:
        return rows.chat_mode_items(self._context_settings.get("mode") or "ask")

    # ---------- Strata's refusal vector for this chat (2026-10-28) ----------

    @Property(bool, notify=chatRefusalChanged)
    def chatRefusalShown(self) -> bool:
        return rows.model_vector(self.models, self._model_id) is not None

    @Property(str, notify=chatRefusalChanged)
    def chatRefusalName(self) -> str:
        return rows.refusal_name(self.models, self._model_id, self._context_settings.get("refusal_vector") or "")

    @Property(list, notify=chatRefusalChanged)
    def chatRefusalItems(self) -> list:
        return rows.refusal_items(self.models, self._model_id, self._context_settings.get("refusal_vector") or "",
                                  tr("этого чата"))  # fmt: skip

    @Slot(str)
    def setChatRefusal(self, choice: str) -> None:
        """This chat's own choice («model» - as the model is set), from its next answer on; a chat not made yet takes
        it with its first message."""
        value = "" if choice == "model" else choice
        if value not in ("", "on", "off"):
            return
        if self.current:
            self._save_context(refusal_vector=value)
        else:
            self._context_settings = {**self._context_settings, "refusal_vector": value}
            self.contextChanged.emit()
        self.flash(tr("{choice} — в этом чате со следующего ответа",
                      choice=rows.refusal_name(self.models, self._model_id, value)))  # fmt: skip

    @Property(list, notify=contextChanged)
    def contextBlocks(self) -> list:
        return self._context_rows

    @Property(int, notify=contextChanged)
    def contextTokens(self) -> int:
        return rows.context_total(self._context_messages)

    @Property(str, notify=contextChanged)
    def contextTokensText(self) -> str:
        return presenter.tokens_words(rows.context_total(self._context_messages))

    @Property("QVariantMap", notify=fillChanged)
    def contextFill(self) -> dict:
        """The line under the input (stage 40): {text, tone, tip}, {} - none."""
        return presenter.context_fill(self._fill, self.models.get(self._model_id))

    def _set_fill(self, fill: dict[str, Any] | None) -> None:
        self._fill = fill
        self.fillChanged.emit()

    @Property("QVariantMap", notify=contextChanged)
    def contextSettings(self) -> dict:
        names = {p["id"]: p["name"] for p in self.projects.items}
        pinned = [
            {**p, "name": f"{names.get(p['project_id'], '?')}/{p['path']}"} for p in self._context_settings["pinned"]
        ]
        return {**self._context_settings, "pinned": pinned}

    @Property(list, notify=contextChanged)
    def contextMapRows(self) -> list:
        """The projects that may be on this chat's map, ticked when they are («Стабилизация», portion 5): the chat's
        own first, then the rest by name - a row stays where it is when it is ticked."""
        own = set(self._chat_projects)
        shown = self._context_settings.get("map_shown")
        shown = set(own if shown is None else shown)
        chosen = bool(self._context_settings.get("map_chosen"))

        def note(pid: str) -> str:
            if pid in own:
                return tr("проект чата")
            return tr("связан с проектом чата") if pid in shown and not chosen else ""

        rows = [{"id": p["id"], "name": p["name"], "on": p["id"] in shown, "note": note(p["id"])}
                for p in self.projects.items]  # fmt: skip
        return sorted(rows, key=lambda r: (r["id"] not in own, r["name"].casefold()))

    @Slot(str)
    def toggleMapProject(self, project_id: str) -> None:
        """A project on or off this chat's map, from its next message on; the ticks are the user's from then on."""
        shown = [r["id"] for r in self.contextMapRows if r["on"]]
        self._save_map([p for p in shown if p != project_id] if project_id in shown else [*shown, project_id])

    @Slot()
    def resetMapProjects(self) -> None:
        """The map as by default again: the chat's own projects and those linked to them."""
        self._save_map(None)

    def _save_map(self, shown: list[str] | None) -> None:
        """The map's projects: `shown` - ticked by the user, None - as by default. The window shows the ticks at once;
        the hub's answer brings the map as it is (by default - with the linked projects), unless a later tick went
        out after it."""
        cid = self.current
        if not cid or self.client is None:
            return
        mine = {"map_projects": shown, "map_chosen": shown is not None} | (
            {"map_shown": shown} if shown is not None else {})  # fmt: skip
        self._context_settings = {**self._context_settings, **mine}
        self.contextChanged.emit()
        self._context_sent += 1
        sent = self._context_sent
        self._context_latest["map_shown"] = sent
        fields = {"map_projects": shown} if shown is not None else {"map_default": True}

        def done(settings: dict[str, Any]) -> None:
            if cid == self.current and self._context_latest.get("map_shown") == sent:
                kept = ("map_projects", "map_shown", "map_chosen")
                self._context_settings = {**self._context_settings, **{k: settings[k] for k in kept if k in settings}}
                self.contextChanged.emit()

        self._call(lambda: self.client.set_context(cid, **fields), done)

    @Property(list, notify=chatProjectsChanged)
    def chatProjectChoices(self) -> list:
        attached = set(self._chat_projects)
        return [
            {"id": p["id"], "name": p["name"], "note": p.get("description") or p["path"], "icon": "folder",
             "selected": p["id"] in attached}
            for p in self.projects.items
        ]  # fmt: skip

    @Property(str, constant=True)
    def dataDir(self) -> str:
        return str(self.paths.root)

    @Property(str, constant=True)
    def version(self) -> str:
        from common import __version__

        return __version__

    # ================= connecting =================

    @Slot()
    def connectHub(self) -> None:
        self._set_hub("connecting")
        self.flash(tr("Подключение к хабу (если он не запущен, приложение запускает его)…"))
        self.bg.run(lambda: connect(self.paths), self.attach, self._connect_failed)

    def _connect_failed(self, error: Exception) -> None:
        self._set_hub("down")
        self.show_error(tr("Нет связи с хабом: {error}", error=error))

    def attach(self, client: HubClient, *, start_events: bool = True) -> None:
        if self.events is not None:
            self.events.stop()
            self.events = None
        self.client = client
        client.long_wait = self.bg.waiting  # a long request lets its place among the window's threads go (0.1.16 9б)
        if start_events:
            self.events = EventThread(client.events_url, client.token, parent=self)
            self.events.event.connect(self.on_event)
            self.events.connected.connect(self._on_connected)
            self.events.start()
        self._set_hub("up")
        self._set_flash("")
        self._tell_moved()
        self._tell_fell()
        self._tell_glass()
        self.reload_all()

    def _on_connected(self, connected: bool) -> None:
        self._set_hub("up" if connected else "lost")
        if connected and self._link is False:
            # back after a break: deltas are not replayed, so fetch what happened. An answer that was streaming
            # and is not running now (the hub restarted) ended without an event: the status will say so.
            self._stale_runs = set(self.live)
            self._over.clear()  # what went on during the break is the hub's to say
            self.reload_all()
            self.terminals.resync()  # the terminals' output of the break: read by offset (D46)
        if connected:  # the hub forgets the editor's unsaved files of a window gone away, a restarted one knows none
            self.editor.tell(again=True)
        self._link = connected

    def _set_hub(self, state: str) -> None:
        self._hub_state = state
        self.hubChanged.emit()

    def reload_all(self) -> None:
        # the hub writes for people in the window's language: one started at login, or by another window, may not
        # know it yet (10.5)
        self._call(lambda: self.client.set_language(i18n.language()), lambda _found: None, lambda _e: None)
        # first: on a computer without an engine the wizard opens by itself (10.2) - right away, not ~15 s later
        # behind the other calls (4 threads), over whatever the user has started doing by then (2026-10-28)
        self.setup_view.load()
        self.load_models()
        self.release_view.load()
        self.load_conversations()
        self.refresh_status()
        self.refresh_usage()
        self.load_limits()
        self.load_secrets()
        self.projects.load()
        self.terminals.load()
        self.approvals.load()
        self.programs.load()
        self.autonomy_view.load()
        self.schedules_view.load()
        self.gpu_view.load()
        self.install_view.connected()  # an install going on: in the capsule before the sheet is opened
        self.load_studio()
        self.loadRetention()
        self.load_claude_code()
        self.subscriptions.load()
        self.loadAutostart()
        if self.current:
            # read anew, not opened (Ч10): `openChat` is the way to a chat - from «Проекты» it leads to «Чаты»
            self._read_chat(self.current)
            self.goal_view.load()  # the same chat again is no change of it: its goal is read anew here

    def load_studio(self) -> None:
        """The Studio's models, latest jobs, pieces of sound and films, read while «Студия» is the screen shown (the
        Studio's audit, А1): its QML asks for them only when it becomes visible - a window opened on «Студия», a hub
        that came back, a model installed from the empty Studio are no such change. Another screen shown: nothing -
        the Studio reads them itself when it is opened (up to 30 pictures come with them)."""
        if self._mode == "studio" and self.client is not None:
            self.visual_view.load()
            self.audio_view.load()
            self.film_view.load()

    # ---------- what the hub keeps on disk (D30, 2026-10-28) ----------

    @Property("QVariantMap", notify=retentionChanged)
    def retention(self) -> dict:
        found = self._retention
        if not found:
            return {}
        return {"days": str(found["days"]), "maxGb": rows.decimal(f"{found['max_gb']:g}"),
                "usage": rows.kept_text(found.get("usage") or {})}  # fmt: skip

    @Slot()
    def loadRetention(self) -> None:
        """The terms and «Сейчас: …» as the hub has them now: at the connect, and at each opening of «Хаб» (the
        settings' audit, Н49: read once, at the connect)."""
        if self.client is not None:
            self._call(lambda: self.client.retention(), self._set_retention, lambda _e: None)

    def _set_retention(self, found: dict[str, Any]) -> None:
        self._retention = found
        self.retentionChanged.emit()

    @Slot(str, str)
    def setRetention(self, days: str, max_gb: str) -> None:
        """A field of «Хранение» left. Before the hub has said its terms the fields are off: nothing to save, nothing
        said; «inf» is no number; a refusal puts the term kept back in a field left with the refused one - kept, it
        was sent again with the other field's next change and refused again (the settings' audit, Н48)."""
        if not self._retention:
            return
        try:
            whole, size = int(days.strip()), float(max_gb.strip().replace(",", "."))
        except ValueError:
            whole, size = 0, math.nan
        if not math.isfinite(size):
            self.retentionChanged.emit()
            self.show_error(tr("Хранение: дни — целое число, размер — число гигабайт"))
            return
        if (whole, size) == (self._retention["days"], self._retention["max_gb"]):
            return

        def failed(error: Exception) -> None:
            self.retentionChanged.emit()
            self.show_error(tr("Не сохранено: {error}", error=error))

        self.call_or_fail(lambda: self.client.set_retention(whole, size),
                          lambda found: (self._set_retention(found), self.flash(tr("Сроки хранения сохранены"))),
                          failed)  # fmt: skip

    @Property(bool, notify=doingChanged)
    def pruning(self) -> bool:
        """«Очистить старое сейчас» asked, not answered: «Чищу…», the button off (the settings' audit, Н51)."""
        return "prune" in self._doing

    def _do(self, action: str, fn, done, failed) -> None:
        """`fn` asked of the hub as `action`, once at a time: its button off until the answer."""
        if action in self._doing:
            return
        self._doing.add(action)
        self.doingChanged.emit()

        def end() -> None:
            self._doing.discard(action)
            self.doingChanged.emit()

        self.call_or_fail(fn, lambda result: (end(), done(result)), lambda error: (end(), failed(error)))

    @Slot()
    def pruneKept(self) -> None:
        """Up to 10 minutes on a big store - the client waits that long (Н51), and a second click sends nothing."""

        def done(found: dict[str, Any]) -> None:
            self._set_retention(found)
            gone = sum((found.get("removed") or {}).values())
            self.flash(tr("Удалено старых файлов: {count}", count=gone) if gone else tr("Старого нет — всё в пределах"))

        self._do("prune", lambda: self.client.prune_kept(), done,
                 lambda e: self.show_error(tr("Не вышло: {error}", error=e)))  # fmt: skip

    @Slot()
    def loadAutostart(self) -> None:
        """How AFO starts as the hub has it now: at the connect, and at each opening of «Запуск» and «Трей» (the
        settings' audit, Н49: read once, at the connect)."""
        if self.client is not None:
            self._call(lambda: self.client.autostart(), self._set_autostart, lambda _e: None)

    def _set_autostart(self, found: dict[str, Any]) -> None:
        self._autostart = found
        self.autostartChanged.emit()

    @Property("QVariantMap", notify=autostartChanged)
    def autostart(self) -> dict:
        """login, llama_swap, llama_swap_found - how LocalChat starts (Q8); llama_swap_config_running - the config
        the running llama-swap has when another was chosen since, llama_swap_restart - AFO may restart it (Н10)."""
        return self._autostart

    @Property(bool, notify=doingChanged)
    def restartingLlamaSwap(self) -> bool:
        return "restart" in self._doing

    @Slot()
    def restartLlamaSwap(self) -> None:
        """«Перезапустить движок» of «Запуск», asked first: the models it holds unload, a local answer going on is
        cut (the settings' audit, Н10). The hub refuses one not AFO's to restart - in its words. The question and the
        flash say «движок» and «файл настроек»; the file's path is in «Запуск» already (DirectorIssues 193)."""

        def done(found: dict[str, Any]) -> None:
            self._set_autostart(found)
            self.flash(tr("Движок перезапущен с новым файлом настроек"))

        def decide(yes: bool | None) -> None:
            if yes:
                self._do("restart", lambda: self.client.restart_llama_swap(), done,
                         lambda e: self.show_error(tr("Движок не перезапущен: {error}", error=e)))  # fmt: skip

        self._ask(tr("Перезапустить движок?"),
                  tr("Движок локальных моделей остановится и запустится снова с выбранным файлом настроек: загруженные "
                     "модели выгрузятся, локальные ответы, которые идут сейчас, прервутся."), tr("Перезапустить"),
                  decide)  # fmt: skip

    @Slot(str, bool)
    def setAutostart(self, what: str, on: bool) -> None:
        """A switch of «Запуск» or «Трей»; refused, not answered, no hub - said, and the switch shows what the hub
        keeps (the settings' audit, Н9; since Д0.3а a switch does not flip itself at the click)."""
        if what not in ("login", "llama_swap"):
            return

        def done(found: dict[str, Any]) -> None:
            self._set_autostart(found)
            if what == "login":
                self.flash(
                    (tr("AFO будет запускаться при входе в macOS — сразу в строку меню") if on
                     else tr("Автозапуск при входе в macOS выключен")) if sys.platform == "darwin" else
                    tr("AFO будет запускаться при входе в Windows — сразу в трей") if on
                    else tr("Автозапуск при входе в Windows выключен")
                )  # fmt: skip

        def failed(error: Exception) -> None:
            self.autostartChanged.emit()  # what the hub keeps, said again
            self.show_error(tr("Не сохранено: {error}", error=error))

        self.call_or_fail(lambda: self.client.set_autostart(**{what: on}), done, failed)

    @Slot(str, str)
    def chooseLlamaSwap(self, what: str, url: str) -> None:
        """llama-swap's config or its start (a script or llama-swap.exe) as a file chosen in the window; '' - back to
        the default (10.3)."""
        if what not in ("llama_swap_config", "llama_swap_start") or self.client is None:
            return
        path = QUrl(url).toLocalFile() if url.startswith("file:") else url

        def done(found: dict[str, Any]) -> None:  # the path: in its row of «Запуск», not in the flash (193)
            self._set_autostart(found)
            config = what == "llama_swap_config"
            if path:
                self.flash(tr("Файл настроек движка выбран") if config else tr("Программа запуска движка выбрана"))
            else:
                self.flash(tr("Файл настроек движка — как по умолчанию") if config
                           else tr("Программа запуска движка — как по умолчанию"))  # fmt: skip

        self.call_or_fail(lambda: self.client.set_autostart(**{what: path}), done,
                          lambda e: self.show_error(tr("Не выбрано: {error}", error=e)))  # fmt: skip

    @Slot(str)
    def openFolder(self, path: str) -> None:
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    @Slot(str)
    def showFile(self, path: str) -> None:
        """«Показать в проводнике» (34.3): Explorer with the file picked out - a Mac's Finder (`open -R`, M1.6); a file
        not there (a download on pause has only its .part) - its folder; neither - words."""
        file = Path(path)
        if file.is_file() and sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(file)])
        elif file.is_file() and sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(file)])
        elif file.is_file() or file.parent.is_dir():
            self.openFolder(str(file.parent))
        else:
            self.show_error(tr("Файла нет на этом компьютере: {path}", path=path))

    def load_claude_code(self) -> None:
        self._call(lambda: self.client.claude_code(), self._set_claude_code, lambda _e: None)

    def _set_claude_code(self, status: dict[str, Any]) -> None:
        self._claude_code = status
        self.claudeCodeChanged.emit()

    def _call(self, fn, on_done=None, on_error=None) -> bool:
        """`fn` on a pool thread, its result to `on_done` on this one. False (and nothing runs) while no hub is
        connected: a caller that marked something as going on undoes it then (see `call_or_fail`)."""
        if self.client is None:
            self.show_error(tr(NOT_CONNECTED))
            return False
        self.bg.run(fn, on_done, on_error)
        return True

    def call_or_fail(self, fn, on_done, on_error) -> None:
        """`_call`, and without a hub `on_error` at once: a "searching…" or "saving…" it would clear never stays."""
        if not self._call(fn, on_done, on_error):
            on_error(HubError(tr(NOT_CONNECTED)))

    def save_copy(self, write: Callable[[], Any], path: str) -> None:
        """«Сохранить как…» of the Studio's - a film, a picture, a video, a sound - off the window's thread (the
        Studio's audit, Б12: a film of hundreds of megabytes copied to a slow disk on it held the window): `write`
        makes the file at `path` on a pool thread; «Сохранено: …» when it is there, or why it is not. No hub is asked:
        it goes with no hub too."""

        def work() -> str:
            try:
                write()
            except OSError as exc:  # no such folder, no room, no right: said, not a bug of the window's
                return str(exc.strerror or exc)
            return ""

        def done(error: str) -> None:
            if error:
                self.show_error(tr("Не сохранить: {error}", error=error))
            else:
                self.flash(tr("Сохранено: {path}", path=path))

        self.bg.run(work, done, lambda e: self.show_error(tr("Не сохранить: {error}", error=e)))

    def shutdown(self) -> None:
        self._reader.stop_all()  # a file read for the composer: no word of it any more
        self.links.stop_all()  # nor of one the hub fetches by its link: nobody's now, the hub stops it (63.5)
        if self._drafts_timer.isActive():
            self._save_drafts()
        self.editor.write_drafts()  # an edit of the last moments: on the disk, for the next start (14.4)
        self.editor.close_disk()  # written, and its worker ended (ВО90)
        if self.events is not None:
            self.events.stop()
        self.terminals.shutdown()
        self.bg.wait(3000)
        if self.client is not None:
            self.client.close()

    # ================= models =================

    def load_models(self) -> None:
        self._call(lambda: self.client.models(), self._set_models)
        self._call(lambda: self.client.model_settings(""), self._set_roles, lambda _e: None)

    def _set_roles(self, general: dict[str, Any]) -> None:
        """Which model does what (D39): a new chat, project cards, a new agent; the hub keeps the spare one."""
        self.roles = dict((general.get("settings") or {}).get("roles") or {})
        self._roles_read = True
        self._settle_model()
        self.modelChanged.emit()  # what names a role's model (the goal's judge, the film's director) - read anew

    def role_model(self, role: str) -> str:
        """The model of a role when it is offered now, else ''."""
        model_id = self.roles.get(role, "")
        return model_id if model_id in self.models else ""

    @Property(str, notify=modelChanged)
    def priority(self) -> str:
        return self._priority

    @Slot(str)
    def setPriority(self, priority: str) -> None:
        """What the advice weighs most (D11): balanced, quality, speed or price."""
        if priority in ("balanced", "quality", "speed", "price") and priority != self._priority:
            self._priority = priority
            self.settings.setValue("chat/priority", priority)
            self.modelChanged.emit()
            self.load_advice()

    def load_advice(self) -> None:
        if self.client is None:
            return
        cid, ids, priority = self.current, list(self._chat_projects), self._priority

        def show(advice: dict[str, Any]) -> None:
            if cid == self.current:
                self._advice = advice
                self.modelChanged.emit()

        self._call(lambda: self.client.advice(conversation_id=cid, project_ids=None if cid else ids,
                                              priority=priority), show, lambda _e: None)  # fmt: skip

    def _set_models(self, models: list[dict[str, Any]]) -> None:
        self.model_list = models
        self.models = {m["id"]: m for m in models}
        self._model_names |= {m["id"]: m.get("name") or m["id"] for m in models}
        self._settle_model()
        self.modelChanged.emit()
        self.effortChanged.emit()  # the depths the model takes may be new (0.1.13)
        self.chatsChanged.emit()

    def _settle_model(self) -> None:
        """The list of models or the roles came. A new chat whose model the person has not touched has the one new chats
        begin with - at the window's start too (the «Чаты» audit of 2026-12-14, Ч40: that was applied by «Новый чат»
        alone, and the window's first chat went to the model of whichever old chat was opened last); any other chat
        keeps its own, and gets it back when it is offered again."""
        new = self.current is None and self._chosen == self._new_chosen
        self._take_model(self._new_chats_model() if new else self._lost_model or self._model_id)

    def _new_chats_model(self) -> str:
        return self.roles.get("chat") or str(self.settings.value("chat/model") or "")

    def _take_model(self, wanted: str) -> None:
        """The chat's model, not the person's choice of it: nothing of it is kept for new chats (Ч40). One not offered
        now gives way to another and the person is told (Ч41: the first by name stood in its place silently - a local
        one gone, that could be a paid one): what new chats begin with, else a local one, never a cloud one nobody
        chose - then they are asked to choose."""
        lost = ""
        if wanted not in self.models:
            lost, ordered = wanted, presenter.sorted_models(self.model_list)
            chosen = [m for m in (self._new_chats_model(), str(self.settings.value("chat/model") or ""))
                      if m in self.models]  # fmt: skip
            free = [m["id"] for m in ordered if not lost or m.get("locality") == "local"]
            wanted = next(iter([*chosen, *free]), "")
        self._lost_model = lost
        if wanted != self._model_id:
            self._model_id = wanted
            own = (self.models.get(wanted) or {}).get("effort")  # the model's own reasoning depth (D39)
            self._effort = own or str(self.settings.value("chat/effort", "medium"))
            self.modelChanged.emit()
            self.effortChanged.emit()
        if lost and lost != self._told_lost and self._roles_read and self.model_list:
            self._told_lost = lost
            name = self._model_names.get(lost, lost)
            self.flash(tr("Модели «{lost}» сейчас нет в списке — вместо неё «{model}»", lost=name,
                          model=self._model_names[wanted]) if wanted
                       else tr("Модели «{lost}» сейчас нет в списке — выберите другую рядом с полем ввода", lost=name),
                       error=not wanted, ms=10000)  # fmt: skip
        elif not lost:
            self._told_lost = ""

    @Slot(str)
    def chooseModel(self, model_id: str) -> None:
        """The person's choice: the open chat's model, and the one new chats begin with."""
        self._chosen += 1
        if model_id not in self.models:
            return
        self.settings.setValue("chat/model", model_id)
        self._lost_model = self._told_lost = ""
        if model_id != self._model_id:
            self._model_id = model_id
            self.modelChanged.emit()
            self.effortChanged.emit()  # its own depths (0.1.13)
            if self.models[model_id].get("effort"):  # the model's own reasoning depth (D39)
                self.chooseEffort(self.models[model_id]["effort"])

    @Slot(str)
    def chooseEffort(self, value: str) -> None:
        if value in dict(presenter.EFFORTS):
            self._effort = value
            self.settings.setValue("chat/effort", value)
            self.effortChanged.emit()

    @Slot()
    def syncModels(self) -> None:
        def done(result: dict) -> None:
            self.load_models()
            if result.get("errors"):
                self.flash(tr("Список моделей обновлён, ошибки: {errors}", errors=result["errors"]), error=True)
            else:
                self.flash(tr("Список моделей обновлён"))

        self._call(lambda: self.client.sync_models(), done)

    @Slot()
    def unloadLocal(self) -> None:
        self._call(lambda: self.client.unload_local(), lambda _r: self.flash(tr("Локальная модель выгружена")))

    @Slot()
    def continueCard(self) -> None:
        """«Продолжить» (48.9д): the card given by «Выгрузить» is everyone's again - what waited goes on."""

        def done(result: dict[str, Any]) -> None:
            card = result.get("card") or {}
            self._status = {**self._status, "given": bool(card.get("given")),
                            "studioHeld": bool(card.get("studio_held"))}  # fmt: skip
            self.statusChanged.emit()

        self._call(lambda: self.client.gpu_continue(), done)

    @Slot()
    def askUnloadLocal(self) -> None:
        """The sidebar's button: the loaded local model gives its VRAM and RAM back - asked first."""
        names = ", ".join(self._status.get("loaded") or [])

        def decide(yes: bool) -> None:
            if yes:
                self.unloadLocal()

        if self._status["unified"]:  # a Mac's chip (M2.3): one memory, its graphics - «Графика отдана»
            freed = tr("Освободится память, которую она занимает. Графика чипа останется вашей: фоновые задачи, агенты "
                       "и автодополнение её не займут, пока вы сами не напишете, не нажмёте что-то или «Продолжить». "
                       "Ваш следующий запрос загрузит модель заново — от 20 секунд до минуты.")  # fmt: skip
        else:
            freed = tr("Освободятся видеопамять и оперативная память, которые она занимает. Видеокарта останется "
                       "вашей: фоновые задачи, агенты и автодополнение её не займут, пока вы сами не напишете, не "
                       "нажмёте что-то или «Продолжить». Ваш следующий запрос загрузит модель заново — от 20 секунд "
                       "до минуты.")  # fmt: skip
        self._ask(tr("Выгрузить {name}?", name=names or tr("локальную модель")), freed, tr("Выгрузить"), decide)

    # ================= the machine, money =================

    def refresh_status(self) -> None:
        self._call(lambda: self.client.status(), self._show_status)

    def _battery_hint(self) -> None:
        """(63.4е; TechDoc, «Потом») A laptop that runs on its battery with a local model in memory: said once in the
        capsule, for a few seconds - no window over the work; plugged in and out again - said again. The capsule's
        list keeps its quiet line meanwhile (`Activity._computer`)."""
        if not self._status.get("onBattery"):
            self._battery_said = False
        elif self._status.get("loaded") and not self._battery_said:
            self._battery_said = True
            self.flash(tr("Ноутбук работает от батареи: локальная модель будет медленнее — подключите зарядку"),
                       ms=BATTERY_HINT_MS)  # fmt: skip

    def _show_status(self, status: dict[str, Any]) -> None:
        loaded_before = self._status["loaded"]
        self._status = rows.status_parts(status)
        self._battery_hint()
        if "local" in status:  # llama-swap, as the hub looks at it every 2 s
            self.llama_reachable = (status.get("local") or {}).get("reachable")
            self.model_setup.llama_seen(self.llama_reachable)
        self.statusChanged.emit()
        if self._status["loaded"] != loaded_before:
            self.modelChanged.emit()  # the picker marks what is in VRAM
        if "busy" in status:
            for cid in self._stale_runs - set(status["busy"]):
                self._end_dead_run(cid)
            self._stale_runs = set()
            self.busy = set(status["busy"]) - self._over | set(self.live)
            self.busyChanged.emit()

    def refresh_usage(self) -> None:
        def show(totals: dict[str, Any]) -> None:
            self.totals = totals
            self.sessionChanged.emit()

        self._call(lambda: self.client.usage(), show)
        self._call(lambda: self.client.budgets(), self._set_budgets)

    def _set_budgets(self, budgets: list[dict[str, Any]]) -> None:
        self.budgets = budgets
        self.sessionChanged.emit()
        self.budgetsChanged.emit()

    @Slot(str, str, str, str, str)
    def saveBudget(self, scope_key: str, period: str, soft: str, hard: str, action: str) -> None:
        """From the budgets panel: amounts come as text, empty means "no such limit"."""
        try:
            soft_usd = float(soft.replace(",", ".")) if soft.strip() else None
            hard_usd = float(hard.replace(",", ".")) if hard.strip() else None
        except ValueError:
            self.budgetError.emit(tr("Суммы — числа в долларах, например 5 или 2.50"))
            return
        scope, _, provider = scope_key.partition(":")
        body = {
            "scope": scope,
            "provider": provider,
            "period": period,
            "soft_usd": soft_usd,
            "hard_usd": hard_usd,
            "hard_action": action,
        }

        def done(_saved) -> None:
            self.flash(tr("Бюджет сохранён"))
            self._call(lambda: self.client.budgets(), self._set_budgets)

        self._call(lambda: self.client.set_budget(**body), done, lambda e: self.budgetError.emit(str(e)))

    @Slot(int)
    def deleteBudget(self, budget_id: int) -> None:
        self._call(
            lambda: self.client.delete_budget(budget_id),
            lambda _r: self._call(lambda: self.client.budgets(), self._set_budgets),
        )

    # ================= the Anthropic key (D13) =================

    def load_secrets(self) -> None:
        """Whether Claude's key is set (the picker's note); the keys themselves are the Connections sheet's."""
        self.connections.load()

    def show_connections(self, rows: list[dict]) -> None:
        key_set = any(r["name"] == ANTHROPIC_KEY and r["set"] for r in rows)
        if key_set != self._key_set:
            self._key_set = key_set
            self.keyChanged.emit()

    # ================= chats =================

    def load_conversations(self) -> None:
        self._call(lambda: self.client.conversations(), self._set_conversations)

    def _set_conversations(self, data: dict[str, Any]) -> None:
        # (Ч58) the hub lets a chat go a moment after it says the answer has ended, and the list is read at that word:
        # the chat stood in it as one at work, and stayed «отвечает» until «Стоп»
        self.busy |= set(data.get("busy", [])) - self._over
        self.conversations = data["conversations"]
        self.chatsChanged.emit()
        self.busyChanged.emit()

    @Slot()
    def newChat(self) -> None:
        self._new_chat("")

    def _here(self) -> str:
        """The open chat's key, of its draft and its files: its id, or that of the new one - the ordinary one's, or the
        project's whose session it is to be (Ч46: they shared one, and what was typed in one stood in the other)."""
        return self.current or self._new_key()

    def _new_key(self) -> str:
        return f"{NEW_CHAT}:{self._new_home}" if self._new_home else NEW_CHAT

    def _new_chat(self, home: str) -> None:
        """A chat not made yet: an ordinary one (`home` ""), or a project's session. A new chat that stayed «a session»
        with no project stood in «Проекты» as an empty «Новый сеанс» that was nobody's (Ч25)."""
        if self.current is not None or self._new_home != home:
            self._hold_files()  # (Ч24) the chat's files stay with it; a new chat's own come back below
        self._new_home, self._project_chat = home, bool(home)
        self.current = self._shown = None
        self._new_chosen = self._chosen
        self._settle_model()  # the model the user chose for new chats (D39), else the one they chose last (Ч40)
        self._title, self._meta = tr("Новый чат"), ""
        self._count, self._spent, self._last_author = 0, 0.0, ""
        self._answer_counted = False
        self.messages.reset([])
        self._think_timer.stop()
        self._set_chat_projects([home] if home else [], push=False)
        self._set_context([], None)
        self._set_fill(None)
        self._set_chat_question(None)
        self._give_files_back()
        self.currentChanged.emit()
        self.headerChanged.emit()
        self.busyChanged.emit()
        self.projectChatChanged.emit()

    @Slot(str)
    def newChatAbout(self, project_id: str) -> None:
        """A new session of this project (from its overview): it stays in «Проекты» (2026-10-28, the user's word)."""
        if project_id != self.projects.currentId:
            self.projects.openProject(project_id)
        self.setMode("projects")
        self.newProjectChat()

    @Slot(str)
    def toggleChatProject(self, project_id: str) -> None:
        ids = list(self._chat_projects)
        if project_id in ids:
            ids.remove(project_id)
        else:
            ids.append(project_id)
        self._set_chat_projects(ids)

    def _set_chat_projects(self, ids: list[str], *, push: bool = True) -> None:
        """The open chat's projects; `push` tells the hub (a chat not made yet takes them with its first message)."""
        self._chat_projects = list(ids)
        self.chatProjectsChanged.emit()
        self.contextChanged.emit()  # the map's projects by default follow the chat's
        self.load_advice()
        if push and self.current and self.client is not None:
            cid, wanted = self.current, list(ids)
            self._call(lambda: self.client.set_chat_projects(cid, wanted), lambda _attached: self.loadContext())

    def _set_context(self, messages: list[dict[str, Any]], settings: dict[str, Any] | None) -> None:
        self._context_messages = [m for m in messages if m["role"] == "system"]
        self._context_settings = settings or {"map": True, "live": True, "pinned": [], "mode": "ask"}
        self._context_rows = rows.context_rows(self._context_messages)
        self.contextChanged.emit()

    @Slot()
    def loadContext(self) -> None:
        """The open chat's context, read again (the inspector opens)."""
        cid = self.current
        if cid:
            self._call(
                lambda: self.client.conversation(cid),
                lambda data: self._set_context(data["messages"], data.get("context")) if cid == self.current else None,
            )

    @Slot(int)
    def toggleContextBlock(self, index: int) -> None:
        if 0 <= index < len(self._context_rows):
            row = self._context_rows[index]
            self._context_rows = [*self._context_rows[:index], {**row, "open": not row["open"]},
                                  *self._context_rows[index + 1:]]  # fmt: skip
            self.contextChanged.emit()

    @Slot(str, bool)
    def setContextLayer(self, layer: str, on: bool) -> None:
        """The map or the live state on or off for this chat, from its next message on."""
        if layer in ("map", "live") and self.current:
            self._save_context(**{layer: on})

    @Slot(str)
    def setChatMode(self, mode: str) -> None:
        """The chat's rights (D17): read_only, ask, sandbox, trusted - for the model's next writes; a chat not made
        yet takes them with its first message. Turning «Доверенный» on says once, in words, what the model may do
        then (the user's word 2026-11-17), and waits for «Включить»."""
        if mode not in ("read_only", "ask", "sandbox", "trusted"):
            return
        if mode == "trusted" and self._context_settings.get("mode") != "trusted":
            self._ask(tr("Включить «Доверенный»?"),
                      tr("Модель сможет менять файлы и запускать команды в проекте без вопросов. Команды могут "
                         "затронуть и остальной компьютер."),
                      tr("Включить"), lambda yes: self._set_chat_mode(mode) if yes else None)  # fmt: skip
            return
        self._set_chat_mode(mode)

    def _set_chat_mode(self, mode: str) -> None:
        self._set_own(mode=mode)

    @Slot(str)
    def setChatInstructions(self, text: str) -> None:
        """The chat's own system prompt (D39): after the general and the model's, from its next message on; a chat not
        made yet takes it with its first message (Ч42)."""
        if text.strip() != (self._context_settings.get("instructions") or ""):
            self._set_own(instructions=text.strip())

    @Slot(str)
    def setChatPreset(self, preset: str) -> None:
        """«Точно / Баланс / Творчески» for this chat over the model's parameters; '' - as the model has them."""
        if preset in ("", "precise", "balanced", "creative"):
            self._set_own(preset=preset)

    def _set_own(self, **settings: Any) -> None:
        """A setting of the open chat; of one not made yet - kept here till its first message (`_own_settings`)."""
        if self.current:
            self._save_context(**settings)
        else:
            self._context_settings = {**self._context_settings, **settings}
            self.contextChanged.emit()

    def _own_settings(self) -> dict[str, Any]:
        """What a chat not made yet was told to be: its refusal vector, its rights, its instructions, the way it
        answers - for the hub, once the chat is made."""
        own = {k: self._context_settings.get(k) or "" for k in ("refusal_vector", "mode", "instructions", "preset")}
        return {k: v for k, v in own.items() if v and (k, v) != ("mode", "ask")}

    @Slot(str, str)
    def pinFile(self, project_id: str, path: str) -> None:
        if not self.current:
            self.show_error(tr("Закрепить файл можно в открытом чате: откройте чат, к которому он нужен"))
            return
        if project_id not in self._chat_projects:
            self._set_chat_projects([*self._chat_projects, project_id])
        pinned = [*self._context_settings["pinned"], {"project_id": project_id, "path": path}]
        self._save_context(pinned=pinned)
        self.flash(tr("Файл {path} будет в контексте чата со следующего сообщения", path=path))

    @Slot(int)
    def unpinFile(self, index: int) -> None:
        pinned = list(self._context_settings["pinned"])
        if 0 <= index < len(pinned):
            pinned.pop(index)
            self._save_context(pinned=pinned)

    def _save_context(self, **changes: Any) -> None:
        cid = self.current
        self._context_settings = {**self._context_settings, **changes}
        self.contextChanged.emit()
        self._context_sent += 1
        sent = self._context_sent
        self._context_latest.update(dict.fromkeys(changes, sent))

        def done(settings: dict[str, Any]) -> None:
            # answers come back in any order: each takes from the hub only what it changed, and only where no later
            # change of the same setting went out after it - an older answer never undoes a newer choice
            mine = {k: settings[k] for k in changes if k in settings and self._context_latest.get(k) == sent}
            if cid == self.current and mine:
                self._context_settings = {**self._context_settings, **mine}
                self.contextChanged.emit()

        self._call(lambda: self.client.set_context(cid, **changes), done)

    @Slot(int, int)
    def toggleTool(self, row_index: int, tool_index: int) -> None:
        """Opens or closes a tool call's result in the transcript."""
        if 0 <= row_index < len(self.messages.rows):
            tools = list(self.messages.rows[row_index].get("tools") or [])
            if 0 <= tool_index < len(tools):
                tools[tool_index] = {**tools[tool_index], "open": not tools[tool_index]["open"]}
                self.messages.update(row_index, tools=tools)

    @Slot(str)
    def openChat(self, conversation_id: str) -> None:
        home = self._home_of(conversation_id)
        if home:  # a project's session opens in «Проекты», in its project
            if home != self.projects.currentId:
                self.projects.openProject(home)
            self._project_chat = True
            self.setMode("projects")
        elif self._mode != "chats":  # an ordinary chat opened from «Проекты» (a card, the palette) - or from «Агент»,
            self._project_chat = False  # from «Студия» (Ч47: it opened behind them, unseen): «Чаты»
            self.setMode("chats")
        self._show_chat(conversation_id)

    def _show_chat(self, conversation_id: str) -> None:
        """The chat in the chats' view; the window stays in the mode it is in."""
        if conversation_id != self.current:
            self._hold_files()  # (Ч24) the files chosen in the chat that is left are that chat's
            self.current, self._shown = conversation_id, None
            self.messages.reset([])
            self._set_chat_question(None)  # the other chat's: it hung over this one until this one was read (Ч65)
            self._set_fill(None)  # the other chat's figure until this one's comes
            title = next((c["title"] for c in self.conversations if c["id"] == conversation_id), "")
            self._title, self._meta = title or tr("Новый чат"), ""
            self.currentChanged.emit()
            self.headerChanged.emit()
            self.busyChanged.emit()
        self._give_files_back()
        self._read_chat(conversation_id)

    def _read_chat(self, conversation_id: str) -> None:
        """The chat's history from the hub into the rows. It is read and laid out on a pool thread, and the chat's
        events reach the window meanwhile: `seen` tells `_show_conversation` whether any did, `chosen` - whether a
        model was chosen meanwhile."""
        models, seen, chosen = self.models, self._chat_seen, self._chosen

        def fetch() -> tuple[dict[str, Any], str, list[dict[str, Any]]]:
            # the rows are made here, off the window's thread: a long chat's Markdown and code take a while (D46)
            theme = palette.current().name
            data = self.client.conversation(conversation_id)
            return data, theme, rows.rows_for(data["messages"], models)

        self._call(fetch, lambda found: self._show_conversation(conversation_id, *found, seen=seen, chosen=chosen))

    def _show_conversation(
        self, conversation_id: str, data: dict[str, Any], theme: str = "", made: list[dict[str, Any]] | None = None,
        *, seen: int | None = None, chosen: int | None = None,
    ) -> None:  # fmt: skip
        """`made`: the rows, made with the history in `theme`; none, or another theme now - they are made here.
        `seen`: the chat's turns the window knew of when the read began (`_read_chat`); `chosen`: the models chosen
        by then."""
        if conversation_id != self.current:
            return  # the user moved on while this was loading
        # (Ч3) the chat's events came while this was read: it may be older than they are - the answer that has ended
        # since is not in it, and it says the chat still answers. It is read again; rows that show the chat already
        # (they have those events in them) stay as they are till then, and a chat only now opened shows what came,
        # with the window's own word on whether it answers
        late = seen is not None and seen != self._chat_seen
        first = self._shown != conversation_id  # the chat was switched to; else it is read anew, in its place
        if late:
            self._read_chat(conversation_id)
            if not first:
                return
        answering = conversation_id in self.busy if late else (
            bool(data.get("busy")) and conversation_id not in self._over)  # fmt: skip
        if answering:
            self._load_chat_question(conversation_id)  # it may be waiting on a question to the user
        else:
            self._set_chat_question(None)
        if made is None or theme != palette.current().name:  # a theme switched meanwhile: made in its colours
            made = rows.rows_for(data["messages"], self.models)
        # a run the hub lost (read before the hub's status came: this says the same); an older history says nothing
        # of it, the next read does
        dead = not late and not answering and conversation_id in self._stale_runs
        # (Ч18) «Продолжить» writes the chat's broken-off answer on: its words are in the row of the answer being
        # written, and the stored answer under the same history would say them a second time
        went = self._going_on.get(conversation_id)
        writing = went is not None and not dead and (
            answering or conversation_id in self.live or conversation_id in self._sending)  # fmt: skip
        if writing and made and made[-1]["key"] == went["key"]:
            made = made[:-1]
        failed = data.get("error")
        if failed and not (late or answering or writing or conversation_id in self.live):
            # (Ч2) the error the chat's last answer ended with, as the hub keeps it: the card the event drew when the
            # chat was open is here whenever it is opened or read anew - and is that same card, not a second one
            card = rows.error_row("failed", rows.error_text(failed))
            last = self.messages.rows[-1] if not first and self.messages.rows else None
            if last is not None and last["role"] == "error" and last["text"] == card["text"]:
                card["key"] = last["key"]
            made = [*made, card]
        if first:
            self.messages.reset(made)
        else:
            # (Ч10) the open chat read anew - the link came back, a click on it in the list, «Стоп» with nothing at
            # the hub: the rows change only where the history does, and a reader who scrolled up keeps the place (a
            # reset took the view to the chat's start); the answer being written keeps its row
            live = self.messages.find("live")
            going = live >= 0 and not dead and (answering or conversation_id in self.live or writing)
            shown = {row.get("key"): row for row in self.messages.rows}  # (step О3 г) what the reader opened stays
            made = [kept_open(row, shown.get(row.get("key"))) for row in made]
            self.messages.sync([*made, *([self.messages.rows[live]] if going else [])])
        self._mark_waiting()
        if not late:
            self._shown = conversation_id
            if dead:
                self._end_dead_run(conversation_id)
            elif conversation_id in self._interrupted and not answering:
                self._mark_interrupted()  # the history has no trace of the cut answer: say what happened
            self._interrupted.discard(conversation_id)
        self._set_chat_projects(data.get("projects") or [], push=False)
        self._set_context(data["messages"], data.get("context"))
        self._set_fill(data.get("fill"))
        last_model = next((m["model_id"] for m in reversed(data["messages"]) if m["role"] == "assistant"), None)
        self._count, self._answer_counted = 0, False
        for m in data["messages"]:
            self._count_message(m)
        self._spent = sum((m.get("usage") or {}).get("cost_usd", 0) for m in data["messages"])
        self._last_author = rows.model_name(self.models, last_model) if last_model else ""
        self._title = data.get("title") or tr("Новый чат")
        self._update_meta()
        if answering:
            self.busy.add(conversation_id)
        elif conversation_id not in self.live:
            # the hub says the chat is free, and no event of a run of its is on the way: free here too - «busy» got
            # only ever added to (the list of chats, read as an answer ended, put it back for good)
            self.busy.discard(conversation_id)
            if not writing:
                self._going_on.pop(conversation_id, None)
        if answering and not late and (said := data.get("writing")):  # Ч63: a window opened in the middle of an
            # answer, or back after a break of the link, showed only what came after
            run = self.live.setdefault(conversation_id, LiveRun(said.get("model_id") or ""))
            run.model_id = run.model_id or said.get("model_id") or ""
            run.catch_up(said)
        if conversation_id in self.live or answering or writing:
            self._ensure_live_row()
            self._render_live()
        if last_model and first and not late and chosen in (None, self._chosen):
            # the chat goes on with its model - once, as it is opened: read anew, it keeps the model chosen in it since
            # (Ч10: a reconnect put the last answer's model back, and the next message went to it); one chosen while
            # it was read is the one wanted (step О3 е)
            self._take_model(last_model)
        self.busyChanged.emit()

    def _count_message(self, message: dict[str, Any]) -> None:
        """(Ч61) «N сообщений» counts what the person and the model said to each other: a message of the person's, and
        an answer - one, however many steps with tools it took. The hub's own notes to the model are neither, yet
        what the model says to one is another answer."""
        if message["role"] == "user":
            self._count += not rows.from_hub(message)
            self._answer_counted = False
        elif message["role"] == "assistant" and not rows.goes_on(message):
            self._count += not self._answer_counted
            self._answer_counted = True

    def _update_meta(self) -> None:
        """'4 сообщения · Claude Opus 5.5 · $0.0071' under the title."""
        parts = [f"{self._count} {presenter.plural(self._count, 'сообщение', 'сообщения', 'сообщений')}"]
        if self._last_author:
            parts.append(self._last_author)
        if self._spent:
            parts.append(presenter.money(self._spent))
        self._meta = " · ".join(parts) if self._count else ""
        self.headerChanged.emit()

    @Slot(str, str)
    def renameChat(self, conversation_id: str, title: str) -> None:
        cid = conversation_id or self.current
        if cid and title.strip():  # an empty title is no title: the chat would be «Новый чат» in the list (Ч20)
            self._call(lambda: self.client.rename(cid, title.strip()))

    @Slot(str)
    def askDeleteChat(self, conversation_id: str) -> None:
        cid = conversation_id or self.current
        if not cid:
            return
        title = next((c["title"] for c in self.conversations if c["id"] == cid), "") or tr("Новый чат")

        def decide(yes: bool) -> None:
            if not yes:
                return

            def done(_r) -> None:
                if self.current == cid:
                    self.newChat()
                self._set_draft(cid, "")
                self._drop_files_of(cid)
                self.load_conversations()

            self._call(lambda: self.client.delete_conversation(cid), done)

        self._ask(tr("Удалить чат «{title}»?", title=title), tr("Расходы по нему останутся в учёте."), tr("Удалить"),
                  decide)  # fmt: skip

    @Slot(str, result=str)
    def chatTitle(self, conversation_id: str) -> str:
        cid = conversation_id or self.current or ""
        return next((c["title"] for c in self.conversations if c["id"] == cid), "")

    # ---------- drafts: each chat its own, through switches and crashes (D46) ----------

    @Slot(str)
    def keepDraft(self, text: str) -> None:
        """The composer's text, on every change: the open chat's draft, in app.ini a moment after the last key."""
        self._set_draft(self._here(), text)

    def add_to_new_session(self, project_id: str, text: str) -> None:
        """Text for the input of the project's next new session (the editor's «Спросить в чате», 14.7) - after what is
        typed there and not sent yet (Ч46: that was lost)."""
        key = f"{NEW_CHAT}:{project_id}"
        typed = self._drafts.get(key, "").rstrip()
        self._set_draft(key, f"{typed}\n\n{text}" if typed else text)

    @Slot(str, result=str)
    def draftFor(self, conversation_id: str) -> str:
        return self._drafts.get(conversation_id or self._new_key(), "")

    def restore_draft(self, key: str, text: str) -> None:
        """(Ч11) A message that did not go out comes back to the chat it was written in (`key`: see `_here`),
        before what was typed there since: into the input when that chat is the open one, else into its draft, for
        when it is opened."""
        if not text:
            return
        typed = self._drafts.get(key, "")
        whole = f"{text}\n{typed}" if typed else text
        self._set_draft(key, whole)
        if key == self._here():
            self.draftRestored.emit(whole)

    def _set_draft(self, key: str, text: str) -> None:
        if self._drafts.get(key, "") == text:
            return
        if text:
            self._drafts[key] = text
        else:
            self._drafts.pop(key, None)
        self._drafts_timer.start()

    def _save_drafts(self) -> None:
        self._drafts_timer.stop()
        self.settings.setValue(DRAFTS_KEY, json.dumps(self._drafts, ensure_ascii=False))
        self.settings.sync()

    # ================= the command palette =================

    @Slot(str, result=list)
    def paletteItems(self, query: str) -> list:
        return commands.palette_items(
            query,
            chats=self.chats,
            models=self.model_list,
            budgets=self.budgets,
            has_current=self.current is not None,
            projects=self.projects.items,
        )

    @Slot(str)
    def openUi(self, what: str) -> None:
        """A panel opened from another one (Settings -> Connections)."""
        self.uiRequested.emit(what)

    @Slot(str)
    def runCommand(self, command_id: str) -> None:
        kind, _, value = command_id.partition(":")
        if kind == "chat":
            self.openChat(value)
        elif kind == "model":
            self.chooseModel(value)
        elif kind == "budget":
            self.uiRequested.emit("budgets")
        elif kind == "project":
            self.setMode("projects")
            self.projects.openProject(value)
        elif kind == "action":
            if value == "new":
                self.setMode("chats")
                self.newChat()
            elif value.startswith("mode:"):
                self.setMode(value.removeprefix("mode:"))
            elif value in (
                "feed",
                "approvals",
                "agents",
                "programs",
                "model-settings",
                "memory",
                "agent-access",
                "install-models",
                "draw",
                "setup",
                "check-system",
            ):
                if value == "draw":  # (step О6) a picture by hand, as a chat's «Нарисовать» - not the Studio as left
                    self.visual_view.open("")
                self.uiRequested.emit(value)
            elif value == "search-project":
                self.setMode("projects")
                self.uiRequested.emit("search-project")
            elif value == "new-terminal":
                self.setMode("projects")
                self.terminals.newTerminal()
            elif value == "terminals":
                self.setMode("projects")
                self.terminals.setPanelOpen(not self.terminals.panelOpen)
            elif value == "add-project":
                self.setMode("projects")
                self.uiRequested.emit("add-project")
            elif value in ("models", "budgets", "settings", "rename"):
                self.uiRequested.emit(value)
            elif value in ("key", "connections", "mcp"):  # the MCP servers are a section of Connections
                self.uiRequested.emit("connections")
            elif value == "sync":
                self.syncModels()
            elif value == "unload":
                self.unloadLocal()
            elif value.startswith("theme:"):
                self.setTheme(value.removeprefix("theme:"))
            elif value == "delete":
                self.askDeleteChat("")
            elif value == "stop-hub":
                self.stopHub()
            elif value == "proving":
                self.proving_view.open()

    @Slot()
    def stopHub(self) -> None:
        """«Остановить хаб и выйти»: everything stops, as «Выход» in the tray (43.2) - the hub, the models it loaded
        and llama-swap AFO starts (one another AFO copy goes through stays); the hub alone left them in the video
        memory (the settings' audit, Н52). Unsaved edits in the editor's tabs are asked about first, as «Выход» asks
        (step О8 в: they went without a word): saved or let go, the window closes for good and everything stops with
        it (main.py's `_shown`); «Отмена» keeps it all (`closeCancelled` puts `quitting` back)."""

        def decide(yes: bool) -> None:
            if not yes:
                return
            if not self.editor.mayClose():  # the editor asks; its `closeWindow` closes the window for good
                self.set_quitting(True)
                return

            def stop() -> None:
                try:
                    self.client.shutdown(everything=True)
                except HubError as exc:
                    log.warning("shutdown: %s", exc)

            self.bg.run(stop, lambda _r: QGuiApplication.quit(), lambda _e: QGuiApplication.quit())

        self._ask(tr("Остановить хаб?"),
                  tr("Остановятся хаб и окно: идущие ответы и работа «Студии» прервутся, загрузки моделей встанут на "
                     "паузу; модели выгрузятся, движок, который запускает AFO, остановится."),
                  tr("Остановить"), decide)  # fmt: skip

    # ================= sending =================

    # ---------- files and pictures with the message (2026-10-29, the user's word) ----------

    @Property(list, notify=attachmentsChanged)
    def attachments(self) -> list:
        """Each file's row: its name, size, kind, its state and how far it is read («1,2 МБ из 4,2 МБ · 3 с» - the
        seconds left at the pace it has been read), why not."""
        out = []
        for f in self._files:
            state, got = f.get("state", "ready"), f.get("got", f["size"])
            fetched = state == "failed" and f.get("link") and not f["path"]  # (63.5) a link's file that did not come
            note = (self._reading_note(f) if state == "reading"
                    else self._loading_note(f) if state == "loading"
                    else tr(WONT_GO[f["verdict"]]) if state == "big" and f.get("verdict") in WONT_GO
                    else tr("больше {size} МБ — не отправится", size=MAX_FILE_BYTES // (1024 * 1024)) if state == "big"
                    else tr("{size} · модель прочтёт первые {count} знаков", size=file_size(f["size"]),
                            count=f"{TEXT_CHARS:,}".replace(",", "\u00a0"))
                    if state == "ready" and f.get("verdict") == "cut"
                    else tr("не скачался: {why}", why=f.get("why", "")) if fetched
                    else tr("не прочитался: {why}", why=f.get("why", "")) if state == "failed" else "")  # fmt: skip
            # a file being fetched by its link is a file being read, to the row: its line, its words under the name;
            # a site that does not say how large its file is - the line waits empty
            percent = 100 if state == "ready" else round(100 * got / f["size"]) if f["size"] else 0
            out.append({"key": f.get("key", f["path"]), "name": f["name"], "size": file_size(f["size"]),
                        "picture": f["picture"], "phase": "reading" if state == "loading" else state, "note": note,
                        "percent": min(100, percent)})  # fmt: skip
        return out

    @staticmethod
    def _loading_note(f: dict[str, Any]) -> str:
        """A file the hub is fetching by its link (63.5): how much has come - of how much, when the site said."""
        got, size = f.get("got", 0), f["size"]
        if size:
            return tr("скачивается: {got} из {size}", got=file_size(got), size=file_size(size))
        return tr("скачивается: {got}", got=file_size(got)) if got else tr("скачивается")

    @staticmethod
    def _reading_note(f: dict[str, Any]) -> str:
        got, size = f.get("got", 0), f["size"]
        said = tr("{got} из {size}", got=file_size(got), size=file_size(size))
        spent = time.monotonic() - f.get("began", time.monotonic())
        if got <= 0 or spent < 0.5:  # the pace is not known yet
            return said
        left = (size - got) / (got / spent)
        return said + " · " + (tr("почти готово") if left < 1 else tr("{seconds} с", seconds=round(left)))

    @Property(QObject, constant=True)
    def attachedModel(self) -> RowModel:
        return self.attached

    @Property(int, constant=True)
    def attachLimitMb(self) -> int:
        return MAX_FILE_BYTES // (1024 * 1024)

    @Property(str, notify=attachmentsChanged)
    def attachSummary(self) -> str:
        """Under the files (the user's example): while some are read, how many and how much of them is read («Читаю 3
        из 4 · 3,5 МБ из 8,1 МБ»); then, some that will not go, how many are ready («2 из 4 готовы»: «Очистить» takes
        the others away); all ready, nothing."""
        reading = [f for f in self._files if f.get("state") == "reading"]
        if reading:
            got, whole = sum(f.get("got", 0) for f in reading), sum(f["size"] for f in reading)
            return tr("Читаю {reading} из {count} · {got} из {whole}", reading=len(reading), count=len(self._files),
                      got=file_size(got), whole=file_size(whole))  # fmt: skip
        loading = sum(f.get("state") == "loading" for f in self._files)
        if loading:  # (63.5) fetched by their links: each row says how far - a site may not say how large its file is
            return tr("Скачиваю {loading} из {count}", loading=loading, count=len(self._files))
        ready = sum(f.get("state", "ready") == "ready" for f in self._files)
        if ready < len(self._files):
            return tr("{ready} из {count} готовы", ready=ready, count=len(self._files))
        return ""

    @Property(str, notify=attachmentsChanged)
    def attachWarning(self) -> str:
        """A picture for a model whose settings say it does not see pictures: the hub would refuse it."""
        model = self.models.get(self._model_id) or {}
        sees = (model.get("capabilities") or {}).get("vision")
        if any(f["picture"] for f in self._files) and model.get("provider") != "claude-code" and sees is False:
            return tr("«{name}» не видит картинки — выберите модель со зрением",
                      name=model.get("name") or self._model_id)  # fmt: skip
        # a picture is made smaller as it goes (app/ui/pictures.py): no more than that of its weight counts
        total = sum(min(f["size"], pictures.BYTES) if f["picture"] else f["size"] for f in self._sendable())
        if total > MAX_TOTAL_BYTES:
            return tr("Вместе файлы больше {size} МБ — отправьте их по частям", size=MAX_TOTAL_BYTES // (1024 * 1024))
        return ""

    def _set_files(self, files: list[dict[str, Any]]) -> None:
        self._files = files
        self.attachmentsChanged.emit()

    def _sendable(self) -> list[dict[str, Any]]:
        return [f for f in self._files if f.get("state", "ready") in ("ready", "reading")]

    def _give_files_back(self) -> None:
        """The open chat's own files, back in the composer: those of its message that did not go out (step О2 в) and
        those chosen for its next message before another chat was opened (Ч24) - before those chosen since."""
        held = self._held_files.pop(self._here(), None)
        if held:
            known = {f["path"] or f.get("link") for f in held}
            self._set_files([*held, *(f for f in self._files if (f["path"] or f.get("link")) not in known)])
            for f in held:  # one still being read when the message went, or when the chat was left: read on
                if f.get("state") == "reading":
                    f.update(got=0, began=time.monotonic())
                    self._reader.start(f["key"], f["path"])

    def _hold_files(self) -> None:
        """(the «Чаты» audit of 2026-12-14, Ч24) The open chat is left: the files chosen for its next message stay
        with it - there was one list of them for the window, and they went with the message of whichever chat was
        open - and come back when it is opened again (`_give_files_back`). One being read is read again then; one
        the hub fetches by its link goes on coming (`_link_fetched` finds it here)."""
        if not self._files:
            return
        key = self._here()
        for f in self._files:
            if f.get("state") == "reading":
                self._reader.stop(f.get("key", ""))
        self._held_files[key] = [*self._held_files.get(key, []), *self._files]
        self._set_files([])

    def _drop_files_of(self, conversation_id: str) -> None:
        """A chat is deleted: the files that waited for it wait for nothing (the hub lets go of those it fetched)."""
        for f in self._held_files.pop(conversation_id, []):
            self._unlink(f)

    @Slot(list)
    def attachFiles(self, urls: list) -> None:
        """Files chosen in the dialog or dropped on the composer (file:// URLs or paths): each a row at once, read in a
        thread of its own (Д10.7) - one over MAX_FILE_BYTES stays a row that says so."""
        files = list(self._files)
        began = []
        for url in urls:
            text = url.toString() if isinstance(url, QUrl) else str(url)
            path = Path(QUrl(text).toLocalFile() if text.startswith("file:") else text)
            if path.is_dir():  # silence looked like a window that had not seen it (Ч65)
                self.show_error(tr("«{name}» — это папка. Приложите файлы из неё или подключите её как проект",
                                   name=path.name or str(path)))  # fmt: skip
                continue
            if not path.is_file() or any(f["path"] == str(path) for f in files):
                continue
            if len(files) >= MAX_FILES:
                self.show_error(tr("Не больше {count} файлов в одном сообщении", count=MAX_FILES))
                break
            size = path.stat().st_size
            entry = {"path": str(path), "name": path.name, "size": size, "key": uuid.uuid4().hex,
                     "picture": path.suffix.lower() in PICTURE_SUFFIXES, "got": 0, "why": "", "began": time.monotonic(),
                     "state": "big" if size > MAX_FILE_BYTES else "reading"}  # fmt: skip
            files.append(entry)
            if entry["state"] == "reading":
                began.append(entry)
        self._set_files(files)
        for entry in began:
            self._reader.start(entry["key"], entry["path"])

    @Slot(str)
    def attachLink(self, link: str) -> None:
        """«Файл по ссылке» (63.5): a file of a cloud by its share link, or any file by its address - a row at once,
        the hub fetches it (hub/fetched.py) and the row says how far; fetched, it is a file on this computer as one
        chosen from the disk. The same link twice is one row."""
        link = link.strip()
        if not link or any(f.get("link") == link for f in self._files):
            return
        if len(self._files) >= MAX_FILES:
            self.show_error(tr("Не больше {count} файлов в одном сообщении", count=MAX_FILES))
            return
        entry = {"path": "", "link": link, "name": site_of(link), "size": 0, "key": LinkFiles.new_key(),
                 "picture": False, "got": 0, "why": "", "began": time.monotonic(), "state": "loading"}  # fmt: skip
        self._set_files([*self._files, entry])
        self.links.start(entry["key"], link, "file", self._link_fetched)

    def _link_fetched(self, fetch: dict[str, Any]) -> None:
        """The hub's word of a file it fetches by its link: how far, that it has come (where it lies), or why not.
        The file may be one of a chat that is not open now (Ч24): it comes to that chat all the same."""
        for files in (self._files, *self._held_files.values()):
            for index, f in enumerate(files):
                if f.get("key") != fetch.get("id") or f.get("state") != "loading":
                    continue
                if fetch.get("state") == "done":
                    picture = bool(fetch.get("picture")) or Path(fetch["path"]).suffix.lower() in PICTURE_SUFFIXES
                    f = {**f, "path": fetch["path"], "name": fetch["name"], "size": fetch["got"], "got": 0,
                         "picture": picture, "state": "reading", "began": time.monotonic()}  # fmt: skip
                    if files is self._files:  # looked at as a file chosen from the disk is (Ч43); another chat's -
                        self._reader.start(f["key"], f["path"])  # when that chat is opened (`_give_files_back`)
                elif fetch.get("state") == "failed":
                    f = {**f, "state": "failed", "why": fetch.get("error", "")}
                else:
                    f = {**f, "name": fetch.get("name") or f["name"], "got": fetch.get("got", 0),
                         "size": fetch.get("total", 0)}  # fmt: skip
                files[index] = f
                if files is self._files:
                    self.attachmentsChanged.emit()
                return

    def _file_looked(self, key: str, verdict: str) -> None:
        """What the hub will make of a file just read (Ч43): its row says it with the last of the reading."""
        for f in self._files:
            if f.get("key") == key and f.get("state") == "reading":
                f["verdict"] = verdict

    def _file_read(self, key: str, got: int, why: str) -> None:
        """A file's reader says how far it has come, that it is all read, or why it is not."""
        for index, f in enumerate(self._files):
            if f.get("key") == key and f.get("state") == "reading":
                done = got == DONE
                state = "reading" if not done else "big" if f.get("verdict") in WONT_GO else "ready"
                self._files[index] = {**f, "got": f["size"] if done else got, "why": why,
                                      "state": "failed" if why else state}  # fmt: skip
                if done or why:
                    self._reader.stop(key)
                self.attachmentsChanged.emit()
                return

    def _unlink(self, f: dict[str, Any]) -> None:
        """A row taken away: a file fetched by its link (63.5) is not wanted - the hub stops its fetch and removes
        the file it fetched; a file of the person's own stays where it is."""
        if f.get("link"):
            self.links.drop(f.get("key", ""))

    @Slot(int)
    def removeAttachment(self, index: int) -> None:
        if 0 <= index < len(self._files):
            self._reader.stop(self._files[index].get("key", ""))
            self._unlink(self._files[index])
            self._set_files([f for i, f in enumerate(self._files) if i != index])

    @Slot(int)
    def retryAttachment(self, index: int) -> None:
        """A file that did not read («повторить»): read again - one that did not come by its link is fetched again."""
        if 0 <= index < len(self._files) and self._files[index].get("state") == "failed":
            f = self._files[index]
            if f.get("link") and not f["path"]:
                self.links.drop(f["key"])  # the hub forgets the fetch that failed: this one is another
                f = self._files[index] = {**f, "state": "loading", "got": 0, "size": 0, "why": "",
                                          "key": LinkFiles.new_key(), "began": time.monotonic()}  # fmt: skip
                self.attachmentsChanged.emit()
                self.links.start(f["key"], f["link"], "file", self._link_fetched)
                return
            f = self._files[index] = {**f, "state": "reading", "got": 0, "why": "", "began": time.monotonic()}
            self.attachmentsChanged.emit()
            self._reader.start(f["key"], f["path"])

    @Slot()
    def clearUnsent(self) -> None:
        """«Очистить»: the files that will not go - too large, not read, not fetched - taken away."""
        kept = ("ready", "reading", "loading")
        for f in self._files:
            if f.get("state", "ready") not in kept:
                self._unlink(f)
        self._set_files([f for f in self._files if f.get("state", "ready") in kept])

    def _clipboard(self):
        """The system clipboard - every read and write of the window's goes through here, so tests put a stand-in
        in its place and never touch the user's own (2026-10-30)."""
        return QGuiApplication.clipboard()

    @Slot(result=bool)
    def pasteImage(self) -> bool:
        """Ctrl+V in the composer: a picture on the clipboard (a screenshot) or files copied in Explorer go with
        the message; plain text is pasted as usual (False) - the text of a program that puts its picture beside it
        too (Ч44 of the «Чаты» audit of 2026-12-14: cells copied in Excel went as a picture of them). An address
        alone beside a picture is the picture's own, a browser's."""
        clipboard = self._clipboard()
        mime = clipboard.mimeData()
        if mime is not None and mime.hasUrls() and all(u.isLocalFile() for u in mime.urls()):
            self.attachFiles([u.toLocalFile() for u in mime.urls()])
            return True
        said = mime.text().strip() if mime is not None and mime.hasText() else ""
        if said and not re.fullmatch(r"(https?|file|data):\S+", said):
            return False
        image = clipboard.image()
        if image.isNull():
            return False
        folder = self.paths.root / "pasted"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / tr("картинка-{time}.png", time=time.strftime("%Y%m%d-%H%M%S"))
        if not image.save(str(path), "PNG"):
            self.show_error(tr("Картинка из буфера не сохранилась"))
            return True
        self.attachFiles([str(path)])
        return True

    @Slot(str)
    def send(self, text: str) -> None:
        if self._chat_ask.get("id") and text.strip():  # the model asked: these words are the answer
            self._answer_chat(text, typed=True)
            return
        wish = GOAL_COMMAND.match(text.strip())
        if wish:  # «/цель …»: the goal's contract card, with these words (D44)
            self.goal_view.openEditor(wish.group(1) or "")
            return
        if self.goal_view.steering and text.strip():  # the goal works: the words go to it, read at its next turn
            self.goal_view.steer(text)
            return
        if self.busyNow:
            self.stop()
            return
        here = self._here()
        if self.sendingNow:  # (Ч11) the message before this one is still on its way: these words wait in the input
            if text.strip() and self._drafts.get(here, "") != text:  # not the input's own (it keeps them itself)
                self.restore_draft(here, text)
            return
        text = text.strip()
        if (not text and not self._sendable()) or self.client is None:
            self.restore_draft(here, text)
            return
        if any(f.get("state") == "loading" for f in self._files):  # (63.5) it would go without the file asked for
            self.show_error(tr("Файл по ссылке ещё скачивается — дождитесь его или уберите из сообщения"))
            self.restore_draft(here, text)
            return
        if self._model_id not in self.models:
            self.show_error(tr("Выберите модель рядом с полем ввода") if self.models else tr("Нет доступной модели"))
            self.restore_draft(here, text)
            return
        self._send(text, self._model_id, self._depth(), self.current)

    def _send(self, text: str, model_id: str, effort: str, target: str | None, *, confirmed: bool = False,
              sending: list[dict[str, Any]] | None = None, origin: str = "",
              fresh: str | None = None) -> None:  # fmt: skip
        """`origin`: the chat the message was written in, by its draft's key - a new chat's message is sent again,
        after the budget's question, to the chat already made for it (`target`), and is the new chat's all the same.
        `fresh`: that chat, made for this message - removed when the message does not go out this time either."""
        client = self.client
        origin = origin or target or self._here()
        ends = self._ends
        self._sending.add(origin)
        self.busyChanged.emit()
        if sending is None:  # the files go with this message; back in the composer if it does not go out
            sending = self._sendable()  # one still being read is read as the message goes; one too large, or not
            self._reader.stop_all()  # read, stays out of it (Д10.7)
            self._set_files([])
        # @project attaches the project, @project/file also pins the file (D27) - before the message goes out, so
        # the context stored with it already has them
        ids, files = mentions.mentioned(text, self.projects.items)
        added = [pid for pid in ids if pid not in self._chat_projects]
        if added:
            self._chat_projects = [*self._chat_projects, *added]
            self.chatProjectsChanged.emit()
        attach = list(self._chat_projects) if target is None or added else []
        known = self._context_settings["pinned"] if target is not None else []
        wanted = [{"project_id": pid, "path": path} for pid, path in files]
        pinned = [*known, *(p for p in wanted if p not in known)] if wanted else []
        if pinned and target is not None:
            self._context_settings = {**self._context_settings, "pinned": pinned}
            self.contextChanged.emit()
        if added or wanted:
            names = {p["id"]: p["name"] for p in self.projects.items}
            said = [tr("проект {name}", name=names[pid]) for pid in added]
            said += [tr("файл {path}", path=path) for _pid, path in files]
            self.flash(tr("В контексте чата: {items}", items=", ".join(said)))

        own = self._own_settings() if target is None else {}  # a new chat's: its rights, its instructions (Ч42)

        home = self._new_home if target is None and self._project_chat else ""

        def send() -> str:
            conversation_id = target or client.create_conversation(home_project=home or None)
            try:
                if attach:  # a new chat takes the projects chosen before its first message
                    client.set_chat_projects(conversation_id, attach)
                if pinned or own:
                    client.set_context(conversation_id, **({"pinned": pinned} if pinned else {}), **own)
                client.send(conversation_id, text, model_id, effort, confirm_over_budget=confirmed,
                            files=read_files(sending))  # fmt: skip
            except OSError as exc:  # a file gone or locked since it was chosen
                error = HubError(tr("файл не прочитался: {error}", error=exc))
                error.conversation_id = conversation_id
                raise error from exc
            except HubError as exc:
                exc.conversation_id = conversation_id  # a chat made for this message: a retry goes there
                raise
            return conversation_id

        def give_up(made: str | None) -> None:
            if made:  # the chat made for a message that did not go out stays empty: remove it
                self.bg.run(lambda: client.delete_conversation(made))
            self.restore_draft(origin, text)
            if sending:  # (step О2 в) its files go back to the chat it was written in, not to whichever is open -
                # before those chosen there since, which wait for it too when it was left meanwhile (Ч24)
                known = {f["path"] or f.get("link") for f in sending}
                since = [f for f in self._held_files.get(origin, []) if (f["path"] or f.get("link")) not in known]
                self._held_files[origin] = [*sending, *since]
                if origin == self._here():
                    self._give_files_back()

        def settled(conversation_id: str | None, error: Exception | None = None) -> None:
            self._chat_settled(origin, conversation_id, error)

        def sent(conversation_id: str) -> None:
            self._sent(conversation_id, ends, origin)
            settled(conversation_id)
            for f in sending:  # (63.5) the hub keeps what went with the message: a fetched file's copy may go
                self._unlink(f)

        def failed(error: Exception) -> None:
            settled(None, error)
            # (step О2 б) the chat made for it on the first try is the message's still when the resend fails
            made = getattr(error, "conversation_id", None) if target is None else fresh
            if getattr(error, "code", None) == "budget_exceeded":
                over = error.data.get("budgets", [])
                if error.data.get("can_confirm"):

                    def decide(yes: bool) -> None:
                        if yes:
                            self._send(text, model_id, effort, made or target, confirmed=True, sending=sending,
                                       origin=origin, fresh=made)  # fmt: skip
                        else:
                            give_up(made)

                    self._ask(presenter.budget_ask_title(over), presenter.budget_question(over), tr("Отправить"),
                              decide)  # fmt: skip
                    return
                self.show_error(presenter.budget_refusal(over))
            else:
                self.show_error(str(error))
            give_up(made)

        self.bg.run(send, sent, failed)

    def _sent(self, conversation_id: str, ends: int | None, origin: str) -> None:
        """The hub took the message. `ends`: the chats' turns ended when it went out - the turn's own end may have
        come over the events' link before this answer did (step О2 а): then the chat is not busy. `origin`: the key of
        the chat it was written in."""
        if ends is None or self._ended_at.get(conversation_id, 0) <= ends:
            self.busy.add(conversation_id)
            self._over.discard(conversation_id)
        if conversation_id == self.current:
            self._chat_seen += 1  # a history read before the hub took the message says the chat is free
        self._adopt(conversation_id, origin)
        if conversation_id == self.current:
            self.messageSent.emit()
        self.busyChanged.emit()
        self.chatsChanged.emit()

    def _adopt(self, conversation_id: str, origin: str) -> None:
        if self.current is None and origin == self._here():  # a new chat was made for this message (or goal) - the one
            self.current = conversation_id  # that is open, not a project's session opened since (Ч46)
            self.currentIdChanged.emit()  # F2, the context chip: all in QML that asks whether a chat is open
            # what was typed while it was being made (the sent text left the composer before): this chat's now
            self._set_draft(conversation_id, self._drafts.pop(origin, ""))
            if self._new_home and self._project_chat:  # a project's session: known as such before the list comes
                self.conversations = [{"id": conversation_id, "kind": "chat", "title": "", "home_project":
                                       self._new_home}, *self.conversations]  # fmt: skip
            self.load_conversations()
            self._show_chat(conversation_id)  # the person may have gone to another mode since: they stay in it

    def ensure_chat(self, done, failed) -> None:
        """The open chat to `done` - made now, with the projects, rights and refusal choice picked for it, when it is
        a new one: a chat is made with its first message, and a goal may come before any (D44)."""
        if self.current:
            done(self.current)
            return
        key = self._here()
        self._chat_waiters.setdefault(key, []).append((done, failed))
        if key in self._sending:  # (Ч11) it is being made - for a message, or for who asked before: that chat
            return
        self._sending.add(key)
        self.busyChanged.emit()
        client = self.client
        attach = list(self._chat_projects)
        own = self._own_settings()
        home = self._new_home if self._project_chat else ""

        def make() -> str:
            conversation_id = client.create_conversation(home_project=home or None)
            if attach:
                client.set_chat_projects(conversation_id, attach)
            if own:
                client.set_context(conversation_id, **own)
            return conversation_id

        def made(conversation_id: str) -> None:
            self._adopt(conversation_id, key)
            self.chatsChanged.emit()
            self._chat_settled(key, conversation_id)

        self.call_or_fail(make, made, lambda error: self._chat_settled(key, None, error))

    def _chat_settled(self, key: str, conversation_id: str | None, error: Exception | None = None) -> None:
        """The chat takes messages again: its message went to the hub, or did not. (Ч11) Of a new chat (`key`) - the one
        that its first message or `ensure_chat` had made is there, or was not made: those who waited for it hear."""
        self._sending.discard(key)
        self.busyChanged.emit()
        for done, failed in self._chat_waiters.pop(key, []):
            if conversation_id:
                done(conversation_id)
            else:
                failed(error or HubError(tr(NOT_CONNECTED)))

    @Slot()
    def continueAnswer(self) -> None:
        """(portion 9, step 6; Э2) «Продолжить» under the chat's last answer, one the server broke off: its model
        writes it on at the hub, and the window shows it going on in the same row - its text, then what comes."""
        conversation_id, client = self.current, self.client
        shown = self.messages.rows
        last = next((n for n in reversed(range(len(shown))) if shown[n].get("broken")), -1)
        if not conversation_id or client is None or self.busyNow or self.sendingNow or last < 0:
            return
        self._going_on[conversation_id] = dict(shown[last])
        self.messages.remove(last + 1, len(shown) - last - 1)  # the card of why it broke off: written on from here
        self.messages.update(last, **written_on(shown[last]))
        effort, ends = self._depth(), self._ends
        self._sending.add(conversation_id)  # asked of the hub: no message beside it, and a read keeps the row
        self.busyChanged.emit()

        def asked(_result: Any) -> None:
            self._sending.discard(conversation_id)
            self._sent(conversation_id, ends, conversation_id)

        def failed(error: Exception) -> None:
            self._sending.discard(conversation_id)
            self._going_on.pop(conversation_id, None)
            self.busyChanged.emit()
            over = getattr(error, "code", None) == "budget_exceeded"  # which budget, as for a message (Ч50)
            self.show_error(presenter.budget_refusal(error.data.get("budgets", [])) if over else str(error))
            if conversation_id == self.current:
                self._read_chat(conversation_id)  # its row as it was

        self.bg.run(lambda: client.continue_answer(conversation_id, effort), asked, failed)

    @Slot()
    def stop(self) -> None:
        conversation_id = self.current
        if conversation_id:

            def stopped(cancelled: bool) -> None:
                # (portion 9, step 3) nothing goes on there at the hub: its end did not reach the window - the chat is
                # free, and what the hub kept is read again
                if not cancelled and conversation_id in self.busy:
                    went = self._run_ended(conversation_id)
                    if conversation_id == self.current:
                        self._drop_live_row(went)
                        self._read_chat(conversation_id)

            self._call(lambda: self.client.cancel(conversation_id), stopped)

    def asked_licence(self, error: Exception, again: Callable[[], None]) -> bool:
        """(62, the user's word 2026-11-21) A download the hub refused for its licence (code «licence»: it forbids
        commercial use): the person is told so and asked - «Понимаю, скачать» starts it again with their consent
        (`again`), «Отмена» - nothing. False - another refusal, the caller's to show."""
        if getattr(error, "code", None) != "licence":
            return False
        data = getattr(error, "data", None) or {}
        if data.get("terms"):  # (64.1) it does not forbid such use: it asks something for it - said as it is
            self._ask(tr("«{name}» — условия лицензии", name=data.get("name") or ""),
                      tr("{terms} Соблюдать эти условия — за вами.", terms=data["terms"]),
                      tr("Понимаю, скачать"), lambda yes: again() if yes else None)  # fmt: skip
            return True
        self._ask(tr("«{name}» — не для коммерческого использования", name=data.get("name") or ""),
                  tr("Лицензия {licence} запрещает коммерческое использование. Модель — только для проб и для себя. "
                     "Ответственность за её использование — на вас.", licence=data.get("licence") or "?"),
                  tr("Понимаю, скачать"), lambda yes: again() if yes else None)  # fmt: skip
        return True

    def _ask(self, title: str, text: str, confirm: str, decide, *, other: str = "") -> None:
        """`decide(True)` on `confirm`, `decide(False)` on «Отмена»; `other`: a third answer between them
        («Не сохранять»), `decide(None)`."""
        self._question = {"title": title, "text": text, "confirm": confirm, "other": other}
        self._pending = decide
        self.questionChanged.emit()

    @Slot(bool)
    def answer(self, yes: bool) -> None:
        self._answered(yes)

    @Slot()
    def answerOther(self) -> None:
        self._answered(None)

    def _answered(self, choice: bool | None) -> None:
        decide, self._pending = self._pending, None
        self._question = {}
        self.questionChanged.emit()
        if decide is not None:
            decide(choice)

    # ================= events from the hub =================

    @Slot(dict)
    def on_event(self, event: dict[str, Any]) -> None:
        self.feed.on_event(event)
        kind = event.get("type", "")
        payload = event.get("payload") or {}
        cid = payload.get("conversation_id")
        self.chat_folder.on_event(kind, payload)
        if kind in CHAT_TURNS and cid is not None and cid == self.current:
            self._chat_seen += 1
        if kind == "chat.run_started":
            self.busy.add(cid)
            self._over.discard(cid)
            self.live[cid] = LiveRun(payload.get("model_id", ""))
            if cid in self._going_on:  # the broken-off answer written on (Э2): its text, then what comes
                self.live[cid].before = self._going_on[cid]["markdown"]
            self._run_models[cid] = payload.get("model_id", "")
            if cid == self.current:
                self._ensure_live_row()
            self.busyChanged.emit()
            self.chatsChanged.emit()
        elif kind == "chat.loading":
            run = self.live.setdefault(cid, LiveRun(self._run_models.get(cid, "")))
            lines = [line for line in payload.get("text", "").splitlines() if line.strip()]
            run.loading = lines[-1].strip() if lines else run.loading
            run.memory = payload.get("memory") or run.memory
            run.clock_from = time.monotonic()  # the thinking clock starts once the model is in VRAM
            self._schedule_render(cid)
        elif kind == "chat.delta":
            # after a tool step the run goes on with the same model: its next answer is that model's, too
            run = self.live.setdefault(cid, LiveRun(self._run_models.get(cid, "")))
            run.loading = ""
            what = "reasoning" if payload.get("kind") == "reasoning" else "text"
            if what == "text":
                run.answer_at = run.answer_at or time.monotonic()
            run.add(what, payload.get("text", ""), payload.get("at"))
            self._schedule_render(cid)
        elif kind == "chat.message":
            message = payload["message"]
            run = self.live.pop(cid, None) if message["role"] == "assistant" else None
            if cid == self.current:
                self._message_arrived(message, run)
                self._mark_waiting()  # its call's request may have come before it
        elif kind == "chat.subagent":  # a step of Claude Code's subagent, under the call that started it (21.3)
            if cid == self.current:
                parent, step = payload.get("parent", ""), payload.get("step") or {}
                for index, tools in rows.with_subagent_step(self.messages.rows, parent, step).items():
                    self.messages.update(index, tools=tools)
        elif kind == "chat.done":
            went = self._run_ended(cid)
            self.session.add(payload.get("usage"), payload.get("cost_usd"))
            if cid == self.current:
                # (Ч17) an end with no message - «Стоп» before the first word, a run stopped while paused - leaves
                # the row «отвечает»: it goes (what it had shown stays, cut), or the next answer is written into it
                self._drop_live_row(went)
                self._spent += payload.get("cost_usd") or 0
                self._update_meta()
                if payload.get("fill"):  # how full the window is now (a stopped answer may say nothing of it)
                    self._set_fill(payload["fill"])
                index = self.messages.find(f"m{payload.get('message_id')}")
                if index >= 0:
                    stats = payload.get("stats") or {}
                    usage = {
                        **(payload.get("usage") or {}),
                        "cancelled": payload.get("cancelled"),
                        "stop_reason": payload.get("stop_reason"),
                        "provider_error": payload.get("provider_error"),
                    }
                    row = self.messages.rows[index]
                    said = bool((row.get("markdown") or "").strip()) or bool(row.get("tools"))  # Б3: nothing at all
                    changes = {
                        "footer": presenter.answer_meta(usage, stats=stats, cost=payload.get("cost_usd"), said=said),
                        "broken": presenter.broken_off(usage),
                    }
                    think = self.messages.rows[index].get("thinking")
                    if think and "think_s" in stats:
                        changes["thinking"] = {**think, "seconds": presenter.seconds(stats["think_s"])}
                    self.messages.update(index, **changes)
                if payload.get("limited"):  # cut at the step limit (31.3): said under it, as when opened again
                    self.messages.append(rows.limit_row(f"limit{payload.get('message_id')}"))
            self.sessionChanged.emit()
            self.refresh_usage()
            self.load_conversations()  # the chat moved to the top of its day
        elif kind == "chat.fallback":  # the model failed: the spare one answers now (D39)
            if payload.get("usage"):  # the declined request still cost its tokens
                self.session.add(payload["usage"], payload.get("cost_usd"))
                self.sessionChanged.emit()
            self._run_models[cid] = payload.get("model_id", "")
            if cid in self.live:
                self.live[cid].model_id = payload.get("model_id", "")
            if payload.get("planned"):  # an autonomous run: the planner made the plan, the run's model goes on
                self.flash(tr("План готов — дальше работает «{name}»", name=payload.get("name", "")))
            else:
                self.flash(rows.fallback_note({"from_name": payload.get("from_name"), "reason": payload.get("reason")},
                                              answering=payload.get("name", "")), ms=10000)  # fmt: skip
        elif kind == "chat.error":
            went = self._run_ended(cid)
            if cid == self.current:
                self._drop_live_row(went)
                self._errors += 1
                self.messages.append(rows.error_row(f"e{self._errors}", rows.error_text(payload)))
            else:
                # (Ч2) the error of a chat that is not open was shown nowhere: said here, and its card is under the
                # question when the chat is opened (the hub's read of the chat says it). An agent's task says its own
                listed = next((c for c in self.conversations if c["id"] == cid), None)
                if listed is not None and listed.get("kind", "chat") == "chat":
                    self.flash(tr("Ошибка в чате «{title}» — подробности в нём",
                                  title=listed.get("title") or tr("Новый чат")), error=True, ms=10000)  # fmt: skip
            if payload.get("usage"):
                self.session.add(payload.get("usage"), payload.get("cost_usd"))
                self.sessionChanged.emit()
                self.refresh_usage()
        elif kind == "chat.context":
            if cid == self.current:
                self.loadContext()
        elif kind == "chat.projects":
            if cid == self.current:
                self._set_chat_projects(payload.get("projects") or [], push=False)
        elif kind == "chat.titled":
            if cid == self.current:
                self._title = payload.get("title", "") or tr("Новый чат")
                self.headerChanged.emit()
            self.load_conversations()
        elif kind in ("budget.warning", "budget.exceeded"):
            text = presenter.budget_event_text(kind.removeprefix("budget."), payload["budget"])
            self.flash(text, error=True, ms=20000)
            self._call(lambda: self.client.budgets(), self._set_budgets)
        elif kind == "budget.changed":
            self._call(lambda: self.client.budgets(), self._set_budgets)
        elif kind in ("models.synced", "secrets.changed"):
            self.load_models()
            if kind == "secrets.changed":
                self.connections.load()
            else:  # Codex was looked at with them: at the hub's start the window comes before that is over
                self.subscriptions.load()
        elif kind.startswith(("connections.", "telegram.")):
            self.connections.on_event(kind, payload)
        elif kind == "system.status":
            self._show_status(payload)
        elif kind.startswith(("project.", "processes.", "card.", "note.", "link", "file.", "rules.", "history.")):
            self.projects.on_event(kind, payload)
            if kind == "project.removed":
                self.agents.on_event(kind, payload)  # an agent's draft keeps no project that is gone (#7)
                self.autonomy_view.project_removed(str(payload.get("id") or ""))  # nor the «Агент» form's (A4)
            if kind.startswith(("file.", "history.")):
                self.history_view.on_event(kind, payload)
        elif kind.startswith("terminal."):
            self.terminals.on_event(kind, payload)
        elif kind.startswith("approval."):
            self.approvals.on_event(kind, payload)
            self.agents.on_event(kind, payload)  # a run waits for the user, or goes on
            self.tasks_view.on_event(kind, payload)  # a coordinator's task waits for the user (16.4)
        elif kind.startswith(("run.", "agents.")):
            self.agents.on_event(kind, payload)
            if kind in ("run.question", "run.answered") and not self.autonomy_view.is_task(payload.get("run_id") or ""):
                self._chat_question_event(kind, payload)  # a chat's model asks, not an agent's task
            elif kind.startswith("run.") and kind != "run.tasks":
                self.autonomy_view.on_event(kind, payload)
            if kind == "run.finished" and (payload.get("run") or {}).get("parent_run") == self.current:
                self.sandbox_view.load()  # a task of the coordinator open here ended: what it changed (16.2)
            self.tasks_view.on_event(kind, payload)  # the coordinator's board (16.4)
        elif kind.startswith(("programs.", "program.")):
            self.programs.on_event(kind, payload)
        elif kind == "install.draft":  # the draft model guessing ahead on its way (42.5): the models view says it
            self.model_setup.on_event(kind, payload)
        elif kind.startswith("install."):
            self.install_view.on_event(kind, payload)
        elif kind.startswith("visual."):
            self.visual_view.on_event(kind, payload)
        elif kind.startswith(("film.", "sound.")):  # the added sound is the film's (53.6)
            self.film_view.on_event(kind, payload)
            if kind.startswith("sound."):  # the parts are the Studio's «Аудио»'s too (portion 5)
                self.audio_view.on_event(kind, payload)
        elif kind.startswith("enhance."):
            self.enhance_view.on_event(kind, payload)
        elif kind.startswith("fetch."):  # a file by its link: how far, done, failed (63.5)
            self.links.on_event(kind, payload)
        elif kind.startswith("gpu."):
            self.gpu_view.on_event(kind, payload)
        elif kind.startswith("setup."):
            self.setup_view.on_event(kind, payload)
        elif kind.startswith("release."):
            self.release_view.on_event(kind, payload)
        elif kind.startswith("sandbox."):
            self.sandbox_view.on_event(kind, payload)
        elif kind.startswith("goal."):
            self.goal_view.on_event(kind, payload)
        elif kind.startswith("proving."):
            self.proving_view.on_event(kind, payload)
        elif kind == "agent.keys":
            self.agent_keys.on_event(kind, payload)
        elif kind == "agent.access":  # the agent's folders and sites changed (another window, an import): read again
            self.autonomy_view.loadAccess()
        elif kind.startswith("mail."):
            self.mail_view.on_event(kind, payload)
        elif kind.startswith("schedule."):
            self.schedules_view.on_event(kind, payload)
        elif kind.startswith("computer."):
            self.computer_view.on_event(kind, payload)
        elif kind.startswith("mcp."):
            self.mcp_view.on_event(kind, payload)
        elif kind.startswith("memory."):
            self.memory_view.on_event(kind, payload)
        elif kind in ("model.settings", "llama.config", "tune.changed"):
            self.model_setup.on_event(kind, payload)
        elif kind == "claude_code.limit":
            info = payload.get("info") or {}
            said, reached = presenter.claude_code_limit(info), info.get("status") == "rejected"
            self.flash(said, error=reached, ms=20000)
            if cid and cid == self.current:  # near or reached: the chat says it too, where the answer stopped (20.3)
                self._errors += 1
                key = f"e{self._errors}"  # near is a warning, and the answer goes on: no red «Ошибка» (Ч75)
                self.messages.append(rows.error_row(key, said) if reached
                                     else rows.warning_row(key, tr("Подписка"), said))  # fmt: skip
        elif kind == "chatgpt.limits":
            self.subscriptions.on_event(kind, payload)
        elif kind == "claude_code.limits":
            self._set_limits(payload.get("limits") or [])
        elif kind == "hub.stopping":
            self._set_hub("stopped")
            for run_cid in list(self.live):  # an answer does not outlive the hub; nothing else would end it
                self._end_dead_run(run_cid)

    def _chat_question_event(self, kind: str, payload: dict[str, Any]) -> None:
        cid = payload.get("run_id") or ""
        if kind == "run.answered":
            if cid == self.current and self._chat_ask.get("id") == payload.get("id"):
                self._set_chat_question(None)
            return
        if cid == self.current:
            self._set_chat_question({"id": payload.get("id"), "question": payload.get("question", ""),
                                     "options": payload.get("options") or []})  # fmt: skip
        else:
            title = next((c["title"] for c in self.conversations if c["id"] == cid), tr("чат"))
            self.flash(tr("Модель спрашивает в «{title}»", title=title), ms=10000)

    def _end_dead_run(self, conversation_id: str) -> None:
        """A run the hub no longer has (it stopped or restarted mid-answer): what was shown stays, marked cut. The
        chat is read again after a break, so the mark waits for that, too (`_interrupted`)."""
        went = self._run_ended(conversation_id)
        self._interrupted.add(conversation_id)
        if conversation_id == self.current:
            self._drop_live_row(went)
            self._mark_interrupted()

    def _mark_interrupted(self) -> None:
        self._errors += 1
        self.messages.append(rows.error_row(f"e{self._errors}", tr("Ответ прервался: хаб остановился.")))

    def answering_with(self, model_id: str) -> list[str]:
        """The chats answering with this model now, by their titles: a launch setting written meanwhile makes
        llama-swap stop the model, and the answer breaks off (portion 8, step 3)."""
        return [next((c["title"] for c in self.conversations if c["id"] == cid), "") or tr("чат")
                for cid, model in self._run_models.items() if model == model_id and cid in self.busy]  # fmt: skip

    def _run_ended(self, conversation_id: str | None) -> dict[str, Any] | None:
        """The chat's run is over. Returns the row of the broken-off answer it was writing on (Э2), if it still was:
        nothing came of it, and `_drop_live_row` puts that answer back."""
        self.busy.discard(conversation_id)
        if conversation_id:
            self._ends += 1
            self._ended_at[conversation_id] = self._ends
            self._over.add(conversation_id)
        self.live.pop(conversation_id, None)
        # (Ч16) an answer whose own end came - replayed after a break of the link, too - is not one the hub lost: the
        # status that says the chat is free would call it cut; and when the status came first and did (`_end_dead_run`
        # marks it after this), the mark goes too - the chat's next read would draw the card again
        self._stale_runs.discard(conversation_id or "")
        self._interrupted.discard(conversation_id or "")
        went = self._going_on.pop(conversation_id or "", None)
        if conversation_id == self.current and self._chat_ask:
            self._set_chat_question(None)  # the answer ended: its question went with it
        self._run_models.pop(conversation_id, None)
        if conversation_id == self.current:
            self._think_timer.stop()
        self.busyChanged.emit()
        self.chatsChanged.emit()
        return went

    def _message_arrived(self, message: dict[str, Any], run: LiveRun | None) -> None:
        if self.messages.find(f"m{message['id']}") >= 0:
            # shown already: a read of the chat brought it before this event did (they come by two ways). The row that
            # was writing this answer has said its part - left there, it stayed, or ended as a cut copy of the answer
            live = self.messages.find("live")
            if message["role"] == "assistant" and live >= 0:
                self._think_timer.stop()
                self.messages.remove(live)
            return
        if message["role"] == "tool":  # results join the answers that asked for them
            for index, tools in rows.answered(self.messages.rows, message["content"]).items():
                self.messages.update(index, tools=tools)
            return
        for index, shown in enumerate(self.messages.rows):  # a later message: «Продолжить» is for the last answer
            if shown.get("broken"):
                self.messages.update(index, broken=False)
        went = self._going_on.pop(self.current or "", None) if rows.goes_on(message) else None
        self._count_message(message)
        if message["role"] == "assistant":
            self._last_author = rows.model_name(self.models, message.get("model_id"))
        self._update_meta()
        live = self.messages.find("live")
        if message["role"] == "assistant" and live >= 0:
            self._think_timer.stop()
            row = rows.assistant_row(message, self.models)
            if went:  # one answer with the broken-off one it went on from (Э2)
                row = rows.joined(went, row)
            before = self.messages.rows[live].get("thinking") or {}
            if row["thinking"]:
                elapsed = run.think_elapsed if run else None
                row["thinking"] = {
                    **row["thinking"],
                    "seconds": presenter.seconds(elapsed) if elapsed is not None else "",
                    "open": bool(before.get("open")),
                }
            self.messages.update(live, **row)
            return
        row = rows.message_row(message, self.models)
        self.messages.append(rows.joined(went, row) if went else row)

    def _mark_waiting(self) -> None:
        """(Ч57) The open chat's calls that wait for the person: its requests or its question came, or went."""
        asked, question = self.approvals.asked_by(self.current), bool(self._chat_ask)
        for index, row in enumerate(self.messages.rows):
            tools = row.get("tools") or []
            if any(t["state"] == "running" for t in tools):
                marked = rows.waiting(tools, asked, question)
                if marked != tools:
                    self.messages.update(index, tools=marked)

    def _ensure_live_row(self) -> None:
        if self.messages.find("live") < 0:
            run = self.live.get(self.current)
            went = self._going_on.get(self.current or "")  # a broken-off answer written on (Э2): from its words
            self.messages.append(written_on(went) if went else rows.live_row(run.model_id if run else "", self.models))

    def _drop_live_row(self, went: dict[str, Any] | None = None) -> None:
        """The row of the answer being written goes: empty - away, with some text - a cut answer. `went`: the
        broken-off answer it was writing on (`_run_ended`), and nothing came of that (an error, «Стоп» before a word):
        the row is that answer again, «Продолжить» under it (Ч18: it stayed a cut answer with no button)."""
        self._think_timer.stop()
        index = self.messages.find("live")
        if index < 0:
            return
        if went:
            self.messages.update(index, **went)
        elif self.messages.rows[index]["segments"]:
            self._errors += 1
            whole = rows.segments(self.messages.rows[index]["markdown"])  # its paragraphs one piece, its held «-» too
            self.messages.update(index, key=f"cut{self._errors}", streaming=False, notice="", segments=whole)
        else:
            self.messages.remove(index)

    def _schedule_render(self, conversation_id: str | None) -> None:
        if conversation_id == self.current:
            self._ensure_live_row()
            if not self._render_timer.isActive():
                self._render_timer.start()

    def _render_live(self) -> None:
        started = time.perf_counter()
        self._render_live_row()
        spent_ms = (time.perf_counter() - started) * 1000
        interval = min(RENDER_INTERVAL_MAX_MS, max(RENDER_INTERVAL_MS, round(spent_ms * RENDER_SHARE)))
        self._render_timer.setInterval(interval)

    def _render_live_row(self) -> None:
        index = self.messages.find("live")
        if index < 0:
            self._think_timer.stop()
            return
        run = self.live.get(self.current)
        if run is None:
            self.messages.update(index, notice=tr("ответ идёт…"))
            return
        before = self.messages.rows[index].get("thinking") or {}
        changes: dict[str, Any] = {
            "author": rows.model_name(self.models, run.model_id),
            "local": rows.is_local(self.models, run.model_id),
            "notice": tr("Загрузка модели: {text}", text=run.loading) + (f"\n{run.memory}" if run.memory else "")
            if run.loading
            else "",
            "loading": bool(run.loading),  # the kettle by the notice (Design.md, Д5.2)
        }
        if run.reasoning:
            changes["thinking"] = rows.thinking(
                run.reasoning, run.think_elapsed, running=run.thinking, open_=bool(before.get("open"))
            )
        if run.whole != self.messages.rows[index]["markdown"]:
            changes["markdown"] = run.whole
            changes["segments"] = rows.live_segments(run.whole)  # a piece a paragraph; a heading's «-» waits
        self.messages.update(index, **changes)
        if run.thinking and not self._think_timer.isActive():
            self._think_timer.start()
        elif not run.thinking:
            self._think_timer.stop()

    # ================= small commands from the view =================

    @Slot(int)
    def toggleThinking(self, index: int) -> None:
        if 0 <= index < len(self.messages.rows):
            think = self.messages.rows[index].get("thinking")
            if think:
                self.messages.update(index, thinking={**think, "open": not think.get("open")})

    @Slot(str)
    def copy(self, text: str) -> None:
        self._clipboard().setText(text)
        self.flash(tr("Скопировано"), ms=2000)

    @Slot(str)
    def openLink(self, url: str) -> None:
        if url.startswith(("http://", "https://")):
            QDesktopServices.openUrl(QUrl(url))

    @Slot(str)
    def setMode(self, mode: str) -> None:
        """Chats or projects in the main area."""
        if mode in MODES and mode != self._mode:
            self._mode = mode
            self.settings.setValue("ui/mode", mode)
            self.modeChanged.emit()
            self.sidebarWidthChanged.emit()  # each mode its own width (Д3.3)
            if mode == "chats" and (self._home_of(self.current) or self._new_home):
                self.newChat()  # «Чаты» never shows a project's session

    @Slot(str)
    def setTheme(self, mode: str) -> None:
        self.settings.setValue("ui/theme", mode)
        self.theme.setMode(mode)

    @Slot(str)
    def setMotion(self, motion: str) -> None:
        """«Настройки → Вид → Движение» (Д2.3): kept in app.ini, and the window's moves follow at once."""
        if motion in MOTIONS:
            self.settings.setValue("ui/motion", motion)
            self.theme.setMotion(motion)

    @Slot(int)
    def setGlass(self, share: int) -> None:
        """«Настройки → Вид → Прозрачность стекла» (Design.md, Д13): kept in app.ini, the glass follows at once."""
        share = glass_share(share)
        self.settings.setValue("ui/glass", share)
        self.theme.setGlass(share)

    @Slot(bool)
    def setScenes(self, on: bool) -> None:
        """«Настройки → Вид → Уютные сценки» (Д5.3): kept in app.ini; off - the plain marks in their places, at once."""
        self.settings.setValue("ui/scenes", "on" if on else "off")
        self.scenes.setShown(on)

    renderChanged = Signal()

    def use_drawing(self, drawing: graphics.Drawing, adapters: list[dict]) -> None:
        """What `python -m app` chose before the window, and from which adapters (Д6.2)."""
        self._drawing, self._adapters = drawing, list(adapters)
        self.graphics_fell = drawing.fell
        self.renderChanged.emit()

    @Property(str, notify=renderChanged)
    def renderWord(self) -> str:
        """The person's word: auto, cpu, integrated, card."""
        return graphics.asked(self.settings)

    @Property(str, notify=renderChanged)
    def renderNow(self) -> str:
        """What draws the window now, and why so when it is not plainly the person's word."""
        drawing = self._drawing
        said = tr("Сейчас рисует: {way}", way=tr(RENDER_NAMES[drawing.way]).lower())
        if drawing.adapter:
            said += f" ({drawing.adapter})"
        if drawing.reason in RENDER_WHY:
            said += " — " + tr(RENDER_WHY[drawing.reason])
        return said

    @Property(list, notify=renderChanged)
    def renderOptions(self) -> list:
        """The four ways; one this computer has not - faint, saying so."""
        here = graphics.present(self._adapters)
        return [{"id": way, "name": tr(name), **({"tip": tr(RENDER_ABSENT[way])} if way in RENDER_ABSENT
                                                 and way not in here else {})}
                for way, name in RENDER_NAMES.items()]  # fmt: skip

    def keep_render(self, word: str) -> bool:
        """The word kept in app.ini (a fallen way is tried again, Д6.3); whether this run draws otherwise."""
        self.settings.setValue(graphics.SETTING, word)
        graphics.chosen_again(self.settings)
        self.settings.sync()
        self.renderChanged.emit()
        target = graphics.decide(word, self._adapters)
        return (target.way, target.index) != (self._drawing.way, self._drawing.index)

    @Slot(str)
    def setRender(self, word: str) -> None:
        """«Настройки → Вид → Отрисовка» (Д6.4): kept; drawn otherwise - the window opens again (as for a language,
        10.5), the hub, its chats and agents go on. A way this computer has not is not kept: the window says so."""
        if word not in RENDER_NAMES:
            return
        if word in RENDER_ABSENT and word not in graphics.present(self._adapters):
            self.flash(tr(RENDER_ABSENT[word]))
            return
        if self.keep_render(word):
            self.restartRequested.emit()

    @Property(str, constant=True)
    def language(self) -> str:
        return i18n.language()

    @Property(list, constant=True)
    def languages(self) -> list:
        """Each in its own words: Русский, English."""
        return [{"id": code, "name": name} for code, name in i18n.LANGUAGES.items()]

    @Slot(str)
    def setLanguage(self, code: str) -> None:
        """Another language (10.5): kept, told to the hub, and the window opens again in it - its texts are made as
        it starts. The hub, its chats and agents go on (D2)."""
        if code == i18n.language() or code not in i18n.LANGUAGES:
            return
        self.settings.setValue(LANGUAGE_KEY, code)
        self.settings.sync()
        if self.client is not None:
            try:
                # now, not in the background: the window goes next - and a moment only: a hub that does not answer
                # held the whole window for the client's 30 s (the settings' audit, Н20)
                self.client.set_language(code, timeout=LANGUAGE_WAIT_S)
            except HubError as exc:
                log.warning("the hub was not told the language (it hears it on the next connect): %s", exc)
        self.restartRequested.emit()

    def _restyle(self) -> None:
        """A theme switch: the messages' HTML carries the old colours. Each row is rendered again once it is in sight
        (the chat view asks: `restyleRow`) - those on screen and near it at once, the others as the scroll comes to
        them: all at once, 1000 messages held the window 0.66 s (24.3)."""
        for row in self.messages.rows:
            row["stale"] = True  # not a role: nothing in the window changes yet
        # its own signal, not the theme's: QML's handlers of that one ran before this slot
        self.restyling.emit()

    @Slot(int)
    def restyleRow(self, index: int) -> None:
        """A row in sight (ChatView.qml): rendered again if a theme switch left it with the old colours."""
        if 0 <= index < len(self.messages.rows) and self.messages.rows[index].get("stale"):
            self.messages.update(index, **{**rows.restyled(self.messages.rows[index]), "stale": False})

    # ================= flash messages =================

    def flash(self, text: str, *, error: bool = False, ms: int = FLASH_MS) -> None:
        self._set_flash(text, error)
        self._flash_timer.start(ms)

    def _set_flash(self, text: str, error: bool = False) -> None:
        self._flash, self._flash_error = text, error
        self.flashChanged.emit()

    @Slot(str)
    def notice(self, text: str) -> None:
        self.flash(text)

    @Slot(str)
    def show_error(self, message: str) -> None:
        """An error's flash: a hub's refusal in it in plain words (DirectorIssues 193б: «llama-swap не принял правку
        (…) — конфиг возвращён» stood in it whole); the log keeps it whole, for whoever helps."""
        log.warning("%s", message)
        self.flash(plain(message), error=True, ms=10000)

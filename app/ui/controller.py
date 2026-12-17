"""The window's logic for the QML view: talks to the hub, keeps what the view shows, takes the view's commands.

Everything goes through the hub (D2, D31): REST calls run off the GUI thread (Background), answers stream in as
events (EventThread). Streamed deltas are kept for every chat, so switching chats mid-answer loses nothing.
"""

from __future__ import annotations

import json
import logging
import math
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from PySide6.QtCore import Property, QObject, QSettings, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication

from common import i18n
from common.i18n import N_, tr
from common.paths import DataPaths
from common.plain_errors import plain

from .. import presenter
from ..events import EventThread
from ..hub_client import HubClient, HubError, connect, wanted_port
from ..tasks import Background
from . import commands, graphics, rows
from .activity import Activity
from .agent_keys_view import AgentKeys
from .agents import Agents
from .approvals import Approvals, PaneCard
from .audio_view import AudioView
from .autonomy import AgentRuns, AutonomyView
from .batch_view import BatchesView
from .canvas_view import CanvasView
from .chat_folder import ChatFolder
from .chat_pane import CHAT_TURNS, NEW_CHAT, PICTURE_SUFFIXES, ChatPane, LiveRun
from .check_view import CheckView
from .composer import Mentions
from .computer_view import ComputerView
from .connections import Connections
from .connectors_view import ConnectorsView
from .council_view import CouncilView
from .dub_view import DubView
from .editor import EditorView
from .enhance_view import EnhanceView
from .feed import Feed
from .film_view import FilmView
from .goal_view import GoalView
from .gpu_view import GpuView
from .history_view import HistoryView
from .install_view import InstallView
from .knowledge_view import KnowledgeView
from .link_files import LinkFiles
from .mail_view import MailView
from .mcp_view import McpView
from .memory_view import MemoryView
from .mic import Mic
from .model_setup import ModelSetup
from .models import CHAT_ROLES, RowModel
from .overlay import Overlay
from .own_voices_view import OwnVoicesView
from .pane_group import MAX_PANES, NO_MORE_PANES, PaneGroup
from .personas_view import PersonasView
from .programs import Programs
from .projects import ProjectList, Projects
from .prompts_view import PromptsView
from .proving_view import ProvingView
from .reader import Readers
from .release_view import ReleaseView
from .research_view import ResearchView
from .sandbox_view import SandboxView
from .scenarios_view import ScenariosView
from .scenes import Scenes
from .schedule_view import ScheduleForm, SchedulesView
from .setup_view import SetupView
from .speech_view import SpeechView
from .study_view import StudyView
from .subscriptions import Subscriptions
from .tasks_view import TasksView
from .terminals import Terminals
from .theme import MOTIONS, Theme, glass_share
from .transcripts_view import TranscriptsView
from .transfer_view import TransferView
from .translate_view import TranslateView
from .translator import LANGUAGE_KEY
from .visual_view import VisualJobs, VisualView
from .voice_view import VoiceView

log = logging.getLogger("app.ui")

ANTHROPIC_KEY = "anthropic_api_key"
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
DRAFT_SAVE_MS = 700  # typing is saved this long after the last key
NOT_CONNECTED = N_("Хаб ещё не подключён")
LANGUAGE_WAIT_S = 3.0  # the language switch tells the hub on the window's thread: this long at most (Н20)
HUB_STATES = {
    "connecting": N_("подключение…"),
    "up": N_("подключён"),
    "lost": N_("нет связи, переподключение…"),
    "down": N_("недоступен"),
    "stopped": N_("остановлен"),
}


# the sidebar: as it was, and how far it may go - no narrower than its four tabs with their names (Design.md, Д3.3)
SIDEBAR_WIDTH, SIDEBAR_MIN, SIDEBAR_MAX = 264, 232, 560  # «Проекты» in bold: 49 points
# a mode whose sidebar holds more (Design.md, Д4.1): its usual width and its narrowest - the Studio's form, as wide as
# it was beside the navigator (320, and 280 in a narrow Studio)
MODE_SIDEBAR = {"studio": (320, 280)}
PLACES_KEY = "ui/places"  # (66.3) the windows' places, their chats, their lines - back after a restart
PLACES_SAVE_MS = 1000


def _read_drafts(settings: QSettings) -> dict[str, str]:
    try:
        found = json.loads(str(settings.value(DRAFTS_KEY) or "{}"))
    except ValueError:
        return {}
    return {str(k): v for k, v in found.items() if isinstance(v, str) and v} if isinstance(found, dict) else {}


TRAY_ITEMS = ("projects", "model", "quiet", "gpu")  # the tray menu's optional items (43.7)


class Controller(QObject):
    chatsChanged = Signal()
    # everyone's: the models offered, the roles, the limits (a place's own chat and model: `ChatPane`, 66.1)
    modelChanged = Signal()
    busyChanged = Signal()  # the chats that answer, the messages on their way to the hub
    hubChanged = Signal()
    noticed = Signal(str, str)  # the hub moved off its port: a notice outside the window too (the tray, 43.9)
    statusChanged = Signal()
    subscriptionChanged = Signal()  # Claude Code's subscription limits (20.3)
    sessionChanged = Signal()
    flashChanged = Signal()
    questionChanged = Signal()
    budgetsChanged = Signal()
    keyChanged = Signal()
    autostartChanged = Signal()
    modeChanged = Signal()
    projectChatChanged = Signal()  # «Проекты»: the project's sessions, and whether one is open in the main area
    projectChatsHeightChanged = Signal()  # the line over «Чаты проекта», dragged
    sidebarWidthChanged = Signal()  # the sidebar's right edge, dragged
    trayChanged = Signal()  # the tray: there or not, what the cross does, «Выход» going on (43.2)
    retentionChanged = Signal()  # how long and how much the hub keeps (D30)
    localOnlyChanged = Signal()  # (67.0б) «Только локальные модели», as the hub has it
    doingChanged = Signal()  # «Очистить старое сейчас», «Перезапустить llama-swap» on their way (Н51, Н10)
    claudeCodeChanged = Signal()
    statsChanged = Signal()
    uiRequested = Signal(str)  # the view should open something: "models", "budgets", "settings", "rename", ...
    budgetError = Signal(str)  # the hub refused a budget (e.g. a warning above the limit)
    restartRequested = Signal()  # another language: the window opens again in it (10.5)
    paneChanged = Signal()  # (66.1) another place is the active one
    panesChanged = Signal()  # (66.2) a place opened beside the others, or closed
    goalNoticed = Signal(str, str)  # (66.2) a goal met, waiting, at its limit - in any place: for the notifier
    # (66.3) a chat's own window: opened (its group of places, made with one), closing (its places are gone), to come
    # forward (a chat open there was clicked in the list, its notice clicked)
    windowOpened = Signal(QObject)
    windowClosing = Signal(QObject)
    windowRaised = Signal(QObject)
    uiOpened = Signal()  # the view asked for a sheet (openUi): from a chat's own window the main one comes with it
    areasChanged = Signal()  # (66.5) what the main window's areas show: an agent, a Studio, a project among them
    projectsMoved = Signal()  # (66.7) the place whose project the window serves (`projects`) is another
    studioMoved = Signal()  # (66.8) the place whose Studio the window serves (`visual_view`) is another

    def __init__(self, paths: DataPaths, settings: QSettings, theme: Theme, parent: QObject | None = None):
        super().__init__(parent)
        self.paths = paths
        self.settings = settings
        self.theme = theme
        # the scenes' one clock (Design.md, Д5.2) and the person's «Уютные сценки» (Д5.3)
        shown = str(settings.value("ui/scenes", "on")).strip().lower() not in ("off", "false")  # a file's word too
        self.scenes = Scenes(shown=shown, parent=self)
        self.mic = Mic(self)  # (68.3) the window's one microphone: one dictation at a time, whichever place asks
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
        self.session = presenter.Session()
        self.totals: dict[str, Any] | None = None
        self.budgets: list[dict[str, Any]] = []
        self._key_set = False
        self._autostart: dict[str, Any] = {}
        self._retention: dict[str, Any] = {}
        self.local_only = False  # (67.0б) the hub's «Только локальные модели»: the pickers show the cloud as off
        self._doing: set[str] = set()  # "prune", "restart": asked of the hub, not answered (Н51, Н10)
        self._status = rows.status_parts(None)
        self._battery_said = False  # (63.4е) the hint of a laptop on its battery: once each time it is unplugged
        self._limits: list[dict[str, Any]] = []  # Claude Code's subscription limits, as it last told them (20.3)
        self._hub_state = "connecting"
        self._flash = ""
        self._flash_error = False
        self._link: bool | None = None  # events connection: never up yet / up / lost
        self._model_names: dict[str, str] = {}  # every model's name seen so far: one not offered is named by it too
        self._roles_read = False  # what a new chat begins with is not known before
        mode = str(settings.value("ui/mode", "chats"))
        start_mode = mode if mode in MODES else "chats"  # (66.5) the first place shows it - the window's mode
        self._flash_timer = self._timer(FLASH_MS, lambda: self._set_flash(""), single=True)
        self._drafts = _read_drafts(settings)  # chat id (NEW_CHAT for one not made yet) -> its unsent text
        self._drafts_timer = self._timer(DRAFT_SAVE_MS, self._save_drafts, single=True)
        # (Ч11) the chats a message is on its way to the hub from, by the drafts' keys - NEW_CHAT: the chat is being
        # made, for its first message or for `ensure_chat`; and those who wait for that chat: (done, failed), by its key
        self._sending: set[str] = set()
        self._chat_waiters: dict[str, list[tuple[Callable[[str], None], Callable[[Exception], None]]]] = {}
        # (step О2 а) the chats' turns ended so far, and each chat's last end by that count: a message whose turn ended
        # before the hub's answer to its POST came does not make the chat busy again
        self._ends = 0
        self._ended_at: dict[str, int] = {}
        self._over: set[str] = set()  # chats whose last turn the window saw end (Ч58)
        # (step О2 в) the files of a message that did not go out, by the drafts' keys: back when their chat is opened
        self._held_files: dict[str, list[dict[str, Any]]] = {}
        # (66.7) the list of projects - everyone's; each place's open project is its `project` (`_project_parts`)
        self.project_list = ProjectList(self)
        self.terminals = Terminals(self)
        self.feed = Feed(self)
        self._front: tuple[Projects | None, str] = (None, "")  # the place's project the window serves, and its id
        # (66.1) the places with a chat open in them, in every window - `pane` is the main window's active one: the
        # navigator, Ctrl+N, the palette and the tray are for it; (66.3) each window's own, in the order it lays them
        # out, are its group's (`PaneGroup.places`): the main window's - `main`, a chat's own window's - in `windows`
        self.panes: list[ChatPane] = []
        self.main = PaneGroup(self, 0)
        self.windows: list[PaneGroup] = [self.main]
        self.main.questionChanged.connect(self.questionChanged)  # the main window's questions: App.question
        self.pane_list = self.main.model
        self._restored = False  # (66.3) the places of the last run are back: from then on they are kept
        self._studio: VisualView | None = None  # (66.8) the place's Studio the window serves, as last told
        self._places_timer = self._timer(PLACES_SAVE_MS, self.save_places, single=True)
        self.pane = self.add_pane()
        self.pane._kind = start_mode
        theme.changed.connect(self._restyle)
        for signal in (self.chatsChanged, self.modeChanged):
            signal.connect(self.projectChatChanged)
        for signal in (self.paneChanged, self.areasChanged, self.modeChanged):  # the window serves another place
            signal.connect(self._front_moved)
            signal.connect(self._studio_moved)  # (66.8) its Studio too
        # chats whose broken-off answer is written on now (Э2): its row as it was - the run's text starts with it
        self._going_on: dict[str, dict[str, Any]] = {}
        self.links = LinkFiles(self)  # the files fetched by their links: the composer's, the Studio's, a film's
        # (Ч21) the sidebar's chats and the open project's sessions, row by row: a list given to the view anew with
        # every change took it back to its top
        self.chat_list = RowModel(self, CHAT_ROLES)
        self.session_list = RowModel(self, CHAT_ROLES)
        self.chatsChanged.connect(lambda: self.chat_list.arrange(self.chats))
        self.projectChatChanged.connect(lambda: self.session_list.arrange(self.projectChats))
        # (step О3 д) which chats answer changes with `busyChanged` alone too (the hub's status, a chat's read): the dot
        self.busyChanged.connect(lambda: self.chat_list.arrange(self.chats))
        self.busyChanged.connect(lambda: self.session_list.arrange(self.projectChats))
        self.approvals = Approvals(self)
        self.approvals.changed.connect(self._mark_waiting)
        self.agents = Agents(self)  # the hub's own agents (stage 5, D16)
        self.connections = Connections(self)  # keys and tokens behind the password (D13)
        self.programs = Programs(self)  # which programs the autonomous agent may control (D43)
        self.model_setup = ModelSetup(self)  # the models' settings (stage 8, D39)
        # the Agent mode: the autonomous agent's tasks (stage 9, D40) - (66.6) everyone's; each place's own open task
        # and new task's form are its `autonomy_view` (`_agent_parts`)
        self.agent_runs = AgentRuns(self)
        self.memory_view = MemoryView(self)  # the agent's memory: facts and skills (stage 9.3)
        self.mcp_view = McpView(self)  # outside MCP servers, a section of Connections (9.5, D42)
        self.computer_view = ComputerView(self)  # the agent at the desktop: frame and «Стоп» (9.6, D41)
        self.schedules_view = SchedulesView(self)  # goals on a schedule and on events (9.7, Q23)
        for pane in self.panes:  # the first place was made before them
            self._agent_parts(pane)
        self.gpu_view = GpuView(self)  # programs on the graphics card to the integrated graphics (43.7)
        self.mail_view = MailView(self)  # the agent's mailbox, a section of Connections (9.4b, Q21)
        self.connectors_view = ConnectorsView(self)  # (76.9) the catalog of connections
        self.agent_keys = AgentKeys(self)  # the user's API keys for the agent's requests (9.4b)
        self.subscriptions = Subscriptions(self)  # ChatGPT's and Claude Code's, a section of Connections
        self.install_view = InstallView(self)  # local models from Hugging Face (10.1, D37)
        self.setup_view = SetupView(self)  # the first-run wizard (10.2)
        self.scenarios_view = ScenariosView(self)  # (70.2) the empty chat's cards: what can be done right now
        self.speech = SpeechView(self)  # (74.4) reading an answer aloud
        self.research_view = ResearchView(self)  # (77.6) «Исследование»: each chat's research
        self.batches_view = BatchesView(self)  # (79.6) «Пачка»
        self.council_view = CouncilView(self)  # (81.4) «Совет моделей»
        self.knowledge_view = KnowledgeView(self)  # (84.5) «База знаний»
        self.transcripts_view = TranscriptsView(self)  # (86.4) «Расшифровка»
        self.dub_view = DubView(self)  # (87.6) «Перевести ролик»
        self.own_voices_view = OwnVoicesView(self)  # (88.3) «Свой голос»
        self.personas_view = PersonasView(self)  # (90.5) «Персонажи»
        self.translate_view = TranslateView(self)  # (92.5) «Перевод документов»
        self.study_view = StudyView(self)  # (93.4) «Учёба»
        self.prompts_view = PromptsView(self)  # (94) «Запросы»: «/» in the input, the palette, the overlay
        self.release_view = ReleaseView(self)  # AFO's own updates (10.4d)
        self.check_view = CheckView(self)  # «Проверить систему» and the logs for support (10.6)
        self.transfer_view = TransferView(self)  # all the settings into a file and back (D46, 13.10)
        self.editor = EditorView(self)  # the code editor, one file at a time (D47, 14.2)
        self._tray = False  # the notification area has AFO's icon (app/ui/notify.py; not offscreen)
        self._quitting = False  # «Выход» in the tray goes on: the window closes for good (43.2)
        self.editor.closeCancelled.connect(lambda: self.set_quitting(False))  # the person kept the window
        self.readers = Readers(self)  # the viewer's text and its colours (24.1)
        self.history_view = HistoryView(self)  # «История файла»: a project file's versions (stage 26)
        # «Нарисовать»: pictures (29.5, D55) - (66.8) the models and the jobs every Studio shares; each place its own
        # form and canvas (`_studio_parts`), and the window serves one of them (`visual_view`)
        self.visual_jobs = VisualJobs(self)
        for pane in self.panes:  # the first place was made before it
            self._studio_parts(pane)
        self.film_view = FilmView(self)  # «Режиссёр» in the Studio: a film of scenes (50.9)
        self.audio_view = AudioView(self)  # «Аудио» in the Studio: pieces of sound of their own (portion 5)
        self.voice_view = VoiceView(self)  # (68.6) Settings → «Голос»: the dictation's language, own words
        self.overlay = Overlay(self)  # (67.4) the small window over any program: a question asked once
        self.enhance_view = EnhanceView(self)  # «Улучшить ролик»: a video of the Studio's or a film's (54.6)
        for parts in (self.enhance_view.partsChanged, self.film_view.partsChanged):  # their downloads in «Установки»
            parts.connect(self.install_view.partsChanged)
        self.setup_view.openRequested.connect(lambda: self.uiRequested.emit("setup-first-run"))
        self.setup_view.modelsRequested.connect(lambda: self.uiRequested.emit("setup-first-model"))  # 39.3
        self.proving_view = ProvingView(self)  # the proving ground and the models' exam (D45, 12.2)
        self.paneChanged.connect(self.proving_view.changed)  # «пробует …»: the active place's chat's model
        for pane in self.panes:
            pane.modelChanged.connect(self.proving_view.changed)
        self._claude_code: dict[str, Any] = {}  # is the user's Claude Code CLI there (stage 4, D8)
        self._stats: dict[str, Any] = {}  # what the hub learnt about its models and spending (stage 6, D11, D12)
        self._priority = str(settings.value("chat/priority", "balanced"))
        self.activity = Activity(self)  # the title bar's capsule (Design.md, Д3.2): it listens to the views above

    def _timer(self, interval: int, slot, *, single: bool = False) -> QTimer:
        timer = QTimer(self)
        timer.setInterval(interval)
        timer.setSingleShot(single)
        timer.timeout.connect(slot)
        return timer

    # ================= the places with a chat open in them (66.1) =================

    def add_pane(self, at: int | None = None, group: PaneGroup | None = None) -> ChatPane:
        """Another place for a chat in `group`'s window (the main one by default), at `at` in its order (the end by
        default): a new chat in it, by the smallest number no other place has - a number that comes back brings back
        the new chat's draft it had (`ChatPane.index`)."""
        group = group or self.main
        taken = {p.index for p in self.panes}
        pane = ChatPane(self, next(n for n in range(len(self.panes) + 1) if n not in taken))
        pane.group = group  # (66.3) the window it stands in, for its life
        pane.currentChanged.connect(self.projectChatChanged)
        pane.approval_card = PaneCard(pane)  # (66.2) its chat's approval card, over its own conversation
        pane.project = Projects(self, pane)  # (66.7) its open project: the tree, the file, the search, the card
        pane.project.projectChanged.connect(self.projectChatChanged)
        pane.project.projectChanged.connect(lambda: self._project_switched(pane))
        pane.project.projectChanged.connect(self._front_moved)
        # its own views of its chat - read through the controller (`goal_view`…) they are the active place's
        pane.mentions = Mentions(self, pane)  # the input's @project and @file
        pane.sandbox_view = SandboxView(self, pane)  # «Песочница»: a chat's changes in its worktree (D17, 9.4b)
        pane.chat_folder = ChatFolder(self, pane)  # Claude Code's folder in a chat with no project (31.7)
        pane.goal_view = GoalView(self, pane)  # a chat's goal: its bar, its contract card, steering (D44, 11.3)
        pane.tasks_view = TasksView(self, pane)  # a coordinator's board: its tasks, live (16.4, D50)
        pane.canvas_view = CanvasView(self, pane)  # (72.3) its chat's canvas: the document beside the talk
        pane.currentIdChanged.connect(pane.canvas_view.load)  # another chat, or a new one's id at its first message
        pane.contextChanged.connect(pane.sandbox_view.load)  # another chat, or its mode changed
        for view in (pane.goal_view, pane.chat_folder, pane.tasks_view):
            pane.currentChanged.connect(view.load)
        pane.modelChanged.connect(pane.goal_view.editorChanged)  # the card names the model, its price; Claude Code
        pane.goal_view.noticed.connect(self.goalNoticed)
        if hasattr(self, "proving_view"):  # the first is made before it
            pane.modelChanged.connect(self.proving_view.changed)
        if hasattr(self, "schedules_view"):  # (66.6) its agent: the first's is made once the tasks' views are
            self._agent_parts(pane)
        if hasattr(self, "visual_jobs"):  # (66.8) its Studio: the first's is made once the Studio's jobs are
            self._studio_parts(pane)
        self.panes.append(pane)
        group.places.insert(len(group.places) if at is None else max(0, min(at, len(group.places))), pane)
        if group.active is None:
            group.active = pane
        if len(self.panes) > 1:  # the first is made with the window: the models and the roles are not read yet
            pane._new_chat("")
        pane.currentChanged.connect(self.places_changed)
        self._arrange_panes(group)
        self.places_changed()
        return pane

    def _agent_parts(self, pane: ChatPane) -> None:
        """(66.6) A place's agent: the task open in its area or its new task's form, and that form's «Когда»."""
        pane.autonomy_view = AutonomyView(self, pane)
        pane.schedule_form = ScheduleForm(self, pane)
        pane.autonomy_view.selectionChanged.connect(self.approvals._refresh)  # its approvals card follows the task
        pane.autonomy_view.selectionChanged.connect(self.places_changed)  # its task comes back after a restart

    def _studio_parts(self, pane: ChatPane) -> None:
        """(66.8) A place's Studio: its form and its canvas - «Режиссёр» or by hand, its description, its job."""
        pane.visual_view = VisualView(self, pane)

    @property
    def visual_view(self) -> VisualView:
        """The Studio the window serves (66.8): the active area's - or, the active area showing no Studio, the first
        area of the main window that shows it; with none, the active area's own, which it shows once «Студия» is
        chosen. A chat's «Нарисовать» and its picture's «Нарисовать по ней» go to it, «Режиссёр» opens a job in it."""
        shown = next((p for p in self.main.places if p._kind == "studio"), self.pane)
        return (self.pane if self.pane._kind == "studio" else shown).visual_view

    def _studio_moved(self) -> None:
        """The window may serve another place's Studio now: the window's own `Visual` is that one (QuickApp)."""
        if not hasattr(self, "visual_jobs"):
            return
        served = self.visual_view
        if served is not self._studio:
            self._studio = served
            self.studioMoved.emit()

    @property
    def autonomy_view(self) -> AutonomyView:
        """The agent the window serves (66.6): the active area's - or, the active area showing no agent, the first area
        of the main window that shows it; with none, the active area's own form, which it shows once «Агент» is
        chosen."""
        shown = next((p for p in self.main.places if p._kind == "agent"), self.pane)
        return (self.pane if self.pane._kind == "agent" else shown).autonomy_view

    @property
    def projects(self) -> Projects:
        """The open project the window serves (66.7): the active area's - or, the active area showing no project, the
        first area of the main window in «Проекты»; with none, the active area's own, which it shows once «Проекты» is
        chosen. The navigator, the title, the terminals' panel and the feed are for it."""
        shown = next((p for p in self.main.places if p._kind == "projects"), self.pane)
        return (self.pane if self.pane._kind == "projects" else shown).project

    @Property(QObject, notify=projectsMoved)
    def servedProjects(self) -> Projects:
        """(66.7) For QML: the place's project the window serves - the terminals' panel stands in its area."""
        return self.projects

    def _front_moved(self) -> None:
        """The window may serve another place's project now: the terminals and the feed follow its project."""
        if not hasattr(self, "terminals"):
            return
        front = self.projects
        pid = front.currentId
        if front is not self._front[0]:
            self._front = (front, self._front[1])
            self.projectsMoved.emit()
        if pid != self._front[1]:
            self._front = (front, pid)
            self.terminals.set_project(pid)
            self.feed.set_project(pid)
        if hasattr(self, "editor"):  # the tab shown is the active area's
            self.editor.follow(front)

    def show_project(self, project_id: str) -> None:
        """(66.7) The project in «Проекты»: the area that shows it (the active one first), else the window's area of
        «Проекты» (`_area_for`), which opens it."""
        places = (self.pane, *self.main.places)
        shown = [p for p in places if p._kind == "projects" and p.project.currentId == project_id]
        if shown:
            self.set_pane(shown[0])
            return
        self._area_for("projects")
        if self.pane.project.currentId != project_id:
            self.pane.project.openProject(project_id)

    @property
    def schedule_form(self) -> ScheduleForm:
        """That agent's new task's «Когда» (66.6)."""
        return self.autonomy_view.pane.schedule_form

    def place_of_task(self, run_id: str) -> ChatPane | None:
        """The area of the main window that shows the agent's task - one at most (66.6), as a chat is open in one."""
        if not run_id:
            return None
        return next((p for p in self.main.places if p._kind == "agent" and p.autonomy_view.selected() == run_id), None)

    def open_task(self, run_id: str) -> None:
        """An agent's task shown: where it is open already, else in the window's area of the agent (`_area_for`)."""
        there = self.place_of_task(run_id)
        if there is not None:
            self.show_place(there)
            return
        self._area_for("agent")
        self.pane.autonomy_view.select(run_id)

    @Slot(str)
    def openTaskBeside(self, run_id: str) -> None:
        """(66.6) Alt+click on a task in the list: in an area of the agent right of the active one - or, open in an
        area already, that one is the active one."""
        there = self.place_of_task(run_id)
        if there is not None:
            self.show_place(there)
        elif run_id:
            self._agent_beside(run_id)

    @Slot(str)
    def openProjectBeside(self, project_id: str) -> None:
        """(66.7) Alt+click on a project in the list, on «Проекты», Ctrl+\\ beside a project's file: the project in an
        area of «Проекты» right of the active one; one project may be open in two areas, a file beside another."""
        if len(self.main.places) >= MAX_PANES:
            self.flash(tr(NO_MORE_PANES))
            return
        pane = self.add_pane(self.main.places.index(self.pane) + 1)
        if project_id:
            pane.project.openProject(project_id)
        pane._kind = "projects"
        pane.kindChanged.emit()
        if not project_id:
            pane.project.open_last()
        self.set_pane(pane)
        self.areasChanged.emit()

    def _agent_beside(self, run_id: str = "") -> None:
        """A new area of the agent right of the active one: the task `run_id`, or a new task's form."""
        if len(self.main.places) >= MAX_PANES:
            self.flash(tr(NO_MORE_PANES))
            return
        pane = self.add_pane(self.main.places.index(self.pane) + 1)
        pane._kind = "agent"
        pane.kindChanged.emit()
        if run_id:
            pane.autonomy_view.select(run_id)
        else:
            pane.autonomy_view.newTask()
        self.set_pane(pane)
        self.areasChanged.emit()

    def close_pane(self, pane: ChatPane) -> None:
        """A place closed: its chat stays in the list and its answer goes on. The main window keeps its last place - it
        shows one at least; a chat's own window goes with its last one. The one beside it is the active one then, if
        it was."""
        if pane not in self.panes:
            return
        group = pane.group
        if len(group.places) < 2:
            if not group.main:
                self.close_window(group)
            return
        at = group.places.index(pane)
        pane.close()
        self.editor.release(pane.project)  # (66.7) the tab it showed waits for a place that goes to its file
        group.places.remove(pane)
        self.panes.remove(pane)
        if group.active is pane:
            self.set_pane(group.places[max(0, at - 1)])
        self._arrange_panes(group)  # its view goes before it: nothing of the window reads a place deleted
        pane.deleteLater()
        self.places_changed()

    def _arrange_panes(self, group: PaneGroup | None = None) -> None:
        (group or self.main).arrange()
        self.panesChanged.emit()
        self.areasChanged.emit()
        if hasattr(self, "visual_jobs"):  # (66.5) the Studio alone or beside another: the navigator's width
            self.sidebarWidthChanged.emit()
        if hasattr(self, "approvals"):  # each place's card: a place came with its chat
            self.approvals._refresh()

    def set_pane(self, pane: ChatPane) -> None:
        """The active place of its window: the one pressed last - the main window's is the one the navigator, Ctrl+N
        and the palette are for."""
        if pane not in self.panes:
            return
        group = pane.group
        if group.active is not pane:
            group.active = pane
            group.activeChanged.emit()
            self.places_changed()
        if group.main and pane is not self.pane:
            kind = self.pane._kind
            self.pane = pane
            self.paneChanged.emit()
            self.projectChatChanged.emit()
            if pane._kind != kind:  # (66.5) the window's mode is the active area's: the navigator follows it
                self._mode_moved()

    def show_place(self, pane: ChatPane) -> None:
        """The place active - and its window forward, a chat's own one (66.3)."""
        self.set_pane(pane)
        if not pane.group.main:
            self.windowRaised.emit(pane.group)

    # ---------- (66.2) chats side by side ----------

    @Property(QObject, constant=True)
    def paneModel(self) -> RowModel:
        return self.pane_list

    @Property(int, notify=panesChanged)
    def paneCount(self) -> int:
        return len(self.main.places)

    @Property(int, constant=True)
    def paneLimit(self) -> int:
        return MAX_PANES

    @Slot(QObject)
    def activatePane(self, pane: QObject) -> None:
        """A press or the keyboard in a place: the navigator, Ctrl+N, the model's menu are for it now."""
        if isinstance(pane, ChatPane):
            self.set_pane(pane)

    def _beside(self, conversation_id: str, at: int) -> None:
        """The chat in a new place of the main window at `at` - or, open somewhere already, that place active (one
        chat, one place)."""
        there = self.pane_of(conversation_id)
        if there is not None:
            self.show_place(there)
            return
        if len(self.main.places) >= MAX_PANES:
            self.flash(tr(NO_MORE_PANES))
            return
        pane = self.add_pane(at)
        home = self._home_of(conversation_id)  # (66.5) a project's session stands in an area of «Проекты»
        if home:  # (66.7) of its own project - before it shows the session: another project shows its overview
            pane.project.openProject(home)
        pane._kind, pane._project_chat = ("projects", True) if home else ("chats", False)
        self.set_pane(pane)
        pane._show_chat(conversation_id)
        self.projectChatChanged.emit()

    @Slot(str)
    def openBeside(self, conversation_id: str) -> None:
        """Alt+click on a chat, «Открыть рядом»: right of the active place."""
        if conversation_id:
            self._beside(conversation_id, self.main.places.index(self.pane) + 1)

    @Slot(str, QObject, bool)
    def dropChat(self, conversation_id: str, pane: QObject, before: bool) -> None:
        """A chat dragged from the list onto a place's half: a new place on that side of it. With no room for one
        more, the chat opens in that place."""
        if not conversation_id or pane not in self.main.places:
            return
        if self.pane_of(conversation_id) is None and len(self.main.places) >= MAX_PANES:
            self.set_pane(pane)
            self.openChat(conversation_id)
            return
        self._beside(conversation_id, self.main.places.index(pane) + (0 if before else 1))

    @Slot()
    def splitPane(self) -> None:
        """Ctrl+\\ in the main window."""
        self.split_in(self.main)

    def split_in(self, group: PaneGroup) -> None:
        """Ctrl+\\: a new chat right of the window's active place - a new session of a project where one is open: in
        the main window's «Проекты», of its project; in a chat's own window, of the session's project. (66.6) In the
        Agent mode - a new task's form beside; (66.8) in the Studio - another Studio beside."""
        if group.main and self._mode == "agent":  # (66.6) another task beside: a new task's form
            self._agent_beside()
            return
        if group.main and self._mode == "studio":  # (66.8) another Studio beside: its own form and canvas
            self._studio_beside()
            return
        if group.main and self._mode == "projects" and not self.showProjectChat:  # (66.7) the project beside its file
            self.openProjectBeside(self.pane.project.currentId)
            return
        if len(group.places) >= MAX_PANES:
            self.flash(tr(NO_MORE_PANES))
            return
        active = group.active
        if group.main:
            home = self.pane.project.currentId if self.showProjectChat else ""
        else:
            home = (self._home_of(active.current) or active._new_home) if active is not None else ""
        pane = self.add_pane(group.places.index(active) + 1 if active in group.places else None, group)
        if home:
            pane._new_chat(home)
            if group.main:
                pane._kind = "projects"
                pane.project.openProject(home)  # (66.7) its area's project
        self.set_pane(pane)

    @Slot(QObject)
    def closePane(self, pane: QObject) -> None:
        """A place's «×»."""
        if isinstance(pane, ChatPane):
            self.close_pane(pane)

    @Slot()
    def closeActivePane(self) -> None:
        """Ctrl+W: the active place, while another is open beside it."""
        self.close_pane(self.pane)

    def pane_of(self, conversation_id: str | None) -> ChatPane | None:
        """The place the chat is open in, in any window - one at most (a chat not made yet is open in none)."""
        if not conversation_id:
            return None
        return next((p for p in self.panes if p.current == conversation_id), None)

    @Property(QObject, notify=paneChanged)
    def activePane(self) -> ChatPane:
        return self.pane

    # ---------- (66.5) the modes side by side ----------

    @property
    def _mode(self) -> str:
        """The window's mode: what its active area shows (66.5)."""
        return self.pane._kind

    def _mode_moved(self) -> None:
        self.settings.setValue("ui/mode", self._mode)
        self.modeChanged.emit()
        self.sidebarWidthChanged.emit()  # each mode its own width (Д3.3)

    def _set_kind(self, pane: ChatPane, kind: str) -> None:
        """What `pane`'s area shows - its chat is kept for when it shows chats again."""
        if pane._kind == kind:
            return
        view = pane.autonomy_view  # (66.6) its task kept, unless it is open in another area since: a new one's form
        if kind == "agent" and self.place_of_task(view.selected()) not in (None, pane):
            view.newTask()
        pane._kind = kind
        # (66.6) its card is what it shows now before its area shows it: the agent's card, made with the area, showed
        # the chat's request a moment - and the task's form stood under its room till it faded
        self.approvals._refresh()
        pane.kindChanged.emit()
        if pane is self.pane:
            self._mode_moved()
        self.areasChanged.emit()
        self.projectChatChanged.emit()
        if kind == "studio":
            self.load_studio()
        if kind == "projects":  # (66.7) its own project - none yet: the one chosen last
            pane.project.open_last()
        self.places_changed()

    def _area_for(self, mode: str) -> None:
        """The main window shows `mode` in its active area: an area beside that shows it already becomes the active
        one; else the active area shows it - as with one area, its chat kept."""
        if self._mode == mode:
            return
        other = next((p for p in self.main.places if p is not self.pane and p._kind == mode), None)
        if other is not None:
            self.set_pane(other)
        else:
            self._set_kind(self.pane, mode)

    def shown(self, mode: str) -> bool:
        """An area of the main window shows `mode` - the agent's task, the Studio."""
        return any(p._kind == mode for p in self.main.places)

    @Property(bool, notify=areasChanged)
    def agentShown(self) -> bool:
        return self.shown("agent")

    @Slot(str)
    def openModeBeside(self, mode: str) -> None:
        """Alt+click on a mode's tab: what it shows, in an area beside the active one - shown in an area already, that
        one is the active one. «Чаты» - a new chat beside; «Проекты» - the project's overview; (66.6) «Агент» - a new
        task's form beside, another task side by side; (66.8) «Студия» - another Studio beside."""
        if mode not in MODES:
            return
        if mode == "agent":
            self._agent_beside()
            return
        if mode == "studio":
            self._studio_beside()
            return
        if mode == "projects":  # (66.7) another area of «Проекты»: the project the window serves, another file of it
            self.openProjectBeside(self.projects.currentId)
            return
        if len(self.main.places) >= MAX_PANES:
            self.flash(tr(NO_MORE_PANES))
            return
        pane = self.add_pane(self.main.places.index(self.pane) + 1)
        pane._kind = mode
        pane.kindChanged.emit()
        self.set_pane(pane)
        self.areasChanged.emit()

    def _studio_beside(self) -> None:
        """(66.8) A new area of the Studio right of the active one: its own form, by hand, and an empty canvas - two
        pictures or videos side by side; the queue, the models and «Последние» are every Studio's."""
        if len(self.main.places) >= MAX_PANES:
            self.flash(tr(NO_MORE_PANES))
            return
        pane = self.add_pane(self.main.places.index(self.pane) + 1)
        pane._kind = "studio"
        pane.kindChanged.emit()
        self.set_pane(pane)
        self.areasChanged.emit()
        self.load_studio()

    # ---------- (66.3) a chat's own window ----------

    @Slot(str)
    def openApart(self, conversation_id: str) -> None:
        """Ctrl+click on a chat, «Открыть в новом окне»: the chat in a window of its own. Open in such a window
        already - that one comes forward; open in the main window - it leaves it (one chat, one place): its area
        closes, or, the main window's last, shows a new chat."""
        if not conversation_id:
            return
        there = self.pane_of(conversation_id)
        if there is not None and not there.group.main:
            self.show_place(there)
            return
        if there is not None:
            if len(self.main.places) > 1:
                self.close_pane(there)
            else:
                there._new_chat("")
        self.open_window().places[0]._show_chat(conversation_id)

    @Slot()
    def newWindow(self) -> None:
        """Ctrl+Shift+N: a new chat in a window of its own."""
        self.open_window()

    @Slot(QObject)
    def closeWindow(self, group: QObject) -> None:
        """A chat's own window's cross, Alt+F4."""
        if isinstance(group, PaneGroup):
            self.close_window(group)

    def open_window(self, state: dict[str, Any] | None = None) -> PaneGroup:
        """A chat's own window, a new chat in its first place: the view makes the window (`windowOpened`) - where it
        stood, as `state` says (`PaneGroup.state`)."""
        group = PaneGroup(self, max(g.key for g in self.windows) + 1)
        if state:
            geometry = state.get("geometry")
            if isinstance(geometry, list) and len(geometry) == 4 and all(isinstance(v, int) for v in geometry):
                group.geometry = list(geometry)
            group.maximized = state.get("maximized") is True
            group._pinned = state.get("pinned") is True
        self.windows.append(group)
        self.add_pane(group=group)
        self.windowOpened.emit(group)
        self.places_changed()
        return group

    def close_window(self, group: PaneGroup) -> None:
        """A chat's own window closed - its cross, its last place's «×», Ctrl+W: its chats stay in the list and their
        answers go on; a question it shows is answered «Отмена». Its areas go, then the window, then its places."""
        if group.main or group not in self.windows:
            return
        self.windows.remove(group)
        group.drop_questions()
        places, group.places, group.active = group.places, [], None
        for pane in places:
            pane.close()
            self.panes.remove(pane)
        self._arrange_panes(group)
        self.windowClosing.emit(group)
        for pane in places:
            pane.deleteLater()
        group.deleteLater()
        self.places_changed()

    # ---------- the places between runs ----------

    def places_changed(self) -> None:
        """A window's places, chats, lines, place on the screen changed: kept a moment later - once the last run's
        are back (before that, the window's first new chat would be written over them)."""
        if self._restored:
            self._places_timer.start()

    def hold_places(self) -> None:
        """AFO quits, or opens again in another language: the places are kept as they stand now - the windows that
        close on the way out are not taken out of them."""
        self.save_places()
        self._restored = False

    def save_places(self) -> None:
        if not self._restored:
            return
        self._places_timer.stop()
        said = {"main": self.main.state(), "windows": [g.state() for g in self.windows[1:]]}
        self.settings.setValue(PLACES_KEY, json.dumps(said))

    def restore_places(self) -> None:
        """The windows' places of the last run, once the chats are listed: the main window's chats in its areas, the
        chats' own windows with theirs, the lines where they were dragged. A chat deleted since is left out, and a
        window with none of its chats left. A project's session comes back in its own window, not in the main one:
        «Проекты» shows what its project chooses."""
        if self._restored:
            return
        self._restored = True
        try:
            said = json.loads(str(self.settings.value(PLACES_KEY) or "{}"))
        except ValueError:
            said = {}
        if not isinstance(said, dict):
            return
        known = {c["id"]: bool(c.get("home_project")) for c in self.conversations}
        main = said.get("main")
        if isinstance(main, dict):
            self._fill_places(self.main, main, {cid for cid, session in known.items() if not session})
        for state in said.get("windows") or []:
            if isinstance(state, dict) and self._kept_chats(state, set(known)):
                self._fill_places(self.open_window(state), state, set(known))
        self.places_changed()

    @staticmethod
    def _kept_chats(state: dict[str, Any], known: set[str]) -> list[str]:
        """The chats of a window's state that are still there - "" a new one -, as many as fit."""
        chats = [c for c in state.get("chats") or [] if isinstance(c, str) and (not c or c in known)]
        return chats[:MAX_PANES]

    def _fill_places(self, group: PaneGroup, state: dict[str, Any], known: set[str]) -> None:
        """(66.5) The main window's areas come back with what they showed - one of each mode beside the chats; one
        that showed the project, the agent or the Studio keeps its chat if it is still there. A state of before 66.5
        says no modes: the first area keeps the one the window started in. (66.6) The agent's areas - as many as there
        were, each with its task; (66.7) the project's, each with its project; (66.8) the Studio's, each with a form
        of its own, by hand."""
        chats, kinds = state.get("chats") or [], state.get("kinds")

        def said(name: str, at: int) -> str:
            values = state.get(name)
            return values[at] if isinstance(values, list) and at < len(values) and isinstance(values[at], str) else ""

        entries: list[tuple[str, str | None, str]] = []  # (chat, mode, its task or project)
        for at, cid in enumerate(chats):
            if not isinstance(cid, str):
                continue
            kind = kinds[at] if isinstance(kinds, list) and at < len(kinds) and kinds[at] in MODES else None
            if group.main and kind not in (None, "chats"):  # (66.6-66.8) the agent's, the project's, the Studio's -
                # as many as there were, each with its task or its project
                what = said("tasks", at) if kind == "agent" else said("projects", at) if kind == "projects" else ""
                entries.append((cid if cid in known else "", kind, what))
            elif not cid or cid in known:
                entries.append((cid, kind if group.main else None, ""))
        entries = entries[:MAX_PANES]
        for at, (cid, kind, what) in enumerate(entries):
            pane = group.places[at] if at < len(group.places) else self.add_pane(group=group)
            if cid and self.pane_of(cid) is None:
                pane._show_chat(cid)
            if kind is not None and kind != pane._kind:
                pane._kind = kind
                self.approvals._refresh()  # its card first (`_set_kind`)
                pane.kindChanged.emit()
            if what and kind == "agent":  # once the hub's list has it, and not open in another area by then
                pane.autonomy_view.restore(what)
            elif what and kind == "projects":  # once the list of projects has it
                pane.project.restore(what)
        active = state.get("active")
        if entries and isinstance(active, int) and 0 <= active < len(group.places) and len(entries) == len(chats):
            self.set_pane(group.places[active])
        if group.main:
            self._mode_moved()
            self.areasChanged.emit()
            if self.shown("studio"):
                self.load_studio()
        for name, keep in (("shares", group._set_shares), ("splits", group._set_splits)):
            values = state.get(name)
            if isinstance(values, list) and all(isinstance(v, int | float) and 0 < v < 1 for v in values):
                keep(values)

    @property
    def goal_view(self) -> GoalView:
        return self.pane.goal_view

    @property
    def sandbox_view(self) -> SandboxView:
        return self.pane.sandbox_view

    @property
    def tasks_view(self) -> TasksView:
        return self.pane.tasks_view

    @property
    def chat_folder(self) -> ChatFolder:
        return self.pane.chat_folder

    @property
    def mentions(self) -> Mentions:
        return self.pane.mentions

    def _restyle(self) -> None:
        for pane in self.panes:
            pane._restyle()

    def _mark_waiting(self) -> None:
        for pane in self.panes:
            pane._mark_waiting()

    # ================= properties for QML =================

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

    # ---------- a project's sessions: its chats, in «Проекты» (2026-10-28, the user's word) ----------

    @Property(list, notify=projectChatChanged)
    def projectChats(self) -> list:
        pid = self.projects.currentId
        return rows.chat_rows([c for c in self.conversations if pid and c.get("home_project") == pid], self.busy,
                              self.models) if pid else []  # fmt: skip

    @Property(bool, notify=projectChatChanged)
    def showProjectChat(self) -> bool:
        """«Проекты» shows the open session (or a new one being written) instead of the project's overview."""
        return self.pane.shows == "chat" and self._mode == "projects"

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

    @property
    def _navigator(self) -> str:
        """The mode whose width the navigator has: the shown one's - (66.5) but the Studio's form stands in the
        navigator only while the Studio is alone in the window; beside another area it is in the Studio's own, and the
        navigator is as narrow as the chats'."""
        return "chats" if self._mode == "studio" and len(self.main.places) > 1 else self._mode

    @Property(int, notify=sidebarWidthChanged)
    def sidebarWidth(self) -> int:
        """The sidebar's width in the mode shown, as the user dragged its right edge (2026-10-28, the user's word) -
        each mode its own (Д3.3); kept between runs."""
        own = self.sidebar_width_of(self._navigator)
        if own is not None:
            return own
        start = self.sidebar_start()
        return max(start, MODE_SIDEBAR[self._navigator][0]) if self._navigator in MODE_SIDEBAR else start

    @Property(int, notify=sidebarWidthChanged)
    def sidebarMin(self) -> int:
        """The narrowest the sidebar goes in the mode shown (Д4.1: the Studio's form is in it)."""
        return self.sidebar_least(self._navigator)

    @Slot(int)
    def setSidebarWidth(self, width: int) -> None:
        """The mode shown; 0: the usual width back (a double click on the edge)."""
        if width:
            self.set_sidebar_width_of(self._navigator, width)
        else:
            usual = MODE_SIDEBAR.get(self._navigator, (SIDEBAR_WIDTH, SIDEBAR_MIN))[0]
            self.settings.setValue(f"ui/sidebarWidth/{self._navigator}", usual)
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
        self.pane._new_chat(pid)

    @Slot(str)
    def openProjectChat(self, conversation_id: str) -> None:
        self.pane._project_chat = True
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
        if self.pane._project_chat:
            self.pane._project_chat = False
            self.projectChatChanged.emit()

    def _project_switched(self, pane: ChatPane) -> None:
        """Another project chosen in a place: its overview, unless the open session - or the new one being written -
        is its own."""
        home = self._home_of(pane.current) if pane.current else pane._new_home
        if pane._project_chat and home != pane.project.currentId:
            pane._project_chat = False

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
        if hasattr(self.client, "auto_budget"):
            self._call(lambda: self.client.auto_budget(), self._show_auto_day, lambda _e: None)

    def _show_auto_day(self, found: dict[str, Any]) -> None:
        self._auto_day = found
        self.statsChanged.emit()

    @Property(str, notify=statsChanged)
    def autoDay(self) -> str:
        """(82.4) What «Авто» may spend a day on paid cloud models: "" - nothing paid."""
        day = (getattr(self, "_auto_day", None) or {}).get("day_usd")
        return "" if day is None else f"{day:g}"

    @Property(str, notify=statsChanged)
    def autoDayText(self) -> str:
        found = getattr(self, "_auto_day", None) or {}
        if found.get("day_usd") is None:
            return tr("«Авто» берёт только локальные модели и подписки")
        return tr("Сегодня «Авто» потратило ${spent:.4f} из ${day:g}", spent=found.get("spent_usd") or 0,
                  day=found["day_usd"])  # fmt: skip

    @Slot(str)
    def setAutoDay(self, text: str) -> None:
        text = text.strip().replace(",", ".").lstrip("$")
        try:
            value = None if not text else float(text)
        except ValueError:
            self.show_error(tr("Предел — число долларов, например 0.5"))
            return
        if value is not None and value < 0:
            self.show_error(tr("Предел — число долларов, например 0.5"))
            return
        self.call_or_fail(lambda: self.client.set_auto_budget(value), self._show_auto_day,
                          lambda e: self.show_error(tr("Не сохранено: {error}", error=e)))  # fmt: skip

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
        """The main window's question (66.3: a chat's own window shows its own - `PaneGroup.question`)."""
        return self.main.question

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

    # ---------- the model's question in this chat, the chat's rights (2026-10-28) ----------

    # ---------- Strata's refusal vector for this chat (2026-10-28) ----------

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
        self.scenarios_view.load()  # (70.2)
        self.speech.load()  # (74.8) the reader's voice
        self.prompts_view.load()  # (94.2) the saved requests: «/» in the input offers them at once
        self.load_models()
        self.release_view.load()
        self.load_conversations()
        self.refresh_status()
        self.refresh_usage()
        self.load_limits()
        self.load_secrets()
        self.project_list.load()
        self.terminals.load()
        self.approvals.load()
        self.programs.load()
        self.agent_runs.load()
        self.schedules_view.load()
        self.gpu_view.load()
        self.install_view.connected()  # an install going on: in the capsule before the sheet is opened
        self.load_studio()
        self.loadRetention()
        self.load_privacy()
        self.load_claude_code()
        self.subscriptions.load()
        self.loadAutostart()
        for pane in self.panes:
            if pane.current:
                # read anew, not opened (Ч10): `openChat` is the way to a chat - from «Проекты» it leads to «Чаты»
                pane._read_chat(pane.current)
                pane.goal_view.load()  # the same chat again is no change of it: its goal is read anew here

    def load_studio(self) -> None:
        """The Studio's models, latest jobs, pieces of sound and films, read while «Студия» is the screen shown (the
        Studio's audit, А1): its QML asks for them only when it becomes visible - a window opened on «Студия», a hub
        that came back, a model installed from the empty Studio are no such change. Another screen shown: nothing -
        the Studio reads them itself when it is opened (up to 30 pictures come with them)."""
        if self.shown("studio") and self.client is not None:
            self.visual_jobs.load()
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

    # ---------- «Только локальные модели» (67.0б) ----------

    @Property(bool, notify=localOnlyChanged)
    def localOnly(self) -> bool:
        return self.local_only

    def load_privacy(self) -> None:
        if self.client is not None:
            self._call(lambda: self.client.privacy(), self._set_privacy, lambda _e: None)

    def _set_privacy(self, found: dict[str, Any]) -> None:
        on = bool(found.get("local_only"))
        if on != self.local_only:
            self.local_only = on
            self.localOnlyChanged.emit()
            self.modelChanged.emit()  # the pickers show the cloud models off - or on again

    @Slot(bool)
    def setLocalOnly(self, on: bool) -> None:
        """The switch in «Модели»: the hub's for every request at once; the window follows the hub's answer - a
        refusal leaves the switch as it was."""
        self.localOnlyChanged.emit()  # the switch shows the state kept until the hub says otherwise

        def failed(error: Exception) -> None:
            self.show_error(tr("Не переключить «Только локальные модели»: {error}", error=error))

        self._call(lambda: self.client.set_privacy(on), self._set_privacy, failed)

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
    def openFile(self, path: str) -> None:
        """(73.4) A file in the system's program for it - Word for a .docx, the PDF reader for a .pdf."""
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
        for pane in self.panes:
            pane._reader.stop_all()  # a file read for the composer: no word of it any more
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
        for pane in self.panes:
            pane._settle_model()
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
            for pane in self.panes:
                pane.load_advice()

    def _set_models(self, models: list[dict[str, Any]]) -> None:
        self.model_list = models
        self.models = {m["id"]: m for m in models}
        self._model_names |= {m["id"]: m.get("name") or m["id"] for m in models}
        for pane in self.panes:
            pane._settle_model()
        self.modelChanged.emit()
        for pane in self.panes:
            pane.effortChanged.emit()  # the depths the model takes may be new (0.1.13)
        self.chatsChanged.emit()

    def _new_chats_model(self) -> str:
        return self.roles.get("chat") or str(self.settings.value("chat/model") or "")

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
        self.restore_places()  # (66.3) the first list: the windows' places of the last run come back

    @Slot()
    def newChat(self) -> None:
        self.pane._new_chat("")

    @Slot(str)
    def newChatAbout(self, project_id: str) -> None:
        """A new session of this project (from its overview): it stays in «Проекты» (2026-10-28, the user's word)."""
        self.show_project(project_id)  # (66.7) the area that shows it, or the window's area of «Проекты»
        self.newProjectChat()

    @Slot(str)
    def openChat(self, conversation_id: str) -> None:
        """The chat in the active place - or, open in another place already, that place becomes the active one: a
        chat is open in one place at a time (66.1). Open in a chat's own window - that window comes forward, the main
        window stays as it is (66.3)."""
        there = self.pane_of(conversation_id)
        if there is not None and not there.group.main:
            self.show_place(there)
            return
        if there is not None:
            self.set_pane(there)
        home = self._home_of(conversation_id)
        if home:  # a project's session opens in «Проекты», in its project: (66.7) the area that shows it, or (66.5) an
            self.show_project(home)  # area of «Проекты» beside - or the active one shows it
            self.pane._project_chat = True
        elif self._mode != "chats":  # an ordinary chat opened from «Проекты» (a card, the palette) - or from «Агент»,
            self._area_for("chats")  # from «Студия» (Ч47: it opened behind them, unseen): «Чаты» - an area beside
            self.pane._project_chat = False  # that shows chats, or the active one
        self.pane._show_chat(conversation_id)
        self.projectChatChanged.emit()

    @Slot(str, str)
    def renameChat(self, conversation_id: str, title: str) -> None:
        cid = conversation_id or self.pane.current
        if cid and title.strip():  # an empty title is no title: the chat would be «Новый чат» in the list (Ч20)
            self._call(lambda: self.client.rename(cid, title.strip()))

    @Slot(str)
    def askDeleteChat(self, conversation_id: str) -> None:
        cid = conversation_id or self.pane.current
        if not cid:
            return
        title = next((c["title"] for c in self.conversations if c["id"] == cid), "") or tr("Новый чат")

        def decide(yes: bool) -> None:
            if not yes:
                return

            def done(_r) -> None:
                there = self.pane_of(cid)
                if there is not None:
                    there._new_chat("")
                self._set_draft(cid, "")
                self._drop_files_of(cid)
                self.load_conversations()

            self._call(lambda: self.client.delete_conversation(cid), done)

        self._ask(tr("Удалить чат «{title}»?", title=title), tr("Расходы по нему останутся в учёте."), tr("Удалить"),
                  decide)  # fmt: skip

    @Slot(str, result=str)
    def chatTitle(self, conversation_id: str) -> str:
        cid = conversation_id or self.pane.current or ""
        return next((c["title"] for c in self.conversations if c["id"] == cid), "")

    # ---------- drafts: each chat its own, through switches and crashes (D46) ----------

    def add_to_new_session(self, project_id: str, text: str) -> None:
        """Text for the input of the project's next new session (the editor's «Спросить в чате», 14.7) - after what is
        typed there and not sent yet (Ч46: that was lost)."""
        key = f"{NEW_CHAT}:{project_id}"
        typed = self._drafts.get(key, "").rstrip()
        self._set_draft(key, f"{typed}\n\n{text}" if typed else text)

    def restore_draft(self, key: str, text: str) -> None:
        """(Ч11) A message that did not go out comes back to the chat it was written in (`key`: see `_here`),
        before what was typed there since: into the input when that chat is the open one, else into its draft, for
        when it is opened."""
        if not text:
            return
        typed = self._drafts.get(key, "")
        whole = f"{text}\n{typed}" if typed else text
        self._set_draft(key, whole)
        for pane in self.panes:
            if key == pane._here():
                pane.draftRestored.emit(whole)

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
        found = commands.palette_items(
            query,
            chats=self.chats,
            models=self.model_list,
            budgets=self.budgets,
            has_current=self.pane.current is not None,
            projects=self.project_list.items,
        )
        return found + self.prompts_view.palette(query)  # (94.4) the saved requests: into the chat's input

    @Slot(str)
    def openUi(self, what: str) -> None:
        """A panel opened from another one (Settings -> Connections)."""
        self.uiOpened.emit()
        self.uiRequested.emit(what)

    @Slot(str)
    def runCommand(self, command_id: str) -> None:
        kind, _, value = command_id.partition(":")
        if kind == "prompt":  # (94.4) a saved request into the input - not sent (В2)
            if self._mode not in ("chats", "projects"):
                self.setMode("chats")
            self.pane.draftRestored.emit(self.prompts_view.text_of(value))
        elif kind == "chat":
            self.openChat(value)
        elif kind == "model":
            self.pane.chooseModel(value)
        elif kind == "budget":
            self.uiRequested.emit("budgets")
        elif kind == "project":
            self.show_project(value)
        elif kind == "action":
            if value == "new":
                self.setMode("chats")
                self.newChat()
            elif value == "scenarios":  # (70.5) «Что умеет AFO»: the cards back, in a new chat
                self.setMode("chats")
                self.scenarios_view.show()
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

    def _drop_files_of(self, conversation_id: str) -> None:
        """A chat is deleted: the files that waited for it wait for nothing (the hub lets go of those it fetched)."""
        for f in self._held_files.pop(conversation_id, []):
            self._unlink(f)

    def _link_fetched(self, fetch: dict[str, Any]) -> None:
        """The hub's word of a file it fetches by its link: how far, that it has come (where it lies), or why not.
        The file may be one of a chat that is not open now (Ч24): it comes to that chat all the same."""
        places = [(pane, pane._files) for pane in self.panes]  # a place's files, then those of the chats not open
        for pane, files in [*places, *((None, held) for held in self._held_files.values())]:
            for index, f in enumerate(files):
                if f.get("key") != fetch.get("id") or f.get("state") != "loading":
                    continue
                if fetch.get("state") == "done":
                    picture = bool(fetch.get("picture")) or Path(fetch["path"]).suffix.lower() in PICTURE_SUFFIXES
                    f = {**f, "path": fetch["path"], "name": fetch["name"], "size": fetch["got"], "got": 0,
                         "picture": picture, "state": "reading", "began": time.monotonic()}  # fmt: skip
                    if pane is not None:  # looked at as a file chosen from the disk is (Ч43); another chat's - when
                        pane._reader.start(f["key"], f["path"])  # that chat is opened (`_give_files_back`)
                elif fetch.get("state") == "failed":
                    f = {**f, "state": "failed", "why": fetch.get("error", "")}
                else:
                    f = {**f, "name": fetch.get("name") or f["name"], "got": fetch.get("got", 0),
                         "size": fetch.get("total", 0)}  # fmt: skip
                files[index] = f
                if pane is not None:
                    pane.attachmentsChanged.emit()
                return

    def _unlink(self, f: dict[str, Any]) -> None:
        """A row taken away: a file fetched by its link (63.5) is not wanted - the hub stops its fetch and removes
        the file it fetched; a file of the person's own stays where it is."""
        if f.get("link"):
            self.links.drop(f.get("key", ""))

    def _clipboard(self):
        """The system clipboard - every read and write of the window's goes through here, so tests put a stand-in
        in its place and never touch the user's own (2026-10-30)."""
        return QGuiApplication.clipboard()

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

    def _ask(self, title: str, text: str, confirm: str, decide, *, other: str = "", where: ChatPane | None = None
             ) -> None:  # fmt: skip
        """`decide(True)` on `confirm`, `decide(False)` on «Отмена»; `other`: a third answer between them
        («Не сохранять»), `decide(None)`. (66.3) `where`: the place that asks - the question shows in its window; else
        in the main one. A window asked again before it is answered shows the next question after it."""
        group = where.group if where is not None and where in self.panes else self.main
        group.ask({"title": title, "text": text, "confirm": confirm, "other": other}, decide)

    @Slot(bool)
    def answer(self, yes: bool) -> None:
        self.main.answer(yes)

    @Slot()
    def answerOther(self) -> None:
        self.main.answerOther()

    # ================= events from the hub =================

    @Slot(dict)
    def on_event(self, event: dict[str, Any]) -> None:
        self.feed.on_event(event)
        kind = event.get("type", "")
        payload = event.get("payload") or {}
        cid = payload.get("conversation_id")
        for each in self.panes:
            each.chat_folder.on_event(kind, payload)
        self.scenarios_view.on_event(kind, payload)  # (70.2) what the empty chat's cards stand on: read again
        if kind.startswith("speech."):  # (74.4) a reading aloud: its pieces, its end, its stop
            self.speech.on_event(kind, payload)
        if kind.startswith("research."):  # (77.6) a chat's research: its plan, its pages, its report
            self.research_view.on_event(kind, payload)
        if kind.startswith("batch."):  # (79.6) a batch: how far it went
            self.batches_view.on_event(kind, payload)
        if kind.startswith("council."):  # (81.4) a council's answers as they come
            self.council_view.on_event(kind, payload)
        if kind.startswith("knowledge."):  # (84.5) a folder's reading as it goes
            self.knowledge_view.on_event(kind, payload)
        if kind.startswith("transcript."):  # (86.4) a recording heard as it goes
            self.transcripts_view.on_event(kind, payload)
        if kind.startswith("dub."):  # (87.6) a video being translated
            self.dub_view.on_event(kind, payload)
        if kind == "film.notice" and payload.get("text"):  # (88.4) a film's voice deleted: which one it reads by now
            self.flash(payload["text"], ms=10000)
        if kind == "presets.changed":  # (80.4) the named instructions: every place's context sheet reads them anew
            for pane in self.panes:
                pane._load_presets()
        if kind == "prompts.changed":  # (94) a request saved, changed or deleted
            self.prompts_view.load()
        if kind.startswith("study."):  # (93.4) a set made part by part; (93.3) the daily reminder
            self.study_view.on_event(kind, payload)
        if kind == "translation.changed":  # (92.5) a document's translation: its terms, how far, done
            self.translate_view.on_event(kind, payload)
        if kind == "persona.changed":  # (90.5) a persona made, changed or deleted
            self.personas_view.load()
        if kind == "voices.changed":  # (88.3) a voice added or deleted (the lists of voices come by sound.changed)
            self.own_voices_view.load()
        if kind == "personal.warning" and payload.get("text"):  # (83.3) names not looked for: said
            self.flash(payload["text"], ms=8000)
        if kind == "chat.done":  # (81.6) «Совет» at the input: the chat's answer asked of its models too
            for each in self.panes:
                each.on_answered(payload)
        pane = self.pane_of(cid)  # (66.1) the place the chat is open in: what it shows of the chat changes
        if kind in CHAT_TURNS and pane is not None:
            pane._chat_seen += 1
        if kind == "chat.run_started":
            self.busy.add(cid)
            self._over.discard(cid)
            self.live[cid] = LiveRun(payload.get("model_id", ""))
            if cid in self._going_on:  # the broken-off answer written on (Э2): its text, then what comes
                self.live[cid].before = self._going_on[cid]["markdown"]
            self._run_models[cid] = payload.get("model_id", "")
            if pane is not None:
                pane._ensure_live_row()
            self.busyChanged.emit()
            self.chatsChanged.emit()
        elif kind == "document.progress":  # (71.7) a long document read as its message goes: how far it is
            self.flash(tr("Читаю «{name}»: страница {page} из {pages}", name=payload.get("name", ""),
                          page=payload.get("page", 0), pages=payload.get("pages", 0)))  # fmt: skip
        elif kind == "chat.loading":
            run = self.live.setdefault(cid, LiveRun(self._run_models.get(cid, "")))
            lines = [line for line in payload.get("text", "").splitlines() if line.strip()]
            run.loading = lines[-1].strip() if lines else run.loading
            run.memory = payload.get("memory") or run.memory
            run.clock_from = time.monotonic()  # the thinking clock starts once the model is in VRAM
            if pane is not None:
                pane._schedule_render()
        elif kind == "chat.delta":
            # after a tool step the run goes on with the same model: its next answer is that model's, too
            run = self.live.setdefault(cid, LiveRun(self._run_models.get(cid, "")))
            run.loading = ""
            what = "reasoning" if payload.get("kind") == "reasoning" else "text"
            if what == "text":
                run.answer_at = run.answer_at or time.monotonic()
            run.add(what, payload.get("text", ""), payload.get("at"))
            if pane is not None:
                pane._schedule_render()
        elif kind == "chat.message":
            message = payload["message"]
            run = self.live.pop(cid, None) if message["role"] == "assistant" else None
            if pane is not None:
                pane._message_arrived(message, run)
                pane._mark_waiting()  # its call's request may have come before it
        elif kind == "chat.subagent":  # a step of Claude Code's subagent, under the call that started it (21.3)
            if pane is not None:
                pane._subagent_step(payload.get("parent", ""), payload.get("step") or {})
        elif kind == "chat.done":
            went = self._run_ended(cid)
            self.session.add(payload.get("usage"), payload.get("cost_usd"))
            if pane is not None:
                pane._run_done(payload, went)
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
            if pane is not None:
                pane._drop_live_row(went)
                pane.add_error(rows.error_text(payload))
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
            if pane is not None:
                pane.loadContext()
        elif kind == "chat.projects":
            if pane is not None:
                pane._set_chat_projects(payload.get("projects") or [], push=False)
        elif kind == "chat.titled":
            if pane is not None:
                pane._title = payload.get("title", "") or tr("Новый чат")
                pane.headerChanged.emit()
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
            self.project_list.on_event(kind, payload)
            if kind == "project.removed":
                self.agents.on_event(kind, payload)  # an agent's draft keeps no project that is gone (#7)
                self.agent_runs.project_removed(str(payload.get("id") or ""))  # nor the «Агент» forms' (A4)
            if kind.startswith(("file.", "history.")):
                self.history_view.on_event(kind, payload)
        elif kind.startswith("terminal."):
            self.terminals.on_event(kind, payload)
        elif kind.startswith("approval."):
            self.approvals.on_event(kind, payload)
            self.agents.on_event(kind, payload)  # a run waits for the user, or goes on
            for each in self.panes:
                each.tasks_view.on_event(kind, payload)  # a coordinator's task waits for the user (16.4)
        elif kind.startswith(("run.", "agents.")):
            self.agents.on_event(kind, payload)
            if kind in ("run.question", "run.answered") and not self.agent_runs.is_task(payload.get("run_id") or ""):
                self._chat_question_event(kind, payload)  # a chat's model asks, not an agent's task
            elif kind.startswith("run.") and kind != "run.tasks":
                self.agent_runs.on_event(kind, payload)
            coordinator = self.pane_of((payload.get("run") or {}).get("parent_run")) if kind == "run.finished" else None
            if coordinator is not None:
                coordinator.sandbox_view.load()  # a task of the coordinator open there ended: what it changed (16.2)
            for each in self.panes:
                each.tasks_view.on_event(kind, payload)  # the coordinator's board (16.4)
        elif kind.startswith(("programs.", "program.")):
            self.programs.on_event(kind, payload)
        elif kind == "install.draft":  # the draft model guessing ahead on its way (42.5): the models view says it
            self.model_setup.on_event(kind, payload)
        elif kind.startswith("install."):
            self.install_view.on_event(kind, payload)
        elif kind.startswith("visual."):
            self.visual_jobs.on_event(kind, payload)
        elif kind.startswith(("film.", "sound.")):  # the added sound is the film's (53.6)
            self.film_view.on_event(kind, payload)
            if kind.startswith("sound."):  # the parts are the Studio's «Аудио»'s too (portion 5) and «Голос»'s (68.6)
                self.audio_view.on_event(kind, payload)
                self.voice_view.on_event(kind, payload)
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
        elif kind == "privacy.changed":  # (67.0б) turned in this window or another
            self._set_privacy(payload)
        elif kind.startswith("quick."):  # (67.4) the overlay's answer: its pieces, its end
            self.overlay.on_event(kind, payload)
        elif kind.startswith("sandbox."):
            for each in self.panes:
                each.sandbox_view.on_event(kind, payload)
        elif kind.startswith("goal."):
            for each in self.panes:
                each.goal_view.on_event(kind, payload)
        elif kind.startswith("canvas."):  # (72.3) a chat's canvas changed here, in another window, by the model
            for each in self.panes:
                each.canvas_view.on_event(kind, payload)
        elif kind.startswith("proving."):
            self.proving_view.on_event(kind, payload)
        elif kind == "agent.keys":
            self.agent_keys.on_event(kind, payload)
        elif kind == "agent.access":  # the agent's folders and sites changed (another window, an import): read again
            self.agent_runs.loadAccess()
        elif kind.startswith("mail."):
            self.mail_view.on_event(kind, payload)
            self.connectors_view.on_event(kind, payload)  # (76.9) the mailbox is a connection of the catalog
        elif kind == "connectors.chat":  # (76.7) a chat's own connections: its inspector reads them again
            for each in self.panes:
                each.on_chat_connectors(payload)
        elif kind.startswith("connectors."):
            self.connectors_view.on_event(kind, payload)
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
            if pane is not None:  # near or reached: the chat says it too, where the answer stopped (20.3) - near is a
                pane.add_error(said, warning=not reached)  # warning, the answer goes on: no red «Ошибка» (Ч75)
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
        pane = self.pane_of(cid)
        if kind == "run.answered":
            if pane is not None and pane._chat_ask.get("id") == payload.get("id"):
                pane._set_chat_question(None)
            return
        if pane is not None:
            pane._set_chat_question({"id": payload.get("id"), "question": payload.get("question", ""),
                                     "options": payload.get("options") or []})  # fmt: skip
        else:
            title = next((c["title"] for c in self.conversations if c["id"] == cid), tr("чат"))
            self.flash(tr("Модель спрашивает в «{title}»", title=title), ms=10000)

    def _end_dead_run(self, conversation_id: str) -> None:
        """A run the hub no longer has (it stopped or restarted mid-answer): what was shown stays, marked cut. The
        chat is read again after a break, so the mark waits for that, too (`_interrupted`)."""
        went = self._run_ended(conversation_id)
        self._interrupted.add(conversation_id)
        pane = self.pane_of(conversation_id)
        if pane is not None:
            pane._drop_live_row(went)
            pane._mark_interrupted()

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
        pane = self.pane_of(conversation_id)
        if pane is not None:
            if pane._chat_ask:
                pane._set_chat_question(None)  # the answer ended: its question went with it
            pane._think_timer.stop()
        self._run_models.pop(conversation_id, None)
        self.busyChanged.emit()
        self.chatsChanged.emit()
        return went

    # ================= small commands from the view =================

    @Slot(str)
    def copy(self, text: str) -> None:
        self._clipboard().setText(text)
        self.flash(tr("Скопировано"), ms=2000)

    @Slot(str)
    def openLink(self, url: str) -> None:
        if url.startswith(("http://", "https://")):
            QDesktopServices.openUrl(QUrl(url))
        elif url.startswith("afo-page:"):  # (84.6) «(file, p. N)» of the knowledge base: the page shown
            self.knowledge_view.openCited(url)

    @Slot(str)
    def setMode(self, mode: str) -> None:
        """Chats, projects, the agent or the Studio in the main window. (66.5) An area beside that shows it already
        becomes the active one; else the active area shows it. «Чаты» never shows a project's session in the active
        area: an area beside with chats is the active one then (66.2), else a new chat."""
        if mode not in MODES or mode == self._mode:
            return
        self._area_for(mode)
        if mode == "chats" and self._is_session(self.pane):
            self.newChat()

    def _is_session(self, pane: ChatPane) -> bool:
        return bool(self._home_of(pane.current) or pane._new_home)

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

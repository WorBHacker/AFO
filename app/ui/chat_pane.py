"""One place in the window with a chat open in it (stage 66.1): its history, its model and depth, the files going with
its next message, its context, its model's question, the key of its draft. The window had one open chat for all of
that (`Controller.current`); a second place beside it (66.2) or in a window of its own (66.3) is another `ChatPane` of
the same controller.

What is everyone's stays with the controller: the list of chats, the models, the hub and its events, the answers being
streamed (`live`, `busy` - kept for every chat), the drafts and the files of the chats not open (by the drafts' keys),
the window's questions. A chat is open in one place at a time (`Controller.pane_of`): two inputs of one chat would
fight over its draft and its files.
"""

from __future__ import annotations

import base64
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

from common.i18n import N_, tr

from .. import palette, presenter
from ..hub_client import HubError
from . import made_files, mentions, pictures, rows
from .attach_reader import DONE, FileReader
from .link_files import LinkFiles, site_of
from .mic import WORDS
from .models import ATTACH_ROLES, RowModel

if TYPE_CHECKING:
    from .approvals import PaneCard
    from .autonomy import AutonomyView
    from .canvas_view import CanvasView
    from .chat_folder import ChatFolder
    from .composer import Mentions
    from .controller import Controller
    from .goal_view import GoalView
    from .pane_group import PaneGroup
    from .projects import Projects
    from .sandbox_view import SandboxView
    from .schedule_view import ScheduleForm
    from .tasks_view import TasksView
    from .visual_view import VisualView

RENDER_INTERVAL_MS = 80  # a streamed answer is re-rendered at most ~12 times a second


RENDER_SHARE = 4  # ...and a render takes at most a quarter of the GUI thread: a long answer renders less often


RENDER_INTERVAL_MAX_MS = 1000


THINK_TICK_MS = 100


NEW_CHAT = "new"  # the drafts' key of a chat not made yet; a project's session not made yet: "new:<project>" (Ч46)


# the events that change what a chat's history says - its rows, whether it answers: a history read before one of them
# reached the window is older than what the window shows (Ч3)
CHAT_TURNS = ("chat.run_started", "chat.message", "chat.done", "chat.error")


PROJECT_CONTEXT = 16384  # less context than this in a chat with a project: said (portion 6)


# opens the goal's card
GOAL_COMMAND = re.compile(r"^/(?:цель|goal)(?:\s+(.*))?$", re.IGNORECASE | re.DOTALL)  # i18n: keep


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


MAX_FILES, MAX_FILE_BYTES = 10, 20 * 1024 * 1024  # with one message, as the hub takes them (hub/attachments.py)


# (problem 311) a picture's file: the window makes it smaller as it goes (app/ui/pictures.py), so it may be heavier
# than the hub takes of a file - a scan, a large screenshot, a TIFF. Read whole, then decoded: past this it would
# hold too much memory for a moment
PICTURE_BYTES = 100 * 1024 * 1024


MAX_TOTAL_BYTES, TEXT_CHARS = 40 * 1024 * 1024, 200_000  # of one message's files, and of a file's text (the same)


PICTURE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
# (71.7) a document goes to the hub by its path, not inside the message: the hub reads it where it lies, and it may
# be as heavy as a scan of a hundred pages (hub/attachments.py, DOC_BYTES)
DOCUMENT_SUFFIXES = {".pdf", ".docx", ".pptx", ".xlsx", ".xlsm"}
DOCUMENT_BYTES = 200 * 1024 * 1024


# (Ч43) what the hub would say of a file once the message went, said in its row as it is read (FileReader.looked)
WONT_GO = {"empty": N_("пустой файл — не отправится"), "blank": N_("в файле нет текста — не отправится"),
           "unknown": N_("не текст и не картинка — не отправится"),
           "word": N_("документ Word не читается — не отправится"),
           "photo": N_("снимок HEIC или AVIF — сохраните его как JPEG"),
           # (311) a picture heavier than the hub takes, and the window could not make it smaller
           "heavy": N_("больше {size} МБ, и уменьшить её не вышло — не отправится")}  # fmt: skip


# (68.4) what the microphone's button says when there is no phrase to hear (app/ui/mic.py: why)
MIC_WORDS = WORDS


def file_size(size: int) -> str:
    """«840 Б», «12 КБ», «1,4 МБ»."""
    if size < 1024:
        return tr("{size} Б", size=size)
    if size < 1024 * 1024:
        return tr("{size:.0f} КБ", size=size / 1024)
    return tr("{size} МБ", size=rows.decimal(f"{size / (1024 * 1024):.1f}"))


def read_files(files: list[dict[str, Any]]) -> list[dict[str, str]] | None:
    """The files for the hub: {name, data (base64)} (blocking: off the window's thread). A picture goes the size a
    model's service takes (app/ui/pictures.py): a phone's photograph as it is would be refused by a cloud service.
    A document chosen on this computer goes as {name, path}: the hub reads it itself (71.7)."""
    if not files:
        return None
    out = []
    for f in files:
        if f.get("document"):  # (71.7) named, not carried
            out.append({"name": f["name"], "path": f["path"]})
            continue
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


class ChatPane(QObject):
    currentChanged = Signal()  # another chat (or a new one) is open
    # the open chat's id is another: with `currentChanged`, and when a new chat is made by its first message - the
    # same chat, so no `currentChanged` (the view keeps its place, the goal's card its text), but an id at last (Ч20)
    currentIdChanged = Signal()
    headerChanged = Signal()  # its title or the line under it: not a switch, the view keeps its place
    modelChanged = Signal()  # its model - and the controller's: the models offered, the roles, the limits
    effortChanged = Signal()
    attachmentsChanged = Signal()  # the files going with the next message
    busyChanged = Signal()  # the controller's: the chats that answer, the messages on their way to the hub
    chatProjectsChanged = Signal()
    contextChanged = Signal()
    fillChanged = Signal()  # how full the chosen model's window is, under the input (stage 40)
    chatRefusalChanged = Signal()  # the chat's model or its own choice of Strata's refusal vector
    chatQuestionChanged = Signal()  # the open chat's model asks (ask_user, Claude Code's AskUserQuestion)
    draftRestored = Signal(str)  # a message that did not go out comes back to the composer
    kindChanged = Signal()  # (66.5) what its area shows: chats, projects, the agent, the Studio
    messageSent = Signal()  # the open chat's message went to the hub
    dictationChanged = Signal()  # (68.4) the microphone's button: recording, heard, at rest - and how loud
    dictated = Signal(str)  # ...and the words heard, for the composer to put where its cursor stands
    # a theme switch left the messages' HTML with the old colours: the chat view asks for its rows in sight (24.3)
    restyling = Signal()

    def __init__(self, app: Controller, index: int = 0):
        super().__init__(app)
        self.app = app
        # the place's number: 0 - the window's first, whose new chat's draft is «new», as before stage 66; another's
        # is «new~<number>» (two new chats side by side shared one key - what was typed in one stood in the other)
        self.index = index
        settings = app.settings
        self.current: str | None = None
        self._shown: str | None = None  # the chat whose history the rows hold (None: the open one is not read yet)
        self._chat_seen = 0  # the open chat's turns so far (CHAT_TURNS, a message sent): `_read_chat` notes it (Ч3)
        self.messages = RowModel(self)
        self._title = tr("Новый чат")
        self._meta = ""
        self._count = 0  # the open chat: messages, money spent, the model of its last answer
        self._answer_counted = False  # ...and whether the answer going on is in the count already (Ч61)
        self._spent = 0.0
        self._last_author = ""
        self._errors = 0  # the rows of errors and of cut answers: each its own key
        # the open chat's model. «chat/model» of the settings is another thing: the one the person chose last by hand,
        # which a new chat begins with when «Модель нового чата» names none (Ч40)
        self._model_id = str(settings.value("chat/model") or "")
        self._lost_model = ""  # (Ч41) the chat's model, not offered now: another stands in for it till it is back
        self._told_lost = ""  # the one the person was told of
        self._chosen = 0  # (step О3 е) the models chosen so far: one chosen while a chat is read stays
        self._new_chosen = 0  # `_chosen` as the new chat began: a model chosen in it since stays
        self._effort = str(settings.value("chat/effort", "medium"))
        self._advice: dict[str, Any] = {}  # which model for the open chat (D11): shown, never switched to by itself
        self._render_timer = self._timer(RENDER_INTERVAL_MS, self._render_live, single=True)
        self._think_timer = self._timer(THINK_TICK_MS, self._render_live)
        self._chat_projects: list[str] = []  # the open chat's projects (a new chat's, until its first message)
        self._context_messages: list[dict[str, Any]] = []  # the open chat's stored context (system messages)
        self._fill: dict[str, Any] | None = None  # how full the model's window is after the chat's last answer (40)
        self._context_settings: dict[str, Any] = {"map": True, "live": True, "pinned": []}
        self._chat_connectors: list[dict[str, Any]] = []  # (76.7) the connections this chat may use
        self._presets: list[dict[str, str]] = []  # (80.1) the named instruction presets
        self._council: list[str] = []  # (81.6) «Совет»: the models asked after each answer of this place's chat
        self._personal: dict[str, Any] = {}  # (83.5) «Фильтр личного»: this chat's switch, words, what went last
        self._context_sent = 0  # changes of a chat's settings sent so far, and the last one to send each setting
        self._context_latest: dict[str, int] = {}
        self._context_rows: list[dict[str, Any]] = []
        self._chat_ask: dict[str, Any] = {}  # the open chat's question waiting for the user: {id, question, options}
        # files for the next message: {path, name, size, picture, key, state, got, why} - the state "reading" (read in
        # a thread: how far, `got`), "ready", "failed" (`why`; it can be read again), "big" (over `_limit`, or
        # one the hub takes in no chat - `verdict`, Ч43: it stays a row that says so, and does not go) (Design.md,
        # Д10.7)
        # (63.5) a file by its link is a row too: "loading" while the hub fetches it (`link` - its address, no `path`
        # yet: it does not go with a message), then a file on this computer as the others - "ready", or "failed"
        self._files: list[dict[str, Any]] = []
        self._reader = FileReader(self)
        self._reader.read.connect(self._file_read)
        self._reader.looked.connect(self._file_looked)
        self.attached = RowModel(self, ATTACH_ROLES)  # the same rows for the composer, kept in place
        self._dictation = ""  # (68.4) "", "recording", "hearing"
        self._send_when_read = ""  # (70.3) «На примере»: words sent once the example's file is read
        app.mic.finished.connect(self._recorded)
        app.mic.levelChanged.connect(self._mic_level)
        self._project_chat = False  # «Проекты»: the open session in the main area instead of the project's overview
        # (66.5) what its area shows - a mode of the window: "chats", "projects" (a session, or the project's overview
        # and file), "agent", "studio"; the main window's mode is its active place's (Controller.mode)
        self._kind = "chats"
        self._new_home = ""  # a session not made yet: its project (it is made with its first message)
        # its own views of its chat, made by the controller with it (`Controller.add_pane`)
        self.mentions: Mentions
        self.sandbox_view: SandboxView
        self.chat_folder: ChatFolder
        self.goal_view: GoalView
        self.tasks_view: TasksView
        self.canvas_view: CanvasView  # (72.3) its chat's canvas
        self.approval_card: PaneCard  # (66.2) its chat's requests: the card over its conversation
        # (66.6) its agent: the task its area shows in «Агент», or its new task's form, and the form's «Когда»
        self.autonomy_view: AutonomyView
        self.schedule_form: ScheduleForm
        self.project: Projects  # (66.7) its open project in «Проекты»: the tree, the file, the search, the card
        self.visual_view: VisualView  # (66.8) its Studio: the form, the job on its canvas, «Режиссёр» or by hand
        self.group: PaneGroup  # (66.3) the window it stands in: the main one's places, or a chat's own window's
        self.attachmentsChanged.connect(lambda: self.attached.sync(self.attachments))
        self.modelChanged.connect(self.attachmentsChanged)  # «sees pictures?» is the model's
        self.modelChanged.connect(self.chatProjectsChanged)  # a cloud model sees local-only projects by name
        self.modelChanged.connect(self.chatRefusalChanged)  # the refusal switch: only a model with Strata's vector
        self.modelChanged.connect(self.fillChanged)  # another model: another window («из»)
        self.contextChanged.connect(self.chatRefusalChanged)
        self.currentChanged.connect(self.currentIdChanged)
        self.chatQuestionChanged.connect(self._mark_waiting)
        app.modelChanged.connect(self.modelChanged)  # the models offered, the roles, the limits, the machine's state
        app.busyChanged.connect(self.busyChanged)
        app.project_list.listChanged.connect(self.chatProjectsChanged)
        app.projectChatChanged.connect(self.kindChanged)  # a session or the overview in its area: `shows`

    def _timer(self, interval: int, slot, *, single: bool = False) -> QTimer:
        timer = QTimer(self)
        timer.setInterval(interval)
        timer.setSingleShot(single)
        timer.timeout.connect(slot)
        return timer

    def close(self) -> None:
        """The place is closed: the files chosen in it wait for its chat (`_hold_files`), nothing is read for it."""
        self._hold_files()
        self._reader.stop_all()
        self.app.mic.cancel(self._mic_owner)  # (68.4) a dictation of a closed place: not heard, not kept
        self._render_timer.stop()
        self._think_timer.stop()
        if (studio := getattr(self, "visual_view", None)) is not None:  # (66.8) its Studio's sample on its way
            studio.close()

    @Property(str, notify=kindChanged)
    def kind(self) -> str:
        return self._kind

    @Property(int, constant=True)
    def number(self) -> int:
        """Its number among the places (`index`): the window finds its area by it (66.7)."""
        return self.index

    @Property(QObject, constant=True)
    def projects(self) -> Projects:
        """(66.7) Its open project: an area's head names it."""
        return self.project

    @Property(QObject, constant=True)
    def agent(self) -> AutonomyView:
        """(66.6) Its agent's task or form: an area's head names the task."""
        return self.autonomy_view

    @Property(str, notify=kindChanged)
    def shows(self) -> str:
        """(66.5) What its area shows now: "chat" - its chat (ordinary, or a project's session in «Проекты»), else the
        mode's own view - "projects" (the overview or a file), "agent", "studio"."""
        if self._kind == "chats" or (self._kind == "projects" and self._project_chat and self.project.currentId):
            return "chat"
        return self._kind

    @Property(bool, notify=headerChanged)
    def chatReading(self) -> bool:
        """The open chat has not been read yet: its empty feed is no new conversation (Ч73)."""
        return self.current is not None and self._shown != self.current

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
        if self._model_id == rows.AUTO:  # (82.3) «Авто»: the hub picks for each message
            return tr("Авто")
        if self._model_id in self.app.models:
            return rows.model_name(self.app.models, self._model_id)
        return tr("Выберите модель") if self.app.models else tr("Нет моделей")

    @Property(bool, notify=modelChanged)
    def modelCloud(self) -> bool:
        return self._model_id in self.app.models and not rows.is_local(self.app.models, self._model_id)

    @Property(list, notify=modelChanged)
    def pickerItems(self) -> list:
        return rows.picker_items(self.app.model_list, set(self.app._status["loaded"]), self._model_id, self._advice,
                                 subscription=presenter.subscription(self.app._limits)[0],
                                 chatgpt=self.app.subscriptions.line, unified=self.app._status["unified"],
                                 local_only=self.app.local_only, auto=True)  # fmt: skip

    def _depth(self) -> str:
        """The depth a message goes with (0.1.13): the one chosen, or the nearest the chat's model takes at or below
        it - the choice itself stays for the next model."""
        return presenter.effort_for(self.app.models.get(self._model_id), self._effort)

    @Property(str, notify=effortChanged)
    def effort(self) -> str:
        return self._depth()

    @Property(str, notify=effortChanged)
    def effortLabel(self) -> str:
        return dict(presenter.efforts()).get(self._depth(), self._depth())

    @Property(list, notify=effortChanged)
    def efforts(self) -> list:
        """The depths the chat's model takes (0.1.13: Qwen3.8 - three of the five)."""
        only = presenter.model_efforts(self.app.models.get(self._model_id))
        return [{"value": v, "label": label} for v, label in presenter.efforts(only)]

    @Property(bool, notify=busyChanged)
    def busyNow(self) -> bool:
        return self.current is not None and self.current in self.app.busy

    @Property(bool, notify=busyChanged)
    def sendingNow(self) -> bool:
        """(Ч11) A message of the open chat is on its way to the hub - for a new chat, the chat is being made: the
        next message waits in the input till the hub has answered."""
        return self._here() in self.app._sending

    @Property(list, notify=chatProjectsChanged)
    def chatProjects(self) -> list:
        """The chat's projects: {id, name, hidden} - hidden when the chosen model is a cloud one and the project
        is local-only (the model then gets its name and nothing more, D10)."""
        known = {p["id"]: p for p in self.app.project_list.items}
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
        model = self.app.models.get(self._model_id) or {}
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
            self.app.show_error(tr("Ответ не принят: {error}", error=error))
            if typed:
                self.app.restore_draft(cid, text)
            if cid == self.current and not self._chat_ask.get("id"):  # no later question has come meanwhile
                self._set_chat_question(asked)
                self._load_chat_question(cid)  # the hub's word: it waits still, or it is over

        self.app._call(lambda: self.app.client.answer_question(cid, qid, text),
                   lambda _r: self.app.flash(tr("Ответ передан модели")), refused)  # fmt: skip

    def _load_chat_question(self, cid: str) -> None:
        def show(data: dict[str, Any]) -> None:
            if cid == self.current:
                pending = data.get("questions") or []
                self._set_chat_question(pending[-1] if pending else None)

        self.app._call(lambda: self.app.client.chat_questions(cid), show, lambda _e: None)

    @Property(str, notify=contextChanged)
    def chatModeName(self) -> str:
        return tr(dict((m, n) for m, n, _h in rows.CHAT_MODES).get(self._context_settings.get("mode") or "ask", ""))

    @Property(list, notify=contextChanged)
    def chatModeItems(self) -> list:
        return rows.chat_mode_items(self._context_settings.get("mode") or "ask")

    @Property(bool, notify=chatRefusalChanged)
    def chatRefusalShown(self) -> bool:
        return rows.model_vector(self.app.models, self._model_id) is not None

    @Property(str, notify=chatRefusalChanged)
    def chatRefusalName(self) -> str:
        return rows.refusal_name(self.app.models, self._model_id, self._context_settings.get("refusal_vector") or "")

    @Property(list, notify=chatRefusalChanged)
    def chatRefusalItems(self) -> list:
        return rows.refusal_items(self.app.models, self._model_id, self._context_settings.get("refusal_vector") or "",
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
        self.app.flash(tr("{choice} — в этом чате со следующего ответа",
                      choice=rows.refusal_name(self.app.models, self._model_id, value)))  # fmt: skip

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
        return presenter.context_fill(self._fill, self.app.models.get(self._model_id))

    def _set_fill(self, fill: dict[str, Any] | None) -> None:
        self._fill = fill
        self.fillChanged.emit()

    @Property("QVariantMap", notify=contextChanged)
    def contextSettings(self) -> dict:
        names = {p["id"]: p["name"] for p in self.app.project_list.items}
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
                for p in self.app.project_list.items]  # fmt: skip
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
        if not cid or self.app.client is None:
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

        self.app._call(lambda: self.app.client.set_context(cid, **fields), done)

    @Property(list, notify=chatProjectsChanged)
    def chatProjectChoices(self) -> list:
        attached = set(self._chat_projects)
        return [
            {"id": p["id"], "name": p["name"], "note": p.get("description") or p["path"], "icon": "folder",
             "selected": p["id"] in attached}
            for p in self.app.project_list.items
        ]  # fmt: skip

    def load_advice(self) -> None:
        if self.app.client is None:
            return
        cid, ids, priority = self.current, list(self._chat_projects), self.app._priority

        def show(advice: dict[str, Any]) -> None:
            if cid == self.current:
                self._advice = advice
                self.modelChanged.emit()

        self.app._call(lambda: self.app.client.advice(conversation_id=cid, project_ids=None if cid else ids,
                                              priority=priority), show, lambda _e: None)  # fmt: skip

    def _settle_model(self) -> None:
        """The list of models or the roles came. A new chat whose model the person has not touched has the one new chats
        begin with - at the window's start too (the «Чаты» audit of 2026-12-14, Ч40: that was applied by «Новый чат»
        alone, and the window's first chat went to the model of whichever old chat was opened last); any other chat
        keeps its own, and gets it back when it is offered again."""
        new = self.current is None and self._chosen == self._new_chosen
        self._take_model(self.app._new_chats_model() if new else self._lost_model or self._model_id)

    def _take_model(self, wanted: str) -> None:
        """The chat's model, not the person's choice of it: nothing of it is kept for new chats (Ч40). One not offered
        now gives way to another and the person is told (Ч41: the first by name stood in its place silently - a local
        one gone, that could be a paid one): what new chats begin with, else a local one, never a cloud one nobody
        chose - then they are asked to choose."""
        lost = ""
        if wanted not in self.app.models and wanted != rows.AUTO:  # (82.3) «Авто» is always there
            lost, ordered = wanted, presenter.sorted_models(self.app.model_list)
            chosen = [m for m in (self.app._new_chats_model(), str(self.app.settings.value("chat/model") or ""))
                      if m in self.app.models]  # fmt: skip
            free = [m["id"] for m in ordered if not lost or m.get("locality") == "local"]
            wanted = next(iter([*chosen, *free]), "")
        self._lost_model = lost
        if wanted != self._model_id:
            self._model_id = wanted
            own = (self.app.models.get(wanted) or {}).get("effort")  # the model's own reasoning depth (D39)
            self._effort = own or str(self.app.settings.value("chat/effort", "medium"))
            self.modelChanged.emit()
            self.effortChanged.emit()
        if lost and lost != self._told_lost and self.app._roles_read and self.app.model_list:
            self._told_lost = lost
            name = self.app._model_names.get(lost, lost)
            self.app.flash(tr("Модели «{lost}» сейчас нет в списке — вместо неё «{model}»", lost=name,
                          model=self.app._model_names[wanted]) if wanted
                       else tr("Модели «{lost}» сейчас нет в списке — выберите другую рядом с полем ввода", lost=name),
                       error=not wanted, ms=10000)  # fmt: skip
        elif not lost:
            self._told_lost = ""

    @Slot(str)
    def chooseModel(self, model_id: str) -> None:
        """The person's choice: the open chat's model, and the one new chats begin with."""
        self._chosen += 1
        if model_id not in self.app.models and model_id != rows.AUTO:
            return
        self.app.settings.setValue("chat/model", model_id)
        self._lost_model = self._told_lost = ""
        if model_id != self._model_id:
            self._model_id = model_id
            self.modelChanged.emit()
            self.effortChanged.emit()  # its own depths (0.1.13)
            if (self.app.models.get(model_id) or {}).get("effort"):  # the model's own reasoning depth (D39)
                self.chooseEffort(self.app.models[model_id]["effort"])

    @Slot(str)
    def chooseEffort(self, value: str) -> None:
        if value in dict(presenter.EFFORTS):
            self._effort = value
            self.app.settings.setValue("chat/effort", value)
            self.effortChanged.emit()

    def _here(self) -> str:
        """The open chat's key, of its draft and its files: its id, or that of the new one - the ordinary one's, or the
        project's whose session it is to be (Ч46: they shared one, and what was typed in one stood in the other)."""
        return self.current or self._new_key()

    def _new_key(self) -> str:
        own = f"{NEW_CHAT}~{self.index}" if self.index else NEW_CHAT  # (66.1) each place its own
        return f"{own}:{self._new_home}" if self._new_home else own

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
        self.app.busyChanged.emit()
        self.app.projectChatChanged.emit()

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
        if push and self.current and self.app.client is not None:
            cid, wanted = self.current, list(ids)
            self.app._call(lambda: self.app.client.set_chat_projects(cid, wanted), lambda _attached: self.loadContext())

    def _set_context(self, messages: list[dict[str, Any]], settings: dict[str, Any] | None) -> None:
        self._context_messages = [m for m in messages if m["role"] == "system"]
        self._context_settings = settings or {"map": True, "live": True, "pinned": [], "mode": "ask"}
        self._context_rows = rows.context_rows(self._context_messages)
        self.contextChanged.emit()

    @Slot()
    def loadContext(self) -> None:
        """The open chat's context, read again (the inspector opens) - its own connections too (76.7)."""
        cid = self.current
        if cid:
            self.app._call(
                lambda: self.app.client.conversation(cid),
                lambda data: self._set_context(data["messages"], data.get("context")) if cid == self.current else None,
            )
            self.loadChatConnectors()
            self.loadPersonal()
        self._load_presets()

    # ---------- (83.5) «Фильтр личного» ----------

    @Property("QVariantMap", notify=contextChanged)
    def personal(self) -> dict:
        """{on, own, all, words, keep, finder, sent: {text, labels}} of the open chat."""
        return self._personal

    @Slot()
    def loadPersonal(self) -> None:
        cid = self.current
        if not cid or self.app.client is None or not hasattr(self.app.client, "chat_personal"):
            return

        def read() -> dict[str, Any]:
            state = {**self.app.client.personal(), **self.app.client.chat_personal(cid)}
            kept = self.app.client.sent_messages(cid).get("messages") or []
            state["sent"] = self.app.client.sent_message(cid, kept[-1]) if kept else None
            return state

        def show(state: dict[str, Any]) -> None:
            if cid == self.current:
                self._personal = state
                self.contextChanged.emit()

        self.app._call(read, show, lambda _e: None)

    @Slot(str)
    def setChatPersonal(self, value: str) -> None:
        """«on», «off» or «all» (as for all chats)."""
        cid = self.current
        if not cid:
            return
        own = {"on": True, "off": False}.get(value)
        self.app.call_or_fail(lambda: self.app.client.set_chat_personal(cid, own), lambda _r: self.loadPersonal(),
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(bool)
    def setPersonalForAll(self, on: bool) -> None:
        self.app.call_or_fail(lambda: self.app.client.set_personal(on), lambda _r: self.loadPersonal(),
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str)
    def hideAlso(self, text: str) -> None:
        """«Скрыть ещё это»: a word or a name hidden from the cloud in every chat from now on."""
        word = " ".join(text.split())
        if not word:
            return
        kept = [*(self._personal.get("words") or []), word]
        self.app.call_or_fail(lambda: self.app.client.set_personal_words(words=kept), lambda _r: self.loadPersonal(),
                              lambda e: self.app.show_error(str(e)))  # fmt: skip
        self.app.flash(tr("«{word}» скрывается перед облаком", word=word))

    @Slot(str)
    def letGo(self, text: str) -> None:
        """A word the filter took that is no personal one: never hidden again; out of the hidden ones."""
        word = " ".join(text.split())
        if not word:
            return
        words = [w for w in self._personal.get("words") or [] if w.casefold() != word.casefold()]
        keep = [*(self._personal.get("keep") or []), word]
        self.app.call_or_fail(lambda: self.app.client.set_personal_words(words=words, keep=keep),
                              lambda _r: self.loadPersonal(), lambda e: self.app.show_error(str(e)))  # fmt: skip

    # ---------- (81.6) «Совет» at the input ----------

    @Property(list, notify=contextChanged)
    def councilModels(self) -> list:
        return self._council

    @Slot(str)
    def toggleCouncilModel(self, model_id: str) -> None:
        """A model into the council (two besides the chat's own at most) or out of it."""
        if model_id in self._council:
            self._council = [m for m in self._council if m != model_id]
        elif len(self._council) < 2 and model_id != self._model_id:
            self._council = [*self._council, model_id]
        self.contextChanged.emit()

    def on_answered(self, payload: dict[str, Any]) -> None:
        """The chat's answer done: each model of «Совет» asked the same - beside it, not in the history. A stopped
        answer asks none."""
        message_id = payload.get("message_id")
        if not self._council or payload.get("conversation_id") != self.current or payload.get("cancelled"):
            return
        if isinstance(message_id, int) and message_id > 0:
            for model_id in list(self._council):
                self.app.council_view.ask(f"m{message_id}", model_id)

    @Property(list, notify=contextChanged)
    def instructionPresets(self) -> list:
        return self._presets

    def _load_presets(self) -> None:
        def show(data: dict[str, Any]) -> None:
            self._presets = data.get("presets", [])
            self.contextChanged.emit()

        if self.app.client is not None and hasattr(self.app.client, "instruction_presets"):
            self.app._call(lambda: self.app.client.instruction_presets(), show, lambda _e: None)

    @Slot(str)
    def savePreset(self, text: str) -> None:
        """The chat's instructions kept as a named preset - its first words its name."""
        text = text.strip()
        if not text:
            return
        name = " ".join(text.split()[:5])[:60]
        kept = [p for p in self._presets if p.get("name") != name] + [{"name": name, "text": text}]

        def done(data: dict[str, Any]) -> None:
            self._presets = data.get("presets", [])
            self.contextChanged.emit()
            self.app.flash(tr("Заготовка «{name}» сохранена", name=name))

        self.app.call_or_fail(lambda: self.app.client.set_instruction_presets(kept), done,
                              lambda e: self.app.show_error(tr("Не сохранено: {error}", error=e)))  # fmt: skip

    @Property(list, notify=contextChanged)
    def chatConnectors(self) -> list:
        """(76.7) The connections this chat may use: [{id, name, on, personal, cloud}]."""
        return self._chat_connectors

    @Slot()
    def loadChatConnectors(self) -> None:
        cid = self.current
        if not cid or self.app.client is None:
            return

        def show(data: dict[str, Any]) -> None:
            if cid == self.current:
                self._chat_connectors = data.get("connectors", [])
                self.contextChanged.emit()

        self.app._call(lambda: self.app.client.chat_connectors(cid), show, lambda _e: None)

    @Slot(str, bool)
    def setChatConnector(self, connector: str, on: bool) -> None:
        """A connection on or off for this chat: off - its tools are refused here from the next message."""
        cid = self.current
        if not cid:
            return

        def show(data: dict[str, Any]) -> None:
            if cid == self.current:
                self._chat_connectors = data.get("connectors", [])
                self.contextChanged.emit()

        self.app.call_or_fail(lambda: self.app.client.set_chat_connector(cid, connector, on), show,
                              lambda e: self.app.show_error(tr("Не вышло: {error}", error=e)))  # fmt: skip

    def on_chat_connectors(self, payload: dict[str, Any]) -> None:
        if payload.get("conversation_id") == self.current:
            self.loadChatConnectors()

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
            self.app._ask(tr("Включить «Доверенный»?"),
                      tr("Модель сможет менять файлы и запускать команды в проекте без вопросов. Команды могут "
                         "затронуть и остальной компьютер."),
                      tr("Включить"), lambda yes: self._set_chat_mode(mode) if yes else None, where=self)  # fmt: skip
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
            self.app.show_error(tr("Закрепить файл можно в открытом чате: откройте чат, к которому он нужен"))
            return
        if project_id not in self._chat_projects:
            self._set_chat_projects([*self._chat_projects, project_id])
        pinned = [*self._context_settings["pinned"], {"project_id": project_id, "path": path}]
        self._save_context(pinned=pinned)
        self.app.flash(tr("Файл {path} будет в контексте чата со следующего сообщения", path=path))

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

        self.app._call(lambda: self.app.client.set_context(cid, **changes), done)

    @Slot(int, int)
    def toggleTool(self, row_index: int, tool_index: int) -> None:
        """Opens or closes a tool call's result in the transcript."""
        if 0 <= row_index < len(self.messages.rows):
            tools = list(self.messages.rows[row_index].get("tools") or [])
            if 0 <= tool_index < len(tools):
                tools[tool_index] = {**tools[tool_index], "open": not tools[tool_index]["open"]}
                self.messages.update(row_index, tools=tools)

    def _show_chat(self, conversation_id: str) -> None:
        """The chat in the chats' view; the window stays in the mode it is in."""
        if conversation_id != self.current:
            self._hold_files()  # (Ч24) the files chosen in the chat that is left are that chat's
            self.current, self._shown = conversation_id, None
            self.messages.reset([])
            self._set_chat_question(None)  # the other chat's: it hung over this one until this one was read (Ч65)
            self._set_fill(None)  # the other chat's figure until this one's comes
            title = next((c["title"] for c in self.app.conversations if c["id"] == conversation_id), "")
            self._title, self._meta = title or tr("Новый чат"), ""
            self.currentChanged.emit()
            self.headerChanged.emit()
            self.app.busyChanged.emit()
        self._give_files_back()
        self._read_chat(conversation_id)

    def _read_chat(self, conversation_id: str) -> None:
        """The chat's history from the hub into the rows. It is read and laid out on a pool thread, and the chat's
        events reach the window meanwhile: `seen` tells `_show_conversation` whether any did, `chosen` - whether a
        model was chosen meanwhile."""
        models, seen, chosen = self.app.models, self._chat_seen, self._chosen

        def fetch() -> tuple[dict[str, Any], str, list[dict[str, Any]]]:
            # the rows are made here, off the window's thread: a long chat's Markdown and code take a while (D46)
            theme = palette.current().name
            data = self.app.client.conversation(conversation_id)
            return data, theme, rows.rows_for(data["messages"], models)

        self.app._call(fetch, lambda found: self._show_conversation(conversation_id, *found, seen=seen, chosen=chosen))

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
        answering = conversation_id in self.app.busy if late else (
            bool(data.get("busy")) and conversation_id not in self.app._over)  # fmt: skip
        if answering:
            self._load_chat_question(conversation_id)  # it may be waiting on a question to the user
        else:
            self._set_chat_question(None)
        if made is None or theme != palette.current().name:  # a theme switched meanwhile: made in its colours
            made = rows.rows_for(data["messages"], self.app.models)
        # a run the hub lost (read before the hub's status came: this says the same); an older history says nothing
        # of it, the next read does
        dead = not late and not answering and conversation_id in self.app._stale_runs
        # (Ч18) «Продолжить» writes the chat's broken-off answer on: its words are in the row of the answer being
        # written, and the stored answer under the same history would say them a second time
        went = self.app._going_on.get(conversation_id)
        writing = went is not None and not dead and (
            answering or conversation_id in self.app.live or conversation_id in self.app._sending)  # fmt: skip
        if writing and made and made[-1]["key"] == went["key"]:
            made = made[:-1]
        failed = data.get("error")
        if failed and not (late or answering or writing or conversation_id in self.app.live):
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
            going = live >= 0 and not dead and (answering or conversation_id in self.app.live or writing)
            shown = {row.get("key"): row for row in self.messages.rows}  # (step О3 г) what the reader opened stays
            made = [kept_open(row, shown.get(row.get("key"))) for row in made]
            self.messages.sync([*made, *([self.messages.rows[live]] if going else [])])
        self._mark_waiting()
        if not late:
            self._shown = conversation_id
            if dead:
                self.app._end_dead_run(conversation_id)
            elif conversation_id in self.app._interrupted and not answering:
                self._mark_interrupted()  # the history has no trace of the cut answer: say what happened
            self.app._interrupted.discard(conversation_id)
        self._set_chat_projects(data.get("projects") or [], push=False)
        self._set_context(data["messages"], data.get("context"))
        self._set_fill(data.get("fill"))
        last_model = next((m["model_id"] for m in reversed(data["messages"]) if m["role"] == "assistant"), None)
        self._count, self._answer_counted = 0, False
        for m in data["messages"]:
            self._count_message(m)
        self._spent = sum((m.get("usage") or {}).get("cost_usd", 0) for m in data["messages"])
        self._last_author = rows.model_name(self.app.models, last_model) if last_model else ""
        self._title = data.get("title") or tr("Новый чат")
        self._update_meta()
        if answering:
            self.app.busy.add(conversation_id)
        elif conversation_id not in self.app.live:
            # the hub says the chat is free, and no event of a run of its is on the way: free here too - «busy» got
            # only ever added to (the list of chats, read as an answer ended, put it back for good)
            self.app.busy.discard(conversation_id)
            if not writing:
                self.app._going_on.pop(conversation_id, None)
        if answering and not late and (said := data.get("writing")):  # Ч63: a window opened in the middle of an
            # answer, or back after a break of the link, showed only what came after
            run = self.app.live.setdefault(conversation_id, LiveRun(said.get("model_id") or ""))
            run.model_id = run.model_id or said.get("model_id") or ""
            run.catch_up(said)
        if conversation_id in self.app.live or answering or writing:
            self._ensure_live_row()
            self._render_live()
        if data.get("model_choice") == rows.AUTO:  # (82.2) a chat of «Авто» stays «Авто», whoever answered last
            last_model = rows.AUTO
        if last_model and first and not late and chosen in (None, self._chosen):
            # the chat goes on with its model - once, as it is opened: read anew, it keeps the model chosen in it since
            # (Ч10: a reconnect put the last answer's model back, and the next message went to it); one chosen while
            # it was read is the one wanted (step О3 е)
            self._take_model(last_model)
        self.app.busyChanged.emit()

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

    @Slot(str)
    def keepDraft(self, text: str) -> None:
        """The composer's text, on every change: the open chat's draft, in app.ini a moment after the last key."""
        self.app._set_draft(self._here(), text)

    @Slot(str, result=str)
    def draftFor(self, conversation_id: str) -> str:
        return self.app._drafts.get(conversation_id or self._new_key(), "")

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
                    else tr(WONT_GO[f["verdict"]], size=MAX_FILE_BYTES // (1024 * 1024))
                    if state == "big" and f.get("verdict") in WONT_GO
                    else tr("больше {size} МБ — не отправится", size=self._limit(f) // (1024 * 1024)) if state == "big"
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
    def messageModel(self) -> RowModel:
        return self.messages

    @Property(QObject, constant=True)
    def attachedModel(self) -> RowModel:
        return self.attached

    @Property(int, constant=True)
    def attachLimitMb(self) -> int:
        return MAX_FILE_BYTES // (1024 * 1024)

    @Property(int, constant=True)
    def pictureLimitMb(self) -> int:
        return PICTURE_BYTES // (1024 * 1024)

    @Property(int, constant=True)
    def documentLimitMb(self) -> int:
        return DOCUMENT_BYTES // (1024 * 1024)

    @staticmethod
    def _limit(f: dict[str, Any]) -> int:
        """How heavy a file may be to go: a picture is made smaller as it goes (problem 311), a document is read by
        the hub where it lies (71.7)."""
        return PICTURE_BYTES if f.get("picture") else DOCUMENT_BYTES if f.get("document") else MAX_FILE_BYTES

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
        model = self.app.models.get(self._model_id) or {}
        sees = (model.get("capabilities") or {}).get("vision")
        if any(f["picture"] for f in self._files) and model.get("provider") != "claude-code" and sees is False:
            return tr("«{name}» не видит картинки — выберите модель со зрением",
                      name=model.get("name") or self._model_id)  # fmt: skip
        # a picture is made smaller as it goes (app/ui/pictures.py): no more than that of its weight counts
        carried = [f for f in self._sendable() if not f.get("document")]  # a document goes by its path (71.7)
        total = sum(min(f["size"], pictures.BYTES) if f["picture"] else f["size"] for f in carried)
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
        held = self.app._held_files.pop(self._here(), None)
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
        self.app._held_files[key] = [*self.app._held_files.get(key, []), *self._files]
        self._set_files([])

    # --- (68.4) dictation: the microphone's button beside the composer ---

    @property
    def _mic_owner(self) -> str:
        return f"chat-{self.index}"

    @Property(str, notify=dictationChanged)
    def dictation(self) -> str:
        return self._dictation

    @Property(float, notify=dictationChanged)
    def micLevel(self) -> float:
        return self.app.mic.level if self._dictation == "recording" else 0.0

    def _set_dictation(self, phase: str) -> None:
        self._dictation = phase
        self.dictationChanged.emit()

    def _mic_level(self) -> None:
        if self._dictation == "recording":
            self.dictationChanged.emit()

    @Slot()
    def dictate(self) -> None:
        """A press of the microphone: it records - a second press ends it, and the words heard go into the input
        where its cursor stands. The recording goes to the hub on this computer, and is gone once heard (68.2)."""
        if self._dictation == "recording":
            self.app.mic.stop(self._mic_owner)
            return
        if self._dictation or self.app.client is None:
            return
        why = self.app.mic.start(self._mic_owner)
        if why:
            self.app.flash(tr(MIC_WORDS[why]), error=True)
            return
        self._set_dictation("recording")

    def _recorded(self, owner: str, path: str, why: str) -> None:
        if owner != self._mic_owner or self._dictation != "recording":
            return
        if why:
            self._set_dictation("")
            self.app.flash(tr(MIC_WORDS.get(why, MIC_WORDS["silent"])), error=why != "short")
            return
        self._set_dictation("hearing")
        client = self.app.client

        def hear() -> dict:
            try:
                return client.transcribe(path)
            finally:
                Path(path).unlink(missing_ok=True)  # the recording is not kept here either

        def heard(found: dict) -> None:
            self._set_dictation("")
            text = str(found.get("text") or "").strip()
            if not text:
                self.app.flash(tr(MIC_WORDS["silent"]), error=True)
                return
            self.dictated.emit(text)

        def failed(error: Exception) -> None:
            self._set_dictation("")
            self.app.show_error(str(error))

        self.app.bg.run(hear, heard, failed)

    @Slot(list)
    def attachFiles(self, urls: list) -> None:
        """Files chosen in the dialog or dropped on the composer (file:// URLs or paths): each a row at once, read in a
        thread of its own (Д10.7) - one over MAX_FILE_BYTES (a picture: PICTURE_BYTES) stays a row that says so."""
        files = list(self._files)
        began = []
        for url in urls:
            text = url.toString() if isinstance(url, QUrl) else str(url)
            path = Path(QUrl(text).toLocalFile() if text.startswith("file:") else text)
            if path.is_dir():  # silence looked like a window that had not seen it (Ч65)
                self.app.show_error(tr("«{name}» — это папка. Приложите файлы из неё или подключите её как проект",
                                   name=path.name or str(path)))  # fmt: skip
                continue
            if not path.is_file() or any(f["path"] == str(path) for f in files):
                continue
            if len(files) >= MAX_FILES:
                self.app.show_error(tr("Не больше {count} файлов в одном сообщении", count=MAX_FILES))
                break
            size = path.stat().st_size
            entry = {"path": str(path), "name": path.name, "size": size, "key": uuid.uuid4().hex,
                     "picture": path.suffix.lower() in PICTURE_SUFFIXES, "got": 0, "why": "", "began": time.monotonic(),
                     "document": path.suffix.lower() in DOCUMENT_SUFFIXES, "state": "reading"}  # fmt: skip
            if size > self._limit(entry):
                entry["state"] = "big"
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
            self.app.show_error(tr("Не больше {count} файлов в одном сообщении", count=MAX_FILES))
            return
        entry = {"path": "", "link": link, "name": site_of(link), "size": 0, "key": LinkFiles.new_key(),
                 "picture": False, "got": 0, "why": "", "began": time.monotonic(), "state": "loading"}  # fmt: skip
        self._set_files([*self._files, entry])
        self.app.links.start(entry["key"], link, "file", self.app._link_fetched)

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
                if self._send_when_read and not any(f.get("state") == "reading" for f in self._files):
                    text, self._send_when_read = self._send_when_read, ""
                    self.send(text)  # (70.3) the example's file is read: its words go
                return

    @Slot(int)
    def removeAttachment(self, index: int) -> None:
        if 0 <= index < len(self._files):
            self._reader.stop(self._files[index].get("key", ""))
            self.app._unlink(self._files[index])
            self._set_files([f for i, f in enumerate(self._files) if i != index])

    @Slot(int)
    def retryAttachment(self, index: int) -> None:
        """A file that did not read («повторить»): read again - one that did not come by its link is fetched again."""
        if 0 <= index < len(self._files) and self._files[index].get("state") == "failed":
            f = self._files[index]
            if f.get("link") and not f["path"]:
                self.app.links.drop(f["key"])  # the hub forgets the fetch that failed: this one is another
                f = self._files[index] = {**f, "state": "loading", "got": 0, "size": 0, "why": "",
                                          "key": LinkFiles.new_key(), "began": time.monotonic()}  # fmt: skip
                self.attachmentsChanged.emit()
                self.app.links.start(f["key"], f["link"], "file", self.app._link_fetched)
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
                self.app._unlink(f)
        self._set_files([f for f in self._files if f.get("state", "ready") in kept])

    @Slot(result=bool)
    def pasteImage(self) -> bool:
        """Ctrl+V in the composer: a picture on the clipboard (a screenshot) or files copied in Explorer go with
        the message; plain text is pasted as usual (False) - the text of a program that puts its picture beside it
        too (Ч44 of the «Чаты» audit of 2026-12-14: cells copied in Excel went as a picture of them). An address
        alone beside a picture is the picture's own, a browser's."""
        clipboard = self.app._clipboard()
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
        folder = self.app.paths.root / "pasted"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / tr("картинка-{time}.png", time=time.strftime("%Y%m%d-%H%M%S"))
        if not image.save(str(path), "PNG"):
            self.app.show_error(tr("Картинка из буфера не сохранилась"))
            return True
        self.attachFiles([str(path)])
        return True

    # ---------- (73.4) a file a model made in this chat ----------

    @Slot(str)
    def openMadeFile(self, name: str) -> None:
        made_files.open_file(self.app, self.current or "", name)

    @Slot(str)
    def showMadeFile(self, name: str) -> None:
        made_files.show_file(self.app, self.current or "", name)

    @Slot(str, result=str)
    def saveTarget(self, name: str) -> str:
        return made_files.save_target(name)

    @Slot(str, str)
    def saveMadeFileAs(self, name: str, url: str) -> None:
        made_files.save_copy(self.app, self.current or "", name, url)

    @Slot(str, str, result=str)
    def exportTarget(self, markdown: str, kind: str) -> str:
        return made_files.save_target(rows.export_name(markdown, kind))

    @Slot(str, str, str)
    def exportAnswer(self, key: str, kind: str, url: str) -> None:
        """(73.5) «Скачать как…»: the hub writes the answer as a file (kept in the chat's folder, as a model's are),
        then a copy goes where the person chose."""
        message = key.removeprefix("m")
        if not url or not message.isdigit() or not self.current:
            return
        chat = self.current

        def written(found: dict[str, Any]) -> None:
            name = (found.get("file") or {}).get("name", "")
            if name:
                made_files.save_copy(self.app, chat, name, url)

        self.app._call(lambda: self.app.client.export_answer(chat, int(message), kind), written,
                       lambda e: self.app.show_error(tr("Файл не сделан: {error}", error=e)))  # fmt: skip

    @Slot(str)
    def sendWhenReady(self, text: str) -> None:
        """(70.3) «На примере»: the example's words sent - once its file is read (that is done in a thread)."""
        if any(f.get("state") == "reading" for f in self._files):
            self._send_when_read = text
            return
        self.send(text)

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
            if text.strip() and self.app._drafts.get(here, "") != text:  # not the input's own (it keeps them itself)
                self.app.restore_draft(here, text)
            return
        text = text.strip()
        if (not text and not self._sendable()) or self.app.client is None:
            self.app.restore_draft(here, text)
            return
        if any(f.get("state") == "loading" for f in self._files):  # (63.5) it would go without the file asked for
            self.app.show_error(tr("Файл по ссылке ещё скачивается — дождитесь его или уберите из сообщения"))
            self.app.restore_draft(here, text)
            return
        if self._model_id not in self.app.models and not (self._model_id == rows.AUTO and self.app.models):
            self.app.show_error(tr("Выберите модель рядом с полем ввода") if self.app.models
                                else tr("Нет доступной модели"))  # fmt: skip
            self.app.restore_draft(here, text)
            return
        self._send(text, self._model_id, self._depth(), self.current)

    def _send(self, text: str, model_id: str, effort: str, target: str | None, *, confirmed: bool = False,
              sending: list[dict[str, Any]] | None = None, origin: str = "",
              fresh: str | None = None) -> None:  # fmt: skip
        """`origin`: the chat the message was written in, by its draft's key - a new chat's message is sent again,
        after the budget's question, to the chat already made for it (`target`), and is the new chat's all the same.
        `fresh`: that chat, made for this message - removed when the message does not go out this time either."""
        client = self.app.client
        origin = origin or target or self._here()
        ends = self.app._ends
        self.app._sending.add(origin)
        self.app.busyChanged.emit()
        if sending is None:  # the files go with this message; back in the composer if it does not go out
            sending = self._sendable()  # one still being read is read as the message goes; one too large, or not
            self._reader.stop_all()  # read, stays out of it (Д10.7)
            self._set_files([])
        # @project attaches the project, @project/file also pins the file (D27) - before the message goes out, so
        # the context stored with it already has them
        ids, files = mentions.mentioned(text, self.app.project_list.items)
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
            names = {p["id"]: p["name"] for p in self.app.project_list.items}
            said = [tr("проект {name}", name=names[pid]) for pid in added]
            said += [tr("файл {path}", path=path) for _pid, path in files]
            self.app.flash(tr("В контексте чата: {items}", items=", ".join(said)))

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
                self.app.bg.run(lambda: client.delete_conversation(made))
            self.app.restore_draft(origin, text)
            if sending:  # (step О2 в) its files go back to the chat it was written in, not to whichever is open -
                # before those chosen there since, which wait for it too when it was left meanwhile (Ч24)
                known = {f["path"] or f.get("link") for f in sending}
                since = [f for f in self.app._held_files.get(origin, []) if (f["path"] or f.get("link")) not in known]
                self.app._held_files[origin] = [*sending, *since]
                if origin == self._here():
                    self._give_files_back()

        def settled(conversation_id: str | None, error: Exception | None = None) -> None:
            self.app._chat_settled(origin, conversation_id, error)

        def sent(conversation_id: str) -> None:
            self._sent(conversation_id, ends, origin)
            settled(conversation_id)
            for f in sending:  # (63.5) the hub keeps what went with the message: a fetched file's copy may go
                self.app._unlink(f)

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

                    self.app._ask(presenter.budget_ask_title(over), presenter.budget_question(over), tr("Отправить"),
                              decide, where=self)  # fmt: skip
                    return
                self.app.show_error(presenter.budget_refusal(over))
            else:
                self.app.show_error(str(error))
            give_up(made)

        self.app.bg.run(send, sent, failed)

    def _sent(self, conversation_id: str, ends: int | None, origin: str) -> None:
        """The hub took the message. `ends`: the chats' turns ended when it went out - the turn's own end may have
        come over the events' link before this answer did (step О2 а): then the chat is not busy. `origin`: the key of
        the chat it was written in."""
        if ends is None or self.app._ended_at.get(conversation_id, 0) <= ends:
            self.app.busy.add(conversation_id)
            self.app._over.discard(conversation_id)
        if conversation_id == self.current:
            self._chat_seen += 1  # a history read before the hub took the message says the chat is free
        self._adopt(conversation_id, origin)
        if conversation_id == self.current:
            self.messageSent.emit()
        self.app.busyChanged.emit()
        self.app.chatsChanged.emit()

    def _adopt(self, conversation_id: str, origin: str) -> None:
        if self not in self.app.panes:  # (66.1) closed while its chat was being made: the chat is in the list
            self.app.load_conversations()
            return
        if self.current is None and origin == self._here():  # a new chat was made for this message (or goal) - the one
            self.current = conversation_id  # that is open, not a project's session opened since (Ч46)
            self.currentIdChanged.emit()  # F2, the context chip: all in QML that asks whether a chat is open
            # what was typed while it was being made (the sent text left the composer before): this chat's now
            self.app._set_draft(conversation_id, self.app._drafts.pop(origin, ""))
            if self._new_home and self._project_chat:  # a project's session: known as such before the list comes
                self.app.conversations = [{"id": conversation_id, "kind": "chat", "title": "", "home_project":
                                       self._new_home}, *self.app.conversations]  # fmt: skip
            self.app.load_conversations()
            self._show_chat(conversation_id)  # the person may have gone to another mode since: they stay in it

    def ensure_chat(self, done, failed) -> None:
        """The open chat to `done` - made now, with the projects, rights and refusal choice picked for it, when it is
        a new one: a chat is made with its first message, and a goal may come before any (D44)."""
        if self.current:
            done(self.current)
            return
        key = self._here()
        self.app._chat_waiters.setdefault(key, []).append((done, failed))
        if key in self.app._sending:  # (Ч11) it is being made - for a message, or for who asked before: that chat
            return
        self.app._sending.add(key)
        self.app.busyChanged.emit()
        client = self.app.client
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
            self.app.chatsChanged.emit()
            self.app._chat_settled(key, conversation_id)

        self.app.call_or_fail(make, made, lambda error: self.app._chat_settled(key, None, error))

    @Slot()
    def continueAnswer(self) -> None:
        """(portion 9, step 6; Э2) «Продолжить» under the chat's last answer, one the server broke off: its model
        writes it on at the hub, and the window shows it going on in the same row - its text, then what comes."""
        self._go_on()

    def _go_on(self, *, confirmed: bool = False) -> None:
        """`confirmed`: the person's «Продолжить» to the budget's question (problem 329) - the hub lets the whole of
        it go over the budgets that allow asking, as a message's «Отправить» does."""
        conversation_id, client = self.current, self.app.client
        shown = self.messages.rows
        last = next((n for n in reversed(range(len(shown))) if shown[n].get("broken")), -1)
        if not conversation_id or client is None or self.busyNow or self.sendingNow or last < 0:
            return
        self.app._going_on[conversation_id] = dict(shown[last])
        self.messages.remove(last + 1, len(shown) - last - 1)  # the card of why it broke off: written on from here
        self.messages.update(last, **written_on(shown[last]))
        effort, ends = self._depth(), self.app._ends
        self.app._sending.add(conversation_id)  # asked of the hub: no message beside it, and a read keeps the row
        self.app.busyChanged.emit()

        def asked(_result: Any) -> None:
            self.app._sending.discard(conversation_id)
            self._sent(conversation_id, ends, conversation_id)

        def failed(error: Exception) -> None:
            self.app._sending.discard(conversation_id)
            self.app._going_on.pop(conversation_id, None)
            self.app.busyChanged.emit()
            if conversation_id == self.current:
                self._read_chat(conversation_id)  # its row as it was
            if getattr(error, "code", None) != "budget_exceeded":
                self.app.show_error(str(error))
                return
            over = error.data.get("budgets", [])  # which budget, as for a message (Ч50)
            if not error.data.get("can_confirm") or confirmed:
                self.app.show_error(presenter.budget_refusal(over))
                return

            def decide(yes: bool) -> None:  # (problem 329) allowed there and then, as a message is
                if yes and conversation_id == self.current:
                    self._go_on(confirmed=True)

            self.app._ask(presenter.budget_ask_title(over), presenter.budget_question(over, going_on=True),
                          tr("Продолжить"), decide, where=self)  # fmt: skip

        self.app.bg.run(lambda: client.continue_answer(conversation_id, effort, confirmed), asked, failed)

    @Slot()
    def stop(self) -> None:
        conversation_id = self.current
        if conversation_id:

            def stopped(cancelled: bool) -> None:
                # (portion 9, step 3) nothing goes on there at the hub: its end did not reach the window - the chat is
                # free, and what the hub kept is read again
                if not cancelled and conversation_id in self.app.busy:
                    went = self.app._run_ended(conversation_id)
                    if conversation_id == self.current:
                        self._drop_live_row(went)
                        self._read_chat(conversation_id)

            self.app._call(lambda: self.app.client.cancel(conversation_id), stopped)

    def _mark_interrupted(self) -> None:
        self.add_error(tr("Ответ прервался: хаб остановился."))

    def add_error(self, text: str, *, warning: bool = False) -> None:
        """A card under the chat's last message: an error, or a warning («Подписка» near its limit, Ч75)."""
        self._errors += 1
        key = f"e{self._errors}"
        self.messages.append(rows.warning_row(key, tr("Подписка"), text) if warning else rows.error_row(key, text))

    def _subagent_step(self, parent: str, step: dict[str, Any]) -> None:
        """A step of Claude Code's subagent, under the call that started it (21.3)."""
        for index, tools in rows.with_subagent_step(self.messages.rows, parent, step).items():
            self.messages.update(index, tools=tools)

    def _run_done(self, payload: dict[str, Any], went: dict[str, Any] | None) -> None:
        """The chat's answer ended (`chat.done`): its row says what it cost and how it went."""
        # (Ч17) an end with no message - «Стоп» before the first word, a run stopped while paused - leaves the row
        # «отвечает»: it goes (what it had shown stays, cut), or the next answer is written into it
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
            think = row.get("thinking")
            if think and "think_s" in stats:
                changes["thinking"] = {**think, "seconds": presenter.seconds(stats["think_s"])}
            self.messages.update(index, **changes)
        if payload.get("limited"):  # cut at the step limit (31.3): said under it, as when opened again
            self.messages.append(rows.limit_row(f"limit{payload.get('message_id')}"))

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
        went = self.app._going_on.pop(self.current or "", None) if rows.goes_on(message) else None
        self._count_message(message)
        if message["role"] == "assistant":
            self._last_author = rows.model_name(self.app.models, message.get("model_id"))
        self._update_meta()
        live = self.messages.find("live")
        if message["role"] == "assistant" and live >= 0:
            self._think_timer.stop()
            row = rows.assistant_row(message, self.app.models)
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
        row = rows.message_row(message, self.app.models)
        self.messages.append(rows.joined(went, row) if went else row)

    def _mark_waiting(self) -> None:
        """(Ч57) The open chat's calls that wait for the person: its requests or its question came, or went."""
        asked, question = self.app.approvals.asked_by(self.current), bool(self._chat_ask)
        for index, row in enumerate(self.messages.rows):
            tools = row.get("tools") or []
            if any(t["state"] == "running" for t in tools):
                marked = rows.waiting(tools, asked, question)
                if marked != tools:
                    self.messages.update(index, tools=marked)

    def _ensure_live_row(self) -> None:
        if self.messages.find("live") < 0:
            run = self.app.live.get(self.current)
            went = self.app._going_on.get(self.current or "")  # a broken-off answer written on (Э2): from its words
            models = self.app.models
            self.messages.append(written_on(went) if went else rows.live_row(run.model_id if run else "", models))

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

    def _schedule_render(self) -> None:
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
        run = self.app.live.get(self.current)
        if run is None:
            self.messages.update(index, notice=tr("ответ идёт…"))
            return
        before = self.messages.rows[index].get("thinking") or {}
        changes: dict[str, Any] = {
            "author": rows.model_name(self.app.models, run.model_id),
            "local": rows.is_local(self.app.models, run.model_id),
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

    @Slot(int)
    def toggleThinking(self, index: int) -> None:
        if 0 <= index < len(self.messages.rows):
            think = self.messages.rows[index].get("thinking")
            if think:
                self.messages.update(index, thinking={**think, "open": not think.get("open")})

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

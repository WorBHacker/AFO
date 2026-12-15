"""«Капсула дел» (Design.md, Д3.2): what AFO is doing now, said in one place - the middle of the title bar - and, under
it, the list of all of it: who waits for the person, what goes on, what the session has cost.

Nothing here is new knowledge: it is gathered from what the window already holds - the chats that answer, the agents'
tasks and runs, the Studio's queue, the downloads, the approvals, the card given back - and told anew only when it
changed (a dozen objects ring here; most rings change nothing). What the status bar said at the bottom comes here too:
its short messages (`App.flash`) take the capsule for their seconds.

A row: `key` (its own name: the list's objectName), `section`, `icon`, `text`, `note`, `percent` (0-100, -1: none),
`tone` ("", "warn", "error"), `action` - what a click on it does (`run`) - and `scene` - its «уютная сценка» in the
capsule (Design.md, Д5.2: app/ui/scenes.py; the list under it keeps the icons).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from common.i18n import N_, tr

from .models import RowModel

if TYPE_CHECKING:
    from .controller import Controller

WAITING, GOING, SPENT = N_("Ждут вас"), N_("Идёт"), N_("Расходы")
COMPUTER = N_("Компьютер")  # (63.4е) what the machine itself has to say: a laptop on its battery
IDLE = N_("AFO готов")
# the fields of a row the list under the capsule reads (Д9.5); `head` - the first of its section: its name over it
LIST_ROLES = ["key", "section", "head", "icon", "text", "note", "percent", "tone", "action"]


def row(key: str, section: str, icon: str, text: str, note: str = "", *, percent: float = -1, tone: str = "",
        action: str = "", scene: str = "") -> dict[str, Any]:  # fmt: skip
    return {"key": key, "section": tr(section), "icon": icon, "text": text, "note": note, "percent": percent,
            "tone": tone, "action": action, "scene": scene}  # fmt: skip


def headline(rows: list[dict[str, Any]], flash: str, flash_error: bool) -> dict[str, Any]:
    """What the capsule says: a short message for its seconds; else what waits for the person - one: its own words,
    more: «Ждут вас», their number beside it (`Activity.waiting`, Д3.2б: «Ждут подтверждения: 1» stood beside «2»);
    else the first that goes on; else «AFO готов». `more` - how many others go on besides the one said: what waits is
    counted by the capsule's own number, not twice. `scene` (Д5.2): a short message - a cookie, one that
    did not come out - the candle gone out; who waits - the cat watching; nothing - the cat asleep."""
    waiting = [r for r in rows if r["section"] == tr(WAITING)]
    going = [r for r in rows if r["section"] == tr(GOING)]
    if flash:
        return {"text": flash, "icon": "activity", "tone": "error" if flash_error else "", "busy": False,
                "percent": -1, "more": len(going), "scene": "candle-out" if flash_error else "cookie"}  # fmt: skip
    if waiting:
        first = waiting[0]
        said = first["text"] if len(waiting) == 1 else tr(WAITING)
        return {"text": said, "icon": first["icon"], "tone": first["tone"], "busy": False,
                "percent": first["percent"], "more": len(going), "scene": first["scene"]}  # fmt: skip
    if going:
        first = going[0]
        said = f"{first['text']}: {first['note']}" if first["note"] else first["text"]
        return {"text": said, "icon": first["icon"], "tone": first["tone"], "busy": True, "percent": first["percent"],
                "more": len(going) - 1, "scene": first["scene"]}  # fmt: skip
    return {"text": tr(IDLE), "icon": "check", "tone": "", "busy": False, "percent": -1, "more": 0,
            "scene": "cat-sleep"}  # fmt: skip


def list_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rows as the list under the capsule shows them: its fields, and whether a row is the first of its section."""
    return [{**{k: r[k] for k in LIST_ROLES if k != "head"}, "head": not i or rows[i - 1]["section"] != r["section"]}
            for i, r in enumerate(rows)]  # fmt: skip


class Activity(QObject):
    """The capsule's line (`now`), its number (`waiting`) and its list (`rowModel`), each with its own notify (Д9.5):
    the list was an array given anew at each change, and each step of a job - twice a second while a picture is drawn -
    made every row's item again and read again the capsule and its number; now a step changes its one row in place
    and the capsule's line, and nothing else."""

    nowChanged = Signal()
    waitingChanged = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._rows: list[dict[str, Any]] = []
        self._now: dict[str, Any] = headline([], "", False)
        self._waits = 0  # how many rows wait for the person
        self.row_model = RowModel(self, LIST_ROLES)  # the list under the capsule, row by row (by `key`)
        # of the Studio its jobs and their steps, not its form (Д9.6): a letter typed in its description rebuilt
        # these rows and read the film's state; its held words come with the hub's status
        rings = (app.busyChanged, app.chatsChanged, app.statusChanged, app.flashChanged, app.sessionChanged,
                 app.subscriptionChanged, app.approvals.changed, app.programs.pendingChanged,
                 app.install_view.statusChanged, app.setup_view.changed, app.visual_jobs.jobsChanged,
                 app.film_view.changed, app.audio_view.changed, app.agent_runs.tasksChanged,
                 app.agents.runsChanged, app.visual_jobs.stepped)  # fmt: skip
        for ring in rings:
            ring.connect(self._update)
        self._update()

    # ---------- what is gathered ----------

    def _waiting(self) -> list[dict[str, Any]]:
        app, out = self.app, []
        count = app.approvals.count
        if count:
            out.append(row("approvals", WAITING, "shield", tr("Ждут подтверждения: {count}", count=count),
                           tone="warn", action="approvals", scene="cat-watch"))  # fmt: skip
        pending, offer = app.programs.pending, app.programs.offer
        if pending:
            out.append(row("programs", WAITING, "layers", tr("Новая программа: {name}", name=pending[0]["name"]),
                           tr("можно ли агенту управлять ею"), tone="warn", action="programs",
                           scene="cat-watch"))  # fmt: skip
        elif offer:
            out.append(row("programs", WAITING, "layers", tr("Найдено программ: {count}", count=offer),
                           tr("решите, какими может управлять агент"), tone="warn", action="programs",
                           scene="cat-watch"))  # fmt: skip
        for task in app.agent_runs.tasks:
            if task["waiting"]:
                out.append(row("task-" + task["id"], WAITING, "agent", tr("Агент ждёт ответа"), task["title"],
                               tone="warn", action="task:" + task["id"], scene="cat-watch"))  # fmt: skip
        status = app.status
        if status.get("given"):
            given = tr("Графика отдана") if status.get("unified") else tr("Видеокарта отдана")  # a Mac's chip (M2.3)
            out.append(row("card", WAITING, "power", given,
                           tr("фоновые задачи ждут «Продолжить»"), tone="warn", action="continue",
                           scene="cat-watch"))  # fmt: skip
        elif status.get("studioHeld"):
            out.append(row("card", WAITING, "power", tr("Очередь Студии ждёт"), tr("«Продолжить» — и она пойдёт"),
                           tone="warn", action="continue", scene="cat-watch"))  # fmt: skip
        return out

    def _going(self) -> list[dict[str, Any]]:
        app, out = self.app, []
        titles = {c["id"]: c.get("title") or tr("Новый чат") for c in app.conversations}
        for chat in sorted(app.busy):
            if chat in titles:
                out.append(row("chat-" + chat, GOING, "chat", tr("Пишет ответ"), titles[chat], action="chat:" + chat,
                               scene="tea"))  # fmt: skip
        for task in app.agent_runs.tasks:
            if task["live"] and not task["waiting"]:
                out.append(row("task-" + task["id"], GOING, "agent", tr("Агент"), task["title"],
                               action="task:" + task["id"], scene="lamp"))  # fmt: skip
        for run in app.agents.runs:
            if run["active"]:
                out.append(row("run-" + run["id"], GOING, "agent", tr("Агент хаба"), run["task"], action="agents",
                               scene="lamp"))  # fmt: skip
        for job in app.visual_jobs.queue:  # (66.8) every Studio's
            what = tr("Видео") if job["kind"] == "video" else tr("Картинка")
            out.append(row("studio-" + job["id"], GOING, "image", what, job["words"],
                           percent=job["percent"] if job["percent"] else -1, action="studio",
                           scene="projector" if job["kind"] == "video" else "brush"))  # fmt: skip
        film = app.film_view
        if film.busy and film.statusText:
            out.append(row("film", GOING, "image", tr("Фильм"), film.statusText,
                           percent=film.percent if film.percent else -1, action="studio",
                           scene="projector"))  # fmt: skip
        for piece in app.audio_view.going():
            out.append(row("sound-" + piece["id"], GOING, "sound", piece["kind"], piece["note"], action="studio",
                           scene="radio" if piece["part"] == "voice" else "record"))  # fmt: skip
        install = app.install_view.status
        if install.get("name"):
            out.append(row("install", GOING, "download", install["name"], install.get("text", ""),
                           percent=100 * float(install.get("percent") or 0), action="installs",
                           scene="jar"))  # fmt: skip
        engine = app.setup_view.status
        if engine.get("text"):
            out.append(row("engine", GOING, "download", tr("Программа для локальных моделей"),
                           engine.get("short") or engine["text"], percent=100 * float(engine.get("percent") or 0),
                           action="setup", scene="jar"))  # fmt: skip
        return out

    def _computer(self) -> list[dict[str, Any]]:
        """(63.4е; TechDoc, «Потом») A laptop on its battery with a local model in memory: a quiet line of its own -
        the model works slower and the battery goes fast. Not one that waits for the person, not one that goes on:
        the capsule's words and its number stay as they are; the capsule says it once when it begins (`App`)."""
        status = self.app.status
        if not status.get("onBattery") or not status.get("loaded"):
            return []
        note = tr("локальная модель работает медленнее и быстро разряжает батарею — подключите зарядку")
        return [row("battery", COMPUTER, "power", tr("От батареи · {percent} %", percent=status.get("battery", 0)),
                    note)]  # fmt: skip

    def _spent(self) -> list[dict[str, Any]]:
        app = self.app
        out = [row("session", SPENT, "wallet", app.sessionText, tone="warn" if app.sessionWarn else "",
                   action="budgets")]  # fmt: skip
        if app.subscriptionText:
            out.append(row("subscription", SPENT, "cloud", app.subscriptionText, app.subscriptionTip,
                           tone="warn" if app.subscriptionWarn else ""))  # fmt: skip
        if line := app.subscriptions.line:
            out.append(row("chatgpt", SPENT, "cloud", tr("ChatGPT: {line}", line=line), app.subscriptions.tip,
                           tone="warn" if app.subscriptions.warn else ""))  # fmt: skip
        return out

    def _update(self) -> None:
        rows = self._waiting() + self._going() + self._computer() + self._spent()
        now = headline(rows, self.app.flashText, self.app.flashError)
        if rows != self._rows:
            self._rows = rows
            self.row_model.arrange(list_rows(rows))  # a row that stays is changed in place: its item is kept
            waits = sum(r["section"] == tr(WAITING) for r in rows)
            if waits != self._waits:
                self._waits = waits
                self.waitingChanged.emit()
        if now != self._now:
            self._now = now
            self.nowChanged.emit()

    @property
    def rows(self) -> list[dict[str, Any]]:
        """The rows as gathered, all their fields (for Python; QML reads `rowModel`)."""
        return self._rows

    # ---------- for QML ----------

    @Property("QVariantMap", notify=nowChanged)
    def now(self) -> dict:
        return self._now

    @Property(QObject, constant=True)
    def rowModel(self) -> RowModel:
        return self.row_model

    @Property(int, notify=waitingChanged)
    def waiting(self) -> int:
        """What waits for the person: the capsule's number in the colour of «внимание» (the shield's, before)."""
        return self._waits

    @Slot(str)
    def run(self, action: str) -> None:
        """A row clicked: where what it says is seen."""
        app = self.app
        kind, _, what = action.partition(":")
        if kind in ("chat", "task"):
            app.approvals.openChat(what)  # a chat - from the projects mode too; an agent's task - in «Агент»
        elif kind == "continue":
            app.continueCard()
        elif kind == "studio":
            app.setMode("studio")
        elif kind == "installs":
            app.install_view.showJobs()
        elif kind == "proving":
            app.proving_view.open()
        elif kind in ("approvals", "programs", "agents", "setup", "budgets", "feed"):
            app.openUi(kind)

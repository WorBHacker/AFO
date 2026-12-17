"""The Agent mode of the window (stage 9.2, D40): the autonomous agent's tasks beside the chats and the projects.

The sidebar lists the tasks - running, waiting for the user, finished. The main area works as a chat (2026-10-28,
the user's word): the input at the bottom takes a new task's goal - its mode, model, projects, limits and «when» are
chips under it, each choice explained in its menu, as in Claude's own apps - or, while a task runs, a word to the
agent: the answer to its question, or another limit it reads before its next step; the mode chip changes the running
task's mode too. Above: the open task - its goal and state, the plan as it goes (each step's state, its result and
how it was checked), the agent's question, the user's own plan, and the report at the end. Its approvals come as the
card over the view, as in a chat (D38); the whole course of work opens as a chat.

(66.6) Two tasks side by side: each area of the window has its own open task and its own new task's form
(`AutonomyView`, a place's); the tasks, the folders and the sites are everyone's (`AgentRuns`).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from common.i18n import N_, tr
from common.plain_errors import explain

from .. import presenter
from . import made_files, rows
from .mac_window import keys
from .project_rows import local_time
from .rows import model_name, model_vector, refusal_items, refusal_name

if TYPE_CHECKING:
    from .chat_pane import ChatPane
    from .controller import Controller

# the modes, as the person reads them: who decides what (named so «Сам» can no longer read as "I do it myself");
# «Полный» asks nothing (33.4, D56)
AUTONOMY = [("full", N_("Полный"), N_("Ничего не спрашивает: пишет в проекты, запускает команды, ходит в сеть, "
                                      "отправляет сообщения, управляет любой программой, которую вы не запретили. "
                                      "Не делает вовсе: удаляющее и необратимое, ключи и базу AFO, пароли и оплату.")),
            ("free", N_("Авто"), N_("Работает сам: план не утверждается, в программах действует без вопросов, о "
                                     "новой программе спросит один раз. Спрашивает только о рискованном — отправка "
                                     "сообщений, запись в проекты, команды, сеть.")),
            ("plan", N_("Сначала план"), N_("Покажет план — вы его утверждаете. Дальше работает сам; первое действие "
                                            "в каждой программе спросит один раз.")),
            ("each_step", N_("Каждый шаг"), N_("Утверждаете план и каждый шаг перед его началом. Медленнее всего, но "
                                               "всё под вашим контролем."))]  # fmt: skip
LIMITS = [("done_when", N_("Готово, когда"), N_("По этому агент проверит себя в конце, например «все тесты "
                                                "проходят». Можно оставить пустым — тогда он сверится с самой целью. "
                                                "«не трогать: README.md», «только: src/», «не запускать: git push» "
                                                "(через «;») хаб проверяет сам.")),
          ("max_steps", N_("Шагов, не больше"), N_("Сколько действий агент может сделать, прежде чем остановится.")),
          ("max_minutes", N_("Минут, не больше"), N_("Сколько времени задача может идти.")),
          ("budget_usd", N_("Бюджет, $"), N_("Сколько можно потратить на платные модели; локальные — бесплатно.")),
          ("max_replans", N_("Новых планов"),
           N_("Сколько раз агент может переделать план, если пошло не так."))]  # fmt: skip
STATUSES = {"queued": N_("в очереди"), "running": N_("идёт"), "waiting": N_("ждёт вас"), "done": N_("готово"),
            "error": N_("ошибка"), "cancelled": N_("остановлено"), "paused": N_("пауза")}  # fmt: skip
STEP_STATES = {"pending": (N_("ждёт"), "dots"), "running": (N_("идёт"), "refresh"), "done": (N_("готово"), "check"),
               "failed": (N_("не вышло"), "close"), "skipped": (N_("пропущен"), "back")}  # fmt: skip
# the templates' goals are the person's words once chosen: in the window's language, as they would write them
TEMPLATES = [
    ("research", N_("Исследование в сети"),
     N_("Найди в сети, что известно о …: сравни несколько источников и напиши отчёт"),
     N_("отчёт со ссылками на источники, разногласия источников отмечены")),
    ("tests", N_("Починить тесты"), N_("Запусти тесты проекта, найди причины падений и исправь их"),
     N_("все тесты проходят; что исправлено — перечислено")),
    ("data", N_("Данные в таблицу"), N_("Собери … из файлов папки … в CSV-таблицу"),
     N_("таблица создана, несколько строк сверены с исходными файлами")),
    ("review", N_("Проверка изменений"), N_("Прочитай изменения в проекте (git diff) и напиши, что стоит поправить"),
     N_("список замечаний с файлами и строками")),
    ("docs", N_("Порядок в документации"), N_("Сверь README проекта с кодом и поправь устаревшее"),
     N_("README соответствует коду; изменения перечислены")),
]  # fmt: skip
LEVEL_KEY = "agent/autonomy"  # app.ini: the level the person chose last
BLANK: dict[str, Any] = {"goal": "", "done_when": "", "model_id": "", "planner_model_id": "", "project_ids": [],
                         "autonomy": "plan", "max_steps": "100", "max_minutes": "60", "budget_usd": "1",
                         "max_replans": "3", "network": False, "refusal_vector": "",
                         "screen_cloud": None}  # None: as «Папки и сайты для агента» says (22.3)  # fmt: skip
REFUSAL_SAID = {1: N_("снятие отказов вкл"), 0: N_("снятие отказов выкл")}
FILES_SHOWN = 10  # of a step's changed files, named on its card


def folder_key(path: str) -> str:
    """A folder as Windows names it whatever way it is written: «D:/Docs» from the folder dialog is the hub's «D:\\Docs»
    (the settings' audit, Н5: the same folder chosen again was a second entry)."""
    return os.path.normcase(os.path.normpath(path))


def mode_icon(autonomy: str) -> str:
    """«Полный» asks nothing - a bolt, not the shield of the modes that ask (D56)."""
    return "bolt" if autonomy == "full" else "shield"


def utc_now() -> str:
    """As the hub writes its times (questions, answers): the thread sorts the user's words among them."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def task_rows(runs: list[dict[str, Any]], selected: str, paused: set[str]) -> list[dict[str, Any]]:
    """The sidebar's tasks: running and waiting first, then the finished ones."""
    out = []
    for run in runs:
        if run.get("kind") != "autonomous":
            continue
        status = "paused" if run["id"] in paused and run["status"] == "running" else run.get("shown_status") or \
            run["status"]  # fmt: skip
        live = run["status"] in ("queued", "running")
        out.append({"id": run["id"], "title": run.get("goal") or run.get("task", ""), "status": status,
                    "statusLabel": tr(STATUSES.get(status, status)), "live": live, "waiting": status == "waiting",
                    "section": tr("Идут") if live else tr("Готовы"), "selected": run["id"] == selected,
                    "goalMet": bool((run.get("report") or {}).get("goal_met"))})  # fmt: skip
    out.sort(key=lambda r: (not r["live"],))  # stable: newest first within each, as the hub lists them
    return out


def files_text(files: list[dict[str, Any]] | None) -> str:
    """What a step changed, by the hub's diff (25.1): «изменено: README.md (+1 −0), count.txt (+1 −0)»; "" - not
    seen (a task without projects, a step not ended)."""
    if files is None:
        return ""
    if not files:
        return tr("файлы не менялись")
    named = ", ".join(f"{f['path']} (+{f['added']} −{f['removed']})" for f in files[:FILES_SHOWN])
    more = tr(" и ещё {count}", count=len(files) - FILES_SHOWN) if len(files) > FILES_SHOWN else ""
    return tr("изменено: {files}", files=named + more)


def step_rows(plan: dict[str, Any] | None) -> list[dict[str, Any]]:
    rows = []
    for step in (plan or {}).get("steps") or []:
        label, icon = STEP_STATES.get(step["status"], (step["status"], "dots"))
        tries = tr(" · попыток {count}", count=step["attempts"]) if step.get("attempts") else ""
        rows.append({"n": step["n"], "title": step["title"], "check": step.get("check") or "", "status": step["status"],
                     "label": tr(label) + tries, "icon": icon, "note": step.get("note") or "",
                     "files": files_text(step.get("files")), "mismatch": step.get("mismatch") or ""})  # fmt: skip
    return rows


def plan_text(plan: dict[str, Any] | None) -> str:
    """The current plan as the editor shows it: a step per line, «title — check»."""
    return "\n".join(f"{s['title']} — {s['check']}" if s.get("check") else s["title"]
                     for s in (plan or {}).get("steps") or [])  # fmt: skip


def steps_from_text(text: str) -> list[dict[str, str]]:
    steps = []
    for line in text.splitlines():
        line = line.strip().lstrip("0123456789.) ").strip()
        if not line:
            continue
        title, _, check = line.partition(" — ")
        steps.append({"title": title.strip(), "check": check.strip()})
    return steps


def report_rows(report: dict[str, Any] | None) -> dict[str, Any]:
    if not report:
        return {}
    return {"summary": report.get("summary", ""), "goalMet": bool(report.get("goal_met")),
            "verdict": tr("Цель достигнута") if report.get("goal_met") else tr("Цель не достигнута"),
            "done": report.get("done") or [], "notDone": report.get("not_done") or [],
            "files": report.get("files") or [],
            "made": [rows.made_card(m) for m in report.get("made") or [] if isinstance(m, dict) and m.get("name")],
            # the agent's words against the run's diff (25.1)
            "changed": report.get("changed") or [], "unlisted": report.get("unlisted") or [],
            "unchanged": report.get("unchanged") or [], "broken": report.get("broken") or []}  # fmt: skip


def goal_body(draft: dict[str, Any]) -> dict[str, Any]:
    """The form as the hub's request; a field that is not a number says so (ValueError)."""
    goal = draft["goal"].strip()
    if not goal:
        raise ValueError(tr("Напишите цель: что агент должен сделать"))
    if not draft["model_id"]:
        raise ValueError(tr("Выберите модель, которая будет работать"))

    def whole(key: str, label: str) -> int:
        try:
            return int(str(draft[key]).strip())
        except ValueError:
            raise ValueError(tr("{label}: нужно целое число", label=label)) from None

    budget_text = str(draft["budget_usd"]).strip().replace(",", ".")
    try:
        budget = float(budget_text) if budget_text else None
    except ValueError:
        raise ValueError(tr("Бюджет: нужно число долларов")) from None
    return {"goal": goal, "done_when": draft["done_when"].strip(), "model_id": draft["model_id"],
            "planner_model_id": draft["planner_model_id"] or None, "project_ids": list(draft["project_ids"]),
            "autonomy": draft["autonomy"], "max_steps": whole("max_steps", tr("Шагов")),
            "max_minutes": whole("max_minutes", tr("Минут")), "max_replans": whole("max_replans", tr("Новых планов")),
            "budget_usd": budget, "network": bool(draft.get("network")), "screen_cloud": draft.get("screen_cloud"),
            "refusal_vector": {"on": True, "off": False}.get(draft.get("refusal_vector") or "")}  # fmt: skip


class AgentRuns(QObject):
    """(66.6) What the Agent mode's areas share: the hub's tasks, their pauses and the words written to them on the way,
    the folders and sites the agent may reach, the hub's events of the tasks. Each place of the window has its own
    `AutonomyView` - the task open in its area, or its new task's form - that reads these."""

    tasksChanged = Signal()  # the hub's list of tasks, or a pause
    asked = Signal(str, str)  # an agent's question: a notice outside the window when it is not in front
    # «Папки и сайты для агента»: the hub's list read or changed - not every task's event, which redrew the sites over
    # what was being typed (the settings' audit, Н36)
    accessChanged = Signal()
    accessRead = Signal()  # the hub's list taken: a new task's «cloud sees the windows» follows its switch (22.3)
    domainsSaved = Signal()  # the hub took a list of sites: the area shows it as the hub keeps it

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._runs: list[dict[str, Any]] = []
        self._listed = False  # the hub's list read once: a task a place kept over a restart is looked for in it
        self._paused: set[str] = set()
        self._said: dict[str, list[tuple[str, str]]] = {}  # run id -> (when, text) the user wrote to it on the way
        self._access: dict[str, Any] = {"folders": [], "domains": [], "default_domains": []}
        self._access_loaded = False  # the hub's list read once: until then nothing is changed (Н5)
        self._access_error = ""  # why it was not read
        self._access_queue: list[tuple[Callable[[dict[str, Any]], dict[str, Any] | None], str]] = []
        self._access_saving = False
        self._access_turn = 0  # each read and change numbered as it starts: an older answer never lands on a newer
        self._access_shown = 0

    def places(self) -> list[AutonomyView]:
        """Every place's agent, in every window (a chat's own window shows none, but has one)."""
        return [p.autonomy_view for p in self.app.panes if getattr(p, "autonomy_view", None) is not None]

    @Property(list, notify=tasksChanged)
    def tasks(self) -> list:
        """Every task, none of them chosen: the capsule's rows (a place's own list marks its open task)."""
        return task_rows(self._runs, "", self._paused)

    def run(self, run_id: str) -> dict[str, Any]:
        return next((r for r in self._runs if r["id"] == run_id), {}) if run_id else {}

    def is_task(self, run_id: str) -> bool:
        return any(r["id"] == run_id and r.get("kind") == "autonomous" for r in self._runs)

    @Slot()
    def load(self) -> None:
        def show(runs: list[dict[str, Any]]) -> None:
            self._runs, self._listed = runs, True
            # (the agents' audit, #8) the hub keeps a task's pause now and says it in its list: after a restart - of
            # the hub or of this window - a paused task read «идёт» until it was opened
            self._paused |= {r["id"] for r in runs if r.get("paused")}
            self._paused -= {r["id"] for r in runs if r.get("status") not in ("queued", "running")}
            self.tasksChanged.emit()
            for place in self.places():
                place.listed()

        self.app._call(lambda: self.app.client.runs(), show, lambda _e: None)
        for place in self.places():
            place._load_detail()

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        run_id = payload.get("run_id") or (payload.get("run") or {}).get("id") or ""
        if kind == "run.question":  # a task's (a chat's question is the chat's: controller.py)
            self.app.flash(tr("Агент спрашивает — ответ в режиме «Агент»"), ms=10000)
            self.asked.emit(tr("Агент спрашивает"), str(payload.get("question", ""))[:200])
        if kind == "run.notice":  # the agent tells the user something (9.4)
            self.app.flash(tr("Агент: {text}", text=payload.get("text", "")), ms=12000)
            self.asked.emit(tr("Агент сообщает"), str(payload.get("text", ""))[:200])
        if kind in ("run.paused", "run.resumed"):
            (self._paused.add if kind == "run.paused" else self._paused.discard)(run_id)
        listing = kind in ("run.started", "run.finished", "run.question", "run.answered", "run.report", "run.paused",
                           "run.resumed") or kind.startswith("approval.")  # fmt: skip
        for place in self.places():  # each place where the task is open (66.6: one at most)
            if run_id and place.selected() == run_id:
                place.on_event(kind, payload, listing=listing)
        if listing:
            self.load()

    def project_removed(self, project_id: str) -> None:
        """(A4) A project the user removed leaves every place's form - a task's, or a schedule's made from it."""
        for place in self.places():
            place.project_removed(project_id)

    # ---------- what it may reach beyond projects (9.4) ----------

    @Property(list, notify=accessChanged)
    def accessFolders(self) -> list:
        return list(self._access.get("folders") or [])

    @Property(str, notify=accessChanged)
    def domainsText(self) -> str:
        return "\n".join(self._access.get("domains") or [])

    @Property(bool, notify=accessChanged)
    def accessLoaded(self) -> bool:
        """The hub's list was read: only then can it be changed (Н5) - a change is the whole list, made on it."""
        return self._access_loaded

    @Property(bool, notify=accessChanged)
    def accessBusy(self) -> bool:
        """A change on its way to the hub («Сохраняю…», «рядом» 7 of the settings' audit)."""
        return self._access_saving

    @Property(str, notify=accessChanged)
    def accessNote(self) -> str:
        if self._access_loaded:
            return ""
        if self._access_error:
            return tr("Хаб не ответил — папки и сайты не прочитаны, менять их пока нельзя: {error}",
                      error=self._access_error)  # fmt: skip
        return tr("Читаю папки и сайты…")

    def _turn(self) -> int:
        self._access_turn += 1
        return self._access_turn

    @Slot()
    def loadAccess(self) -> None:
        turn = self._turn()

        def failed(error: Exception) -> None:
            if not self._access_loaded:  # nothing shown yet: the sheet says why it cannot change anything
                self._access_error = str(error)
                self.accessChanged.emit()

        self.app.call_or_fail(lambda: self.app.client.agent_access(), lambda a: self._show_access(a, turn), failed)

    def _show_access(self, access: dict[str, Any], turn: int) -> None:
        if turn < self._access_shown:  # a read begun before a change that has answered since: older than it
            return
        self._access_shown = turn
        self._access, self._access_loaded, self._access_error = access, True, ""
        self.accessChanged.emit()
        self.accessRead.emit()  # a new task's «cloud sees the windows» follows the hub's switch

    def _change(self, make: Callable[[dict[str, Any]], dict[str, Any] | None], said: str = "") -> None:
        """One change of the list (the settings' audit, Н5). The hub takes whole lists, so `make` builds the change
        from the hub's latest answer when its turn comes - one at a time: two quick changes made from one copy undid
        each other; None - nothing to send. Nothing at all while the list was never read: a change made on the empty
        copy replaced the saved folders and sites."""
        if not self._access_loaded:
            return
        self._access_queue.append((make, said))
        if not self._access_saving:
            self._next_change()

    def _next_change(self) -> None:
        changes, said = None, ""
        while self._access_queue and changes is None:
            make, said = self._access_queue.pop(0)
            changes = make(self._access)
        if changes is None:
            self._access_saving = False
            self.accessChanged.emit()
            return
        self._access_saving = True
        self.accessChanged.emit()
        turn, sent = self._turn(), changes

        def done(access: dict[str, Any]) -> None:
            self._show_access(access, turn)
            if said:  # with the hub's answer, not before it (Н40)
                self.app.flash(said)
            if "domains" in sent:
                self.domainsSaved.emit()
            self._next_change()

        def failed(error: Exception) -> None:  # what waited was made for a list the hub did not take: dropped
            self._access_queue.clear()
            self._access_saving = False
            self.accessChanged.emit()
            self.app.show_error(tr("Не сохранено: {error}", error=error))
            self.loadAccess()

        self.app.call_or_fail(lambda: self.app.client.set_agent_access(**sent), done, failed)

    def _folders(self, change: Callable[[dict[str, Any]], dict[str, Any] | None], path: str) -> None:
        """Each folder of the list whose path is `path`'s (however written) through `change` (None: it goes)."""
        wanted = folder_key(path)

        def make(access: dict[str, Any]) -> dict[str, Any]:
            folders = [change(f) if folder_key(f["path"]) == wanted else f for f in access.get("folders") or []]
            return {"folders": [f for f in folders if f is not None]}

        self._change(make)

    @Slot(str)
    def addFolder(self, url: str) -> None:
        path = QUrl(url).toLocalFile() or url

        def make(access: dict[str, Any]) -> dict[str, Any] | None:
            folders = access.get("folders") or []
            if any(folder_key(f["path"]) == folder_key(path) for f in folders):
                self.app.flash(tr("Эта папка уже в списке: {path}", path=path))
                return None
            return {"folders": [*folders, {"path": path, "write": False}]}

        self._change(make)

    @Slot(str)
    def removeFolder(self, path: str) -> None:
        self._folders(lambda _f: None, path)

    @Slot(str, bool)
    def setFolderWrite(self, path: str, write: bool) -> None:
        self._folders(lambda f: {**f, "write": write}, path)

    @Slot(str, bool)
    def setFolderCloud(self, path: str, cloud: bool) -> None:
        """A cloud model may read this folder too (D10, D46): by default only local ones do."""
        self._folders(lambda f: {**f, "cloud": cloud}, path)

    @Property(bool, notify=accessChanged)
    def screenCloud(self) -> bool:
        return bool(self._access.get("screen_cloud"))

    @Slot(bool)
    def setScreenCloud(self, on: bool) -> None:
        self._change(lambda _a: {"screen_cloud": on})

    @Slot(str)
    def setDomains(self, text: str) -> None:
        hosts = [h for h in text.replace(",", " ").split() if h]
        self._change(lambda _a: {"domains": hosts}, tr("Список сайтов сохранён"))

    @Slot()
    def resetDomains(self) -> None:
        self._change(lambda a: {"domains": list(a.get("default_domains") or [])})


class AutonomyView(QObject):
    """A place's agent (66.6): the task open in its area, or its new task's form - two areas of the Agent mode side
    by side, each its own. The tasks, their pauses, the folders and the sites are everyone's (`AgentRuns`): read
    through here too, as one view read them all before."""

    tasksChanged = Signal()
    changed = Signal()  # the open task (or the form)
    selectionChanged = Signal()
    goalBack = Signal(str)  # the task did not start: its goal back into the input
    accessChanged = Signal()  # «Папки и сайты для агента», everyone's
    domainsSaved = Signal()

    def __init__(self, app: Controller, pane: ChatPane):
        super().__init__(pane)
        self.app = app
        self.pane = pane  # the place whose area shows it (66.6)
        self.runs = app.agent_runs
        self._selected = ""
        self._detail: dict[str, Any] = {}
        self._wanted = ""  # the task the place showed before a restart: chosen once the hub's list has it
        self._draft: dict[str, Any] = {**BLANK, "autonomy": self._level()}
        self._error = ""
        runs = self.runs
        for signal in (self.tasksChanged, self.changed):  # its task's state is in the hub's list
            runs.tasksChanged.connect(signal)
        runs.accessChanged.connect(self.accessChanged)
        runs.accessRead.connect(self.changed)
        runs.domainsSaved.connect(self.domainsSaved)

    # ================= for QML =================

    @Property(list, notify=tasksChanged)
    def tasks(self) -> list:
        return task_rows(self.runs._runs, self._selected, self.runs._paused)

    @Property(str, notify=selectionChanged)
    def selectedId(self) -> str:
        return self._selected

    def selected(self) -> str:
        return self._selected

    def is_task(self, run_id: str) -> bool:
        return self.runs.is_task(run_id)

    @Property("QVariantMap", notify=changed)
    def task(self) -> dict:
        """The open task: its goal, state, plan, question and report."""
        if not self._selected:
            return {}
        run = self.runs.run(self._selected)
        detail = self._detail
        plans = detail.get("plans") or []
        plan = plans[-1] if plans else None
        question = next((q for q in detail.get("questions") or [] if q["status"] == "pending"), None)
        status = "paused" if detail.get("paused") and run.get("status") == "running" else run.get("shown_status") \
            or run.get("status", "")  # fmt: skip
        model = model_name(self.app.models, run.get("model_id")) if run else ""
        steps = step_rows(plan)
        done = sum(1 for s in steps if s["status"] in ("done", "skipped"))
        return {
            "id": self._selected, "goal": detail.get("goal") or run.get("goal") or "",
            "doneWhen": detail.get("done_when") or "", "status": status,
            "statusLabel": tr(STATUSES.get(status, status)),
            "live": run.get("status") in ("queued", "running"), "paused": bool(detail.get("paused")),
            "autonomy": tr(dict((a, n) for a, n, _h in AUTONOMY).get(detail.get("autonomy") or "", "")),  # the mode
            "refusal": tr(REFUSAL_SAID.get(detail.get("refusal_vector"), "")),  # the task's own choice
            "level": detail.get("autonomy") or "",
            "model": model, "detail": run.get("detail") or "",
            "detailPlain": " — ".join(explain(run.get("detail") or "") or ()),  # the usual errors in plain words
            "meta": " · ".join(p for p in (model, tr("шагов {steps}", steps=run["steps"]) if run.get("steps") else "",
                                           presenter.money(run["cost_usd"]) if run.get("cost_usd") else "",
                                           local_time(run.get("created_at", ""))) if p),  # at its end
            "steps": steps, "progress": tr("{done} из {total}", done=done, total=len(steps)) if steps else "",
            "planVersion": plan["version"] if plan else 0, "planReason": (plan or {}).get("reason") or "",
            "planApproved": (plan or {}).get("approved") or "", "planText": plan_text(plan),
            "question": question or {}, "report": report_rows(detail.get("report")),
        }  # fmt: skip

    @Property("QVariantMap", notify=changed)
    def draft(self) -> dict:
        models = self.app.models
        d = self._draft
        names = {p["id"]: p["name"] for p in self.app.project_list.items}
        screen = d.get("screen_cloud")
        return {**d, "screenCloud": bool(self.runs._access.get("screen_cloud")) if screen is None else screen,
                "modelName": model_name(models, d["model_id"]) if d["model_id"] else tr("выберите модель"),
                "plannerName": model_name(models, d["planner_model_id"]) if d["planner_model_id"]
                else tr("та же модель"),
                "projectNames": ", ".join(names.get(p, p) for p in d["project_ids"])}  # fmt: skip

    @Property(str, notify=changed)
    def error(self) -> str:
        return self._error

    @Property(list, constant=True)
    def autonomyOptions(self) -> list:
        return [{"id": a, "name": tr(n), "hint": tr(h)} for a, n, h in AUTONOMY]

    # ---------- the input at the bottom, as in a chat ----------

    def _running(self) -> bool:
        """A task is open and still going: the input writes to it."""
        return self.runs.run(self._selected).get("status") in ("queued", "running")

    def _mode(self) -> str:
        return (self._detail.get("autonomy") or "") if self._running() else self._draft["autonomy"]

    @Property(bool, notify=changed)
    def running(self) -> bool:
        return self._running()

    @Property(list, notify=changed)
    def modes(self) -> list:
        """The mode chip's menu: each mode with what it means."""
        current = self._mode()
        return [{"section": tr("Режим — кто что решает"), "id": ""}] + [
            {"id": a, "name": tr(n), "note": tr(h), "icon": mode_icon(a), "selected": a == current}
            for a, n, h in AUTONOMY
        ]

    @Property(str, notify=changed)
    def modeIcon(self) -> str:
        return mode_icon(self._mode())

    @Property(str, notify=changed)
    def modeName(self) -> str:
        return tr(dict((a, n) for a, n, _h in AUTONOMY).get(self._mode(), ""))

    @Property(str, notify=changed)
    def modeHint(self) -> str:
        return tr(dict((a, h) for a, _n, h in AUTONOMY).get(self._mode(), ""))

    @Property(list, notify=changed)
    def projectItems(self) -> list:
        """The projects chip's menu: a click adds or removes one."""
        chosen = set(self._draft["project_ids"])
        rows = [{"id": p["id"], "name": p["name"], "icon": "folder", "selected": p["id"] in chosen}
                for p in self.app.project_list.items]  # fmt: skip
        nothing = {"id": "", "name": tr("Проектов нет"), "note": tr("агент будет работать без файлов проектов"),
                   "enabled": False}  # fmt: skip
        return [{"section": tr("Проекты — агент видит и меняет только их"), "id": ""}] + (rows or [nothing])

    @Property(list, notify=changed)
    def thread(self) -> list:
        """The open task's talk, as in a chat: the agent's questions, the user's answers and words on the way."""
        if not self._selected:
            return []
        rows = []
        for q in self._detail.get("questions") or []:
            if q["status"] == "pending":  # the one it waits on: the card under the thread
                continue
            rows.append({"who": "agent", "text": q["question"], "at": q.get("created_at") or "",
                         "expired": q["status"] == "expired"})  # fmt: skip
            if q.get("answer"):
                rows.append({"who": "you", "text": q["answer"], "at": q.get("answered_at") or "", "expired": False})
        rows += [
            {"who": "you", "text": text, "at": at, "expired": False}
            for at, text in self.runs._said.get(self._selected, [])
        ]
        return sorted(rows, key=lambda r: r["at"])

    # ---------- Strata's refusal vector for this task (2026-10-28) ----------

    @Property(bool, notify=changed)
    def refusalShown(self) -> bool:
        return model_vector(self.app.models, self._draft["model_id"]) is not None

    @Property(str, notify=changed)
    def refusalName(self) -> str:
        return refusal_name(self.app.models, self._draft["model_id"], self._draft.get("refusal_vector") or "")

    @Property(list, notify=changed)
    def refusalItems(self) -> list:
        return refusal_items(self.app.models, self._draft["model_id"], self._draft.get("refusal_vector") or "",
                             tr("этой задачи"))  # fmt: skip

    @Slot(str)
    def chooseRefusal(self, choice: str) -> None:
        self.setField("refusal_vector", "" if choice == "model" else choice)

    @Property(list, constant=True)
    def limitFields(self) -> list:
        return [{"id": k, "name": tr(n), "hint": tr(h)} for k, n, h in LIMITS]

    @Property(str, notify=changed)
    def limitsText(self) -> str:
        d = self._draft
        parts = [tr("{steps} шагов", steps=d["max_steps"]), tr("{minutes} мин", minutes=d["max_minutes"])]
        if str(d.get("budget_usd") or "").strip():
            parts.append(f"${d['budget_usd']}")
        return " · ".join(parts)

    @Property(str, notify=changed)
    def projectsText(self) -> str:
        names = {p["id"]: p["name"] for p in self.app.project_list.items}
        chosen = [names.get(p, p) for p in self._draft["project_ids"]]
        return ", ".join(chosen) if chosen else tr("Без проектов")

    @Property(str, notify=changed)
    def placeholder(self) -> str:
        if not self._running():
            return keys(tr("Что сделать агенту? Опишите, как человеку.  Enter — начать, Shift+Enter — новая строка"))
        if any(q["status"] == "pending" for q in self._detail.get("questions") or []):
            return tr("Ответ на вопрос агента…  Enter — отправить")
        return tr("Написать агенту по ходу работы: уточнение, ограничение — он учтёт со следующего шага")

    @Slot(str)
    def chooseMode(self, autonomy: str) -> None:
        """The mode chip: a running task's mode changes on the way; otherwise the next task's."""
        if self._running():
            self.setLevel(autonomy)
        else:
            self.setField("autonomy", autonomy)

    @Slot(str, result=bool)
    def submit(self, text: str) -> bool:
        """The input sent: a word to the running task, or a new task with this goal (now or as scheduled)."""
        text = text.strip()
        if not text:
            return False
        if self._running():
            self.message(text)
            return True
        if self._selected:  # a finished task is open: the input starts a new one
            self.newTask()
        self._draft = {**self._draft, "goal": text}
        self._error = ""
        schedule = self.pane.schedule_form  # (66.6) this area's «Когда»
        if schedule.draft.get("when", "now") == "now":
            self.start()
            return not self._error  # a goal the form refused stays in the input
        schedule.create()
        return not schedule.error

    @Slot(str)
    def message(self, text: str) -> None:
        run_id = self._selected

        def done(result: dict[str, Any]) -> None:
            if result.get("answered"):
                self.app.flash(tr("Ответ передан агенту"))
            else:  # the hub keeps it for the agent only: the thread here remembers it
                self.runs._said.setdefault(run_id, []).append((utc_now(), text))
                self.app.flash(tr("Агент прочтёт это перед следующим шагом"))
            self._load_detail()
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.message_run(run_id, text), done,
                              lambda e: self.app.show_error(tr("Не передано: {error}", error=e)))  # fmt: skip

    @Property(list, constant=True)
    def templates(self) -> list:
        return [{"id": t[0], "name": tr(t[1])} for t in TEMPLATES]

    @Property(list, notify=changed)
    def modelChoices(self) -> list:
        """The models an autonomous task may have (Claude Code is an agent of its own)."""
        return [m for m in self.pane.pickerItems if not str(m.get("id", "")).startswith("claude-code/")]

    @Property(list, notify=changed)
    def projectChoices(self) -> list:
        chosen = set(self._draft["project_ids"])
        return [{"id": p["id"], "name": p["name"], "selected": p["id"] in chosen} for p in self.app.project_list.items]

    # ================= loading =================

    @Slot()
    def load(self) -> None:
        """The hub's tasks - everyone's - and this place's open one."""
        self.runs.load()

    def _load_detail(self) -> None:
        run_id = self._selected
        if not run_id:
            return

        def show(detail: dict[str, Any]) -> None:
            if run_id == self._selected:
                self._detail = detail
                paused = self.runs._paused
                was = run_id in paused
                (paused.add if detail.get("paused") else paused.discard)(run_id)
                self.changed.emit()
                if (run_id in paused) != was:  # every place's list says the pause
                    self.runs.tasksChanged.emit()
                else:
                    self.tasksChanged.emit()

        self.app._call(lambda: self.app.client.run_plan(run_id), show, lambda _e: None)

    def on_event(self, kind: str, payload: dict[str, Any], *, listing: bool) -> None:
        """An event of the task open here (`AgentRuns.on_event`)."""
        if kind != "run.status":
            self._load_detail()
        if not listing and kind == "run.plan":
            self._detail = {**self._detail, "plans": [*(self._detail.get("plans") or [])[:-1], payload["plan"]]
                            if payload.get("plan") else self._detail.get("plans") or []}  # fmt: skip
            self.changed.emit()

    def listed(self) -> None:
        """The hub's list read: the task this place showed before a restart is chosen again, if it is still there."""
        wanted, self._wanted = self._wanted, ""
        if wanted and self.runs.is_task(wanted):
            self.select(wanted)

    def restore(self, run_id: str) -> None:
        """(66.6) The task this place showed before a restart - once the hub's list has it."""
        self._wanted = run_id
        if self.runs._listed:
            self.listed()

    # ================= the form =================

    @Slot()
    def newTask(self) -> None:
        self._selected, self._detail, self._error, self._wanted = "", {}, "", ""
        model = self.app.role_model("executor") or self.pane.modelId
        self._draft = {**BLANK, "model_id": model, "planner_model_id": self.app.role_model("planner"),
                       "autonomy": self._level()}  # fmt: skip
        self.runs.loadAccess()  # the switch the new task starts with: whether the cloud sees programs' windows (22.3)
        self.selectionChanged.emit()
        self.changed.emit()
        self.tasksChanged.emit()

    @Slot(str)
    def select(self, run_id: str) -> None:
        """The task in this place's area - (66.6) or, open in another area of the window, that area becomes the active
        one: a task is open in one place at a time, as a chat is."""
        there = self.app.place_of_task(run_id)
        if there is not None and there is not self.pane:
            self.app.show_place(there)
            return
        self._selected, self._detail, self._error, self._wanted = run_id, {}, "", ""
        self.selectionChanged.emit()
        self.changed.emit()
        self.tasksChanged.emit()
        self._load_detail()

    def _level(self) -> str:
        """The mode a new task starts with: the one chosen last time, «Авто» at first."""
        chosen = str(self.app.settings.value(LEVEL_KEY, "free"))
        return chosen if chosen in dict((a, n) for a, n, _h in AUTONOMY) else "free"

    @Slot(str, str)
    def setField(self, name: str, value: str) -> None:
        if name in BLANK and name != "project_ids":
            self._draft = {**self._draft, name: value}
            self._error = ""
            if name == "autonomy":
                self.app.settings.setValue(LEVEL_KEY, value)
            self.changed.emit()

    @Slot(str)
    def setLevel(self, autonomy: str) -> None:
        """The open task's mode, changed on the way (to «Авто»: it stops asking before acting in a program)."""
        run_id = self._selected
        if not run_id or self.app.client is None:
            return

        def done(result: dict[str, Any]) -> None:
            name = tr(dict((a, n) for a, n, _h in AUTONOMY).get(autonomy, autonomy))
            if result.get("answered"):
                self.app.flash(tr("Режим: «{name}» — ждавший вопрос разрешён", name=name))
            else:
                self.app.flash(tr("Режим: «{name}»", name=name))
            self._load_detail()

        self.app.call_or_fail(lambda: self.app.client.set_autonomy(run_id, autonomy), done,
                              lambda e: self.app.show_error(tr("Не изменено: {error}", error=e)))  # fmt: skip

    @Slot(str, bool)
    def setFlag(self, name: str, value: bool) -> None:
        if name in ("network", "screen_cloud"):
            self._draft = {**self._draft, name: value}
            self.changed.emit()

    # ---------- what it may reach beyond projects (9.4): everyone's ----------

    @Property(list, notify=accessChanged)
    def accessFolders(self) -> list:
        return self.runs.accessFolders

    @Property(str, notify=accessChanged)
    def domainsText(self) -> str:
        return self.runs.domainsText

    @Property(bool, notify=accessChanged)
    def accessLoaded(self) -> bool:
        return self.runs.accessLoaded

    @Property(bool, notify=accessChanged)
    def accessBusy(self) -> bool:
        return self.runs.accessBusy

    @Property(str, notify=accessChanged)
    def accessNote(self) -> str:
        return self.runs.accessNote

    @Property(bool, notify=accessChanged)
    def screenCloud(self) -> bool:
        return self.runs.screenCloud

    @Slot()
    def loadAccess(self) -> None:
        self.runs.loadAccess()

    @Slot(str)
    def addFolder(self, url: str) -> None:
        self.runs.addFolder(url)

    @Slot(str)
    def removeFolder(self, path: str) -> None:
        self.runs.removeFolder(path)

    @Slot(str, bool)
    def setFolderWrite(self, path: str, write: bool) -> None:
        self.runs.setFolderWrite(path, write)

    @Slot(str, bool)
    def setFolderCloud(self, path: str, cloud: bool) -> None:
        self.runs.setFolderCloud(path, cloud)

    @Slot(bool)
    def setScreenCloud(self, on: bool) -> None:
        self.runs.setScreenCloud(on)

    @Slot(str)
    def setDomains(self, text: str) -> None:
        self.runs.setDomains(text)

    @Slot()
    def resetDomains(self) -> None:
        self.runs.resetDomains()

    @Slot(str)
    def toggleProject(self, project_id: str) -> None:
        ids = list(self._draft["project_ids"])
        self._draft = {**self._draft, "project_ids": [p for p in ids if p != project_id] if project_id in ids
                       else [*ids, project_id]}  # fmt: skip
        self.changed.emit()

    def project_removed(self, project_id: str) -> None:
        """(A4) A project the user removed leaves the form's draft - a task's, or a schedule's made from it: it had no
        box to untick there, and the hub refused it."""
        if project_id in self._draft["project_ids"]:
            self._draft = {**self._draft, "project_ids": [p for p in self._draft["project_ids"] if p != project_id]}
            self.changed.emit()

    # ---------- (75.5) a finished task as an errand ----------

    @Slot(str)
    def saveAsErrand(self, run_id: str) -> None:
        def saved(found: dict[str, Any]) -> None:
            self.app.flash(tr("Дело «{title}» сохранено — в «Делах» слева: запуск кнопкой, расписание можно добавить",
                              title=found.get("title", "")))  # fmt: skip
            self.app.schedules_view.load()

        if run_id:
            self.app.call_or_fail(lambda: self.app.client.errand_from_run(run_id), saved,
                                  lambda e: self.app.show_error(tr("Дело не сохранено: {error}", error=e)))  # fmt: skip

    # ---------- (73.7) a file the task made: its card in the report ----------

    @Slot(str)
    def openMadeFile(self, name: str) -> None:
        made_files.open_file(self.app, self._selected, name)

    @Slot(str)
    def showMadeFile(self, name: str) -> None:
        made_files.show_file(self.app, self._selected, name)

    @Slot(str, result=str)
    def saveTarget(self, name: str) -> str:
        return made_files.save_target(name)

    @Slot(str, str)
    def saveMadeFileAs(self, name: str, url: str) -> None:
        made_files.save_copy(self.app, self._selected, name, url)

    @Slot(str)
    def applyTemplate(self, template: str) -> None:
        found = next((t for t in TEMPLATES if t[0] == template), None)
        if found:
            self._draft = {**self._draft, "goal": tr(found[2]), "done_when": tr(found[3])}
            self.changed.emit()

    @Slot()
    def start(self) -> None:
        try:
            body = goal_body(self._draft)
        except ValueError as exc:
            self._error = str(exc)
            self.changed.emit()
            return

        def done(run: dict[str, Any]) -> None:
            self.app.flash(tr("Задача отдана агенту"))
            self.runs._runs = [run, *self.runs._runs]
            self.select(run["id"])
            self.runs.load()
            self.app.load_conversations()

        def failed(error: Exception) -> None:
            self._error = tr("Не началось: {error}", error=error)
            self.changed.emit()
            self.goalBack.emit(body["goal"])

        self.app.call_or_fail(lambda: self.app.client.start_autonomous(body), done, failed)

    # ================= the open task =================

    @Slot()
    def pause(self) -> None:
        self._act(lambda rid: self.app.client.pause_run(rid), tr("Пауза: агент остановится перед следующим шагом"))

    @Slot()
    def resume(self) -> None:
        self._act(lambda rid: self.app.client.resume_run(rid), tr("Агент продолжает"))

    @Slot()
    def stop(self) -> None:
        self._act(lambda rid: self.app.client.cancel_run(rid), tr("Агент остановлен"))

    def _act(self, call, said: str) -> None:
        run_id = self._selected
        if not run_id:
            return
        self.app.call_or_fail(lambda: call(run_id), lambda _r: (self.app.flash(said), self.runs.load()),
                              lambda e: self.app.show_error(tr("Не вышло: {error}", error=e)))  # fmt: skip

    @Slot(str, str)
    def answer(self, question_id: str, text: str) -> None:
        run_id = self._selected
        if not text.strip() or not run_id:
            return
        self.app.call_or_fail(lambda: self.app.client.answer_question(run_id, question_id, text.strip()),
                              lambda _r: self.runs.load(),
                              lambda e: self.app.show_error(tr("Ответ не принят: {error}", error=e)))  # fmt: skip

    @Slot(str, str)
    def editPlan(self, text: str, reason: str) -> None:
        run_id = self._selected
        steps = steps_from_text(text)
        if not steps or not run_id:
            self.app.show_error(tr("В плане нет ни одного шага"))
            return
        self.app.call_or_fail(lambda: self.app.client.edit_run_plan(run_id, steps, reason.strip()),
                              lambda _r: (self.app.flash(tr("План изменён — агент узнает перед следующим шагом")),
                                          self._load_detail()),
                              lambda e: self.app.show_error(tr("План не изменён: {error}", error=e)))  # fmt: skip

    @Slot()
    def openLog(self) -> None:
        """The whole course of work - every model's turn and tool call - as a chat."""
        if self._selected:
            run_id = self._selected
            self.app.setMode("chats")
            self.app.openChat(run_id)

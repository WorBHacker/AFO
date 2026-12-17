"""The hub's own agents in the window (stage 5, D16): profiles to make and change, tasks to give, runs to follow.

A run is a conversation, so "Открыть" shows it in the chat view with its tool calls; its approvals come to the
queue like a chat's. The panel lists the profiles, edits one at a time (a draft until saved: each save is a new
version in the hub), starts a task for the chosen profile, and lists the latest runs with their status.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from common.i18n import N_, decimal, tr

from .project_rows import local_time

if TYPE_CHECKING:
    from .controller import Controller

MODES = {"read_only": N_("только чтение"), "ask": N_("спрашивать"), "trusted": N_("доверенный")}
STATUSES = {
    "queued": (N_("в очереди"), "dots"),
    "running": (N_("работает"), "sparkle"),
    "waiting": (N_("ждёт подтверждения"), "shield"),
    "done": (N_("готово"), "check"),
    "error": (N_("ошибка"), "close"),
    "cancelled": (N_("отменён"), "stop"),
}
TOOL_LABELS = {
    "list_files": N_("смотреть папки"),
    "read_file": N_("читать файлы"),
    "search_code": N_("искать в коде"),
    "git_status": N_("git: состояние"),
    "git_diff": N_("git: изменения"),
    "terminal_output": N_("читать терминалы"),
    "list_processes": N_("смотреть процессы"),
    "find_symbol": N_("искать определения"),
    "file_outline": N_("структура файлов"),
    "edit_file": N_("править файлы"),
    "write_file": N_("записывать файлы"),
    "run_command": N_("выполнять команды"),
    "web_fetch": N_("читать страницы в сети"),
    "delegate_task": N_("давать задачи другим агентам (координатор)"),
    "delegate_tasks": N_("давать задачи пачкой, параллельно (координатор)"),
    "generate_image": N_("рисовать картинки"),  # 29.6
    "generate_video": N_("снимать видео"),  # 29.8б
    "page_check": N_("проверять свои страницы в браузере"),  # «Стабилизация», portion 5
    "git_log": N_("git: история"),  # the agents' audit, #12: these three were shown by their code names
    "web_search": N_("искать в сети"),
    "ask_user": N_("задавать вопросы пользователю"),
}
BOUNDS = {"max_steps": (N_("Шагов"), 1, 200), "max_minutes": (N_("Минут"), 1, 1440)}
BLANK = {"id": "", "name": "", "instructions": "", "model_id": "", "tools": [], "mode": "ask", "project_ids": [],
         "max_steps": 30, "max_minutes": 30, "budget_usd": None}  # fmt: skip


def profile_rows(profiles: list[dict[str, Any]], models: dict[str, str], editing: str) -> list[dict[str, Any]]:
    return [{
        "id": p["id"],
        "name": p["name"],
        "note": " · ".join(s for s in (
            models.get(p["model_id"], p["model_id"]),
            tr(MODES.get(p["mode"], p["mode"])),
            tr("проектов: {count}", count=len(p["project_ids"])) if p["project_ids"] else tr("без проектов"),
            tr("версия {version}", version=p["version"]),
        ) if s),
        "selected": p["id"] == editing,
    } for p in profiles]  # fmt: skip


def run_rows(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for r in runs:
        label, icon = STATUSES.get(r.get("shown_status") or r["status"], (r["status"], "dots"))
        label = tr(label)
        if r["status"] == "error" and r.get("detail"):
            label += f": {r['detail']}"
        parts = [r["profile_name"], local_time(r.get("created_at", ""))]
        if r.get("parent_name"):
            parts.insert(1, tr("подзадача от «{name}»", name=r["parent_name"]))
        if r.get("steps"):
            parts.append(tr("шагов {steps}", steps=r["steps"]))
        if r.get("cost_usd"):
            parts.append(f"${r['cost_usd']:.4f}")
        rows.append({
            "id": r["id"],
            "task": " ".join(r["task"].split()),
            "status": label,
            "icon": icon,
            "level": "error" if r["status"] == "error" else "warn" if r.get("shown_status") == "waiting" else "",
            "note": " · ".join(parts),
            "active": r["status"] in ("queued", "running"),
        })  # fmt: skip
    return rows


def number(text: str, low: int, high: int) -> int | None:
    try:
        value = int(text.strip())
    except ValueError:
        return None
    return value if low <= value <= high else None


class Agents(QObject):
    changed = Signal()
    runsChanged = Signal()
    draftChanged = Signal()
    finished = Signal(str, str)  # a run ended: a notice outside the window when it is not in front (D21)

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._profiles: list[dict[str, Any]] = []
        self._tools: list[str] = []
        self._default_tools: list[str] = []  # an agent with no tools chosen has these (the hub's DEFAULT_TOOLS)
        self._runs: list[dict[str, Any]] = []
        self._draft: dict[str, Any] = dict(BLANK)
        self._estimate = ""  # what a task of the chosen agent may cost (D12)

    # ================= for QML =================

    @Property(list, notify=changed)
    def profiles(self) -> list:
        models = {m["id"]: m["name"] for m in self.app.model_list}
        return profile_rows(self._profiles, models, self._draft["id"])

    @Property(list, notify=runsChanged)
    def runs(self) -> list:
        return run_rows(self._runs)

    @Property("QVariantMap", notify=draftChanged)
    def draft(self) -> dict:
        models = {m["id"]: m["name"] for m in self.app.model_list}
        d = self._draft
        return {**d, "budget": "" if d["budget_usd"] is None else f"{d['budget_usd']:g}",
                "modelName": models.get(d["model_id"], d["model_id"] or tr("выберите модель")),
                "saved": bool(d["id"])}  # fmt: skip

    @Property(str, notify=draftChanged)
    def estimate(self) -> str:
        return self._estimate

    def load_estimate(self) -> None:
        agent_id = self._draft["id"]
        self._estimate = ""
        if not agent_id:
            return

        def show(found: dict[str, Any]) -> None:
            if agent_id == self._draft["id"] and found.get("estimate_usd") is not None:
                cost = found["estimate_usd"]
                self._estimate = (tr("бесплатно (локальная модель)") if not cost else
                                  "≈ " + decimal(f"${cost:.4f}")) + f" — {found['basis']}"  # fmt: skip
                self.draftChanged.emit()

        self.app._call(lambda: self.app.client.agent_estimate(agent_id), show, lambda _e: None)

    @Property(list, notify=draftChanged)
    def toolChoices(self) -> list:
        chosen = set(self._chosen_tools())
        return [{"id": t, "name": tr(TOOL_LABELS.get(t, t)), "selected": t in chosen} for t in self._tools]

    def _chosen_tools(self) -> list[str]:
        """(A7) The agent's tools; none chosen - the hub's basic set (no delegation, no drawing), not every tool."""
        return list(self._draft["tools"]) or list(self._default_tools)

    @Property(list, notify=draftChanged)
    def projectChoices(self) -> list:
        chosen = set(self._draft["project_ids"])
        return [{"id": p["id"], "name": p["name"], "selected": p["id"] in chosen} for p in self.app.project_list.items]

    @Property(list, notify=changed)
    def modelChoices(self) -> list:
        """The models an agent may have: the hub's, not Claude Code (an agent of its own)."""
        return [m for m in self.app.pane.pickerItems if not str(m.get("id", "")).startswith("claude-code/")]

    # ================= loading =================

    @Slot()
    def load(self) -> None:
        def show(answer: tuple[dict[str, Any], list[dict[str, Any]]]) -> None:
            listing, runs = answer
            self._profiles, self._tools, self._runs = listing["agents"], listing["tools"], runs
            self._default_tools = listing.get("default_tools") or listing["tools"]  # a hub before A7: all, as it said
            if self._draft["id"] and all(p["id"] != self._draft["id"] for p in self._profiles):
                self._draft = dict(BLANK)
            if not self._draft["id"] and not self._draft["name"] and self._profiles:
                self._draft = dict(self._profiles[0])
            self.load_estimate()
            self.changed.emit()
            self.runsChanged.emit()
            self.draftChanged.emit()

        self.app._call(lambda: (self.app.client.agents(), self.app.client.runs()), show, lambda _e: None)

    def load_runs(self) -> None:
        def show(runs: list[dict[str, Any]]) -> None:
            self._runs = runs
            self.runsChanged.emit()

        self.app._call(lambda: self.app.client.runs(), show, lambda _e: None)

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "agents.changed":
            self.load()
        elif kind == "project.removed":
            # (the agents' audit, #7) the draft is a copy made when the profile was opened: the project stayed in it
            # with no box to untick, and «Сохранить» was refused. The hub reads the profiles without it already
            gone = payload.get("id", "")
            for held in (self._draft, *self._profiles):
                held["project_ids"] = [p for p in held.get("project_ids") or [] if p != gone]
            self.draftChanged.emit()
        elif kind.startswith("run.") or (kind.startswith("approval.") and self._runs):
            self.load_runs()
            if kind == "run.finished":
                run = payload.get("run") or {}
                label = tr(STATUSES.get(run.get("status", ""), ("", ""))[0])
                said = tr("Агент «{name}»: {status}", name=run.get("profile_name", ""), status=label)
                self.app.flash(said, error=run.get("status") == "error")
                self.finished.emit(said, " ".join(str(run.get("detail") or run.get("task", "")).split())[:200])

    # ================= the draft =================

    @Slot()
    def newProfile(self) -> None:
        self._draft = {**BLANK, "model_id": self.app.role_model("agents")}  # the agents' model (D39), if set
        self.changed.emit()
        self.draftChanged.emit()

    @Slot(str)
    def editProfile(self, profile_id: str) -> None:
        found = next((p for p in self._profiles if p["id"] == profile_id), None)
        if found is not None:
            self._draft = dict(found)
            self.load_estimate()
            self.changed.emit()
            self.draftChanged.emit()

    @Slot(str, str)
    def setField(self, name: str, value: str) -> None:
        if name in ("name", "instructions"):
            self._draft[name] = value
        elif name == "mode" and value in MODES:
            self._draft["mode"] = value
        elif name == "model_id":
            self._draft["model_id"] = value
        elif name in BOUNDS:
            label, low, high = BOUNDS[name]
            if (n := number(value, low, high)) is None:
                # (the agents' audit, #12) said, and the field drawn again with the number that is kept: it went on
                # showing «500» in silence, and «Сохранить» saved the old 30
                self.app.flash(tr("{label}: целое число от {low} до {high}", label=tr(label), low=low, high=high),
                               error=True)  # fmt: skip
            else:
                self._draft[name] = n
        elif name == "budget":
            try:
                self._draft["budget_usd"] = float(value.replace(",", ".")) if value.strip() else None
            except ValueError:
                self.app.flash(tr("Бюджет: нужно число, например 0,5"), error=True)
        else:
            return
        self.draftChanged.emit()

    @Slot(str)
    def toggleTool(self, tool: str) -> None:
        chosen = self._chosen_tools()  # [] means the basic set: start from it
        chosen = [t for t in chosen if t != tool] if tool in chosen else [*chosen, tool]
        if not chosen:  # (A7) an empty list would be the basic set again, not «none»
            self.app.flash(tr("У агента должен остаться хоть один инструмент"), error=True)
            self.draftChanged.emit()
            return
        self._draft["tools"] = [t for t in self._tools if t in chosen]
        self.draftChanged.emit()

    @Slot(str)
    def toggleProject(self, project_id: str) -> None:
        ids = list(self._draft["project_ids"])
        self._draft["project_ids"] = [p for p in ids if p != project_id] if project_id in ids else [*ids, project_id]
        self.draftChanged.emit()

    @Slot()
    def save(self) -> None:
        body = {k: self._draft[k] for k in BLANK if k != "id"}
        profile_id = self._draft["id"]

        def done(profile: dict[str, Any]) -> None:
            self._draft = dict(profile)
            self.app.flash(tr("Агент «{name}» сохранён, версия {version}", name=profile["name"],
                              version=profile["version"]))  # fmt: skip
            self.load()

        def failed(error: Exception) -> None:
            self.app.show_error(tr("Агент не сохранён: {error}", error=error))

        self.app._call(lambda: self.app.client.save_agent(body, profile_id or None), done, failed)

    @Slot()
    def deleteProfile(self) -> None:
        profile_id, name = self._draft["id"], self._draft["name"]
        if not profile_id:
            return

        def decide(yes: bool) -> None:
            if yes:
                self._draft = dict(BLANK)
                self.app._call(lambda: self.app.client.delete_agent(profile_id), lambda _r: self.load())

        self.app._ask(tr("Удалить агента «{name}»?", name=name), tr("Его прогоны останутся в списке чатов."),
                      tr("Удалить"), decide)  # fmt: skip

    # ================= runs =================

    @Slot(str, result=bool)
    def startRun(self, task: str) -> bool:
        """The task goes to the agent of the form. False: not given - the form keeps it."""
        profile_id = self._draft["id"]
        if not profile_id or not task.strip():
            return False
        saved = next((p for p in self._profiles if p["id"] == profile_id), None)
        if saved is not None and any(self._draft[k] != saved.get(k) for k in BLANK if k != "id"):
            # (the agents' audit, #12) the hub runs the agent as it is saved; the form showed the unsaved one - a
            # task «для «…»» went with another name, model or rights than the user saw
            said = tr("Сначала сохраните агента «{name}»: в нём есть несохранённые правки, задача пошла бы по "
                      "сохранённой версии", name=self._draft["name"] or saved["name"])  # fmt: skip
            self.app.flash(said, error=True)
            return False

        def done(run: dict[str, Any]) -> None:
            self.app.flash(tr("Задача отдана агенту «{name}»", name=run["profile_name"]))
            self.load_runs()
            self.app.load_conversations()

        def failed(error: Exception) -> None:
            self.app.show_error(tr("Прогон не начался: {error}", error=error))

        self.app._call(lambda: self.app.client.start_run(profile_id, task), done, failed)
        return True

    @Slot(str)
    def cancelRun(self, run_id: str) -> None:
        self.app._call(lambda: self.app.client.cancel_run(run_id), lambda _r: self.load_runs(),
                       lambda error: self.app.show_error(tr("Не остановлен: {error}", error=error)))  # fmt: skip

    @Slot(str)
    def openRun(self, run_id: str) -> None:
        self.app.setMode("chats")
        self.app.openChat(run_id)

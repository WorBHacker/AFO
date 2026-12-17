"""Schedules in the window (stage 9.7, Q23): the new-task form's «Когда» - now, by time, by an event - and the list of
schedules in the Agent mode's sidebar; the quiet hours in Settings. A schedule is the form's goal with a trigger; the
hub starts it (`hub/schedule.py`). Notices that come in the quiet hours wait for the morning here too. (66.6) The
form's «Когда» is each place's (`ScheduleForm`), as its task's form is; the list and the quiet hours are everyone's.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from common.i18n import N_, tr
from hub.schedule import QUIET_DEFAULT, quiet_until

from .autonomy import goal_body

if TYPE_CHECKING:
    from .chat_pane import ChatPane
    from .controller import Controller

DAYS = [N_("пн"), N_("вт"), N_("ср"), N_("чт"), N_("пт"), N_("сб"), N_("вс")]
WHEN = [{"id": "now", "name": N_("Сейчас")}, {"id": "time", "name": N_("По времени")},
        {"id": "event", "name": N_("По событию")}]  # fmt: skip
EVERY = [{"id": "day", "name": N_("Каждый день")}, {"id": "weekdays", "name": N_("По дням недели")},
         {"id": "hours", "name": N_("Каждые N часов")}]  # fmt: skip
EVENTS = [{"id": "file", "name": N_("Новый файл в папке")}, {"id": "telegram", "name": N_("Сообщение боту")},
          {"id": "mail", "name": N_("Новое письмо")}]  # fmt: skip
BLANK = {"when": "now", "every": "day", "at": "09:00", "days": [1, 2, 3, 4, 5], "hours": "6", "event": "file",
         "folder": "", "pattern": "*", "contains": "", "words": "", "computer": False}  # fmt: skip


def options(found: list[dict[str, str]]) -> list[dict[str, str]]:
    """A choice's options with their names in the window's language."""
    return [{**option, "name": tr(option["name"])} for option in found]


def trigger_text(trigger: dict[str, Any]) -> str:
    match trigger.get("kind"):
        case "time" if trigger.get("every") == "hours":
            return tr("каждые {hours} ч", hours=trigger["hours"])
        case "time" if trigger.get("every") == "weekdays":
            days = ", ".join(tr(DAYS[d - 1]) for d in trigger.get("days") or [])
            return tr("по {days} в {at}", days=days, at=trigger["at"])
        case "time":
            return tr("каждый день в {at}", at=trigger["at"])
        case "file":
            return tr("новый файл {pattern} в {folder}", pattern=trigger.get("pattern") or "*",
                      folder=trigger.get("folder", ""))  # fmt: skip
        case "telegram":
            words = trigger.get("contains") or ""
            return tr("сообщение боту со словами «{words}»", words=words) if words else tr("любое сообщение боту")
        case "mail":
            words = trigger.get("words") or ""
            return tr("новое письмо со словами «{words}»", words=words) if words else tr("любое новое письмо")
        case "button":  # (75.4) an errand started only when pressed
            return tr("по кнопке")
    return str(trigger.get("kind") or "")


def when_text(item: dict[str, Any], now: datetime) -> str:
    """The next start in words: «сегодня в 09:00», «завтра в 07:30», «ждёт конца тихих часов (08:00)»."""
    blank = [name for name, value in (item.get("params") or {}).items() if not value]
    if blank:  # (75.4) an errand with a blank to fill: by its names in the window's language
        named = item.get("labels") or {}
        return tr("заполните: {names}", names=", ".join(named.get(b, b) for b in blank))
    if not item.get("enabled"):
        return tr("выключено")
    if (item.get("trigger") or {}).get("kind") == "button":
        return tr("запуск кнопкой")
    if item.get("waiting_until"):
        return tr("ждёт конца тихих часов ({time})", time=item["waiting_until"][11:16])
    if item.get("pending"):
        return tr("событие ждёт запуска")
    if not item.get("next_at"):
        return tr("ждёт события")
    at = datetime.fromisoformat(item["next_at"])
    if at.date() == now.date():
        return tr("сегодня в {at:%H:%M}", at=at)
    if at.date() == (now + timedelta(days=1)).date():
        return tr("завтра в {at:%H:%M}", at=at)
    return tr("{day} {at:%d.%m} в {at:%H:%M}", day=tr(DAYS[at.isoweekday() - 1]), at=at)


def schedule_rows(items: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    return [{"id": s["id"], "title": s["title"], "trigger": trigger_text(s["trigger"]), "when": when_text(s, now),
             "enabled": bool(s["enabled"]), "computer": bool(s.get("computer")), "error": s.get("last_error") or "",
             "lastRun": s.get("last_run_id") or "",
             "params": [{"name": k, "label": (s.get("labels") or {}).get(k, k), "value": v}
                        for k, v in (s.get("params") or {}).items()]}  # (75.4) its blanks
            for s in items]  # fmt: skip


def trigger_body(draft: dict[str, Any]) -> dict[str, Any]:
    """The «Когда» part as the hub's trigger; ValueError with what is wrong."""
    if draft["when"] == "time":
        if draft["every"] == "hours":
            try:
                hours = int(str(draft["hours"]).strip())
            except ValueError:
                raise ValueError(tr("Каждые N часов: нужно целое число")) from None
            return {"kind": "time", "every": "hours", "hours": hours}
        body = {"kind": "time", "every": draft["every"], "at": str(draft["at"]).strip()}
        if draft["every"] == "weekdays":
            if not draft["days"]:
                raise ValueError(tr("Отметьте хотя бы один день недели"))
            body["days"] = sorted(draft["days"])
        return body
    if draft["event"] == "file":
        if not str(draft["folder"]).strip():
            raise ValueError(tr("Выберите папку, в которой ждать новые файлы"))
        return {"kind": "file", "folder": str(draft["folder"]).strip(), "pattern": str(draft["pattern"]).strip()}
    if draft["event"] == "mail":
        return {"kind": "mail", "words": str(draft["words"]).strip()}
    return {"kind": "telegram", "contains": str(draft["contains"]).strip()}


_BLANK = re.compile(r"\{[^{}]*\}")


def errand_card(errand: dict[str, Any]) -> dict[str, Any]:
    """(Д16.3) A built-in errand as its card says it: its goal's blanks by their names - «папки [папка]», not the
    «{folder}» the hub keeps to fill -, and what it needs as a sentence of its own: «Нужна почта», not «Нужно: нужна
    почта» (the hub's words begin with «нужна»)."""
    goal = str(errand.get("goal") or "")
    for blank in errand.get("params") or []:  # {id, name} from the hub; a bare key names itself
        key, name = (blank, blank) if isinstance(blank, str) else (blank.get("id", ""), blank.get("name", ""))
        goal = goal.replace("{" + str(key) + "}", f"[{name}]")
    needs = ", ".join(errand.get("missing") or [])
    return {**errand, "goalShown": _BLANK.sub("[…]", goal), "needText": needs[:1].upper() + needs[1:]}


class SchedulesView(QObject):
    changed = Signal()  # the list
    # the quiet hours - only when they change, or a refusal puts the saved ones back (the settings' audit, Н36: every
    # schedule's event redrew the fields over what was being typed)
    quietChanged = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self._builtin: list[dict[str, Any]] = []  # (75.7) the ready errands
        self.app = app
        self._items: list[dict[str, Any]] = []
        self._quiet: dict[str, Any] = dict(QUIET_DEFAULT)

    # ---------- for QML ----------

    @Property(list, notify=changed)
    def items(self) -> list:
        return schedule_rows(self._items, datetime.now())

    @Property("QVariantMap", notify=quietChanged)
    def quiet(self) -> dict:
        return dict(self._quiet)

    @Property(str, notify=quietChanged)
    def quietText(self) -> str:
        if not self._quiet.get("enabled"):
            return tr("Тихих часов нет: задачи по расписанию начинаются в любое время")
        return tr("С {start} до {end} задачи не начинаются, а сообщения агента ждут утра", start=self._quiet["from"],
                  end=self._quiet["to"])  # fmt: skip

    def quiet_now(self) -> bool:
        return quiet_until(self._quiet, datetime.now()) is not None

    # ---------- the list ----------

    @Slot()
    def load(self) -> None:
        if self.app.client is not None:
            self.load_builtin()  # (75.7) the ready errands, what each needs
        self._load()

    def _load(self, *, again: bool = False) -> None:
        """`again`: the quiet hours are said even unchanged - a refused time in a field gives way to the saved one."""
        if self.app.client is None:
            return

        def show(data: dict[str, Any]) -> None:
            self._items = data.get("schedules", [])
            quiet = {**QUIET_DEFAULT, **(data.get("quiet") or {})}
            self.changed.emit()
            if again or quiet != self._quiet:
                self._quiet = quiet
                self.quietChanged.emit()

        self.app._call(lambda: self.app.client.schedules(), show, lambda _e: None)

    def _change(self, call, said: str = "") -> None:
        def ok(_result: Any) -> None:
            if said:
                self.app.flash(said)
            self.load()

        self.app.call_or_fail(call, ok, lambda e: self.app.show_error(tr("Не вышло: {error}", error=e)))

    @Slot(str, bool)
    def setEnabled(self, sid: str, enabled: bool) -> None:
        self._change(lambda: self.app.client.set_schedule(sid, enabled=enabled),
                     tr("Расписание включено") if enabled else tr("Расписание выключено"))  # fmt: skip

    # ---------- (75.4, 75.7) errands: their blanks, the built-in ones ----------

    @Property(list, notify=changed)
    def builtin(self) -> list:
        return self._builtin

    def load_builtin(self) -> None:
        def show(found: dict[str, Any]) -> None:
            self._builtin = [errand_card(e) for e in found.get("errands") or []]
            self.changed.emit()

        self.app._call(self.app.client.builtin_errands, show, lambda _e: None)

    @Slot(str)
    def addBuiltin(self, errand_id: str) -> None:
        """«Добавить»: the ready errand as the person's own, turned off till its blanks are filled."""

        def added(found: dict[str, Any]) -> None:
            self.app.flash(tr("Дело «{title}» добавлено — заполните его и включите", title=found.get("title", "")))
            self._load()
            self.load_builtin()

        self.app.call_or_fail(lambda: self.app.client.add_builtin_errand(errand_id), added,
                              lambda e: self.app.show_error(tr("Не добавлено: {error}", error=e)))  # fmt: skip

    @Slot(str, "QVariantMap")
    def setParams(self, sid: str, params: dict) -> None:
        """The errand's blanks filled; one with all of them filled is turned on."""
        filled = {str(k): " ".join(str(v or "").split()) for k, v in dict(params).items()}
        body = {"params": filled, **({"enabled": True} if filled and all(filled.values()) else {})}
        self._change(lambda: self.app.client.set_schedule(sid, **body), tr("Дело сохранено"))

    @Slot(str)
    def runNow(self, sid: str) -> None:
        def started(result: dict[str, Any]) -> None:
            self.app.flash(tr("Задача по расписанию запущена сейчас"))
            self.load()
            self.app.agent_runs.load()
            self.app.open_task(result["run_id"])  # (66.6) where it is open, or in the agent's area

        self.app.call_or_fail(lambda: self.app.client.run_schedule(sid), started,
                              lambda e: self.app.show_error(tr("Не запущено: {error}", error=e)))  # fmt: skip

    @Slot(str)
    def remove(self, sid: str) -> None:
        title = next((s["title"] for s in self._items if s["id"] == sid), "")

        def decide(yes: bool) -> None:
            if yes:
                self._change(lambda: self.app.client.delete_schedule(sid), tr("Расписание удалено"))

        self.app._ask(tr("Удалить расписание «{title}»?", title=title), tr("Начатые им задачи останутся в списке."),
                      tr("Удалить"), decide)  # fmt: skip

    @Slot(bool, str, str)
    def setQuiet(self, enabled: bool, start: str, end: str) -> None:
        change = {"enabled": enabled, "from": start.strip(), "to": end.strip()}
        if all(self.quiet.get(k) == v for k, v in change.items()):
            return  # a field left without a change

        def saved(_result: Any) -> None:
            self.app.flash(tr("Тихие часы сохранены"))
            self.load()

        def refused(error: Exception) -> None:  # the saved hours back into the fields (Н35): a refused time held them
            self.app.show_error(tr("Не вышло: {error}", error=error))
            self._load(again=True)

        self.app.call_or_fail(lambda: self.app.client.set_quiet(**change), saved, refused)

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "schedule.started":
            title = (payload.get("schedule") or {}).get("title", "")
            self.app.flash(tr("По расписанию начата задача «{title}»", title=title))
            self.app.agent_runs.load()
        self.load()


class ScheduleForm(QObject):
    """(66.6) A place's new task's «Когда»: now, by time, by an event - each area of the Agent mode its own, as its
    task's form is (`AutonomyView`); the area reads it as `Schedules`. The list and the quiet hours are everyone's
    (`SchedulesView`)."""

    draftChanged = Signal()
    quietChanged = Signal()  # the quiet hours' words under the form

    def __init__(self, app: Controller, pane: ChatPane):
        super().__init__(pane)
        self.app = app
        self.pane = pane
        self._draft: dict[str, Any] = {**BLANK, "days": list(BLANK["days"])}
        self._error = ""
        app.schedules_view.quietChanged.connect(self.quietChanged)

    @Property("QVariantMap", notify=draftChanged)
    def draft(self) -> dict:
        return {**self._draft, "dayFlags": [d in self._draft["days"] for d in range(1, 8)]}

    @Property(str, notify=draftChanged)
    def error(self) -> str:
        return self._error

    @Property(list, constant=True)
    def whenOptions(self) -> list:
        return options(WHEN)

    @Property(list, constant=True)
    def everyOptions(self) -> list:
        return options(EVERY)

    @Property(list, constant=True)
    def eventOptions(self) -> list:
        return options(EVENTS)

    @Property(list, constant=True)
    def dayNames(self) -> list:
        return [tr(day) for day in DAYS]

    @Property(str, notify=quietChanged)
    def quietText(self) -> str:
        return self.app.schedules_view.quietText

    # ---------- the form's «Когда» ----------

    @Slot()
    def reset(self) -> None:
        self._draft, self._error = {**BLANK, "days": list(BLANK["days"])}, ""
        self.draftChanged.emit()

    @Slot(str, str)
    def setField(self, name: str, value: str) -> None:
        if name in BLANK and name not in ("days", "computer"):
            self._draft = {**self._draft, name: value}
            self._error = ""
            self.draftChanged.emit()

    @Slot(int)
    def toggleDay(self, day: int) -> None:
        days = set(self._draft["days"]) ^ {day}
        self._draft = {**self._draft, "days": sorted(d for d in days if 1 <= d <= 7)}
        self.draftChanged.emit()

    @Slot(bool)
    def setComputer(self, value: bool) -> None:
        self._draft = {**self._draft, "computer": value}
        self.draftChanged.emit()

    @Slot(str)
    def chooseFolder(self, url: str) -> None:
        from PySide6.QtCore import QUrl

        self.setField("folder", QUrl(url).toLocalFile() if url.startswith("file:") else url)

    @Slot()
    def create(self) -> None:
        """The form's goal with this trigger, as a schedule."""
        try:
            goal = goal_body(self.pane.autonomy_view._draft)
            trigger = trigger_body(self._draft)
        except ValueError as exc:
            self._error = str(exc)
            self.draftChanged.emit()
            return
        body = {"title": goal["goal"][:80], "goal": goal, "trigger": trigger, "computer": self._draft["computer"]}

        def done(found: dict[str, Any]) -> None:
            self.app.flash(tr("Запланировано: {trigger}", trigger=trigger_text(found["trigger"])))
            self.reset()
            self.app.schedules_view.load()

        def failed(error: Exception) -> None:
            self._error = tr("Не запланировано: {error}", error=error)
            self.draftChanged.emit()

        self.app.call_or_fail(lambda: self.app.client.add_schedule(body), done, failed)

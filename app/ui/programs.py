"""The programs the autonomous agent may control (D43): the list with each program's decision, and a question about
every program the hub finds after its first look.

The question comes from the list itself: a program is asked about while it is fresh and undecided, so one found
while the window was closed is asked about when it opens. After the first look there is one offer instead of a
question per program: "found N programs, choose what the agent may use".

On a Mac the agent at the desktop needs two of the Mac's own permissions as well (M5.3б): the sheet names them in the
Mac's own words, says which are given, and «Разрешить» asks the Mac, then opens its settings there.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from common.i18n import N_, tr

from .feed_rows import moment
from .models import RowModel

if TYPE_CHECKING:
    from .controller import Controller

FILTERS = [
    ("all", N_("Все")),
    ("allowed", N_("Разрешены")),
    ("denied", N_("Запрещены")),
    ("undecided", N_("Не решены")),  # as «Разрешены», «Запрещены» beside it (Д16.3)
    ("new", N_("Новые")),
]
ROLES = ["key", "id", "name", "detail", "path", "decision", "fresh", "removed", "manual"]
KIND_NOTES = {"store": "Microsoft Store", "manual": N_("добавлена вручную"), "game": N_("игра Steam"),
              "window": N_("найдена по открытому окну")}  # fmt: skip


def matches(program: dict[str, Any], view: str) -> bool:
    decision = program.get("decision")
    return {
        "all": True,
        "allowed": decision == "allow",
        "denied": decision == "deny",
        "undecided": decision is None,
        "new": bool(program.get("fresh")) and decision is None,
    }.get(view, True)


def visible(program: dict[str, Any]) -> bool:
    """A program the last look did not find is shown only while its decision is worth seeing."""
    return not program.get("removed") or program.get("decision") is not None


def detail_of(program: dict[str, Any]) -> str:
    parts = [program.get("publisher", ""), program.get("version", ""), tr(KIND_NOTES.get(program.get("kind", ""), ""))]
    if program.get("removed"):
        parts.append(tr("не найдена на компьютере"))
    return " · ".join(p for p in parts if p)


def program_rows(programs: list[dict[str, Any]], view: str, query: str) -> list[dict[str, Any]]:
    wanted = query.casefold().strip()
    out = []
    for p in programs:
        if not visible(p) or not matches(p, view):
            continue
        if wanted and wanted not in f"{p['name']} {p.get('publisher', '')} {p.get('exe', '')}".casefold():
            continue
        out.append({
            "key": p["id"],
            "id": p["id"],
            "name": p["name"],
            "detail": detail_of(p),
            "path": p.get("exe") or p.get("folder") or p.get("aumid") or "",
            "decision": p.get("decision") or "",
            "fresh": bool(p.get("fresh")) and p.get("decision") is None,
            "removed": bool(p.get("removed")),
            "manual": p.get("kind") == "manual",
        })  # fmt: skip
    return out


def access_rows(permissions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The Mac's permissions for the sheet: each with a note - given, or not and what it waits for («Screen Recording»
    works only once AFO starts again: the hub keeps running while the window is closed, D2)."""
    out = []
    for p in permissions:
        if p.get("given"):
            note = tr("разрешено")
        elif p.get("restart"):
            note = tr("не разрешено · заработает, когда AFO запустится заново: «Выход» в строке меню")
        else:
            note = tr("не разрешено")
        out.append({"kind": p["kind"], "name": p.get("name") or p["kind"], "given": bool(p.get("given")), "note": note})
    return out


def counts(programs: list[dict[str, Any]]) -> dict[str, int]:
    shown = [p for p in programs if visible(p)]
    return {key: sum(1 for p in shown if matches(p, key)) for key, _ in FILTERS}


def questions(programs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The programs to ask about: new since the first look, still undecided, still there - oldest first."""
    fresh = [p for p in programs if p.get("fresh") and p.get("decision") is None and not p.get("removed")]
    fresh.sort(key=lambda p: p.get("first_seen", ""))
    return [
        {"id": p["id"], "name": p["name"], "detail": detail_of(p), "path": p.get("exe") or p.get("folder") or ""}
        for p in fresh
    ]


class Programs(QObject):
    changed = Signal()  # the list, its counts, the look's state
    pendingChanged = Signal()  # the questions about new programs, the offer after the first look
    accessChanged = Signal()  # the desktop's own permissions (a Mac's)
    requested = Signal(str, str)  # a notice outside the window: a new program to decide about (D21)

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self.rows = RowModel(self, roles=ROLES)
        self._programs: list[dict[str, Any]] = []
        self._view = "all"
        self._query = ""
        self._scanning = False
        self._scanned_at = ""
        self._error = ""
        self._offer = 0
        self._pending: list[dict[str, Any]] = []
        self._access: dict[str, Any] = {"needed": False, "permissions": []}
        self._deciding: dict[str, str | None] = {}  # program id -> the decision last clicked, while one is on its way

    # ================= properties for QML =================

    @Property(QObject, constant=True)
    def rowModel(self) -> RowModel:
        return self.rows

    @Property(list, notify=changed)
    def filters(self) -> list:
        found = counts(self._programs)
        return [{"id": key, "name": f"{tr(name)} {found[key]}" if found[key] else tr(name)} for key, name in FILTERS]

    @Property(str, notify=changed)
    def view(self) -> str:
        return self._view

    @Property(bool, notify=changed)
    def scanning(self) -> bool:
        return self._scanning

    @Property(str, notify=changed)
    def status(self) -> str:
        if self._scanning:
            return tr("Ищу программы…")
        if self._error:
            return tr("Поиск программ не удался: {error}", error=self._error)
        if not self._scanned_at and not self._programs:
            return tr("Хаб ещё не искал программы")
        allowed = sum(1 for p in self._programs if p.get("decision") == "allow" and visible(p))
        # its day too when it is not today, not a bare «20:00» (Д16.4)
        when = tr("Последний поиск — {time}. ", time=moment(self._scanned_at)) if self._scanned_at else ""
        return when + tr(
            "Агенту разрешено программ: {count}. Не решённую агент без вас не трогает — откроет, только спросив; в "
            "режиме «Полный» он управляет любой, кроме запрещённых.",
            count=allowed,
        )

    @Property(bool, notify=changed)
    def empty(self) -> bool:
        return not self.rows.rows

    @Property(list, notify=pendingChanged)
    def pending(self) -> list:
        return self._pending

    @Property(int, notify=pendingChanged)
    def offer(self) -> int:
        """After the first look: how many programs it found, until the list was offered (0: no offer)."""
        return self._offer

    @Property(bool, notify=accessChanged)
    def accessNeeded(self) -> bool:
        """The desktop needs the computer's own permissions for the agent: a Mac's two (Windows: none)."""
        return bool(self._access.get("needed"))

    @Property(list, notify=accessChanged)
    def access(self) -> list:
        return access_rows(self._access.get("permissions") or [])

    @Property(str, notify=accessChanged)
    def accessIntro(self) -> str:
        where = next((p.get("where") for p in self._access.get("permissions") or [] if p.get("where")), "")
        # the place first: the note is one line, cut at its end (Д4.6) - it was cut right at «→» (the Mac's shots, М13)
        return tr("«Системные настройки» → «{where}» — там macOS разрешает агенту видеть окна и нажимать в них.",
                  where=where or "Privacy & Security")  # fmt: skip

    # ================= loading =================

    @Slot()
    def load(self) -> None:
        self.app._call(lambda: self.app.client.programs(), self._show, lambda _e: None)

    def _show(self, answer: dict[str, Any]) -> None:
        deciding = dict(self._deciding)  # a choice still on its way shows as clicked, not as the hub had it before
        self._programs = [{**p, "decision": deciding[p["id"]], "fresh": False} if p.get("id") in deciding else p
                          for p in answer.get("programs") or []]  # fmt: skip
        self._scanning = bool(answer.get("scanning"))
        self._scanned_at = answer.get("scanned_at") or self._scanned_at
        self._error = answer.get("error") or ""
        offer = int((answer.get("offer") or {}).get("count", 0))
        offered, self._offer = self._offer != offer, offer
        self._refresh()
        self._ask(changed=offered)

    @Slot()
    def loadAccess(self) -> None:
        """When the sheet opens and when AFO comes back to the front (from the Mac's settings): read again."""
        self.app._call(lambda: self.app.client.computer_access(), self._show_access, lambda _e: None)

    def _show_access(self, answer: dict[str, Any]) -> None:
        if answer != self._access:
            self._access = answer
            self.accessChanged.emit()

    @Slot(str)
    def askAccess(self, kind: str) -> None:
        """«Разрешить»: the Mac asks in its own window and puts AFO in the setting's list; its settings open there."""
        self.app._call(
            lambda: self.app.client.ask_computer_access(kind),
            lambda _r: self.loadAccess(),
            lambda error: self.app.show_error(tr("Разрешение не запрошено: {error}", error=error)),
        )

    def _refresh(self) -> None:
        self.rows.sync(program_rows(self._programs, self._view, self._query))
        self.changed.emit()

    def _ask(self, *, changed: bool = False) -> None:
        pending = questions(self._programs)
        if changed or pending != self._pending:
            self._pending = pending
            self.pendingChanged.emit()

    @Slot()
    def scan(self) -> None:
        self._scanning = True
        self.changed.emit()

        def failed(error: Exception) -> None:
            self._scanning = False
            self._error = str(error)
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.scan_programs(), None, failed)

    @Slot(str)
    def setView(self, view: str) -> None:
        if view in dict(FILTERS) and view != self._view:
            self._view = view
            self._refresh()

    @Slot(str)
    def setQuery(self, query: str) -> None:
        if query != self._query:
            self._query = query
            self._refresh()

    # ================= decisions =================

    @Slot(str, str)
    def decide(self, program_id: str, decision: str) -> None:
        """allow / deny / "" (not decided). The list shows it at once; if the hub refuses, it is read again. One call
        per program at a time (the settings' audit, Н42 a: two quick clicks raced on the window's pool, and the hub
        could keep the first): a click while one is on its way is sent when it answers - the last one only."""
        value = decision or None
        self._programs = [
            {**p, "decision": value, "fresh": False} if p["id"] == program_id else p for p in self._programs
        ]
        self._refresh()
        self._ask()
        if program_id in self._deciding:
            self._deciding[program_id] = value
        else:
            self._send_decision(program_id, value)

    def _send_decision(self, program_id: str, value: str | None) -> None:
        self._deciding[program_id] = value

        def done(_result: Any) -> None:
            wanted = self._deciding.pop(program_id, value)
            if wanted != value:  # clicked again meanwhile
                self._send_decision(program_id, wanted)

        def failed(error: Exception) -> None:  # what waited was a choice made on a list the hub did not take
            self._deciding.pop(program_id, None)
            self.app.show_error(tr("Решение не сохранено: {error}", error=error))
            self.load()

        if not self.app._call(lambda: self.app.client.decide_program(program_id, value), done, failed):
            self._deciding.pop(program_id, None)

    @Slot(str)
    def later(self, program_id: str) -> None:
        """Not now: no longer asked; it stays undecided (no)."""
        self._programs = [{**p, "fresh": False} if p["id"] == program_id else p for p in self._programs]
        self._refresh()
        self._ask()
        self.app._call(lambda: self.app.client.put_off_program(program_id), None, lambda _e: self.load())

    @Slot(str)
    def addProgram(self, url: str) -> None:
        """An .exe from a file dialog (a file:// URL) or a path."""
        path = QUrl(url).toLocalFile() if url.startswith("file:") else url
        if not path:
            return

        def done(program: dict[str, Any]) -> None:
            self.app.flash(tr("Программа «{name}» в списке — решите, можно ли агенту", name=program["name"]))
            self.load()

        def failed(error: Exception) -> None:
            if getattr(error, "code", None) == "system_part":  # a part of macOS itself: never the agent's (M5.4)
                name = getattr(error, "data", {}).get("name", "")
                self.app.show_error(tr("«{name}» — часть самой macOS, агенту она не даётся", name=name))
                return
            self.app.show_error(tr("Программа не добавлена: {error}", error=error))

        self.app._call(lambda: self.app.client.add_program(path), done, failed)

    @Slot(str)
    def removeProgram(self, program_id: str) -> None:
        self.app._call(lambda: self.app.client.remove_program(program_id), lambda _r: self.load())

    @Slot()
    def dismissOffer(self) -> None:
        self._offer = 0
        self.pendingChanged.emit()
        self.app._call(lambda: self.app.client.dismiss_programs_offer(), None, lambda _e: None)

    @Slot()
    def openList(self) -> None:
        """The offer's "choose": the list, with the undecided first in view."""
        if self._offer:
            self.dismissOffer()
        self.setView("undecided" if counts(self._programs)["undecided"] else "all")
        self.app.uiRequested.emit("programs")

    # ================= the hub's events =================

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "programs.scanning":
            self._scanning = True
            self.changed.emit()
        elif kind == "programs.found":
            found = payload.get("programs") or []
            if found:
                names = ", ".join(p.get("name", "") for p in found[:3]) + ("…" if len(found) > 3 else "")
                title = tr("Новая программа") if len(found) == 1 else tr("Новые программы: {count}", count=len(found))
                self.requested.emit(title, tr("{names} — разрешить автономному агенту?", names=names))
            self.load()
        elif kind in ("programs.scanned", "program.decided"):
            self.load()

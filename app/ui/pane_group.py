"""(66.3) A window's places: the main window's, or a chat's own window's.

Each window shows its places side by side (PaneArea.qml), and its areas read it as `Panes`: the places in their order,
the active one (framed, the keyboard's), its question, the shares the lines between its areas were dragged to. The
main window's navigator, Ctrl+N and the palette are for the main group's active place (`Controller.pane`); a chat's
own window has no navigator - its keys and its menus are its own group's.

A place stays in the window it was made in: a chat taken to another window is closed in one place and opened in a new
one (`Controller.openApart`) - its draft, its files and its answer going on are the controller's, by the chat.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from common.i18n import N_

from .models import RowModel

if TYPE_CHECKING:
    from .chat_pane import ChatPane
    from .controller import Controller

# chats side by side in a window: this many at most - two columns of two in a window as wide as a screen (66.2)
MAX_PANES = 4
NO_MORE_PANES = N_("Рядом помещается не больше четырёх чатов")


class PaneGroup(QObject):
    panesChanged = Signal()  # a place opened beside the others, or closed
    activeChanged = Signal()  # another place is the active one
    questionChanged = Signal()  # a question asked in this window, or the one it showed answered
    pinnedChanged = Signal()  # «поверх всех»
    sharesChanged = Signal()  # the lines between its areas, dragged

    def __init__(self, app: Controller, key: int):
        super().__init__(app)
        self.app = app
        self.key = key  # 0 - the main window; a chat's own window - its number, kept between runs in that order
        self.places: list[ChatPane] = []
        self.active: ChatPane | None = None
        self.model = RowModel(self, ["key", "pane"])  # the places row by row: a place that stays keeps its view
        # the questions asked in this window (Controller._ask): the first is shown, the next once it is answered - with
        # one question at a time a second one took the first's place, and its answer was lost (the plan's edge case)
        self._questions: list[tuple[dict[str, str], Callable[[Any], None]]] = []
        self._pinned = False
        # each column's share of the width, each column's share of its height for its top area: for as many columns
        # as there are values (PaneArea.qml: none, or another count - even)
        self._shares: list[float] = []
        self._splits: list[float] = []
        # a chat's own window: its place and size on the screen, as the window last told them (app/ui/windows.py)
        self.geometry: list[int] = []
        self.maximized = False

    # ---------- the places ----------

    def arrange(self) -> None:
        had = self.model.rowCount()
        self.model.arrange([{"key": str(p.index), "pane": p} for p in self.places])
        if had != len(self.places):  # another count: the areas even again
            self._shares, self._splits = [], []
            self.sharesChanged.emit()
        self.panesChanged.emit()

    @Property(bool, constant=True)
    def main(self) -> bool:
        return self.key == 0

    @Property(int, constant=True)
    def number(self) -> int:
        return self.key

    @Property(QObject, constant=True)
    def placeModel(self) -> RowModel:
        return self.model

    @Property(int, notify=panesChanged)
    def count(self) -> int:
        return len(self.places)

    @Property(int, constant=True)
    def limit(self) -> int:
        return MAX_PANES

    @Property(QObject, notify=activeChanged)
    def activePlace(self) -> ChatPane | None:
        return self.active

    def _get_shares(self) -> list:
        return self._shares

    def _set_shares(self, shares: list) -> None:
        values = [float(v) for v in shares or []]
        if values != self._shares:
            self._shares = values
            self.sharesChanged.emit()

    shares = Property("QVariantList", _get_shares, _set_shares, notify=sharesChanged)

    def _get_splits(self) -> list:
        return self._splits

    def _set_splits(self, splits: list) -> None:
        values = [float(v) for v in splits or []]
        if values != self._splits:
            self._splits = values
            self.sharesChanged.emit()

    splits = Property("QVariantList", _get_splits, _set_splits, notify=sharesChanged)

    @Slot()
    def newChat(self) -> None:
        """Ctrl+N in a chat's own window: a new chat in its active place."""
        if self.active is not None:
            self.active._new_chat("")

    @Slot()
    def split(self) -> None:
        """Ctrl+\\: a new chat beside the active place."""
        self.app.split_in(self)

    @Slot()
    def closeActive(self) -> None:
        """Ctrl+W: the active place - the window, if it is the last one there (not the main window's)."""
        if self.active is not None:
            self.app.close_pane(self.active)

    # ---------- «поверх всех» ----------

    @Property(bool, notify=pinnedChanged)
    def pinned(self) -> bool:
        return self._pinned

    @Slot(bool)
    def setPinned(self, on: bool) -> None:
        if bool(on) != self._pinned:
            self._pinned = bool(on)
            self.pinnedChanged.emit()
            self.app.places_changed()

    # ---------- its questions ----------

    def ask(self, question: dict[str, str], decide: Callable[[Any], None]) -> None:
        self._questions.append((question, decide))
        if len(self._questions) == 1:
            self.questionChanged.emit()

    @Property("QVariantMap", notify=questionChanged)
    def question(self) -> dict:
        return self._questions[0][0] if self._questions else {}

    @Slot(bool)
    def answer(self, yes: bool) -> None:
        self._answered(yes)

    @Slot()
    def answerOther(self) -> None:
        self._answered(None)

    def _answered(self, choice: bool | None) -> None:
        if not self._questions:
            return
        _question, decide = self._questions.pop(0)
        self.questionChanged.emit()  # the next one, or none
        decide(choice)

    def drop_questions(self) -> None:
        """The window closed with its questions standing: each is answered «Отмена», as its dialog's Esc."""
        while self._questions:
            self._answered(False)

    # ---------- between runs ----------

    def state(self) -> dict[str, Any]:
        """What comes back after a restart: its chats in their order - "" a new one -, the active one, the lines;
        a chat's own window - its place, size, «поверх всех»."""
        said: dict[str, Any] = {
            "chats": [p.current or "" for p in self.places],
            "active": self.places.index(self.active) if self.active in self.places else 0,
            "shares": self._shares,
            "splits": self._splits,
        }
        if self.main:  # (66.5) what each area shows: chats, the project, the agent, the Studio
            said["kinds"] = [p._kind for p in self.places]
            # (66.6) the task each area of the agent shows; (66.7) the project each area of «Проекты» shows
            said["tasks"] = [p.autonomy_view.selected() if p._kind == "agent" else "" for p in self.places]
            said["projects"] = [p.project.currentId if p._kind == "projects" else "" for p in self.places]
        else:
            said.update(geometry=self.geometry, maximized=self.maximized, pinned=self._pinned)
        return said

"""(66.2) The window's areas side by side: each shows the chat of its place (`ChatPane`).

An area is `ChatArea.qml` made in a QML context of its own, where `Chat`, `Goal`, `Sandbox`, `Tasks`, `ChatFolder`,
`Mentions` and `Approvals` are its place's: the files inside it - the conversation, the composer, the bars over it,
the approval card, their popups and lists - read the names they always read and see their own chat. What is
everyone's (`App`, `Projects`, `Theme`…) comes from the window's root context, as before; the window's own `Chat`
and the rest there are the active place's (`QuickApp._follow_pane`): the menus, the sheets and the navigator serve it.

An area is made once for its place and kept while the place is open: a slot of the layout (PaneArea.qml) that is
made anew takes the same area - its conversation scrolled where it was. It goes when its place closes.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QUrl, Slot
from PySide6.QtQml import QQmlComponent, QQmlContext, QQmlEngine
from PySide6.QtQuick import QQuickItem
from shiboken6 import Shiboken

if TYPE_CHECKING:
    from .chat_pane import ChatPane
    from .controller import Controller


def place_names(pane: ChatPane) -> dict[str, QObject]:
    """What an area reads as its own: the place, its views of its chat, its approval card."""
    return {
        "Chat": pane,
        "Goal": pane.goal_view,
        "Sandbox": pane.sandbox_view,
        "Tasks": pane.tasks_view,
        "ChatFolder": pane.chat_folder,
        "Mentions": pane.mentions,
        "Approvals": pane.approval_card,
        "Panes": pane.group,  # (66.3) its window's places: the active one, how many stand side by side
    }


class Areas(QObject):
    def __init__(self, engine: QQmlEngine, app: Controller, source: Path):
        super().__init__(app)
        self.engine = engine
        self.app = app
        self.source = source
        self._component: QQmlComponent | None = None
        self._made: dict[ChatPane, QQuickItem] = {}
        # the layouts (PaneArea.qml), a window's each (66.3): the areas' QObject parents - their wrappers kept
        self._holders: list[QQuickItem] = []
        app.panesChanged.connect(self._closed)

    def component(self) -> QQmlComponent:
        if self._component is None:
            self._component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(self.source)), self)
            if self._component.isError():
                raise RuntimeError("; ".join(e.toString() for e in self._component.errors()))
        return self._component

    @Slot(QQuickItem, QObject, result=QQuickItem)
    def make(self, slot: QQuickItem, pane: QObject) -> QQuickItem | None:
        """The area of `pane` in `slot`: made now, or moved there from the slot it stood in."""
        if pane not in self.app.panes:
            return None
        item = self._made.get(pane)
        if item is not None and Shiboken.isValid(item):
            item.setParentItem(slot)
            return item
        context = QQmlContext(self.engine.rootContext())
        for name, value in place_names(pane).items():
            context.setContextProperty(name, value)
        component = self.component()
        made = component.beginCreate(context)
        if not isinstance(made, QQuickItem):
            said = "; ".join(e.toString() for e in component.errors())
            raise RuntimeError(f"ChatArea.qml did not make an item: {said}")
        # the window finds it among its own (`findChild`), and it goes with the window; its context goes with it -
        # after it, so no binding of it ever reads a context gone. The holder's wrapper is kept: PySide let go of a
        # child given to a wrapper made for the call alone - the area was "already deleted" a line later
        holder = slot.parentItem() or slot
        self._holders = [h for h in self._holders if Shiboken.isValid(h) and h is not holder] + [holder]
        made.setParent(holder)
        context.setParent(made)
        made.setParentItem(slot)
        component.completeCreate()
        self._made[pane] = made
        return made

    def area_of(self, pane: ChatPane) -> QQuickItem | None:
        item = self._made.get(pane)
        return item if item is not None and Shiboken.isValid(item) else None

    def _closed(self) -> None:
        """A place closed: its area goes - before the place itself (`Controller.close_pane`)."""
        for pane in [p for p in self._made if p not in self.app.panes]:
            item = self._made.pop(pane)
            if Shiboken.isValid(item):
                item.setParentItem(None)
                item.setVisible(False)
                item.deleteLater()

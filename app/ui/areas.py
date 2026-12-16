"""(66.2) The window's areas side by side: each shows the chat of its place (`ChatPane`).

An area is `ChatArea.qml` made in a QML context of its own, where `Chat`, `Goal`, `Sandbox`, `Tasks`, `ChatFolder`,
`Mentions` and `Approvals` are its place's: the files inside it - the conversation, the composer, the bars over it,
the approval card, their popups and lists - read the names they always read and see their own chat. What is
everyone's (`App`, `Projects`, `Theme`…) comes from the window's root context, as before; the window's own `Chat`
and the rest there are the active place's (`QuickApp._follow_pane`): the menus, the sheets and the navigator serve it.

An area is made once for its place and kept while the place is open: a slot of the layout (PaneArea.qml) that is
made anew takes the same area - its conversation scrolled where it was. It goes when its place closes.

(66.6) The agent's view of a place - its task or its new task's form, and its task's approval card (AgentArea.qml) -
is made the same way, in the same names, once the place first shows the Agent mode: two areas of the agent side by
side, each with its own task. It is kept while the place is open, as the chat's area is - what was typed stays.
(66.7) So is its project's view (ProjectArea.qml), where `Projects` is its open project and `Editor` its own view of
the window's editor (`EditorPlace`); the tabs' CodeEditors are the window's, one each, put where their tab is shown.
(66.8) And its Studio (StudioArea.qml), where `Visual` is its own form and canvas: two Studios side by side. The main
window's first area has its Studio made at once, as the window's one Studio was before - the first «Студия» shows at
once; the others' are made when they first show it.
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
        "ChatCanvas": pane.canvas_view,  # (72.3) its chat's canvas («Canvas» is QtQuick's own type in QML)
        "ChatFolder": pane.chat_folder,
        "Mentions": pane.mentions,
        "Approvals": pane.approval_card,
        "Panes": pane.group,  # (66.3) its window's places: the active one, how many stand side by side
        # (66.6) its agent's task or new task's form, and the form's «Когда»
        "Autonomy": pane.autonomy_view,
        "Schedules": pane.schedule_form,
    }


# what a window's own context keeps for the window instead of following its active place: the queue of requests (the
# shield's list) - each area has its card -, the schedules' list and the quiet hours - each area has its form's «Когда»
WINDOWS_OWN = ("Approvals", "Schedules")


class Areas(QObject):
    def __init__(self, engine: QQmlEngine, app: Controller, source: Path):
        super().__init__(app)
        self.engine = engine
        self.app = app
        self.source = source
        self._component: QQmlComponent | None = None
        self._made: dict[ChatPane, QQuickItem] = {}
        # (66.6, 66.7) each place's agent view and project view, once it showed them: by mode
        self._kinds: dict[str, QQmlComponent] = {}
        self._views: dict[str, dict[ChatPane, QQuickItem]] = {"agent": {}, "projects": {}, "studio": {}}
        # the layouts (PaneArea.qml), a window's each (66.3): the areas' QObject parents - their wrappers kept
        self._holders: list[QQuickItem] = []
        app.panesChanged.connect(self._closed)

    def component(self) -> QQmlComponent:
        if self._component is None:
            self._component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(self.source)), self)
            if self._component.isError():
                raise RuntimeError("; ".join(e.toString() for e in self._component.errors()))
        return self._component

    def view_component(self, kind: str) -> QQmlComponent:
        if kind not in self._kinds:
            name = {"agent": "AgentArea.qml", "projects": "ProjectArea.qml", "studio": "StudioArea.qml"}[kind]
            made = QQmlComponent(self.engine, QUrl.fromLocalFile(str(self.source.with_name(name))), self)
            if made.isError():
                raise RuntimeError("; ".join(e.toString() for e in made.errors()))
            self._kinds[kind] = made
        return self._kinds[kind]

    @Slot(QQuickItem, QObject, result=QQuickItem)
    def make(self, slot: QQuickItem, pane: QObject) -> QQuickItem | None:
        """The area of `pane` in `slot`: made now, or moved there from the slot it stood in."""
        return self._put(self._made, self.component(), slot, slot, pane)

    @Slot(QQuickItem, QQuickItem, QObject, str, result=QQuickItem)
    def makeView(self, slot: QQuickItem, host: QQuickItem, pane: QObject, kind: str) -> QQuickItem | None:
        """(66.6) The agent's view of `pane` - (66.7) or its project's, (66.8) its Studio - in its slot's `host`: made
        now, or moved."""
        if kind not in self._views:
            return None
        return self._put(self._views[kind], self.view_component(kind), slot, host, pane, kind)

    def _put(self, made_ones: dict[ChatPane, QQuickItem], component: QQmlComponent, slot: QQuickItem,
             into: QQuickItem, pane: QObject, kind: str = "") -> QQuickItem | None:  # fmt: skip
        if pane not in self.app.panes:
            return None
        item = made_ones.get(pane)
        if item is not None and Shiboken.isValid(item):
            item.setParentItem(into)
            return item
        context = QQmlContext(self.engine.rootContext())
        names = place_names(pane)
        if kind == "projects":  # its open project, its own view of the window's editor
            names.update(Projects=pane.project, Editor=pane.project.edits)
        if kind == "studio":  # its own form and canvas
            names.update(Visual=pane.visual_view)
        for name, value in names.items():
            context.setContextProperty(name, value)
        made = component.beginCreate(context)
        if not isinstance(made, QQuickItem):
            said = "; ".join(e.toString() for e in component.errors())
            raise RuntimeError(f"{component.url().fileName()} did not make an item: {said}")
        # the window finds it among its own (`findChild`), and it goes with the window; its context goes with it -
        # after it, so no binding of it ever reads a context gone. The holder's wrapper is kept: PySide let go of a
        # child given to a wrapper made for the call alone - the area was "already deleted" a line later
        holder = slot.parentItem() or slot
        self._holders = [h for h in self._holders if Shiboken.isValid(h) and h is not holder] + [holder]
        made.setParent(holder)
        context.setParent(made)
        made.setParentItem(into)
        component.completeCreate()
        made_ones[pane] = made
        return made

    def area_of(self, pane: ChatPane) -> QQuickItem | None:
        item = self._made.get(pane)
        return item if item is not None and Shiboken.isValid(item) else None

    def agent_of(self, pane: ChatPane) -> QQuickItem | None:
        return self.view_of(pane, "agent")

    def view_of(self, pane: ChatPane, kind: str) -> QQuickItem | None:
        item = self._views[kind].get(pane)
        return item if item is not None and Shiboken.isValid(item) else None

    def _closed(self) -> None:
        """A place closed: its area goes - before the place itself (`Controller.close_pane`) -, its views too."""
        for made_ones in (self._made, *self._views.values()):
            for pane in [p for p in made_ones if p not in self.app.panes]:
                item = made_ones.pop(pane)
                if Shiboken.isValid(item):
                    item.setParentItem(None)
                    item.setVisible(False)
                    item.deleteLater()

"""The tray's menu (43.3, the user's word 2026-11-13): AFO lives in the notification area - the window's cross hides
it there - and its menu does what the window would without opening it first: a new chat, «Спросить AFO» (67.7: the
overlay, for a question of the person's own words), a recent project, the loaded local model unloaded (the card free
for a game), the quiet hours on or off, the settings, «Выход» (everything stops). Filled anew each time it opens: the
projects, the model, the quiet hours are as they are now.

Its items are QActions (QtGui: no widgets); the QMenu that shows them is made only where QtWidgets runs - the tray
needs it, the window's tests run on a QGuiApplication and use the actions themselves.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QCoreApplication, QObject
from PySide6.QtGui import QAction

from common.i18n import N_, tr, tr_in

RECENT = 8  # projects in «Проекты»
# «Выгрузить» gave the card to the person (48.9д): the item gives it back; a Mac's chip in its own words (M3.1)
GIVEN = N_("Продолжить — графика чипа отдана") if sys.platform == "darwin" else N_("Продолжить — видеокарта отдана")


def recent_projects(projects: list[dict[str, Any]], conversations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The projects whose chats were busy last first (by their newest chat), then the others as the list has them."""
    last: dict[str, str] = {}
    for c in conversations:
        home = c.get("home_project") or ""
        if home and (c.get("updated_at") or "") > last.get(home, ""):
            last[home] = c.get("updated_at") or ""
    busy = sorted((p for p in projects if p["id"] in last), key=lambda p: last[p["id"]], reverse=True)
    return [*busy, *(p for p in projects if p["id"] not in last)][:RECENT]


def _widgets() -> bool:
    from PySide6.QtWidgets import QApplication

    return isinstance(QCoreApplication.instance(), QApplication)


class TrayMenu(QObject):
    """The menu's items, in order (`items`; None - a separator; "projects" - the recent projects' submenu); `show`
    brings the window forward, `quit_all` is «Выход»."""

    def __init__(self, controller, notifier, show: Callable[[], None], quit_all: Callable[[], None]):
        super().__init__(controller)
        self.app = controller
        self.notifier = notifier
        self._show = show
        self.open = self._action(tr("Открыть AFO"), "trayOpen", show)
        self.new_chat = self._action(tr("Новый чат"), "trayNewChat", self._new_chat)
        # (67.7) the overlay with no text - nothing is selected in the tray: a question of the person's own words
        self.ask = self._action(tr("Спросить AFO"), "trayAsk", lambda: controller.overlay.open(""))
        self.model = self._action("", "trayModel", self._unload)
        self.quiet = self._action(tr("Тихие часы"), "trayQuiet", self._toggle_quiet)
        self.quiet.setCheckable(True)
        self.gpu = self._action(tr("Видеокарта — моделям"), "trayGpu", self._toggle_gpu)  # 43.7
        self.gpu.setCheckable(True)
        self.stop = self._action(tr("Остановить агента (управляет компьютером)"), "trayStop", notifier.stop_agent_now)
        self.settings = self._action(tr("Настройки"), "traySettings", self._settings)
        self.quit = self._action(tr_in("menu", "Выход"), "trayQuit", quit_all)  # Exit, not a price's output
        self.projects: list[QAction] = []  # the recent ones, made anew at each refresh
        self.items: list[QAction | str | None] = [self.open, self.new_chat, self.ask, "projects", None, self.model,
                                                  self.quiet, self.gpu, self.stop, None, self.settings,
                                                  self.quit]  # fmt: skip
        self.menu = self.submenu = None
        if _widgets():
            self._make_menu()
        self.refresh()

    def _action(self, text: str, name: str, slot: Callable[[], None]) -> QAction:
        action = QAction(text, self)
        action.setObjectName(name)
        action.triggered.connect(lambda _checked=False: slot())
        return action

    def _make_menu(self) -> None:
        from PySide6.QtWidgets import QMenu

        self.menu = QMenu()
        self.menu.setObjectName("trayMenu")
        for item in self.items:
            if item is None:
                self.menu.addSeparator()
            elif item == "projects":
                self.submenu = self.menu.addMenu(tr("Проекты"))
            else:
                self.menu.addAction(item)
        self.menu.aboutToShow.connect(self.refresh)
        self.notifier.use_menu(self.menu)

    def shown(self) -> list[str]:
        """The visible items' names, in order (the projects' submenu: "trayProjects", when it has any)."""
        out = []
        for item in self.items:
            if item == "projects":
                if self.projects and self.app.trayItems.get("projects"):
                    out.append("trayProjects")
            elif item is not None and item.isVisible():
                out.append(item.objectName())
        return out

    def refresh(self) -> None:
        """As things are now: the recent projects, the loaded model, the quiet hours, the agent at the desktop."""
        for action in self.projects:
            action.deleteLater()
        self.projects = []
        for project in recent_projects(self.app.projects.projectList, self.app.conversations):
            action = self._action(project.get("name") or project["id"], "trayProject",
                                  lambda pid=project["id"]: self._open_project(pid))  # fmt: skip
            action.setData(project["id"])
            self.projects.append(action)
        shown = self.app.trayItems  # the optional items the person keeps (43.7)
        if self.submenu is not None:
            self.submenu.clear()
            self.submenu.addActions(self.projects)
            self.submenu.setEnabled(bool(self.projects))
            self.submenu.menuAction().setVisible(bool(shown.get("projects")))
        loaded = list((self.app.status or {}).get("loaded") or [])
        given = bool((self.app.status or {}).get("given") or (self.app.status or {}).get("studioHeld"))
        if given:  # 48.9д: «Выгрузить» gave the card to the person - here it is given back
            self.model.setText(tr(GIVEN))
        else:
            self.model.setText(tr("Выгрузить модель: {name}", name=", ".join(loaded)) if loaded else
                               tr("Модель не загружена"))  # fmt: skip
        self.model.setEnabled(bool(loaded) or given)
        quiet = self.app.schedules_view.quiet
        self.quiet.setChecked(bool(quiet.get("enabled")))
        self.quiet.setText(tr("Тихие часы ({start}–{end})", start=quiet.get("from", ""), end=quiet.get("to", "")))
        self.stop.setVisible(self.notifier.stop_shown)
        gpu = self.app.gpu_view
        self.gpu.setChecked(gpu.on)
        self.gpu.setText(gpu.trayText)
        self.model.setVisible(bool(shown.get("model")))
        self.ask.setVisible(self.app.overlay.on)  # (67.7) with «Спросить AFO» off in Settings - not here either
        self.quiet.setVisible(bool(shown.get("quiet")))
        self.gpu.setVisible(bool(shown.get("gpu")) and gpu.available)

    def _new_chat(self) -> None:
        self.app.setMode("chats")
        self.app.newChat()
        self._show()

    def _open_project(self, project_id: str) -> None:
        self.app.show_project(project_id)  # (66.7) the area that shows it, or the window's area of «Проекты»
        self._show()

    def _unload(self) -> None:
        status = self.app.status or {}
        if status.get("given") or status.get("studioHeld"):  # the item says «Продолжить» now (48.9д)
            self.app.continueCard()
            return
        self.app.unloadLocal()  # the sidebar asks first; here the person chose it in the menu itself

    def _toggle_quiet(self) -> None:
        quiet = self.app.schedules_view.quiet
        self.app.schedules_view.setQuiet(not quiet.get("enabled"), quiet.get("from", ""), quiet.get("to", ""))

    def _toggle_gpu(self) -> None:
        self.app.gpu_view.setOn(not self.app.gpu_view.on)

    def _settings(self) -> None:
        self._show()
        self.app.uiRequested.emit("settings")

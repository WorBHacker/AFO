"""The projects side of the window (stage 2): the project list, a lazily loaded file tree, a file or its diff, git.

Everything comes from the hub (D4, D17): the window never reads the project's folder itself. Folders load when
opened. The hub watches the folders (hub/watch.py) and says what changed: `project.files` updates the open folders
and the open file, `project.git` the marks and the overview, `processes.changed` what runs in each project. The
tree is updated row by row, so the list keeps its place. Answers that come back late (an older file, an older
tree) are dropped by a generation count.

(66.7) Projects side by side: each place of the window has its own open project - its tree, file, search, outline,
card, notes, what models wrote there (`Projects`, a place's). The list of projects, what runs in each and the links
between them are everyone's (`ProjectList`). One project may be open in two places: a file of it beside another.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from common.i18n import tr

from .. import palette, vscode
from ..hub_client import HubError
from . import editor, links_text, project_rows, rows
from .models import RowModel, TreeModel

if TYPE_CHECKING:
    from .chat_pane import ChatPane
    from .controller import Controller

SEARCH_DELAY_MS = 250  # typing pauses this long before the search goes out


class ProjectList(QObject):
    """(66.7) What every place's «Проекты» shares: the hub's list of projects, the processes of each, the links between
    them. A project's own things are its place's (`Projects`)."""

    listChanged = Signal()
    processesChanged = Signal()
    linksChanged = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self.items: list[dict[str, Any]] = []
        self._processes: dict[str, list[dict[str, Any]]] = {}  # project id -> its processes, from the hub
        self._links: list[dict[str, Any]] = []  # every link, as the hub lists them
        self._scanning = False

    def places(self) -> list[Projects]:
        """Every place's project, in every window."""
        return [p.project for p in self.app.panes if getattr(p, "project", None) is not None]

    def find(self, project_id: str) -> dict[str, Any] | None:
        return next((p for p in self.items if p["id"] == project_id), None)

    def load(self, *, catch_up: bool = True) -> None:
        """The project list from the hub; each place reopens its project. `catch_up`: also read the open projects
        again (after a break in the event stream their changes were missed)."""

        def show(found: list[dict[str, Any]]) -> None:
            self.items = found
            self.listChanged.emit()
            ids = {p["id"]: p for p in found}
            for place in self.places():
                place.listed(ids, catch_up=catch_up)

        self.app._call(lambda: self.app.client.projects(), show)
        self.app._call(lambda: self.app.client.processes(), self._set_processes, lambda _e: None)

    def addProject(self, folder: str, place: Projects) -> None:
        """`folder` is a path or a file:// URL (what a folder dialog gives); the project opens in `place`."""
        path = QUrl(folder).toLocalFile() if folder.startswith("file:") else folder
        if not path:
            return

        def done(project: dict[str, Any]) -> None:
            self.app.flash(tr("Проект «{name}» добавлен", name=project["name"]))
            if all(p["id"] != project["id"] for p in self.items):  # the hub's event may have listed it already
                self.items = sorted([*self.items, project], key=lambda p: p["name"].casefold())
                self.listChanged.emit()
            place.openProject(project["id"])

        self.app._call(
            lambda: self.app.client.add_project(path),
            done,
            lambda error: self.app.show_error(tr("Проект не добавлен: {error}", error=error)),
        )

    def updated(self, project: dict[str, Any]) -> None:
        """A project's settings saved: the list and every place it is open in."""
        pid = project["id"]
        self.items = sorted([project if p["id"] == pid else p for p in self.items], key=lambda p: p["name"].casefold())
        for place in self.places():
            if place.currentId == pid:
                place.current = project
                place.projectChanged.emit()
        self.listChanged.emit()

    def askRemoveProject(self, project_id: str) -> None:
        project = self.find(project_id)
        if project is None:
            return
        pid = project_id

        def decide(yes: bool) -> None:
            if yes:
                self.app._call(lambda: self.app.client.remove_project(pid), lambda _r: self._forget(pid))

        def ask(terminals: list) -> None:  # ВО37: its terminals end with it - said before the answer, with how many
            going = sum(1 for t in terminals if t.get("status") == "running")
            words = tr("Папка и файлы останутся на месте.")
            if going:
                words += " " + tr("Работающие терминалы проекта ({count}) закроются вместе с тем, что в них запущено.",
                                  count=going)  # fmt: skip
            self.app._ask(tr("Убрать проект «{name}» из списка?", name=project["name"]), words, tr("Убрать"), decide)

        self.app._call(lambda: self.app.client.terminals(pid), ask, lambda _e: ask([]))

    def _forget(self, project_id: str) -> None:
        self.items = [p for p in self.items if p["id"] != project_id]
        self.listChanged.emit()
        for place in self.places():  # every place it was open in: its overview is gone
            if place.currentId == project_id:
                place._clear()

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "project.removed":
            self._forget(payload.get("id", ""))
        elif kind in ("project.added", "project.changed", "project.moved", "project.missing", "project.found"):
            self.load(catch_up=False)
        elif kind == "processes.changed":
            self._set_processes(payload.get("projects") or {})
        elif kind in ("links.changed", "link.confirmed"):
            self.load_links()
        else:  # a project's own: each place it is open in
            for place in self.places():
                place.on_event(kind, payload)

    def _set_processes(self, found: dict[str, list[dict[str, Any]]]) -> None:
        if found != self._processes:
            self._processes = found
            self.processesChanged.emit()

    # ================= links between projects (D25) =================

    def load_links(self) -> None:
        if self.app.client is None:
            return

        def show(found: list[dict[str, Any]]) -> None:
            self._links = found
            self.linksChanged.emit()

        self.app._call(lambda: self.app.client.links(), show, lambda _e: None)

    def scanLinks(self) -> None:
        self._scanning = True
        self.linksChanged.emit()

        def done(result: dict[str, Any]) -> None:
            self._scanning = False
            self._links = result["links"]
            self.linksChanged.emit()
            added = result["added"]
            self.app.flash(tr("Найдено новых связей: {count}", count=added) if added else tr("Новых связей не найдено"))

        def failed(error: Exception) -> None:
            self._scanning = False
            self.linksChanged.emit()
            self.app.show_error(tr("Поиск связей не удался: {error}", error=error))

        self.app.call_or_fail(lambda: self.app.client.scan_links(), done, failed)


class Projects(QObject):
    """A place's «Проекты» (66.7): its open project - the tree, the file, the search, the card, the notes. What all
    places share is the list's (`ProjectList`): read through here too, by the names one view had before."""

    listChanged = Signal()
    projectChanged = Signal()
    gitChanged = Signal()
    fileChanged = Signal()
    railChanged = Signal()
    fileShownChanged = Signal()
    processesChanged = Signal()
    cardChanged = Signal()
    exportChanged = Signal()
    notesChanged = Signal()
    changesChanged = Signal()
    linksChanged = Signal()
    searchChanged = Signal()
    outlineChanged = Signal()
    reviewChanged = Signal()  # (91.3) «Проверить изменения»

    def __init__(self, app: Controller, pane: ChatPane):
        super().__init__(pane)
        self.app = app
        self.pane = pane  # the place whose area shows it (66.7)
        self.list = app.project_list
        self.current: dict[str, Any] | None = None
        self._wanted = ""  # the project the place showed before a restart: opened once the list has it
        self._edits: editor.EditorPlace | None = None
        self.tree = TreeModel(self)
        for moved in (self.tree.rowsInserted, self.tree.rowsRemoved, self.tree.modelReset):  # the dot's row (Д10.4)
            moved.connect(self.railChanged)
        self.fileChanged.connect(self.railChanged)
        self._git: dict[str, Any] = {}
        self._review: dict[str, Any] = {}  # (91.3) {running, done, total, review, error}: the hub's last check
        self.fileChanged.connect(self.reviewChanged)  # the open file's noted lines
        self._marks: dict[str, str] = {}
        self._file: dict[str, Any] = {}
        self._rail = ""  # the tree's row clicked last - a file's or a folder's path: where the rail's dot stands
        self._file_data: dict[str, Any] | None = None  # the hub's answer, kept to colour again on a theme switch
        self._shown: dict[str, Any] = {}  # what the viewer shows: see fileShown
        self._diff_text = ""
        self._tree_gen = 0
        self._search: dict[str, Any] | None = None  # the hub's last answer
        self._search_args: tuple[str, bool, bool] = ("", False, False)
        self._search_gen = 0
        self._searching = False
        self._symbol_mode = False  # search the symbol index (definitions) instead of the text
        self._outline: dict[str, Any] = {"path": "", "rows": [], "state": ""}  # state: loading / ready / failed
        self._search_timer = app._timer(SEARCH_DELAY_MS, self._run_search, single=True)
        self._goto: tuple[str, int] | None = None  # a file to show at a line, from a search
        self._goto_seq = 0
        self._card: dict[str, Any] = {}  # the open project's card, as the hub describes it
        self._export: list[dict[str, Any]] = []  # what writing the card into each file would do (D23)
        self._card_error = ""
        self._notes: list[dict[str, Any]] = []
        self._changes: list[dict[str, Any]] = []  # what models wrote in the open project (D17)
        self._rules: list[dict[str, Any]] = []
        self._history: list[dict[str, Any]] = []  # the open project's files that have a history (stage 26)
        self._memos: dict[str, tuple[tuple, Any]] = {}  # computed properties, built once per change (_memo)
        self._file_gen = 0
        app.theme.changed.connect(self._restyle)
        self.list.listChanged.connect(self.listChanged)
        self.list.linksChanged.connect(self.linksChanged)
        self.list.processesChanged.connect(self.processesChanged)

    @property
    def items(self) -> list[dict[str, Any]]:
        """The list's projects - everyone's."""
        return self.list.items

    @property
    def edits(self) -> editor.EditorPlace:
        """(66.7) Its area's editor: the tab it shows (made the first time its area is)."""
        if self._edits is None:
            self._edits = editor.EditorPlace(self.app.editor, self)
        return self._edits

    # ================= properties for QML =================

    @Property(list, notify=listChanged)
    def projectList(self) -> list:
        cid = self.current["id"] if self.current else ""
        return [{**p, "selected": p["id"] == cid} for p in self.items]

    @Property(str, notify=projectChanged)
    def currentId(self) -> str:
        return self.current["id"] if self.current else ""

    @Property(str, notify=projectChanged)
    def currentName(self) -> str:
        return self.current["name"] if self.current else ""

    @Property(str, notify=projectChanged)
    def currentPath(self) -> str:
        return self.current["path"] if self.current else ""

    @Property(str, notify=projectChanged)
    def currentDescription(self) -> str:
        return (self.current or {}).get("description", "")

    @Property(bool, notify=projectChanged)
    def currentCloud(self) -> bool:
        return bool((self.current or {}).get("cloud_ok"))

    @Property(bool, notify=projectChanged)
    def currentMissing(self) -> bool:
        return bool(self.current) and not self.current.get("exists", True)

    @Property(QObject, constant=True)
    def treeModel(self) -> RowModel:
        return self.tree

    @Property("QVariantMap", notify=gitChanged)
    def git(self) -> dict:
        return self._git

    @Property("QVariantMap", notify=fileChanged)
    def file(self) -> dict:
        return self._file

    @Property("QVariantMap", notify=fileShownChanged)
    def fileShown(self) -> dict:
        """The open file (or its diff) for the viewer, in pieces: {chunks, rich, columns, digits, key}. Apart from
        `file`, which changes more often (its git mark, a line to show) and so does not carry the text each time."""
        return self._shown

    @Property(str, notify=fileChanged)
    def openPath(self) -> str:
        """For the tree's rows: `file` carries the whole text and its HTML, too much to hand to every row."""
        return self._file.get("path", "")

    # --- the tree's rail (Design.md, Д10.4, Д15.8; project_rows.rail_*) ---

    def _depths(self) -> list[int]:
        return [row["depth"] for row in self.tree.rows]

    @Property(int, notify=railChanged)
    def railRow(self) -> int:
        """The row the rail's dot stands at: the one the person clicked last in the tree - a file opened, a folder
        opened or closed -, or the file shown when nothing was clicked yet (opened another way, kept from the last
        time). Hidden in a folder closed since - that folder's row. -1 - no such row: the faint line alone."""
        return project_rows.rail_row(self.tree.rows, self._rail or self._file.get("path", ""))

    @Property(str, notify=railChanged)
    def railLine(self) -> str:
        """The whole rail, one path (SVG) - the tree's own height."""
        depths = self._depths()
        return self._memo("rail", (depths,), lambda: project_rows.rail_path(depths))

    @Slot(float, result=str)
    def railPath(self, upto: float) -> str:
        """The rail's strong part: from the tree's top to the height `upto` (where the dot is now, on its way too)."""
        return project_rows.rail_path(self._depths(), upto)

    @Slot(float, result=float)
    def railX(self, y: float) -> float:
        return project_rows.rail_at(self._depths(), y)

    @Property(list, notify=searchChanged)
    def searchRows(self) -> list:
        return project_rows.search_rows(self._search) if self._search else []

    @Property(str, notify=searchChanged)
    def searchSummary(self) -> str:
        return tr("поиск…") if self._searching else project_rows.search_summary(self._search)

    @Property(bool, notify=searchChanged)
    def searchActive(self) -> bool:
        return bool(self._search_args[0].strip())

    @Property(bool, notify=searchChanged)
    def symbolSearch(self) -> bool:
        return self._symbol_mode

    @Property("QVariantMap", notify=outlineChanged)
    def outline(self) -> dict:
        """The open file's definitions: {rows, state}; empty for another file than the one loaded."""
        if self._outline["path"] != self._file.get("path"):
            return {"rows": [], "state": ""}
        return {"rows": self._outline["rows"], "state": self._outline["state"]}

    @Property("QVariantMap", notify=cardChanged)
    def card(self) -> dict:
        """The card for the overview: state (none / drafting / draft / confirmed), texts, version, outdated paths.
        QML reads it once per binding (the overview and the card sheet: about twenty), so it is built once."""
        inputs = (self._card, self._card_error, self.app.model_list, self.app.pane.modelId, palette.current().name)
        return self._memo("card", inputs, self._card_view)

    @Property("QVariantMap", notify=linksChanged)
    def links(self) -> dict:
        inputs = (self.list._links, self.currentId, self.list._scanning)
        return self._memo("links", inputs, lambda: {**links_text.project_links(*inputs[:2]), "scanning": inputs[2]})

    def _memo(self, name: str, inputs: tuple, build: Callable[[], Any]) -> Any:
        """The value built last time, while its inputs are the same objects (or equal ones)."""
        cached = self._memos.get(name)
        if cached is not None and all(a is b or a == b for a, b in zip(cached[0], inputs, strict=True)):
            return cached[1]
        value = build()
        self._memos[name] = (inputs, value)
        return value

    def _card_view(self) -> dict[str, Any]:
        c = self._card
        confirmed, draft = c.get("confirmed"), c.get("draft")
        state = "drafting" if c.get("drafting") else "draft" if draft else "confirmed" if confirmed else "none"
        models = {m["id"]: m["name"] for m in self.app.model_list}
        return {
            "state": state,
            "confirmed": bool(confirmed),
            "text": confirmed["text"] if confirmed else "",
            "segments": rows.segments(confirmed["text"]) if confirmed else [],
            "version": confirmed["version"] if confirmed else 0,
            "versions": [{**v, "when": project_rows.local_time(v["created_at"])} for v in c.get("versions", [])],
            "draft": draft["text"] if draft else "",
            "draftModel": models.get(draft["model_id"], draft["model_id"] or "") if draft else "",
            "missing": c.get("missing", []),
            "changes": project_rows.card_changes(c.get("changes"), c.get("sections")),  # D24: worth an update?
            "changedSections": project_rows.changed_sections(confirmed["text"], draft["text"])
            if confirmed and draft
            else [],
            "error": self._card_error,
            "writer": models.get(self._card_writer(), ""),
        }

    @Property(list, notify=notesChanged)
    def notes(self) -> list:
        return [{"id": n["id"], "text": n["text"]} for n in self._notes]

    @Property(list, notify=changesChanged)
    def fileChanges(self) -> list:
        """What models wrote in the open project, newest first (D17): each can be undone."""
        return project_rows.write_rows(self._changes)

    @Property(list, notify=changesChanged)
    def deletedFiles(self) -> list:
        """Files of the open project gone from the disk whose versions the hub keeps (stage 26): each comes back from
        its history."""
        return project_rows.deleted_rows(self._history)

    @Property(list, notify=changesChanged)
    def rules(self) -> list:
        """The project's answers "always": what models may do here without asking."""
        return [{"id": r["id"], "text": project_rows.rule_text(r["grant_key"])} for r in self._rules]

    @Property(list, notify=processesChanged)
    def processes(self) -> list:
        found = self.list._processes.get(self.currentId, [])
        rows = project_rows.process_rows(found)  # the hub runs under one (ВО95): no «Завершить» there, as on its own
        return [{**row, "holds_hub": bool(p.get("holds_hub"))} for row, p in zip(rows, found, strict=True)]

    @Property(str, notify=processesChanged)
    def processesSummary(self) -> str:
        return project_rows.processes_summary(self.list._processes.get(self.currentId, []))

    # ================= the list =================

    def load(self, *, catch_up: bool = True) -> None:
        """The project list from the hub - everyone's; each place reopens its project."""
        self.list.load(catch_up=catch_up)

    def listed(self, ids: dict[str, dict[str, Any]], *, catch_up: bool) -> None:
        """The hub's list read: this place's project as the hub has it now, read again (`catch_up`) - or gone; one the
        place showed before a restart opens; a place of «Проекты» with none opens the one chosen last."""
        if self.current and self.current["id"] in ids:
            self.current = ids[self.current["id"]]
            self.projectChanged.emit()
            if catch_up:
                self.refresh()
        elif self.current:
            self._clear()
        wanted, self._wanted = self._wanted, ""
        if self.current is None and wanted in ids:
            self.openProject(wanted)
        elif self.current is None and self.pane._kind == "projects":
            self.open_last()

    def open_last(self) -> None:
        """The project chosen last, anywhere - the place shows «Проекты» and has none."""
        last = str(self.app.settings.value("projects/current") or "")
        if self.current is None and self.list.find(last) is not None:
            self.openProject(last)

    def restore(self, project_id: str) -> None:
        """(66.7) The project this place showed before a restart - once the list has it."""
        if self.list.find(project_id) is not None:
            self.openProject(project_id)
        else:
            self._wanted = project_id

    @Slot(str)
    def addProject(self, folder: str) -> None:
        """`folder` is a path or a file:// URL (what a folder dialog gives): it opens here."""
        self.list.addProject(folder, self)

    @Slot(str, str, bool)
    def saveSettings(self, name: str, description: str, cloud_ok: bool) -> None:
        """The open project's name, its one-line description (the ecosystem map shows it to models) and whether
        cloud models may see it (D10)."""
        if not self.current:
            return
        pid = self.current["id"]
        changes = {"name": name.strip() or self.current["name"], "description": " ".join(description.split()),
                   "cloud_ok": cloud_ok}  # fmt: skip

        def done(project: dict[str, Any]) -> None:
            self.list.updated(project)
            self.app.flash(tr("Настройки проекта сохранены"))

        self.app._call(lambda: self.app.client.update_project(pid, **changes), done)

    @Slot(str)
    def askRemoveProject(self, project_id: str) -> None:
        self.list.askRemoveProject(project_id or self.currentId)

    def _clear(self) -> None:
        self.current = None
        self.app.settings.setValue("projects/current", "")
        self._reset_view()

    def _reset_view(self) -> None:
        self._card, self._card_error = {}, ""
        self.cardChanged.emit()
        self._review = {}  # (91.3) the project's own last check: asked of the hub
        self.reviewChanged.emit()
        self._load_review()
        self._notes = []
        self.notesChanged.emit()
        # «Удалённые файлы» and a file's outline are the project's too (31.5: they stayed the last project's)
        self._changes, self._rules, self._history = [], [], []
        self.changesChanged.emit()
        self._outline = {"path": "", "rows": [], "state": ""}
        self.outlineChanged.emit()
        self._tree_gen += 1
        self._search_gen += 1
        self._search, self._searching, self._search_args = None, False, ("", False, False)
        self.searchChanged.emit()
        self._rail = ""
        self.tree.reset([])
        self._git, self._marks = {}, {}
        self.closeView()
        self.projectChanged.emit()
        self.listChanged.emit()
        self.gitChanged.emit()
        self.processesChanged.emit()

    @Slot(str)
    def openProject(self, project_id: str) -> None:
        project = self.list.find(project_id)
        if project is None:
            return
        if project_id != self.currentId and not self.app.editor.leave(self, lambda: self.openProject(project_id)):
            return  # the tabs of the project shown before: unsaved edits asked about first (D47) - (66.7) unless
            # another place shows it still
        self.current = project
        self.app.settings.setValue("projects/current", project_id)
        self._reset_view()
        self.refresh()
        self.app.editor.restore(project_id)  # tabs a window that went without closing them left as drafts (14.4)

    # ================= the tree =================

    @Slot()
    def refresh(self) -> None:
        """The tree again (the open folders stay open), git, and the open file."""
        if not self.current:
            return
        self.reload_tree()
        self.refresh_git()
        self.load_card()
        self.load_notes()
        self.load_links()
        self.load_changes()
        if self._file:  # read again where it is shown: a session in front stays in front
            self._load_file(self._file["path"], bool(self._file.get("diffMode")))

    def reload_tree(self) -> None:
        pid = self.current["id"]
        opened = [row["path"] for row in self.tree.rows if row["dir"] and row["open"]]
        self._tree_gen += 1
        generation = self._tree_gen

        def fetch() -> dict[str, list[dict[str, Any]]]:
            try:  # one request for the tree and its open folders: the hub asks git once (the audit's finding 10)
                folders = self.app.client.trees(pid, ["", *opened])  # a folder gone meanwhile is left out
            except HubError as exc:
                if exc.status != 404:
                    raise
                folders = {}  # a hub older than this window (it lives on while a checkout is updated)
                for path in opened:
                    try:
                        folders[path] = self.app.client.tree(pid, path)
                    except HubError:
                        continue
            if "" not in folders:  # the project's own folder: the hub says in its words why it is not read
                folders[""] = self.app.client.tree(pid, "")
            return folders

        def show(folders: dict[str, list[dict[str, Any]]]) -> None:
            if generation == self._tree_gen:
                self.tree.sync(self._assemble(folders, "", 0))

        self.app._call(fetch, show, self._tree_failed)

    def _assemble(self, folders: dict[str, list[dict[str, Any]]], path: str, depth: int) -> list[dict[str, Any]]:
        out = []
        for row in project_rows.tree_rows(folders.get(path, []), depth, self._marks):
            row["open"] = row["dir"] and row["path"] in folders
            out.append(row)
            if row["open"]:
                out.extend(self._assemble(folders, row["path"], depth + 1))
        return out

    def _tree_failed(self, error: Exception) -> None:
        self.tree.reset([])
        if self.currentMissing:
            self.app.show_error(tr("Папки проекта нет на месте: {path}", path=self.currentPath))
        else:
            self.app.show_error(tr("Дерево проекта не загрузилось: {error}", error=error))

    @Slot(int)
    def toggleDir(self, index: int) -> None:
        if not 0 <= index < len(self.tree.rows) or not self.tree.rows[index]["dir"] or not self.current:
            return
        row = self.tree.rows[index]
        self._rail = row["path"]  # the row clicked last: the rail's dot goes there
        self.railChanged.emit()
        if row["open"]:
            end = index + 1
            while end < len(self.tree.rows) and self.tree.rows[end]["depth"] > row["depth"]:
                end += 1
            self.tree.remove(index + 1, end - index - 1)
            self.tree.update(index, open=False)
            return
        pid, path, generation = self.current["id"], row["path"], self._tree_gen

        def show(entries: list[dict[str, Any]]) -> None:
            at = self.tree.find(path)  # rows may have moved while the folder loaded
            if generation != self._tree_gen or at < 0 or self.tree.rows[at]["open"]:
                return
            self.tree.update(at, open=True)
            self.tree.insert(at + 1, project_rows.tree_rows(entries, row["depth"] + 1, self._marks))

        self.app._call(lambda: self.app.client.tree(pid, path), show)

    # ================= git =================

    def refresh_git(self) -> None:
        if not self.current or self.app.client is None:
            return
        pid = self.current["id"]

        def show(git: dict[str, Any]) -> None:
            if self.currentId == pid:
                self._apply_git(git)

        self.app._call(lambda: self.app.client.git(pid), show, lambda _e: None)  # the next change tries again

    def _apply_git(self, git: dict[str, Any]) -> None:
        before = self._marks
        self._marks = project_rows.marks(git.get("changes", []))
        self._git = {
            **git,
            "summary": project_rows.git_summary(git),
            "changes": project_rows.change_rows(git.get("changes", [])),
            "log": [{**c, "when": project_rows.ago(c.get("when", ""))} for c in git.get("log", [])],
        }
        self.gitChanged.emit()
        for index, row in enumerate(self.tree.rows):
            status = self._marks.get(row["path"], "")
            if row["status"] != status:
                self.tree.update(index, status=status)
        path = self._file.get("path")
        if path and before.get(path) != self._marks.get(path):
            if self._file.get("diffMode"):  # e.g. staged: the diff against the index is another one now
                self._load_file(path, True)
            else:
                mark = self._marks.get(path, "")
                self._file = {**self._file, "mark": mark, "hasDiff": bool(mark) and mark != "•"}
                self.fileChanged.emit()

    # ================= a file =================

    @Slot()
    def copyFile(self) -> None:
        """The whole open file to the clipboard (as it is on the disk: its line ends too)."""
        if self._file_data is not None and not self._file_data.get("binary"):
            self.app.copy(self._file_data.get("text", ""))

    @Slot(str, bool)
    def openFile(self, path: str, diff: bool = False) -> None:
        # its tab, when it has one (14.4): the others keep their edits - (66.7) its tab shown in another place: that
        # place is the active one, this one keeps what it showed
        if (there := self.app.editor.show(self, path)) is not None:
            self.app.show_place(there.pane)
            return
        self._rail = path  # the person went to this file: the rail's dot goes to its row at once
        self.railChanged.emit()
        self.app.show_project_view()  # over a session of the project, the file shows (2026-10-29)
        if self._goto is not None and self._goto[0] != path:
            self._goto = None  # a file opened from the tree starts at its top
        self._load_file(path, diff)

    def _load_file(self, path: str, diff: bool, *, reloading: bool = False) -> None:
        """`reloading`: the open file changed on disk; if it is gone now, it shows as deleted, with no error."""
        if not self.current:
            return
        pid = self.current["id"]
        exists = self._marks.get(path) != "D"  # a deleted file has only its diff
        self._file_gen += 1
        generation = self._file_gen

        def fetch() -> tuple[dict[str, Any], str, tuple[dict[str, Any], dict[str, Any] | None]]:
            data = self.app.client.file(pid, path) if exists else None
            data = data or {"path": path, "size": 0, "binary": False, "text": "", "missing": True}
            text = self.app.client.diff(pid, path)["diff"] if diff else ""
            return data, text, (project_rows.file_view(data), project_rows.diff_view(text) if diff else None)

        def show(found: tuple[dict[str, Any], str, tuple[dict[str, Any], dict[str, Any] | None]]) -> None:
            if generation != self._file_gen or self.currentId != pid:
                return
            self._file_data, self._diff_text, ready = found
            self._render_file(diff, ready)

        def failed(error: Exception) -> None:
            if generation != self._file_gen:
                return
            if reloading:
                self._file_data = {"path": path, "size": 0, "binary": False, "text": "", "missing": True}
                self._diff_text = ""
                self._render_file(False)
            else:
                self.app.show_error(tr("Файл не открылся: {error}", error=error))

        self.app._call(fetch, show, failed)

    def _render_file(self, diff: bool, ready: tuple[dict[str, Any], dict[str, Any] | None] | None = None) -> None:
        """`ready`: the file view and the diff view, made off the window's thread."""
        data = self._file_data
        if data is None:
            return
        view, shown = ready or (project_rows.file_view(data), project_rows.diff_view(self._diff_text) if diff else None)
        mark = self._marks.get(data["path"], "")
        view["missing"] = bool(data.get("missing"))
        view["editBlock"] = editor.why_not(data)  # "" - the editor may take it (D47)
        view["hasDiff"] = bool(mark) and mark != "•"
        view["mark"] = mark
        view["diffMode"] = diff
        view.update(self._goto_fields(data) if not diff else {"gotoLine": 0, "gotoOffset": -1, "gotoSeq": 0})
        # the text (or a big file's pieces) goes to the viewer alone (`fileShown`), coloured there (app/ui/reader.py)
        body = {k: view.pop(k) for k in ("text", "chunks") if k in view}
        body.update({k: view.get(k) for k in ("lexer", "columns", "digits")})
        if diff and shown is not None:
            body = shown
            view["diffEmpty"] = not self._diff_text
        self._file = view
        self._shown = {**body, "key": data["path"] + (":diff" if diff else "")}
        self.fileChanged.emit()
        self.fileShownChanged.emit()

    @Slot(int)
    def openInCode(self, line: int) -> None:
        """«Открыть в VS Code»: the shown file at `line` (the editor's cursor, or the top)."""
        path = self._file.get("path", "")
        if not path or not self.current:
            return
        if not vscode.open_at(Path(self.current["path"]) / path, line):
            self.app.show_error(tr("VS Code не найден: нет ни `code` в PATH, ни VS Code в обычных папках установки"))

    @Slot(bool)
    def showDiff(self, diff: bool) -> None:
        if self._file:
            self.openFile(self._file["path"], diff)

    @Slot()
    def closeFile(self) -> None:
        """«Закрыть файл»: its tab too (with unsaved edits, asked first); the tab beside it shows then, if any."""
        path = self._file.get("path", "")
        if path and self.app.editor.has(self.currentId, path):
            self.closeTab(f"{self.currentId}:{path}")
        else:
            self.closeView()

    @Slot(str)
    def closeTab(self, key: str) -> None:
        """A tab's ×. When it is the file shown, the tab beside it shows then (or the project's overview)."""
        path = key.split(":", 1)[1] if ":" in key else ""

        def closed(beside: str) -> None:
            if self._file.get("path") != path:
                return
            if beside:
                self.openFile(beside, False)
            else:
                self.closeView()

        self.app.editor.close(key, closed)

    @Slot()
    def closeView(self) -> None:
        """Back to the project's overview; the tabs stay - (66.7) shown in no place, till one goes to its file."""
        editor = getattr(self.app, "editor", None)
        if editor is not None:
            editor.release(self)
            if self is self.app.projects:
                editor.follow(self)
        self._file_gen += 1
        self._file, self._file_data, self._diff_text, self._shown = {}, None, "", {}
        self.fileChanged.emit()
        self.fileShownChanged.emit()

    def _restyle(self) -> None:
        """The theme changed. The open file's colours are the viewer's own (app/ui/reader.py)."""
        if self._search:
            self.searchChanged.emit()  # the marks carry colours
        if self._card:
            self.cardChanged.emit()  # so do the card's code blocks

    # ================= what the hub says =================

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        """A project's own event (`ProjectList.on_event`): this place's when it is its project."""
        if kind == "note.changed":
            if payload.get("project_id") == self.currentId:
                self.load_notes()
        elif kind.startswith(("file.", "rules.", "history.")):
            if payload.get("project_id") == self.currentId:
                self.load_changes()
        elif kind.startswith("card."):
            if payload.get("project_id") == self.currentId:
                if kind == "card.failed":
                    self._card_error = payload.get("detail", "")
                    self.app.show_error(tr("Черновик карточки не составлен: {error}", error=self._card_error))
                self.load_card()
        elif payload.get("project_id") != self.currentId or not self.current:
            return
        elif kind == "project.files":
            self._files_changed(payload)
        elif kind == "project.git":
            self._apply_git(payload)
        elif kind in ("project.review", "project.reviewed"):  # (91.3) the changes' check: how far, done
            self._review_event(kind, payload)

    # ================= (91.3) «Проверить изменения» =================

    @Property("QVariantMap", notify=reviewChanged)
    def review(self) -> dict:
        """The changes' check: how far, the notes (each with where it is), the files not checked and why, the
        commit message."""
        found = self._review.get("review") or {}
        notes = [{**n, "where": f"{n['path']}:{n['line']}" if n.get("line") else n["path"]}
                 for n in found.get("notes", [])]  # fmt: skip
        return {"running": bool(self._review.get("running")), "done": self._review.get("done", 0),
                "total": self._review.get("total", 0), "has": bool(found), "notes": notes,
                "left": found.get("left", []), "checked": found.get("checked", 0), "all": found.get("total", 0),
                "subject": found.get("subject", ""), "body": found.get("body", ""), "model": found.get("model", ""),
                "error": self._review.get("error", "")}  # fmt: skip

    @Property(list, notify=reviewChanged)
    def noteLines(self) -> list:
        """The open file's lines a note of the check stands at: marked in the viewer for good."""
        path = self._file.get("path")
        found = self._review.get("review") or {}
        return sorted({n["line"] for n in found.get("notes", []) if n.get("path") == path and n.get("line")})

    def _load_review(self) -> None:
        if not self.current or not hasattr(self.app.client, "review_state"):
            return
        pid = self.current["id"]

        def show(state: dict[str, Any]) -> None:
            if (self.currentId == pid and state.get("review")) or state.get("running"):
                self._review = {"running": bool(state.get("running")), "review": state.get("review")}
                self.reviewChanged.emit()

        self.app._call(lambda: self.app.client.review_state(pid), show, lambda _e: None)

    @Slot(bool)
    def startReview(self, staged: bool) -> None:
        if not self.current:
            return
        pid = self.current["id"]

        def started(found: dict[str, Any]) -> None:
            self._review = {"running": True, "done": 0, "total": found.get("files", 0)}
            self.reviewChanged.emit()

        def failed(error: Exception) -> None:
            self._review = {"error": str(error)}
            self.reviewChanged.emit()

        self.app.call_or_fail(lambda: self.app.client.review(pid, staged), started, failed)

    @Slot()
    def stopReview(self) -> None:
        if not self.current:
            return
        pid = self.current["id"]

        def stopped(_found: dict[str, Any]) -> None:
            self._review = {**self._review, "running": False}
            self.reviewChanged.emit()

        self.app.call_or_fail(lambda: self.app.client.stop_review(pid), stopped, lambda e: self.app.show_error(str(e)))

    def _review_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "project.review":
            self._review = {**self._review, "running": True, "error": "", "done": payload.get("done", 0),
                            "total": payload.get("total", 0)}  # fmt: skip
        else:
            self._review = {"running": False, "review": payload.get("review") or {}}
        self.reviewChanged.emit()

    @Slot(str, int)
    def openNote(self, path: str, line: int) -> None:
        """A note clicked: its file at its line - the lines noted marked; a note of the whole file: its changes."""
        if line > 0:
            self.openFileAt(path, line)
        else:
            self.openFile(path, True)

    def _commit_text(self) -> str:
        found = self._review.get("review") or {}
        subject, body = found.get("subject", ""), found.get("body", "")
        return subject + (f"\n\n{body}" if body else "")

    @Slot()
    def copyCommit(self) -> None:
        """(В1а) The commit message copied: the person commits in the terminal - the window writes nothing to git."""
        text = self._commit_text()
        if text.strip():
            self.app.copy(text)
            self.app.flash(tr("Текст коммита скопирован"))

    @Slot()
    def discussReview(self) -> None:
        """«Обсудить в чате»: a new session of the project, the notes in its input - to be fixed there."""
        found = self._review.get("review") or {}
        lines = [tr("Замечания проверки изменений:")]
        lines += [f"- {n['path']}{':' + str(n['line']) if n.get('line') else ''} — {n['text']}"
                  for n in found.get("notes", [])]  # fmt: skip
        if len(lines) == 1:
            lines.append(tr("Замечаний нет — по мнению модели"))
        self.app.newProjectChat()
        self.app.pane.draftRestored.emit("\n".join(lines))

    def _files_changed(self, payload: dict[str, Any]) -> None:
        more = bool(payload.get("more"))
        opened = {""} | {row["path"] for row in self.tree.rows if row["dir"] and row["open"]}
        if more or opened & set(payload.get("folders", [])):
            self.reload_tree()
        self.app.editor.files_changed(self.currentId, payload.get("changed", []), more)
        path = self._file.get("path")
        if path and (more or path in payload.get("changed", [])):
            self._load_file(path, bool(self._file.get("diffMode")), reloading=True)

    # ================= search =================

    @Slot(str, bool, bool)
    def search(self, text: str, regex: bool, case_sensitive: bool) -> None:
        """Searches the open project once typing pauses; an empty text goes back to the tree."""
        self._search_args = (text, regex, case_sensitive)
        self._search_gen += 1
        if not text.strip():
            self._search_timer.stop()
            self._search, self._searching = None, False
        else:
            self._searching = True
            self._search_timer.start()
        self.searchChanged.emit()

    @Slot(bool)
    def setSymbolSearch(self, on: bool) -> None:
        """Definitions only (the symbol index) or the text of the files; the current query runs again."""
        self._symbol_mode = on
        self.search(*self._search_args)

    def _run_search(self) -> None:
        text, regex, case_sensitive = self._search_args
        if not self.current or not text.strip():
            return
        pid, generation = self.current["id"], self._search_gen
        case = "sensitive" if case_sensitive else "smart"
        symbols = self._symbol_mode

        def show(result: dict[str, Any]) -> None:
            if generation == self._search_gen:
                self._search, self._searching = result, False
                self.searchChanged.emit()

        def failed(error: Exception) -> None:
            if generation == self._search_gen:
                self._search, self._searching = {"files": [], "matches": 0, "error": str(error)}, False
                self.searchChanged.emit()
                self.app.show_error(tr("Поиск не удался: {error}", error=error))

        if symbols:
            self.app.call_or_fail(lambda: self.app.client.symbols(pid, q=text), show, failed)
        else:
            self.app.call_or_fail(lambda: self.app.client.search(pid, text, regex=regex, case=case), show, failed)

    @Slot()
    def loadOutline(self) -> None:
        """The open file's definitions, from the symbol index (asked anew each time: the file may have changed)."""
        path = self._file.get("path")
        if not self.current or not path:
            return
        pid = self.current["id"]
        self._outline = {"path": path, "rows": self._outline["rows"] if self._outline["path"] == path else [],
                         "state": "loading"}  # fmt: skip
        self.outlineChanged.emit()

        def show(result: dict[str, Any]) -> None:
            if self._outline["path"] == path:
                self._outline = {"path": path, "rows": project_rows.outline_rows(result["symbols"]), "state": "ready"}
                self.outlineChanged.emit()

        def failed(_error: Exception) -> None:
            if self._outline["path"] == path:
                self._outline = {"path": path, "rows": [], "state": "failed"}
                self.outlineChanged.emit()

        self.app._call(lambda: self.app.client.symbols(pid, path=path), show, failed)

    @Slot()
    def clearSearch(self) -> None:
        self.search("", False, False)

    @Slot(str, int)
    def openFileAt(self, path: str, line: int) -> None:
        """Opens the file (or keeps it open) and shows the line - in its editor's tab too, when it has one."""
        if (there := self.app.editor.show(self, path)) is not None:  # (66.7) its tab is another place's
            self.app.show_place(there.pane)
            self.app.editor.goto(self.currentId, path, line)
            return
        self._rail = path  # gone to from a search or a list: the rail's dot goes to its row as from the tree
        self.railChanged.emit()
        self.app.editor.goto(self.currentId, path, line)
        self.app.show_project_view()
        self._goto_seq += 1
        self._goto = (path, line)
        if self._file.get("path") == path and not self._file.get("diffMode") and self._file_data is not None:
            self._file = {**self._file, **self._goto_fields(self._file_data)}
            self.fileChanged.emit()
        else:
            self._load_file(path, False)

    def _goto_fields(self, data: dict[str, Any]) -> dict[str, Any]:
        if self._goto is None or self._goto[0] != data["path"]:
            return {"gotoLine": 0, "gotoOffset": -1, "gotoSeq": 0}
        line = self._goto[1]
        text = data.get("text", "").replace("\r\n", "\n")
        return {"gotoLine": line, "gotoOffset": project_rows.line_offset(text, line), "gotoSeq": self._goto_seq}

    # ================= the card (D24) =================

    @Property(list, notify=exportChanged)
    def exportTargets(self) -> list:
        """The files the card can go to, each with what writing it would do - for the menu."""
        return [{"id": t["target"], "name": t["path"], "note": tr(project_rows.EXPORT_MODES.get(t["mode"], t["mode"])),
                 "icon": "file", "enabled": t["mode"] != "unchanged"} for t in self._export]  # fmt: skip

    @Slot()
    def loadExport(self) -> None:
        if not self.current:
            return
        pid = self.current["id"]

        def show(answer: dict[str, Any]) -> None:
            if self.current and self.current["id"] == pid:
                self._export = answer["targets"]
                self.exportChanged.emit()

        self._export = []
        self.exportChanged.emit()
        self.app._call(lambda: self.app.client.card_export(pid), show)

    @Slot(str)
    def exportCard(self, target: str) -> None:
        """Writes the card into the project after the user agrees (D23: nothing appears there unasked)."""
        found = next((t for t in self._export if t["target"] == target), None)
        if not self.current or found is None or found["mode"] == "unchanged":
            return
        pid, path = self.current["id"], found["path"]
        text = project_rows.export_question(found)

        def decide(yes: bool) -> None:
            if not yes:
                return

            def done(_answer: dict[str, Any]) -> None:
                self.app.flash(tr("Карточка записана в {path}", path=path))
                self.loadExport()

            self.app._call(lambda: self.app.client.export_card(pid, [target]), done)

        self.app._ask(tr("Записать карточку в {path}?", path=path), text, tr("Записать"), decide)

    def load_card(self) -> None:
        if not self.current or self.app.client is None:
            return
        pid = self.current["id"]

        def show(card: dict[str, Any]) -> None:
            if pid == self.currentId:
                self._card = card
                self.cardChanged.emit()

        self.app._call(lambda: self.app.client.card(pid), show, lambda _e: None)

    def _card_writer(self) -> str:
        """Who drafts: the model of the role «cards» (D39), else the chosen one if local, else the first local one
        (D24: local by default) - one the user marked as writing Russian with errors only when no other is (25.5)."""
        if self.app.role_model("cards"):
            return self.app.role_model("cards")
        chosen = self.app.models.get(self.app.pane.modelId)
        local = [m for m in self.app.model_list if m.get("locality") == "local"]
        if chosen and chosen.get("locality") == "local":
            local = [chosen, *(m for m in local if m["id"] != chosen["id"])]
        best = next((m for m in local if not m.get("weak_russian")), local[0] if local else None)
        return best["id"] if best else self.app.pane.modelId

    @Slot()
    def updateCard(self) -> None:
        """A draft that brings the confirmed card up to date: only the sections the changes touch (D24)."""
        self.draftCard(update=True)

    @Slot()
    def draftCard(self, update: bool = False) -> None:
        if not self.current:
            return
        pid, model_id = self.current["id"], self._card_writer()
        self._card_error = ""
        self._card = {**self._card, "drafting": True}
        self.cardChanged.emit()

        def failed(error: Exception) -> None:
            self._card = {**self._card, "drafting": False}
            self._card_error = str(error)
            self.cardChanged.emit()
            self.app.show_error(tr("Черновик карточки не начат: {error}", error=error))

        self.app.call_or_fail(lambda: self.app.client.draft_card(pid, model_id, update=update), None, failed)

    @Slot(str)
    def confirmCard(self, text: str) -> None:
        if not self.current:
            return
        pid = self.current["id"]

        def done(card: dict[str, Any]) -> None:
            if pid == self.currentId:
                self._card = card
                self.cardChanged.emit()
            self.app.flash(tr("Карточка подтверждена, версия {version}", version=card["confirmed"]["version"]))

        self.app._call(lambda: self.app.client.confirm_card(pid, text), done)

    @Slot(int)
    def restoreCard(self, version: int) -> None:
        if self.current:
            pid = self.current["id"]
            self.app._call(lambda: self.app.client.restore_card(pid, version), lambda _c: self.load_card())

    @Slot()
    def dropCardDraft(self) -> None:
        if self.current:
            pid = self.current["id"]
            self.app._call(lambda: self.app.client.drop_card_draft(pid), lambda _r: self.load_card())

    # ================= links between projects (D25): everyone's =================

    def load_links(self) -> None:
        self.list.load_links()

    @Slot()
    def scanLinks(self) -> None:
        self.list.scanLinks()

    @Slot(int, str)
    def confirmLink(self, link_id: int, description: str) -> None:
        self.app._call(lambda: self.app.client.set_link(link_id, status="confirmed", description=description),
                       lambda _r: self.list.load_links())  # fmt: skip

    @Slot(int)
    def rejectLink(self, link_id: int) -> None:
        self.app._call(lambda: self.app.client.set_link(link_id, status="rejected"),
                       lambda _r: self.list.load_links())  # fmt: skip

    @Slot(int)
    def deleteLink(self, link_id: int) -> None:
        self.app._call(lambda: self.app.client.delete_link(link_id), lambda _r: self.list.load_links())

    # ================= what models wrote (stage 5, D17) =================

    def load_changes(self) -> None:
        if not self.current or self.app.client is None:
            return
        pid = self.current["id"]

        def show(found: tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]) -> None:
            if pid == self.currentId:
                self._changes, self._rules, self._history = found
                self.changesChanged.emit()

        client = self.app.client
        self.app._call(lambda: (client.changes(pid), client.rules(pid), client.history(pid)), show, lambda _e: None)

    @Slot(int)
    def revertChange(self, change_id: int) -> None:
        """Undo a model's write: asked first; if the file changed since, asked again whether to lose that."""
        found = next((c for c in self._changes if c["id"] == change_id), None)
        if found is None or found.get("reverted_at"):
            return
        path = found["path"]

        def undo(force: bool) -> None:
            def failed(error: Exception) -> None:
                if not force and getattr(error, "code", None) == "changed":  # by the hub's code (Х4), not its words
                    self.app._ask(
                        tr("{path} изменился после этой правки", path=path),
                        tr(
                            "Откат вернёт файл к виду до правки модели, и всё, что менялось в нём потом, пропадёт. "
                            "Откатить всё равно?"
                        ),
                        tr("Откатить"),
                        lambda yes: undo(True) if yes else None,
                    )
                else:
                    self.app.show_error(tr("Не откатилось: {error}", error=error))

            def done(_change: dict[str, Any]) -> None:
                self.app.flash(tr("Правка {path} откачена", path=path))
                self.load_changes()

            self.app._call(lambda: self.app.client.revert_change(change_id, force=force), done, failed)

        made = (
            tr("Правка модели отменится: созданный моделью файл будет удалён.")
            if found["before_hash"] is None
            else tr("Правка модели отменится: файл вернётся к виду до неё.")
        )
        self.app._ask(tr("Откатить правку {path}?", path=path), made, tr("Откатить"),
                      lambda yes: undo(False) if yes else None)  # fmt: skip

    @Slot(int)
    def removeRule(self, rule_id: int) -> None:
        self.app._call(lambda: self.app.client.delete_rule(rule_id), lambda _r: self.load_changes())

    # ================= notes (D22 L4) =================

    def load_notes(self) -> None:
        if not self.current or self.app.client is None:
            return
        pid = self.current["id"]

        def show(found: list[dict[str, Any]]) -> None:
            if pid == self.currentId:
                self._notes = found
                self.notesChanged.emit()

        self.app._call(lambda: self.app.client.notes(pid), show, lambda _e: None)

    @Slot(str)
    def addNote(self, text: str) -> None:
        if self.current and text.strip():
            pid = self.current["id"]
            self.app._call(lambda: self.app.client.add_note(pid, text), lambda _n: self.load_notes())

    @Slot(int, str)
    def updateNote(self, note_id: int, text: str) -> None:
        if text.strip():
            self.app._call(lambda: self.app.client.update_note(note_id, text), lambda _n: self.load_notes())

    @Slot(int)
    def deleteNote(self, note_id: int) -> None:
        self.app._call(lambda: self.app.client.delete_note(note_id), lambda _r: self.load_notes())

    # ================= processes =================

    @Slot(int)
    def askStopProcess(self, pid: int) -> None:
        process = next((p for p in self.list._processes.get(self.currentId, []) if p["pid"] == pid), None)
        if process is None or process.get("hub") or process.get("holds_hub"):  # the hub refuses both (ВО41, ВО95)
            return

        def decide(yes: bool) -> None:
            if not yes:
                return

            def done(result: dict[str, Any]) -> None:
                if result.get("stopped"):
                    self.app.flash(tr("Процесс {name} завершён", name=process["name"]))
                else:
                    self.app.show_error(tr("Процесс {name} не завершился", name=process["name"]))

            self.app._call(lambda: self.app.client.stop_process(pid), done)

        self.app._ask(
            tr("Завершить {name} (PID {pid})?", name=process["name"], pid=pid),
            tr("Вместе с его дочерними процессами. Что в нём не сохранено, пропадёт."),
            tr("Завершить"),
            decide,
        )

    @Slot(int)
    def openPort(self, port: int) -> None:
        QDesktopServices.openUrl(QUrl(f"http://localhost:{port}/"))

    # ================= small commands =================

    @Slot(str)
    def openFolder(self, path: str) -> None:
        """Shows the project folder (or the folder of `path` in it) in Explorer."""
        if not self.current:
            return
        target = Path(self.current["path"]) / path if path else Path(self.current["path"])
        if not target.is_dir():
            target = target.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    @Slot(str)
    def copyPath(self, path: str) -> None:
        if self.current:
            full = Path(self.current["path"]) / path if path else Path(self.current["path"])
            self.app._clipboard().setText(str(full))
            self.app.flash(tr("Путь скопирован"), ms=2000)

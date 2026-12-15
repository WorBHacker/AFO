"""«Песочница» in the window (D17, stage 9.4b): a chat in this mode writes into a git worktree of each project; a bar
over the composer says how many files the model changed, and the sheet shows them with their diff - «Применить» puts
them onto the project, «Отбросить» throws them away.

A coordinator's run (16.2, D50): its tasks wrote into sandboxes of their own; the same bar and sheet show what each
left, and «Применить всё» puts them onto the projects in the order the tasks ran, «Отбросить всё» throws them away.

Each file has a tick (17.1, D51), on by default: a file unticked stays in the sandbox, and the button says
«Применить выбранные (N из M)». After applying, what is left comes back ticked. A changed text file shows its hunks
(17.4), each with a tick too: the file's tick says all, a part or none; a click on a part takes all of it again, and a
hunk of a file that was off takes only itself.

What git does not see (the audit of internal errors, ВО34): the files of the copy that .gitignore hides are rows of
their own under the diff, their ticks off - one goes onto the project only when ticked. An apply that would take the
copy away with such files still in it asks first; the answer says how many stayed or went.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from common.i18n import N_, plural, tr

from .approvals import PREVIEW_LINES, preview_lines

if TYPE_CHECKING:
    from .chat_pane import ChatPane
    from .controller import Controller

STATUS = {"added": N_("новый"), "deleted": N_("удалён"), "changed": N_("изменён")}
HUNK_LINES = 80  # a hunk's lines shown in the sheet; the rest is said


def file_key(task: str, project_id: str, path: str) -> str:
    """A file's tick: the task ("" for the chat's own sandbox), the project, the path."""
    return "\x1f".join((task, project_id, path))


def applied_text(result: dict[str, Any]) -> str:
    """What «Применить» did - or that it waits for the model's turn to end (19.7)."""
    if result.get("deferred"):
        return tr("Применится после хода: модель ещё пишет")
    if result.get("conflicts"):
        text = tr("Применено, но с конфликтами: {files} — поправьте их в проекте",
                  files=", ".join(result["conflicts"]))  # fmt: skip
    else:
        text = tr("Применено к проекту: {count} файлов", count=len(result.get("applied", [])))
    if result.get("kept"):
        text += " " + tr("Остальные файлы ({count}) ждут в песочнице.", count=len(result["kept"]))
    return text + aside_text(result)


def aside_text(result: dict[str, Any]) -> str:
    """What else an apply did, each sentence after a space: what git does not see, the kept old files, the copy."""
    text = ""
    if result.get("hidden_lost"):  # ВО34: what git does not see and nobody ticked
        text += " " + tr("Скрытые от git файлы ({count}) не перенесены и удалены вместе с копией.",
                         count=result["hidden_lost"])  # fmt: skip
    if result.get("hidden_left"):
        text += " " + tr("Скрытые от git файлы ({count}) остались в песочнице.", count=result["hidden_left"])
    if kept := result.get("replaced"):  # ВО117: the project's own files a hidden one went over, kept by the hub
        text += " " + tr("Прежние файлы проекта, которые заменены ({count}), сохранены в {folder}",
                         count=len(kept.get("files") or []), folder=kept.get("folder", ""))  # fmt: skip
    if result.get("unfinished"):  # ВО70: the files went, the copy did not move on - the hub's words
        text += " " + result["unfinished"]
    return text


def discarded_text(result: dict[str, Any]) -> str:
    """What «Отбросить» did - or that it waits for the model's turn to end (the audit of internal errors, ВО35)."""
    if result.get("deferred"):
        return tr("Отбросится после хода: модель ещё пишет")
    return tr("Правки песочницы отброшены")


def apply_text(ticked: int, total: int, everything: str, partial: bool = False) -> str:
    if ticked == total:
        return tr("Применить отмеченное") if partial else everything
    return tr("Применить выбранные ({ticked} из {total})", ticked=ticked, total=total)


def file_row(f: dict[str, Any], key: str, skipped: frozenset | set, skipped_hunks: dict) -> dict[str, Any]:
    """A file with its tick - and its hunks, each with its own when there are two or more (17.4): the file's tick
    is all, part or none."""
    hunks = f.get("hunks") or []
    choosable = len(hunks) >= 2
    gone = skipped_hunks.get(key, set()) if choosable else set()
    ticks = [key not in skipped and h["index"] not in gone for h in hunks]
    state = ("none" if key in skipped or (choosable and not any(ticks))
             else "part" if choosable and not all(ticks) else "all")  # fmt: skip
    rows = []
    for h, ticked in zip(hunks, ticks, strict=True):
        lines = preview_lines({"kind": "diff", "text": h["text"]})
        rows.append({"index": h["index"], "number": h["index"] + 1, "header": h["header"], "ticked": ticked,
                     "lines": lines[:HUNK_LINES], "more": tr("… ещё {count} строк", count=len(lines) - HUNK_LINES)
                     if len(lines) > HUNK_LINES else ""})  # fmt: skip
    return {"path": f["path"], "label": f"{f['path']} — {tr(STATUS.get(f['status'], f['status']))}", "key": key,
            "ticked": state != "none", "state": state, "choosable": choosable, "hunks": rows}  # fmt: skip


def hidden_row(h: dict[str, Any], key: str, taken: frozenset | set) -> dict[str, Any]:
    """A file of the copy that git does not see (ВО34), its tick off until the user sets it."""
    if h.get("folder"):
        label = tr("{path} — папка, скрыта от git", path=h["path"])
        label += tr(", такая есть и в проекте: одноимённые файлы заменятся") if h.get("replaces") else ""
    else:
        label = tr("{path} — скрыт от git", path=h["path"])
        label += tr(", заменит файл проекта (прежний AFO сохранит)") if h.get("replaces") else ""
    return {"path": h["path"], "label": label, "key": key, "ticked": key in taken}


def sandbox_rows(projects: list[dict[str, Any]], task: str = "", skipped: frozenset | set = frozenset(),
                 skipped_hunks: dict | None = None, taken: frozenset | set = frozenset()) -> list[dict]:  # fmt: skip
    rows = []
    for p in projects:
        # what git does not see - of the chat's own copy and of a coordinator's tasks' copies too (ВО116)
        hidden = [hidden_row(h, file_key(task, p["project_id"], h["path"]), taken) for h in p.get("hidden") or []]
        if not (p.get("files") or p.get("error") or hidden):
            continue
        files = [file_row(f, file_key(task, p["project_id"], f["path"]), skipped, skipped_hunks or {})
                 for f in p.get("files", [])]  # fmt: skip
        ticked = sum(f["ticked"] for f in files)
        took = sum(h["ticked"] for h in hidden)
        partial = any(f["state"] == "part" for f in files)
        apply = (tr("Применить выбранные ({ticked} из {total})", ticked=ticked + took, total=len(files) + len(hidden))
                 if took else apply_text(ticked, len(files), tr("Применить"), partial))  # fmt: skip
        rows.append({"id": p["project_id"], "name": p["name"], "error": p.get("error", ""), "files": files,
                     "hidden": hidden, "ticked": ticked + took, "partial": partial, "applyText": apply,
                     "hunked": bool(files) and all("hunks" in f for f in p["files"]),  # the hub sends hunks (17.4)
                     "lines": preview_lines({"kind": "diff", "text": p.get("diff", "")}),
                     "more": more_text(p)})  # fmt: skip
    return rows


def task_rows(tasks: list[dict[str, Any]], skipped: frozenset | set = frozenset(), skipped_hunks: dict | None = None,
              taken: frozenset | set = frozenset()) -> list[dict[str, Any]]:  # fmt: skip
    """A coordinator's tasks' sandboxes, one row per task and project: «[a] «Писатель» · proj»."""
    return [row | {"name": f"[{t['task_id']}] «{t['agent']}» · {row['name']}"}
            for t in tasks for row in sandbox_rows(t.get("projects", []), t["task_id"], skipped,
                                                   skipped_hunks, taken)]  # fmt: skip


def parts(rows: list[dict[str, Any]]) -> dict[str, list[int]]:
    """Of each file taken in part, the hunks ticked (17.4)."""
    return {f["path"]: [h["index"] for h in f["hunks"] if h["ticked"]]
            for row in rows for f in row["files"] if f["state"] == "part"}  # fmt: skip


def more_text(project: dict[str, Any]) -> str:
    """What of the diff is not shown (D46): the window shows its first lines; the hub sends at most 400 000 characters
    - «Применить» takes every file all the same."""
    diff = str(project.get("diff") or "")
    total = len(diff.splitlines())
    cut = int(project.get("diff_chars") or 0) > len(diff)
    if total <= PREVIEW_LINES and not cut:
        return ""
    shown = min(total, PREVIEW_LINES)
    if cut:
        return tr("Показаны первые {shown} строк из {total} с лишним — «Применить» переносит все файлы целиком.",
                  shown=shown, total=total)  # fmt: skip
    return tr("Показаны первые {shown} строк из {total} — «Применить» переносит все файлы целиком.", shown=shown,
              total=total)  # fmt: skip


class SandboxView(QObject):
    changed = Signal()

    def __init__(self, app: Controller, pane: ChatPane):
        super().__init__(pane)
        self.app = app
        self.pane = pane  # the place whose chat it is (66.1)
        self._conversation = ""
        self._projects: list[dict[str, Any]] = []
        self._tasks: list[dict[str, Any]] = []  # a coordinator's tasks' sandboxes (16.2)
        self._skipped: set[str] = set()  # the files unticked (17.1): file_key
        self._skipped_hunks: dict[str, set[int]] = {}  # a file's hunks unticked (17.4), by file_key
        self._taken: set[str] = set()  # the files git does not see that are ticked (ВО34): file_key
        self._goal = False  # the chat's goal is open: its copy stays after «Применить» (19.2)
        self._busy = False

    def _own(self) -> bool:
        return (self.pane.contextSettings or {}).get("mode") == "sandbox"

    @Property(bool, notify=changed)
    def active(self) -> bool:
        return self._own() or bool(self._tasks)

    @Property(int, notify=changed)
    def count(self) -> int:
        return sum(len(p.get("files", [])) for p in self._projects)

    @Property(int, notify=changed)
    def hiddenCount(self) -> int:
        """The files of the chat's own copy that git does not see (ВО34)."""
        return sum(len(p.get("hidden") or []) for p in self._projects)

    @Property(list, notify=changed)
    def projects(self) -> list:
        return sandbox_rows(self._projects, "", self._skipped, self._skipped_hunks, self._taken)

    @Property(int, notify=changed)
    def taskCount(self) -> int:
        return sum(len(p.get("files", [])) for t in self._tasks for p in t.get("projects", []))

    @Property(list, notify=changed)
    def tasks(self) -> list:
        return task_rows(self._tasks, self._skipped, self._skipped_hunks, self._taken)

    @Property(int, notify=changed)
    def taskTicked(self) -> int:
        return sum(row["ticked"] for row in self.tasks)

    @Property(str, notify=changed)
    def taskApplyText(self) -> str:
        rows = self.tasks
        took = sum(h["ticked"] for row in rows for h in row["hidden"])
        if took:  # a file git does not see ticked (ВО116): counted with the rest, as at the chat's own copy
            return tr("Применить выбранные ({ticked} из {total})", ticked=self.taskTicked,
                      total=self.taskCount + sum(len(row["hidden"]) for row in rows))  # fmt: skip
        return apply_text(self.taskTicked, self.taskCount, tr("Применить всё"), any(row["partial"] for row in rows))

    @Slot(str)
    def tick(self, key: str) -> None:
        """A file's tick (17.1): off - on; a part of it (17.4) - all of it; all - off. One git does not see
        (ВО34): on - off."""
        if key in self._hidden_keys():
            self._taken.symmetric_difference_update({key})
        elif key in self._skipped:
            self._skipped.discard(key)
            self._skipped_hunks.pop(key, None)
        elif self._skipped_hunks.pop(key, None) is None:
            self._skipped.add(key)
        self.changed.emit()

    @Slot(str, int)
    def tickHunk(self, key: str, index: int) -> None:
        """A hunk's tick (17.4); of a file that was off, the hunk alone comes on."""
        if key in self._skipped:
            self._skipped.discard(key)
            total = next((len(f["hunks"]) for f in self._files() if f["key"] == key), 0)
            self._skipped_hunks[key] = set(range(total)) - {index}
        else:
            self._skipped_hunks.setdefault(key, set()).symmetric_difference_update({index})
        self.changed.emit()

    def _files(self) -> list[dict[str, Any]]:
        return [f for row in [*self.projects, *self.tasks] for f in row["files"]]

    def _keys(self) -> set[str]:
        return {f["key"] for f in self._files()}

    def _hidden_keys(self) -> set[str]:
        return {h["key"] for row in [*self.projects, *self.tasks] for h in row["hidden"]}

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._busy

    @Property(str, notify=changed)
    def summary(self) -> str:
        if self._tasks:
            n, k = self.taskCount, len(self._tasks)
            return tr("Подзадачи: изменено {n} {files} в {k} {copies} — посмотрите и примените или отбросьте", n=n,
                      files=plural(n, "файл", "файла", "файлов"), k=k,
                      copies=plural(k, "песочнице", "песочницах", "песочницах"))  # fmt: skip
        n, unseen = self.count, self.hiddenCount
        if not n and unseen:
            return tr("Песочница: в копии есть скрытые от git файлы ({count}) — посмотрите, нужны ли они в проекте",
                      count=unseen)  # fmt: skip
        if not n:
            return tr("Песочница: модель пишет в отдельную копию проекта — здесь появятся её правки")
        said = tr("Песочница: изменено {n} {files} — посмотрите и примените или отбросьте", n=n,
                  files=plural(n, "файл", "файла", "файлов"))  # fmt: skip
        return said + (" " + tr("Есть и скрытые от git: {count}.", count=unseen) if unseen else "")

    @Slot()
    def load(self) -> None:
        """The chat's own sandbox (in «Песочница») and, for a coordinator's run, its tasks' (16.2)."""
        cid = self.pane.current
        if self.app.client is None or not cid:
            self._conversation, self._projects, self._tasks = cid or "", [], []
            self.changed.emit()
            return

        def show(data: dict[str, Any]) -> None:
            if cid == self.pane.current:
                if cid != self._conversation:
                    self._skipped.clear()
                    self._skipped_hunks.clear()
                    self._taken.clear()
                self._conversation = cid
                self._projects = data.get("projects", []) if self._own() else []
                self._tasks = data.get("tasks", [])
                self._goal = bool(data.get("goal"))
                keys = self._keys()  # a file gone from the sandbox takes its ticks with it
                self._taken &= self._hidden_keys()
                self._skipped &= keys
                self._skipped_hunks = {k: v for k, v in self._skipped_hunks.items() if k in keys}
                self.changed.emit()

        self.app._call(lambda: self.app.client.sandbox(cid), show, lambda _e: None)

    def _act(self, call, said, done=None) -> None:
        cid = self._conversation
        self._busy = True
        self.changed.emit()

        def ok(result: dict[str, Any]) -> None:
            self._busy = False
            if done is not None:
                done()
            self.app.flash(said(result))
            self.load()

        def failed(error: Exception) -> None:
            self._busy = False
            self.app.show_error(tr("Не вышло: {error}", error=error))
            self.changed.emit()

        self.app.call_or_fail(lambda: call(cid), ok, failed)

    @Slot(str)
    def apply(self, project_id: str) -> None:
        row = next((r for r in self.projects if r["id"] == project_id), None)
        if row is None or not row["ticked"]:
            return
        took = [h["path"] for h in row["hidden"] if h["ticked"]]  # what git does not see goes only named (ВО34)
        everything = all(f["ticked"] for f in row["files"])
        files = None if everything and not took else [f["path"] for f in row["files"] if f["ticked"]] + took
        hunks = parts([row]) or None

        def untick() -> None:  # what is left comes back ticked - and what git does not see, unticked
            self._forget(row["files"])
            self._taken -= {h["key"] for h in row["hidden"]}

        def go() -> None:
            self._act(lambda cid: self.app.client.apply_sandbox(cid, project_id, files, hunks), applied_text, untick)

        left = len(row["hidden"]) - len(took)
        if left and everything and not hunks and not self._goal:  # nothing stays in the copy: it goes, they with it
            self.app._ask(tr("Применить без скрытых от git файлов?"),
                          tr("В копии останутся файлы, скрытые от git ({count}): в проект они не попадут и удалятся "
                             "вместе с копией. Чтобы взять их, отметьте их галочкой.", count=left),
                          tr("Применить без них"), lambda yes: go() if yes else None)  # fmt: skip
        else:
            go()

    def _forget(self, files: list[dict[str, Any]]) -> None:
        for f in files:
            self._skipped.discard(f["key"])
            self._skipped_hunks.pop(f["key"], None)

    @Slot(str)
    def discard(self, project_id: str) -> None:
        name = next((p["name"] for p in self._projects if p["project_id"] == project_id), "")

        def decide(yes: bool) -> None:
            if yes:
                self._act(lambda cid: self.app.client.discard_sandbox(cid, project_id), discarded_text)

        self.app._ask(tr("Отбросить правки в «{name}»?", name=name),
                      tr("Копия проекта и её ветка удалятся; сам проект не изменится."), tr("Отбросить"),
                      decide)  # fmt: skip

    @Slot()
    def applyAll(self) -> None:
        """Every task's sandboxes onto the projects, in the order the tasks ran (16.2) - or the files ticked (17.1)."""
        rows = self.tasks
        if not self.taskTicked:
            return
        files: dict[str, dict[str, list[str]]] | None = None
        took = sum(h["ticked"] for row in rows for h in row["hidden"])
        if self.taskTicked - took < self.taskCount or took:  # what git does not see goes only named (ВО116)
            files = {}
            for t in self._tasks:
                for row in task_rows([t], self._skipped, self._skipped_hunks, self._taken):
                    ticked = [f["path"] for f in row["files"] if f["ticked"]]
                    if ticked := ticked + [h["path"] for h in row["hidden"] if h["ticked"]]:
                        files.setdefault(t["task_id"], {})[row["id"]] = ticked
        hunks: dict[str, dict[str, dict[str, list[int]]]] = {}
        for t in self._tasks:
            for row in task_rows([t], self._skipped, self._skipped_hunks):
                if part := parts([row]):
                    hunks.setdefault(t["task_id"], {})[row["id"]] = part

        def said(result: dict[str, Any]) -> str:
            applied = result.get("applied", [])
            conflicts = [f"{x['project']}: {name}" for x in applied for name in x.get("conflicts", [])]
            text = (tr("Применено, но с конфликтами: {files} — поправьте их в проекте", files=", ".join(conflicts))
                    if conflicts else tr("Применено к проекту: {count} файлов",
                                         count=sum(len(x["files"]) for x in applied)))  # fmt: skip
            if result.get("kept"):
                text += " " + tr("Не применены (подзадача не закончилась): {tasks}", tasks=", ".join(result["kept"]))
            # what git does not see, left or gone with the copies (ВО116), each task's kept old files (ВО117) and
            # copy not moved on (ВО70): said as for the chat's own copy
            return text + aside_text(result) + "".join(aside_text(x) for x in applied)

        def untick() -> None:
            self._forget([f for row in rows for f in row["files"]])
            self._taken -= {h["key"] for row in rows for h in row["hidden"]}

        self._act(lambda cid: self.app.client.apply_tasks(cid, files, hunks or None), said, untick)

    @Slot()
    def discardAll(self) -> None:
        def decide(yes: bool) -> None:
            if yes:
                self._act(self.app.client.discard_tasks, lambda _r: tr("Правки подзадач отброшены"))

        self.app._ask(tr("Отбросить правки всех подзадач?"),
                      tr("Копии проектов и их ветки удалятся; сами проекты не изменятся."), tr("Отбросить всё"),
                      decide)  # fmt: skip

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if payload.get("conversation_id") in (None, self.pane.current):
            if kind == "sandbox.applied" and payload.get("after_turn"):  # what waited for the turn's end went (19.7)
                self.app.flash(tr("После хода: {said}", said=applied_text(payload)))
            elif kind == "sandbox.apply_failed":
                self.app.show_error(tr("После хода применить не вышло: {error}", error=payload.get("detail", "")))
            elif kind == "sandbox.discarded" and payload.get("after_turn"):  # ВО35: it waited for the turn too
                self.app.flash(tr("После хода: правки песочницы отброшены"))
            elif kind == "sandbox.discard_failed":
                self.app.show_error(tr("После хода отбросить не вышло: {error}", error=payload.get("detail", "")))
            self.load()

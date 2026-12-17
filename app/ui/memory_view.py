"""The agent's memory in the window (stage 9.3, D40, Q24): the facts the hub keeps for good - each with where it came
from and when, marked personal or allowed for a cloud model, corrected or deleted here - and the skills: plans of
finished tasks the user chose to keep, given to similar goals as a hint. Opened from the Agent mode.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from common.i18n import plural, tr

from .project_rows import local_time

if TYPE_CHECKING:
    from .controller import Controller


def fact_rows(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for f in facts:
        kept_by = str(f.get("source") or "")  # «user», «run:<id>», (К4) «chat:<id>» - a plain chat's model
        source = tr("вы") if kept_by == "user" else tr("чат") if kept_by.startswith("chat:") else tr("агент")
        when = local_time(f.get("created_at", ""))
        out.append(
            {
                "id": f["id"],
                "text": f["text"],
                "about": f.get("about") or "",
                "personal": f["personal"],
                "cloudOk": f["cloud_ok"],
                "meta": " · ".join(p for p in (f.get("about"), source, when) if p),
            }
        )
    return out


def skill_rows(skills: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """(75.1) A kept plan - its steps; a folder's skill - what it is for, «Чужой навык» when it came from outside."""
    rows = []
    for s in skills:
        folder = s.get("kind") == "folder"
        about = s.get("description", "") if folder else "\n".join(
            f"{n}. {st['title']}" for n, st in enumerate(s["steps"], 1))  # fmt: skip
        # «2 шага · прочитан 2 раза», not «шагов 2 · прочитан 2 раз» (Д16.3)
        steps, uses, when = len(s["steps"]), s.get("uses", 0), local_time(s.get("created_at", ""))
        read = tr("прочитан {uses} {times}", uses=uses, times=plural(uses, "раз", "раза", "раз"))
        meta = (tr("чужой навык · {read} · {when}", read=read, when=when) if s.get("origin") == "outside" else
                tr("{steps} {word} · {read} · {when}", steps=steps, word=plural(steps, "шаг", "шага", "шагов"),
                   read=read, when=when))  # fmt: skip
        rows.append({"id": s["id"], "name": s["name"], "goal": s["goal"], "steps": about, "meta": meta,
                     "enabled": bool(s.get("enabled", True)), "outside": s.get("origin") == "outside"})  # fmt: skip
    return rows


class MemoryView(QObject):
    changed = Signal()
    # (step О9) a fact the hub has kept, as sent: the field that held it empties - not before (a refused one went with
    # its words), and not when another one was typed meanwhile
    factKept = Signal(str)

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._facts: list[dict[str, Any]] = []
        self._skills: list[dict[str, Any]] = []
        self._query = ""
        self._preview: dict[str, Any] = {}  # (75.2) a folder shown before it is installed
        self._preview_path = ""

    @Property(list, notify=changed)
    def facts(self) -> list:
        return fact_rows(self._facts)

    @Property(list, notify=changed)
    def skills(self) -> list:
        return skill_rows(self._skills)

    @Property(str, notify=changed)
    def query(self) -> str:
        return self._query

    @Slot()
    def load(self) -> None:
        query = self._query

        def show(found: tuple[list, list]) -> None:
            if query == self._query:
                self._facts, self._skills = found
                self.changed.emit()

        self.app._call(lambda: (self.app.client.memory_facts(query), self.app.client.skills(query)), show,
                       lambda _e: None)  # fmt: skip

    @Slot(str)
    def search(self, query: str) -> None:
        self._query = query.strip()
        self.load()

    @Slot(str, str, bool)
    def addFact(self, text: str, about: str, personal: bool) -> None:
        fact = text.strip()
        if not fact:
            return

        def kept(_found: dict[str, Any]) -> None:
            self.factKept.emit(fact)
            self.load()

        self.app.call_or_fail(lambda: self.app.client.add_fact(fact, about.strip(), personal), kept,
                              lambda e: self.app.show_error(tr("Не запомнено: {error}", error=e)))  # fmt: skip

    @Slot(int, str)
    def saveFact(self, fact_id: int, text: str) -> None:
        if text.strip():
            self._change(fact_id, text=text.strip())

    @Slot(int, str, bool)
    def setFlag(self, fact_id: int, name: str, value: bool) -> None:
        if name in ("personal", "cloud_ok"):
            self._change(fact_id, **{name: value})

    def _change(self, fact_id: int, **changes: Any) -> None:
        self.app.call_or_fail(lambda: self.app.client.change_fact(fact_id, **changes), lambda _f: self.load(),
                              lambda e: self.app.show_error(tr("Не изменено: {error}", error=e)))  # fmt: skip

    @Slot(int)
    def deleteFact(self, fact_id: int) -> None:
        self.app.call_or_fail(lambda: self.app.client.delete_fact(fact_id), lambda _r: self.load(),
                              lambda e: self.app.show_error(tr("Не удалено: {error}", error=e)))  # fmt: skip

    @Slot(int)
    def deleteSkill(self, skill_id: int) -> None:
        self.app.call_or_fail(lambda: self.app.client.delete_skill(skill_id), lambda _r: self.load(),
                              lambda e: self.app.show_error(tr("Не удалено: {error}", error=e)))  # fmt: skip

    # ---------- (75.2) a skill from a folder ----------

    @Property("QVariantMap", notify=changed)
    def preview(self) -> dict:
        return self._preview

    @Slot(str)
    def previewSkill(self, url: str) -> None:
        """«Добавить навык из папки…»: the folder shown first - nothing copied yet."""
        path = QUrl(url).toLocalFile() if url.startswith("file:") else url

        def shown(found: dict[str, Any]) -> None:
            self._preview, self._preview_path = found, path
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.preview_skill(path), shown,
                              lambda e: self.app.show_error(tr("Не навык: {error}", error=e)))  # fmt: skip

    @Slot()
    def installSkill(self) -> None:
        path = self._preview_path

        def done(found: dict[str, Any]) -> None:
            self.closePreview()
            self.app.flash(tr("Навык «{name}» установлен: задача получит его, когда вы выберете его для дела",
                              name=found["name"]))  # fmt: skip
            self.load()

        if path:
            self.app.call_or_fail(lambda: self.app.client.install_skill(path), done,
                                  lambda e: self.app.show_error(tr("Не установлен: {error}", error=e)))  # fmt: skip

    @Slot()
    def closePreview(self) -> None:
        if self._preview:
            self._preview, self._preview_path = {}, ""
            self.changed.emit()

    @Slot(int, bool)
    def setSkillEnabled(self, skill_id: int, enabled: bool) -> None:
        self.app.call_or_fail(lambda: self.app.client.set_skill_enabled(skill_id, enabled), lambda _r: self.load(),
                              lambda e: self.app.show_error(tr("Не вышло: {error}", error=e)))  # fmt: skip

    @Slot(str, str)
    def keepSkill(self, run_id: str, name: str) -> None:
        """A finished task's plan as a skill (the user chose to, from its report)."""

        def done(found: dict[str, Any]) -> None:
            self.app.flash(tr("Навык «{name}» сохранён: похожие задачи получат его подсказкой", name=found["name"]))
            self.load()

        self.app.call_or_fail(lambda: self.app.client.add_skill(run_id, name), done,
                              lambda e: self.app.show_error(tr("Навык не сохранён: {error}", error=e)))  # fmt: skip

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "memory.changed":
            self.load()

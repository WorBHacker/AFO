"""(84.5) «База знаний» in the window: the folders - how far each is read, «Можно облачным моделям», «Пауза»,
«Перечитать», «Убрать»; «Подключить папку»; «Спросить по папке» - a new chat with the knowledge base's tools (they
come only to a new chat, risk 2). (84.6) A model's «(file, p. N)» opens the page: drawn for a PDF, its text for the
rest, and «Открыть файл»."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from common.i18n import tr

if TYPE_CHECKING:
    from .controller import Controller


def card(folder: dict[str, Any], progress: dict[str, int] | None) -> dict[str, Any]:
    lines = [tr("файлов: {files}, страниц: {pages}", files=folder.get("files", 0), pages=folder.get("pages", 0))]
    if folder.get("broken"):
        lines.append(tr("не прочитано: {count}", count=folder["broken"]))
    if folder.get("scans"):
        lines.append(tr("сканов: {count} — читаются по просьбе", count=folder["scans"]))
    if folder.get("remote"):
        lines.append(tr("Пропущено файлов «по требованию»: {count}", count=folder["remote"]))
    reading = ""
    if folder.get("reading") and progress:
        reading = tr("Разобрано {done} из {total}", done=progress.get("done", 0), total=progress.get("total", 0))
    elif folder.get("reading"):
        reading = tr("Разбираю…")
    return {**folder, "facts": " · ".join(lines), "readingText": reading}


class KnowledgeView(QObject):
    changed = Signal()
    pageShown = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._folders: list[dict[str, Any]] = []
        self._progress: dict[str, dict[str, int]] = {}
        self._page: dict[str, Any] = {}

    @Property(list, notify=changed)
    def folders(self) -> list:
        return [card(f, self._progress.get(f["id"])) for f in self._folders]

    @Property("QVariantMap", notify=changed)
    def page(self) -> dict:
        return self._page

    @Slot()
    def load(self) -> None:
        if self.app.client is None or not hasattr(self.app.client, "knowledge"):
            return

        def show(data: dict[str, Any]) -> None:
            self._folders = data.get("folders", [])
            self.changed.emit()

        self.app._call(lambda: self.app.client.knowledge(), show, lambda _e: None)

    @Slot(str)
    def add(self, url: str) -> None:
        path = QUrl(url).toLocalFile() or url
        if not path:
            return
        self.app.call_or_fail(lambda: self.app.client.add_knowledge(path), lambda _r: self.load(),
                              lambda e: self.app.show_error(tr("Папка не подключена: {error}", error=e)))  # fmt: skip

    @Slot(str, bool)
    def setCloud(self, folder_id: str, ok: bool) -> None:
        self.app.call_or_fail(lambda: self.app.client.change_knowledge(folder_id, cloud_ok=ok), lambda _r: self.load(),
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str, bool)
    def setPaused(self, folder_id: str, paused: bool) -> None:
        self.app.call_or_fail(lambda: self.app.client.change_knowledge(folder_id, paused=paused),
                              lambda _r: self.load(), lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str)
    def rescan(self, folder_id: str) -> None:
        self.app.call_or_fail(lambda: self.app.client.rescan_knowledge(folder_id), lambda _r: self.load(),
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str)
    def remove(self, folder_id: str) -> None:
        self.app.call_or_fail(lambda: self.app.client.remove_knowledge(folder_id), lambda _r: self.load(),
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str)
    def ask(self, folder_name: str) -> None:
        """«Спросить по папке»: a new chat - the knowledge base's tools come only to a new one (risk 2) - with the
        question begun in its input."""
        self.app.setMode("chats")
        self.app.newChat()
        pane = self.app.pane
        self.app.restore_draft(pane._here(), tr("По папке «{name}»: ", name=folder_name))

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "knowledge.progress":
            self._progress[payload.get("id", "")] = {"done": payload.get("done", 0), "total": payload.get("total", 0)}
            if not any(f["id"] == payload.get("id") and f.get("reading") for f in self._folders):
                self.load()
                return
            self.changed.emit()
        elif kind == "knowledge.changed":
            self._progress.pop(payload.get("id", ""), None)
            self.load()

    # ---------------------------------------------------------------- (84.6) a page opened from «(file, p. N)»

    @Slot(str)
    def openCited(self, url: str) -> None:
        file, _hash, page = url.removeprefix("afo-page:").partition("#")
        file = unquote(file)
        number = int(page) if page.isdigit() else 1

        def show(found: dict[str, Any]) -> None:
            picture = ""
            if found.get("picture"):
                target = Path(self.app.paths.root) / "cache" / "page.png"
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(base64.b64decode(found["picture"]))
                    picture = QUrl.fromLocalFile(str(target)).toString() + f"?{id(found)}"
                except OSError:
                    picture = ""
            self._page = {**found, "pictureUrl": picture,
                          "title": tr("{file}, стр. {page}", file=found.get("file", file), page=number)}  # fmt: skip
            self.changed.emit()
            self.pageShown.emit()

        self.app.call_or_fail(lambda: self.app.client.knowledge_page(file, number), show,
                              lambda e: self.app.show_error(tr("Страница не открылась: {error}", error=e)))  # fmt: skip

    @Slot()
    def openFile(self) -> None:
        path = self._page.get("full_path")
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

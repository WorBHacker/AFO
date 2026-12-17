"""(92.5) «Перевод документов» in the window: a file (Word, subtitles, PDF, text) and a language; the terms the model
proposes, each to change or keep untranslated; «Перевести» with how far it is and «Стоп»; the new file - opened or
shown in its folder (hub/translate.py)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from common import tongues
from common.i18n import tr

if TYPE_CHECKING:
    from .controller import Controller

FIRST_LANGUAGES = ("en", "ru", "de", "fr", "es", "it", "zh", "ja", "uz", "kk", "tr", "ar")


class TranslateView(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._now: dict[str, Any] = {}  # the translation on the screen
        self._error = ""

    @Property(list, constant=True)
    def languages(self) -> list:
        """The thirty languages, the usual ones first - a line between them and the rest, in the order of the alphabet:
        without it the order looked random (Д16.2)."""
        rest = sorted((c for c in tongues.NAMES if c not in FIRST_LANGUAGES), key=tongues.name)
        usual = [{"id": c, "name": tongues.name(c)} for c in FIRST_LANGUAGES if c in tongues.NAMES]
        return [*usual, {"section": " ", "id": "", "name": ""}, *({"id": c, "name": tongues.name(c)} for c in rest)]

    @Property("QVariantMap", notify=changed)
    def now(self) -> dict:
        found = dict(self._now)
        if found:
            found["fileName"] = Path(found.get("path", "")).name
            found["resultName"] = Path(found.get("result", "")).name if found.get("result") else ""
        return found

    @Property(str, notify=changed)
    def error(self) -> str:
        return self._error

    @Slot(str, str)
    def make(self, url: str, language: str) -> None:
        """A document chosen: read into pieces, its terms asked of the model."""
        path = QUrl(url).toLocalFile() or url
        self._error = ""

        def shown(found: dict[str, Any]) -> None:
            self._now = found
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._error = str(error)
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.new_translation(path, language), shown, failed)

    @Slot(int, str)
    def setTerm(self, index: int, target: str) -> None:
        terms = list(self._now.get("glossary") or [])
        if 0 <= index < len(terms):
            terms[index] = {**terms[index], "target": target.strip() or terms[index]["source"]}
            self._now = {**self._now, "glossary": terms}
            self.changed.emit()

    @Slot(int)
    def keepTerm(self, index: int) -> None:
        """«Не переводить»: the term stays as it is."""
        terms = list(self._now.get("glossary") or [])
        if 0 <= index < len(terms):
            self.setTerm(index, terms[index]["source"])

    @Slot(int)
    def dropTerm(self, index: int) -> None:
        terms = list(self._now.get("glossary") or [])
        if 0 <= index < len(terms):
            del terms[index]
            self._now = {**self._now, "glossary": terms}
            self.changed.emit()

    @Slot()
    def start(self) -> None:
        tid, terms = self._now.get("id"), list(self._now.get("glossary") or [])
        if not tid:
            return

        def work() -> dict:
            self.app.client.translation_glossary(tid, terms)
            return self.app.client.start_translation(tid)

        def shown(found: dict[str, Any]) -> None:
            self._now = found
            self.changed.emit()

        self.app.call_or_fail(work, shown, lambda e: self.app.show_error(tr("Перевод не начат: {error}", error=e)))

    @Slot()
    def stop(self) -> None:
        tid = self._now.get("id")
        if tid:
            self.app.call_or_fail(lambda: self.app.client.stop_translation(tid), self._shown, lambda e: None)

    def _shown(self, found: dict[str, Any]) -> None:
        self._now = found
        self.changed.emit()

    @Slot()
    def openResult(self) -> None:
        result = self._now.get("result")
        if result and os.path.isfile(result):
            QDesktopServices.openUrl(QUrl.fromLocalFile(result))

    @Slot()
    def showResult(self) -> None:
        result = self._now.get("result")
        if result:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(result).parent)))

    @Slot()
    def clear(self) -> None:
        self._now, self._error = {}, ""
        self.changed.emit()

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        """`translation.changed`: the one on the screen read anew - its terms came, how far, done."""
        tid = payload.get("id")
        if kind != "translation.changed" or tid != self._now.get("id") or self.app.client is None:
            return
        self.app._call(lambda: self.app.client.translation(tid), self._take, lambda _e: None)

    def _take(self, found: dict[str, Any]) -> None:
        if found.get("id") != self._now.get("id"):
            return
        if self._now.get("state") == "ready" and found.get("state") == "ready":  # the person's changes of the terms
            found = {**found, "glossary": self._now.get("glossary")}  # stay till «Перевести» saves them
        self._now = found
        self.changed.emit()

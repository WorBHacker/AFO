"""(93.4) «Учёба» in the window: the sets made of documents and lectures; a set's cards one at a time - «Показать
ответ», «Знаю», «Не знаю» (the due ones first); its test - options checked by the code, a free answer by the model
(«по мнению модели», the source's words beside it), «Итог: N из M»; its summary; «Выгрузить для Anki»; the daily
reminder as a notice (hub/study.py)."""

from __future__ import annotations

import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from common.i18n import tr

if TYPE_CHECKING:
    from .controller import Controller


class StudyView(QObject):
    changed = Signal()
    reminded = Signal(str, str)  # (93.3) title, words: the window's notice

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._sets: list[dict[str, Any]] = []
        self._set: dict[str, Any] = {}
        self._mode = "cards"
        self._shown = False  # the card's answer is shown
        self._asked = 0  # the test's question on the screen
        self._feedback: dict[str, Any] = {}
        self._tally = [0, 0]  # this round of the test: right, answered
        self._error = ""

    # ---------------------------------------------------------------- what QML reads

    @Property(list, notify=changed)
    def sets(self) -> list:
        return self._sets

    @Property("QVariantMap", notify=changed)
    def current(self) -> dict:
        return {k: v for k, v in self._set.items() if k != "cards"}

    @Property(str, notify=changed)
    def mode(self) -> str:
        return self._mode

    @Property(str, notify=changed)
    def error(self) -> str:
        return self._error

    def _today(self) -> str:
        return datetime.date.today().isoformat()

    def _cards(self) -> list[dict[str, Any]]:
        return [c for c in self._set.get("cards", []) if c["kind"] == "card"]

    def _questions(self) -> list[dict[str, Any]]:
        return [c for c in self._set.get("cards", []) if c["kind"] != "card"]

    @Property(int, notify=changed)
    def dueCount(self) -> int:
        return sum(1 for c in self._cards() if c.get("due", "") <= self._today())

    @Property("QVariantMap", notify=changed)
    def card(self) -> dict:
        """The card to repeat now - the first one due; {} - none today."""
        due = [c for c in self._cards() if c.get("due", "") <= self._today()]
        return {**due[0], "shown": self._shown} if due else {}

    @Property("QVariantMap", notify=changed)
    def question(self) -> dict:
        found = self._questions()
        return found[self._asked] if self._asked < len(found) else {}

    @Property("QVariantMap", notify=changed)
    def feedback(self) -> dict:
        return self._feedback

    @Property("QVariantMap", notify=changed)
    def tally(self) -> dict:
        return {"right": self._tally[0], "answered": self._tally[1], "of": len(self._questions()),
                "done": bool(self._questions()) and self._asked >= len(self._questions())}  # fmt: skip

    # ---------------------------------------------------------------- the sets

    @Slot()
    def load(self) -> None:
        if self.app.client is None or not hasattr(self.app.client, "study_sets"):
            return

        def shown(data: dict[str, Any]) -> None:
            self._sets = data.get("sets", [])
            self.changed.emit()

        self.app._call(lambda: self.app.client.study_sets(), shown, lambda _e: None)

    @Slot(str)
    def make(self, url: str) -> None:
        """«Учить…»: a document chosen - its set made in the hub, part by part."""
        path = QUrl(url).toLocalFile() or url
        self._error = ""

        def made(found: dict[str, Any]) -> None:
            self._take(found)
            self.load()

        def failed(error: Exception) -> None:
            self._error = str(error)
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.new_study_set(path), made, failed)

    @Slot(str)
    def openSet(self, set_id: str) -> None:
        self.app.call_or_fail(lambda: self.app.client.study_set(set_id), self._take,
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    def _take(self, found: dict[str, Any]) -> None:
        same = found.get("id") == self._set.get("id")
        self._set = found
        if not same:
            self._shown, self._asked, self._feedback, self._tally = False, 0, {}, [0, 0]
        self.changed.emit()

    @Slot(str)
    def setMode(self, mode: str) -> None:
        self._mode = mode
        self.changed.emit()

    # ---------------------------------------------------------------- cards

    @Slot()
    def showAnswer(self) -> None:
        self._shown = True
        self.changed.emit()

    @Slot(bool)
    def known(self, yes: bool) -> None:
        card = self.card
        if not card:
            return
        sid = self._set["id"]

        def moved(result: dict[str, Any]) -> None:
            for c in self._set.get("cards", []):
                if c["id"] == card["id"]:
                    c["due"] = result.get("due", c["due"])
            self._shown = False
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.study_answer(sid, card["id"], known=yes), moved,
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    # ---------------------------------------------------------------- the test

    @Slot(int)
    def choose(self, index: int) -> None:
        self._answer({"choice": index})

    @Slot(str)
    def write(self, text: str) -> None:
        if text.strip():
            self._answer({"text": text})

    def _answer(self, given: dict[str, Any]) -> None:
        question = self.question
        if not question or self._feedback:
            return
        sid = self._set["id"]

        def checked(result: dict[str, Any]) -> None:
            self._feedback = result
            self._tally = [self._tally[0] + bool(result.get("right")), self._tally[1] + 1]
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._feedback = {"error": str(error)}
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.study_answer(sid, question["id"], **given), checked, failed)

    @Slot()
    def nextQuestion(self) -> None:
        self._feedback = {}
        self._asked += 1
        self.changed.emit()

    @Slot()
    def againTest(self) -> None:
        self._feedback, self._asked, self._tally = {}, 0, [0, 0]
        self.changed.emit()

    # ---------------------------------------------------------------- out

    @Slot()
    def copySummary(self) -> None:
        if self._set.get("summary"):
            self.app.copy(self._set["summary"])
            self.app.flash(tr("Конспект скопирован"))

    @Slot(str)
    def exportAnki(self, url: str) -> None:
        """«Выгрузить для Anki»: the cards as a table of two columns, written where the person chose."""
        path = Path(QUrl(url).toLocalFile() or url)
        sid = self._set.get("id")
        if not sid:
            return

        def work() -> int:
            table = self.app.client.study_export(sid)
            path.write_bytes(table.encode("utf-8"))
            return table.count("\n")

        self.app.call_or_fail(work, lambda n: self.app.flash(tr("Выгружено карточек: {count}", count=n)),
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "study.reminder":
            self.reminded.emit(tr("Учёба"), payload.get("text", ""))
        elif kind == "study.changed":
            self.load()
            if payload.get("id") == self._set.get("id"):
                self.openSet(payload["id"])

"""(81.4) «Совет моделей» in the window: each answer's council - the other models' answers as tabs under it, how each
goes, «Стоп», «Сводка»; «Спросить ещё у…» (hub/council.py). Kept by the answer's message, so two chats side by side
show each its own; a chat opened again shows its councils as they were."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from common.i18n import N_, tr

if TYPE_CHECKING:
    from .controller import Controller

STATUS = {"running": N_("пишет…"), "done": "", "error": N_("не ответила"), "cancelled": N_("остановлено")}
SUBSCRIPTIONS = ("claude-code", "chatgpt")  # not in a council at its first step (hub/council.py)


class CouncilView(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._all: dict[str, dict[str, Any]] = {}  # message id -> {answers, summary}
        self._followed: set[str] = set()
        self._summing: set[str] = set()

    @Property("QVariantMap", notify=changed)
    def all(self) -> dict:
        return self._all

    @Property(list, notify=changed)
    def models(self) -> list:
        """The models a council may ask: local first, no subscription."""
        found = [{"id": m["id"], "name": m.get("name") or m["id"], "cloud": m.get("locality") == "cloud"}
                 for m in self.app.models.values()
                 if m.get("enabled", True) and m.get("provider") not in SUBSCRIPTIONS]  # fmt: skip
        return sorted(found, key=lambda m: (m["cloud"], m["name"].casefold()))

    def _name(self, model_id: str) -> str:
        return (self.app.models.get(model_id) or {}).get("name") or model_id

    def _shown(self, answer: dict[str, Any]) -> dict[str, Any]:
        return {**answer, "name": self._name(answer["model_id"]), "statusText": tr(STATUS.get(answer["status"], ""))}

    def _put(self, answer: dict[str, Any]) -> None:
        key = str(answer["message_id"])
        entry = self._all.get(key) or {"answers": [], "summary": None}
        answers = [a for a in entry["answers"] if a["id"] != answer["id"]]
        at = next((i for i, a in enumerate(entry["answers"]) if a["id"] == answer["id"]), len(answers))
        answers.insert(at, self._shown(answer))
        self._all = {**self._all, key: {**entry, "answers": answers}}
        self.changed.emit()

    @Slot(str)
    def follow(self, conversation: str) -> None:
        """The chat's councils read once it is open; events keep them fresh after."""
        if not conversation or conversation in self._followed or self.app.client is None:
            return
        self._followed.add(conversation)

        def show(data: dict[str, Any]) -> None:
            for key, entry in (data.get("messages") or {}).items():
                self._all[key] = {"answers": [self._shown(a) for a in entry.get("answers", [])],
                                  "summary": entry.get("summary")}  # fmt: skip
            self._all = dict(self._all)
            self.changed.emit()

        self.app._call(lambda: self.app.client.council_of_chat(conversation), show, lambda _e: None)

    @Slot(str, str)
    def ask(self, key: str, model_id: str) -> None:
        """«Спросить ещё у…»: that answer's question to the model; a budget it would cross is asked first."""
        message = key.removeprefix("m")
        if not message.isdigit():
            return

        def failed(error: Exception, force: bool = False) -> None:
            if getattr(error, "status", None) == 402 and not force:  # (81.3) asked before the start, not after
                self.app._ask(tr("Совет сверх бюджета"), f"{error}", tr("Отправить"),
                              lambda yes: yes and self.app.call_or_fail(
                                  lambda: self.app.client.council_ask(int(message), model_id, True), self._put,
                                  lambda e: failed(e, True)))  # fmt: skip
                return
            self.app.show_error(tr("Совет не спрошен: {error}", error=error))

        self.app.call_or_fail(lambda: self.app.client.council_ask(int(message), model_id), self._put, failed)

    @Slot(str)
    def cancel(self, answer_id: str) -> None:
        self.app.call_or_fail(lambda: self.app.client.council_cancel(answer_id), lambda _r: None,
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str)
    def summarize(self, key: str) -> None:
        message = key.removeprefix("m")
        if not message.isdigit() or message in self._summing:
            return
        self._summing.add(message)

        def done(summary: dict[str, Any]) -> None:
            self._summing.discard(message)
            entry = self._all.get(message) or {"answers": []}
            self._all = {**self._all, message: {**entry, "summary": summary}}
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._summing.discard(message)
            self.app.show_error(tr("Сводка не вышла: {error}", error=error))

        self.app.call_or_fail(lambda: self.app.client.council_summary(int(message)), done, failed)

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind in ("council.started", "council.done", "council.error") and payload.get("answer"):
            self._put(payload["answer"])
        elif kind == "council.delta":
            answer_id = payload.get("answer_id")
            for key, entry in self._all.items():
                for i, answer in enumerate(entry["answers"]):
                    if answer["id"] == answer_id:
                        changed = {**answer, "text": answer.get("text", "") + payload.get("text", "")}
                        self._all[key] = {**entry, "answers": [*entry["answers"][:i], changed,
                                                               *entry["answers"][i + 1:]]}  # fmt: skip
                        self._all = dict(self._all)
                        self.changed.emit()
                        return
        elif kind == "council.summary":
            key = str(payload.get("message_id"))
            entry = self._all.get(key) or {"answers": []}
            self._all = {**self._all, key: {**entry, "summary": payload.get("summary")}}
            self.changed.emit()

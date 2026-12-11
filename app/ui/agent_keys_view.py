"""The user's own API keys for the agent's http_request (stage 9.4b): a section of Connections. A key is named, tied
to its host and header; the hub adds it to the requests to that host only, and the model never sees it. Changes need
the connections' password (the ticket the Connections sheet holds); a key never comes back to the window.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from common.i18n import tr

if TYPE_CHECKING:
    from .controller import Controller


class AgentKeys(QObject):
    changed = Signal()
    saved = Signal()  # a key is in the hub: the key's field empties now, not at the click (Н34)

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._keys: list[dict[str, Any]] = []
        self._error = ""

    @Property(list, notify=changed)
    def items(self) -> list:
        return [{"name": k["name"], "host": k["host"], "header": k["header"], "set": bool(k.get("set")),
                 "note": f"{k['header']}: {k['prefix']}…" if k.get("set") else tr("ключ не задан")}
                for k in self._keys]  # fmt: skip

    @Property(str, notify=changed)
    def error(self) -> str:
        return self._error

    @Slot()
    def load(self) -> None:
        if self.app.client is None:
            return

        def show(data: dict[str, Any]) -> None:
            self._keys = data.get("keys", [])
            self.changed.emit()

        self.app._call(lambda: self.app.client.agent_keys(), show, lambda _e: None)

    def _run(self, fn, said, done=None) -> None:
        """`said`: the flash's words, or a function of the hub's answer that makes them."""
        self._error = ""

        def ok(data: dict[str, Any]) -> None:
            self._keys = data.get("keys", [])
            self.app.flash(said(data) if callable(said) else said, error=data.get("kept") is False)  # (ВО115)
            self.changed.emit()
            if done is not None:
                done()

        def failed(error: Exception) -> None:
            self._error = str(error)
            self.changed.emit()
            if getattr(error, "code", None) == "locked":
                self.app.connections.load()

        self.app.call_or_fail(fn, ok, failed)

    @Slot(str, str, str, str, str)
    def save(self, name: str, host: str, header: str, prefix: str, value: str) -> None:
        name, ticket = name.strip().lower(), self.app.connections.ticket
        body = {"host": host.strip(), "header": header.strip() or "Authorization", "prefix": prefix,
                "value": value.strip()}  # fmt: skip
        if not name or not body["host"]:
            self._error = tr("Нужны имя ключа и сайт, например weather и api.weather.example")
            self.changed.emit()
            return

        def said(data: dict[str, Any]) -> str:
            """The name the hub keeps it by - the one the agent must give («weather-api» is kept as «weather_api»):
            the answer's `name`, else its last key - the hub writes the one just saved last."""
            listed = data.get("keys") or [{}]
            kept = data.get("name") or listed[-1].get("name") or name
            if data.get("kept") is False and sys.platform == "darwin":  # a Mac's store is the Keychain (M1.6)
                return tr("Ключ «{name}» работает до перезапуска хаба: Связка ключей недоступна", name=kept)
            if data.get("kept") is False:  # (ВО115) Windows' store did not open: the hub holds it in memory
                return tr("Ключ «{name}» работает до перезапуска хаба: хранилище паролей Windows недоступно", name=kept)
            return tr("Ключ «{name}» сохранён в хабе", name=kept)

        self._run(lambda: self.app.client.set_agent_key(name, body, ticket), said, self.saved.emit)

    @Slot(str)
    def remove(self, name: str) -> None:
        ticket = self.app.connections.ticket

        def decide(yes: bool) -> None:
            if yes:
                self._run(lambda: self.app.client.delete_agent_key(name, ticket), tr("Ключ «{name}» удалён", name=name))

        self.app._ask(
            tr("Удалить ключ «{name}»?", name=name),
            tr("Запросы агента к его сайту пойдут без ключа."),
            tr("Удалить"),
            decide,
        )

    def on_event(self, _kind: str, _payload: dict[str, Any]) -> None:
        self.load()

"""(76.9) The catalog of connections in the window - a card of Connections: what each connection is, its version and
licence, what it needs, «Подключить» / «Отключить»; the calendar's private link; a personal one kept from cloud models
(В4); an outside server's writing turned on (76.6). A change needs the Connections open - the ticket the sheet holds.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from common.i18n import tr

if TYPE_CHECKING:
    from .controller import Controller


def card(found: dict[str, Any]) -> dict[str, Any]:
    """A connection as its card shows it."""
    outside = found.get("kind") == "mcp"
    meta = tr("{package} {version} · лицензия {licence}", package=found.get("package", ""),
              version=found.get("version", ""), licence=found.get("licence", "")) if outside else ""  # fmt: skip
    if found.get("connected"):
        state = tr("Подключено") if not outside or found.get("state") in ("", "ready") else \
            tr("Запускается…") if found.get("state") == "starting" else tr("Не отвечает")  # fmt: skip
    else:
        state = "; ".join(found.get("missing") or []) or tr("Не подключено")
    return {**found, "meta": meta, "stateText": state, "outside": outside, "needsLink": found.get("id") == "calendar",
            "needsFolder": "{folder}" in found.get("command", "")}  # fmt: skip


class ConnectorsView(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._items: list[dict[str, Any]] = []
        self._busy = ""
        self._note = {"ok": True, "text": ""}

    @Property(list, notify=changed)
    def items(self) -> list:
        return self._items

    @Property(str, notify=changed)
    def busy(self) -> str:
        """The connection being connected or changed now: its card waits."""
        return self._busy

    @Property(str, notify=changed)
    def note(self) -> str:
        return self._note["text"]

    @Property(bool, notify=changed)
    def noteOk(self) -> bool:
        return bool(self._note["ok"])

    @Slot()
    def load(self) -> None:
        if self.app.client is None:
            return

        def show(data: dict[str, Any]) -> None:
            self._items = [card(c) for c in data.get("connectors", [])]
            self.changed.emit()

        self.app._call(lambda: self.app.client.connectors(), show, lambda _e: None)

    def _run(self, connector: str, fn, said: str) -> None:
        self._busy = connector
        self._note = {"ok": True, "text": ""}
        self.changed.emit()

        def ok(data: Any) -> None:
            self._busy = ""
            self._note = {"ok": True, "text": said}
            if isinstance(data, dict) and "connectors" in data:
                self._items = [card(c) for c in data["connectors"]]
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._busy = ""
            self._note = {"ok": False, "text": str(error)}
            self.changed.emit()
            if getattr(error, "code", None) == "locked":
                self.app.connections.load()

        self.app.call_or_fail(fn, ok, failed)

    @Slot(str, str, str)
    def connect(self, connector: str, link: str, folder: str) -> None:
        """«Подключить»: the calendar with its link, «Git» with its folder; the rest as they are."""
        ticket = self.app.connections.ticket
        body = {k: v.strip() for k, v in (("link", link), ("folder", folder)) if v.strip()}
        self._run(connector, lambda: self.app.client.connect_connector(connector, body, ticket), tr("Подключено"))

    @Slot(str)
    def disconnect(self, connector: str) -> None:
        ticket = self.app.connections.ticket
        name = next((c["name"] for c in self._items if c["id"] == connector), connector)

        def decide(yes: bool) -> None:
            if yes:
                self._run(connector, lambda: self.app.client.disconnect_connector(connector, ticket), tr("Отключено"))

        self.app._ask(tr("Отключить «{name}»?", name=name),
                      tr("Его инструменты уйдут из новых чатов и задач; ссылка или запуск забудутся."), tr("Отключить"),
                      decide)  # fmt: skip

    @Slot(str, bool)
    def setCloud(self, connector: str, allowed: bool) -> None:
        ticket = self.app.connections.ticket
        said = tr("Облачные модели читают это подключение") if allowed else tr("Только локальная модель")
        self._run(connector, lambda: self.app.client.set_connector_cloud(connector, allowed, ticket), said)

    @Slot(str, bool)
    def setWriting(self, connector: str, allowed: bool) -> None:
        ticket = self.app.connections.ticket
        said = tr("Запись разрешена: каждое действие — с вашего подтверждения") if allowed else tr("Только чтение")
        self._run(connector, lambda: self.app.client.set_connector_writing(connector, allowed, ticket), said)

    @Slot()
    def loginBrowser(self) -> None:
        """(78.3) «Войти самому»: the agent's browser's profile in a window - the person signs in there."""
        ticket = self.app.connections.ticket
        said = tr("Войдите в нужные сайты в открывшемся окне и закройте его — агент продолжит с этими входами")
        self._run("browser", lambda: self.app.client.browser_login(ticket), said)

    @Slot()
    def clearBrowser(self) -> None:
        ticket = self.app.connections.ticket

        def decide(yes: bool) -> None:
            if yes:
                self._run("browser", lambda: self.app.client.browser_clear(ticket), tr("Профиль очищен"))

        self.app._ask(tr("Очистить профиль браузера агента?"),
                      tr("Все входы на сайты в нём забудутся; ваш обычный браузер это не затронет."), tr("Очистить"),
                      decide)  # fmt: skip

    def on_event(self, _kind: str, _payload: dict[str, Any]) -> None:
        self.load()

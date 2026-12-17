"""Outside MCP servers in the window (9.5, D42): a section of Connections. The list - each server's state, its tools
and their classes of action - is always seen; adding a server, its keys, turning it on or off, a tool's class and
removing it need the connections' password (a server is a program that runs as the user), with the ticket the
Connections sheet holds.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from common.i18n import N_, tr

if TYPE_CHECKING:
    from .controller import Controller

STATES = {"ready": N_("работает"), "starting": N_("запускается…"), "error": N_("ошибка"), "off": N_("выключен"),
          "stopped": N_("остановлен"),
          "unresponsive": N_("не отвечает")}  # was ready, and is gone or silent (ВО51)  # fmt: skip
CLASSES = [  # as the class menu lists them: id, name, what the hub does
    {"id": "read", "name": N_("только читает"), "note": N_("без вопроса")},
    {"id": "write", "name": N_("меняет данные"), "note": N_("спросить; ответ «для этого чата» запоминается")},
    {"id": "command", "name": N_("запускает команды"), "note": N_("спрашивать каждый новый вызов")},
    {"id": "network", "name": N_("ходит в сеть"), "note": N_("спрашивать каждый раз")},
    {"id": "send", "name": N_("отправляет от вашего имени"), "note": N_("спрашивать каждый раз")},
    {"id": "destructive", "name": N_("удаляет или необратимо меняет"), "note": N_("спрашивать каждый раз")},
]
CLASS_TEXT = {c["id"]: c["name"] for c in CLASSES}


def class_text(cls: str) -> str:
    return tr(CLASS_TEXT[cls]) if cls in CLASS_TEXT else cls


def env_lines(text: str) -> str:
    """The window's one line "KEY=value; KEY2=value" as the hub's KEY=value lines."""
    return "\n".join(part.strip() for part in text.replace("\n", ";").split(";") if part.strip())


def server_rows(data: dict[str, Any], opened: set[str]) -> list[dict[str, Any]]:
    """What the section lists: each server with its state in words and, when opened, its tools."""
    rows = []
    for s in data.get("servers", []):
        tools = s.get("tools") or []
        state = s.get("state", "")
        status = tr(STATES[state]) if state in STATES else state
        if state == "ready":
            status += " · " + tr("инструментов: {count}", count=len(tools))
        rows.append({
            "name": s["name"],
            "target": s.get("target", ""),
            "enabled": bool(s.get("enabled")),
            "state": state,
            "status": status,
            "detail": s.get("detail", ""),
            "env": ", ".join(s.get("env") or []),
            "opened": s["name"] in opened,
            "tools": [{"tool": t["tool"], "description": (t.get("description") or "").split("\n")[0][:160],
                       "cls": t["class"], "clsText": class_text(t["class"]),
                       "changed": t["class"] != t.get("default")}
                      for t in tools],
        })  # fmt: skip
    return rows


class McpView(QObject):
    changed = Signal()
    added = Signal()  # a server is in the hub: the fields of «Добавить сервер» empty now, not at the click (Н34)
    envSaved = Signal(str)  # a server's keys are in the hub: its «Ключи заново» empties

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._data: dict[str, Any] = {}
        self._opened: set[str] = set()
        self._busy = False
        self._error = ""

    @Property(list, notify=changed)
    def servers(self) -> list:
        return server_rows(self._data, self._opened)

    @Property(list, constant=True)
    def classes(self) -> list:
        return [{**c, "name": tr(c["name"]), "note": tr(c["note"])} for c in CLASSES]

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._busy

    @Property(str, notify=changed)
    def error(self) -> str:
        return self._error

    @Slot()
    def load(self) -> None:
        if self.app.client is None:
            return

        def show(data: dict[str, Any]) -> None:
            self._data = data
            self.changed.emit()

        self.app._call(lambda: self.app.client.mcp_servers(), show, lambda _e: None)

    def _run(self, fn, done=None) -> None:
        self._busy, self._error = True, ""
        self.changed.emit()

        def ok(result: Any) -> None:
            self._busy = False
            if done is not None:
                done(result)
            self.load()

        def failed(error: Exception) -> None:
            self._busy = False
            self._error = str(error)
            self.changed.emit()
            if getattr(error, "code", None) == "locked":  # the ticket lapsed: the sheet asks for the password
                self.app.connections.load()

        self.app.call_or_fail(fn, ok, failed)

    @Slot(str)
    def toggle(self, name: str) -> None:
        self._opened ^= {name}
        self.changed.emit()

    @Slot(str, str, str)
    def add(self, name: str, target: str, env: str) -> None:
        name, target, ticket, env = name.strip(), target.strip(), self.app.connections.ticket, env_lines(env)

        def done(server: dict[str, Any]) -> None:
            self._opened.add(server["name"])
            self.added.emit()
            if server.get("state") == "error":
                self.app.flash(tr("Сервер «{name}» добавлен, но не запустился", name=server["name"]), error=True)
            elif server.get("kept") is False and sys.platform == "darwin":  # a Mac's store is the Keychain (M1.6)
                self.app.flash(tr("Сервер «{name}» добавлен, но его ключи работают до перезапуска хаба: Связка ключей "
                                  "недоступна", name=server["name"]), error=True)  # fmt: skip
            elif server.get("kept") is False:  # (ВО115) its keys: in the hub's memory, Windows' store did not open
                self.app.flash(tr("Сервер «{name}» добавлен, но его ключи работают до перезапуска хаба: хранилище "
                                  "паролей Windows недоступно", name=server["name"]), error=True)  # fmt: skip
            else:
                self.app.flash(tr("Сервер «{name}» добавлен: инструментов — {count}", name=server["name"],
                                  count=len(server.get("tools", []))))  # fmt: skip

        if name and target and not self._busy:  # not a second time while the first is on its way (Н42 d)
            self._run(lambda: self.app.client.add_mcp_server(name, target, env, ticket), done)

    @Slot(str, bool)
    def setEnabled(self, name: str, enabled: bool) -> None:
        ticket = self.app.connections.ticket
        self._run(lambda: self.app.client.set_mcp_server(name, ticket, enabled=enabled))

    @Slot(str, str)
    def setEnv(self, name: str, env: str) -> None:
        ticket, env = self.app.connections.ticket, env_lines(env)
        if self._busy:
            return

        def done(server: dict[str, Any]) -> None:
            self.envSaved.emit(name)
            if isinstance(server, dict) and server.get("kept") is False and sys.platform == "darwin":  # the Keychain
                self.app.flash(tr("Ключи сервера «{name}» работают до перезапуска хаба: Связка ключей недоступна; "
                                  "сервер перезапущен", name=name), error=True)  # fmt: skip
            elif isinstance(server, dict) and server.get("kept") is False:  # (ВО115) Windows' store did not open
                self.app.flash(tr("Ключи сервера «{name}» работают до перезапуска хаба: хранилище паролей Windows "
                                  "недоступно; сервер перезапущен", name=name), error=True)  # fmt: skip
            else:
                self.app.flash(tr("Ключи сервера «{name}» сохранены, сервер перезапущен", name=name))

        self._run(lambda: self.app.client.set_mcp_server(name, ticket, env=env), done)

    @Slot(str)
    def restart(self, name: str) -> None:
        self._run(lambda: self.app.client.restart_mcp_server(name))

    @Slot(str, str, str)
    def setClass(self, name: str, tool: str, cls: str) -> None:
        if cls in CLASS_TEXT:
            ticket = self.app.connections.ticket
            self._run(lambda: self.app.client.set_mcp_tool_class(name, tool, cls, ticket))

    @Slot(str)
    def remove(self, name: str) -> None:
        ticket = self.app.connections.ticket

        def decide(yes: bool) -> None:
            if yes:
                self._opened.discard(name)
                self._run(lambda: self.app.client.delete_mcp_server(name, ticket))

        self.app._ask(tr("Удалить сервер MCP «{name}»?", name=name),
                      tr("Его инструменты пропадут из новых чатов и задач агента; его ключи удалятся."), tr("Удалить"),
                      decide)  # fmt: skip

    def on_event(self, _kind: str, _payload: dict[str, Any]) -> None:
        self.load()

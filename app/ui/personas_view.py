"""(90.5) «Персонажи» in the window: the characters - each with its portrait, nature, greeting, voice and «Помнить
наши разговоры»; a card loaded and shown whole before it is kept (90.6); «Поговорить» - a new chat with it, its
greeting the chat's opening; deleting asks about its memory (hub/personas.py)."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from common.i18n import tr

if TYPE_CHECKING:
    from .controller import Controller


class PersonasView(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._items: list[dict[str, Any]] = []
        self._note = ""
        self._card: dict[str, Any] = {}
        self._card_data = ""
        self._card_name = ""

    @Property(list, notify=changed)
    def items(self) -> list:
        root = Path(self.app.paths.root) / "personas"
        return [{**p, "portraitUrl": QUrl.fromLocalFile(str(root / f"{p['id']}.png")).toString()
                 if p.get("portrait") else ""} for p in self._items]  # fmt: skip

    @Property(str, notify=changed)
    def cloudNote(self) -> str:
        return self._note

    @Property("QVariantMap", notify=changed)
    def card(self) -> dict:
        """A card loaded and not kept yet: what it would make, whole, and its warnings."""
        return self._card

    @Slot()
    def load(self) -> None:
        if self.app.client is None or not hasattr(self.app.client, "personas"):
            return

        def show(data: dict[str, Any]) -> None:
            self._items, self._note = data.get("personas", []), data.get("cloud_note", "")
            self.changed.emit()

        self.app._call(lambda: self.app.client.personas(), show, lambda _e: None)

    @Slot(str, str, str, str, bool)
    def save(self, persona_id: str, name: str, nature: str, greeting: str, remember: bool) -> None:
        fields = {"name": name, "nature": nature, "greeting": greeting, "remember": remember}
        self.app.call_or_fail(lambda: self.app.client.save_persona(persona_id, fields), lambda _r: self.load(),
                              lambda e: self.app.show_error(tr("Персонаж не сохранён: {error}", error=e)))  # fmt: skip

    @Slot(str, str)
    def setVoice(self, persona_id: str, voice: str) -> None:
        self.app.call_or_fail(lambda: self.app.client.save_persona(persona_id, {"voice": voice}),
                              lambda _r: self.load(), lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str, str)
    def setPortrait(self, persona_id: str, url: str) -> None:
        path = Path(QUrl(url).toLocalFile() or url)

        def work() -> dict:
            return self.app.client.persona_portrait(persona_id, base64.b64encode(path.read_bytes()).decode())

        self.app.call_or_fail(work, lambda _r: self.load(),
                              lambda e: self.app.show_error(tr("Портрет не сохранён: {error}", error=e)))  # fmt: skip

    @Slot(str)
    def talk(self, persona_id: str) -> None:
        """A new chat with the persona."""

        def opened(found: dict[str, Any]) -> None:
            self.app.setMode("chats")
            self.app.openChat(found["conversation_id"])
            self.app.load_chats() if hasattr(self.app, "load_chats") else None

        self.app.call_or_fail(lambda: self.app.client.persona_chat(persona_id), opened,
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str, bool)
    def remove(self, persona_id: str, memory_too: bool) -> None:
        self.app.call_or_fail(lambda: self.app.client.remove_persona(persona_id, memory_too), lambda _r: self.load(),
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str)
    def loadCard(self, url: str) -> None:
        """(90.6) A card read and shown whole - not kept until «Сохранить персонажа»."""
        path = Path(QUrl(url).toLocalFile() or url)
        try:
            self._card_data, self._card_name = base64.b64encode(path.read_bytes()).decode(), path.name
        except OSError as exc:
            self.app.show_error(str(exc))
            return

        def show(found: dict[str, Any]) -> None:
            self._card = found
            self.changed.emit()

        data, name = self._card_data, self._card_name
        self.app.call_or_fail(lambda: self.app.client.persona_card_preview(name, data), show,
                              lambda e: self.app.show_error(tr("Карточка не прочитана: {error}", error=e)))  # fmt: skip

    @Slot()
    def keepCard(self) -> None:
        if not self._card_data:
            return
        data, name = self._card_data, self._card_name

        def done(_found: dict[str, Any]) -> None:
            self._card, self._card_data = {}, ""
            self.load()

        self.app.call_or_fail(lambda: self.app.client.persona_card_import(name, data), done,
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot()
    def dropCard(self) -> None:
        self._card, self._card_data = {}, ""
        self.changed.emit()

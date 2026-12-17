"""(94.2-94.5) «Запросы» in the window: the hub's saved requests - offered by «/» at the start of a chat's input (or
after a space), in the palette and in the overlay; a request with fields asks them first (PromptFields.qml); «Сохранить
как запрос» keeps a sent message as one (hub/prompts.py)."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from common.i18n import tr

if TYPE_CHECKING:
    from .controller import Controller

FIELD = re.compile(r"\{([^{}\n]{1,40})\}")
GOAL_WORDS = ("цель", "goal")  # i18n: keep - «/цель» stays the goal's word (chat_pane): offered first when typed
GOAL = "/цель "  # i18n: keep


def slash_word(text: str, cursor: int) -> tuple[int, str] | None:
    """(94.2) The «/word» being typed at the cursor (Python's index): (where its «/» is, what follows it) - only at the
    start of the text or after a space; a path («/usr/bin», «a/b») is none (risk 1)."""
    cursor = min(max(cursor, 0), len(text))
    start = cursor
    while start > 0 and not text[start - 1].isspace() and text[start - 1] != "/":
        start -= 1
    if start == 0 or text[start - 1] != "/":
        return None
    at = start - 1
    if at > 0 and not text[at - 1].isspace():
        return None  # a/b - a path's middle
    word = text[start:cursor]
    if any(ch in word for ch in "/\\.:"):
        return None
    return at, word


def filled(text: str, values: dict[str, str]) -> str:
    return FIELD.sub(lambda m: str(values.get(m.group(1).strip(), m.group(0))).strip(), text)


class PromptsView(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._items: list[dict[str, Any]] = []

    @Property(list, notify=changed)
    def items(self) -> list:
        return self._items

    @Slot()
    def load(self) -> None:
        if self.app.client is None or not hasattr(self.app.client, "prompts"):
            return

        def shown(data: dict[str, Any]) -> None:
            self._items = data.get("prompts", [])
            self.changed.emit()

        self.app._call(lambda: self.app.client.prompts(), shown, lambda _e: None)

    def choices(self, query: str) -> list[dict[str, Any]]:
        """The menu's rows for «/query»: names starting with it first, then titles holding it; «/цель» as it was."""
        wanted = query.casefold()
        rows = []
        if any(w.startswith(wanted) for w in GOAL_WORDS):
            rows.append({"kind": "command", "name": GOAL.strip(), "note": tr("цель для агента в этом чате"),
                         "insert": GOAL, "fields": []})  # fmt: skip
        first = [p for p in self._items if p["name"].startswith(wanted)]
        then = [p for p in self._items if p not in first and wanted and wanted in p["title"].casefold()]
        for p in first + then:
            rows.append({"kind": "prompt", "id": p["id"], "name": "/" + p["name"], "note": p["title"],
                         "insert": p["text"], "fields": p.get("fields", [])})  # fmt: skip
        return rows[:12]

    @Slot(str, str, result=str)
    def fillText(self, prompt_id: str, values: str) -> str:
        """The request's text with the fields the person gave (JSON) put in."""
        found = next((p for p in self._items if p["id"] == prompt_id), None)
        if found is None:
            return ""
        try:
            given = json.loads(values or "{}")
        except ValueError:
            given = {}
        return filled(found["text"], given if isinstance(given, dict) else {})

    @Slot(str, str)
    def saveFrom(self, text: str, name: str) -> None:
        """(94.3) «Сохранить как запрос»: a sent message kept under a name to call it by."""
        if not text.strip() or not name.strip():
            return

        def kept(found: dict[str, Any]) -> None:
            self.app.flash(tr("Запрос «/{name}» сохранён", name=found.get("name", name)))
            self.load()

        self.app.call_or_fail(lambda: self.app.client.save_prompt("", name, text), kept,
                              lambda e: self.app.show_error(tr("Запрос не сохранён: {error}", error=e)))  # fmt: skip

    @Slot(str)
    def remove(self, prompt_id: str) -> None:
        self.app.call_or_fail(lambda: self.app.client.remove_prompt(prompt_id), lambda _r: self.load(),
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    def palette(self, query: str) -> list[dict[str, Any]]:
        """(94.4) The requests in the palette: chosen - put into the chat's input."""
        wanted = query.casefold().lstrip("/")
        return [{"id": f"prompt:{p['id']}", "name": p["title"], "note": "/" + p["name"], "icon": "edit"}
                for p in self._items
                if not wanted or wanted in p["name"] or wanted in p["title"].casefold()][:8]  # fmt: skip

    def text_of(self, prompt_id: str) -> str:
        found = next((p for p in self._items if p["id"] == prompt_id), None)
        return found["text"] if found else ""

    def overlay_actions(self) -> list[dict[str, Any]]:
        """(94.5) The requests as the overlay's actions: run at once over the text selected (В2)."""
        return [{"id": f"prompt:{p['id']}", "name": p["title"]} for p in self._items]

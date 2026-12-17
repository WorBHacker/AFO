"""(70.2) The empty chat's cards: what can be done here right now (hub/scenarios.py, GET /v1/scenarios).

A card that is ready prepares its scenario (70.3, advice В1 of stage 70): the field filled - and a file of the
examples attached - and the person sends it; a quick one has «На примере» too, which sends it at once. One that needs a
model leads to the wizard's own install (В4) - the chat model's step of the first-run wizard, the Studio's models -
never to an error. The cards are read again when what they stand on changes: a model installed or removed, a key, the
local-only switch, the sound's parts. «Скрыть» puts them away (app.ini); «Что умеет AFO» in the palette brings them
back (70.5)."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from common.i18n import tr

if TYPE_CHECKING:
    from .controller import Controller

HIDDEN = "scenarios/hidden"
SAMPLES = Path(__file__).with_name("samples")
SAMPLE_FILES = {"pdf": "sample.docx", "image": "sample.png"}  # the «file» card's example is a Word document (70.3)
# what a ready card puts in the field; «На примере» sends it as it is
# the person's own words to a model, edited before they are sent: kept as written (i18n: keep on each)
PROMPTS = {
    "ask": (
        "Напиши короткое вежливое письмо коллеге: встреча переносится с четверга на пятницу, "  # i18n: keep
        "на то же время."
    ),
    "file": "О чём этот документ? Ответь в трёх пунктах и назови, сколько стоят билеты.",  # i18n: keep
    "picture": (
        "Что показывает эта картинка? Назови месяц с наибольшим числом и на сколько он больше "  # i18n: keep
        "соседних."
    ),
    "draw": "Маяк на скале в шторм, акварель, мягкий свет",  # i18n: keep
    "goal": "/цель ",  # i18n: keep
}
QUICK = ("ask", "file", "picture")  # «На примере»: an answer in seconds


class ScenariosView(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._cards: list[dict[str, Any]] = []
        self._asked = 0

    @Property(list, notify=changed)
    def cards(self) -> list:
        return [{**c, "quick": c["id"] in QUICK and c["state"] in ("ready", "cloud")} for c in self._cards]

    @Property(bool, notify=changed)
    def hidden(self) -> bool:
        return bool(self.app.settings.value(HIDDEN, False, bool))

    @Slot()
    def hide(self) -> None:
        self.app.settings.setValue(HIDDEN, True)
        self.changed.emit()
        self.app.flash(tr("Карточки скрыты — «Что умеет AFO» в палитре (Ctrl+K) вернёт их"))

    @Slot()
    def show(self) -> None:
        """«Что умеет AFO»: the cards back, in a new chat."""
        self.app.settings.setValue(HIDDEN, False)
        self.load()
        self.app.newChat()

    def load(self) -> None:
        if self.app.client is None:
            return
        self._asked += 1
        asked = self._asked

        def shown(found: dict[str, Any]) -> None:
            if asked == self._asked:
                self._cards = found.get("scenarios") or []
                self.changed.emit()

        self.app._call(self.app.client.scenarios, shown, lambda _e: None)

    def on_event(self, kind: str, _payload: dict[str, Any]) -> None:
        """What the cards stand on changed: read them again (risk 2 of stage 70)."""
        if kind.startswith(("install.", "models.", "sound.", "connections.", "privacy.", "setup.", "visual.models")):
            self.load()

    # ---------- a card pressed (70.3) ----------

    @Slot(str)
    def run(self, scenario: str) -> None:
        self._open(scenario, send=False)

    @Slot(str)
    def tryExample(self, scenario: str) -> None:
        self._open(scenario, send=True)

    def _open(self, scenario: str, *, send: bool) -> None:
        card = next((c for c in self._cards if c["id"] == scenario), None)
        if card is None or card["state"] == "impossible":
            return
        if card["state"] == "download":
            self._install(card)
            return
        app, pane = self.app, self.app.pane
        if scenario in ("ask", "file", "picture", "goal"):
            sample = SAMPLE_FILES.get(card.get("sample") or "")
            if sample:
                pane.attachFiles([QUrl.fromLocalFile(str(SAMPLES / sample)).toString()])
            text = PROMPTS[scenario]
            if send:
                pane.sendWhenReady(text)
            else:
                pane.draftRestored.emit(text)
        elif scenario == "draw":
            app.setMode("studio")
            app.visual_view.open(PROMPTS["draw"])
        elif scenario == "speak":
            app.setMode("studio")
            app.visual_view.setMode("audio")
        elif scenario == "agent":
            app.setMode("agent")
            app.autonomy_view.applyTemplate("research")
        elif scenario == "film":
            app.setMode("studio")
            app.visual_view.setKind("director")

    def _install(self, card: dict[str, Any]) -> None:
        """No model for it: the install the wizard has (В4), not a second installer."""
        need = card["needs"]
        if need in ("chat", "vision", "tools"):
            self.app.openUi("setup-first-model")
        elif need == "image":
            self.app.install_view.offer("image")
        elif need == "video":
            self.app.install_view.offer("video")
        else:  # the narrator's voice: the Studio's «Аудио», where the sound's parts are fetched
            self.app.setMode("studio")
            self.app.visual_view.setMode("audio")

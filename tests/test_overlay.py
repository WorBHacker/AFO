"""The overlay (stage 67): a small window of AFO over any program - real QML with no screen (the window tests' qapp),
the hub a stand-in client: the text shown, an action sent, the answer growing by its pieces, Esc hiding it."""

import threading

import pytest
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent

from common.paths import data_paths
from tests.test_ui import FakeClient, click, item_named, qapp, wait_until  # noqa: F401 - offscreen, as every window test


class Hub(FakeClient):
    """The hub's question asked once, as the overlay sends it."""

    def __init__(self):
        super().__init__()
        self.asked, self.stopped = [], []
        self.gate = threading.Event()  # cleared: the hub's answer naming the question waits
        self.gate.set()

    def quick(self, text, action="", words="", model=""):
        assert self.gate.wait(10)
        self.asked.append((text, action, words, model))
        return {"id": f"q{len(self.asked)}", "model_id": "llama-swap/coder", "name": "Coder"}

    def cancel_quick(self, quick_id):
        self.stopped.append(quick_id)
        return {"cancelled": True}


def press(window, key):
    """A key pressed in AFO's own window (none on the person's desktop)."""
    QGuiApplication.sendEvent(window, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))


@pytest.fixture
def overlay(qapp):  # noqa: F811
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        client = Hub()
        quick.controller.attach(client, start_events=False)
        wait_until(lambda: not quick.controller.bg.busy)
        window = quick.window.findChild(QObject, "askOverlay")
        yield quick, client, window
    finally:
        quick.close()


def test_the_overlay_shows_the_text_asks_and_grows_the_answer_by_its_pieces(overlay):
    """67.4: opened with a text - shown over the rest, the text in it; «Перевести» sends the text and the action (the
    hub picks the model); the pieces grow the answer, its end names the model; pieces that come before the hub's answer
    naming the question are not lost; Esc hides it and stops a question going on. Before 67.4 AFO had no such
    window."""
    quick, client, window = overlay
    app, ask = quick.controller, quick.controller.overlay
    assert window is not None and not window.isVisible()
    ask.open("Hello world")
    wait_until(lambda: window.isVisible())
    assert window.flags() & Qt.WindowType.WindowStaysOnTopHint
    assert item_named(window.contentItem(), "askText").property("text") == "Hello world"
    client.gate.clear()  # the hub slow to name the question
    click(window, item_named(window.contentItem(), "askAction_translate"))
    assert ask.phase == "asking"
    app.on_event({"type": "quick.delta", "payload": {"id": "q1", "text": "Привет"}})  # before the id is known
    client.gate.set()
    wait_until(lambda: not app.bg.busy and ask.answer == "Привет")
    assert client.asked == [("Hello world", "translate", "", "")]
    app.on_event({"type": "quick.delta", "payload": {"id": "q1", "text": ", мир"}})
    app.on_event({"type": "quick.delta", "payload": {"id": "other", "text": "чужое"}})  # another question's: not here
    assert ask.answer == "Привет, мир" and ask.phase == "answering" and ask.busy
    answer = item_named(window.contentItem(), "askAnswer")
    assert answer.property("text") == "Привет, мир"
    app.on_event({"type": "quick.done", "payload": {"id": "q1", "text": "Привет, мир", "name": "Coder",
                                                    "cancelled": False}})  # fmt: skip
    assert ask.phase == "done" and not ask.busy
    assert item_named(window.contentItem(), "askNote").property("text") == "Coder"
    assert item_named(window.contentItem(), "askCopy").property("visible")

    words = item_named(window.contentItem(), "askWords")
    words.setProperty("text", "Это вежливо?")
    words.forceActiveFocus()
    press(window, Qt.Key.Key_Return)
    wait_until(lambda: not app.bg.busy and len(client.asked) == 2)
    assert client.asked[1] == ("Hello world", "", "Это вежливо?", "")  # the person's own words about the text
    app.on_event({"type": "quick.loading", "payload": {"id": "q2", "words": "видеокарта снимает видео — ответ "
                                                                            "начнётся после него"}})  # fmt: skip
    assert item_named(window.contentItem(), "askNote").property("text").startswith("видеокарта снимает видео")
    press(window, Qt.Key.Key_Escape)
    wait_until(lambda: not window.isVisible() and not app.bg.busy)
    assert client.stopped == ["q2"]  # hidden while it went on: stopped
    assert quick.warnings == []

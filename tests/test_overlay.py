"""The overlay (stage 67): a small window of AFO over any program - real QML with no screen (the window tests' qapp),
the hub a stand-in client: the text shown, an action sent, the answer growing by its pieces, Esc hiding it; (67.5) the
text selected in another program's real window taken - no key ever pressed on the person's desktop, no window of theirs
brought to the front, their clipboard never used: the keystrokes into a real program are checked live (67.10)."""

import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent

from common.paths import data_paths
from tests.test_ui import FakeClient, click, item_named, qapp, wait_until  # noqa: F401 - offscreen, as every window test

CHILD = Path(__file__).with_name("fake_text_window.py")
KEY = "Ctrl+Alt+Shift+F23"  # nobody's: the test holds it for a moment (the dictation's tests hold F24)


class Hub(FakeClient):
    """The hub's question asked once, as the overlay sends it."""

    def __init__(self):
        super().__init__()
        self.asked, self.stopped, self.chatted = [], [], []
        self.gate = threading.Event()  # cleared: the hub's answer naming the question waits
        self.gate.set()

    def quick(self, text, action="", words="", model=""):
        assert self.gate.wait(10)
        self.asked.append((text, action, words, model))
        return {"id": f"q{len(self.asked)}", "model_id": "llama-swap/coder", "name": "Coder"}

    def cancel_quick(self, quick_id):
        self.stopped.append(quick_id)
        return {"cancelled": True}

    def quick_chat(self, quick_id):  # (67.6) the hub makes the chat once
        self.chatted.append(quick_id)
        return {"conversation_id": "cq", "created": len(self.chatted) == 1}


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


@contextmanager
def other_program(*args):
    """Another program's real window with a text field (tests/fake_text_window.py) - never shown, never in front."""
    process = subprocess.Popen([sys.executable, str(CHILD), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               text=True)  # fmt: skip
    try:
        pid, window, field = (int(n) for n in process.stdout.readline().split())
        yield pid, window, field
    finally:
        process.stdin.close()
        process.wait(timeout=10)


class Board:
    """A clipboard as the window holds it - its every format, and Windows' count of its changes; the person's own is
    never used."""

    def __init__(self, text):
        from PySide6.QtCore import QMimeData

        self.data, self.changes = QMimeData(), 0
        self.data.setText(text)
        self.data.setData("text/html", b"<b>theirs</b>")

    def mimeData(self):
        return self.data

    def setMimeData(self, data):
        self.data, self.changes = data, self.changes + 1

    def setText(self, text):
        from PySide6.QtCore import QMimeData

        data = QMimeData()
        data.setText(text)
        self.setMimeData(data)

    def text(self):
        return self.data.text()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' accessibility and windows (a Mac's - 67.8)")
def test_the_key_takes_the_text_selected_in_another_program_and_the_answer_goes_back(overlay):
    """67.5: the text selected in another program's field read through accessibility (a RichEdit, as WordPad's) and by
    a plain field's own messages (EDIT: its accessibility gives no selection) - from real windows of another process,
    never in front, with no key pressed; the overlay opened over such a window with it; its key heard; Ctrl+C only
    once the keys are let go and never into a terminal, the clipboard's own content back after it; «Вставить обратно»
    with that window closed - the answer in the clipboard, and why. Before 67.5 the overlay opened from code alone,
    with no text, and nothing could be put back."""
    from app.ui import grab

    quick, client, window = overlay
    app, ask = quick.controller, quick.controller.overlay
    assert ask.setKey(KEY) == "" and ask.listen() == ""  # heard from any program; not pressed here - it would read
    # the person's window
    with (other_program("Привет, мир и всё остальное", "8:11", "rich") as (_pid, rich_window, rich),
          other_program("Привет, мир 😀 и всё", "8:15") as (_pid2, edit_window, edit),
          other_program("Ничего не выделено", "", "rich") as (_pid3, empty_window, _field)):  # fmt: skip
        assert grab.foreground() not in (rich_window, edit_window, empty_window)  # none in front: the test brings none
        assert grab.focus_of(rich_window) == rich and grab.focus_of(edit_window) == edit  # their programs' own focus
        reader = ask.reader()
        assert reader.selected(rich_window, front=False).result(10) == "мир"  # accessibility
        assert reader.selected(edit_window, front=False).result(10) == "мир 😀 "  # a plain field's messages, whole
        assert reader.selected(empty_window, front=False).result(10) == ""  # nothing selected
        ask.summon(rich_window)  # the key's work, over that window
        wait_until(lambda: window.isVisible() and ask.text == "мир")
        assert ask.canPutBack and item_named(window.contentItem(), "askText").property("text") == "мир"
    wait_until(lambda: not grab.alive(rich_window))  # the window asked from is closed meanwhile

    click(window, item_named(window.contentItem(), "askAction_explain"))
    wait_until(lambda: not app.bg.busy and client.asked == [("мир", "explain", "", "")])
    app.on_event({"type": "quick.done", "payload": {"id": "q1", "text": "Это слово «мир»", "name": "Coder",
                                                    "cancelled": False}})  # fmt: skip
    put = item_named(window.contentItem(), "askPutBack")
    assert put.property("visible")
    click(window, put)
    assert app._clipboard().text() == "Это слово «мир»"  # the window is gone: the answer waits in the clipboard
    assert app.flashText == "Окна, из которого спросили, уже нет — ответ в буфере обмена, вставьте его Ctrl+V"

    with (other_program("Привет", "0:6") as (_pid, plain_window, _field),
          other_program("", "", "edit", "ConsoleWindowClass") as (_pid2, terminal, _field2)):  # fmt: skip
        board, sent, results = Board("их текст"), [], []

        def program(strokes):  # the program in front answers Ctrl+C: its selection into the clipboard
            sent.append([vk for vk, _scan, _flags in strokes])
            board.setText("Привет")
            return len(strokes)

        looks = iter([True, True])  # Ctrl and Alt still held for two looks, then let go
        grab.take(plain_window, board, lambda text, how: results.append((text, how)), front=lambda: plain_window,
                  send=program, watch=lambda vk: next(looks, False), changes=lambda: board.changes)  # fmt: skip
        assert sent == []  # not while the keys are held: Ctrl+C with Alt would be another shortcut
        wait_until(lambda: results)
        assert results == [("Привет", "copied")] and sent == [[0x11, 0x43, 0x43, 0x11]]
        assert board.text() == "их текст" and board.data.data("text/html") == b"<b>theirs</b>"  # theirs back, whole
        assert all(bytes(board.data.data(kind)) == b"\0\0\0\0" for kind in grab.UNREMEMBERED)  # not in Win+V's history

        results.clear()
        grab.take(plain_window, board, lambda text, how: results.append((text, how)), front=lambda: plain_window,
                  send=lambda strokes: len(strokes), watch=lambda vk: False, changes=lambda: board.changes)  # fmt: skip
        wait_until(lambda: results)
        assert results == [("", "none")] and board.text() == "их текст"  # nothing selected: the clipboard as it was

        results.clear()
        for target, front in ((plain_window, lambda: 0), (terminal, lambda: terminal)):
            grab.take(target, board, lambda text, how: results.append((text, how)), front=front, send=program,
                      watch=lambda vk: False, changes=lambda: board.changes)  # fmt: skip
        wait_until(lambda: len(results) == 2)
        assert results == [("", "changed"), ("", "terminal")]  # another window in front; a terminal: Ctrl+C would
        assert len(sent) == 1  # stop its program - no key sent either time
    assert quick.warnings == []


def test_open_in_chat_brings_the_main_window_forward_with_the_answer_as_a_chat(overlay):
    """67.6: «Открыть в чате» once the answer is there - the hub makes the chat (the model not asked again), the overlay
    hides, the main window comes forward with that chat open. Before 67.6 an answer went with the overlay."""
    quick, client, window = overlay
    app, ask = quick.controller, quick.controller.overlay
    said = {"id": 1, "role": "user", "model_id": None, "content": [{"type": "text", "text": "Перевести"}],
            "usage": None}  # fmt: skip
    answer = {"id": 2, "role": "assistant", "model_id": "llama-swap/coder",
              "content": [{"type": "text", "text": "Привет, мир"}], "usage": None}  # fmt: skip
    client.histories["cq"] = {"id": "cq", "title": "Перевести: Hello world", "busy": False, "messages": [said, answer]}
    ask.open("Hello world")
    wait_until(lambda: window.isVisible())
    assert not item_named(window.contentItem(), "askOpenChat").property("visible")  # no answer yet
    click(window, item_named(window.contentItem(), "askAction_translate"))
    wait_until(lambda: not app.bg.busy and len(client.asked) == 1)
    app.on_event({"type": "quick.done", "payload": {"id": "q1", "text": "Привет, мир", "name": "Coder",
                                                    "cancelled": False}})  # fmt: skip
    click(window, item_named(window.contentItem(), "askOpenChat"))
    wait_until(lambda: not window.isVisible() and app.pane.current == "cq" and not app.bg.busy)
    assert client.chatted == ["q1"] and "cq" in client.read  # made by the hub, read into the main window
    assert quick.window.isVisible()
    assert quick.warnings == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' keys (a Mac's - 67.8)")
def test_ask_afo_in_settings_and_the_tray_its_key_chosen_by_pressing_it(overlay, qapp):  # noqa: F811
    """67.7: Settings → «Запуск и трей» → «Спросить AFO»: the key chosen by pressing it - heard at once; one another
    program holds - refused in words by the field, the one before still heard; the dictation's - said so; off - its key
    given back and its tray item gone, on - both back; who answers, as the roles say. The tray's «Спросить AFO» opens
    the overlay with no text. Before 67.7 the key could not be changed or turned off, and the tray had no such item."""
    from PySide6.QtCore import QMetaObject

    from app.ui import hotkeys

    quick, _client, window = overlay
    app, ask = quick.controller, quick.controller.overlay
    other = hotkeys.Hotkeys()  # another program's keys
    try:
        assert ask.setKey(KEY) == "" and ask.listen() == ""  # heard, as `python -m app` does
        quick.window.show()
        page = quick.window.findChild(QObject, "settingsStartup")
        QMetaObject.invokeMethod(page, "open")
        wait_until(lambda: page.property("opened") and not app.bg.busy)

        def named(name):
            return item_named(page, name)

        def press(vk, mods=Qt.KeyboardModifier.NoModifier, key=Qt.Key.Key_unknown):
            """A key pressed in AFO's window, as Windows hands it to Qt: its virtual key and modifiers."""
            QGuiApplication.sendEvent(quick.window, QKeyEvent(QEvent.Type.KeyPress, key, mods, 0, vk, 0, ""))
            qapp.processEvents()

        def heard(combo):  # whether AFO holds a key: another program cannot take it then
            if other.register("probe", combo) == "taken":
                return True
            other.unregister("probe")
            return False

        held = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier
        assert named("askKeyName").property("text") == KEY and heard(KEY)
        click(quick.window, named("askKey"))  # «Изменить…»
        assert ask.catching and not heard(KEY)  # its own key let go meanwhile
        assert named("askKeyHint").property("text") == "Нажмите новое сочетание клавиш — Esc оставит прежнее"
        press(0x85, held, Qt.Key.Key_F22)
        new = "Ctrl+Alt+Shift+F22"
        assert not ask.catching and ask.key == new == quick.settings.value("ask/key") and ask.keyNote == ""
        assert named("askKeyName").property("text") == new and heard(new) and not heard(KEY)

        assert other.register("theirs", "Ctrl+Alt+Shift+F21") == ""
        click(quick.window, named("askKey"))
        press(0x84, held, Qt.Key.Key_F21)  # another program's: refused in words, the one before heard again
        said = f"Ctrl+Alt+Shift+F21 занята другой программой — осталась {new}"
        assert ask.keyNote == said == named("askKeyHint").property("text") and heard(new)
        assert quick.settings.value("ask/key") == new and not page.property("warn")  # the old one works: no dot
        other.unregister("theirs")
        assert ask.setKey("Ctrl+Alt+D") == "Ctrl+Alt+D — клавиша диктовки, выберите другую" and heard(new)

        menu = quick.tray_menu
        menu.refresh()
        assert menu.ask.isVisible()
        click(quick.window, named("askOn"))  # off: no key, no tray item
        assert not ask.on and not heard(new) and not named("askKey").isVisible()
        menu.refresh()
        assert not menu.ask.isVisible()
        click(quick.window, named("askOn"))  # on again
        assert ask.on and heard(new)
        menu.refresh()
        assert menu.ask.isVisible()
        menu.ask.trigger()  # nothing is selected in the tray: the overlay with no text, for the person's own words
        wait_until(lambda: window.isVisible())
        assert ask.text == "" and not ask.canPutBack

        hint = named("askModelHint")
        none = "Загруженная локальная модель — без ожидания; модель роли «Быстрый ответ» не выбрана"
        assert hint.property("text") == none
        app.roles = {**app.roles, "quick": "llama-swap/coder"}  # the role chosen in «Модели»
        app.modelChanged.emit()
        assert hint.property("text") == "Загруженная локальная модель — без ожидания, иначе Coder"
        assert quick.warnings == []
    finally:
        other.close()

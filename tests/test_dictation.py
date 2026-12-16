"""Dictation into any program's field (stage 68.5): a key heard from any program - held and let go -, the text put
where the cursor stands or, where that is not safe, left in the clipboard, and the dictation between them. Real
Windows: RegisterHotKey on a window of its own (a key no one uses, Ctrl+Alt+Shift+F24), a press posted to it as
Windows posts one, another process's real window. No key is ever pressed on the person's desktop and no window of
theirs is brought to the front: the keystrokes into a real field are checked live (68.9) - GitHub's machines run no
test of real input either (tests/test_computer.py is left out there, M5.4)."""

import contextlib
import math
import os
import struct
import subprocess
import sys
import time
import wave
from pathlib import Path

import pytest

from tests.test_ui import qapp  # noqa: F401 - offscreen, as every window test: no window on the person's screen

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows' keys and windows (a Mac's - 68.8)")

KEY = "Ctrl+Alt+Shift+F24"  # nobody's: the test holds it for a moment
CHILD = Path(__file__).with_name("fake_text_window.py")


def pump(seconds: float) -> None:
    from PySide6.QtWidgets import QApplication

    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)


def wav(path: Path, *, pitch: float = 220.0, seconds: float = 1.0, rate: int = 16000) -> Path:
    with contextlib.closing(wave.open(str(path), "wb")) as sound:
        sound.setparams((1, 2, rate, 0, "NONE", ""))
        sound.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * pitch * n / rate)) if pitch
                                               else 0) for n in range(int(seconds * rate))))  # fmt: skip
    return path


def test_a_key_is_heard_from_any_program_held_and_let_go(qapp):  # noqa: F811
    """Before 68.5 AFO had one key of its own («Стоп», while the agent acts) and no way to hear a key let go."""
    from app.ui import hotkeys

    held = {"down": True}
    keys = hotkeys.Hotkeys(watch=lambda vk: held["down"])
    other = hotkeys.Hotkeys()
    said = []
    keys.pressed.connect(lambda name: said.append(("pressed", name)))
    keys.released.connect(lambda name: said.append(("released", name)))
    try:
        assert hotkeys.parse("ctrl + ALT + d") == (0x0002 | 0x0001, ord("D"))
        assert hotkeys.parse("Shift+F24") == (0x0004, 0x87) and hotkeys.parse("Win+Space") == (0x0008, 0x20)
        assert hotkeys.parse("D") is None and hotkeys.parse("Ctrl+D+E") is None and hotkeys.parse("Ctrl+Ё") is None
        assert keys.register("dictation", KEY) == ""
        assert other.register("theirs", KEY.lower()) == "taken"  # another program (or AFO) holds it: said
        assert keys.register("bare", "D") == "unknown"  # a key alone would be taken from every program
        keys.press("dictation")  # as Windows tells it: a message to the window of the keys
        pump(0.2)
        assert said == [("pressed", "dictation")]  # held: no release yet
        held["down"] = False
        pump(0.2)
        assert said == [("pressed", "dictation"), ("released", "dictation")]
    finally:
        keys.close()
    assert other.register("theirs", KEY) == ""  # given back once closed
    other.close()


@pytest.fixture
def child():
    """Another program's real window with a text field - never shown, never in front."""
    process = subprocess.Popen([sys.executable, str(CHILD)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        pid, window, field = (int(n) for n in process.stdout.readline().split())
        yield pid, window, field
    finally:
        process.stdin.close()
        process.wait(timeout=10)


class Board:
    """A clipboard as the window holds it: what is put in, and its every format (the person's own is never used)."""

    def __init__(self, text=""):
        from PySide6.QtCore import QMimeData

        self.data = QMimeData()
        if text:
            self.data.setText(text)
            self.data.setData("text/html", b"<b>theirs</b>")

    def mimeData(self):
        return self.data

    def setText(self, text):
        from PySide6.QtCore import QMimeData

        self.data = QMimeData()
        self.data.setText(text)

    def setMimeData(self, data):
        self.data = data

    def text(self):
        return self.data.text()


def test_text_goes_where_the_cursor_stands_or_waits_in_the_clipboard(qapp, child):  # noqa: F811
    from app.ui import grab

    pid, window, _field = child
    assert grab.process_of(window) == pid and not grab.elevated(window)
    assert grab.foreground() != window  # it is not in front, and the test does not bring it there

    board = Board("их текст")
    assert grab.deliver("Привет", window, board, watch=lambda vk: False) == "changed"  # not the window in front:
    assert board.text() == "Привет"  # nothing typed into a window the person did not mean - the clipboard has it

    board = Board()
    assert grab.deliver("Привет", window, board, watch=lambda vk: vk == 0x11) == "held"  # Ctrl still held
    assert board.text() == "Привет"

    strokes = grab.keystrokes("Да 😀\nok")
    assert strokes[:2] == [(0, ord("Д"), 0x0004), (0, ord("Д"), 0x0006)]  # a letter of any language: Unicode
    assert len(strokes) == 2 * (len("Да ") + 2) + 2 + 2 * 2  # the emoji's two halves, Enter for the line's end
    assert (0x0D, 0, 0) in strokes

    sent = []
    board = Board("их текст")
    grab.paste("длинный текст " * 30, board, send=sent.append)  # a long text: through the clipboard and Ctrl+V
    assert board.text().startswith("длинный текст")
    assert all(bytes(board.data.data(kind)) == b"\0\0\0\0" for kind in grab.UNREMEMBERED)  # not in Win+V's history
    assert [vk for vk, _scan, _flags in sent[0]] == [0x11, 0x56, 0x56, 0x11]
    pump(grab.RESTORE_MS / 1000 + 0.3)
    assert board.text() == "их текст" and board.data.data("text/html") == b"<b>theirs</b>"  # theirs back, whole

    grab.paste("ещё один длинный текст " * 20, board, send=sent.append)
    board.setText("скопировано человеком")  # the person copied something meanwhile: theirs stays
    pump(grab.RESTORE_MS / 1000 + 0.3)
    assert board.text() == "скопировано человеком"


def test_dictation_from_a_key_to_the_field(qapp, tmp_path):  # noqa: F811
    """The key held - «Говорите…» with the voice's level -, let go - «Распознаю…» -, the words to the window that was
    in front; the «press» mode; silence; a microphone busy with the chat's dictation; no hub."""
    from PySide6.QtCore import QObject, QSettings

    from app.ui import grab, hotkeys
    from app.ui.dictation import LEFT, Dictation
    from app.ui.main import QuickApp
    from common.paths import data_paths
    from tests.test_ui import FakeClient, wait_until

    class Hearing(FakeClient):
        answer = "это сказано голосом"

        def transcribe(self, path, language=""):
            assert Path(path).is_file()
            return {"text": self.answer, "language": "ru", "model": "gigaam-v3"}

    window = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        control = window.controller
        client = Hearing()
        control.attach(client, start_events=False)
        wait_until(lambda: not control.bg.busy)
        settings = QSettings(str(tmp_path / "app.ini"), QSettings.Format.IniFormat)
        settings.setValue("dictation/key", KEY)
        held = {"down": True, "ctrl": False}  # the dictation's key; Ctrl, apart from it

        def watch(vk):
            return held["down"] if vk == 0x87 else held["ctrl"] and vk == 0x11  # F24; Ctrl

        keys = hotkeys.Hotkeys(watch=watch)
        delivered = []
        how = {"now": "typed"}
        dictation = Dictation(control, settings, keys=keys, watch=watch,
                              deliver=lambda text, target: delivered.append((text, target)) or how["now"])  # fmt: skip
        assert dictation.listen() == ""
        control.mic.feed = wav(tmp_path / "said.wav")  # in place of the device: a build machine has none
        in_front = grab.foreground()

        def press():
            keys.press("dictation")
            pump(0.1)

        press()
        assert dictation.phase == "recording" and dictation.level > 0.2
        assert dictation.words == f"Говорите… Отпустите {KEY}, когда закончите"
        held["ctrl"] = True  # F24 let go, Ctrl still held: heard, but not typed while Ctrl would make a shortcut
        held["down"] = False
        wait_until(lambda: dictation.phase == "hearing" and not control.bg.busy, timeout=10)
        pump(0.3)
        assert delivered == [] and dictation.phase == "hearing"
        held["ctrl"] = False  # let go: put where the cursor stood
        wait_until(lambda: delivered and dictation.phase == "", timeout=10)
        assert delivered == [("это сказано голосом", in_front)]
        assert dictation.place[2] > 0  # the mark on the screen under the cursor

        settings.setValue("dictation/mode", "press")  # a press begins, another ends it: letting go means nothing
        held["down"] = True
        press()
        held["down"] = False
        pump(0.2)
        assert dictation.phase == "recording" and dictation.words.endswith("ещё раз, когда закончите")
        how["now"] = "changed"  # the person chose another window meanwhile
        press()
        wait_until(lambda: len(delivered) == 2 and dictation.phase == "said", timeout=10)
        assert dictation.words == "Окно сменилось — текст в буфере обмена, вставьте его Ctrl+V" == LEFT["changed"]

        control.mic.feed = wav(tmp_path / "quiet.wav", pitch=0)
        press()
        press()
        wait_until(lambda: dictation.phase == "said" and "Ничего" in dictation.words, timeout=10)
        assert len(delivered) == 2

        control.mic.feed = wav(tmp_path / "said.wav")
        assert control.mic.start("chat-0") == ""  # the chat's button records
        press()
        assert dictation.phase == "said" and dictation.words == "Микрофон занят: идёт диктовка в другом месте"
        control.mic.cancel("chat-0")

        control.client = None
        press()
        assert dictation.words == "AFO не связана с хабом — диктовка недоступна"
        control.client = client

        window.listen_keys()  # a test's AFO takes no key of the person's (tests/conftest.py `isolation`)
        assert os.environ[hotkeys.KEYS_ENV] == "off" and window.dictation._keys is None

        quick = window.dictation  # the window's own mark at the bottom of the screen
        badge = window.engine.rootObjects()[0].findChild(QObject, "dictationBadge")
        assert badge is not None and not badge.property("visible")
        quick._set("recording", "Говорите…")
        pump(0.05)
        assert badge.property("visible")
        words = badge.findChild(QObject, "dictationWords")
        assert words.property("text") == "Говорите…"
        quick._set("", "")
        pump(0.05)
        assert not badge.property("visible")
        dictation.close()
        for _ in range(10):
            qapp.processEvents()
        assert window.warnings == []
    finally:
        window.close()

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


def test_the_agents_stop_key_is_one_of_the_shared_keys(qapp):  # noqa: F811
    """67.1: «Стоп» (Ctrl+Alt+End while the agent controls the computer, D41) is a shared key now - a window of keys of
    its own, so it is heard with AFO's window hidden in the tray too; on only while the agent acts; taken by another
    program - not on, «Стоп» stays on the frame and in the tray; its press stops the agent. Before 67.1 it was
    RegisterHotKey on the main window's own handle."""
    from PySide6.QtCore import QObject, Signal

    from app.ui import hotkeys
    from app.ui.computer_view import StopKey

    class View(QObject):
        changed = Signal()

        def __init__(self):
            super().__init__()
            self.active, self.stopped = False, 0

        def stop(self):
            self.stopped += 1

    def acts(on):
        view.active = on
        view.changed.emit()

    view = View()
    key = StopKey(view, keys=KEY)  # a key nobody uses stands in for Ctrl+Alt+End
    other = hotkeys.Hotkeys()  # another program's
    try:
        assert not key.on and other.register("theirs", KEY) == ""  # free while the agent does not act
        other.unregister("theirs")
        acts(True)
        assert key.on and other.register("theirs", KEY) == "taken"
        key.press()  # as Windows tells it
        pump(0.2)
        assert view.stopped == 1
        acts(False)
        assert not key.on and other.register("theirs", KEY) == ""  # given back
        acts(True)  # another program holds it now: not on, said in the log
        assert not key.on
        other.unregister("theirs")
    finally:
        key.close()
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


def test_the_voice_page_chooses_the_key_the_language_and_own_words(qapp):  # noqa: F811
    """68.6, Settings → «Голос»: the key chosen by pressing it - heard at once; one another program holds is refused in
    words and the one before stays heard, as with Esc and a key without Ctrl, Alt, Shift or Win; how the key is held;
    the dictation's language with the recogniser that hears it and «Скачать»; the person's own words added, refused in
    words, taken away - each change sent to the hub after the one before, the latest last. Before 68.6 the key and the
    mode were app.ini's alone, and a dictation was always in the window's language. Keys are pressed in AFO's own
    window only, as Windows hands them to Qt - none on the person's desktop."""
    import copy
    import threading

    from PySide6.QtCore import QEvent, QMetaObject, QObject, Qt
    from PySide6.QtGui import QGuiApplication, QKeyEvent

    from app.ui import hotkeys
    from app.ui.main import QuickApp
    from common import tongues
    from common.paths import data_paths
    from hub import audio_cpp, dictation
    from tests.test_ui import FakeClient, click, item_named, item_saying, wait_until

    class Hub(FakeClient):
        def __init__(self):
            super().__init__()
            self.kept = {"language": "", "words": []}
            self.puts = []
            self.gate = threading.Event()  # cleared: the hub answers a change only when the test lets it
            self.gate.set()

        def dictation(self):
            told = [{"id": c, "name": tongues.name(c), "part": audio_cpp.hears(c)} for c in dictation.languages()]
            return {**copy.deepcopy(self.kept), "languages": told}

        def set_dictation(self, language=None, words=None):
            assert self.gate.wait(10)
            body = {k: v for k, v in (("language", language), ("words", words)) if v is not None}
            self.puts.append(copy.deepcopy(body))
            self.kept.update(body)
            return self.dictation()

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    other = hotkeys.Hotkeys()  # another program's keys
    try:
        app, client = quick.controller, Hub()
        next(p for p in client.sound_state["parts"] if p["id"] == "words")["state"] = "ready"  # Russian's is here
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        keys = quick.dictation
        assert keys.setKey(KEY) == ""  # a key nobody uses: no key is heard yet in a test's AFO - only kept
        assert keys.listen() == ""  # heard, as `python -m app` does
        quick.window.show()
        page = quick.window.findChild(QObject, "settingsVoice")
        QMetaObject.invokeMethod(page, "open")
        wait_until(lambda: page.property("opened") and app.voice_view.loaded and not app.bg.busy)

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
        hint = named("dictationKeyHint")
        assert named("dictationKeyName").property("text") == KEY and heard(KEY)
        click(quick.window, named("dictationKey"))  # «Изменить…»
        assert keys.catching and not heard(KEY)  # its own key let go meanwhile: pressed, it would begin a dictation
        assert hint.property("text") == "Нажмите новое сочетание клавиш — Esc оставит прежнее"
        press(0x10, held, Qt.Key.Key_Shift)  # a modifier alone: the next key is waited for
        assert keys.catching
        press(0x86, held, Qt.Key.Key_F23)
        new = "Ctrl+Alt+Shift+F23"
        assert not keys.catching and keys.key == new == quick.settings.value("dictation/key") and keys.keyNote == ""
        assert named("dictationKeyName").property("text") == new and heard(new) and not heard(KEY)

        assert hint.property("text").startswith("Держите её в любой программе")
        click(quick.window, item_saying(named("dictationMode"), "Нажать, сказать, нажать"))
        assert quick.settings.value("dictation/mode") == "press" and keys.mode == "press"
        assert hint.property("text").startswith("Нажмите её в любой программе, скажите и нажмите ещё раз")

        assert other.register("theirs", "Ctrl+Alt+Shift+F22") == ""
        click(quick.window, named("dictationKey"))
        press(0x85, held, Qt.Key.Key_F22)  # another program's: refused in words, the one before heard again
        said = f"Ctrl+Alt+Shift+F22 занята другой программой — осталась {new}"
        assert keys.keyNote == said == hint.property("text") and heard(new)
        assert quick.settings.value("dictation/key") == new and not page.property("warn")  # the old one works: no dot
        other.unregister("theirs")
        click(quick.window, named("dictationKey"))
        press(0x1B, key=Qt.Key.Key_Escape)  # Esc: as it was
        assert not keys.catching and keys.key == new and heard(new) and keys.keyNote == ""
        click(quick.window, named("dictationKey"))
        press(0x84, key=Qt.Key.Key_F21)  # no modifier: a bare key would be taken from every program
        assert keys.keyNote == "Нужна хотя бы одна из клавиш Ctrl, Alt, Shift, Win и ещё одна" and heard(new)

        keys._keys.unregister("dictation")  # AFO started again while another program holds its key: not heard
        assert other.register("theirs", new) == ""
        assert keys.listen() == "taken" and keys.keyLost and page.property("warn")  # the section's dot
        assert hint.property("text") == f"{new} занята другой программой — выберите другую"
        other.unregister("theirs")
        click(quick.window, named("dictationKey"))
        press(0x83, held, Qt.Key.Key_F20)  # another one: heard, the dot gone
        assert keys.key == "Ctrl+Alt+Shift+F20" and heard(keys.key) and not keys.keyLost and not page.property("warn")

        voice = app.voice_view
        chip, language = named("dictationLanguage"), named("dictationLanguageHint")
        get = named("dictationModelGet")
        assert chip.property("text") == "Как язык окна — Русский" and not get.property("visible")
        assert language.property("text") == "Распознаёт GigaAM v3"
        menu = quick.window.findChild(QObject, "dictationLanguageMenu")
        click(quick.window, chip)
        wait_until(lambda: menu.property("opened"))
        assert voice.languageChoices[0]["note"] == "GigaAM v3 · установлена"
        quick.window.grabWindow()
        click(quick.window, item_saying(menu.property("contentItem"), "Английский"))
        wait_until(lambda: client.puts == [{"language": "en"}] and not app.bg.busy and not menu.property("visible"))
        assert chip.property("text") == "Английский" and get.property("visible") and get.property("text") == "Скачать"
        assert language.property("text") == "Нужна модель Qwen3-ASR 0.6B (1,1 ГБ): она распознаёт этот язык"
        click(quick.window, get)  # as «Звук фильма…» fetches a part
        wait_until(lambda: client.part_calls[-1:] == [("sound", "qwen3-asr-0.6b", False)] and not app.bg.busy)
        app.on_event({"type": "sound.changed", "payload": client.sound()})  # the hub says how it goes
        assert language.property("text") == "Qwen3-ASR 0.6B скачивается: 0 %" and get.property("text") == "Стоп"

        heard_field, written_field, add = named("ownHeard"), named("ownWritten"), named("ownAdd")
        assert named("ownNone").property("visible") and not add.property("enabled")
        afo, name = {"heard": "эй эф о", "written": "AFO"}, {"heard": "шодмонов", "written": "Шодмонов"}
        client.gate.clear()  # the hub slow: the next change waits for this one's answer
        for word in (afo, name):
            heard_field.setProperty("text", word["heard"])
            written_field.setProperty("text", word["written"])
            click(quick.window, add)
            assert heard_field.property("text") == "" == written_field.property("text")
        assert voice.words == [afo, name] and not named("ownNone").property("visible")
        assert item_saying(page, "эй эф о  →  AFO") is not None
        client.gate.set()
        wait_until(lambda: len(client.puts) == 3 and not app.bg.busy)
        assert client.puts[1:] == [{"words": [afo]}, {"words": [afo, name]}]  # one after another, the latest last
        assert client.kept["words"] == [afo, name]

        heard_field.setProperty("text", "--")
        written_field.setProperty("text", "x")
        click(quick.window, add)  # no letter in it: said, the fields keep what was typed
        assert named("ownNote").property("text") == "В «--» нет ни буквы, ни цифры"
        assert heard_field.property("text") == "--" and len(client.puts) == 3
        row = item_saying(page, "эй эф о  →  AFO").parentItem().parentItem()  # the word's row: its name, its button
        click(quick.window, item_named(row, "ownRemove"))
        wait_until(lambda: len(client.puts) == 4 and not app.bg.busy)
        assert client.puts[-1] == {"words": [name]} and voice.words == [name]
        assert quick.warnings == []
    finally:
        other.close()
        quick.close()

"""The microphone of the window (stage 68.3, app/ui/mic.py): one owner at a time, a phrase written as a 16-bit mono
WAV for the recogniser, silence said as silence. A build machine has no microphone: a WAV is fed in place of the
device; the real one is checked live (68.9)."""

import array
import contextlib
import math
import struct
import wave
from pathlib import Path

import pytest

from app.ui import mic


def wav(path: Path, *, pitch: float = 220.0, seconds: float = 1.0, rate: int = 16000, channels: int = 1,
        loud: int = 9000) -> Path:  # fmt: skip
    with contextlib.closing(wave.open(str(path), "wb")) as sound:
        sound.setparams((channels, 2, rate, 0, "NONE", ""))
        frames = []
        for n in range(int(seconds * rate)):
            value = int(loud * math.sin(2 * math.pi * pitch * n / rate)) if pitch else 0
            frames.append(struct.pack("<" + "h" * channels, *([value] * channels)))
        sound.writeframes(b"".join(frames))
    return path


def test_a_phrase_is_written_for_the_recogniser_and_the_microphone_has_one_owner(qapp, tmp_path):
    said = []
    device = mic.Mic(feed=wav(tmp_path / "phrase.wav", rate=48000, channels=2))
    device.finished.connect(lambda *args: said.append(args))
    assert device.start("chat-1") == "" and device.busy() and device.owner == "chat-1"
    assert device.start("chat-2") == "busy"  # a second asking is told, not mixed in
    assert device.start("chat-1") == ""  # the owner asking again: nothing changes
    assert device.level > 0.2
    device.stop("chat-2")  # not its recording
    assert said == [] and device.busy()
    device.stop("chat-1")
    ((owner, path, why),) = said
    assert (owner, why) == ("chat-1", "") and not device.busy() and device.level == 0.0
    with contextlib.closing(wave.open(path, "rb")) as sound:
        assert (sound.getnchannels(), sound.getsampwidth(), sound.getframerate()) == (1, 2, 48000)  # mono, its rate
        assert sound.getnframes() == 48000
    Path(path).unlink()

    quiet = mic.Mic(feed=wav(tmp_path / "quiet.wav", pitch=0))
    quiet.finished.connect(lambda *args: said.append(args))
    assert quiet.start("chat-2") == ""
    quiet.stop("chat-2")
    assert said[-1] == ("chat-2", "", "silent")  # a microphone the system keeps closed: zeros, said as such

    cancelled = mic.Mic(feed=wav(tmp_path / "again.wav"))
    cancelled.finished.connect(lambda *args: said.append(args))
    cancelled.start("chat-3")
    cancelled.cancel("chat-3")
    assert len(said) == 2 and not cancelled.busy()


def test_what_a_device_gives_is_brought_to_16_bit_mono():
    floats = array.array("f", [0.5, -0.5, 1.5, -1.5]).tobytes()
    assert list(mic._as_int16(floats, "float")) == [16383, -16383, 32767, -32767]
    wide = array.array("i", [1 << 30, -(1 << 30)]).tobytes()
    assert list(mic._as_int16(wide, "int32")) == [16384, -16384]
    assert list(mic._as_int16(bytes([128, 255, 0]), "uint8")) == [0, 127 << 8, -128 << 8]
    assert list(mic._mono(array.array("h", [100, 300, -50, -150]), 2)) == [200, -100]


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


# --- 68.4: the microphone's button in the chat ---


def test_words_said_go_where_the_cursor_stands_and_one_dictation_at_a_time(qapp, tmp_path):
    """Before 68.4 the composer had no microphone: words could only be typed."""
    from PySide6.QtCore import QObject

    from tests.test_panes import beside
    from tests.test_ui import FakeClient, wait_until

    class Hearing(FakeClient):
        def __init__(self):
            super().__init__()
            self.heard_files = []

        def transcribe(self, path, language=""):
            self.heard_files.append((path, Path(path).is_file()))
            return {"text": "это сказано голосом", "language": "ru", "model": "gigaam-v3"}

    from app.ui.main import QuickApp
    from common.paths import data_paths
    from tests.test_ui import HISTORY

    window = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        control = window.controller
        client = Hearing()
        client.histories["c0"] = {**HISTORY, "id": "c0", "title": "Старый"}
        control.attach(client, start_events=False)
        wait_until(lambda: not control.bg.busy)
        control.setMode("chats")
        window.window.resize(1280, 820)
        window.window.show()
        control.mic.feed = wav(tmp_path / "said.wav")  # in place of the device: a build machine has none
        first, second = beside(window)
        inputs = [o for o in window.window.findChildren(QObject, "composerInput")]
        area = next(o for o in inputs if window.areas.area_of(first) and _within(o, window.areas.area_of(first)))
        area.setProperty("text", "Напомни:завтра")
        area.setProperty("cursorPosition", len("Напомни:"))
        first.dictate()
        assert first.dictation == "recording" and first.micLevel > 0.2
        second.dictate()  # the neighbour's microphone: one dictation at a time, said - not mixed in
        assert second.dictation == "" and "занят" in control.flashText
        first.dictate()  # the second press ends it
        wait_until(lambda: first.dictation == "" and not control.bg.busy, timeout=10)
        assert area.property("text") == "Напомни: это сказано голосом завтра"
        assert area.property("cursorPosition") == len("Напомни: это сказано голосом")
        ((path, existed),) = client.heard_files
        assert existed and not Path(path).exists()  # heard, then gone from this computer too

        second.dictate()  # now it is free
        assert second.dictation == "recording"
        client.transcribe = lambda path, language="": {"text": "", "language": "ru", "model": "gigaam-v3"}
        second.dictate()
        wait_until(lambda: second.dictation == "" and not control.bg.busy, timeout=10)
        assert control.flashText == "Ничего не слышно, проверьте микрофон"
        button = next(o for o in window.window.findChildren(QObject, "micButton"))
        assert button.property("phase") == ""
        for _ in range(10):
            qapp.processEvents()
        assert window.warnings == []
    finally:
        window.close()


def _within(item, area):
    while item is not None:
        if item is area:
            return True
        item = item.parentItem()
    return False

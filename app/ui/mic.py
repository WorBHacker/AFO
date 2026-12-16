"""The microphone (stage 68.3): a phrase recorded for the recogniser - 16 kHz mono 16-bit where the device takes it,
else as the device gives it, brought to 16-bit mono (the engine takes any rate). One owner at a time - the chat's
button now, the dictation key later: a second asking while one records is told «busy», not mixed in.

`start(owner)` - "" when it records, else why not: "busy", "none" (no microphone), "denied" (it did not open -
Windows' privacy settings, another program holding it). `stop(owner)` - the recording ends and `finished(owner,
path, why)` says where its WAV is (a file of its own, for the caller to remove once it is heard) - or why there is
none: "silent" (nothing above a whisper: a microphone the system keeps closed records zeros), "short". `cancel` - no
file, no word. A recording ends by itself at LIMIT_S - the hub hears two minutes at most.

`level` - how loud it is now, 0..1, for the button's ring. Nothing of the sound leaves the computer: the window sends
the file to the hub on this computer, and it is removed once heard (hub/sound.py `transcribe`).

`feed` (the tests): a WAV read in place of the device - a build machine has no microphone."""

from __future__ import annotations

import array
import contextlib
import logging
import os
import sys
import tempfile
import time
import wave
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal

from common.i18n import N_

log = logging.getLogger("app.mic")

RATE = 16000
LIMIT_S = 60.0  # a phrase longer than this ends by itself
WHISPER = 200  # of 32767: a recording no louder than this all along is silence
SHORTEST_S = 0.3
# what is said when there is no phrase to hear (`start`'s and `finished`'s why): the chat's button, the dictation key
WORDS = {"busy": N_("Микрофон занят: идёт диктовка в другом месте"), "none": N_("Микрофон не найден"),
         "denied": N_("Микрофон не открылся — проверьте, разрешён ли он в настройках Windows"),
         "silent": N_("Ничего не слышно, проверьте микрофон"),
         "short": N_("Слишком коротко: нажмите, скажите фразу и нажмите ещё раз")}  # fmt: skip


class Mic(QObject):
    levelChanged = Signal()
    ownerChanged = Signal()
    finished = Signal(str, str, str)  # owner, the WAV's path ("" - none), why there is none

    def __init__(self, parent: QObject | None = None, *, feed: Path | None = None):
        super().__init__(parent)
        self.feed = feed  # (the tests) a WAV in place of the device
        self._owner = ""
        self._level = 0.0
        self._source = None
        self._io = None
        self._chunks: list[bytes] = []
        self._format = (RATE, 1, "int16")  # rate, channels, sample kind of what comes in
        self._began = 0.0
        self._limit = QTimer(self, singleShot=True, interval=int(LIMIT_S * 1000))
        self._limit.timeout.connect(lambda: self.stop(self._owner))

    @Property(float, notify=levelChanged)
    def level(self) -> float:
        return self._level

    @Property(str, notify=ownerChanged)
    def owner(self) -> str:
        return self._owner

    def busy(self) -> bool:
        return bool(self._owner)

    def start(self, owner: str) -> str:
        if self._owner:
            return "busy" if self._owner != owner else ""
        self._chunks = []
        why = self._start_feed() if self.feed is not None else self._start_device()
        if why:
            return why
        self._owner, self._began = owner, time.monotonic()
        self._limit.start()
        self.ownerChanged.emit()
        return ""

    def _start_feed(self) -> str:
        with contextlib.closing(wave.open(str(self.feed), "rb")) as sound:
            self._format = (sound.getframerate(), sound.getnchannels(), "int16")
            self._chunks = [sound.readframes(sound.getnframes())]
        self._set_level(self._chunks[0])
        return ""

    def _start_device(self) -> str:
        from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSource, QMediaDevices

        device = QMediaDevices.defaultAudioInput()
        if device.isNull():
            return "none"
        wanted = QAudioFormat()
        wanted.setSampleRate(RATE)
        wanted.setChannelCount(1)
        wanted.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        chosen = wanted if device.isFormatSupported(wanted) else device.preferredFormat()
        kinds = {QAudioFormat.SampleFormat.Int16: "int16", QAudioFormat.SampleFormat.Int32: "int32",
                 QAudioFormat.SampleFormat.Float: "float", QAudioFormat.SampleFormat.UInt8: "uint8"}  # fmt: skip
        kind = kinds.get(chosen.sampleFormat())
        if kind is None:
            return "denied"
        self._format = (chosen.sampleRate(), chosen.channelCount(), kind)
        self._source = QAudioSource(device, chosen, self)
        self._io = self._source.start()
        if self._io is None or self._source.error() != QAudio.Error.NoError:
            log.warning("the microphone did not open: %s", self._source.error())
            self._drop_source()
            return "denied"
        self._io.readyRead.connect(self._read)
        return ""

    def _read(self) -> None:
        if self._io is None:
            return
        data = bytes(self._io.readAll().data())
        if data:
            self._chunks.append(data)
            self._set_level(data)

    def _set_level(self, data: bytes) -> None:
        samples = _as_int16(data, self._format[2])
        loud = max((abs(v) for v in samples[-4096:]), default=0) / 32767
        if abs(loud - self._level) > 0.02 or loud == 0:
            self._level = loud
            self.levelChanged.emit()

    def stop(self, owner: str) -> None:
        if not owner or owner != self._owner:
            return
        self._read()
        seconds = time.monotonic() - self._began if self.feed is None else 1.0
        whole = b"".join(self._chunks)
        self._end()
        if seconds < SHORTEST_S or not whole:
            self.finished.emit(owner, "", "short")
            return
        samples = _mono(_as_int16(whole, self._format[2]), self._format[1])
        if max((abs(v) for v in samples), default=0) <= WHISPER:
            self.finished.emit(owner, "", "silent")
            return
        handle, name = tempfile.mkstemp(prefix="afo-dictation-", suffix=".wav")
        os.close(handle)
        if sys.byteorder == "big":
            samples.byteswap()
        with contextlib.closing(wave.open(name, "wb")) as sound:
            sound.setparams((1, 2, self._format[0], 0, "NONE", ""))
            sound.writeframes(samples.tobytes())
        self.finished.emit(owner, name, "")

    def cancel(self, owner: str) -> None:
        if owner and owner == self._owner:
            self._end()

    def _end(self) -> None:
        self._limit.stop()
        self._drop_source()
        self._chunks = []
        self._owner = ""
        self._level = 0.0
        self.levelChanged.emit()
        self.ownerChanged.emit()

    def _drop_source(self) -> None:
        if self._source is not None:
            self._source.stop()
            self._source.deleteLater()
        self._source = self._io = None


def _as_int16(data: bytes, kind: str) -> array.array:
    """Samples of any kind the device gives as 16-bit ones."""
    if kind == "int16":
        out = array.array("h")
        out.frombytes(data[: len(data) // 2 * 2])
    elif kind == "float":
        floats = array.array("f")
        floats.frombytes(data[: len(data) // 4 * 4])
        out = array.array("h", (max(-32767, min(32767, int(v * 32767))) for v in floats))
    elif kind == "int32":
        wide = array.array("i")
        wide.frombytes(data[: len(data) // 4 * 4])
        out = array.array("h", (v >> 16 for v in wide))
    else:  # uint8
        out = array.array("h", ((v - 128) << 8 for v in data))
    if sys.byteorder == "big" and kind == "int16":
        out.byteswap()
    return out


def _mono(samples: array.array, channels: int) -> array.array:
    if channels <= 1:
        return samples
    return array.array("h", (sum(samples[i : i + channels]) // channels for i in range(0, len(samples), channels)))

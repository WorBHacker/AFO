"""Stage 88: «Свой голос» - the voices in one place: an own voice taken by «Аудио» and the film as the built-in ones
are, the nine built-in ones as before, a clip's pitch measured anew once it is replaced (88.1); a recording made a
clip of 24 kHz mono and its length, a quiet or short one and one without consent refused in words (88.2); a voice
deleted - a film that read by it takes the first built-in one and is told (88.4); the window's «Свой голос» (88.3).
The real hub and the real ffmpeg; the recordings are made-up tones."""

from __future__ import annotations

import contextlib
import math
import struct
import time
import wave

import pytest

from hub import audio_cpp, director
from tests.test_tools import WS_HOST, hub  # noqa: F401 - the real hub
from tests.test_transcripts import needs_ffmpeg, tools_with_ffmpeg
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen


def tone(path, seconds, pitch=180.0, loud=0.5, rate=44100, pause=(0.0, 0.0)):
    """A voice-like recording: a tone that comes and goes like syllables, silence at its edges."""
    frames = []
    for n in range(int((seconds + pause[0] + pause[1]) * rate)):
        t = n / rate - pause[0]
        level = 0.0 if t < 0 or t > seconds else loud * (0.6 + 0.4 * math.sin(2 * math.pi * 3 * t))
        frames.append(struct.pack("<h", int(32767 * level * math.sin(2 * math.pi * pitch * t))))
    with contextlib.closing(wave.open(str(path), "wb")) as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(rate)
        sound.writeframes(b"".join(frames))
    return path


def test_the_voices_in_one_place_and_a_replaced_clip_measured_anew(tmp_path):
    """88.1: an own voice is known everywhere a voice is checked - «Аудио»'s pieces, the film; the nine built-in ones
    are there as they were; a clip replaced under the same name - its pitch measured anew, not taken from memory."""
    clip = tone(tmp_path / "mine.wav", 10, pitch=200.0, rate=24000)
    audio_cpp.OWN["own:test"] = ("Мой голос", clip)
    try:
        assert audio_cpp.known("own:test") and audio_cpp.voice_clip("own:test") == clip
        assert list(audio_cpp.voices())[:9] == list(audio_cpp.VOICES) and audio_cpp.voices()["own:test"] == "Мой голос"
        assert len(audio_cpp.VOICES) == 9 and all(audio_cpp.voice_clip(v).is_file() for v in audio_cpp.VOICES)
        first = audio_cpp.voice_pitch("own:test")
        assert first is not None and abs(first - 200) < 15
        time.sleep(0.02)
        tone(clip, 10, pitch=300.0, rate=24000)
        again = audio_cpp.voice_pitch("own:test")
        assert again is not None and abs(again - 300) < 20
        assert director.Director._added({"voice": "own:test"})["voice"] == "own:test"  # the film takes it
    finally:
        audio_cpp.OWN.pop("own:test", None)
    assert not audio_cpp.known("own:test")


@needs_ffmpeg
def test_a_recording_made_a_clip_and_what_is_refused(hub, tmp_path):  # noqa: F811
    """88.2 with the real ffmpeg: 30 seconds of a voice - a clip of 24 kHz, one channel, 12 s; a quiet recording, a
    short one and one without the tick of consent - refused in words; the voice listed and played."""
    tools_with_ffmpeg(hub, tmp_path)
    long = tone(tmp_path / "long.wav", 30, pause=(1.0, 1.0))
    refused = hub.post("/v1/voices", json={"path": str(long), "name": "Мой", "consent": False})
    assert refused.status_code == 403 and "согласие" in refused.json()["detail"]
    made = hub.post("/v1/voices", json={"path": str(long), "name": "Мой", "consent": True})
    assert made.status_code == 201, made.text
    voice = made.json()
    with contextlib.closing(wave.open(str(hub.app.state.voices.clip(voice["id"])), "rb")) as sound:
        assert (sound.getframerate(), sound.getnchannels()) == (24000, 1)
        assert abs(sound.getnframes() / 24000 - 12) < 0.05
    assert audio_cpp.known(voice["voice"])
    quiet = hub.post("/v1/voices", json={"path": str(tone(tmp_path / "quiet.wav", 15, loud=0.003)), "name": "Тихий",
                                         "consent": True})  # fmt: skip
    assert quiet.status_code == 422 and "тихая" in quiet.json()["detail"]
    short = hub.post("/v1/voices", json={"path": str(tone(tmp_path / "short.wav", 5)), "name": "Коротко",
                                         "consent": True})  # fmt: skip
    assert short.status_code == 422 and "10–20 секунд" in short.json()["detail"]
    listed = hub.get("/v1/voices").json()
    assert [v["name"] for v in listed["voices"]] == ["Мой"] and listed["consent"].startswith("Это мой голос")
    assert hub.get(f"/v1/voices/{voice['id']}/clip").content[:4] == b"RIFF"
    sound = hub.get("/v1/sound").json()
    assert any(v["id"] == voice["voice"] and v["own"] for v in sound["voices"])


@needs_ffmpeg
def test_a_deleted_voice_gives_its_film_the_first_built_in_one(hub, tmp_path):  # noqa: F811
    """88.4: the voice deleted - the film that read by it takes «Райан», and is told so."""
    tools_with_ffmpeg(hub, tmp_path)
    voice = hub.post("/v1/voices", json={"path": str(tone(tmp_path / "v.wav", 20)), "name": "Свой",
                                         "consent": True}).json()  # fmt: skip
    film = hub.app.state.db.call(lambda conn: director.new_film(conn, idea="Ролик о кофе", seconds=10,
                                                                voice=voice["voice"]))  # fmt: skip
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        gone = hub.delete(f"/v1/voices/{voice['id']}").json()
        notice = ws.receive_json()
        while notice["type"] != "film.notice":
            notice = ws.receive_json()
    assert gone["films"] == [film["id"]] and "Райан" in notice["payload"]["text"]
    now = hub.app.state.db.call(lambda conn: conn.execute("SELECT voice FROM films WHERE id = ?",
                                                          (film["id"],)).fetchone()[0])  # fmt: skip
    assert now == next(iter(audio_cpp.VOICES)) and not audio_cpp.known(voice["voice"])


@needs_ffmpeg
@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_an_own_voice_in_the_window(hub, qapp, tmp_path):  # noqa: F811
    """88.3 on the real hub, the window offscreen: a file chosen, a name and the tick - the voice saved and listed."""
    from tests.test_together import window_on
    from tests.test_ui import wait_until

    tools_with_ffmpeg(hub, tmp_path)
    recording = tone(tmp_path / "rec.wav", 16)
    with window_on(hub, qapp) as quick:
        view = quick.controller.own_voices_view
        view.load()
        wait_until(lambda: view.consent.startswith("Это мой голос"))
        view.chooseFile(str(recording))
        assert view.recording.endswith("rec.wav")
        view.save("Голос из файла", True)
        wait_until(lambda: [v["name"] for v in view.voices] == ["Голос из файла"], timeout=30)
        assert recording.is_file()  # a file chosen is the person's: never removed
        assert quick.warnings == []

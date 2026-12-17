"""Stage 74 and step 68.7: reading aloud - the engine's own server for talk (a real stand-in process,
tests/fake_audio_server.py) keeps the voice loaded; a reading's pieces in order, «Стоп», one reading at a time; the
chat's model never unloaded; a film's sound first; the card given up to whoever takes it, the processor when there is
no room; (74.3) the text as it is read; (74.8) the reader's voice."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from common import spoken
from hub import audio_cpp, audio_server
from hub.gpu_card import STUDIO
from tests.test_sound import install, stand  # noqa: F401 - the Studio's stand: the engine's and the sources' stand-ins
from tests.test_tools import WS_HOST
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen
from tests.test_visual import FakeDrawSwap, hub  # noqa: F401 - the hub the stand is made on

SERVER = Path(__file__).with_name("fake_audio_server.py")
TEN = " ".join(f"Предложение номер {n}, в нём есть немного слов для чтения." for n in range(1, 11))


@pytest.fixture
def talk(stand, monkeypatch, tmp_path):  # noqa: F811
    """The stand with the voice installed and the engine's server's stand-in; what it did - `talk.served()`."""
    log = tmp_path / "server.jsonl"
    monkeypatch.setenv("FAKE_AUDIO_SERVER_LOG", str(log))
    monkeypatch.setattr(audio_cpp, "server_command", lambda _program: [sys.executable, str(SERVER)])
    stand.served = lambda: [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] \
        if log.is_file() else []  # fmt: skip
    install(stand, "voice")
    yield stand


def read(hub, text, *, stop_after=None, **fields):  # noqa: F811 - the hub given, not the fixture
    """A reading begun and heard to its end: (its answer, the speech events in order). `stop_after` - «Стоп» once
    that many pieces have come."""
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        begun = hub.post("/v1/speech", json={"text": text, **fields})
        assert begun.status_code == 201, begun.text
        reading, events = begun.json(), []
        while True:
            event = ws.receive_json()
            if not event["type"].startswith("speech.") or event["payload"].get("id") != reading["id"]:
                continue
            events.append(event)
            if event["type"] == "speech.piece" and stop_after is not None and len(events) == stop_after:
                assert hub.post(f"/v1/speech/{reading['id']}/cancel").json() == {"stopped": True}
            if event["type"] in ("speech.done", "speech.error", "speech.stopped"):
                return reading, events


def test_ten_sentences_are_read_in_order_by_one_loaded_voice_and_the_chats_model_stays(talk):
    """68.7 and 74.2 on the real hub: ten sentences - ten pieces in their order, each a WAV the window takes; the
    engine's server started once on the card, the voice loaded once for all ten; llama-swap was not asked to unload
    the chat's model; the figures go to the voice in words."""
    reading, events = read(talk, TEN)
    assert reading["pieces"] == 10 and not reading["cut"]
    pieces = [e["payload"] for e in events if e["type"] == "speech.piece"]
    assert [p["n"] for p in pieces] == list(range(10)) and events[-1]["type"] == "speech.done"
    assert pieces[0]["text"].startswith("Предложение номер 1,") and pieces[0]["seconds"] > 0
    got = talk.get(f"/v1/speech/{reading['id']}/pieces/3")
    assert got.status_code == 200 and got.content[:4] == b"RIFF"
    served = talk.served()
    assert [e["backend"] for e in served if e["event"] == "start"] == ["cuda"]
    assert [e["event"] for e in served].count("load") == 1
    lines = [e for e in served if e["event"] == "speech"]
    assert len(lines) == 10 and "номер один" in lines[0]["input"]  # a figure read as a word
    assert lines[0]["voice_ref"].endswith("ryan.wav") and lines[0]["options"]["x_vector_only_mode"] == "true"
    assert FakeDrawSwap.unloaded == []  # the chat's model was never unloaded


def test_stop_ends_a_reading_and_a_new_one_ends_the_one_going(talk, monkeypatch):
    """74.2: «Стоп» after the first piece - no more come, its pieces are gone; a reading begun while another goes
    ends that one first: one reading at a time."""
    monkeypatch.setenv("FAKE_AUDIO_SERVER_DELAY", "0.3")
    reading, events = read(talk, TEN, stop_after=1)
    assert [e["type"] for e in events] == ["speech.piece", "speech.stopped"]
    assert talk.get(f"/v1/speech/{reading['id']}/pieces/0").status_code == 404
    first = talk.post("/v1/speech", json={"text": TEN}).json()
    second, events = read(talk, "Второе чтение. Совсем короткое.")
    assert first["id"] != second["id"] and events[-1]["type"] == "speech.done"
    assert talk.post(f"/v1/speech/{first['id']}/cancel").json() == {"stopped": False}  # it ended already


def test_a_films_sound_first_no_voice_in_words_and_the_readers_voice(talk):
    """74.2, 74.8: while a film's sound holds the engine - reading refused in words; the reader's voice is kept and
    reads; an unknown voice - refused."""
    sound = talk.app.state.sound
    talk.portal.call(sound._one.acquire)
    try:
        refused = talk.post("/v1/speech", json={"text": "Прочитай меня."})
        assert refused.status_code == 409 and refused.json()["detail"] == "Сейчас идёт звук фильма — чтение подождёт"
    finally:
        talk.portal.call(sound._one.release)
    assert talk.put("/v1/speech/settings", json={"voice": "nobody"}).status_code == 422
    shown = talk.put("/v1/speech/settings", json={"voice": "serena"}).json()
    assert shown["voice"] == "serena" and shown["voices"][0] == {"id": "", "name": "Авто"}
    read(talk, "Голос Серены.")
    assert talk.served()[-1]["voice_ref"].endswith("serena.wav")
    assert talk.post("/v1/speech", json={"text": "  \n---\n"}).status_code == 422  # nothing to read


def test_the_server_gives_up_the_card_uses_the_processor_without_room_and_unloads_when_idle(talk, monkeypatch):
    """68.7: the Studio takes the card - the server on it goes at once, the next reading is on the processor; with no
    room on the card the voice is loaded on the processor; after the idle time the voice leaves memory."""
    monkeypatch.setattr(audio_server, "IDLE_UNLOAD_MS", 300)
    card, talker = talk.app.state.card, talk.app.state.talk
    read(talk, "Первое. На карте.")
    assert talker.running() and talker.backend == "cuda"
    assert talk.portal.call(lambda: card.try_take(STUDIO))
    try:
        assert not talker.running()  # gone at once: the card's memory is the Studio's
        read(talk, "Второе. Пока карта занята.")
        assert talker.backend == "cpu"
    finally:
        talk.portal.call(lambda: card.give(STUDIO))
    deadline = time.monotonic() + 5
    while "unload" not in [e["event"] for e in talk.served()] and time.monotonic() < deadline:
        time.sleep(0.05)
    assert "unload" in [e["event"] for e in talk.served()]  # idle: the voice left memory, the server stays
    talk.portal.call(talker.close)

    monkeypatch.setenv("FAKE_AUDIO_SERVER_FULL", "1")  # the card has no room beside the chat's model
    _reading, events = read(talk, "Третье. Места на карте нет.")
    assert events[-1]["type"] == "speech.done" and talker.backend == "cpu"
    starts = [e["backend"] for e in talk.served() if e["event"] == "start"]
    assert starts[-2:] == ["cuda", "cpu"]


def test_no_voice_installed_is_said_in_words(stand):  # noqa: F811
    refused = stand.post("/v1/speech", json={"text": "Прочитай меня."})
    assert refused.status_code == 422 and "нужен голос диктора" in refused.json()["detail"]


def test_an_answer_as_it_is_read_and_its_pieces():
    """74.3: marks go, code and tables are said by a word, links by their words, a bare address by «ссылка»; each
    heading and list item is a sentence; a short sentence goes with the next, a long one is cut at a comma."""
    answer = ("# Итоги\n\nСмотрите [сайт музея](https://x.uz) и https://example.com.\n\n- **Регистан**: 75 000 сумов\n"
              "- Шахи-Зинда\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```python\nprint(1)\n```\n")  # fmt: skip
    said = spoken.speech_text(answer, code="Здесь код", table="Здесь таблица", link="ссылка")
    assert said.splitlines() == ["Итоги.", "Смотрите сайт музея и ссылка.", "Регистан: 75 000 сумов.", "Шахи-Зинда.",
                                 "Здесь таблица.", "Здесь код."]  # fmt: skip
    long = "Слово, " * 60 + "конец."
    pieces = spoken.sentences(f"Да. {long}")
    assert pieces[0].startswith("Да. Слово,") and all(len(p) <= spoken.SENTENCE_MOST for p in pieces)
    assert " ".join(pieces).replace("  ", " ") == f"Да. {long}"


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_read_under_an_answer_plays_its_pieces_and_the_bar_stops_it(talk, qapp):  # noqa: F811
    """74.4 in the window on the real hub: «Прочитать» - the pieces come, each is played in its turn (muted: nothing
    reaches the speakers), the bar shows what is read and goes at the end; «Стоп» ends a reading and the bar goes; a
    second «Прочитать» ends the first. (74.8) The reader's voice chosen in «Голос»."""
    from tests.test_together import window_on
    from tests.test_ui import item_named, wait_until

    conv = talk.post("/v1/conversations", json={}).json()["id"]
    events = talk.websocket_connect("/v1/events", headers={**dict(talk.headers), **WS_HOST})
    with window_on(talk, qapp) as quick, events as ws:
        ws.receive_json()
        app = quick.controller
        app.setMode("chats")
        app.openChat(conv)
        speech = app.speech
        speech.muted = True
        area = quick.areas.area_of(app.pane)
        bar = item_named(area, "speechBar")

        def heard(until):
            while True:
                event = ws.receive_json()
                if event["type"].startswith("speech."):
                    app.on_event(event)
                    if event["type"] == until:
                        return event

        speech.read("Первое предложение ответа. Второе предложение ответа. Третье, последнее.", conv)
        wait_until(lambda: bool(speech._reading))
        assert bar.property("visible") and speech.status == "Готовлю чтение…"
        heard("speech.done")
        wait_until(lambda: speech.played == 3, timeout=30)
        wait_until(lambda: not bar.property("visible"))

        speech.read("Длинный ответ. " * 6, conv)
        wait_until(lambda: bool(speech._reading))
        first = speech._reading
        heard("speech.piece")
        speech.read("Другой ответ. Его читаем вместо первого.", conv)  # the first ends
        wait_until(lambda: speech._reading not in ("", first))
        heard("speech.done")
        speech.stop()
        assert not speech.active and not bar.property("visible")

        wait_until(lambda: len(speech.voiceChoices) > 2)  # (74.8) the voices the hub has
        speech.chooseVoice("vivian")
        wait_until(lambda: speech.voiceName.startswith("Вивиан"))
        assert talk.get("/v1/speech/settings").json()["voice"] == "vivian"
        assert quick.warnings == []

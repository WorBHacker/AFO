"""A film's added sound (stage 53): audio.cpp fetched as a part, its models, a piece made by the program on the
graphics card. A real hub, stand-ins of GitHub and Hugging Face, and a stand-in of the engine's program - a real
process that writes a real WAV (tests/fake_audio_cli.py)."""

import asyncio
import contextlib
import hashlib
import io
import itertools
import json
import math
import os
import re
import shutil
import struct
import sys
import tarfile
import threading
import time
import types
import wave
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

from common import i18n_catalog
from hub import audio_cpp, engines, hf, sound
from tests import fake_audio_cli as fake_cli
from tests.test_visual import FakeDrawSwap, hub  # noqa: F401 - the Studio's stand

CLI = Path(__file__).with_name("fake_audio_cli.py")
BUILD = "cuda-13"


def archive(names):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as zf:
        for name in names:
            zf.writestr(name, b"MZ" + name.encode())
    return data.getvalue()


ARCHIVES = {
    f"audio-{audio_cpp.TAG}-{audio_cpp.ARCHIVES[BUILD][0]}.zip": archive(
        [audio_cpp.PROGRAM, "ggml-cuda.dll", "model_specs/qwen3_tts.json", "LICENSE"]),
    f"audio-{audio_cpp.TAG}-{audio_cpp.ARCHIVES[BUILD][1]}.zip": archive(["cudart64_13.dll", "cublas64_13.dll"]),
}  # fmt: skip
MODELS = {m: (m.encode() + b"-gguf-") * 4000 for m in audio_cpp.MODELS}  # a few tens of kilobytes each
VOICE, MUSIC, EFFECTS, LISTENER = (audio_cpp.first_of(p) for p in ("voice", "music", "effects", "listener"))
MODELS[EFFECTS] *= 64  # three megabytes: comes in several of the hub's chunks, to be stopped on the way


class FakeSources(BaseHTTPRequestHandler):
    """GitHub's release of audio.cpp with its archives, and the models' files on Hugging Face (by Range)."""

    port = 0
    slow = 0.0  # seconds a chunk of a model's file
    late = 0.0  # seconds before an archive of the engine begins to come
    corrupt: ClassVar[set] = set()  # the models whose file comes with a wrong byte
    asked: ClassVar[list] = []

    def log_message(self, *args):
        pass

    def _send(self, body, kind="application/json", status=200, first=0, whole=0):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(data)))
        if status == 206:
            self.send_header("content-range", f"bytes {first}-{first + len(data) - 1}/{whole}")
        self.end_headers()
        try:
            if self.late and kind == "application/zip":
                time.sleep(self.late)
            for at in range(0, len(data), 1 << 18):
                self.wfile.write(data[at : at + (1 << 18)])
                if self.slow and kind == "application/octet-stream":
                    time.sleep(self.slow)
        except OSError:
            pass

    def do_GET(self):
        type(self).asked.append(self.path)
        url = f"http://127.0.0.1:{self.port}/download/"
        if self.path == f"/repos/{audio_cpp.REPO}/releases/tags/{audio_cpp.TAG}":
            assets = [{"name": name, "size": len(data), "browser_download_url": url + name,
                       "digest": "sha256:" + hashlib.sha256(data).hexdigest()}
                      for name, data in ARCHIVES.items()]  # fmt: skip
            assets.append({"name": f"audio-{audio_cpp.TAG}-bin-windows-x64-vulkan.zip", "size": 1,
                           "browser_download_url": url + "vulkan", "digest": "sha256:" + "0" * 64})  # fmt: skip
            return self._send({"tag_name": audio_cpp.TAG, "assets": assets})
        if self.path.startswith("/download/") and (name := self.path.removeprefix("/download/")) in ARCHIVES:
            return self._send(ARCHIVES[name], "application/zip")
        for model, spec in audio_cpp.MODELS.items():
            if self.path == f"/{audio_cpp.MODELS_REPO}/resolve/{audio_cpp.REVISION}/{spec['path']}":
                data = MODELS[model]
                if model in self.corrupt:
                    data = b"X" + data[1:]
                first = int((self.headers.get("Range") or "bytes=0-").removeprefix("bytes=").split("-")[0])
                return self._send(data[first:], "application/octet-stream", 206 if first else 200, first, len(data))
        self.send_response(404)
        self.end_headers()


@pytest.fixture
def stand(hub, monkeypatch, tmp_path):  # noqa: F811
    """The hub with the stand-ins: GitHub and Hugging Face, the engine's program, the models' pins - the stand's
    files'; what the program was asked - `stand.asked()`."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeSources)
    FakeSources.port, FakeSources.slow, FakeSources.corrupt, FakeSources.asked = server.server_port, 0.0, set(), []
    FakeSources.late = 0.0
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv(hf.BASE_ENV, f"http://127.0.0.1:{server.server_port}")
    for model, data in MODELS.items():
        monkeypatch.setitem(audio_cpp.MODELS, model, {**audio_cpp.MODELS[model], "size": len(data),
                                                      "sha256": hashlib.sha256(data).hexdigest()})  # fmt: skip
    monkeypatch.setattr(audio_cpp, "command", lambda _program: [sys.executable, str(CLI)])
    clips = tmp_path / "voices"  # the voices' clips: the stand-in's own voice, a tone of 220 Hz
    clips.mkdir()
    for voice in audio_cpp.VOICES:
        with wave.open(str(clips / f"{voice}.wav"), "wb") as clip:
            clip.setnchannels(1)
            clip.setsampwidth(2)
            clip.setframerate(24000)
            clip.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * 220 * n / 24000)))
                                      for n in range(24000)))  # fmt: skip
    monkeypatch.setattr(audio_cpp, "VOICE_CLIPS", clips)
    audio_cpp.voice_pitch.cache_clear()
    log = tmp_path / "engine.jsonl"
    monkeypatch.setenv("FAKE_AUDIO_LOG", str(log))
    monkeypatch.setattr(sound, "TICK_S", 0.05)

    async def build():
        return BUILD

    hub.app.state.sound.machine = build
    hub.asked = lambda: [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.is_file() \
        else []  # fmt: skip
    yield hub
    server.shutdown()


def part(state, name):
    return next(p for p in state["parts"] if p["id"] == name)


def wait_part(hub, name, *states, timeout=20.0):  # noqa: F811
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = part(hub.get("/v1/sound").json(), name)
        if found["state"] in states:
            return found
        time.sleep(0.05)
    raise AssertionError(f"{name} is still {found}")


def install(hub, *names):  # noqa: F811
    for name in names:
        assert hub.post(f"/v1/sound/parts/{name}").status_code == 200
        assert wait_part(hub, name, "ready", "missing")["state"] == "ready", name


def install_one(hub, model):  # noqa: F811
    """(64.1) One model of a part's, by its id, fetched and here."""
    assert hub.post(f"/v1/sound/parts/{model}").status_code == 200
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        found = next(m for p in hub.get("/v1/sound").json()["parts"] for m in p["models"] if m["id"] == model)
        if found["state"] != "loading":
            assert found["state"] == "ready", found
            return
        time.sleep(0.05)
    raise AssertionError(f"{model} is still on its way")


def test_each_sound_model_is_asked_in_its_own_way_and_the_first_of_a_part_as_it_always_was(tmp_path):
    """64.1: a part of sound had one model, and its command was the part's. Now each family is asked by the engine's own
    docs - and the first of a part's gets, word for word, the command it had: a film joined before is not made
    anew."""
    a, clip = audio_cpp, str(audio_cpp.voice_clip("ryan"))
    at = lambda model: ["--model", str(tmp_path / "audio" / a.MODELS[model]["path"].rsplit("/", 1)[1]),  # noqa: E731
                        "--backend", "cuda"]  # fmt: skip
    line = {"text": "Привет", "voice": "ryan", "take": 2}
    assert a.speak_args(tmp_path, "cuda", **line, model=VOICE) == [
        "--task", "tts", "--family", "qwen3_tts", *at(VOICE), "--text", "Привет", "--voice-ref", clip,
        "--request-option", "x_vector_only_mode=true", "--language", "Russian", "--seed", "9",
        "--max-tokens", "38"]  # fmt: skip
    assert a.speak_args(tmp_path, "cuda", **line, model="qwen3-tts-0.6b")[4:6] == at("qwen3-tts-0.6b")[:2]
    assert a.speak_args(tmp_path, "cuda", **line, model="voxcpm2") == [
        "--task", "tts", "--family", "voxcpm2", *at("voxcpm2"), "--text", "Привет", "--voice-ref", clip,
        "--request-option", "seed=9"]  # fmt: skip
    cosy = a.speak_args(tmp_path, "cuda", **line, model="cosyvoice3")
    assert cosy[-4:] == ["--request-option", "template_name=cross_lingual", "--request-option", "seed=9"]
    assert "x_vector_only_mode=true" not in cosy and "--language" not in cosy

    tune = {"words": "calm piano. ", "seconds": 20.0, "take": 1}
    turbo = ["--task", "gen", "--family", "ace_step", *at(MUSIC), "--task-route", "text2music", "--text",
             "calm piano, instrumental, no vocals", "--lyrics", "[instrumental]", "--duration-seconds", "20.0",
             "--seed", "8"]  # fmt: skip
    assert a.music_args(tmp_path, "cuda", **tune, model=MUSIC) == turbo
    base = a.music_args(tmp_path, "cuda", **tune, model="ace-step-1.5-base")
    assert base[:4] == turbo[:4] and base[-6:] == [
        "--num-inference-steps", "50", "--guidance-scale", "7.0", "--request-option", "shift=3.0"]  # fmt: skip
    stable = a.music_args(tmp_path, "cuda", **tune, model="stable-audio-3-medium")
    assert "--task-route" not in stable and "--lyrics" not in stable and stable[-4:] == [
        "--duration-seconds", "20.0", "--seed", "8"]  # fmt: skip
    assert a.music_over(MUSIC) == a.MUSIC_OVER and a.music_over("stable-audio-3-medium")[0] == 1.0

    rain = {"words": "rain on a roof", "seconds": 3.0, "take": 0}
    assert a.effect_args(tmp_path, "cuda", **rain, model=EFFECTS) == [
        "--task", "gen", "--family", "moss_soundeffect", *at(EFFECTS), "--text", "rain on a roof",
        "--request-option", "duration_sec=3.0", "--request-option", "seed=7"]  # fmt: skip
    # each part's models are whole, and the first ones are those that were there alone
    assert {m: s["part"] for m, s in a.MODELS.items() if a.first_of(s["part"]) == m} == {
        "qwen3-tts-1.7b": "voice", "ace-step-1.5-turbo": "music", "moss-soundeffect-v2": "effects",
        "ced-small": "listener", "gigaam-v3": "words", "qwen3-asr-0.6b": "words_all"}  # fmt: skip
    assert len({s["path"].rsplit("/", 1)[1] for s in a.MODELS.values()}) == len(a.MODELS)  # no file of two models

    # (64.10) figures - in words for every voice, (64.11) in the line's own language
    read = lambda model, **how: (lambda said: said[said.index("--text") + 1])(a.speak_args(  # noqa: E731
        tmp_path, "cuda", text="Чашка — 190 ₽", voice="ryan", model=model, **how))  # fmt: skip
    words = "Чашка — сто девяносто рублей"
    assert read("cosyvoice3") == read("cosyvoice3", tone="soft") == words
    assert read(VOICE) == read("voxcpm2") == read("qwen3-tts-0.6b", tone="soft") == words
    # (64.11) the recogniser of many languages is told which one; the Russian one knows no other
    heard = lambda tongue: a.words_args(tmp_path, audio=Path("a.wav"), tongue=tongue)  # noqa: E731
    assert "language=Japanese" in heard("ja") and "--request-option" not in [*heard("ru"), *heard("")]
    assert "language=Thai" in heard("lo") and "language=Norwegian" in heard("no")  # (64.12)
    assert "gigaam_asr" in heard("ru") and "qwen3_asr" in heard("") and "cpu" in heard("ja")
    # ...and a tone is asked of a voice only in a language whose words it leaves clear
    assert [a.tone_of("cosyvoice3", "happy", t) for t in ("ru", "en", "de", "")] == ["happy", "happy", "", "happy"]
    assert a.tone_of(VOICE, "soft", "ru") == "" == a.tone_of("cosyvoice3", "", "ru")


def test_the_models_of_a_part_are_fetched_chosen_and_removed_one_by_one(stand):
    """64.1 (the user's word of 2026-12-12: «можно было выбрать модель для всего от звука до видео»): each part of sound
    has models, each with its own «Скачать», «Стоп» and «Удалить»; any one of them makes the part ready. A piece of
    «Аудио» is made by the model named, or by one that is here; the model a piece waits for is not removed, the others
    are. A licence that asks something of who earns by the model is said as it is - not that it forbids it. Before:
    one model a part, the others were not known."""
    hub = stand  # noqa: F811
    was = part(hub.get("/v1/sound").json(), "voice")
    assert [m["id"] for m in was["models"]] == [VOICE, "voxcpm2", "cosyvoice3", "qwen3-tts-0.6b"]
    assert all(m["state"] == "missing" for m in was["models"]) and was["model"] == VOICE

    assert hub.post("/v1/sound/parts/voxcpm2").status_code == 200
    now = wait_part(hub, "voice", "ready")
    assert now["model"] == "voxcpm2" and now["about"].startswith("VoxCPM2")
    assert [m["state"] for m in now["models"]] == ["missing", "ready", "missing", "missing"]

    refused = hub.post("/v1/sound/parts/stable-audio-3-sfx").json()["detail"]
    assert refused["code"] == "licence" and "1 млн" in refused["terms"] and "запрещает" not in refused["message"]
    assert hub.post("/v1/sound/parts/stable-audio-3-sfx", json={"licence_ok": True}).status_code == 200
    assert wait_part(hub, "effects", "ready")["model"] == "stable-audio-3-sfx"

    said = {"kind": "voice", "words": "Привет", "voice": "ryan"}
    made = hub.post("/v1/sound/pieces", json=said).json()["piece"]  # none named: the one that is here
    assert made["model"] == "voxcpm2" and _piece(hub, made["id"], "done", "failed")["status"] == "done"
    assert hub.asked()[-1]["family"] == "voxcpm2" and "seed=7" in hub.asked()[-1]["args"]
    none = hub.post("/v1/sound/pieces", json=said | {"model": VOICE})
    assert none.status_code == 422 and "Qwen3-TTS 1.7B" in none.json()["detail"]  # named, and not here
    assert hub.post("/v1/sound/pieces", json=said | {"model": EFFECTS}).status_code == 422  # not a voice's

    install(hub, "voice")  # the part's first: both are here now
    named = hub.post("/v1/sound/pieces", json=said | {"model": "voxcpm2"}).json()["piece"]
    assert _piece(hub, named["id"], "done", "failed")["status"] == "done" and hub.asked()[-1]["family"] == "voxcpm2"
    first = hub.post("/v1/sound/pieces", json=said).json()["piece"]
    assert first["model"] == VOICE and _piece(hub, first["id"], "done", "failed")["status"] == "done"

    hub.app.state.db.call(lambda conn: conn.execute(
        "INSERT INTO sound_pieces (id, kind, words, status, model) VALUES ('waits', 'voice', 'x', 'queued', "
        "'voxcpm2')"))  # fmt: skip
    assert hub.delete("/v1/sound/parts/voxcpm2").status_code == 409  # a piece waits for it
    left = hub.delete(f"/v1/sound/parts/{VOICE}")  # not for this one
    assert left.status_code == 200 and part(left.json(), "voice")["model"] == "voxcpm2"
    hub.app.state.db.call(lambda conn: conn.execute("DELETE FROM sound_pieces WHERE id = 'waits'"))
    assert part(hub.delete("/v1/sound/parts/voxcpm2").json(), "voice")["state"] == "missing"


def test_a_sound_part_comes_with_the_engine_and_a_piece_is_made_holding_the_card(stand, tmp_path, monkeypatch):
    """53.2: «Скачать» fetches the engine's build for this computer (the sha256 GitHub gives checked, its archives
    not kept) and the part's model (pinned by size and sha256); the window is told as it goes. A piece is made by
    the program - a real process - while the hub holds the card from local chats, the models llama-swap held
    unloaded first; the card is given after."""
    hub = stand  # noqa: F811
    service, card = hub.app.state.sound, hub.app.state.card
    was = hub.get("/v1/sound").json()
    assert was["engine"] == {"tag": audio_cpp.TAG, "build": BUILD, "ready": False}
    assert [(p["id"], p["state"], p["size"]) for p in was["parts"]] == [
        (name, "missing", len(MODELS[audio_cpp.first_of(name)]))
        for name in ("voice", "music", "effects", "listener", "words", "words_all")]  # fmt: skip
    assert [v["id"] for v in was["voices"]][:2] == ["ryan", "aiden"] and len(was["voices"]) == 9
    assert hub.post("/v1/sound/parts/drums").status_code == 404

    install(hub, "voice")
    now = hub.get("/v1/sound").json()
    assert now["engine"]["ready"] and part(now, "music")["state"] == "missing"
    program = audio_cpp.find(service.tools, BUILD)
    assert program is not None and (program.parent / "cudart64_13.dll").is_file()
    assert (program.parent / "model_specs" / "qwen3_tts.json").is_file()
    assert not (service.tools / "downloads" / "audio.cpp").exists()
    assert audio_cpp.model_file(service.models, VOICE).read_bytes() == MODELS[VOICE]
    told = [payload for kind, payload in hub.seen if kind == "sound.changed"]
    assert any(part(p, "voice")["state"] == "loading" for p in told) and part(told[-1], "voice")["state"] == "ready"

    FakeSources.asked.clear()
    install(hub, "music")  # the engine is here: the model alone
    assert not any("releases" in path or "download" in path for path in FakeSources.asked)

    target, held = tmp_path / "line.wav", []

    async def speak():
        cancel = asyncio.Event()
        async with service.working(cancel):
            held.append((card.holder, card.free.is_set()))
            return await service.speak(target, cancel, text="Привет, это диктор «АФО»", voice="serena")

    assert hub.portal.call(speak) == target and held == [("sound", False)]
    assert card.holder == "" and card.free.is_set()
    assert FakeDrawSwap.unloaded == ["unload"]  # every model llama-swap held, before the program
    asked = hub.asked()[-1]
    assert (asked["family"], asked["text"], asked["voice"], asked["language"], asked["backend"]) == (
        "qwen3_tts", "Привет, это диктор «АФО»", "serena", "Russian", "cuda")  # fmt: skip
    assert (asked["alone"], asked["seed"]) == ("true", "7")  # by the voice's clip, its voice alone; the first take
    assert Path(asked["model"]) == audio_cpp.model_file(service.models, VOICE)
    assert Path(asked["cwd"]) == program.parent  # the program's own folder: its model_specs lie there
    assert sound.seconds_of(target) == pytest.approx(len("Привет, это диктор «АФО»") / 12, abs=0.01)
    assert [p.name for p in tmp_path.glob("line*")] == ["line.wav"]

    # (53.8) a reading in another voice is not the line: read again by the next seed, the take in the clip's
    # voice kept; three takes at most - then the nearest; one that went on to the end of its tokens is not kept
    def said(env, value, text):
        monkeypatch.setenv(env, str(len([a for a in hub.asked() if a["family"] == "qwen3_tts"]) + value))
        before = len(hub.asked())
        path = tmp_path / f"{env}-{value}.wav"

        async def line():
            cancel = asyncio.Event()
            async with service.working(cancel):
                return await service.speak(path, cancel, text=text, voice="ryan")

        hub.portal.call(line)
        monkeypatch.delenv(env)
        return path, [a["seed"] for a in hub.asked()[before:]]

    path, seeds = said("FAKE_AUDIO_HIGH", 2, "Утро в горах.")
    assert seeds == ["7", "8", "9"] and audio_cpp.pitch_of(path) == pytest.approx(220, rel=0.05)
    path, seeds = said("FAKE_AUDIO_HIGH", 5, "Утро в горах.")
    assert seeds == ["7", "8", "9"] and audio_cpp.pitch_of(path) == pytest.approx(330, rel=0.08)  # none held
    path, seeds = said("FAKE_AUDIO_LONG", 1, "Утро в горах.")
    assert seeds == ["7", "8"] and sound.seconds_of(path) == pytest.approx(len("Утро в горах.") / 12, abs=0.01)
    assert not list(tmp_path.glob("*.take*")) and card.holder == ""

    async def music():
        cancel = asyncio.Event()
        async with service.working(cancel):
            return await service.music(tmp_path / "music.wav", cancel, words="calm piano", seconds=7)

    hub.portal.call(music)
    asked = hub.asked()[-1]
    # (63.8) asked longer than the piece is to be - the engine's music ends by itself before the length asked
    assert (asked["family"], asked["seconds"], asked["lyrics"]) == ("ace_step", 11.2, "[instrumental]")
    assert "calm piano" in asked["text"] and "no vocals" in asked["text"]
    assert sound.seconds_of(tmp_path / "music.wav") == pytest.approx(7.0, abs=0.01)


def test_made_music_sounds_to_the_end_of_its_length(stand, tmp_path, monkeypatch):
    """63.8 (DirectorIssues: problem 237; the live film on real models): the engine's music ended by itself at
    0.72 to 1.0 of the length asked - the rest of its file was silence, and a film's last quarter went without
    its music. The stand-in's music ends so ($FAKE_AUDIO_ENDS). Now a piece is asked longer, where its sound ends
    is measured, and it is cut to its length and goes out there: it sounds to its end. One whose sound still ends
    before the length is asked once more, longer yet, and the one that sounds the longest is the piece; no try's
    file is left. A film's music made the way before is not the film's any more: it is made anew."""
    from hub import director

    hub = stand  # noqa: F811
    install(hub, "music")
    service = hub.app.state.sound

    def made(name, ends):
        monkeypatch.setenv("FAKE_AUDIO_ENDS", str(ends))
        before, path = len(hub.asked()), tmp_path / name

        async def music():
            cancel = asyncio.Event()
            async with service.working(cancel):
                return await service.music(path, cancel, words="calm guitar", seconds=10)

        hub.portal.call(music)
        return path, [a["seconds"] for a in hub.asked()[before:]]

    def loudest(path, begins, ends):
        with wave.open(str(path), "rb") as piece:
            rate = piece.getframerate()
            piece.setpos(int(begins * rate))
            raw = piece.readframes(int((ends - begins) * rate))
        return max(abs(v) for v in struct.unpack(f"<{len(raw) // 2}h", raw))

    path, asked = made("early.wav", 0.72)
    assert asked == [16.0]  # the old code: 10.0, and silence from 7.2 s on
    assert sound.seconds_of(path) == pytest.approx(10.0, abs=0.01)
    assert loudest(path, 7.5, 9.0) > 8000 and audio_cpp.sounds_until(path) > 9.5  # it sounds where it was silent
    assert loudest(path, 9.6, 9.9) < 5000 and loudest(path, 9.97, 10.0) < 600  # and goes out: a cut clicks
    path, asked = made("twice.wav", 0.5)  # sixteen seconds that sound for eight: asked once more
    assert asked == [16.0, 24.0] and loudest(path, 8.5, 9.0) > 8000
    path, asked = made("short.wav", 0.3)  # neither reaches the length: the one that sounds longer is the piece
    assert asked == [16.0, 24.0] and audio_cpp.sounds_until(path) == pytest.approx(7.2, abs=0.06)
    assert sorted(p.name for p in tmp_path.glob("*.wav*")) == ["early.wav", "short.wav", "twice.wav"]
    assert hub.app.state.card.holder == ""
    before = hashlib.sha256(repr(("calm guitar", 10)).encode()).hexdigest()[:10]  # how the join named it
    named = hub.app.state.director._piece("f1", "music", *director.music_key("calm guitar", 10.2)).name
    assert named.startswith("film-f1-music-") and before not in named


MAC_ARCHIVE = f"audio-{audio_cpp.TAG}-bin-macos-arm64-metal.tar.gz"


def mac_tar(files):
    """A tar.gz as audio.cpp's macOS release is: its files at the top (`./audiocpp_cli`), each with its mode."""
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as tf:
        for name, (body, mode) in files.items():
            info = tarfile.TarInfo(f"./{name}")
            info.size, info.mode = len(body), mode
            tf.addfile(info, io.BytesIO(body))
    return data.getvalue()


def test_a_macs_sound_engine_is_its_metal_build():
    """M3.2: a Mac's chip (the setup's build «metal») takes audio.cpp's own macOS arm64 Metal build - a tar.gz, its
    program without .exe - not the processor's Windows build, and computes with `--backend metal`; Windows' builds
    as they were."""
    assert (audio_cpp.build_of("metal"), audio_cpp.backend_of("metal")) == ("metal", "metal")
    assert (audio_cpp.build_of("vulkan"), audio_cpp.backend_of("cuda-12"), audio_cpp.backend_of("cpu")) == (
        "cpu", "cuda", "cpu")  # fmt: skip
    assert (audio_cpp.program_of("metal"), audio_cpp.program_of("cuda-13")) == ("audiocpp_cli", "audiocpp_cli.exe")
    names = [MAC_ARCHIVE, f"audio-{audio_cpp.TAG}-bin-macos-x64-cpu.tar.gz",
             f"audio-{audio_cpp.TAG}-bin-windows-x64-cpu-portable.zip"]  # fmt: skip
    release = {"tag_name": audio_cpp.TAG, "assets": [{"name": n, "size": 1, "browser_download_url": f"u/{n}",
                                                      "digest": "sha256:" + "0" * 64} for n in names]}  # fmt: skip
    assert [a["name"] for a in audio_cpp.pick(release, "metal")["assets"]] == [MAC_ARCHIVE]
    assert [a["name"] for a in audio_cpp.pick(release, "cpu")["assets"]] == [names[2]]
    assert audio_cpp.pick({**release, "assets": release["assets"][1:]}, "metal") is None


def test_a_macs_sound_comes_from_its_tar_gz_and_computes_on_metal(stand, tmp_path, monkeypatch):
    """M3.2: on a Mac «Скачать» fetches the Metal tar.gz - the program's bit to run kept - and a piece is made with
    `--backend metal`, every model llama-swap held unloaded first: the chip's graphics and the models share one
    memory."""
    hub = stand  # noqa: F811
    monkeypatch.setitem(ARCHIVES, MAC_ARCHIVE, mac_tar({"audiocpp_cli": (b"#!/bin/sh\nexit 0\n", 0o755),
                                                        "LICENSE": (b"Apache-2.0", 0o644)}))  # fmt: skip

    async def build():
        return "metal"

    service = hub.app.state.sound
    service.machine, service._build = build, None
    assert hub.get("/v1/sound").json()["engine"] == {"tag": audio_cpp.TAG, "build": "metal", "ready": False}
    install(hub, "voice")
    program = audio_cpp.find(service.tools, "metal")
    assert program is not None and program.name == "audiocpp_cli" and (program.parent / "LICENSE").is_file()
    assert os.name == "nt" or os.access(program, os.X_OK)
    assert [a for a in FakeSources.asked if a.startswith("/download/")] == [f"/download/{MAC_ARCHIVE}"]  # it alone
    target = tmp_path / "line.wav"

    async def speak():
        cancel = asyncio.Event()
        async with service.working(cancel):
            return await service.speak(target, cancel, text="Привет", voice="serena")

    assert hub.portal.call(speak) == target
    assert FakeDrawSwap.unloaded == ["unload"] and hub.asked()[-1]["backend"] == "metal"


def test_a_sound_part_whose_licence_forbids_commercial_use_is_fetched_only_with_consent(stand, monkeypatch):
    """62 (the user's word 2026-11-21): a part of sound whose licence forbids commercial use (CC-BY-NC here) - its
    «Скачать» refused before the engine or the model is fetched, 409 with the code the window asks by; with
    «Понимаю, скачать» (`licence_ok`) - fetched as any other."""
    hub = stand  # noqa: F811
    monkeypatch.setitem(audio_cpp.MODELS, LISTENER, audio_cpp.MODELS[LISTENER] | {"licence": "CC-BY-NC-4.0"})
    refused = hub.post("/v1/sound/parts/listener")
    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert (detail["code"], detail["name"], detail["licence"]) == ("licence", "Слушатель — CED small", "CC-BY-NC-4.0")
    assert not FakeSources.asked and part(hub.get("/v1/sound").json(), "listener")["state"] == "missing"
    assert hub.post("/v1/sound/parts/listener", json={"licence_ok": True}).status_code == 200
    assert wait_part(hub, "listener", "ready", "missing")["state"] == "ready"
    install(hub, "voice")  # Apache-2.0: not asked


def test_a_piece_stopped_or_failed_leaves_nothing_and_gives_the_card(stand, tmp_path, monkeypatch):
    """53.2: «Стоп» kills the program at once - no file, no half of one, the card given; a program that fails says
    why in words; a part that is not here is said so before anything is started."""
    hub = stand  # noqa: F811
    service, card = hub.app.state.sound, hub.app.state.card
    install(hub, "voice")

    async def piece(kind, stop_after=None, **what):
        cancel = asyncio.Event()
        if stop_after is not None:
            asyncio.get_running_loop().call_later(stop_after, cancel.set)
        async with service.working(cancel):
            return await getattr(service, kind)(tmp_path / f"{kind}.wav", cancel, **what)

    monkeypatch.setenv("FAKE_AUDIO_SLEEP", "30")
    began = time.monotonic()
    with pytest.raises(sound.SoundError):
        hub.portal.call(lambda: piece("speak", 0.5, text="Долгая речь", voice="ryan"))
    assert time.monotonic() - began < 10 and not list(tmp_path.glob("speak*"))
    assert card.holder == "" and card.free.is_set()

    monkeypatch.setenv("FAKE_AUDIO_SLEEP", "0")
    monkeypatch.setenv("FAKE_AUDIO_FAIL", "qwen3_tts")
    with pytest.raises(sound.SoundError, match="out of memory") as failed:
        hub.portal.call(lambda: piece("speak", text="Речь", voice="ryan"))
    assert failed.value.status == 502 and not list(tmp_path.glob("speak*")) and card.holder == ""

    with pytest.raises(sound.SoundError, match="Звуки сцен") as missing:  # the engine is here, the part is not
        hub.portal.call(lambda: piece("effect", words="rain", seconds=3))
    assert missing.value.status == 422 and len(hub.asked()) == 2

    async def behind_a_video():  # the Studio films: the wait for the card ends with «Стоп», nothing is started
        cancel = asyncio.Event()
        await card.take("studio", chats=True)
        asyncio.get_running_loop().call_later(0.3, cancel.set)
        try:
            async with service.working(cancel):
                raise AssertionError("the card was the Studio's")
        finally:
            card.give("studio")

    with pytest.raises(sound.SoundError):
        hub.portal.call(behind_a_video)
    assert card.holder == "" and len(hub.asked()) == 2

    # («мелочи» С5) the program says it did well, and its file is no WAV: said in words, as a failure of the engine,
    # nothing of it left - it went on as a piece made, and whoever read its length failed «внутренняя ошибка хаба»
    monkeypatch.delenv("FAKE_AUDIO_FAIL")
    monkeypatch.setenv("FAKE_AUDIO_BAD", "qwen3_tts")
    with pytest.raises(sound.SoundError, match="нечитаемый") as bad:
        hub.portal.call(lambda: piece("speak", text="Речь", voice="ryan"))
    assert bad.value.status == 502 and not list(tmp_path.glob("speak*")) and card.holder == ""
    made = hub.post("/v1/sound/pieces", json={"kind": "voice", "words": "Речь", "voice": "ryan"}).json()["piece"]
    failed = _piece(hub, made["id"], "failed", "done", "cancelled")
    assert failed["status"] == "failed" and "нечитаемый" in failed["error"]  # old: «внутренняя ошибка хаба»
    assert not list(hub.app.state.pieces.media.glob(f"*/{made['id']}*"))


def tone(path, pitch, seconds=1.0, rate=48000):
    """A WAV of one tone, as the engine writes a sound."""
    with wave.open(str(path), "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(rate)
        clip.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * pitch * n / rate)))
                                  for n in range(int(seconds * rate))))  # fmt: skip
    return path


def test_the_listener_says_what_is_heard_in_a_sound_without_the_card(stand, tmp_path, monkeypatch):
    """53.11: the listener is the fourth part of the engine of sound - fetched as the others are, pinned by size
    and sha256. Asked what is heard in a WAV, the program - a real process - answers with its labels, the surest
    first; it works on the processor, so the card is not taken and nothing is unloaded: it answers while the Studio
    holds the card. Not here - said so; «Стоп» kills it at once; a program that fails says why in words."""
    hub = stand  # noqa: F811
    service, card = hub.app.state.sound, hub.app.state.card
    rain, dog = tone(tmp_path / "rain.wav", 1760), tone(tmp_path / "dog.wav", 440)

    async def listen(path, stop_after=None):
        cancel = asyncio.Event()
        if stop_after is not None:
            asyncio.get_running_loop().call_later(stop_after, cancel.set)
        return await service.listen(path, cancel)

    install(hub, "voice")  # the engine is here, the listener is not
    with pytest.raises(sound.SoundError, match="Слушатель") as missing:
        hub.portal.call(lambda: listen(rain))
    assert missing.value.status == 422 and hub.asked() == []

    found = part(hub.get("/v1/sound").json(), "listener")
    assert (found["state"], found["size"], found["licence"]) == ("missing", len(MODELS[LISTENER]), "Apache-2.0")
    install(hub, "listener")
    assert audio_cpp.model_file(service.models, LISTENER).read_bytes() == MODELS[LISTENER]

    async def behind_the_studio():  # the card is the Studio's: the listener does not wait for it
        await card.take("studio", chats=True)
        try:
            return await listen(rain), card.holder
        finally:
            card.give("studio")

    heard, holder = hub.portal.call(behind_the_studio)
    assert heard == [("Rain", 0.64), ("Rain on surface", 0.5)] and holder == "studio"
    assert hub.portal.call(lambda: listen(dog))[0] == ("Dog", 0.82)
    assert FakeDrawSwap.unloaded == []  # the models llama-swap holds stay where they are
    asked = hub.asked()[-1]
    assert (asked["family"], asked["task"], asked["backend"], asked["top"]) == ("ced", "cls", "cpu", "8")
    assert Path(asked["audio"]) == dog and Path(asked["model"]) == audio_cpp.model_file(service.models, LISTENER)

    monkeypatch.setenv("FAKE_AUDIO_SLEEP", "30")
    began = time.monotonic()
    with pytest.raises(sound.SoundError):
        hub.portal.call(lambda: listen(rain, 0.5))
    assert time.monotonic() - began < 10
    monkeypatch.setenv("FAKE_AUDIO_SLEEP", "0")
    monkeypatch.setenv("FAKE_AUDIO_FAIL", "ced")
    with pytest.raises(sound.SoundError, match="failed to read the audio file") as failed:
        hub.portal.call(lambda: listen(rain))
    assert failed.value.status == 502 and card.holder == ""


def test_what_the_listener_heard_is_said_in_the_windows_language_without_a_model():
    """63.2е (DirectorIssues: problem 23, recommendation Ш): with no director's model to name a scene's sound its
    card said the listener's own words - AudioSet's, in English: «Слышно: Rain on surface, Rain». Now the names a
    film meets are in Russian (hub/audioset_ru.json): the two surest, each once; a name the table lacks stays as it
    is, a window in English reads AudioSet's own, and the model's own words - when it answers - stay the words."""
    from common import i18n
    from hub import hearing

    bands = {"level": -20.0, "low": 0.1, "mid": 0.5, "top": 0.3, "air": 0.1}
    rain = [("Rain on surface", 0.6), ("Rain", 0.5), ("Water", 0.3)]
    assert hearing.verdict(rain, bands, None) == {"heard": "дождь по поверхности, дождь", "bad": "", "mark": 3,
                                                  "hum": False, "crackle": False}  # fmt: skip
    assert hearing.verdict([("Groan", 0.5), ("Wail, moan", 0.4)], bands, None)["heard"] == "стон"  # one word, once
    assert hearing.verdict([("Speech", 0.9), ("Zzz of a kind", 0.4)], bands, None)["heard"] == "речь, Zzz of a kind"
    said = {"fits": True, "heard": "шум дождя по крыше", "why": ""}
    assert hearing.verdict(rain, bands, said)["heard"] == "шум дождя по крыше"
    table = hearing.NAMES["ru"]
    assert len(table) > 400 and all(name == name.strip() and name for name in table.values())
    assert set(table) >= hearing.BROAD | hearing.LOW  # what the measure knows by name is named in Russian too
    assert not [name for name in table.values() if not i18n_catalog.RUSSIAN.search(name)]
    # (63.8, the live film) the model named one sound of four in English though told the language: such words are
    # not the card's - the listener's own names are, and why it does not fit is said in the usual words
    foreign = {"fits": False, "heard": "heartbeat, muffled throbbing", "why": "a heartbeat instead of rain"}
    assert hearing.verdict(rain, bands, foreign) == {"heard": "дождь по поверхности, дождь", "mark": 1,
                                                     "hum": False, "crackle": False,
                                                     "bad": "слышно не то, что в описании"}  # fmt: skip
    half = {"fits": False, "heard": "heartbeat", "why": "ждали дождь, слышен стук сердца"}
    assert hearing.verdict(rain, bands, half)["bad"] == "ждали дождь, слышен стук сердца"  # its Russian stays
    before = i18n.language()
    try:
        i18n.set_language("en")
        assert hearing.verdict(rain, bands, None)["heard"] == "Rain on surface, Rain"
        assert hearing.verdict(rain, bands, foreign)["heard"] == "heartbeat, muffled throbbing"
    finally:
        i18n.set_language(before)


def test_waves_and_knocks_heard_surely_are_not_blamed_for_their_highs():
    """64.3 (DirectorIssues, problem 272), the stand's own numbers: good waves and knocks, named by the listener surely,
    were called «глухо» and «гул» for having no highs, and made thrice. The dull rain the measure is for stays a
    fault, and so does music under 1 kHz, however surely it is named."""
    from hub import hearing

    def said(name, sure, mid, air, *more):
        return hearing.fault([(name, sure), *more], {"level": -23.0, "low": 0.0, "mid": mid, "top": air, "air": air})

    wind = ("Wind", 0.49)
    assert said("Ocean", 0.90, 0.32, 0.011, ("Waves, surf", 0.86), wind) == ""
    assert said("Knock", 0.83, 0.035, 0.0) == ""
    assert "глухо" in said("Ocean", 0.40, 0.32, 0.011, wind)  # not sure: measured as any other
    assert "глухо" in said("Rain on surface", 0.54, 0.457, 0.010, ("Rain", 0.35))
    assert "гул" in said("Music", 0.86, 0.029, 0.0)
    # (64.9, the live film) a hum that was asked for is none by mistake; a bad dull rain stays bad whatever was asked
    deep = [("Music", 0.86)], {"level": -23.0, "low": 0.9, "mid": 0.029, "top": 0.0, "air": 0.0}
    assert hearing.fault(*deep, asked="a low, slow drone hum beneath a faint whoosh") == ""
    assert hearing.fault(*deep, asked="a single deep low pulse") == ""
    assert not hearing.hums(*deep, asked="низкий гул") and hearing.hums(*deep, asked="a human steps on gravel")
    silent = hearing.verdict([("Silence", 0.9)], None, None)
    assert silent["bad"] == "тишина" and silent["hum"]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_made_sound_is_judged_as_the_film_has_it_without_the_rumble_under_it(stand, monkeypatch, tmp_path):
    """64.3 (DirectorIssues, problem 238): the model of sound lays a rumble under a quiet sound - most of its energy
    below 100 Hz. The film never had it (`dub` cuts it away), but the listener was given the piece whole, named no rain
    in it, and a good take was made three times and left out. Now it hears what the film has: one take."""
    yes = {"fits": True, "heard": "шум ветра", "why": ""}
    monkeypatch.setenv("FAKE_AUDIO_RUMBLE", "1")
    with filmed(stand, monkeypatch, tmp_path, WIND, "effects", "listener", answers=(yes, yes, yes)) as f:
        one = f.join()
        made = one["scenes"][0]["heard"]["made"]
        assert one["error"] == "" and (made["takes"], made["bad"]) == (1, ""), made  # the old code: 3, «тишина»
        assert "Rain" in json.dumps(f.cloud.asked[-1])  # what the director is told the listener heard


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_sound_that_came_a_hum_twice_is_not_made_by_that_model_again(stand, monkeypatch, tmp_path):
    """64.3в (DirectorIssues, problem 238): a scene's sound that came as a hum was made three times by one model - the
    third as the two before, a quarter of a minute each. Two hums - and the scene goes without it, said on its card;
    two wrong sounds that are no hums are made again as before (the test above this one's neighbours)."""
    no = {"fits": False, "heard": "гул", "why": "просили ветер, а слышен гул"}
    monkeypatch.setenv("FAKE_AUDIO_WRONG", "3")
    monkeypatch.setenv("FAKE_AUDIO_DULL", "3")  # the tone alone, all of it below 1 kHz
    with filmed(stand, monkeypatch, tmp_path, WIND, "effects", "listener", answers=(no, no, no)) as f:
        one = f.join()
        made = one["scenes"][0]["heard"]["made"]
        assert [a["seed"] for a in f.asked("moss_soundeffect")] == ["7", "8"]  # the old code: three
        assert one["error"] == "" and made["out"] and made["takes"] == 2


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_narrator_reads_in_the_tone_chosen_by_a_voice_that_was_taught_it(stand, monkeypatch, tmp_path):
    """64.7 (DirectorIssues, problem 17): the narrator's tone could not be chosen. Now it is the film's: the voice that
    was taught tones is asked by the words it was taught, its piece its own file; «Авто» takes such a voice when it is
    here and names it when it is not; one that was not taught reads its lines as before - and they are not read again.
    The director's lines for a soft narrator, who reads longer, are shorter."""
    from hub import director

    line = TALK["scenes"][0]["say"]
    with filmed(stand, monkeypatch, tmp_path, TALK, "voice", voice="serena") as f:

        def asked(since=0):
            told = [a for a in f.hub.asked()[since:] if a["family"] in ("qwen3_tts", "cosyvoice3")]
            return [(a["family"], a["text"], next((x.split("=", 1)[1] for x in a["args"] if x.startswith("instruct=")),
                                                  "")) for a in told]  # fmt: skip

        f.join()
        assert asked() == [("qwen3_tts", line, "")]
        film = f.client.update_film(f.film, {"voice_tone": "soft"})["film"]  # no voice here was taught it
        assert film["voice_tone"] == "soft" and film["file"] == ""
        assert film["chosen"]["voice"]["better"] == {"model": "cosyvoice3", "why": "читает выбранным тоном"}
        f.join()
        assert len(asked()) == 1 and director.narrated(film, "qwen3-tts-1.7b") == 1.0  # the line read before

        install_one(f.hub, "cosyvoice3")
        film = f.client.update_film(f.film, {"voice_tone": "happy"})["film"]
        assert film["chosen"]["voice"] == {"model": "cosyvoice3", "why": "читает выбранным тоном"}
        f.join()
        film = f.client.update_film(f.film, {"voice_tone": "soft"})["film"]
        soft = f.join()
        words = audio_cpp.MODELS["cosyvoice3"]["tones"]
        assert asked()[1:] == [("cosyvoice3", line, words["happy"]), ("cosyvoice3", line, words["soft"])]
        assert soft["error"] == "" and len(list(f.media.glob(f"*/film-{f.film}-say-*.wav"))) == 1
        assert director.narrated(film, "cosyvoice3") == pytest.approx(1 / 1.35)
        assert f.client.update_film(f.film, {"voice_tone": "shouting"})["film"]["voice_tone"] == ""  # not one of them

    sound_of = {t["id"]: t["name"] for t in stand.get("/v1/sound").json()["tones"]}
    assert sound_of == {"soft": "Мягко", "happy": "Радостно"}


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_line_read_with_a_word_spoilt_is_read_again_and_one_never_clear_is_told(stand, monkeypatch, tmp_path):
    """64.10 (DirectorIssues, problem 280; the user's ear: the sound is distorted «от голоса до звука»): «Гляди ближе»
    was read «К лети ближе» and went into the film - a reading was checked by its pitch and its length alone. Now its
    words are heard too: a spoilt one is read by the next seed; a line whose every reading is spoilt goes in by the
    best of them, and the film says which line to listen to - at the next join too, and not once it is read right."""
    line = TALK["scenes"][0]["say"]
    monkeypatch.setenv("FAKE_AUDIO_SPOILT", "1")
    with filmed(stand, monkeypatch, tmp_path, TALK, "voice", "words", voice="serena") as f:
        seeds = lambda since=0: [a["seed"] for a in f.asked("qwen3_tts", since)]  # noqa: E731
        first = f.join()
        assert seeds() == ["7", "8"] and first["error"] == "" and "said" not in first["scenes"][0]["heard"]
        assert [a["backend"] for a in f.asked("gigaam_asr")] == ["cpu", "cpu"]
        assert not list(f.media.glob("*/*.take*"))

        since = len(f.hub.asked())
        monkeypatch.setenv("FAKE_AUDIO_SPOILT", "99")
        f.client.say_again(f.film, 1)
        told = f.join(first["file"])
        # another reading's seeds: each of them tried, (64.12) and three more, no other reading's, for a hard line
        assert seeds(since) == ["10", "11", "12", "100010", "100011", "100012"]
        assert f"«{line}»" in told["error"] and "«Клети плише»" in told["error"] and told["file"]
        said = told["scenes"][0]["heard"]["said"]
        assert said["heard"] == "Клети плише" and list(f.media.glob(f"*/{said['file']}"))

        since = len(f.hub.asked())
        again = f.join(told["file"])  # nothing is read anew, and it is said still
        assert len(f.hub.asked()) == since and again["error"] == told["error"]

        monkeypatch.setenv("FAKE_AUDIO_SPOILT", "0")
        f.client.say_again(f.film, 1)
        right = f.join(again["file"])
        assert right["error"] == "" and seeds(since) == ["13"]

        monkeypatch.setenv("FAKE_AUDIO_FAIL", "gigaam_asr")  # the recogniser fails: the line is taken as it was read
        since = len(f.hub.asked())
        f.client.say_again(f.film, 1)
        assert f.join(right["file"])["error"] == "" and seeds(since) == ["16"]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_line_its_tone_spoils_is_read_without_the_tone(stand, monkeypatch, tmp_path):
    """64.10 (DirectorIssues, problem 280): asked for a tone, the voice spoils short lines whatever the seed - «Гляди
    ближе» read softly came as «Клети плише» five times of six. Such a line is read in the voice's usual tone."""
    monkeypatch.setenv("FAKE_AUDIO_SPOILT", "tone")
    with filmed(stand, monkeypatch, tmp_path, TALK, "voice", "words", voice="serena") as f:
        install_one(f.hub, "cosyvoice3")
        f.client.update_film(f.film, {"voice_tone": "soft"})
        done = f.join()
        read = [("template_name=instruct" in a["args"], a["seed"]) for a in f.asked("cosyvoice3")]
        assert read == [(True, "7"), (True, "8"), (True, "9"), (False, "7")] and done["error"] == ""


PRICE = {"scenes": [{"mode": "text", "seconds": 4, "words": "Кофе", "prompt": "coffee is poured", "sound": "",
                     "say": "Чашка — 190 рублей."},
                    {"mode": "text", "seconds": 3, "words": "Зал", "prompt": "a hall", "sound": "",
                     "say": "Ждём вас."},
                    {"mode": "text", "seconds": 3, "words": "Улица", "prompt": "a street", "sound": "",
                     "say": ""}]}  # fmt: skip


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_films_narrator_reads_in_the_language_chosen_and_is_heard_in_it(stand, monkeypatch, tmp_path):
    """64.11 (DirectorIssues, problem 283; the user: «наша аудитория не только русские»): the narrator read in the
    language of the idea alone, and its words were checked in Russian alone. Now the film has the narrator's language:
    the lines written are put into it by the director's model - asked once for each language -, the voice is told the
    language and has the figures in words, and what was read is heard by the recogniser of many languages, told the
    language too. The lines before come back with their language; an answer that is no such lines leaves the film as
    it was and says so."""
    from tests.test_director import _until

    german = {"lines": ["Eine Tasse kostet 190 Rubel.", "Wir warten auf Sie."]}
    with filmed(stand, monkeypatch, tmp_path, PRICE, "voice", "words", "words_all", voice="serena",
                answers=(german,)) as f:  # fmt: skip
        read = lambda since=0: [(a["text"], a["language"]) for a in f.asked("qwen3_tts", since)]  # noqa: E731
        first = f.join()
        assert read() == [("Чашка — сто девяносто рублей.", "Russian"), ("Ждём вас.", "Russian")]
        assert first["error"] == "" and len(f.asked("gigaam_asr")) == 2 and not f.asked("qwen3_asr")

        since, says = len(f.hub.asked()), lambda film: [s["say"] for s in film["scenes"]]
        film = f.client.update_film(f.film, {"voice_language": "ru"})["film"]  # what it reads in already
        assert film["status"] == "ready" and film["voice_language"] == "ru" and len(f.cloud.asked) == 1
        film = f.client.update_film(f.film, {"voice_language": "de"})["film"]
        assert film["status"] == "writing" and film["putting"] and film["voice_language"] == "ru"  # with its lines
        film = _until(f.hub, f.film, lambda found: found["status"] == "ready")
        assert film["voice_language"] == "de" and says(film) == [*german["lines"], ""] and film["file"] == ""
        asked = json.dumps(f.cloud.asked[-1]["messages"], ensure_ascii=False)
        assert "Write the 2 lines in German" in asked and "Чашка — 190 рублей." in asked
        done = f.join()
        assert done["error"] == "" and read(since) == [("Eine Tasse kostet einhundertneunzig Rubel.", "German"),
                                                       ("Wir warten auf Sie.", "German")]  # fmt: skip
        heard = f.asked("qwen3_asr")
        assert len(heard) == 2 and all("language=German" in a["args"] and a["backend"] == "cpu" for a in heard)

        since = len(f.hub.asked())
        film = f.client.update_film(f.film, {"voice_language": ""})["film"]  # as the idea is: its lines are kept
        assert film["status"] == "ready" and says(film) == [s["say"] for s in PRICE["scenes"]]
        film = f.client.update_film(f.film, {"voice_language": "de"})["film"]
        assert film["scenes"][0]["say"] == german["lines"][0]
        assert len(f.cloud.asked) == 2 and len(f.hub.asked()) == since

        wrong = json.dumps({"lines": ["Una taza a 19.", "Te esperamos."]})  # another price
        f.cloud.answers.extend(["Вот строки: чашка стоит 190.", wrong])
        f.client.update_film(f.film, {"voice_language": "es"})
        film = _until(f.hub, f.film, lambda found: found["status"] == "ready" and found["error"])
        assert film["error"].startswith("реплики не переведены") and film["voice_language"] == "de"
        assert says(film) == [*german["lines"], ""]
        # a line changed by hand is that line alone: the others were of the one before
        film = f.client.update_scene(f.film, 1, {"say": "Ein Kaffee: 4 €."})["film"]
        assert film["scenes"][0]["say"] == "Ein Kaffee: 4 €."
        assert f.client.update_film(f.film, {"voice_language": "xx"})["film"]["voice_language"] == "de"  # no such one


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_line_spoilt_in_another_language_is_read_again_and_one_nobody_hears_is_taken(stand, monkeypatch, tmp_path):
    """64.11: the check of the words works in the line's own language - told by all the film's lines together, none
    chosen - and a language the recogniser does not know (Hebrew) is taken as it was read, with nothing said."""
    board = {"scenes": [{"mode": "text", "seconds": 3, "words": "Кофе", "prompt": "coffee", "sound": "", "say": line}
                        for line in ("Schau genauer hin.", "Wir warten auf Sie.")]}  # fmt: skip
    monkeypatch.setenv("FAKE_AUDIO_SPOILT", "1")
    with filmed(stand, monkeypatch, tmp_path, board, "voice", "words_all", voice="serena") as f:
        assert f.join()["error"] == ""
        assert sorted(a["seed"] for a in f.asked("qwen3_tts")) == ["7", "7", "8"] and len(f.asked("qwen3_asr")) == 3
        assert {a["language"] for a in f.asked("qwen3_tts")} == {"German"}
    for tongue, heard in (("he", 0), ("de", 1)):
        since = len(stand.asked())
        piece = tmp_path / f"{tongue}.wav"
        text = {"he": "קפה חם", "de": "Guten Morgen"}[tongue]
        asyncio.run(stand.app.state.sound.speak(piece, asyncio.Event(), text=text, voice="ryan", tongue=tongue))
        asked = [a["family"] for a in stand.asked()[since:]]
        assert piece.is_file() and asked.count("qwen3_asr") == heard


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_made_sound_that_crackles_is_smoothed_and_a_fire_is_not(stand, monkeypatch, tmp_path):
    """64.10 (DirectorIssues, problem 281): the engine's poured coffee was a crackle thirty times a second - the
    listener named it «Water», its highs were in place, and the film was joined with it. Now a crackle is measured:
    taken off where what was asked for has none, left where it is the sound itself; one that stays is a fault of the
    take."""
    from hub import ffmpeg, hearing

    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    monkeypatch.setenv("FAKE_AUDIO_CRACKLE", "9")
    install(stand, "effects")
    service = stand.app.state.sound

    async def made(words, name):
        async with service.working(asyncio.Event()):
            return await service.effect(tmp_path / name, asyncio.Event(), words=words, seconds=2.0)

    fire = stand.portal.call(made, "a campfire crackling", "fire.wav")
    pour = stand.portal.call(made, "coffee poured into a cup", "pour.wav")
    assert ffmpeg.crackle(program, fire) > hearing.CRACKLE > 2 * ffmpeg.crackle(program, pour)
    assert ffmpeg.loudness(program, pour) == pytest.approx(ffmpeg.EFFECT_DB, abs=1.0)
    assert not list(tmp_path.glob("*.flat.wav"))

    bands = {"level": -23.0, "low": 0.0, "mid": 0.6, "top": 0.2, "air": 0.1, "crackle": 0.8}
    water, good = [("Water", 0.5), ("Pour", 0.3)], {"fits": True, "heard": "льётся вода", "why": ""}
    wrong = hearing.verdict(water, bands, good, "coffee poured into a cup")
    assert (wrong["bad"], wrong["crackle"], wrong["hum"]) == ("треск", True, False)
    assert hearing.verdict(water, bands | {"crackle": 0.2}, good, "coffee poured")["bad"] == ""
    assert hearing.verdict([("Fire", 0.5)], bands, good, "костёр потрескивает")["bad"] == ""


def test_a_piece_louder_than_the_full_scale_is_brought_down_whole(stand, tmp_path, monkeypatch):
    """64.10 (DirectorIssues, problem 282): asked for a WAV of 16 bits, the engine cut off the peaks of loud music -
    three pieces of eight went past the full scale. It is asked for floating numbers now, and the piece is brought
    down."""
    install(stand, "music")
    service = stand.app.state.sound

    def sound_of(loud):
        monkeypatch.setenv("FAKE_AUDIO_FLOAT", str(loud))

        async def music():
            async with service.working(asyncio.Event()):
                return await service.music(tmp_path / "tune.wav", asyncio.Event(), words="drums", seconds=5.0)

        with wave.open(str(stand.portal.call(music)), "rb") as piece:
            assert (piece.getsampwidth(), piece.getnchannels(), piece.getframerate()) == (2, 2, 48000)
            return struct.unpack(f"<{2 * 48000}h", piece.readframes(48000))[::2]

    for loud, peak in ((1.4, audio_cpp.FULL), (0.5, 0.5)):
        samples = sound_of(loud)
        assert max(samples) / 32767 == pytest.approx(peak, abs=0.01)
        flat = sum(a == b == max(samples) for a, b in itertools.pairwise(samples))
        assert flat < 5, loud  # its tops are round: cut off, each would be a flat of many samples
    asked = [a["args"] for a in stand.asked() if a["family"] == "ace_step"]
    assert all(args[args.index("--out-format") + 1] == "float32" for args in asked)
    not_one = tmp_path / "not.wav"
    not_one.write_bytes(b"no sound at all")
    audio_cpp.settle(not_one)  # whoever reads it says so: `Sound._make`
    assert not_one.read_bytes() == b"no sound at all"
    head = b"RIFF" + struct.pack("<I", 44) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 3, 1, 48000, 192000, 4, 32)
    not_one.write_bytes(head + b"data" + struct.pack("<I8f", 32, 0.1, 0.2, math.nan, 0.1, 0.1, 0.1, 0.1, 0.1))
    with pytest.raises(engines.EngineError):  # a piece with no numbers in it is told, not a fall of the hub
        audio_cpp.settle(not_one)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_the_pieces_of_a_film_are_made_by_one_load_of_their_model(stand, monkeypatch, tmp_path):
    """64.5а (DirectorIssues, recommendation Т32): each line and each sound was a start of the engine of its own, the
    model loaded for it anew - three quarters of a narrator's time. Now the lines are one start, and the scenes' sounds
    one: each asked for by its own words and seed, as it was alone; a line that came in another voice is read again by
    itself. An engine that does not take the list makes them one by one, as before; «Стоп» stops the list."""
    said = [("Дождь идёт.", "rain on a roof"), ("Город спит.", "steps in a puddle"), ("Утро близко.", "")]
    board = {"scenes": [{"mode": "text", "seconds": 3, "words": line, "prompt": f"scene {n}", "say": line,
                         "sound": noise} for n, (line, noise) in enumerate(said, start=1)]}  # fmt: skip
    with filmed(stand, monkeypatch, tmp_path, board, "voice", "effects", voice="serena") as f:
        log = Path(str(os.environ["FAKE_AUDIO_LOG"]) + ".starts")

        def started(since=0):
            return log.read_text("utf-8").split()[since:] if log.is_file() else []

        monkeypatch.setenv("FAKE_AUDIO_HIGH", "1")  # the first line comes in another voice: read again, alone
        before = len(started())
        one = f.join()
        assert one["error"] == "" and started(before) == ["qwen3_tts", "moss_soundeffect", "qwen3_tts"]
        assert [(a["text"], a["seed"]) for a in f.asked("qwen3_tts")] == [
            ("Дождь идёт.", "7"), ("Город спит.", "7"), ("Утро близко.", "7"), ("Дождь идёт.", "8")]  # fmt: skip
        assert [(a["text"], a["seed"]) for a in f.asked("moss_soundeffect")] == [
            ("rain on a roof", "7"), ("steps in a puddle", "7")]  # fmt: skip
        assert len(list(f.media.glob(f"*/film-{f.film}-say-*.wav"))) == 3

        # an engine that fails at the list: the pieces are made all the same
        monkeypatch.setenv("FAKE_AUDIO_NO_LIST", "1")
        for n, line in ((1, "Дождь кончился."), (2, "Город проснулся.")):
            f.client.update_scene(f.film, n, {"say": line})
        before = len(started())
        two = f.join(one["file"])
        assert two["error"] == "" and started(before) == ["qwen3_tts"] * 3  # the list, and each by itself
        monkeypatch.delenv("FAKE_AUDIO_NO_LIST")

        # the engine's own words, asked as the film asks: a list stopped leaves nothing, and a piece made is taken once
        service = f.hub.app.state.sound
        monkeypatch.setenv("FAKE_AUDIO_SLEEP", "30")

        async def stopped():
            cancel = asyncio.Event()
            asyncio.get_running_loop().call_later(0.5, cancel.set)
            asks = [service.line(text=t, voice="serena") for t in ("Раз.", "Два.")]
            async with service.working(cancel), service.ahead(asks, cancel):
                raise AssertionError("made")

        began = time.monotonic()
        with pytest.raises(sound.SoundError, match="остановлено"):
            f.hub.portal.call(stopped)
        assert time.monotonic() - began < 10 and service._ahead == {} and f.card.holder == ""


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_how_long_a_film_is_going_to_take_is_told_by_this_computers_own_measures(stand, monkeypatch, tmp_path):
    """64.5б (DirectorIssues, recommendation Т33): nothing was said before «Снять всё» and «Собрать ролик» of how long
    they take. Now the hub measures as it works - a piece of sound by its model (a real process), what a shooting and a
    joining take besides - and says it of the film as it stands: the scenes not filmed, by what its own video model
    took here; once more each where the look may ask for it; the pieces not made yet. Not measured here - None, not a
    guess."""
    from hub import paces

    with filmed(stand, monkeypatch, tmp_path, WIND, "voice", "effects", voice="serena") as f:
        db = f.hub.app.state.db

        def wait():
            return f.client.film_wait(f.film)["wait"]

        def measured(*kinds):
            db.call(lambda conn: conn.execute("DELETE FROM paces"))
            for what, seconds in kinds:
                db.call(lambda conn, w=what, s=seconds: paces.note(conn, w, s))

        assert db.call(lambda conn: paces.usual(conn, "shoot:")) > 0  # nobody looked: the shooting had no look in it
        assert wait() == {"shoot": None, "join": None}  # all is filmed; no piece was ever made here
        f.join()
        for model in (audio_cpp.first_of("voice"), audio_cpp.first_of("effects")):
            assert db.call(lambda conn, m=model: paces.usual(conn, f"sound:{m}")) > 0, model
        usual = db.call(lambda conn: paces.usual(conn, "join"))
        assert wait()["join"] == pytest.approx([usual, usual], abs=0.1)  # all made

        # the same film with figures one can count: a scene took a minute and 10 s besides, a line 8 s, a sound 15 s
        db.call(lambda conn: conn.execute("UPDATE visual_jobs SET seconds = 60"))
        sounds = (("sound:" + audio_cpp.first_of("voice"), 8.0), ("sound:" + audio_cpp.first_of("effects"), 15.0))
        measured(("shoot:", 10.0), *sounds, ("join", 5.0))
        assert wait() == {"shoot": None, "join": [5.0, 5.0]}
        f.client.update_scene(f.film, 2, {"say": "Чай уже готов."})  # its line is read anew, its clip stays
        assert wait() == {"shoot": None, "join": [13.0, 13.0]}
        f.client.update_scene(f.film, 1, {"sound_words": "a gust of wind"})
        assert wait() == {"shoot": [70.0, 70.0], "join": [28.0, 28.0]}
        # (64.9, the live film: 147 s promised, 222 taken) the listener is here: the sound may be made three times, and
        # a joining that hears takes longer - measured apart from one that does not
        install(f.hub, "listener")
        assert wait()["join"] is None
        db.call(lambda conn: paces.note(conn, "join+heard", 40.0))
        assert wait()["join"] == [40.0 + 8 + 15, 40.0 + 8 + 15 * 3]
        f.client.update_film(f.film, {"checks": True})  # the director looks: two scenes more at most (`RETAKES`)
        assert wait()["shoot"] is None  # (64.9) how long this model looks is not measured: nothing is promised
        measured(("shoot:studio-cloud/eye", 20.0), *sounds)
        assert wait()["shoot"] == [80.0, 240.0]
        f.client.update_film(f.film, {"retakes": False})
        assert wait()["shoot"] == [80.0, 80.0]
        measured(*sounds)
        assert wait()["join"] is None  # what a joining takes besides was not measured
        for n in range(paces.LATEST + 5):  # the last of a kind are kept
            db.call(lambda conn, s=n: paces.note(conn, "join", 100.0 + s))
        kept = db.call(lambda conn: [r[0] for r in conn.execute("SELECT seconds FROM paces WHERE what = 'join'")])
        assert len(kept) == paces.LATEST and min(kept) == 105.0


def test_the_listener_is_not_removed_while_it_listens(stand, tmp_path, monkeypatch):
    """«Доделки» П9: the listener works without the engine's holder (`working`) - it needs no card -, and «Удалить»
    of a part was refused only while the engine was held or a piece waited for the part: while a film's join listened
    to its sounds, the listener's model went from under it. Now it is refused in the same words while one listens,
    and removed once the listening is over."""
    hub = stand  # noqa: F811
    service = hub.app.state.sound
    rain = tone(tmp_path / "rain.wav", 1760)
    install(hub, "listener")
    monkeypatch.setenv("FAKE_AUDIO_SLEEP", "30")  # the program listens until it is stopped
    stop = asyncio.Event()
    listening = hub.portal.start_task_soon(lambda: service.listen(rain, stop))
    deadline = time.monotonic() + 20
    while not any(a.get("task") == "cls" for a in hub.asked()) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert any(a.get("task") == "cls" for a in hub.asked()), "the listener did not begin"
    try:
        refused = hub.delete("/v1/sound/parts/listener")
        assert refused.status_code == 409, refused.text  # the old code: 200, the model gone from under the program
        assert "звук сейчас делается" in refused.json()["detail"]
        assert audio_cpp.model_file(service.models, LISTENER).is_file()
    finally:
        hub.portal.call(stop.set)
        with pytest.raises(sound.SoundError):
            listening.result(20)
    removed = hub.delete("/v1/sound/parts/listener")
    assert removed.status_code == 200 and part(removed.json(), "listener")["state"] == "missing"


def test_a_part_broken_on_the_way_stopped_and_removed(stand):
    """53.2: a model that comes with another sha256 is not kept and says so; a download stopped keeps what came and
    goes on from there; «Удалить» takes the model's file away, the engine stays."""
    hub = stand  # noqa: F811
    service = hub.app.state.sound
    FakeSources.corrupt = {EFFECTS}
    hub.post("/v1/sound/parts/effects")
    broken = wait_part(hub, "effects", "missing")
    assert "sha256" in broken["error"] and not audio_cpp.model_file(service.models, EFFECTS).exists()
    assert hub.get("/v1/sound").json()["engine"]["ready"]  # the engine came whole

    FakeSources.corrupt, FakeSources.slow = set(), 0.2
    hub.post("/v1/sound/parts/effects")
    deadline = time.monotonic() + 10
    while part(hub.get("/v1/sound").json(), "effects")["got"] == 0 and time.monotonic() < deadline:
        time.sleep(0.05)
    stopped = part(hub.post("/v1/sound/parts/effects/stop").json(), "effects")
    left = audio_cpp.model_file(service.models, EFFECTS)
    assert stopped["state"] == "missing" and stopped["error"] == ""
    assert 0 < left.with_name(left.name + ".part").stat().st_size < len(MODELS[EFFECTS])

    FakeSources.slow, FakeSources.asked = 0.0, []
    install(hub, "effects")
    assert left.read_bytes() == MODELS[EFFECTS]
    removed = hub.delete("/v1/sound/parts/effects").json()
    assert part(removed, "effects")["state"] == "missing" and removed["engine"]["ready"] and not left.exists()


def test_the_stop_of_a_part_that_waits_for_the_engine_answers_at_once(stand):
    """The Studio's audit, Б8: the engine of sound is one for all its parts and is fetched by one of them at a time.
    A second part asked for meanwhile waited for the first's archive - and so did its «Стоп»: the button stood, the
    answer came when the engine had come (and «Удалить» and the hub's end waited with it). Now a part that waits
    for the engine looks at its own stop."""
    hub = stand  # noqa: F811
    FakeSources.late = 3.0  # the engine comes slowly
    assert hub.post("/v1/sound/parts/voice").status_code == 200
    deadline = time.monotonic() + 10
    while not [p for p in FakeSources.asked if p.startswith("/download/")]:
        assert time.monotonic() < deadline, "the engine was not asked for"
        time.sleep(0.02)
    assert hub.post("/v1/sound/parts/music").status_code == 200  # behind «voice»: waits for the engine
    time.sleep(0.2)
    began = time.monotonic()
    stopped = part(hub.post("/v1/sound/parts/music/stop").json(), "music")
    assert time.monotonic() - began < 1.5  # the old code: when the engine's archives had come
    assert (stopped["state"], stopped["error"]) == ("missing", "")
    assert part(hub.get("/v1/sound").json(), "voice")["state"] == "loading"  # the other goes on
    FakeSources.late = 0.0
    assert wait_part(hub, "voice", "ready", "missing")["state"] == "ready"
    assert not [p for p in FakeSources.asked if p.endswith(audio_cpp.MODELS[MUSIC]["path"])]


def test_download_pressed_twice_at_once_is_one_download(stand):
    """The Studio's audit, Б19 (two «Скачать»): whether a part is being fetched was looked at before the disk was
    asked for its room - two requests in the same instant both saw «not fetched» and both began: two downloads
    wrote one file, and «Стоп» reached only the second. Now it is looked at again right before the download is
    begun."""
    hub = stand  # noqa: F811
    service = hub.app.state.sound

    async def twice():
        return await asyncio.gather(service.install("effects"), service.install("effects"))

    hub.portal.call(twice)
    assert wait_part(hub, "effects", "ready", "missing")["state"] == "ready"
    asked = [p for p in FakeSources.asked if p.endswith(audio_cpp.MODELS[EFFECTS]["path"])]
    assert len(asked) == 1, asked  # the old code: 2
    assert audio_cpp.model_file(service.models, EFFECTS).read_bytes() == MODELS[EFFECTS]


BOARD = {"scenes": [
    {"mode": "text", "seconds": 3, "words": "Дождь", "prompt": "rain falls on a street", "sound": "rain on a roof",
     "say": " Дождь не  страшен. "},
    {"mode": "text", "seconds": 3, "words": "Прохожий", "prompt": "a man walks by", "sound": "", "say": ""},
    {"mode": "text", "seconds": 3, "words": "Гром", "prompt": "lightning over the roofs", "sound": "thunder",
     "say": "Наш дождевик не промокает."}],
    "music": " calm piano,  slow "}  # fmt: skip
SILENT = {"engine": "sd", "set": "film", "kind": "video", "tier": "video", "size": 768, "modes": ["text"],
          "flags": ["--cfg-scale", "1", "--steps", "8"],
          "clip": {"fps": 24, "step": 8, "grid": 32, "sizes": {"wide": [768, 512], "tall": [512, 768],
                                                               "square": [640, 640]}}}  # fmt: skip


@contextlib.contextmanager
def filmed(stand, monkeypatch, tmp_path, board, *parts, answers=(), **spec):
    """(Stage 63.2) A film on the stand, ready to be joined: `board`'s scenes written by the stand's cloud director
    and shot by a video model that films no sound (each scene a silent WebP of 73 frames - 3 s), the parts of sound
    named installed; a real ffmpeg. `answers` - what the director's model says after the storyboard, in turn. The
    stand as a namespace: client, film, cloud, program, media, `join()` - «Собрать ролик» waited for, `asked(family)`
    - what the engine of sound was asked for."""
    from app.hub_client import HubClient
    from hub import ffmpeg
    from hub.gateway.openai_compat import OpenAICompatProvider
    from tests.test_autonomous import use
    from tests.test_director import _until
    from tests.test_ffmpeg import _solid, animated_webp
    from tests.test_judge import SeeingCloud, roles
    from tests.test_visual import _install

    hub = stand  # noqa: F811
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    model = tmp_path / "film.gguf"
    model.write_bytes(b"x")
    _install(hub, "film", SILENT, [{"role": "diffusion-model", "repo": "test/Film-GGUF", "path": model.name,
                                    "size": 1, "at": str(model)}])  # fmt: skip
    FakeDrawSwap.filmed = animated_webp([_solid((20, 40, 30 + 3 * k)) for k in range(73)], 64, 64)
    said = [a if isinstance(a, str) or a is None else json.dumps(a, ensure_ascii=False) for a in (board, *answers)]
    cloud = SeeingCloud(said)
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        install(hub, *parts)
        seconds = 3 * len(board["scenes"])
        film_id = client.new_film({"idea": "Дождь", "seconds": seconds, "checks": False} | spec)["film"]["id"]
        client.write_film(film_id)
        _until(hub, film_id, lambda f: f["status"] == "ready")
        client.shoot_film(film_id)
        _until(hub, film_id, lambda f: f["status"] == "ready" and all(s["status"] == "done" for s in f["scenes"]))

        def join(before=""):
            client.join_film(film_id)
            return _until(hub, film_id, lambda f: f["status"] == "ready" and (
                (f["file"] and f["file"] != before) or f["error"]))  # fmt: skip

        def asked(family, since=0):
            return [a for a in hub.asked()[since:] if a["family"] == family]

        yield types.SimpleNamespace(hub=hub, client=client, film=film_id, cloud=cloud, program=program, join=join,
                                    media=hub.app.state.visual.media, asked=asked, card=hub.app.state.card)  # fmt: skip
    finally:
        cloud.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_film_gets_its_narrator_music_and_silent_scenes_sounds_when_it_is_joined(stand, monkeypatch, tmp_path):
    """53.3-53.5: a film with a narrator and made music - the director is asked each scene's line and what music,
    and its answer kept; joined, the film gets the lines read by the film's voice (each at its scene), the music,
    and the sounds of the scenes filmed without sound - made by the engine (a real process), the card held, and
    mixed by a real ffmpeg. A piece made is not made twice; another line - that line alone is made anew, the clip
    stays; the user's own music takes the made one's place; «Стоп» while the pieces are made stops at once; a part
    that is not here is said before anything begins."""
    from app.hub_client import HubClient, HubError
    from hub import director, ffmpeg
    from hub.gateway.openai_compat import OpenAICompatProvider
    from tests.test_autonomous import use
    from tests.test_director import _until
    from tests.test_ffmpeg import _band, _said, _solid, _tone, animated_webp
    from tests.test_judge import SeeingCloud, roles
    from tests.test_visual import _install

    hub = stand  # noqa: F811
    asks = {"sound": True, "say": True, "music": True}
    system, _prompt, form = director.question("Дождевик", 9, "wide", ["text"], False, **asks)
    assert '"say": "..."' in form and '"music": "..."' in form and "narrator's line" in system
    assert "33 characters" in system and '"music": English' in system
    # 64.7 (problem 216): a narrator asked to read slower gets shorter lines, a quick one longer; (275) the idea's
    # figures stay figures for a voice that reads them right, and are written out whole for another
    assert "whole - 21:45" in system and "in figures" not in system
    slow, _prompt, _form = director.question("Дождевик", 9, "wide", ["text"], False, **asks, pace=0.8, figures=True)
    assert "at most 8 characters" in slow and "24 characters" in slow
    assert "in figures, exactly as the idea does" in slow and "whole - 21:45" not in slow
    quick, _prompt, _form = director.question("Дождевик", 9, "wide", ["text"], False, **asks, pace=1.25)
    assert "at most 13 characters" in quick
    system, _prompt, form = director.question("Дождевик", 9, "wide", ["text"], False)
    assert '"say"' not in form and '"music"' not in form and "narrator" not in system
    clip = {"fps": 24, "step": 8}
    read = director.reader(clip=clip, modes=["text"], photo=False, seconds=9, **asks)(json.dumps(BOARD))
    assert [s["say"] for s in read["scenes"]] == ["Дождь не страшен.", "", "Наш дождевик не промокает."]
    assert read["music_words"] == "calm piano, slow"
    plain = director.reader(clip=clip, modes=["text"], photo=False, seconds=9)(json.dumps(BOARD))
    assert [s["say"] for s in plain["scenes"]] == ["", "", ""] and plain["music_words"] == ""

    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    model = tmp_path / "film.gguf"
    model.write_bytes(b"x")
    _install(hub, "film", SILENT, [{"role": "diffusion-model", "repo": "test/Film-GGUF", "path": model.name,
                                    "size": 1, "at": str(model)}])  # a video model that films no sound  # fmt: skip
    # the engine's clip of a scene: a silent WebP of 73 frames - 3 s
    FakeDrawSwap.filmed = animated_webp([_solid((20, 40, 30 + 3 * k)) for k in range(73)], 64, 64)
    install(hub, "voice", "effects")
    cloud = SeeingCloud([json.dumps(BOARD, ensure_ascii=False)] * 2)
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        media, card = hub.app.state.visual.media, hub.app.state.card
        with pytest.raises(HubError, match="нет такого голоса"):
            client.new_film({"idea": "Дождевик", "seconds": 9, "voice": "caruso"})
        made = client.new_film({"idea": "Дождевик", "seconds": 9, "checks": False, "voice": "serena",
                                "music": "made"})["film"]  # fmt: skip
        film_id = made["id"]
        assert (made["voice"], made["music"], made["music_words"]) == ("serena", "made", "")
        client.write_film(film_id)
        written = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert [s["say"] for s in written["scenes"]] == ["Дождь не страшен.", "", "Наш дождевик не промокает."]
        assert [s["sound_words"] for s in written["scenes"]] == ["rain on a roof", "", "thunder"]  # the engine's part
        assert written["music_words"] == "calm piano, slow"
        asked = json.dumps(cloud.asked[0]["messages"][0])
        assert "narrator" in asked and "music" in asked

        client.shoot_film(film_id)
        _until(hub, film_id, lambda f: f["status"] == "ready" and all(s["status"] == "done" for s in f["scenes"]))
        with pytest.raises(HubError, match="Музыка"):  # the music's part is not here: said before anything begins
            client.join_film(film_id)
        assert hub.asked() == [] and client.film(film_id)["film"]["status"] == "ready"
        install(hub, "music")

        client.join_film(film_id)
        joined = _until(hub, film_id, lambda f: f["status"] == "ready" and f["file"])
        assert joined["error"] == "" and card.holder == "" and card.free.is_set()
        made = hub.asked()
        assert sorted((a["family"], a["text"]) for a in made if a["family"] != "ace_step") == [
            ("moss_soundeffect", "rain on a roof"), ("moss_soundeffect", "thunder"),
            ("qwen3_tts", "Дождь не страшен."), ("qwen3_tts", "Наш дождевик не промокает.")]  # fmt: skip
        assert {a["voice"] for a in made if a["family"] == "qwen3_tts"} == {"serena"}
        tune = next(a for a in made if a["family"] == "ace_step")
        # (63.8) the film is 9.1 s long: its music is asked longer and cut to it - the engine's ends by itself
        assert tune["text"].startswith("calm piano, slow") and tune["seconds"] == pytest.approx(9.1 * 1.6, abs=0.1)
        assert [a["seconds"] for a in made if a["family"] == "moss_soundeffect"] == [pytest.approx(3.0, abs=0.1)] * 2
        film = media / joined["file"]
        assert "Audio: aac" in _said(program, "-i", str(film))
        # the voice's pitch where its two lines are: at the first scene's beginning and the third's (6.08 s)
        assert _band(program, film, 220, 0.3, 1.0) > -30 and _band(program, film, 220, 6.5, 1.5) > -30
        assert _band(program, film, 220, 3.5, 2.0) < -42
        alone = _band(program, film, 660, 3.5, 2.0)  # the music, alone in the second scene - and lower under a line
        assert alone > -40 and _band(program, film, 660, 6.5, 1.5) < alone - 5
        # a silent scene's own sound: the first scene's, none in the second - it has no «what is heard»
        assert _band(program, film, 1760, 2.0, 0.9) > -45 and _band(program, film, 1760, 3.5, 2.0) < -50
        pieces = sorted(p.name.split("-")[2] for p in media.glob(f"*/film-{film_id}-*.wav"))
        assert pieces == ["fx", "fx", "music", "say", "say"] and not list(media.glob("*/*.cut.mp4"))

        client.join_film(film_id)  # joined again: no piece is made twice
        _until(hub, film_id, lambda f: f["status"] == "ready" and f["file"] and f["file"] != joined["file"])
        assert len(hub.asked()) == len(made) and not (media / joined["file"]).exists()

        long = ("Наш дождевик не промокает даже в самую сильную грозу, это проверено годами, тысячами прохожих и всеми "
                "дождями этого города.")  # fmt: skip
        edited = client.update_scene(film_id, 3, {"say": long})["film"]
        assert edited["file"] == "" and [s["status"] for s in edited["scenes"]] == ["done"] * 3  # the clip stays
        client.join_film(film_id)
        late = _until(hub, film_id, lambda f: f["status"] == "ready" and f["file"])
        assert [(a["family"], a["text"]) for a in hub.asked()[len(made) :]] == [("qwen3_tts", long)]
        assert "диктор не уместился" in late["error"]  # 10 s of speech in a film of 9 (64.11б: one of 6 begins earlier)
        # (64.11) a line the film would cut by a word is read a little faster, all the lines at one pace; what was
        # read is kept: joined again, nothing is read anew
        readings = lambda: sorted(media.glob(f"*/film-{film_id}-say-*.wav"))  # noqa: E731
        client.update_scene(film_id, 3, {"say": "Наш дождевик не промокает даже и в самую сильную из гроз."})
        for _again in range(2):
            client.join_film(film_id)
            was = ("", None, late["file"])
            fits = _until(hub, film_id, lambda f, was=was: f["status"] == "ready" and f["file"] not in was)
            assert "не уместился" not in fits["error"] and len(hub.asked()) == len(made) + 2
            lasts = sorted(sound.seconds_of(path) for path in readings())
            assert len(lasts) == 4 and lasts[3] == pytest.approx(57 / 12, abs=0.02)
            hurry = lasts[3] / lasts[2]
            assert hurry == pytest.approx(lasts[1] / lasts[0], abs=0.02) and 1.02 < hurry < 1.13
            late = fits
        # (64.9, the live film) three lines of 2.3, 3.7 and 2.4 s in scenes of 4, 3 and 2: the last was cut by 1.4 s,
        # while there was silence before it - the lines are said earlier now; a mouth in the frame keeps its line
        starts, longs = [0.0, 4.0, 7.0], [2.32, 3.68, 2.36]
        begins, over = director.laid(starts, longs, 9.0)
        assert over < 0.05 and begins == pytest.approx([0.15, 2.72, 6.65], abs=0.02)
        assert director.laid(starts, longs, 9.0, {2})[1] == pytest.approx(1.44, abs=0.01)
        assert director.laid(starts, longs, 20.0) == (pytest.approx([0.15, 4.15, 8.08]), 0.0)
        begins, over = director.laid([0.0, 3.0], [2.0, 9.0], 6.0)  # no room for it anyhow: as early as it may be
        assert begins == pytest.approx([0.15, 2.4], abs=0.01) and over == pytest.approx(5.4, abs=0.01)
        assert director.laid([], [], 5.0) == ([], 0.0)
        assert len(readings()) == 4  # two lines, each as it was read and faster: the lines before are gone

        own = _tone(program, tmp_path / "own.wav", 330, 4.0)
        with pytest.raises(HubError):
            client.update_film(film_id, {"music_path": str(tmp_path / "missing.mp3")})
        with pytest.raises(HubError):
            client.update_film(film_id, {"music_path": str(model)})  # not a sound file
        # («мелочи» С4) the copy was made first, the checks after: refused, it stayed - nobody's, kept with the film
        with pytest.raises(HubError, match="идея"):
            client.update_film(film_id, {"music_path": str(own), "idea": ""})
        assert not list(media.glob(f"*/film-{film_id}-own-*"))
        if sys.platform == "win32":  # a file the copy cannot read (a player holds it): words, and no half of it
            import msvcrt

            with open(own, "rb+") as held:
                msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1000)
                try:
                    with pytest.raises(HubError, match="не скопирован"):  # the old code: the hub's 500
                        client.update_film(film_id, {"music_path": str(own)})
                finally:
                    held.seek(0)
                    msvcrt.locking(held.fileno(), msvcrt.LK_UNLCK, 1000)
            assert not list(media.glob(f"*/film-{film_id}-own-*"))
        mine = client.update_film(film_id, {"music_path": str(own)})["film"]
        assert mine["music"] == "file" and (media / mine["music_file"]).read_bytes() == own.read_bytes()
        assert mine["file"] == ""
        before = len(hub.asked())
        client.join_film(film_id)
        with_own = _until(hub, film_id, lambda f: f["status"] == "ready" and f["file"])
        assert len(hub.asked()) == before  # nothing to make: the lines are here, the music is the user's
        assert _band(program, media / with_own["file"], 330, 3.5, 2.0) > -40
        assert not list(media.glob(f"*/film-{film_id}-music-*.wav"))  # the made music is not the film's any more

        monkeypatch.setenv("FAKE_AUDIO_SLEEP", "30")
        client.update_scene(film_id, 1, {"say": "Совсем другая строка."})
        began = client.join_film(film_id)["film"]
        assert began["status"] == "joining"
        deadline = time.monotonic() + 10
        while len(hub.asked()) == before and time.monotonic() < deadline:
            time.sleep(0.05)
        started = time.monotonic()
        stopped = client.stop_film(film_id)["film"]
        assert time.monotonic() - started < 10
        assert (stopped["status"], stopped["error"], stopped["file"]) == ("ready", "", "")
        assert card.holder == "" and not list(media.glob("*/*.cut.mp4")) and not list(media.glob("*/*.part.wav"))

        monkeypatch.setenv("FAKE_AUDIO_SLEEP", "0")
        off = client.update_film(film_id, {"voice": "", "music": "", "sound": False})["film"]
        assert (off["voice"], off["music"]) == ("", "")
        before = len(hub.asked())
        client.join_film(film_id)  # nothing added: the film as its scenes are - silent, as before the stage
        bare = _until(hub, film_id, lambda f: f["status"] == "ready" and f["file"])
        assert len(hub.asked()) == before and "Audio:" not in _said(program, "-i", str(media / bare["file"]))
        # («мелочи» С5) the pieces of its sound are nobody's now: only a join with added sound took them away
        assert not [p.name for kind in ("say", "fx", "music") for p in media.glob(f"*/film-{film_id}-{kind}-*.wav")]

        # (53.6) the music's description the user wrote stays: the director is asked for it only while there is none
        client.update_film(film_id, {"music": "made", "music_words": "slow jazz"})
        client.write_film(film_id)
        again = _until(hub, film_id, lambda f: f["status"] == "ready" and not f["file"])
        assert again["music_words"] == "slow jazz" and len(cloud.asked) == 2
        assert "one sentence: the genre" in asked and "one sentence: the genre" not in json.dumps(cloud.asked[1])
    finally:
        cloud.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_films_sound_is_made_by_the_models_chosen_for_it(stand, monkeypatch, tmp_path):
    """64.1: the narrator's voice, the music and the scenes' sounds of a film are each made by the model the person
    chose, or by the one «Авто» took for this film - the same at the next join, whatever is put on the computer
    since. Another model: the joined file is forgotten, the scenes stay, and that part's pieces alone are made anew;
    the model's name is in the piece's, but the first of a part's - a film joined before keeps its pieces. A model
    chosen and not here is refused in words before anything begins. Before: the file of a piece did not say what had
    made it - another model, and the film would have got the old sound."""
    from app.hub_client import HubError

    with filmed(stand, monkeypatch, tmp_path, BOARD, "voice", "music", "effects", voice="ryan",
                music="made", music_words="calm piano") as s:  # fmt: skip
        hub, client, film_id = s.hub, s.client, s.film
        one = s.join()
        assert one["error"] == "" and one["file"], one["error"]
        assert {p: one["chosen"][p]["model"] for p in ("voice", "music", "effects")} == {
            "voice": VOICE, "music": MUSIC, "effects": EFFECTS}  # fmt: skip
        assert {p: one[f"{p}_model"] for p in ("voice", "music", "effects")} == dict.fromkeys(
            ("voice", "music", "effects"), "")  # fmt: skip
        # the first model's line is named as it was before there was a choice
        key = hashlib.sha256(repr(("clip", "ryan", "Дождь не страшен.")).encode()).hexdigest()[:10]
        assert list(s.media.glob(f"*/film-{film_id}-say-{key}.wav"))

        with pytest.raises(HubError, match="нет такой модели звука"):
            client.update_film(film_id, {"voice_model": MUSIC})
        same = client.update_film(film_id, {"voice_model": VOICE})["film"]  # the one «Авто» took, by its name
        assert same["file"] == one["file"] and same["voice_model"] == VOICE
        other = client.update_film(film_id, {"voice_model": "voxcpm2"})["film"]
        assert other["file"] == "" and [x["status"] for x in other["scenes"]] == ["done"] * 3
        with pytest.raises(HubError, match=r"VoxCPM2.*не установлена"):
            client.join_film(film_id)

        install_one(hub, "voxcpm2")
        since = len(hub.asked())
        two = s.join()
        assert two["error"] == "" and two["file"]
        assert [a["family"] for a in hub.asked()[since:]] == ["voxcpm2"] * 2  # the lines alone, anew

        client.update_film(film_id, {"voice_model": ""})  # «Авто» again: the model it took, though both are here
        since = len(hub.asked())
        three = s.join()
        assert three["error"] == "" and {a["family"] for a in hub.asked()[since:]} == {"qwen3_tts"}

        install_one(hub, "ace-step-1.5-base")
        client.update_film(film_id, {"music_model": "ace-step-1.5-base"})
        since = len(hub.asked())
        assert s.join()["error"] == ""
        made = hub.asked()[since:]
        assert {a["family"] for a in made} == {"ace_step"} and all("shift=3.0" in a["args"] for a in made)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_two_scenes_with_the_same_sound_each_get_their_own(stand, monkeypatch, tmp_path):
    """The Studio's audit, Б1: a scene's made sound was named by its words and its length alone. Two scenes of one
    length with the same «что слышно» («rain» and «rain») had one file between them: it was made twice into one
    place, the first scene took it, the second found nothing - and the joining ended «внутренняя ошибка хаба», the
    film not joined. Now the scene's number is in the name: each has its own."""
    from app.hub_client import HubClient
    from hub import ffmpeg
    from hub.gateway.openai_compat import OpenAICompatProvider
    from tests.test_autonomous import use
    from tests.test_director import _until
    from tests.test_ffmpeg import _band, _solid, animated_webp
    from tests.test_judge import SeeingCloud, roles
    from tests.test_visual import _install

    hub = stand  # noqa: F811
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    model = tmp_path / "film.gguf"
    model.write_bytes(b"x")
    _install(hub, "film", SILENT, [{"role": "diffusion-model", "repo": "test/Film-GGUF", "path": model.name,
                                    "size": 1, "at": str(model)}])  # fmt: skip
    FakeDrawSwap.filmed = animated_webp([_solid((20, 40, 30 + 3 * k)) for k in range(73)], 64, 64)
    board = {
        "scenes": [
            {"mode": "text", "seconds": 3, "words": "Дождь", "prompt": "rain falls", "sound": "rain", "say": "Дождь."},
            {"mode": "text", "seconds": 3, "words": "Крыша", "prompt": "a roof", "sound": "rain", "say": "Дождь."},
        ]
    }
    cloud = SeeingCloud([json.dumps(board, ensure_ascii=False)])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        media = hub.app.state.visual.media
        film_id = client.new_film({"idea": "Дождь", "seconds": 6, "checks": False, "voice": "serena"})["film"]["id"]
        install(hub, "effects", "voice")
        client.write_film(film_id)
        _until(hub, film_id, lambda f: f["status"] == "ready")
        client.shoot_film(film_id)
        _until(hub, film_id, lambda f: f["status"] == "ready" and all(s["status"] == "done" for s in f["scenes"]))
        client.join_film(film_id)
        joined = _until(hub, film_id, lambda f: f["status"] == "ready" and (f["file"] or f["error"]))
        assert joined["error"] == "" and joined["file"]  # the old code: «внутренняя ошибка хаба», no film
        assert len(list(media.glob(f"*/film-{film_id}-fx-*.wav"))) == 2 and not list(media.glob("*/*.take*"))
        # (64.5а) the same words, length and seed are the same sound: made once, each scene has its own file of it
        assert [a["text"] for a in hub.asked() if a["family"] == "moss_soundeffect"] == ["rain"]
        # («мелочи» С6) one line of two scenes is one file of the narrator's: read once, not twice into one place
        assert [a["text"] for a in hub.asked() if a["family"] == "qwen3_tts"] == ["Дождь."]
        film = media / joined["file"]
        assert _band(program, film, 1760, 0.5, 2.0) > -45 and _band(program, film, 1760, 3.5, 2.0) > -45
        assert _band(program, film, 220, 0.2, 0.4) > -40 and _band(program, film, 220, 3.2, 0.4) > -40  # said twice
        before = len(hub.asked())
        client.join_film(film_id)  # joined again: neither is made twice
        _until(hub, film_id, lambda f: f["status"] == "ready" and f["file"] and f["file"] != joined["file"])
        assert len(hub.asked()) == before
    finally:
        cloud.close()


RAIN = {"scenes": [{"mode": "text", "seconds": 3, "words": "Дождь", "prompt": "rain falls", "sound": "rain"},
                   {"mode": "text", "seconds": 3, "words": "Крыша", "prompt": "a roof", "sound": ""}],
        "music": "calm piano"}  # fmt: skip


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_films_music_and_scene_sounds_are_made_louder_or_quieter_by_the_mix_alone(stand, monkeypatch, tmp_path):
    """63.2а (DirectorIssues: problem 20, recommendation У): the film's music and its scenes' sounds stood at levels
    written into the program - the music could not be made louder or quieter. Now the film has two levels, in dB
    from the usual: another one forgets the joined file alone - the pieces made stay, and the next «Собрать ролик»
    only mixes them anew (a real engine's stand-in is not asked again), each kind louder or quieter by as much."""
    from app.hub_client import HubError
    from tests.test_ffmpeg import _band

    with filmed(stand, monkeypatch, tmp_path, RAIN, "music", "effects", music="made") as f:
        first = f.join()
        assert first["error"] == "" and first["file"]
        film = f.media / first["file"]
        music, rain = _band(f.program, film, 660, 1.0, 2.0), _band(f.program, film, 1760, 0.5, 2.0)
        assert music > -45 and rain > -45
        made, pieces = len(f.hub.asked()), sorted(p.name for p in f.media.glob(f"*/film-{f.film}-*.wav"))

        changed = f.client.update_film(f.film, {"music_db": 9, "effects_db": -9})["film"]
        assert changed["file"] == ""  # the film as it sounded is another film now
        assert (changed["music_db"], changed["effects_db"]) == (9.0, -9.0)
        assert [s["status"] for s in changed["scenes"]] == ["done", "done"]
        second = f.join()
        assert second["error"] == "" and second["file"] != first["file"]
        assert len(f.hub.asked()) == made  # nothing is made anew: the mix alone
        assert sorted(p.name for p in f.media.glob(f"*/film-{f.film}-*.wav")) == pieces
        film = f.media / second["file"]
        assert _band(f.program, film, 660, 1.0, 2.0) == pytest.approx(music + 9, abs=1.5)
        assert _band(f.program, film, 1760, 0.5, 2.0) == pytest.approx(rain - 9, abs=1.5)

        same = f.client.update_film(f.film, {"music_db": 9.0})["film"]  # the level it has: the joined film stays
        assert same["file"] == second["file"]
        with pytest.raises(HubError):  # past what the mix can do
            f.client.update_film(f.film, {"music_db": 40})
        assert f.client.film(f.film)["film"]["music_db"] == 9.0


WIND = {"scenes": [{"mode": "text", "seconds": 3, "words": "Сосны", "prompt": "pines sway", "sound": "wind in pines",
                    "say": ""},
                   {"mode": "text", "seconds": 3, "words": "Чай", "prompt": "tea is poured", "sound": "",
                    "say": "Чай готов."}]}  # fmt: skip


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_made_sound_that_is_not_right_after_three_takes_is_left_out_of_the_film(stand, monkeypatch, tmp_path):
    """63.2д (DirectorIssues: problem 24, recommendation Щ): a scene's made sound that the director's model called
    wrong three takes in a row went into the film all the same - the best of the three, «музыка» where wind was
    asked for. Now such a scene has no made sound in the film, and what was heard says so; the take is kept, so the
    next join neither makes nor asks again; other words for the sound - it is made anew and, right, goes in."""
    from tests.test_director import _until
    from tests.test_ffmpeg import _band

    no = {"fits": False, "heard": "музыка", "why": "просили ветер, а слышна музыка"}
    monkeypatch.setenv("FAKE_AUDIO_WRONG", "3")  # the scene's sound comes as music, all three takes of it
    with filmed(stand, monkeypatch, tmp_path, WIND, "effects", "listener", "voice", answers=(no, no, no),
                voice="serena") as f:  # fmt: skip
        first = f.join()
        assert first["error"] == "" and first["file"]
        assert [a["seed"] for a in f.asked("moss_soundeffect")] == ["7", "8", "9"]
        film = f.media / first["file"]
        assert _band(f.program, film, 660, 0.5, 2.0) < -50  # not in the film (the old code: the best take was)
        assert _band(f.program, film, 220, 3.3, 0.6) > -40  # the narrator's line is, as before
        made = first["scenes"][0]["heard"]["made"]
        assert (made["out"], made["takes"], made["heard"]) == (True, 3, "музыка") and "просили ветер" in made["bad"]
        assert len(list(f.media.glob(f"*/film-{f.film}-fx-*.wav"))) == 1 and not list(f.media.glob("*/*.take*"))

        engine, model = len(f.hub.asked()), len(f.cloud.asked)
        second = f.join(first["file"])  # joined again: the takes are not made anew, the model is not asked again
        assert second["error"] == "" and (len(f.hub.asked()), len(f.cloud.asked)) == (engine, model)
        assert second["scenes"][0]["heard"]["made"] == made
        assert _band(f.program, f.media / second["file"], 660, 0.5, 2.0) < -50

        f.cloud.answers.append(json.dumps({"fits": True, "heard": "шум ветра", "why": ""}, ensure_ascii=False))
        f.client.update_scene(f.film, 1, {"sound_words": "strong wind"})  # other words: the sound is made anew
        f.client.shoot_film(f.film)
        _until(f.hub, f.film, lambda x: x["status"] == "ready" and all(s["status"] == "done" for s in x["scenes"]))
        third = f.join()
        made = third["scenes"][0]["heard"]["made"]
        assert third["error"] == "" and not made.get("out") and (made["bad"], made["takes"]) == ("", 1)
        assert _band(f.program, f.media / third["file"], 1760, 0.5, 2.0) > -45  # and it is in the film


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_the_last_take_of_a_sound_is_made_by_another_model_where_the_person_named_none(stand, monkeypatch, tmp_path):
    """64.2в: two takes of a scene's sound came out wrong - the third was made by the same model once more. Now, with
    «Авто», by another one on this computer: the scene says whose its sound is, and the next join neither makes nor
    asks again. The person names the first model themselves - the sound is made anew, by it alone."""
    no = {"fits": False, "heard": "музыка", "why": "просили ветер, а слышна музыка"}
    yes = {"fits": True, "heard": "шум ветра", "why": ""}
    monkeypatch.setenv("FAKE_AUDIO_WRONG", "2")
    with filmed(stand, monkeypatch, tmp_path, WIND, "effects", "listener", answers=(no, no, yes)) as f:
        assert f.hub.post("/v1/sound/parts/stable-audio-3-sfx", json={"licence_ok": True}).status_code == 200
        deadline = time.monotonic() + 20.0
        while f.hub.portal.call(f.hub.app.state.sound.here, "effects") != [EFFECTS, "stable-audio-3-sfx"]:
            assert time.monotonic() < deadline
            time.sleep(0.05)

        def made_by():
            return [a["family"] for a in f.hub.asked() if a["family"] in ("moss_soundeffect", "stable_audio")]

        first = f.join()
        assert first["error"] == "" and first["file"], first["error"]
        assert made_by() == ["moss_soundeffect", "moss_soundeffect", "stable_audio"]  # the old code: the first, thrice
        made = first["scenes"][0]["heard"]["made"]
        assert (made["by"], made["takes"], made["bad"]) == ("stable-audio-3-sfx", 3, "") and not made.get("out")
        assert first["chosen"]["effects"]["model"] == EFFECTS  # the film's own stays the first

        engine = len(f.hub.asked())
        second = f.join(first["file"])
        assert second["error"] == "" and len(f.hub.asked()) == engine
        assert second["scenes"][0]["heard"]["made"] == made

        named = f.client.update_film(f.film, {"effects_model": EFFECTS})["film"]
        assert named["file"] == "" and [x["status"] for x in named["scenes"]] == ["done"] * 2
        f.cloud.answers.append(json.dumps(yes, ensure_ascii=False))
        third = f.join()
        assert third["error"] == "" and made_by()[3:] == ["moss_soundeffect"]
        assert "by" not in third["scenes"][0]["heard"]["made"]


TALK = {"scenes": [{"mode": "text", "seconds": 3, "words": "Чай", "prompt": "tea is poured", "sound": "",
                    "say": "Горячий чай в любую погоду."},
                   {"mode": "text", "seconds": 3, "words": "Лес", "prompt": "a forest", "sound": "",
                    "say": ""}]}  # fmt: skip


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_scenes_line_is_read_anew_and_the_narrator_has_a_pace(stand, monkeypatch, tmp_path):
    """63.2в (DirectorIssues: problem 17, recommendation Р): a line that came out with another colour than its
    neighbours could not be read once more - the same words gave the same file - and the narrator's pace could not
    be set. Now «Озвучить заново» gives a scene's line its next reading (the engine's stand-in is asked by other
    seeds; the reading before is not kept), the clip staying; and the film has the narrator's pace - a line is
    brought to it by a real ffmpeg, shorter or longer, its pitch as it was. A scene without a line has nothing to
    read anew."""
    from app.hub_client import HubError
    from tests.test_ffmpeg import _band

    line = TALK["scenes"][0]["say"]

    def said(f):
        return [(a["text"], a["seed"]) for a in f.asked("qwen3_tts")]

    def pieces(f):
        return sorted(f.media.glob(f"*/film-{f.film}-say-*.wav"))

    with filmed(stand, monkeypatch, tmp_path, TALK, "voice", voice="serena") as f:
        first = f.join()
        assert first["error"] == "" and said(f) == [(line, "7")] and len(pieces(f)) == 1
        read, long = pieces(f)[0].name, sound.seconds_of(pieces(f)[0])
        assert long == pytest.approx(len(line) / 12, abs=0.05)

        again = f.hub.post(f"/v1/films/{f.film}/scenes/1/say")
        assert again.status_code == 200, again.text  # the old code: no such thing to ask for
        film = again.json()["film"]
        assert film["file"] == "" and film["scenes"][0]["say_take"] == 1
        assert [s["status"] for s in film["scenes"]] == ["done", "done"]  # the clips stay
        second = f.join()
        assert second["error"] == "" and said(f) == [(line, "7"), (line, "10")]  # another reading: its own seeds
        assert len(pieces(f)) == 1 and pieces(f)[0].name != read  # the reading before is not the film's
        f.join(second["file"])
        assert len(said(f)) == 2  # joined again: read once
        assert f.hub.post(f"/v1/films/{f.film}/scenes/2/say").status_code == 422  # no line: nothing to read

        fast = f.client.update_film(f.film, {"voice_tempo": 1.25})["film"]
        assert fast["file"] == "" and fast["voice_tempo"] == 1.25
        third = f.join()
        assert third["error"] == "" and said(f)[2:] == [(line, "10")]  # the same reading, at another pace
        assert len(pieces(f)) == 1 and not list(f.media.glob("*/*.read.wav"))
        assert sound.seconds_of(pieces(f)[0]) == pytest.approx(long / 1.25, abs=0.05)
        film = f.media / third["file"]
        assert _band(f.program, film, 220, 0.3, 1.2) > -30  # the voice's pitch is its own: a pace, not a speed
        assert _band(f.program, film, 220, 2.05, 0.3) < -42  # and the line ends sooner: at 1.95 s, not at 2.4
        with pytest.raises(HubError):
            f.client.update_film(f.film, {"voice_tempo": 3})
        f.client.update_film(f.film, {"voice": ""})
        assert f.hub.post(f"/v1/films/{f.film}/scenes/1/say").status_code == 422  # no narrator: nobody reads


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_films_music_is_made_and_heard_before_the_film_is_joined(stand, monkeypatch, tmp_path):
    """63.2б (DirectorIssues: problem 16, recommendation П): the film's music could be heard only in the joined
    film. Now «Сделать и послушать» makes it at once - the engine (a real process) holding the card, as long as the
    film is by its scenes - and names its file; asked again, the file is there and nothing is made; the join takes
    that very piece. «Стоп» stops the making and leaves nothing; the part not here, no words, no scenes - refused
    before anything begins."""
    from tests.test_director import _until
    from tests.test_ffmpeg import _band

    with filmed(stand, monkeypatch, tmp_path, RAIN, "effects", music="made") as f:
        refused = f.hub.post(f"/v1/films/{f.film}/music")
        assert refused.status_code == 422, refused.text  # the old code: no such thing to ask for
        assert "«Музыка» не установлено" in refused.json()["detail"] and f.asked("ace_step") == []
        install(f.hub, "music")

        began = f.client.tune_film(f.film)
        assert began["tune"] == "" and (began["film"]["status"], began["film"]["making"]) == ("joining", "music")
        done = _until(f.hub, f.film, lambda x: x["status"] == "ready")
        assert done["error"] == "" and done["file"] == "" and f.card.holder == "" and f.card.free.is_set()
        made = f.asked("ace_step")
        assert len(made) == 1 and made[0]["text"].startswith("calm piano")
        # the film's length by its two scenes - 6.1 s -, asked longer (63.8); the piece itself is cut to it (below)
        assert made[0]["seconds"] == pytest.approx(6.1 * 1.6, abs=0.1)

        again = f.client.tune_film(f.film)  # it is there: named at once, nothing is made
        tune = f.media / again["tune"]
        assert again["film"]["status"] == "ready" and again["film"]["making"] == "" and tune.is_file()
        assert sound.seconds_of(tune) == pytest.approx(6.1, abs=0.1) and len(f.asked("ace_step")) == 1
        joined = f.join()
        assert joined["error"] == "" and len(f.asked("ace_step")) == 1  # the join takes the piece heard
        assert tune.is_file() and _band(f.program, f.media / joined["file"], 660, 1.0, 2.0) > -45

        f.client.update_film(f.film, {"music_words": "slow jazz"})  # other words: «Стоп» while it is made
        monkeypatch.setenv("FAKE_AUDIO_SLEEP", "30")
        assert f.client.tune_film(f.film)["film"]["status"] == "joining"
        deadline = time.monotonic() + 10
        while len(f.asked("ace_step")) < 2 and time.monotonic() < deadline:
            time.sleep(0.05)
        started = time.monotonic()
        stopped = f.client.stop_film(f.film)["film"]
        assert time.monotonic() - started < 10 and (stopped["status"], stopped["error"]) == ("ready", "")
        assert f.card.holder == "" and not list(f.media.glob("*/*.part.wav"))
        assert f.client.film(f.film)["film"]["making"] == ""
        monkeypatch.setenv("FAKE_AUDIO_SLEEP", "0")

        f.client.update_film(f.film, {"music_words": ""})
        assert f.hub.post(f"/v1/films/{f.film}/music").status_code == 422  # no words: no music to make
        f.client.update_film(f.film, {"music": ""})
        assert f.hub.post(f"/v1/films/{f.film}/music").status_code == 422  # the film has no made music


def light_points(program, video, at, tmp_path):
    """How many points of a video's frame at this second are light - letters on the tests' dark clips."""
    from PySide6.QtGui import QImage

    from tests.test_ffmpeg import _said

    frame = tmp_path / f"frame-{at}.png"
    _said(program, "-loglevel", "error", "-y", "-ss", f"{at}", "-i", str(video), "-frames:v", "1", str(frame))
    image = QImage(str(frame))
    assert not image.isNull(), frame
    return sum(image.pixelColor(x, y).red() > 100 for x in range(image.width()) for y in range(image.height()))


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_films_narrator_is_also_read_in_subtitles_drawn_into_the_picture(stand, monkeypatch, tmp_path):
    """63.2з (DirectorIssues: recommendation Ф): a film with a narrator may have its lines as subtitles - drawn into
    the picture by a real ffmpeg, each phrase while it is said and not after; the switch forgets the joined file
    alone, and nothing of the sound is made anew. A line is cut into phrases at its words, each standing for its
    share of the line's time; what times every word is another model the film's parts do not have."""
    from hub import ffmpeg
    from tests.test_ffmpeg import _band, _said

    cues = ffmpeg.captions([(0.15, 2.4, "Горячий чай в любую погоду, каждый день."), (5.0, 1.5, "Попробуйте.")], 6.0)
    assert cues == [(0.15, 1.812, "Горячий чай в любую погоду,"), (1.812, 2.55, "каждый день."),
                    (5.0, 6.0, "Попробуйте.")]  # by their letters: 27 and 12 of 39; cut at the film's end  # fmt: skip

    with filmed(stand, monkeypatch, tmp_path, TALK, "voice", voice="serena") as f:
        plain = f.join()
        assert plain["error"] == "" and light_points(f.program, f.media / plain["file"], 1.0, tmp_path) == 0
        made = len(f.hub.asked())

        on = f.client.update_film(f.film, {"subtitles": True})["film"]
        assert on["file"] == "" and on["subtitles"] == 1
        drawn = f.join()
        film = f.media / drawn["file"]
        assert drawn["error"] == "" and len(f.hub.asked()) == made  # the line is read once: only the picture is new
        assert light_points(f.program, film, 1.0, tmp_path) > 20  # while the line is said (0.15 - 2.4 s)
        assert light_points(f.program, film, 2.8, tmp_path) == 0  # and not after it
        assert light_points(f.program, film, 4.5, tmp_path) == 0  # nor in the scene the narrator is silent in
        assert "Audio: aac" in _said(f.program, "-i", str(film)) and _band(f.program, film, 220, 0.3, 1.5) > -30
        assert "Subtitle" not in _said(f.program, "-i", str(film))  # in the picture: no track beside it
        assert not list(f.media.glob("*/*.mix.mp4")) and not list(f.media.glob("*/*.cut.mp4"))

        off = f.client.update_film(f.film, {"subtitles": False})["film"]
        assert off["file"] == "" and off["subtitles"] == 0
        again = f.join()
        assert light_points(f.program, f.media / again["file"], 1.0, tmp_path) == 0


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_film_has_one_sound_of_its_surroundings_under_all_its_scenes(stand, monkeypatch, tmp_path):
    """63.2ж (DirectorIssues: problem 11, recommendation Х): each scene's sound is its own, and rain heard in one
    scene was gone in the next. Now a film may have one sound of its surroundings - made once by its description,
    as long as the film, and laid under every scene as the music is; with the listener here a take that came out as
    a hum is made again; it is quieter than a scene's own sound, moves with the scenes' sounds' level, and is not
    made twice. Other words - made anew; none - gone; the part not here - said before anything begins. A film
    longer than the model makes at once has the sound go round with cross-fades (a real ffmpeg)."""
    from app.hub_client import HubError
    from hub import ffmpeg
    from tests.test_ffmpeg import _band, _tone

    short = _tone(shutil.which("ffmpeg"), tmp_path / "short.wav", 1760, 2.0, channels=1)
    whole = tmp_path / "whole.wav"
    ffmpeg.looped(Path(shutil.which("ffmpeg")), short, whole, seconds=5.0)
    assert sound.seconds_of(whole) == pytest.approx(5.0, abs=0.01)
    begins, ends = (_band(Path(shutil.which("ffmpeg")), whole, 1760, at, 0.5) for at in (0.5, 4.4))
    assert begins > -45 and abs(begins - ends) < 3  # it sounds to the very end, as loud as it began

    with filmed(stand, monkeypatch, tmp_path, TALK, "voice", voice="serena") as f:
        words = "steady rain on a street"
        with pytest.raises(HubError, match="«Звуки сцен» не установлено"):  # the old code: the words are not kept
            f.client.update_film(f.film, {"bed_words": words})
            f.client.join_film(f.film)
        assert f.client.film(f.film)["film"]["status"] == "ready" and f.asked("moss_soundeffect") == []
        install(f.hub, "effects", "listener")
        monkeypatch.setenv("FAKE_AUDIO_DULL", "1")  # its first take comes without its top: a hum

        first = f.join()
        assert first["error"] == "" and first["bed_words"] == words
        made = f.asked("moss_soundeffect")
        assert [(a["text"], a["seed"]) for a in made] == [(words, "7"), (words, "8")]  # the hum is made again
        assert made[0]["seconds"] == pytest.approx(6.1, abs=0.1) and len(f.cloud.asked) == 1  # no model is asked
        film = f.media / first["file"]
        under = [_band(f.program, film, 1760, at, 1.4) for at in (0.8, 3.6)]
        assert min(under) > -50 and abs(under[0] - under[1]) < 9  # under both scenes; lower under the narrator
        assert len(list(f.media.glob(f"*/film-{f.film}-bed-*.wav"))) == 1 and not list(f.media.glob("*/*.take*"))
        engine = len(f.hub.asked())

        f.client.update_film(f.film, {"effects_db": -9})  # it is a sound of the scenes': their level moves it
        quieter = f.join()
        assert len(f.hub.asked()) == engine  # not made twice
        assert _band(f.program, f.media / quieter["file"], 1760, 3.6, 1.4) == pytest.approx(under[1] - 9, abs=1.5)

        other = f.client.update_film(f.film, {"bed_words": "wind in the pines, far away"})["film"]
        assert other["file"] == ""
        f.join()
        assert [a["text"] for a in f.asked("moss_soundeffect")][2:] == ["wind in the pines, far away"]
        assert len(list(f.media.glob(f"*/film-{f.film}-bed-*.wav"))) == 1  # the one before is not the film's

        # 64.3в: a hum twice (nothing of it above 1 kHz) - the model is not asked a third time; the old code: three
        monkeypatch.setenv("FAKE_AUDIO_WRONG", "1000")
        monkeypatch.setenv("FAKE_AUDIO_DULL", "1000")
        f.client.update_film(f.film, {"bed_words": "a quiet cellar"})
        f.join()
        assert [a["seed"] for a in f.asked("moss_soundeffect")][3:] == ["7", "8"]

        f.client.update_film(f.film, {"bed_words": ""})
        bare = f.join()
        assert _band(f.program, f.media / bare["file"], 1760, 3.6, 1.4) < -60
        assert not list(f.media.glob(f"*/film-{f.film}-bed-*.wav"))


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_description_not_in_english_is_put_into_english_for_the_engine_of_sound(stand, monkeypatch, tmp_path):
    """63.2к (DirectorIssues: problem 44, recommendation П2): the models of sound were taught on English, and a
    description the person wrote in Russian - the music's, a scene's sound's, the background's - went to them as it
    was. Now the director's model puts it into English before the engine gets it - asked once, only when the piece
    is to be made, before the card is taken; the film keeps the person's own words, and its pieces are named by
    them: joined again, nobody is asked. English words are not asked about; a model that does not answer leaves
    the words as they are, and the film is joined all the same. What real sound gains by it is not measured here."""
    from hub import director, hearing
    from tests.test_director import _until

    assert hearing.foreign("дождь по крыше") and not hearing.foreign("calm piano, café") and not hearing.foreign("")
    read = hearing.english_reader(600)
    assert read('{"english": " calm  piano "}') == {"english": "calm piano"}
    assert read('{"english": "спокойное пианино"}') is None and read("calm piano") is None  # not English, not JSON

    answers = ({"english": "calm piano"}, {"english": "street noise"}, {"english": "rain on a roof"})
    with filmed(stand, monkeypatch, tmp_path, RAIN, "music", "effects", music="made", answers=answers) as f:
        f.client.update_film(f.film, {"music_words": "спокойное пианино", "bed_words": "шум улицы"})
        f.client.update_scene(f.film, 1, {"sound_words": "дождь по крыше"})
        f.client.shoot_film(f.film)
        _until(f.hub, f.film, lambda x: x["status"] == "ready" and all(s["status"] == "done" for s in x["scenes"]))
        first = f.join()
        assert first["error"] == "" and first["file"]
        assert f.asked("ace_step")[0]["text"].startswith("calm piano")  # the old code: «спокойное пианино»
        assert [a["text"] for a in f.asked("moss_soundeffect")] == ["street noise", "rain on a roof"]
        asked = [json.dumps(q["messages"], ensure_ascii=False) for q in f.cloud.asked[1:]]
        assert len(asked) == 3 and "спокойное пианино" in asked[0] and "music: its genre" in asked[0]
        assert "шум улицы" in asked[1] and "дождь по крыше" in asked[2] and "a sound: what is heard" in asked[2]
        assert (first["music_words"], first["bed_words"]) == ("спокойное пианино", "шум улицы")  # the person's own
        assert first["scenes"][0]["sound_words"] == "дождь по крыше" and first["tokens"] > 0
        engine = len(f.hub.asked())
        f.join(first["file"])  # joined again: the pieces are there by the person's words - nobody is asked
        assert (len(f.hub.asked()), len(f.cloud.asked)) == (engine, 4)

        f.client.update_film(f.film, {"music_words": "slow jazz, a double bass"})  # English: not asked about
        f.join()
        assert len(f.cloud.asked) == 4 and f.asked("ace_step")[-1]["text"].startswith("slow jazz, a double bass")

        monkeypatch.setattr(director, "HEAR_TIMEOUT_S", 0.5)  # the model is silent: the words as they are
        f.client.update_film(f.film, {"music_words": "тихий джаз"})
        silent = f.join()
        assert silent["error"] == "" and silent["file"] and len(f.cloud.asked) == 5
        assert f.asked("ace_step")[-1]["text"].startswith("тихий джаз")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_the_director_is_told_to_name_sounds_that_have_a_shape_of_their_own(stand, monkeypatch, tmp_path):
    """63.2и (DirectorIssues: problem 15, recommendation О): the model of sounds makes a distinct sound well - a
    bark, a clink, a hiss - and a low hum of «wind», «a breath», «silence». The director wrote such words freely:
    in «термокружка» three sounds of four came out so. Now a film with sound asks its director for sounds with a
    shape of their own, and for what the air moves where a scene has only air; a film without sound is not asked.
    Whether real sounds come out better by it is not measured here."""
    from hub import director

    system = director.question("Чай в лесу", 6, "wide", ["text"], False, sound=True)[0]
    assert "a knock, steps, a splash" in system and '"wind"' in system and "leaves rustling" in system
    assert "a knock, steps" not in director.question("Чай в лесу", 6, "wide", ["text"], False)[0]
    with filmed(stand, monkeypatch, tmp_path, WIND, "effects") as f:  # the question as the model gets it
        asked = json.dumps(f.cloud.asked[0]["messages"][0])
        assert "a knock, steps, a splash" in asked and "leaves rustling" in asked


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_scenes_made_sound_is_heard_and_made_again_until_it_is_right(stand, monkeypatch, tmp_path):
    """53.13: with the listener installed a scene's made sound is heard before it goes into the film - the listener
    (a real process) names what sounds, a real ffmpeg measures where its energy lies, the director's model says
    whether that is what the scene asks for. A sound that is not right is made again by the next seed, three takes
    at most, the best kept; what was heard is kept with the scene. A sound made before the listener came is heard
    as the first take; one heard is not heard twice; when the model does not answer the measure alone judges;
    «Стоп» leaves no takes."""
    from app.hub_client import HubClient
    from hub import director, ffmpeg
    from hub.gateway.openai_compat import OpenAICompatProvider
    from tests.test_autonomous import use
    from tests.test_director import _until
    from tests.test_ffmpeg import _band, _solid, animated_webp
    from tests.test_judge import SeeingCloud, roles
    from tests.test_visual import _install

    hub = stand  # noqa: F811
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    model = tmp_path / "film.gguf"
    model.write_bytes(b"x")
    _install(hub, "film", SILENT, [{"role": "diffusion-model", "repo": "test/Film-GGUF", "path": model.name,
                                    "size": 1, "at": str(model)}])  # fmt: skip
    FakeDrawSwap.filmed = animated_webp([_solid((20, 40, 30 + 3 * k)) for k in range(73)], 64, 64)
    board = {"scenes": [{"mode": "text", "seconds": 3, "words": "Дождь", "prompt": "rain falls", "sound": "rain"},
                        {"mode": "text", "seconds": 3, "words": "Крыша", "prompt": "a roof",
                         "sound": "rain on a roof"}]}  # fmt: skip
    no = {"fits": False, "heard": "музыка", "why": "просили дождь, а слышна музыка"}
    yes = {"fits": True, "heard": "шум дождя", "why": ""}
    cloud = SeeingCloud([json.dumps(a, ensure_ascii=False) for a in (board, no, yes, yes, yes, yes, yes)])

    def effects(since=0):
        return [(a["text"], a["seed"]) for a in hub.asked()[since:] if a["family"] == "moss_soundeffect"]

    def heard(film, n):
        return film["scenes"][n - 1]["heard"].get("made")

    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        media, card = hub.app.state.visual.media, hub.app.state.card
        film_id = client.new_film({"idea": "Дождь", "seconds": 6, "checks": False})["film"]["id"]

        def pieces():
            return {p.name for p in media.glob(f"*/film-{film_id}-fx-*.wav")}

        def joined(before=""):
            client.join_film(film_id)
            return _until(hub, film_id, lambda f: f["status"] == "ready" and f["file"] and f["file"] != before)

        def shot():
            client.shoot_film(film_id)
            _until(hub, film_id, lambda f: f["status"] == "ready" and all(s["status"] == "done" for s in f["scenes"]))

        install(hub, "effects")
        client.write_film(film_id)
        _until(hub, film_id, lambda f: f["status"] == "ready")
        shot()
        monkeypatch.setenv("FAKE_AUDIO_WRONG", "1")  # the first scene's sound comes as music
        first = joined()
        assert effects() == [("rain", "7"), ("rain on a roof", "7")] and len(cloud.asked) == 1
        assert [s["heard"] for s in first["scenes"]] == [{}, {}]  # no listener: nothing is heard, as before
        assert _band(program, media / first["file"], 660, 0.5, 2.0) > -45  # music where the rain was asked for

        # the listener comes: the sounds made before are heard as their first takes - the wrong one is made again
        install(hub, "listener")
        before, spent = len(hub.asked()), first["tokens"]
        second = joined(first["file"])
        asked = hub.asked()[before:]
        assert [(a["family"], a.get("seed", "")) for a in asked] == [
            ("ced", ""), ("ced", ""), ("moss_soundeffect", "8"), ("ced", "")]  # fmt: skip
        assert heard(second, 1)["heard"] == "шум дождя" and heard(second, 1)["bad"] == ""
        assert heard(second, 1)["takes"] == 2 and heard(second, 2)["takes"] == 1
        assert {heard(second, n)["file"] for n in (1, 2)} == pieces() and len(pieces()) == 2
        assert not list(media.glob("*/*.take*")) and card.holder == ""
        said = json.dumps(cloud.asked[1]["messages"], ensure_ascii=False)
        assert "Asked to sound like: rain" in said and "- Music: 0.80" in said and "Дождь" in said
        assert "two to five words, in Russian" in said  # the window's language, by its name
        assert len(cloud.asked) == 4 and second["tokens"] > spent  # the director's words are counted to the film
        film = media / second["file"]
        assert _band(program, film, 1760, 0.5, 2.0) > -45 and _band(program, film, 660, 0.5, 2.0) < -50

        before = len(hub.asked())
        third = joined(second["file"])  # joined again: what was heard is not heard twice
        assert len(hub.asked()) == before and len(cloud.asked) == 4 and heard(third, 1) == heard(second, 1)

        # a rain as from an old loudspeaker - no top: three takes, none right, the first stays and says why
        edited = client.update_scene(film_id, 2, {"sound_words": "heavy rain"})["film"]
        assert edited["scenes"][1]["heard"] == {} and edited["scenes"][0]["heard"] != {}
        shot()
        monkeypatch.setenv("FAKE_AUDIO_DULL", str(len(effects()) + 3))
        before = len(hub.asked())
        dull = joined()
        assert effects(before) == [("heavy rain", "7"), ("heavy rain", "8"), ("heavy rain", "9")]
        assert heard(dull, 2)["takes"] == 3 and "глухо" in heard(dull, 2)["bad"] and len(cloud.asked) == 7
        assert heard(dull, 1) == heard(second, 1) and not list(media.glob("*/*.take*"))
        assert len(pieces()) == 2  # the sound before is not the film's any more

        # the director's model does not answer (the cloud has no more to say): the listener's own words, the
        # measure alone - and the joining does not wait for it twice
        monkeypatch.setattr(director, "HEAR_TIMEOUT_S", 0.5)
        client.update_scene(film_id, 1, {"sound_words": "rain on leaves"})
        shot()
        before = len(hub.asked())
        plain = joined()
        assert effects(before) == [("rain on leaves", "7")] and len(cloud.asked) == 8
        # (63.2е) in the window's language, though no model names them: the old code - «Rain, Rain on surface»
        assert heard(plain, 1) == {"file": heard(plain, 1)["file"], "heard": "дождь, дождь по поверхности",
                                   "bad": "", "mark": 3, "takes": 1}  # fmt: skip

        monkeypatch.setenv("FAKE_AUDIO_DULL", "1000")
        monkeypatch.setenv("FAKE_AUDIO_SLEEP", "2")
        client.update_scene(film_id, 1, {"sound_words": "rain on glass"})
        shot()
        before = len(hub.asked())
        client.join_film(film_id)
        deadline = time.monotonic() + 30
        while len(effects(before)) < 2 and time.monotonic() < deadline:  # its second take is being made
            time.sleep(0.05)
        stopped = client.stop_film(film_id)["film"]
        assert (stopped["status"], stopped["error"], stopped["file"]) == ("ready", "", "")
        assert card.holder == "" and not list(media.glob("*/*.take*")) and not list(media.glob("*/*.part.wav"))
        assert len(pieces()) == 3  # a take made is not lost
    finally:
        cloud.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_scenes_own_sound_is_heard_and_gives_way_to_a_made_one_when_it_is_not_right(stand, monkeypatch, tmp_path):
    """53.14, the user's ear («дождь как из старой советской динамики») and word («заменять самому»): the sound a
    video model films with a scene is heard once the scene is filmed - its card says what sounds in it - and not
    twice for one clip. Joined, a film whose scenes all sound right is the film as it was; a scene whose own sound
    is not what was asked for, or is a rain without its top, gets the engine's - made, heard, and put in the
    film in place of its own, which is silent there. A made sound that came out no better is left out: the scene
    keeps its own. A real hub, a real ffmpeg, the engine's stand-in."""
    import subprocess

    from app.hub_client import HubClient
    from hub import ffmpeg
    from hub.gateway.openai_compat import OpenAICompatProvider
    from tests.test_autonomous import use
    from tests.test_director import LTX, _until
    from tests.test_ffmpeg import _band, _said
    from tests.test_judge import SeeingCloud, roles
    from tests.test_visual import _install

    hub = stand  # noqa: F811
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    files = [{"role": role, "repo": "test/Film-GGUF", "path": name, "size": 1, "at": str(tmp_path / name)}
             for role, name in (("diffusion-model", "film.gguf"),
                                ("audio-vae", "film_audio_vae.safetensors"))]  # fmt: skip
    for f in files:
        Path(f["at"]).write_bytes(b"x")
    _install(hub, "film", LTX, files)

    def filmed(name, sound):
        """A clip as the engine films one with sound: 73 frames, its sound - this lavfi graph."""
        subprocess.run([str(program), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc=size=64x64:rate=24", "-f", "lavfi", "-t", "3.0", "-i", sound, "-frames:v", "73",
                        "-ac", "2", "-c:v", "libvpx", "-g", "1", "-c:a", "pcm_s16le", "-f", "matroska",
                        str(tmp_path / name)], check=True, timeout=60)  # fmt: skip
        return (tmp_path / name).read_bytes()

    tone = "sine=frequency={hz}:sample_rate=48000"
    rain = filmed("rain.webm", tone.format(hz=1760) + "[a];anoisesrc=color=white:sample_rate=48000:amplitude=0.08"
                  "[b];[a][b]amix=inputs=2:normalize=0")  # fmt: skip
    music, dull = filmed("music.webm", tone.format(hz=660)), filmed("dull.webm", tone.format(hz=1760))
    board = {"scenes": [{"mode": "text", "seconds": 3, "words": "Дождь", "prompt": "rain falls", "sound": "rain"},
                        {"mode": "text", "seconds": 3, "words": "Шаги", "prompt": "a man walks",
                         "sound": "steps in the rain"},
                        {"mode": "text", "seconds": 3, "words": "Крыша", "prompt": "a roof",
                         "sound": "rain on a roof"}]}  # fmt: skip
    no = {"fits": False, "heard": "музыка", "why": "просили шаги под дождём, а слышна музыка"}
    yes = {"fits": True, "heard": "шум дождя", "why": ""}
    cloud = SeeingCloud([json.dumps(a, ensure_ascii=False) for a in (board, yes, yes, yes, no, yes, yes, yes, yes,
                                                                     yes, yes, yes)])  # fmt: skip

    def asked(since=0):
        return [(a["family"], a.get("text", ""), a.get("seed", "")) for a in hub.asked()[since:]]

    def own(film, n):
        return film["scenes"][n - 1]["heard"].get("own")

    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        media, card = hub.app.state.visual.media, hub.app.state.card
        install(hub, "effects", "listener")
        film_id = client.new_film({"idea": "Дождь", "seconds": 9, "checks": False})["film"]["id"]

        def shot(only=None):
            client.shoot_film(film_id, only)
            return _until(hub, film_id, lambda f: f["status"] == "ready" and all(s["status"] == "done"
                                                                                  for s in f["scenes"]))  # fmt: skip

        def joined():
            client.join_film(film_id)
            return _until(hub, film_id, lambda f: f["status"] == "ready" and f["file"])

        client.write_film(film_id)
        _until(hub, film_id, lambda f: f["status"] == "ready")
        FakeDrawSwap.filmed = rain
        first = shot()  # each scene is heard as it is filmed: the card says what sounds in it
        assert asked() == [("ced", "", "")] * 3 and len(cloud.asked) == 4
        assert [own(first, n)["heard"] for n in (1, 2, 3)] == ["шум дождя"] * 3
        assert [(own(first, n)["bad"], own(first, n)["mark"]) for n in (1, 2, 3)] == [("", 5)] * 3
        assert own(first, 2)["job"] == first["scenes"][1]["job_id"]
        said = json.dumps(cloud.asked[2]["messages"], ensure_ascii=False)
        assert "Asked to sound like: steps in the rain" in said and "- Rain: 0.64" in said

        whole = joined()  # every scene sounds right: nothing is made, the film is as its scenes are
        assert len(hub.asked()) == 3 and len(cloud.asked) == 4 and whole["error"] == ""
        assert "Audio: aac" in _said(program, "-i", str(media / whole["file"]))
        assert not list(media.glob("*/*.cut.mp4")) and "replaced" not in own(whole, 1)

        FakeDrawSwap.filmed = music  # the second scene filmed anew: music where steps in the rain were asked for
        again = shot(2)
        assert again["file"] == "" and (own(again, 2)["bad"], own(again, 2)["mark"]) == (no["why"], 0)
        assert own(again, 2)["job"] != own(first, 2)["job"] and own(again, 1) == own(first, 1)
        FakeDrawSwap.filmed = dull  # the third: a rain, but as from an old loudspeaker
        again = shot(3)
        assert "глухо" in own(again, 3)["bad"] and own(again, 3)["mark"] == 4 and len(cloud.asked) == 6

        before = len(hub.asked())
        mixed = joined()
        assert asked(before) == [
            ("moss_soundeffect", "steps in the rain", "7"),
            ("moss_soundeffect", "rain on a roof", "7"),
            ("ced", "", ""),
            ("ced", "", ""),
        ]
        assert [own(mixed, n).get("replaced") for n in (1, 2, 3)] == [None, True, True] and card.holder == ""
        assert [mixed["scenes"][n]["heard"]["made"]["mark"] for n in (1, 2)] == [5, 5] and len(cloud.asked) == 8
        film = media / mixed["file"]
        # the first scene keeps its own rain; in the second the music is gone and the made rain is there
        assert _band(program, film, 1760, 0.5, 2.0) > -45 and _band(program, film, 660, 0.5, 2.0) < -50
        assert _band(program, film, 660, 3.5, 2.2) < -50 and _band(program, film, 1760, 3.5, 2.2) > -45
        assert ffmpeg.bands(program, film, at=6.5, seconds=2.2)["air"] > 0.03  # the third has its top now

        # a made sound that is no better - three takes without a top - is left out: the scene keeps its own
        client.update_scene(film_id, 3, {"sound_words": "rain on a tin roof"})
        again = shot()
        assert "глухо" in own(again, 3)["bad"] and "replaced" not in own(again, 3)
        monkeypatch.setenv("FAKE_AUDIO_DULL", "1000")
        before = len(hub.asked())
        kept = joined()
        assert [a for a in asked(before) if a[0] != "ced"] == [
            ("moss_soundeffect", "rain on a tin roof", seed) for seed in ("7", "8", "9")]  # fmt: skip
        made = kept["scenes"][2]["heard"]["made"]
        assert (made["takes"], made["mark"]) == (3, 4) and "глухо" in made["bad"] and len(cloud.asked) == 12
        assert [own(kept, n).get("replaced") for n in (2, 3)] == [True, False]
        film = media / kept["file"]
        assert ffmpeg.bands(program, film, at=6.5, seconds=2.2)["air"] < 0.01
        assert _band(program, film, 1760, 6.5, 2.2) > -45 and _band(program, film, 660, 3.5, 2.2) < -50
        assert not list(media.glob("*/*.take*")) and not list(media.glob("*/*.cut.mp4"))
    finally:
        cloud.close()


def loudness(path, first, seconds):
    """The mean square of a WAV's samples between `first` and `first + seconds`: 0 - silence."""
    with wave.open(str(path), "rb") as sound:
        rate, channels = sound.getframerate(), sound.getnchannels()
        sound.setpos(round(first * rate))
        raw = sound.readframes(round(seconds * rate))
    samples = struct.unpack(f"<{len(raw) // 2}h", raw)[::channels]
    return sum(v * v for v in samples) / max(1, len(samples))


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_scene_that_speaks_has_its_narrators_line_said_by_the_person_in_its_frame(stand, monkeypatch, tmp_path):
    """57.4: a scene «говорит в кадре» - when the film is joined, its clip goes through «Губы под голос» first: a
    job of the Studio's queue, the engine (a real process) given the scene's frames and its line - the narrator's
    voice - where the film says it, silence before it, as long as the scene. The clip so made goes into the film in
    the scene's place, its sound its own: the line is mixed in once, with the others. A scene that does not speak
    is not given to it. Joined again - the lips are not made twice; another line - made anew; «Стоп» kills the
    engine. No narrator, no line, the part not here - said before anything begins."""
    import psutil

    from app.hub_client import HubClient, HubError
    from hub import director, ffmpeg
    from tests.test_director import _film_of, _until
    from tests.test_enhance import described
    from tests.test_ffmpeg import _band, _solid, animated_webp
    from tests.test_torch_engines import put_stand
    from tests.test_visual import _install

    hub = stand  # noqa: F811
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    model = tmp_path / "film.gguf"
    model.write_bytes(b"x")
    _install(hub, "film", SILENT, [{"role": "diffusion-model", "repo": "test/Film-GGUF", "path": model.name,
                                    "size": 1, "at": str(model)}])  # a video model that films no sound  # fmt: skip
    FakeDrawSwap.filmed = animated_webp([_solid((20, 40, 30 + 3 * k)) for k in range(73)], 64, 64)  # 73 frames
    install(hub, "voice")
    scenes = [{"mode": "text", "words": w, "prompt": p, "frames": 73, "say": s} for w, p, s in (
        ("Дождь", "rain falls on a street", "Дождь не страшен."), ("Прохожий", "a man walks by", ""),
        ("Продавец", "a seller in a raincoat speaks", "Наш дождевик не промокает."))]  # fmt: skip
    film_id = _film_of(hub, scenes, voice="serena")
    client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
    media, card = hub.app.state.visual.media, hub.app.state.card
    client.shoot_film(film_id)
    shot = _until(hub, film_id, lambda f: f["status"] == "ready" and all(s["status"] == "done" for s in f["scenes"]))
    edited = client.update_scene(film_id, 3, {"speaks": True})["film"]
    assert [s["speaks"] for s in edited["scenes"]] == [False, False, True] and edited["file"] == ""
    assert [s["status"] for s in edited["scenes"]] == ["done"] * 3  # the clips stay
    with pytest.raises(HubError, match="«Губы под голос» не установлено"):
        client.join_film(film_id)
    assert hub.asked() == [] and client.film(film_id)["film"]["status"] == "ready"

    torch = tmp_path / "torch"
    server = put_stand(hub, monkeypatch, torch)  # the PyTorch engines' stand-ins: MuseTalk's part put in
    try:
        assert hub.post("/v1/enhance/parts/lips", json={"licence_ok": True}).status_code == 200
        deadline = time.monotonic() + 60
        while next(p for p in hub.get("/v1/enhance").json()["parts"] if p["id"] == "lips")["state"] != "ready":
            assert time.monotonic() < deadline
            time.sleep(0.05)
        joins, join = [], ffmpeg.join

        def joined_from(program, clips, target, **how):
            joins.append([clip for clip, _seconds in clips])
            return join(program, clips, target, **how)

        monkeypatch.setattr(ffmpeg, "join", joined_from)

        def lipped():
            return [r for r in hub.engine() if "--voice" in r["args"]]

        client.join_film(film_id)
        joined = _until(hub, film_id, lambda f: f["status"] == "ready" and f["file"], timeout=60)
        assert joined["error"] == "" and card.holder == "" and card.free.is_set()
        assert len(lipped()) == 1  # the third scene alone
        heard = torch / "voice-0.wav"  # what the engine heard: the line 0.15 s into the scene, 16 kHz, as long
        with wave.open(str(heard), "rb") as w:
            assert (w.getframerate(), w.getnchannels()) == (16000, 1)
            assert abs(w.getnframes() / 16000 - 73 / 24) < 0.01
        assert loudness(heard, 0.0, 0.12) < 10 and loudness(heard, 0.3, 1.5) > 1e5
        lips = joined["scenes"][2]["lips"]
        made = hub.get(f"/v1/visual/jobs/{lips['job']}").json()["job"]
        assert made["status"] == "done" and made["enhance"]["job"] == shot["scenes"][2]["job_id"]
        assert made["enhance"]["lips"]["voice"] == "file" and made["enhance"]["lips"]["own"] is True
        assert not described(media / made["file"])["sound"]  # its own sound - none: the line is not in it
        assert joins[-1][2] == media / made["file"] and joins[-1][0] != joins[-1][2]  # in the scene's place
        assert not list(media.rglob("voice-*"))  # the line's file copied for the job - gone after it
        assert lips["job"] in hub.app.state.db.call(director.kept)  # the cleanup leaves it while the film is there
        film = media / joined["file"]
        assert _band(program, film, 220, 6.4, 1.5) > -30 and _band(program, film, 220, 3.5, 2.0) < -42  # said once
        asked = len(hub.asked())

        client.join_film(film_id)  # joined again: the lips are not made twice
        again = _until(hub, film_id, lambda f: f["status"] == "ready" and f["file"] and f["file"] != joined["file"])
        assert len(lipped()) == 1 and again["scenes"][2]["lips"] == lips and len(hub.asked()) == asked
        assert joins[-1][2] == media / made["file"]

        client.update_scene(film_id, 3, {"say": "Этот дождевик держит любой ливень."})
        client.join_film(film_id)
        other = _until(hub, film_id, lambda f: f["status"] == "ready" and f["file"], timeout=60)
        assert len(lipped()) == 2 and other["scenes"][2]["lips"]["job"] != lips["job"] and other["error"] == ""
        # (63.1и; DirectorIssues, problem 38, recommendation И2) the clip with the lips made before is nobody's
        # now: gone at once - it stood in the Studio's list till the cleanup of old pictures; and the film's clip
        # with its lips made is the film's own, no video of the Studio's list - a scene's own clip is one still
        assert hub.get(f"/v1/visual/jobs/{lips['job']}").status_code == 404  # the old code: 200
        assert not (media / made["file"]).exists()
        assert lips["job"] in {p["id"] for kind, p in hub.seen if kind == "visual.deleted"}
        listed = {j["id"] for j in hub.get("/v1/visual/jobs").json()["jobs"]}
        assert other["scenes"][2]["lips"]["job"] not in listed and other["scenes"][2]["job_id"] in listed

        # (63.2г; DirectorIssues: problem 37, recommendation З2) a speaking scene whose line is longer than the scene:
        # the voice goes on into the next scene, where no mouth moves to it. The film was joined with not a word
        # of it; now the join says so - and the film is joined all the same
        long = "Дождь не страшен, когда на вас такой дождевик, как наш."  # 4.6 s read, in a scene of 3
        client.update_scene(film_id, 1, {"say": long, "speaks": True})
        client.join_film(film_id)
        over = _until(hub, film_id, lambda f: f["status"] == "ready" and f["file"], timeout=60)
        assert "сцена 1: реплика длиннее сцены на 1,7 с — губы остановятся раньше голоса" in over["error"]
        assert len(lipped()) == 3 and "диктор не уместился" not in over["error"]
        client.update_scene(film_id, 1, {"say": "Дождь не страшен.", "speaks": False})

        child = tmp_path / "child.pid"  # «Стоп» while the lips are made: the engine and its child killed
        monkeypatch.setenv("FAKE_ENGINE_SLOW", "60")
        monkeypatch.setenv("FAKE_ENGINE_CHILD", str(child))
        client.update_scene(film_id, 3, {"say": "Совсем другая строка."})
        assert client.join_film(film_id)["film"]["status"] == "joining"
        deadline = time.monotonic() + 30
        while not child.is_file() and time.monotonic() < deadline:
            time.sleep(0.05)
        started = time.monotonic()
        stopped = client.stop_film(film_id)["film"]
        assert time.monotonic() - started < 15
        assert (stopped["status"], stopped["error"], stopped["file"]) == ("ready", "", "")
        assert not psutil.pid_exists(int(child.read_text())) and not list(media.glob("*/*.cut.mp4"))
        deadline = time.monotonic() + 10
        while card.holder and time.monotonic() < deadline:
            time.sleep(0.05)
        assert card.holder == ""
        monkeypatch.delenv("FAKE_ENGINE_SLOW")

        client.update_scene(film_id, 2, {"speaks": True})  # a scene that speaks and has no line
        with pytest.raises(HubError, match="сцена 2 «говорит в кадре», а реплики у неё нет"):
            client.join_film(film_id)
        client.update_scene(film_id, 2, {"speaks": False})
        # (the Studio's audit, Б4) no narrator: «говорит в кадре» has nothing to say. It refused the join - «диктора у
        # фильма нет» - with the marks' boxes hidden in the window (they are shown only with a narrator): a film that
        # could not be joined, and nothing to click. Now the mark does nothing without a voice, and stays for the day
        # one is chosen again
        silent = client.update_film(film_id, {"voice": ""})["film"]
        marks = [s["speaks"] for s in silent["scenes"]]
        assert any(marks)
        made = len(lipped())
        client.join_film(film_id)
        bare = _until(hub, film_id, lambda f: f["status"] == "ready" and (f["file"] or f["error"]), timeout=60)
        assert bare["error"] == "" and bare["file"] and len(lipped()) == made  # no lips made: nobody speaks
        assert [s["speaks"] for s in bare["scenes"]] == marks
    finally:
        server.shutdown()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_sound_and_a_films_join_asked_for_after_unload_take_the_card_back(stand, monkeypatch, tmp_path):
    """The Studio's audit, Б2: after «Выгрузить» the card is the person's until their next action - a picture or a
    video asked for in the Studio takes it back. A sound asked for in «Аудио» and «Собрать» of a film with added
    sound did not: the piece stayed «в очереди», the film «собирается», for ever - until «Продолжить», of which
    nothing said a word. Now they are the person's own actions too."""
    from app.hub_client import HubClient
    from hub import ffmpeg
    from tests.test_director import _film_of, _until
    from tests.test_ffmpeg import _solid, animated_webp
    from tests.test_visual import _install

    hub = stand  # noqa: F811
    card = hub.app.state.card
    install(hub, "effects")
    assert hub.post("/v1/models/unload").status_code == 200 and card.given
    made = hub.post("/v1/sound/pieces", json={"kind": "effect", "words": "rain", "seconds": 2}).json()["piece"]
    assert _piece(hub, made["id"], "done", "failed", "cancelled", timeout=8)["status"] == "done"  # old: «queued»
    assert not card.given

    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    model = tmp_path / "film.gguf"
    model.write_bytes(b"x")
    _install(hub, "film", SILENT, [{"role": "diffusion-model", "repo": "test/Film-GGUF", "path": model.name,
                                    "size": 1, "at": str(model)}])  # fmt: skip
    FakeDrawSwap.filmed = animated_webp([_solid((20, 40, 30 + 3 * k)) for k in range(73)], 64, 64)
    film_id = _film_of(hub, [{"mode": "text", "words": "Дождь", "prompt": "rain falls", "frames": 73,
                              "sound_words": "thunder"}])  # fmt: skip
    client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
    client.shoot_film(film_id)
    _until(hub, film_id, lambda f: f["status"] == "ready" and all(s["status"] == "done" for s in f["scenes"]))
    assert hub.post("/v1/models/unload").status_code == 200 and card.given
    client.join_film(film_id)
    joined = _until(hub, film_id, lambda f: f["status"] == "ready" and (f["file"] or f["error"]), timeout=10)
    assert joined["error"] == "" and joined["file"] and not card.given  # the old code: «joining» for ever
    assert [a["text"] for a in hub.asked() if a["family"] == "moss_soundeffect"] == ["rain", "thunder"]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_films_stop_while_its_scenes_are_joined_stops_the_join(stand, monkeypatch, tmp_path):
    """The Studio's audit, Б6: «Стоп» of a film being joined with added sound stopped the making of the sound's
    pieces - and nothing after: once the scenes were being joined and the sound mixed (ffmpeg, minutes for a long
    film) the button waited for the end, and the film came out joined all the same. Now ffmpeg has the film's stop:
    it is killed, the film is «готов» to be joined again, nothing half-made is left."""
    from app.hub_client import HubClient
    from hub import ffmpeg
    from tests.test_director import _film_of, _until
    from tests.test_ffmpeg import _solid, animated_webp
    from tests.test_visual import _install

    hub = stand  # noqa: F811
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    model = tmp_path / "film.gguf"
    model.write_bytes(b"x")
    _install(hub, "film", SILENT, [{"role": "diffusion-model", "repo": "test/Film-GGUF", "path": model.name,
                                    "size": 1, "at": str(model)}])  # fmt: skip
    FakeDrawSwap.filmed = animated_webp([_solid((20, 40, 30 + 3 * k)) for k in range(73)], 64, 64)
    install(hub, "effects")
    film_id = _film_of(hub, [{"mode": "text", "words": "Дождь", "prompt": "rain falls", "frames": 73,
                              "sound_words": "thunder"}])  # fmt: skip
    client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
    media, card = hub.app.state.visual.media, hub.app.state.card
    client.shoot_film(film_id)
    _until(hub, film_id, lambda f: f["status"] == "ready" and all(s["status"] == "done" for s in f["scenes"]))
    at, go, join, stops = threading.Event(), threading.Event(), ffmpeg.join, []

    def held(program, clips, target, **how):  # the hub's own join, a real ffmpeg - begun when the test lets it
        stops.append(how.get("cancel"))
        at.set()
        go.wait(30)
        return join(program, clips, target, **how)

    monkeypatch.setattr(ffmpeg, "join", held)
    client.join_film(film_id)
    assert at.wait(30), "the join did not begin"
    stopped: list = []
    asking = threading.Thread(target=lambda: stopped.append(client.stop_film(film_id)["film"]))
    asking.start()
    time.sleep(0.3)  # «Стоп» is said
    go.set()
    asking.join(30)
    assert stopped, "«Стоп» did not answer"
    assert (stopped[0]["status"], stopped[0]["error"], stopped[0]["file"]) == ("ready", "", "")  # old: joined
    assert stops[0] is not None and stops[0].is_set()
    assert not list(media.glob("*/*.cut.mp4")) and not list(media.glob("*/*.part")) and card.holder == ""

    monkeypatch.setattr(ffmpeg, "join", join)
    before = len(hub.asked())
    client.join_film(film_id)  # and joined again it comes out, the sound made before as it is
    joined = _until(hub, film_id, lambda f: f["status"] == "ready" and (f["file"] or f["error"]))
    assert joined["error"] == "" and (media / joined["file"]).is_file() and len(hub.asked()) == before


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_films_stop_while_its_sound_waits_behind_a_studio_piece_answers_at_once(stand, monkeypatch, tmp_path):
    """«Мелочи» С2: the engine of sound has one holder at a time - a film joined while a piece of «Аудио» is being
    made waits for its turn. The film's «Стоп» ended the wait for the card, not the wait for the turn: it answered
    when the piece was made, tens of seconds later. Now it answers at once, and nothing of the film's is made."""
    from app.hub_client import HubClient
    from hub import ffmpeg
    from tests.test_director import _film_of, _until
    from tests.test_ffmpeg import _solid, animated_webp
    from tests.test_visual import _install

    hub = stand  # noqa: F811
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    model = tmp_path / "film.gguf"
    model.write_bytes(b"x")
    _install(hub, "film", SILENT, [{"role": "diffusion-model", "repo": "test/Film-GGUF", "path": model.name,
                                    "size": 1, "at": str(model)}])  # fmt: skip
    FakeDrawSwap.filmed = animated_webp([_solid((20, 40, 30 + 3 * k)) for k in range(73)], 64, 64)
    install(hub, "voice")
    film_id = _film_of(hub, [{"mode": "text", "words": "Дождь", "prompt": "rain falls", "frames": 73,
                              "say": "Дождь не страшен."}], voice="serena")  # fmt: skip
    client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
    card = hub.app.state.card
    client.shoot_film(film_id)
    _until(hub, film_id, lambda f: f["status"] == "ready" and all(s["status"] == "done" for s in f["scenes"]))

    monkeypatch.setenv("FAKE_AUDIO_SLEEP", "30")
    long = hub.post("/v1/sound/pieces", json={"kind": "voice", "words": "Долгая речь.", "voice": "ryan"}).json()
    _piece(hub, long["piece"]["id"], "running")
    assert client.join_film(film_id)["film"]["status"] == "joining"
    time.sleep(0.5)  # the film's sound waits for its turn behind the piece
    began = time.monotonic()
    stopped = client.stop_film(film_id)["film"]
    took = time.monotonic() - began
    hub.post(f"/v1/sound/pieces/{long['piece']['id']}/cancel")
    assert took < 3, f"«Стоп» answered in {took:.1f} s"  # the old code: when the piece was made, ≈ 30 s
    assert _piece(hub, long["piece"]["id"], "cancelled", "failed", "done")["status"] == "cancelled"
    assert (stopped["status"], stopped["error"], stopped["file"]) == ("ready", "", "")
    assert not [a for a in hub.asked() if a["text"] == "Дождь не страшен."] and card.holder == ""


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_unload_while_the_join_asks_the_director_on_this_computer_stops_the_film(stand, monkeypatch, tmp_path):
    """«Мелочи» С3: a film joined with its scenes' sounds heard asks its director's model whether a sound is right -
    the card given between the rounds. A director on this computer answers from the card, and «Выгрузить» in that
    time stopped nobody: the question ended, the film made the sound again - or waited for the person for ever - and
    a question passing the card's gate as the person's took the card back. Now the join lends its «Стоп» for the
    question as the shooting does: «Выгрузить» stops the film, nothing more is made, the card stays the person's."""
    from app.hub_client import HubClient
    from hub import director, ffmpeg
    from hub.gateway.openai_compat import OpenAICompatProvider
    from tests.test_autonomous import use
    from tests.test_director import _film_of, _until
    from tests.test_ffmpeg import _solid, animated_webp
    from tests.test_judge import SeeingCloud, roles
    from tests.test_visual import _install

    hub = stand  # noqa: F811
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    monkeypatch.setattr(director, "HEAR_TIMEOUT_S", 3.0)
    model = tmp_path / "film.gguf"
    model.write_bytes(b"x")
    _install(hub, "film", SILENT, [{"role": "diffusion-model", "repo": "test/Film-GGUF", "path": model.name,
                                    "size": 1, "at": str(model)}])  # fmt: skip
    FakeDrawSwap.filmed = animated_webp([_solid((20, 40, 30 + 3 * k)) for k in range(73)], 64, 64)
    install(hub, "effects", "listener")
    near = SeeingCloud([])  # the director's model on this computer: asked, it has said nothing yet
    try:
        use(hub, OpenAICompatProvider("studio-near", near.url, locality="local", api_key="k"))
        roles(hub, director="studio-near/eye")
        film_id = _film_of(hub, [{"mode": "text", "words": "Дождь", "prompt": "rain falls", "frames": 73,
                                  "sound_words": "rain"}])  # fmt: skip
        client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        card = hub.app.state.card
        client.shoot_film(film_id)
        _until(hub, film_id, lambda f: f["status"] == "ready" and all(s["status"] == "done" for s in f["scenes"]))
        monkeypatch.setenv("FAKE_AUDIO_WRONG", "1")  # the scene's sound comes as music: not right, made again
        client.join_film(film_id)
        deadline = time.monotonic() + 20
        while not near.asked:
            assert time.monotonic() < deadline, "the director was not asked"
            time.sleep(0.02)
        made = [a for a in hub.asked() if a["family"] == "moss_soundeffect"]
        assert len(made) == 1 and card.holder == ""  # the card given for the question
        assert hub.post("/v1/models/unload").status_code == 200
        stopped = _until(hub, film_id, lambda f: f["status"] == "ready", timeout=10)  # old: «joining», or joined
        assert (stopped["error"], stopped["file"]) == ("", "")
        time.sleep(0.5)
        assert [a for a in hub.asked() if a["family"] == "moss_soundeffect"] == made  # nothing more is made
        assert card.given and card.holder == "" and not list(hub.app.state.visual.media.glob("*/*.take*"))
        assert hub.post("/v1/gpu/continue").status_code == 200
    finally:
        near.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_director_on_this_computer_hears_shorter_and_one_silence_asks_the_next_sound(stand, monkeypatch, tmp_path):
    """С4 (found at М4, 2026-12-07): a director's model on this computer was asked whether a scene's sound is right
    as a cloud one is - thinking «medium», its answer not cut -, and one silence of it left every other sound of the
    joining to its measure alone. Now it is asked as the look asks it (Р232): «low», within LOOK_TOKENS; a sound it
    says nothing of in time, or not in the form asked, is judged by its measure alone and the next one is asked; two
    such in a row - the rest by their measure alone, as before. What the answers not in the form asked used is the
    film's too. A real hub, a real ffmpeg, the engine's and the listener's stand-ins."""
    from app.hub_client import HubClient
    from hub import director, ffmpeg
    from hub.gateway.openai_compat import OpenAICompatProvider
    from tests.test_autonomous import use
    from tests.test_director import _film_of, _until
    from tests.test_ffmpeg import _solid, animated_webp
    from tests.test_judge import SeeingCloud, roles
    from tests.test_visual import _install

    hub = stand  # noqa: F811
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    monkeypatch.setattr(director, "HEAR_TIMEOUT_S", 2.0)
    model = tmp_path / "film.gguf"
    model.write_bytes(b"x")
    _install(hub, "film", SILENT, [{"role": "diffusion-model", "repo": "test/Film-GGUF", "path": model.name,
                                    "size": 1, "at": str(model)}])  # fmt: skip
    FakeDrawSwap.filmed = animated_webp([_solid((20, 40, 30 + 3 * k)) for k in range(73)], 64, 64)
    install(hub, "effects", "listener")
    yes = json.dumps({"fits": True, "heard": "шум дождя", "why": ""}, ensure_ascii=False)
    near = SeeingCloud([None, yes, None])  # silent over the first sound and the third
    try:
        use(hub, OpenAICompatProvider("studio-near", near.url, locality="local", api_key="k"))
        roles(hub, director="studio-near/eye")
        sounds = (("Дождь", "rain"), ("Крыша", "rain on a roof"), ("Окно", "rain on glass"))
        film_id = _film_of(hub, [{"mode": "text", "words": words, "prompt": "rain falls", "frames": 73,
                                  "sound_words": sound} for words, sound in sounds])  # fmt: skip
        client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)

        def joined(before=""):
            client.shoot_film(film_id)
            _until(hub, film_id, lambda f: f["status"] == "ready" and all(s["status"] == "done" for s in f["scenes"]))
            client.join_film(film_id)
            return _until(hub, film_id, lambda f: f["status"] == "ready" and (f["error"] or f["file"] != before),
                          timeout=60)  # fmt: skip

        first = joined()
        assert first["error"] == "" and first["file"]
        made = [s["heard"]["made"] for s in first["scenes"]]
        assert [m["bad"] for m in made] == ["", "", ""] and made[1]["heard"] == "шум дождя"  # the old code: its measure
        assert "шум дождя" not in (made[0]["heard"], made[2]["heard"])  # the listener's own words: its measure alone
        assert len(near.asked) == 3  # the old code: 1 - after the first silence no sound was asked of
        assert [(a["reasoning_effort"], a["max_tokens"]) for a in near.asked] == [("low", director.LOOK_TOKENS)] * 3
        assert first["tokens"] == 920

        # an answer not in the form asked (asked once more - not again), then a silence: two in a row, the third sound
        # is not asked of
        near.answers[:] = ["Сначала послушаю…", "Звук первый: дождь…", None, yes]
        for n, sound in ((1, "heavy rain"), (2, "rain on a tin roof"), (3, "rain on a window")):
            client.update_scene(film_id, n, {"sound_words": sound})
        second = joined(first["file"])
        assert second["error"] == "" and second["file"]
        assert len(near.asked) == 3 + 3 and near.answers == [yes]
        assert "шум дождя" not in [s["heard"]["made"]["heard"] for s in second["scenes"]]
        assert second["tokens"] == 920 + 2 * 920  # the two answers not in the form asked were used too
    finally:
        near.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_waiting_chat_is_told_who_holds_the_card_and_not_a_film_that_waits_for_it(stand, monkeypatch, tmp_path):
    """«Мелочи» С7: a film begun keeps the card for its scenes and says so to a chat that waits for it - «видеокарта
    снимает фильм». It said it at once, whoever held the card: a piece of «Аудио» was being made, and the chat was
    told a film was being shot. Now the film's words are the card's while the Studio holds it, and its end takes
    away its own words alone."""
    from hub import director
    from hub.gpu_card import SOUND, WORDS
    from tests.test_director import _film_of, _until
    from tests.test_visual import _install

    hub = stand  # noqa: F811
    model = tmp_path / "film.gguf"
    model.write_bytes(b"x")
    _install(hub, "film", SILENT, [{"role": "diffusion-model", "repo": "test/Film-GGUF", "path": model.name,
                                    "size": 1, "at": str(model)}])  # fmt: skip
    install(hub, "effects")
    state = hub.app.state
    card, filming = state.card, director.FILM_WORDS  # a Mac's name its chip's graphics
    assert filming.endswith("снимает фильм — ответ начнётся после него; «Стоп» в Студии её освободит")
    film_id = _film_of(hub, [{"mode": "text", "words": "Дождь", "prompt": "rain falls", "frames": 73}])
    monkeypatch.setenv("FAKE_AUDIO_SLEEP", "30")
    piece = hub.post("/v1/sound/pieces", json={"kind": "effect", "words": "rain", "seconds": 2}).json()["piece"]
    _piece(hub, piece["id"], "running")
    FakeDrawSwap.video_polls = 10_000  # the scene films until it is stopped
    hub.portal.call(lambda: state.director.shoot(film_id))
    time.sleep(0.3)
    assert (card.holder, card.words()) == (SOUND, WORDS[SOUND])  # the old code: the film's words
    hub.post(f"/v1/sound/pieces/{piece['id']}/cancel")
    _until(hub, film_id, lambda f: f["scenes"][0]["status"] == "filming" and card.holder == "studio")
    assert card.words() == filming  # the film's own, now that the Studio holds the card for it
    hub.portal.call(state.director.stop, film_id)
    assert (card.holder, card.note) == ("", "")


def test_the_same_words_again_are_another_reading_and_never_the_one_made_before(stand):
    """The Studio's audit, Б7. «Прочитать» the same text by the same voice once more gave the same reading to the
    last sample: the piece's number of its making was kept and never given to the voice's engine. And that number
    was how many such pieces there are - with one of three deleted, the fourth got the third's number: the very
    sound that lies beside it. Now a voice is read by its number too, and the number is the largest so far plus
    one."""
    hub = stand  # noqa: F811
    install(hub, "voice", "music")

    def made(spec):
        piece = hub.post("/v1/sound/pieces", json=spec).json()["piece"]
        assert _piece(hub, piece["id"], "done", "failed")["status"] == "done"
        return piece["id"], hub.asked()[-1]["seed"]

    line = {"kind": "voice", "words": "Привет, это проверка.", "voice": "serena"}
    (_first, one), (_second, two) = made(line), made(line)
    assert one == "7" and two != one  # the old code: «7» both times
    assert made({**line, "voice": "ryan"})[1] == "7"  # another voice: its own count
    tune = {"kind": "music", "words": "calm piano", "seconds": 6}
    (first, a), (_id, b), (_id, c) = made(tune), made(tune), made(tune)
    assert [a, b, c] == ["7", "8", "9"]
    assert hub.delete(f"/v1/sound/pieces/{first}").status_code == 200
    assert made(tune)[1] == "10"  # the old code: «9» - the third one's sound, which is still here


def test_a_stop_in_the_instant_the_worker_takes_a_piece_is_a_stop(stand, monkeypatch):
    """The Studio's audit, Б19 (✕ and «Удалить» against the worker): the worker reads the oldest waiting piece, and
    only then says it is its own. ✕ pressed in between saw a piece nobody had taken, wrote «отменено» - and the
    worker wrote «идёт» over it and made the sound; «Удалить» removed the record, and the sound was made into a
    file no record names. Now a stop is remembered (as the Studio's pictures do it), and the worker looks before
    it begins."""
    hub = stand  # noqa: F811
    install(hub, "effects")
    state = hub.app.state
    taken, go, acall = threading.Event(), threading.Event(), state.db.acall

    async def held(fn, *args, **kwargs):  # the worker has read the piece it will take - and has not said so yet
        got = await acall(fn, *args, **kwargs)
        if getattr(fn, "__name__", "") == "oldest" and got is not None:
            taken.set()
            while not go.is_set():
                await asyncio.sleep(0.01)
        return got

    monkeypatch.setattr(state.db, "acall", held)
    for how in ("cancel", "delete"):
        taken.clear()
        go.clear()
        words = f"wind, {how}"
        made = hub.post("/v1/sound/pieces", json={"kind": "effect", "words": words, "seconds": 1}).json()["piece"]
        assert taken.wait(10), "the worker did not take it"
        if how == "cancel":
            said = hub.post(f"/v1/sound/pieces/{made['id']}/cancel")
            assert said.json()["piece"]["status"] == "cancelled"
        else:
            assert hub.delete(f"/v1/sound/pieces/{made['id']}").status_code == 200
        go.set()
        deadline = time.monotonic() + 15
        while not state.pieces._task.done():  # the worker goes on, finds nothing more and ends
            assert time.monotonic() < deadline, "the worker did not end"
            time.sleep(0.05)
        assert not [a for a in hub.asked() if a.get("text") == words], how  # the old code: made all the same
        assert not list(state.pieces.media.rglob(f"{made['id']}*")), how
        listed = {p["id"]: p["status"] for p in hub.get("/v1/sound/pieces").json()["pieces"]}
        assert listed.get(made["id"]) == ("cancelled" if how == "cancel" else None), how
    assert state.card.holder == ""


def test_a_piece_of_sound_waits_for_a_local_answer_going_on_and_its_stop_ends_the_wait(stand):
    """The Studio's audit, Б11: before the engine of sound works on the card, every model llama-swap holds is
    unloaded - new local answers wait at the card's gate, but one going on was not waited for, and the unload cut it
    (the live check with a real model: the stream ended in the middle of a word, with no [DONE]). Now the unload
    waits for the answers going on; the piece's own ✕ ends the wait at once - nothing unloaded, the answer goes on."""
    from tests.test_visual import answering

    hub = stand  # noqa: F811
    card = hub.app.state.card
    install(hub, "effects")
    FakeDrawSwap.steps_s = 0.1
    answer, _got = answering(hub, ["слово "] * 20)  # two seconds of an answer
    piece = hub.post("/v1/sound/pieces", json={"kind": "effect", "words": "rain on a roof", "seconds": 2}).json()
    made = _piece(hub, piece["piece"]["id"], "done", "failed", "cancelled")
    assert answer.result(20) == ("stop", "слово " * 20)  # the old code: «broken_off» and a part of it
    assert made["status"] == "done" and FakeDrawSwap.unloaded == ["unload"]  # unloaded all the same - after it

    answer, got = answering(hub, ["слово "] * 200)  # twenty seconds
    waiting = hub.post("/v1/sound/pieces", json={"kind": "effect", "words": "wind", "seconds": 2}).json()["piece"]
    time.sleep(0.5)
    assert _piece(hub, waiting["id"], "queued", "running", "done")["status"] == "queued" and card.holder == "sound"
    began, came = time.monotonic(), len(got)
    hub.post(f"/v1/sound/pieces/{waiting['id']}/cancel")
    stopped = _piece(hub, waiting["id"], "cancelled", "failed", "done")
    assert stopped["status"] == "cancelled" and time.monotonic() - began < 3
    assert FakeDrawSwap.unloaded == ["unload"] and card.holder == "" and card.free.is_set()
    time.sleep(0.5)
    assert len(got) > came and not answer.done()  # the answer goes on
    FakeDrawSwap.cut = True  # the test's end: the stand-in stops talking
    assert answer.result(20)[0] == "broken_off"


def test_a_piece_of_sound_that_waits_for_a_local_answer_says_so(stand):
    """«Доделки» П11 (problem 152, Ц3): a piece waiting for a local answer going on to end before it unloads the
    models was «в очереди», as if others were before it. Now the hub says what it waits for - the piece, as it is
    told and as it is listed, «waits» for the chat - and nothing once the wait is over. The answer is a real one, over
    HTTP, from the stand-in of llama-swap."""
    from tests.test_visual import answering

    hub = stand  # noqa: F811
    install(hub, "effects")
    FakeDrawSwap.steps_s = 0.1
    answer, _got = answering(hub, ["слово "] * 30)  # three seconds of an answer
    piece = hub.post("/v1/sound/pieces", json={"kind": "effect", "words": "rain on a roof", "seconds": 2}).json()
    piece_id = piece["piece"]["id"]
    waiting = _piece(hub, piece_id, "queued", "running", "done", "failed")
    deadline = time.monotonic() + 10
    while waiting.get("waits") != "chat" and waiting["status"] == "queued" and time.monotonic() < deadline:
        time.sleep(0.05)
        waiting = _piece(hub, piece_id, "queued", "running", "done", "failed")
    assert (waiting["status"], waiting.get("waits")) == ("queued", "chat")  # the old code: «в очереди», no word
    told = [p["piece"].get("waits") for kind, p in list(hub.seen) if kind == "sound.piece"
            and p["piece"]["id"] == piece_id]  # fmt: skip
    assert "chat" in told
    made = _piece(hub, piece_id, "done", "failed", "cancelled")
    assert answer.result(20) == ("stop", "слово " * 30) and made["status"] == "done" and not made.get("waits")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_films_join_whose_sound_waits_for_a_local_answer_says_so(stand, monkeypatch, tmp_path):
    """«Доделки», after П11: a film's join whose sound waits for a local answer going on to end before it unloads the
    models said «делаю звук и склеиваю ролик…» all the while - the film's sound work took the card without telling
    the wait. Now the film, as it is told and as it is read, «waits» for the chat - and nothing once the wait is over.
    The answer is a real one, over HTTP, from the stand-in of llama-swap; ffmpeg is the real one."""
    from hub import ffmpeg
    from tests.test_director import _film_of, _until
    from tests.test_ffmpeg import _solid, animated_webp
    from tests.test_visual import _install, answering

    hub = stand  # noqa: F811
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    model = tmp_path / "film.gguf"
    model.write_bytes(b"x")
    _install(hub, "film", SILENT, [{"role": "diffusion-model", "repo": "test/Film-GGUF", "path": model.name,
                                    "size": 1, "at": str(model)}])  # fmt: skip
    FakeDrawSwap.filmed = animated_webp([_solid((20, 40, 30 + 3 * k)) for k in range(73)], 64, 64)
    install(hub, "effects")
    film_id = _film_of(hub, [{"mode": "text", "words": "Дождь", "prompt": "rain falls", "frames": 73,
                              "sound_words": "thunder"}])  # fmt: skip
    assert hub.post(f"/v1/films/{film_id}/shoot").status_code == 200
    _until(hub, film_id, lambda f: f["status"] == "ready" and all(s["status"] == "done" for s in f["scenes"]))
    FakeDrawSwap.steps_s = 0.1
    answer, _got = answering(hub, ["слово "] * 30)  # three seconds of an answer
    assert hub.post(f"/v1/films/{film_id}/join").status_code == 200

    def told() -> list:
        return [p["film"].get("waits") for kind, p in list(hub.seen) if kind == "film.changed"
                and p["film"]["id"] == film_id]  # fmt: skip

    deadline = time.monotonic() + 10
    while "chat" not in told() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert "chat" in told()  # the old code: no word of the wait
    assert hub.get(f"/v1/films/{film_id}").json()["film"].get("waits") == "chat"  # and as it is read meanwhile
    joined = _until(hub, film_id, lambda f: f["status"] == "ready", 60)
    assert answer.result(20) == ("stop", "слово " * 30) and joined["file"] and not joined["error"]
    assert hub.get(f"/v1/films/{film_id}").json()["film"].get("waits") == "" and told()[-1] == ""


def test_a_local_answer_let_through_as_the_sound_takes_the_card_waits_for_the_sound(hub):  # noqa: F811
    """The Studio's audit, С10: a local answer waiting at the card's gate was let through when the Studio gave the card,
    and counted as going on only a loop step or more later. A piece of sound taking the card in that step looked for
    the answers going on (`after_answers`), saw none and unloaded every model - and the answer went to llama-swap
    under it. Now an answer passes the gate only in the step it is counted in: the card taken again before that, it
    waits again. The answer is the hub's own llama-swap provider's, over real HTTP."""
    from hub import gpu_card

    card = hub.app.state.card
    FakeDrawSwap.says = ["слово "] * 5
    provider, got = hub.app.state.gateway.provider("llama-swap"), []
    hub.portal.call(lambda: card.take(gpu_card.STUDIO, chats=True))

    async def answer():
        with gpu_card.named(gpu_card.CHAT):
            asked = provider.stream_chat("chat", [{"role": "user", "content": "привет"}], "low", asyncio.Event())
            async for event in asked:
                if event.kind == "content":
                    got.append(event.text)
                if event.kind == "end":
                    return event.stop_reason, "".join(got)

    going = hub.portal.start_task_soon(answer)
    deadline = time.monotonic() + 10
    while not card.asked.get(gpu_card.CHAT):  # it asks, and waits at the gate
        assert time.monotonic() < deadline, "the answer did not ask"
        time.sleep(0.02)
    time.sleep(0.3)

    async def the_sound_takes_the_card():  # in one step: the Studio's job gives it, a piece of sound takes it
        card.give(gpu_card.STUDIO)
        assert card.try_take(gpu_card.SOUND, chats=True)
        await card.after_answers(asyncio.Event())  # the piece waits for the answers going on - then unloads
        return card._answers

    try:
        assert hub.portal.call(the_sound_takes_the_card) == 0
        time.sleep(1.0)
        assert got == [] and not going.done()  # the old code: the answer went on under the sound
    finally:
        hub.portal.call(card.give, gpu_card.SOUND)
    assert going.result(20) == ("stop", "слово " * 5)


def _piece(hub, piece_id, *statuses, timeout=20.0):  # noqa: F811
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = next((p for p in hub.get("/v1/sound/pieces").json()["pieces"] if p["id"] == piece_id), None)
        if found is not None and found["status"] in statuses:
            return found
        time.sleep(0.05)
    raise AssertionError(f"{piece_id} is still {found}")


def test_the_studios_pieces_of_sound_are_made_listed_stopped_and_removed(stand, monkeypatch):
    """«Стабилизация», portion 5 (the user's complaint 15 of 2026-11-27, «Нет в Студии "Аудио"»): the Studio asks
    the hub for a voice reading a text, music, a sound - each a WAV of its own, made by the engine's program (a
    real process) in the queue, the card held meanwhile and given after; listed newest first, its file served; the
    same words again - another seed; ✕ on one going on stops its program, on one waiting takes it out; a piece
    removed - its file too; pieces a stopped hub left going are failed when it starts. A part not here - said with
    «Скачать». Before: no such thing - sound only in a film."""
    hub = stand  # noqa: F811
    card = hub.app.state.card
    refused = hub.post("/v1/sound/pieces", json={"kind": "music", "words": "calm piano"})
    assert refused.status_code == 422 and "Скачать" in refused.json()["detail"]
    install(hub, "voice", "music", "effects")
    for wrong in ({"kind": "voice", "words": "  "}, {"kind": "voice", "words": "Привет", "voice": "nobody"},
                  {"kind": "music", "words": "piano", "seconds": 2}, {"kind": "effect", "words": "rain", "seconds": 31},
                  {"kind": "song", "words": "la"}):  # fmt: skip
        assert hub.post("/v1/sound/pieces", json=wrong).status_code == 422, wrong

    voice = hub.post("/v1/sound/pieces", json={"kind": "voice", "words": "Привет, это проверка.",
                                               "voice": "serena"}).json()["piece"]  # fmt: skip
    music = hub.post("/v1/sound/pieces", json={"kind": "music", "words": "calm piano", "seconds": 6}).json()["piece"]
    rain = hub.post("/v1/sound/pieces", json={"kind": "effect", "words": "rain on a roof", "seconds": 2}).json()
    assert voice["status"] == "queued" and music["seconds"] == 6.0
    for made in (voice, music, rain["piece"]):
        assert _piece(hub, made["id"], "done", "failed")["status"] == "done", made
    assert card.holder == "" and card.free.is_set()  # given after
    listed = hub.get("/v1/sound/pieces").json()["pieces"]
    assert [p["id"] for p in listed] == [rain["piece"]["id"], music["id"], voice["id"]]  # the newest first
    by_id = {p["id"]: p for p in listed}
    assert by_id[voice["id"]]["seconds"] == pytest.approx(len("Привет, это проверка.") / 12, abs=0.01)
    assert by_id[music["id"]]["seconds"] == pytest.approx(6.0, abs=0.01) and by_id[music["id"]]["took"] >= 0
    wav = hub.get(f"/v1/sound/pieces/{music['id']}/file")
    assert wav.status_code == 200 and wav.headers["content-type"] == "audio/wav" and wav.content[:4] == b"RIFF"
    asked = hub.asked()[-3:]
    assert [(a["family"], a["seed"]) for a in asked] == [("qwen3_tts", "7"), ("ace_step", "7"),
                                                        ("moss_soundeffect", "7")]  # fmt: skip
    assert asked[0]["voice"] == "serena" and asked[1]["seconds"] == 9.6 and asked[2]["seconds"] == 2.0  # (63.8)
    told = [p["piece"]["status"] for kind, p in hub.seen if kind == "sound.piece" and p["piece"]["id"] == music["id"]]
    assert told[0] == "queued" and told[-2:] == ["running", "done"]

    again = hub.post("/v1/sound/pieces", json={"kind": "music", "words": "calm piano", "seconds": 6}).json()["piece"]
    assert _piece(hub, again["id"], "done", "failed")["status"] == "done"
    assert (hub.asked()[-1]["family"], hub.asked()[-1]["seed"]) == ("ace_step", "8")  # another piece, not the same

    monkeypatch.setenv("FAKE_AUDIO_SLEEP", "30")
    long = hub.post("/v1/sound/pieces", json={"kind": "voice", "words": "Долгая речь.", "voice": "ryan"}).json()
    behind = hub.post("/v1/sound/pieces", json={"kind": "effect", "words": "wind", "seconds": 1}).json()["piece"]
    _piece(hub, long["piece"]["id"], "running")
    # («мелочи» С5) the part a piece is made with, or waits for, is not removed under it: refused in words
    for name in ("voice", "effects"):
        refused = hub.delete(f"/v1/sound/parts/{name}")
        assert refused.status_code == 409 and "Стоп" in refused.json()["detail"], name  # old: 200, the file gone
        assert part(hub.get("/v1/sound").json(), name)["state"] == "ready", name
    assert hub.post(f"/v1/sound/pieces/{behind['id']}/cancel").json()["piece"]["status"] == "cancelled"
    began = time.monotonic()
    hub.post(f"/v1/sound/pieces/{long['piece']['id']}/cancel")
    stopped = _piece(hub, long["piece"]["id"], "cancelled", "failed", "done")
    assert stopped["status"] == "cancelled" and stopped["file"] == "" and time.monotonic() - began < 10
    assert not [a for a in hub.asked() if a["text"] == "wind"] and card.holder == ""  # never made
    monkeypatch.setenv("FAKE_AUDIO_SLEEP", "0")
    deadline = time.monotonic() + 15
    while not hub.app.state.pieces._task.done():  # the worker finds nothing more and ends
        assert time.monotonic() < deadline, "the worker did not end"
        time.sleep(0.05)
    hub.app.state.db.call(lambda conn: conn.execute(
        "INSERT INTO sound_pieces (id, kind, words, status) VALUES ('waits', 'music', 'x', 'queued')"))  # fmt: skip
    assert hub.delete("/v1/sound/parts/music").status_code == 409  # a piece waits for it in the queue
    hub.app.state.db.call(lambda conn: conn.execute("DELETE FROM sound_pieces WHERE id = 'waits'"))

    path = hub.app.state.pieces.media / by_id[voice["id"]]["file"]
    assert path.is_file()
    assert hub.delete(f"/v1/sound/pieces/{voice['id']}").status_code == 200
    assert not path.exists() and hub.get(f"/v1/sound/pieces/{voice['id']}/file").status_code == 404
    assert voice["id"] not in [p["id"] for p in hub.get("/v1/sound/pieces").json()["pieces"]]
    assert hub.delete(f"/v1/sound/pieces/{voice['id']}").status_code == 404

    hub.app.state.db.call(lambda conn: conn.execute(
        "INSERT INTO sound_pieces (id, kind, words, status) VALUES ('left', 'music', 'x', 'running')"))  # fmt: skip
    # («мелочи» С5) what the engine was writing when the hub was killed: a piece's half, a line's or a sound's takes
    month = hub.app.state.pieces.media / "2026-11"
    month.mkdir(parents=True, exist_ok=True)
    halves = [month / name for name in ("left.part.wav", "film-f1-fx-0a1b.take0.wav", "line.take2.wav")]
    whole = [month / name for name in ("film-f1-fx-0a1b.wav", "left.wav", "taken.wav")]
    for path in (*halves, *whole):
        path.write_bytes(b"RIFF")
    assert hub.portal.call(hub.app.state.pieces.start) == 1
    assert _piece(hub, "left", "failed")["error"] == "хаб перезапускался — звук не сделан"
    assert [p.exists() for p in halves] == [False] * 3 and all(p.exists() for p in whole)  # old: they stayed


def silence(path, seconds=1.0, rate=16000):
    """A WAV of nothing, as a microphone the system keeps closed records."""
    with wave.open(str(path), "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(rate)
        clip.writeframes(bytes(2 * int(seconds * rate)))
    return path


def test_a_recording_is_heard_as_text_for_the_window(stand, tmp_path, monkeypatch):
    """68.2: the recogniser that checked the narrator's lines hears the person too - a recording the window made
    (16 kHz mono) comes back as text, in the language asked (the window's own when none is). The stand-in engine hears
    its «speech» tone as a phrase, silence as nothing. Before 68.2 the hub had no such address."""
    import base64

    speech = base64.b64encode(tone(tmp_path / "speech.wav", 220, seconds=1.5, rate=16000).read_bytes()).decode()
    quiet = base64.b64encode(silence(tmp_path / "quiet.wav").read_bytes()).decode()

    def heard(data, language="", **more):
        return stand.post("/v1/sound/transcribe", json={"data": data, "language": language, **more})

    refused = heard(speech, "ru")  # nothing to hear with yet: what to fetch, and how big it is
    assert refused.status_code == 422, refused.text
    assert re.fullmatch(r"Для диктовки нужна часть «Распознавание речи: русский» \(\d+ МБ\): скачайте её в "
                        r"«Настройки» → «Голос»", refused.json()["detail"])  # fmt: skip  # (68.6) where it is now
    install(stand, "words")
    said = heard(speech, "ru")
    assert said.status_code == 200, said.text
    assert said.json() == {"text": fake_cli.SPOKEN, "language": "ru", "model": "gigaam-v3"}
    asked = [a for a in stand.asked() if a["task"] == "asr"][-1]
    assert asked["family"] == "gigaam_asr" and asked["backend"] == "cpu"  # on the processor: the card is not taken
    assert not Path(asked["audio"]).exists()  # the recording is not kept once it is heard (В4)
    assert heard(quiet, "ru").json()["text"] == ""  # silence: nothing - the window says so in its own words

    english = heard(speech, "en")  # another language: the recogniser of many, told which - not fetched yet
    assert english.status_code == 422 and "Распознавание речи: другие языки" in english.json()["detail"]
    install(stand, "words_all")
    assert heard(speech, "en").json() == {"text": fake_cli.SPOKEN, "language": "en", "model": "qwen3-asr-0.6b"}
    asked = [a for a in stand.asked() if a["task"] == "asr"][-1]
    assert "language=English" in asked["args"]
    monkeypatch.setattr(sound.i18n, "language", lambda: "ru")  # none asked: the window's language
    assert heard(speech).json()["language"] == "ru"
    assert heard(speech, "he").status_code == 422  # Hebrew: no recogniser hears it - said, not guessed

    assert heard("не звук").status_code == 422  # not base64
    assert heard(base64.b64encode(b"RIFF....WAVEjunk").decode()).status_code == 422  # not a WAV the engine reads
    long = base64.b64encode(silence(tmp_path / "long.wav", seconds=sound.DICTATION_S + 1).read_bytes()).decode()
    too_long = heard(long, "ru")
    assert too_long.status_code == 413 and "длиннее" in too_long.json()["detail"]


def test_the_persons_own_words_and_language_of_dictation(stand, tmp_path, monkeypatch):
    """68.6: the person's own words - what the recogniser writes for a word, and how it is to be written - change each
    phrase heard, a word only whole: «фор» stays inside «эйфория». The dictation's language, once chosen, is heard
    when none is asked. Both kept by the hub, said wrong in words. Before 68.6 «AFO» came as «эй эф о» and stayed so,
    and a dictation was always in the window's language."""
    import base64

    from common import own_words

    named = base64.b64encode(tone(tmp_path / "named.wav", 440, seconds=1.5, rate=16000).read_bytes()).decode()
    install(stand, "words", "words_all")
    monkeypatch.setattr(sound.i18n, "language", lambda: "ru")

    def heard(language=""):
        said = stand.post("/v1/sound/transcribe", json={"data": named, "language": language})
        assert said.status_code == 200, said.text
        return said.json()

    assert heard()["text"] == fake_cli.NAMED  # nothing of the person's yet: as the recogniser writes it
    state = stand.get("/v1/sound/dictation").json()
    assert state["language"] == "" and state["words"] == []
    parts = {t["id"]: t["part"] for t in state["languages"]}
    assert list(parts)[:2] == ["ru", "en"] and parts["ru"] == "words" and parts["en"] == "words_all"
    assert "he" not in parts and "lo" not in parts  # Hebrew is not heard; Lao comes in Thai letters (64.12)

    words = [{"heard": "эй эф о", "written": "AFO"}, {"heard": "фор", "written": "4"}]
    kept = stand.put("/v1/sound/dictation", json={"words": words})
    assert kept.status_code == 200 and kept.json()["words"] == words
    assert heard()["text"] == "AFO пишет лучше, чем эйфория"  # «Эй» in capitals is the same word; «фор» - only whole

    assert stand.put("/v1/sound/dictation", json={"language": "en"}).json()["language"] == "en"
    assert heard() | {"text": ""} == {"text": "", "language": "en", "model": "qwen3-asr-0.6b"}  # none asked: chosen
    assert heard("ru")["model"] == "gigaam-v3"  # asked: as asked
    assert stand.get("/v1/sound/dictation").json()["words"] == words  # the language alone changed

    for wrong, why in (({"language": "he"}, "не распознаёт"),
                       ({"words": [{"heard": " ", "written": "x"}]}, "Заполните оба поля"),
                       ({"words": [{"heard": "--", "written": "x"}]}, "ни буквы"),
                       ({"words": [{"heard": "а" * (own_words.LONGEST + 1), "written": "x"}]}, "Слишком длинно"),
                       ({"words": [{"heard": f"слово{n}", "written": "x"} for n in range(own_words.MOST + 1)]},
                        "не больше")):  # fmt: skip
        refused = stand.put("/v1/sound/dictation", json=wrong)
        assert refused.status_code == 422 and why in refused.json()["detail"], (wrong, refused.text)
    after = stand.get("/v1/sound/dictation").json()
    assert after["language"] == "en" and after["words"] == words  # nothing kept of those
    twice = stand.put("/v1/sound/dictation", json={"words": [*words, {"heard": "Эй-эф-о", "written": "A.F.O."}]})
    assert twice.json()["words"] == [words[1], {"heard": "Эй-эф-о", "written": "A.F.O."}]  # heard alike: the later

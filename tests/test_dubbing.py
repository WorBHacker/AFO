"""Stage 87: «Перевести ролик» - a person's own video: its words heard with times (stage 86), each line put into
another language for its time - a batch too long asked again shorter, its figures kept (87.2, 87.3); the lines changed
by the person before they are voiced; the video made beside it with subtitles of both languages as tracks, and with
«Закадровый голос» each line voiced over the video's own sound - the picture copied, not coded anew, the sound as long
as the video (87.4, 87.5). The real hub and the real ffmpeg; the recogniser, the voice and the model stand in."""

from __future__ import annotations

import contextlib
import json
import math
import struct
import subprocess
import time
import wave

import pytest

from hub.gateway.base import Model, StreamEvent
from tests.test_tools import hub  # noqa: F401 - the real hub
from tests.test_transcripts import FFMPEG, Ear, needs_ffmpeg, tools_with_ffmpeg
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen


def video(path, seconds=70):
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc=size=160x120:rate=10:duration={seconds}", "-f", "lavfi", "-i",
                    f"aevalsrc='if(lt(mod(t,10),9),0.4*sin(2*PI*440*t),0)':d={seconds}:s=16000", "-shortest", "-c:v",
                    "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True)  # fmt: skip
    return path


class Translator:
    """Puts the lines into Russian: the first answer of a batch too long - asked again, it answers short."""

    def __init__(self):
        self.name = "tr"
        self.models = [Model("tr/m", "tr", "m", "Tr", "local", {}, {})]
        self.asked = 0

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None, **more):
        self.asked += 1
        count = len([line for line in messages[1]["content"].splitlines() if line[:1].isdigit()])
        long = "Кусок, в котором говорилось очень-очень долго и подробно обо всём на свете, план стоит 500 долларов. "
        words = (long * 6) if self.asked == 1 else "Кусок: план стоит 500 долларов."
        answer = {"lines": [words.strip()] * count}
        yield StreamEvent("content", json.dumps(answer, ensure_ascii=False))
        yield StreamEvent("end", usage={"input_tokens": 10, "output_tokens": 5}, stop_reason="end_turn")


class Ear500(Ear):
    """Each piece says the same English line: its one number must stay in the translation."""

    async def __call__(self, path, stop, tongue):
        await super().__call__(path, stop, tongue)
        return "The plan costs 500 dollars."


async def voice(target, cancel, text, voice_name, language):
    """The voice's stand-in: a tone as long as the line is (0.05 s a letter), a WAV of 24 kHz."""
    seconds = max(0.5, len(text) * 0.05)
    target.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(wave.open(str(target), "wb")) as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(24000)
        sound.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 220 * n / 24000)))
                                   for n in range(int(seconds * 24000))))  # fmt: skip
    return target


def settled(hub, dub_id, wanted, wait_s=90):  # noqa: F811
    until = time.monotonic() + wait_s
    found = {}
    while time.monotonic() < until:
        found = hub.get(f"/v1/dubs/{dub_id}").json()
        if found["status"] in (wanted, "error", "stopped"):
            return found
        time.sleep(0.2)
    raise AssertionError(f"still {found.get('status')}")


def video_md5(path):
    done = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(path), "-map", "0:v", "-c", "copy",
                           "-f", "md5", "-"], capture_output=True, check=True)  # fmt: skip
    return done.stdout.strip()


@needs_ffmpeg
def test_a_video_translated_its_lines_changed_and_voiced_over(hub, tmp_path, monkeypatch):  # noqa: F811
    """87.2-87.5: lines with times in Russian - the long first answer asked again shorter, 500 kept; a line changed
    by hand; the video made beside it - two tracks of subtitles (Russian the first), the picture's stream the same
    bytes, the sound as long as the video."""
    from hub import dubbing

    monkeypatch.setattr(dubbing, "READ_PER_S", 2.0)  # a slow voice: the lines' room is short, the long answer over it
    tools_with_ffmpeg(hub, tmp_path)
    hub.app.state.transcripts.recognize = Ear500()
    hub.app.state.dubs.speak = voice
    model = Translator()
    hub.app.state.gateway.register(model)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    source = video(tmp_path / "talk.mp4")
    made = hub.post("/v1/dubs", json={"path": str(source), "language": "ru", "mode": "voice", "model_id": "tr/m"})
    assert made.status_code == 201, made.text
    ready = settled(hub, made.json()["id"], "ready")
    assert ready["status"] == "ready", ready
    lines = ready["lines"]
    assert len(lines) == 3 and [x["start"] for x in lines] == sorted(x["start"] for x in lines)
    assert all(x["text"] == "Кусок: план стоит 500 долларов." for x in lines) and model.asked == 2
    assert lines[0]["said"] == "The plan costs 500 dollars."
    changed = hub.put(f"/v1/dubs/{ready['id']}/lines", json={"lines": [{"number": 1, "text": "Вторая строка."}]})
    assert changed.json()["lines"][1]["text"] == "Вторая строка."
    assert hub.post(f"/v1/dubs/{ready['id']}/start").status_code == 202
    done = settled(hub, ready["id"], "done", wait_s=120)
    assert done["status"] == "done", done
    result = done["result"]
    said = subprocess.run([FFMPEG, "-hide_banner", "-i", result], capture_output=True).stderr.decode("utf-8", "replace")
    assert said.count("Subtitle: mov_text") == 2 and "(rus)" in said
    assert video_md5(result) == video_md5(source)  # the picture copied, not coded anew
    from hub import ffmpeg

    assert abs(ffmpeg.seconds_long(ffmpeg.find(hub.app.state.transcripts.tools), result) - 70) < 0.5


@needs_ffmpeg
def test_only_subtitles_and_a_video_too_long_is_refused(hub, tmp_path, monkeypatch):  # noqa: F811
    """87.4: «Только субтитры» - the video with the tracks, its sound untouched; a video past the limit (В2)
    refused in words before anything is heard."""
    from hub import dubbing

    tools_with_ffmpeg(hub, tmp_path)
    hub.app.state.transcripts.recognize = Ear500()
    model = Translator()
    model.asked = 1  # short answers at once
    hub.app.state.gateway.register(model)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    source = video(tmp_path / "short.mp4", seconds=20)
    dub_id = hub.post("/v1/dubs", json={"path": str(source), "language": "ru", "model_id": "tr/m"}).json()["id"]
    assert settled(hub, dub_id, "ready")["status"] == "ready"
    hub.post(f"/v1/dubs/{dub_id}/start")
    done = settled(hub, dub_id, "done")
    said = subprocess.run([FFMPEG, "-hide_banner", "-i", done["result"]], capture_output=True).stderr.decode("utf-8")
    assert said.count("Subtitle: mov_text") == 2
    monkeypatch.setattr(dubbing, "MOST_S", 10)
    refused = hub.post("/v1/dubs", json={"path": str(source), "language": "ru", "model_id": "tr/m"})
    assert refused.status_code == 413 and "частями" in refused.json()["detail"]
    assert hub.post("/v1/dubs", json={"path": str(source), "language": "xx", "model_id": "tr/m"}).status_code == 422


pytestmark = pytest.mark.filterwarnings("ignore::pytest.PytestUnraisableExceptionWarning")


@needs_ffmpeg
@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_translation_in_the_window(hub, qapp, tmp_path):  # noqa: F811
    """87.6 on the real hub, the window offscreen: a video given - its lines come, one is changed, «Сделать ролик» -
    the video made is offered to play."""
    from tests.test_together import window_on
    from tests.test_ui import wait_until

    tools_with_ffmpeg(hub, tmp_path)
    hub.app.state.transcripts.recognize = Ear500()
    model = Translator()
    model.asked = 1
    hub.app.state.gateway.register(model)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    source = video(tmp_path / "clip.mp4", seconds=20)
    with window_on(hub, qapp) as quick:
        view = quick.controller.dub_view
        view.make(str(source), "ru", "subtitles", "", "tr/m")
        wait_until(lambda: view.current.get("id"), timeout=10)
        dub_id = view.current["id"]
        assert settled(hub, dub_id, "ready")["status"] == "ready"
        view.open(dub_id)
        wait_until(lambda: view.current.get("status") == "ready" and view.current.get("lines"))
        view.setLine(0, "Своя строка.")
        wait_until(lambda: view.current["lines"][0]["text"] == "Своя строка.")
        view.start()
        assert settled(hub, dub_id, "done")["status"] == "done"
        view.open(dub_id)
        wait_until(lambda: view.current.get("resultUrl", "").endswith("(ru).mp4"))
        assert quick.warnings == []

"""Stage 86: «Расшифровка» - a long recording cut at its pauses and heard piece by piece, each kept with its times,
a failure going on from its piece (86.2); `.srt` and `.txt` of the right form, the times never going back (86.3); the
summary, decisions and tasks by parts (86.5); a video with the subtitles in it as a track (86.7). The real hub and the
real ffmpeg; the recogniser stands in for the engine (68.2), the model answers by its script."""

from __future__ import annotations

import contextlib
import itertools
import json
import os
import re
import shutil
import subprocess
import time
import wave

import pytest

from hub import transcripts as tr_mod
from hub.gateway.base import Model, StreamEvent
from tests.test_tools import WS_HOST, hub  # noqa: F401 - the real hub
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen

FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")


def recording(path, seconds=180):
    """`seconds` of «speech» - a tone for 9 s, a pause for 1 s, again and again."""
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"aevalsrc='if(lt(mod(t,10),9),0.4*sin(2*PI*440*t),0)':d={seconds}:s=16000", "-ac", "1",
                    str(path)], check=True)  # fmt: skip
    return path


class Ear:
    """The recogniser's stand-in: «heard N seconds»; it fails once on the piece `fail_on` (0-based call count)."""

    def __init__(self, fail_on=None):
        self.heard: list[float] = []
        self.fail_on = fail_on

    async def __call__(self, path, stop, tongue):
        with contextlib.closing(wave.open(str(path), "rb")) as sound:
            seconds = sound.getnframes() / sound.getframerate()
        if self.fail_on is not None and len(self.heard) == self.fail_on:
            self.fail_on = None
            self.heard.append(-1)
            raise RuntimeError("движок звука упал")
        self.heard.append(round(seconds, 1))
        return f"Кусок длиной {round(seconds)} секунд. Обсудили план, Иван сделает отчёт к пятнице."


def finished(hub, transcript_id, wait_s=60):  # noqa: F811
    until = time.monotonic() + wait_s
    found = {}
    while time.monotonic() < until:
        found = hub.get(f"/v1/transcripts/{transcript_id}").json()
        if found["status"] in ("done", "error", "stopped"):
            return found
        time.sleep(0.1)
    raise AssertionError(f"still going: {found['status']}")


def tools_with_ffmpeg(hub, tmp_path):  # noqa: F811
    """The hub's ffmpeg is the system's: put where the hub looks for it (ffmpeg.find), without fetching."""
    from hub import ffmpeg

    place = hub.app.state.transcripts.tools
    if ffmpeg.find(place) is None:
        folder = place / "ffmpeg"
        folder.mkdir(parents=True, exist_ok=True)
        try:  # a hard link: the same disk, nothing copied
            os.link(FFMPEG, folder / ffmpeg.PROGRAM)
        except OSError:
            shutil.copyfile(FFMPEG, folder / ffmpeg.PROGRAM)


@needs_ffmpeg
def test_a_long_recording_heard_piece_by_piece_and_going_on_from_a_failure(hub, tmp_path):  # noqa: F811
    """86.2: three minutes cut at the pauses into pieces of up to 30 s, each kept with its start and end; the engine
    failing on the fifth piece - the transcript stops there, «Продолжить» goes on from the fifth, none before it
    heard again."""
    tools_with_ffmpeg(hub, tmp_path)
    ear = Ear(fail_on=4)
    hub.app.state.transcripts.recognize = ear
    source = recording(tmp_path / "meeting.wav")
    made = hub.post("/v1/transcripts", json={"path": str(source), "language": "ru"})
    assert made.status_code == 201, made.text
    stopped = finished(hub, made.json()["id"])
    assert stopped["status"] == "error" and stopped["heard"] == 4 and "упал" in stopped["error"]
    assert all(b - a <= tr_mod.MOST_S + 0.01 for a, b in stopped["plan"])
    assert stopped["plan"][0][0] == 0 and abs(stopped["plan"][-1][1] - 180) < 0.5
    cuts = [b for _a, b in stopped["plan"][:-1]]
    assert all(abs((c % 10) - 9.5) < 0.6 for c in cuts)  # in the middle of a pause
    hub.post(f"/v1/transcripts/{made.json()['id']}/resume")
    done = finished(hub, made.json()["id"])
    assert done["status"] == "done" and done["heard"] == len(done["plan"])
    assert len(ear.heard) == len(done["plan"]) + 1  # the failed piece once more, no other again
    segments = done["segments"]
    assert [s["number"] for s in segments] == list(range(len(done["plan"])))
    assert all(a["end"] <= b["start"] + 1e-6 for a, b in itertools.pairwise(segments))


@needs_ffmpeg
def test_srt_and_txt_of_the_right_form(hub, tmp_path):  # noqa: F811
    """86.3: `.srt` - numbered blocks, «00:00:00,000 --> 00:00:29,500», the times never going back; `.txt` - a line
    for each piece with its time."""
    tools_with_ffmpeg(hub, tmp_path)
    hub.app.state.transcripts.recognize = Ear()
    source = recording(tmp_path / "talk.wav", seconds=65)
    transcript_id = hub.post("/v1/transcripts", json={"path": str(source)}).json()["id"]
    assert finished(hub, transcript_id)["status"] == "done"
    subtitles = hub.get(f"/v1/transcripts/{transcript_id}/file", params={"kind": "srt"}).text
    blocks = [b for b in subtitles.strip().split("\n\n") if b]
    times = []
    for n, block in enumerate(blocks, 1):
        number, when, *words = block.split("\n")
        assert number == str(n) and words
        found = re.fullmatch(r"(\d\d):(\d\d):(\d\d),(\d{3}) --> (\d\d):(\d\d):(\d\d),(\d{3})", when)
        assert found, when
        a = int(found[1]) * 3600 + int(found[2]) * 60 + int(found[3]) + int(found[4]) / 1000
        b = int(found[5]) * 3600 + int(found[6]) * 60 + int(found[7]) + int(found[8]) / 1000
        times += [a, b]
    assert times == sorted(times) and times[0] == 0
    text = hub.get(f"/v1/transcripts/{transcript_id}/file", params={"kind": "txt"}).text
    assert re.match(r"\[00:00:00\] Кусок длиной \d+ секунд", text)


class Sums:
    """A model that sums up: each part's summary, then the merge."""

    def __init__(self):
        self.name = "sum"
        self.models = [Model("sum/m", "sum", "m", "Sum", "local", {}, {})]
        self.asked: list[str] = []

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None, **more):
        system = messages[0]["content"]
        self.asked.append("merge" if system == tr_mod.MERGE_SYSTEM else "part")
        answer = {"summary": "Обсудили план.", "decisions": ["План принят"],
                  "tasks": [{"task": "Сделать отчёт", "who": "Иван", "when": "к пятнице"}]}  # fmt: skip
        yield StreamEvent("content", json.dumps(answer, ensure_ascii=False))
        yield StreamEvent("end", usage={"input_tokens": 10, "output_tokens": 5}, stop_reason="end_turn")


@needs_ffmpeg
def test_the_summary_decisions_and_tasks_by_parts(hub, tmp_path, monkeypatch):  # noqa: F811
    """86.5: a long transcript summed up by parts, then the parts made one; its tasks with who and when."""
    tools_with_ffmpeg(hub, tmp_path)
    hub.app.state.transcripts.recognize = Ear()
    model = Sums()
    hub.app.state.gateway.register(model)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    source = recording(tmp_path / "long.wav", seconds=95)
    transcript_id = hub.post("/v1/transcripts", json={"path": str(source)}).json()["id"]
    assert finished(hub, transcript_id)["status"] == "done"
    monkeypatch.setattr(tr_mod, "PART_CHARS", 150)  # parts of a few lines: the merge is asked
    summary = hub.post(f"/v1/transcripts/{transcript_id}/summary", json={"model_id": "sum/m"}).json()
    assert summary["tasks"] == [{"task": "Сделать отчёт", "who": "Иван", "when": "к пятнице"}]
    assert model.asked.count("part") >= 2 and model.asked[-1] == "merge"
    assert hub.get(f"/v1/transcripts/{transcript_id}").json()["summary"]["decisions"] == ["План принят"]


@needs_ffmpeg
def test_a_video_gets_the_subtitles_as_a_track(hub, tmp_path):  # noqa: F811
    """86.7 with the real ffmpeg: the video beside with a track of subtitles; the video itself untouched."""
    tools_with_ffmpeg(hub, tmp_path)
    hub.app.state.transcripts.recognize = Ear()
    video = tmp_path / "clip.mp4"
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc=size=160x120:rate=10:duration=12", "-f", "lavfi", "-i",
                    "aevalsrc='if(lt(mod(t,10),9),0.4*sin(2*PI*440*t),0)':d=12:s=16000", "-shortest", "-c:v",
                    "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(video)], check=True)  # fmt: skip
    before = video.stat().st_size
    transcript_id = hub.post("/v1/transcripts", json={"path": str(video)}).json()["id"]
    assert finished(hub, transcript_id)["status"] == "done"
    made = hub.post(f"/v1/transcripts/{transcript_id}/subtitles", json={"video": str(video)})
    assert made.status_code == 200, made.text
    target = made.json()["path"]
    said = subprocess.run([FFMPEG, "-hide_banner", "-i", target], capture_output=True).stderr.decode("utf-8", "replace")
    assert "Subtitle: mov_text" in said and video.stat().st_size == before


@needs_ffmpeg
@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_transcript_in_the_window(hub, qapp, tmp_path):  # noqa: F811
    """86.4 on the real hub, the window offscreen: a recording chosen - its lines with times come; the text and the
    subtitles saved where the person chose."""
    from tests.test_together import window_on
    from tests.test_ui import wait_until

    tools_with_ffmpeg(hub, tmp_path)
    hub.app.state.transcripts.recognize = Ear()
    source = recording(tmp_path / "lecture.wav", seconds=40)
    with window_on(hub, qapp) as quick:
        app = quick.controller
        view = app.transcripts_view
        events = hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST})
        with events as ws:
            ws.receive_json()
            view.make(str(source), "ru")
            while True:
                event = ws.receive_json()
                app.on_event(event)
                if event["type"] == "transcript.changed" and hub.get(
                        f"/v1/transcripts/{event['payload']['id']}").json()["status"] == "done":  # fmt: skip
                    break
        wait_until(lambda: view.current.get("status") == "done" and len(view.current.get("lines", [])) >= 2)
        assert view.current["lines"][0]["time"] == "0:00" and view.current["doneText"].startswith("Расшифровано")
        target = tmp_path / "lecture.srt"
        view.save("srt", str(target))
        wait_until(lambda: target.is_file())
        assert target.read_text(encoding="utf-8").startswith("1\n00:00:00,000 --> ")
        assert quick.warnings == []

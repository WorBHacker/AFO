"""Engines on PyTorch (stage 56): put in by uv in AFO's own folder, run in a Windows job - on a Mac (M3.3) in a
session of their own. A real hub, a stand-in of the files' sources (uv's archive, Hugging Face), a stand-in of uv
(tests/fake_uv.py) and of the engine's script (tests/fake_torch_engine.py) - real processes; the environment uv makes
is a real one, of this Python. What a Mac's engines are told by the machine's data (`unified`), the files by the
system: these run on both."""

import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import psutil
import pytest

from common.paths import models_home
from hub import enhance, ffmpeg, hf, torch_engines, winjob
from tests.test_enhance import FFMPEG, a_video_job, described, wait_job
from tests.test_visual import hub  # noqa: F401 - the Studio's stand

MAC = sys.platform == "darwin"
FAKE_UV = Path(__file__).with_name("fake_uv.py")
FAKE_ENGINE = Path(__file__).with_name("fake_torch_engine.py")


def uv_archive():
    """uv's archive as its release has it: Windows' - a zip, flat; (M3.3) a Mac's - a tar.gz, in its own folder."""
    data = io.BytesIO()
    if not MAC:
        with zipfile.ZipFile(data, "w") as zf:
            for name in ("uv.exe", "uvw.exe", "uvx.exe"):
                zf.writestr(name, b"MZ" + name.encode())
        return data.getvalue()
    with tarfile.open(fileobj=data, mode="w:gz") as tf:
        for name in ("uv", "uvx"):
            body = b"\xcf\xfa\xed\xfe" + name.encode()
            entry = tarfile.TarInfo(f"uv-aarch64-apple-darwin/{name}")
            entry.size, entry.mode = len(body), 0o755
            tf.addfile(entry, io.BytesIO(body))
    return data.getvalue()


UV_ZIP = uv_archive()
WEIGHTS = b"sam2.1" * 50000
# (58) the replace engine's files - each its own bytes, as many as there are of it
REPLACE = {w["path"]: (w["path"].encode() + b"|") * (40 if w["path"].endswith((".safetensors", ".gguf")) else 2)
           for w in torch_engines.ENGINES["replace"]["weights"]}  # fmt: skip


def lips_bytes(weight):
    """(57) A file of the lips engine - its own bytes: two of them have the same path in different repositories."""
    return f"{weight.get('hf', 'site')}/{weight['path']}|".encode() * 3


def own_bytes(engine, weight):
    """A file of an engine - (57) the lips', (59) the depth's and the camera's: its own bytes; the others' as
    before."""
    if engine in ("lips", "depth", "camera"):
        return lips_bytes(weight)
    return REPLACE.get(weight["path"], WEIGHTS)


def code_archive():
    """(57) MuseTalk's code as GitHub gives a commit: one top folder."""
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as zf:
        zf.writestr("MuseTalk-2536eaf/musetalk/__init__.py", b"")
        zf.writestr("MuseTalk-2536eaf/musetalk/utils/dwpose/rtmpose.py", b"# config")
        zf.writestr("MuseTalk-2536eaf/LICENSE", b"MIT")
    return data.getvalue()


CODE_ZIP = code_archive()


def address(url):
    return "/" + url.split("://", 1)[1]


class FakeFiles(BaseHTTPRequestHandler):
    """uv's archive where GitHub keeps it, the engines' weights where Hugging Face does (57: MuseTalk's code archive
    and its face detector at their own addresses); a wrong byte when asked."""

    corrupt: ClassVar[set] = set()
    asked: ClassVar[list] = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        type(self).asked.append(self.path)
        served = {}
        for engine, spec in torch_engines.ENGINES.items():
            for w in spec["weights"]:
                where = f"/{w['hf']}/resolve/{w['revision']}/{w['path']}" if "hf" in w else address(w["url"])
                served[where] = own_bytes(engine, w)
        served[address(torch_engines.ENGINES["lips"]["code"]["url"])] = CODE_ZIP
        if self.path == "/" + torch_engines.UV["url"].split("://", 1)[1]:
            body = UV_ZIP
        elif self.path in served:
            body = served[self.path]
        else:
            self.send_response(404)
            self.end_headers()
            return
        if self.path.rsplit("/", 1)[-1] in self.corrupt:
            body = b"X" + body[1:]
        self.send_response(200)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def stand(hub, monkeypatch, tmp_path):  # noqa: F811
    """The hub with the stand-ins; the pins - the stand-ins' files'; an NVIDIA card of 16 GB; what uv and the engine
    were asked - `hub.uv()`, `hub.engine()`; uv's own settings of the person - which must not reach it."""
    server = put_stand(hub, monkeypatch, tmp_path)
    yield hub
    server.shutdown()


def put_stand(hub, monkeypatch, logs):  # noqa: F811
    """The stand's stand-ins put in (`stand`); their logs in `logs` - (57.4) a film's test has the sound's stand
    beside it. The stand-in of the files' sources - shut down by whoever put it."""
    logs.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeFiles)
    FakeFiles.corrupt, FakeFiles.asked = set(), []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setenv(torch_engines.SOURCES_ENV, base)
    monkeypatch.setenv(hf.BASE_ENV, base)
    monkeypatch.setitem(torch_engines.UV, "size", len(UV_ZIP))
    monkeypatch.setitem(torch_engines.UV, "sha256", hashlib.sha256(UV_ZIP).hexdigest())
    spec = torch_engines.ENGINES["select"]
    weight = spec["weights"][0] | {"size": len(WEIGHTS), "sha256": hashlib.sha256(WEIGHTS).hexdigest()}
    monkeypatch.setitem(torch_engines.ENGINES, "select", spec | {"weights": (weight,)})
    spec = torch_engines.ENGINES["replace"]
    weights = tuple(w | {"size": len(REPLACE[w["path"]]), "sha256": hashlib.sha256(REPLACE[w["path"]]).hexdigest()}
                    for w in spec["weights"])  # fmt: skip
    monkeypatch.setitem(torch_engines.ENGINES, "replace", spec | {"weights": weights})
    spec = torch_engines.ENGINES["lips"]
    weights = tuple(w | {"size": len(lips_bytes(w)), "sha256": hashlib.sha256(lips_bytes(w)).hexdigest()}
                    for w in spec["weights"])  # fmt: skip
    code = spec["code"] | {"size": len(CODE_ZIP), "sha256": hashlib.sha256(CODE_ZIP).hexdigest()}
    monkeypatch.setitem(torch_engines.ENGINES, "lips", spec | {"weights": weights, "code": code})
    for engine in ("depth", "camera"):  # (59)
        spec = torch_engines.ENGINES[engine]
        weights = tuple(w | {"size": len(lips_bytes(w)), "sha256": hashlib.sha256(lips_bytes(w)).hexdigest()}
                        for w in spec["weights"])  # fmt: skip
        monkeypatch.setitem(torch_engines.ENGINES, engine, spec | {"weights": weights})
    monkeypatch.setattr(torch_engines, "command", lambda program: [sys.executable, str(FAKE_UV)])
    monkeypatch.setattr(torch_engines, "script_of", lambda engine: FAKE_ENGINE)
    monkeypatch.setattr(torch_engines, "LOOK_S", 0.05)
    monkeypatch.setattr(enhance, "TICK_S", 0.05)
    monkeypatch.setenv("UV_INDEX_URL", "http://elsewhere.invalid/simple")  # the person's own: not for AFO's uv
    monkeypatch.setenv("VIRTUAL_ENV", str(logs / "someone-elses-env"))
    for name in ("uv", "engine"):
        monkeypatch.setenv(f"FAKE_{name.upper()}_LOG", str(logs / f"{name}.jsonl"))

    def read(name):
        log = logs / f"{name}.jsonl"
        return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []

    hub.uv, hub.engine = (lambda: read("uv")), (lambda: read("engine"))
    hub.app.state.enhance.machine = lambda: {"build": "cuda12", "memory_gib": 15.9}
    return server


def state(hub):  # noqa: F811
    return next(p for p in hub.get("/v1/enhance").json()["parts"] if p["id"] == "select")


def wait_state(hub, *states, timeout=60.0):  # noqa: F811
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = state(hub)
        if found["state"] in states:
            return found
        time.sleep(0.05)
    raise AssertionError(f"select is still {found}")


def inside(path, folder):
    return Path(path).resolve().is_relative_to(Path(folder).resolve())


def test_an_engine_on_pytorch_is_put_in_by_uv_in_afos_folder_and_nothing_of_it_is_left_outside(stand, tmp_path):
    """56.2-56.3: «Скачать» of «Выделение предмета» - uv's archive (sha256), its own Python, an environment: PyTorch by
    its URL and sha256, the libraries by their pins, SAM 2.1's code built without its CUDA extension, the weights
    (sha256), then a look that it starts. Every call of uv is given AFO's folders - the cache, its Pythons - runs in
    AFO's folder, with `--no-bin --no-registry --no-project`; the person's own uv settings do not reach it. The size
    told before is what it brings; the second time PyTorch is in the cache - not counted. «Стоп» kills uv with what
    it started; «Удалить» of the last engine leaves nothing of them. No NVIDIA card - not offered."""
    hub = stand  # noqa: F811
    base, spec = torch_engines.home(), torch_engines.ENGINES["select"]
    before = state(hub)
    wanted = (len(UV_ZIP) + torch_engines.PYTHON_SIZE + sum(t["size"] for t in torch_engines.TORCH)
              + torch_engines.LIBRARIES_SIZE + spec["code"]["size"] + len(WEIGHTS))  # fmt: skip
    assert before["state"] == "missing" and before["size"] == wanted and before["disk"] > before["size"]
    assert before["name"] == "Выделение предмета"

    FakeFiles.corrupt = {torch_engines.UV["name"]}
    assert hub.post("/v1/enhance/parts/select").status_code == 200
    broken = wait_state(hub, "missing", "ready")
    assert broken["state"] == "missing" and "sha256" in broken["error"] and not torch_engines.uv_exe(base).exists()
    FakeFiles.corrupt = set()

    assert hub.post("/v1/enhance/parts/select").status_code == 200
    ready = wait_state(hub, "ready", "missing")
    assert ready["state"] == "ready", ready["error"]
    calls = hub.uv()
    assert [c["args"][:2] for c in calls] == [["python", "install"], ["venv", str(base / "select" / "env")],
                                              ["pip", "install"], ["pip", "install"]]  # fmt: skip
    for call in calls:  # AFO's folders, AFO's folder, none of the person's settings
        assert Path(call["cwd"]) == base
        assert call["env"]["UV_CACHE_DIR"] == str(base / "cache")
        assert call["env"]["UV_PYTHON_INSTALL_DIR"] == str(base / "python")
        assert call["env"]["UV_NO_CONFIG"] == "1" and "UV_INDEX_URL" not in call["env"]
        # (56.6) its temporary files - in AFO's folder, a folder a call, gone after it
        assert inside(call["env"]["TEMP"], base / "tmp") and call["env"]["TMP"] == call["env"]["TEMP"]
        assert not Path(call["env"]["TEMP"]).exists()
    assert len({c["env"]["TEMP"] for c in calls}) == len(calls)
    assert {"--no-bin", "--no-registry"} <= set(calls[0]["args"]) and "--no-project" in calls[1]["args"]
    torch_line, code_call = calls[2]["args"], calls[3]
    assert "--no-build-isolation" not in torch_line and "--no-build-isolation" in code_call["args"]
    assert code_call["env"]["SAM2_BUILD_CUDA"] == "0"
    put = (base / "select" / "env" / "afo-fake-uv.txt").read_text(encoding="utf-8").splitlines()
    for t in torch_engines.TORCH:  # PyTorch by its address and sum - uv checks it, and keeps it in its cache by it
        assert f"{t['name']} @ {torch_engines.source(t['url'])}#sha256={t['sha256']}" in put
    assert f"sam-2 @ {torch_engines.source(spec['code']['url'])}#sha256={spec['code']['sha256']}" in put
    pins = (base / "select" / "pins.txt").read_text(encoding="utf-8").split()
    assert "numpy==2.2.6" in pins and "hydra-core==1.3.8" in pins and calls[2]["args"][-2:] == ["-c", str(
        base / "select" / "pins.txt")]  # fmt: skip

    looked = hub.engine()[-1]  # the look: the engine's Python, isolated, in its folder, its caches there, offline
    assert looked["args"] == ["--check"] and looked["isolated"]
    assert Path(looked["python"]).parent.resolve().is_relative_to((base / "select" / "env").resolve())
    assert looked["env"]["PYTORCH_ENABLE_MPS_FALLBACK"] == ("1" if MAC else None)  # (M3.3) what MPS lacks - on the CPU
    assert Path(looked["cwd"]) == base / "select" / "home"
    assert all(inside(looked["env"][k], base / "select" / "home") for k in ("HF_HOME", "TORCH_HOME", "MPLCONFIGDIR"))
    assert looked["env"]["HF_HUB_OFFLINE"] == "1" and looked["env"]["VIRTUAL_ENV"] is None
    assert inside(looked["env"]["TEMP"], base / "select" / "tmp") and not Path(looked["env"]["TEMP"]).exists()
    weight = torch_engines.weight_file(models_home(), "select", spec["weights"][0])
    assert weight.read_bytes() == WEIGHTS and not (base / "downloads").exists()
    told = [p for kind, p in hub.seen if kind == "enhance.changed"]
    going = [next(x for x in p["parts"] if x["id"] == "select") for p in told]
    assert any(g["state"] == "loading" for g in going) and going[-1]["state"] == "ready"
    shared = torch_engines.size("select")  # uv, its Python and PyTorch are here: another engine would not fetch them
    assert shared == torch_engines.LIBRARIES_SIZE + spec["code"]["size"] + len(WEIGHTS)
    assert state(hub)["size"] == shared - len(WEIGHTS)  # (56.6) nor its weights, whole here: not counted
    # (M3.3) a Mac's environment links its Python: what the disk holds of it are its own files
    env_files = sum(f.stat().st_size for f in (base / "select" / "env").rglob("*")
                    if f.is_file() and not f.is_symlink())  # fmt: skip
    assert state(hub)["disk"] >= env_files + len(WEIGHTS) and state(hub)["disk"] != before["disk"]  # as measured
    began = [p for kind, p in hub.seen if kind == "enhance.changed"]
    weight_kept = weight.read_bytes()
    engines_dir = torch_engines.engine_dir(base, "select")
    (engines_dir / "ready.json").unlink()  # put in again with its weights here: they are not fetched, nor counted
    asked = len(FakeFiles.asked)
    assert hub.post("/v1/enhance/parts/select").status_code == 200
    assert wait_state(hub, "ready", "missing")["state"] == "ready" and weight.read_bytes() == weight_kept
    assert not FakeFiles.asked[asked:]
    again = [next(x for x in p["parts"] if x["id"] == "select") for kind, p in hub.seen if kind == "enhance.changed"]
    totals = {g["total"] for g in again[len(began) :] if g["state"] == "loading"}
    assert totals == {torch_engines.LIBRARIES_SIZE + spec["code"]["size"]}

    assert hub.delete("/v1/enhance/parts/select").status_code == 200
    assert state(hub)["state"] == "missing" and not base.exists() and not weight.exists()

    pid_file = tmp_path / "uv-child.pid"
    with pytest.MonkeyPatch.context() as slow:
        slow.setenv("FAKE_UV_SLOW", "60")
        slow.setenv("FAKE_UV_CHILD", str(pid_file))
        hub.post("/v1/enhance/parts/select")
        deadline = time.monotonic() + 30
        while not pid_file.is_file() and time.monotonic() < deadline:
            time.sleep(0.05)
        child = int(pid_file.read_text())
        began = time.monotonic()
        stopped = hub.post("/v1/enhance/parts/select/stop").json()
        assert next(p for p in stopped["parts"] if p["id"] == "select")["state"] == "missing"
        assert time.monotonic() - began < 15
        assert not psutil.pid_exists(child)  # uv's own child went with it: the job
        assert not Path(hub.uv()[-1]["env"]["TEMP"]).exists()  # and what it left in its temporary folder
    fetched, called = len(FakeFiles.asked), len(hub.uv())
    assert hub.post("/v1/enhance/parts/select").status_code == 200  # again: goes on from what came
    assert wait_state(hub, "ready", "missing")["state"] == "ready"
    assert not any(p.endswith(torch_engines.UV["name"]) for p in FakeFiles.asked[fetched:])  # uv is here
    assert [c["args"][0] for c in hub.uv()[called:]] == ["venv", "pip", "pip"]  # and its Python

    hub.delete("/v1/enhance/parts/select")
    hub.app.state.enhance.machine = lambda: {"build": "vulkan", "memory_gib": 16.0}
    other = state(hub)
    assert other["state"] == "unavailable" and "NVIDIA" in other["why"]
    refused = hub.post("/v1/enhance/parts/select")
    assert refused.status_code == 422 and "NVIDIA" in refused.json()["detail"]


def test_the_lips_engine_is_asked_first_and_put_in_with_its_own_pins_its_code_unpacked(stand, tmp_path):
    """57.1: «Губы под голос» (MuseTalk 1.5) - its weights are not for commercial use: without the person's word -
    409 and nothing fetched (62). With it: PyTorch put in with numpy before 2, setuptools before 70 and pip - its own
    pins over PyTorch's, what mmcv's and chumpy's builds use; mmcv-lite from its source by address and sha256, built
    without its compiled ops (`MMCV_WITH_OPS=0`); its code - no package - fetched by AFO and unpacked without the
    archive's top folder; its weights where MuseTalk's `models` folder has them, the face detector's from its own
    address; the look is given the code's and the weights' folders. Put in again - its code is not fetched again. The
    other engines' pins are as they were: put in before, they stay put in."""
    hub = stand  # noqa: F811
    base, spec = torch_engines.home(), torch_engines.ENGINES["lips"]
    models = models_home() / "lips"
    assert torch_engines.fingerprint("select")["pins"] == [*torch_engines.TORCH_PINS,
                                                           *torch_engines.ENGINES["select"]["pins"]]  # fmt: skip

    def lips():
        return next(p for p in hub.get("/v1/enhance").json()["parts"] if p["id"] == "lips")

    def wait(*states):
        deadline = time.monotonic() + 60
        while (found := lips())["state"] not in states:
            assert time.monotonic() < deadline, found
            time.sleep(0.05)
        return found

    before = lips()
    weights = sum(w["size"] for w in spec["weights"])
    assert before["state"] == "missing" and before["name"] == "Губы под голос"
    assert before["size"] == (len(UV_ZIP) + torch_engines.PYTHON_SIZE + sum(t["size"] for t in torch_engines.TORCH)
                              + spec["libraries"] + len(CODE_ZIP) + weights)  # fmt: skip
    asked = hub.post("/v1/enhance/parts/lips")
    assert asked.status_code == 409 and asked.json()["detail"]["code"] == "licence"
    assert asked.json()["detail"]["licence"] == "MuseTalk (HDTF)"
    assert lips()["state"] == "missing" and not FakeFiles.asked and not base.exists()

    assert hub.post("/v1/enhance/parts/lips", json={"licence_ok": True}).status_code == 200
    ready = wait("ready", "missing")
    assert ready["state"] == "ready", ready["error"]
    calls = hub.uv()
    assert [c["args"][:2] for c in calls] == [["python", "install"], ["venv", str(base / "lips" / "env")],
                                              ["pip", "install"], ["pip", "install"]]  # fmt: skip
    first = (base / "lips" / "requirements.txt").read_text(encoding="utf-8").split()
    assert {"setuptools==69.5.1", "wheel==0.48.0", "numpy==1.23.5", "pip==26.3"} <= set(first)
    pins = (base / "lips" / "pins.txt").read_text(encoding="utf-8").split()
    assert "numpy==1.23.5" in pins and "numpy==2.2.6" not in pins and "setuptools==84.2.1" not in pins
    assert len({p.split("==")[0] for p in pins}) == len(pins)  # one pin a library
    libraries = calls[3]
    assert "--no-build-isolation" in libraries["args"] and libraries["env"]["MMCV_WITH_OPS"] == "0"
    mmcv = spec["sources"][0]
    assert f"mmcv-lite @ {torch_engines.source(mmcv['url'])}#sha256={mmcv['sha256']}" in libraries["args"]
    assert {"mmpose==1.1.0", "chumpy==0.70", "diffusers==0.30.2"} <= set(libraries["args"])
    assert not any("MuseTalk" in a for a in libraries["args"])  # its code is not a package for uv
    code = torch_engines.code_dir(base, "lips")
    assert (code / "musetalk" / "__init__.py").is_file() and (code / "LICENSE").read_bytes() == b"MIT"
    assert not (base / "lips" / "code.part").exists() and not (base / "lips" / "downloads").exists()
    for w in spec["weights"]:
        assert torch_engines.weight_file(models_home(), "lips", w).read_bytes() == lips_bytes(w)
    assert (models / "musetalkV15" / "unet.pth").is_file() and (models / "s3fd-619a316812.pth").is_file()
    assert (models / "sd-vae" / "config.json").read_bytes() != (models / "whisper" / "config.json").read_bytes()
    looked = hub.engine()[-1]
    assert looked["args"] == ["--check", "--code", str(code), "--models", str(models)]

    (base / "lips" / "ready.json").unlink()  # put in again: its code and weights are here - not fetched
    asked = len(FakeFiles.asked)
    assert lips()["size"] == spec["libraries"]
    assert hub.post("/v1/enhance/parts/lips", json={"licence_ok": True}).status_code == 200
    assert wait("ready", "missing")["state"] == "ready" and not FakeFiles.asked[asked:]

    assert hub.delete("/v1/enhance/parts/lips").status_code == 200
    assert lips()["state"] == "missing" and not base.exists() and not models.exists()


def value(args, flag):
    return args[args.index(flag) + 1]


def voice_file(path, seconds):
    """A voice's file the person would choose: a tone of `seconds`, 44.1 kHz."""
    import subprocess

    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"sine=frequency=330:duration={seconds}", "-ar", "44100", str(path)], check=True,
                   timeout=60)  # fmt: skip
    return path


def heard_wav(path):
    import wave

    with wave.open(str(path), "rb") as w:
        return {"rate": w.getframerate(), "channels": w.getnchannels(), "seconds": w.getnframes() / w.getframerate()}


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_the_mouth_is_made_to_say_the_videos_sound_or_a_file_and_the_engine_hears_it_as_long_as_the_video(
        stand, tmp_path, monkeypatch):  # fmt: skip
    """57.2: «Губы под голос» - a job of the Studio's queue: the engine gets the video's frames, MuseTalk's code and
    weights' folders, the frames a second, and the voice - the video's own sound or the person's file - at 16 kHz,
    one channel, exactly as long as the video. The frames it gives back become the new video: with the video's own
    sound, or the file's - padded with silence or cut to the video's length; a file longer or shorter is said; the
    file copied for the job is gone after it. No face in the video - said so. Not with «Предмет», nor slowed; a video
    without sound, a file that is not a sound - refused at once."""
    hub = stand  # noqa: F811
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: Path(FFMPEG))
    media, base = hub.app.state.visual.media, torch_engines.home()
    source_id = a_video_job(hub)  # 72 frames, 24 a second, 3 s, with sound
    refused = hub.post("/v1/visual/improve", json={"from_job": source_id, "lips": {"voice": "clip"}})
    assert refused.status_code == 422 and "«Губы под голос» не установлено" in refused.json()["detail"]
    hub.post("/v1/enhance/parts/lips", json={"licence_ok": True})
    deadline = time.monotonic() + 60
    while next(p for p in hub.get("/v1/enhance").json()["parts"] if p["id"] == "lips")["state"] != "ready":
        assert time.monotonic() < deadline
        time.sleep(0.05)
    log = Path(tmp_path / "engine.jsonl")

    asked = hub.post("/v1/visual/improve", json={"from_job": source_id, "lips": {"voice": "clip"}})
    assert asked.status_code == 200, asked.text
    job = asked.json()["job"]
    assert job["enhance"]["lips"] == {"voice": "clip"} and "note" not in job
    done = wait_job(hub, job["id"], "done", "failed", "cancelled")
    assert done["status"] == "done", done
    run = hub.engine()[-1]
    assert value(run["args"], "--code") == str(torch_engines.code_dir(base, "lips"))
    assert value(run["args"], "--models") == str(models_home() / "lips") and value(run["args"], "--fps") == "24"
    assert Path(run["cwd"]) == base / "lips" / "home" and run["isolated"]
    heard = heard_wav(log.with_name("voice-0.wav"))
    assert heard["rate"] == 16000 and heard["channels"] == 1 and abs(heard["seconds"] - 3.0) < 0.01
    shown = described(media / done["file"])
    assert shown["size"] == (64, 64) and shown["sound"] and abs(shown["seconds"] - 3) < 0.1 and done["frames"] == 72

    short = voice_file(tmp_path / "Голос.wav", 1)
    asked = hub.post("/v1/visual/improve", json={"from_job": source_id, "lips": {"voice": "file", "path": str(short)}})
    assert asked.status_code == 200, asked.text
    job = asked.json()["job"]
    assert "короче ролика на 2" in job["note"] and job["enhance"]["lips"]["voice"] == "file"
    kept = media / job["enhance"]["lips"]["file"]
    assert kept.name == f"voice-{job['id']}.wav" and kept.read_bytes() == short.read_bytes()
    done = wait_job(hub, job["id"], "done", "failed", "cancelled")
    assert done["status"] == "done", done
    heard = heard_wav(log.with_name("voice-1.wav"))
    assert heard["rate"] == 16000 and abs(heard["seconds"] - 3.0) < 0.01  # padded with silence
    shown = described(media / done["file"])
    assert shown["sound"] and abs(shown["seconds"] - 3) < 0.1  # the voice's sound, as long as the video
    assert not kept.exists() and not list(media.rglob("voice-*"))

    long = voice_file(tmp_path / "long.wav", 5)
    asked = hub.post("/v1/visual/improve", json={"from_job": source_id, "lips": {"voice": "file", "path": str(long)}})
    assert "длиннее ролика на 2" in asked.json()["job"]["note"]
    done = wait_job(hub, asked.json()["job"]["id"], "done", "failed", "cancelled")
    assert done["status"] == "done" and abs(described(media / done["file"])["seconds"] - 3) < 0.1  # cut

    monkeypatch.setenv("FAKE_ENGINE_NO_FACE", "1")
    faceless = hub.post("/v1/visual/improve", json={"from_job": source_id, "lips": {"voice": "clip"}}).json()["job"]
    failed = wait_job(hub, faceless["id"], "failed", "done", "cancelled")
    assert failed["status"] == "failed" and "не найдено лицо" in failed["error"]
    monkeypatch.delenv("FAKE_ENGINE_NO_FACE")

    clicked = {"share": 0.5, "x": 0.5, "y": 0.5}
    for body, words in (({"select": clicked}, "отдельно от «Предмета»"), ({"motion": "slow2"}, "замедленный")):
        refused = hub.post("/v1/visual/improve", json={"from_job": source_id, "lips": {"voice": "clip"}, **body})
        assert refused.status_code == 422 and words in refused.json()["detail"]
    text = tmp_path / "voice.txt"
    text.write_text("not a sound", encoding="utf-8")
    for path in (str(text), str(tmp_path / "nowhere.wav"), ""):
        refused = hub.post("/v1/visual/improve", json={"from_job": source_id, "lips": {"voice": "file", "path": path}})
        assert refused.status_code == 422, path
    silent = a_video_job(hub)
    hub.app.state.db.call(lambda conn: conn.execute("UPDATE visual_jobs SET sound = 0 WHERE id = ?", (silent,)))
    refused = hub.post("/v1/visual/improve", json={"from_job": silent, "lips": {"voice": "clip"}})
    assert refused.status_code == 422 and "нет звука" in refused.json()["detail"]


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_a_video_keeps_only_the_object_clicked_and_the_engine_runs_in_its_folder_in_a_job(stand, tmp_path,
                                                                                          monkeypatch):  # fmt: skip
    """56.4: «Только предмет» - a job of the Studio's queue: ffmpeg takes the video apart, the engine on PyTorch gets
    its frames, the frame clicked (a share of the video - its frame by number) and the point (shares of the frame);
    it runs with its own Python, isolated, in its folder; the frames it gives back become the new video, its sound
    with it. ✕ - the engine killed with what it started, nothing left. A card too small - said plainly; another
    failure - in the engine's words. Not put in, a point outside the frame - refused at once."""
    hub = stand  # noqa: F811
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: Path(FFMPEG))
    media, base = hub.app.state.visual.media, torch_engines.home()
    source_id = a_video_job(hub)  # 72 frames, 24 a second, with sound
    clicked = {"share": 0.5, "x": 0.25, "y": 0.75}
    refused = hub.post("/v1/visual/improve", json={"from_job": source_id, "select": clicked})
    assert refused.status_code == 422 and "не установлено" in refused.json()["detail"]
    hub.post("/v1/enhance/parts/select")
    assert wait_state(hub, "ready", "missing")["state"] == "ready"
    outside = hub.post("/v1/visual/improve", json={"from_job": source_id, "select": clicked | {"x": 1.5}})
    assert outside.status_code == 422

    asked = hub.post("/v1/visual/improve", json={"from_job": source_id, "select": clicked})
    assert asked.status_code == 200, asked.text
    job = asked.json()["job"]
    assert job["enhance"]["select"] == clicked and job["enhance"]["size"] is None
    done = wait_job(hub, job["id"], "done", "failed", "cancelled")
    assert done["status"] == "done", done
    run = hub.engine()[-1]
    assert value(run["args"], "--at") == "36" and value(run["args"], "--x") == "0.2500"  # frame 36 of 0..71
    assert value(run["args"], "--y") == "0.7500"
    weight = torch_engines.weight_file(models_home(), "select", torch_engines.ENGINES["select"]["weights"][0])
    assert value(run["args"], "--weights") == str(weight) and run["isolated"]
    assert Path(run["cwd"]) == base / "select" / "home"
    assert Path(run["python"]).parent.resolve().is_relative_to((base / "select" / "env").resolve())
    assert inside(run["env"]["TEMP"], base / "select" / "tmp") and not Path(run["env"]["TEMP"]).exists()
    shown = described(media / done["file"])
    assert shown["size"] == (64, 64) and shown["fps"] == 24 and shown["sound"] and abs(shown["seconds"] - 3) < 0.1
    assert done["frames"] == 72
    steps = [p["step"] for kind, p in hub.seen if kind == "visual.progress" and p["id"] == job["id"]]
    assert steps == [100]
    assert not [p for p in media.rglob("*") if p.name.startswith(".")]

    pid_file = tmp_path / "engine-child.pid"
    monkeypatch.setenv("FAKE_ENGINE_SLOW", "60")
    monkeypatch.setenv("FAKE_ENGINE_CHILD", str(pid_file))
    stopping = hub.post("/v1/visual/improve", json={"from_job": source_id, "select": clicked}).json()["job"]["id"]
    deadline = time.monotonic() + 30
    while not pid_file.is_file() and time.monotonic() < deadline:
        time.sleep(0.05)
    child = int(pid_file.read_text())
    began = time.monotonic()
    assert hub.post(f"/v1/visual/jobs/{stopping}/cancel").status_code == 200
    stopped = wait_job(hub, stopping, "cancelled", "failed", "done")
    assert stopped["status"] == "cancelled" and stopped["error"] == "" and time.monotonic() - began < 15
    assert not psutil.pid_exists(child)  # what the engine started went with it: the job
    assert not list(media.glob(f"*/{stopping}*")) and not [p for p in media.rglob("*") if p.name.startswith(".")]
    killed = hub.engine()[-1]["env"]["TEMP"]  # (56.6) its frames in its temporary folder: gone with it
    assert inside(killed, base / "select" / "tmp") and not Path(killed).exists()
    monkeypatch.delenv("FAKE_ENGINE_SLOW")

    monkeypatch.setenv("FAKE_ENGINE_FAIL", "oom")
    small = hub.post("/v1/visual/improve", json={"from_job": source_id, "select": clicked}).json()["job"]["id"]
    failed = wait_job(hub, small, "failed", "done", "cancelled")
    short = "не хватило памяти графике чипа" if MAC else "не хватило памяти видеокарты"
    assert failed["status"] == "failed" and short in failed["error"]
    monkeypatch.setenv("FAKE_ENGINE_FAIL", "ModuleNotFoundError: No module named 'sam2'")
    broken = hub.post("/v1/visual/improve", json={"from_job": source_id, "select": clicked}).json()["job"]["id"]
    failed = wait_job(hub, broken, "failed", "done", "cancelled")
    assert "No module named 'sam2'" in failed["error"] and "Выделение предмета" in failed["error"]


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_further_clicks_add_to_what_is_picked_and_take_away(stand, tmp_path, monkeypatch):
    """63.3в (DirectorIssues Б2 and В2, problems 30 and 34): one click picked one thing, and a wrong pick could only
    be clicked anew. A selection takes further clicks on the same frame - `more`: one that keeps (another thing, or
    another part: a mug and the hand that holds it) and one that takes away (what was picked for nothing). The engine
    is given them all - the first as before, the rest as `--more` -, for «Только предмет», for the masks of an object
    or the background drawn anew, and for the look at what is picked; the job keeps them. One click - asked exactly as
    before. More than eight clicks, a click outside the frame - refused."""
    hub = stand  # noqa: F811
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: Path(FFMPEG))
    source_id = a_video_job(hub)
    hub.post("/v1/enhance/parts/select")
    assert wait_state(hub, "ready", "missing")["state"] == "ready"
    clicked = {"share": 0.5, "x": 0.25, "y": 0.75,
               "more": [{"x": 0.6, "y": 0.4}, {"x": 0.1, "y": 0.2, "keep": False}]}  # fmt: skip
    asked = hub.post("/v1/visual/improve", json={"from_job": source_id, "select": clicked})
    assert asked.status_code == 200, asked.text
    job = asked.json()["job"]
    assert job["enhance"]["select"].get("more") == [{"x": 0.6, "y": 0.4, "keep": True},
                                                    {"x": 0.1, "y": 0.2, "keep": False}]  # fmt: skip
    assert wait_job(hub, job["id"], "done", "failed", "cancelled")["status"] == "done"
    run = hub.engine()[-1]
    assert value(run["args"], "--more") == "0.6000,0.4000,1;0.1000,0.2000,0"
    assert value(run["args"], "--x") == "0.2500" and value(run["args"], "--at") == "36"  # the first click: as before

    one = {"share": 0.5, "x": 0.25, "y": 0.75}
    job = hub.post("/v1/visual/improve", json={"from_job": source_id, "select": one}).json()["job"]
    assert job["enhance"]["select"] == one  # one click: nothing more is kept or asked
    assert wait_job(hub, job["id"], "done", "failed", "cancelled")["status"] == "done"
    assert "--more" not in hub.engine()[-1]["args"]

    where = {"from_job": source_id, "share": 0.5, "x": 0.25, "y": 0.75, "more": "0.6,0.4,1;0.1,0.2,0"}
    seen = hub.get("/v1/visual/improve/outline", params=where)  # the look at what is picked: with them too
    assert seen.status_code == 200, seen.text
    look = hub.engine()[-1]["args"]
    assert value(look, "--more") == "0.6000,0.4000,1;0.1000,0.2000,0" and value(look, "--device") == "cpu"
    for wrong in ("0.6,0.4", "a,b,1", "0.6,0.4,2", "1.5,0.4,1"):
        assert hub.get("/v1/visual/improve/outline", params=where | {"more": wrong}).status_code == 422, wrong

    many = [{"x": 0.1 * k, "y": 0.5} for k in range(1, 9)]  # eight more: nine clicks
    for wrong in (many, [{"x": 1.5, "y": 0.5}], [{"x": 0.5}]):
        refused = hub.post("/v1/visual/improve", json={"from_job": source_id, "select": one | {"more": wrong}})
        assert refused.status_code == 422, refused.text
    with pytest.raises(enhance.EnhanceError, match="не больше 8"):
        enhance.subject(one | {"more": many})

    # an object or the background drawn anew: the same clicks, kept with the drawing and given for its masks
    draw = enhance.drawing({"kind": "background", "words": "a beach", "fast": True, **clicked})
    assert draw["more"] == job_more(clicked) and enhance.drawing({"kind": "object", "words": "a mug", **one}) == {
        "kind": "object", "words": "a mug", "fast": True, **one}  # fmt: skip
    masks = torch_engines.select_args(models_home(), tmp_path, tmp_path, at=3, x=0.25, y=0.75, masks=True,
                                      more=draw["more"])  # fmt: skip
    assert "--masks" in masks and value(masks, "--more") == "0.6000,0.4000,1;0.1000,0.2000,0"


def job_more(clicked):
    return [{"x": one["x"], "y": one["y"], "keep": one.get("keep", True)} for one in clicked["more"]]


def _select_script():
    """hub/torch_scripts/select.py as a module: the engine's Python runs it, the hub never imports it; its PyTorch,
    numpy and sam2 are imported only where it works."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("select_script", torch_engines.SCRIPTS / "select.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Mask:
    """A stand-in of an object's mask in a frame: whether anything of the object is seen there."""

    def __init__(self, name, on=True):
        self.name, self.on = name, on

    def any(self):
        return self.on

    def __repr__(self):
        return self.name


def test_the_things_clicked_are_followed_piece_by_piece_each_from_where_it_was_seen():
    """63.3в: what SAM is asked for the clicks, and how a long video is gone through. One click - one object by
    one point, as it always was; each further click that keeps - an object of its own; one that takes away - a point
    «not this» of every object. A video longer than a piece: forward from the frame clicked, each piece from the
    masks the one before ended with; then back from the frame clicked the same way. An object seen no more is not
    asked for in the next piece - the others go on; none seen - that way ends."""
    script = _select_script()
    assert script.more_of("") == [] and script.more_of("0.6000,0.4000,1;0.1000,0.2000,0") == [
        (0.6, 0.4, True), (0.1, 0.2, False)]  # fmt: skip
    assert script.prompts_of([(0.25, 0.75, True)], 200, 100) == {1: [(50.0, 75.0, 1)]}  # the one click: as before
    asked = script.prompts_of([(0.25, 0.75, True), (0.5, 0.5, True), (0.1, 0.1, False)], 200, 100)
    assert asked == {1: [(50.0, 75.0, 1), (20.0, 10.0, 0)], 2: [(100.0, 50.0, 1), (20.0, 10.0, 0)]}

    def run(count, at, prompts, gone=frozenset()):
        """`gone`: (object, frame) - not seen there. What each piece was asked, in order; the masks."""
        pieces = []

        def follow(first, end, start, given, reverse):
            pieces.append((first, end, start, given, reverse))
            return {n: {thing: Mask(f"{thing}@{n}", (thing, n) not in gone) for thing in given}
                    for n in range(first, end)}  # fmt: skip

        return pieces, script.tracked(count, at, prompts, follow, piece=120)

    one = {1: [(50.0, 75.0, 1)]}
    pieces, masks = run(300, 130, one)
    assert [(first, end, start, reverse) for first, end, start, _given, reverse in pieces] == [
        (130, 250, 0, False), (249, 300, 0, False), (11, 131, 119, True), (0, 12, 11, True)]  # fmt: skip
    assert pieces[0][3] is one and repr(pieces[1][3]) == "{1: 1@249}"  # from the mask the piece before ended with
    assert repr(pieces[2][3]) == "{1: 1@130}" and repr(pieces[3][3]) == "{1: 1@11}"
    assert sorted(masks) == list(range(300))
    pieces, masks = run(81, 0, one)  # a video of one piece, clicked at its first frame: one piece, nothing back
    assert [(first, end, start, reverse) for first, end, start, _g, reverse in pieces] == [(0, 81, 0, False)]
    pieces, masks = run(1, 0, one)  # (63.3б) a look at one frame
    assert len(pieces) == 1 and repr(masks) == "{0: {1: 1@0}}"

    two = {1: [(50.0, 75.0, 1)], 2: [(100.0, 50.0, 1)]}
    pieces, masks = run(300, 130, two, gone={(2, 249), (1, 11), (2, 11)})
    assert repr(pieces[1][3]) == "{1: 1@249}"  # object 2 is seen no more at the piece's end: object 1 goes on alone
    assert repr(pieces[2][3]) == "{1: 1@130, 2: 2@130}" and len(pieces) == 3  # back: both; at frame 11 none - ended
    assert sorted(masks) == list(range(11, 300)) and set(masks[200]) == {1, 2} and set(masks[280]) == {1}


def middle(data, path):
    """The colour in the middle of a picture given as bytes: (red, green, blue)."""
    from PySide6.QtGui import QImage

    path.write_bytes(data)
    image = QImage(str(path))
    assert not image.isNull(), path
    pixel = image.pixelColor(image.width() // 2, image.height() // 2)
    return pixel.red(), pixel.green(), pixel.blue()


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_what_a_click_picks_is_shown_on_the_frame_before_the_video_is_made(stand, tmp_path, monkeypatch):
    """63.3б (DirectorIssues А2, problem 30): what a click picks was seen only in the finished video - minutes later.
    Now the hub shows it at once: the frame clicked - the same one the engine will be given, by its number - goes to
    SAM 2.1 alone, on the processor (the card is not taken: nothing waits, nothing is unloaded), and comes back with
    the object as it is and the rest darkened - a JPEG as the frame to click on is. One look at a time: a newer one
    stops the one before, its engine killed with what it started. The part not here, no such video, a point outside
    the frame - refused; the engine's failure - in its words; nothing is left of a look."""
    hub = stand  # noqa: F811
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: Path(FFMPEG))
    base = torch_engines.home()
    source_id = a_video_job(hub, side=96)  # 72 frames: 48 of a moving picture, then 24 of red
    where = {"from_job": source_id, "share": 0.68, "x": 0.25, "y": 0.75}  # frame 48: red
    refused = hub.get("/v1/visual/improve/outline", params=where)
    assert refused.status_code == 422 and "«Выделение предмета» не установлено" in refused.json()["detail"]
    hub.post("/v1/enhance/parts/select")
    assert wait_state(hub, "ready", "missing")["state"] == "ready"
    assert hub.get("/v1/visual/improve/outline", params=where | {"x": 1.5}).status_code == 422
    assert hub.get("/v1/visual/improve/outline", params=where | {"from_job": "nothing"}).status_code == 404

    plain = hub.get("/v1/visual/improve/frame", params={"from_job": source_id, "share": 0.68})
    red, green, blue = middle(plain.content, tmp_path / "plain.jpg")
    assert red > 200 and green < 60 and blue < 60  # the frame itself: red
    seen = hub.get("/v1/visual/improve/outline", params=where)
    assert seen.status_code == 200 and seen.headers["content-type"] == "image/jpeg", seen.text
    red, green, blue = middle(seen.content, tmp_path / "seen.jpg")
    assert abs(red - 128) < 12 and abs(green - 128) < 12 and abs(blue - 128) < 12  # what the engine made of it
    run = hub.engine()[-1]
    assert value(run["args"], "--device") == "cpu" and value(run["args"], "--at") == "0"  # one frame, the processor
    assert value(run["args"], "--x") == "0.2500" and value(run["args"], "--y") == "0.7500"
    assert "--masks" not in run["args"] and run["isolated"] and Path(run["cwd"]) == base / "select" / "home"
    given = Path(value(run["args"], "--frames"))
    assert not given.exists() and not given.parent.exists()  # nothing left of the look
    assert not hub.get("/v1/visual/jobs").json()["jobs"][1:]  # no job of the queue: the source alone is there

    pid_file = tmp_path / "engine-child.pid"
    monkeypatch.setenv("FAKE_ENGINE_SLOW", "60")
    monkeypatch.setenv("FAKE_ENGINE_CHILD", str(pid_file))
    first = []
    asking = threading.Thread(target=lambda: first.append(hub.get("/v1/visual/improve/outline", params=where)))
    asking.start()
    deadline = time.monotonic() + 30
    while not pid_file.is_file() and time.monotonic() < deadline:
        time.sleep(0.05)
    child = int(pid_file.read_text())
    monkeypatch.delenv("FAKE_ENGINE_SLOW")
    began = time.monotonic()
    second = hub.get("/v1/visual/improve/outline", params=where | {"x": 0.5})  # clicked elsewhere meanwhile
    asking.join(30)
    assert second.status_code == 200 and time.monotonic() - began < 20, second.text
    assert first and first[0].status_code == 409 and "остановлено" in first[0].json()["detail"]
    assert not psutil.pid_exists(child)  # the look before: its engine killed with what it started
    assert value(hub.engine()[-1]["args"], "--x") == "0.5000"

    monkeypatch.setenv("FAKE_ENGINE_FAIL", "ModuleNotFoundError: No module named 'sam2'")
    broken = hub.get("/v1/visual/improve/outline", params=where)
    assert broken.status_code == 502 and "No module named 'sam2'" in broken.json()["detail"]


def test_a_program_of_the_engines_runs_in_a_job_of_its_own_and_tells_a_chip_too_small(tmp_path):
    """M3.3, found on a Mac: uv and an engine's Python were started in the hub's own session - a Mac's job takes only
    a process that leads a session of its own (ending it ends all in it): it refused them and the hub said «внутренняя
    ошибка». Each starts in a session of its own now (Windows: its job, as before) - one that ends at once too. A Mac's
    PyTorch out of the chip's memory (MPS) is said as a card's is - in the chip's words on a Mac."""

    def started(*args, env=None):
        return torch_engines._started([sys.executable, str(FAKE_ENGINE), *args], env=os.environ | (env or {}),
                                      cwd=tmp_path, cancel=threading.Event(), timeout=60,
                                      failed="«{name}» не справилось: {said}", name="test",
                                      short=torch_engines.OUT_OF_CARD, scratch=tmp_path / "tmp")  # fmt: skip

    assert json.loads(started("--check").splitlines()[-1])["cuda"]
    for _ in range(5):  # one ended before it joined the job
        assert torch_engines._started([sys.executable, "-c", "pass"], env=dict(os.environ), cwd=tmp_path,
                                      cancel=threading.Event(), timeout=60, failed="{name}: {said}", name="test",
                                      scratch=tmp_path / "tmp") == ""  # fmt: skip
    mps = ("RuntimeError: MPS backend out of memory (MPS allocated: 9.10 GB, other allocations: 1.20 GB, max allowed: "
           "10.70 GB). Tried to allocate 512.00 MB on private pool.")  # fmt: skip
    for words in ("oom", mps):
        with pytest.raises(torch_engines.EngineError) as short:
            started("--frames", str(tmp_path), env={"FAKE_ENGINE_FAIL": words})
        assert ("памяти графике чипа" if MAC else "памяти видеокарты") in str(short.value), words


def going(pid):
    """The process still runs - an end not yet collected (a zombie) is an end."""
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


@pytest.mark.skipif(os.name == "nt", reason="a Mac's job: a session")
def test_a_process_that_has_ended_before_it_joins_a_macs_job_is_held_by_its_sessions_number(tmp_path):
    """M3.3: a Mac gives no session for a process that has ended and is not yet waited for (os.getsid: ESRCH) - the
    job took that for one that leads none and refused it. Its session is held by its number now: what it started and
    left in it goes with the job. One in the hub's own session is still refused."""
    pid_file = tmp_path / "child.pid"
    leaves = ("import subprocess, sys; child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])"
              f"; open({str(pid_file)!r}, 'w').write(str(child.pid))")  # fmt: skip
    process = subprocess.Popen([sys.executable, "-c", leaves], start_new_session=True)
    deadline = time.monotonic() + 30
    while psutil.Process(process.pid).status() != psutil.STATUS_ZOMBIE:
        assert time.monotonic() < deadline
        time.sleep(0.02)
    child = int(pid_file.read_text())
    with winjob.Job(None) as job:
        job.add(process)
        assert job.active() == 1
        job.kill()
        deadline = time.monotonic() + 15
        while going(child):
            assert time.monotonic() < deadline, "what the ended process started is still going"
            time.sleep(0.02)
    process.wait()
    within = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        with winjob.Job(None) as job, pytest.raises(OSError):
            job.add(within)
    finally:
        within.kill()
        within.wait()


@pytest.mark.skipif(not MAC, reason="a Mac's uv, Python and PyTorch")
def test_a_macs_engines_are_put_in_with_its_own_uv_python_and_pytorch():
    """M3.3: on a Mac uv is its release's build for macOS arm64 (a tar.gz, pinned by size and sha256), its Python
    python-build-standalone's for macOS (bin/python3), an environment's Python in bin/; PyTorch and torchvision are
    PyPI's wheels for macOS arm64 - the same versions as Windows' CUDA ones, pinned by address, size and sha256."""
    assert torch_engines.UV == {
        "url": "https://github.com/astral-sh/uv/releases/download/0.13.9/uv-aarch64-apple-darwin.tar.gz",
        "name": "uv-aarch64-apple-darwin.tar.gz", "size": 14554974,
        "sha256": "5aeca67f2283f75235de40d0bd9c0a5bbc5fce23b6d48b3bf9fa1b2db08382ca"}  # fmt: skip
    base = Path("/afo/torch")
    assert torch_engines.uv_exe(base) == base / "uv" / "uv"
    assert torch_engines.python_of(base, "select") == base / "select" / "env" / "bin" / "python"
    assert torch_engines.PYTHON_SIZE == 25748717
    assert [(t["name"], t["size"], t["sha256"]) for t in torch_engines.TORCH] == [
        ("torch", 73611154, "a3f16a58a9a800f589b26d47ee15aca3acf065546137fc2af039876135f4c760"),
        ("torchvision", 1856885, "7266871daca00ad46d1c073e55d972179d12a58fa5c9adec9a3db9bbed71284a")]  # fmt: skip
    assert all(t["url"].startswith("https://files.pythonhosted.org/packages/") and t["url"].endswith(
        "macosx_11_0_arm64.whl") for t in torch_engines.TORCH)  # fmt: skip
    assert "2.8.0" in torch_engines.TORCH[0]["url"] and "0.23.0" in torch_engines.TORCH[1]["url"]


class Backend:
    """What select.py asks of PyTorch's devices - a card's CUDA, a Mac's MPS."""

    def __init__(self, available):
        self.available = available

    def is_available(self):
        return self.available


def test_sam_follows_the_object_on_a_cards_cuda_or_a_macs_mps():
    """M3.3: SAM 2.1 runs where PyTorch sees a device: an NVIDIA card (CUDA, in bfloat16), else a Mac's chip (MPS, in
    float32 - SAM's own way there: its autocast is CUDA's); neither - the look says so (exit 3)."""
    spec = importlib.util.spec_from_file_location("select_script", torch_engines.SCRIPTS / "select.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    def torch(cuda, mps):
        return type("Torch", (), {"cuda": Backend(cuda), "backends": type("B", (), {"mps": Backend(mps)})})

    assert script.device(torch(True, False)) == "cuda" and script.device(torch(True, True)) == "cuda"
    assert script.device(torch(False, True)) == "mps"
    assert script.device(torch(False, False)) == ""

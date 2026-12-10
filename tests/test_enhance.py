"""«Улучшить ролик» (stage 54): its programs fetched as parts, and run. A real hub, stand-ins of GitHub and Hugging
Face, and a stand-in of the programs - a real process that writes real files (tests/fake_enhance.py)."""

import asyncio
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

from common.paths import engines_home, models_home
from hub import engines, enhance, ffmpeg, hf
from tests.test_visual import hub  # noqa: F401 - the Studio's stand

FFMPEG = shutil.which("ffmpeg")

FAKE = Path(__file__).with_name("fake_enhance.py")
RIFE_ROOT = "rife-ncnn-vulkan-refs/heads/master-windows/"  # as TNTwise's archive nests it (54.1)
MAC = sys.platform == "darwin"
RIFE, SHARP = enhance.PARTS["smooth"]["program"], enhance.PARTS["sharp"]["program"]  # (M3.3) a Mac's: no «.exe»
RUNTIME = [] if MAC else ["vcomp140.dll"]  # what a Windows program needs beside it


def archive(files, programs=()):
    """A zip; `programs` - made on Unix with the bit to run (TNTwise's for a Mac, M3.3); the others without it, as a
    zip made on Windows (Real-ESRGAN's for a Mac too)."""
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as zf:
        for name in files:
            entry = zipfile.ZipInfo(name)
            entry.create_system, entry.external_attr = (3, 0o100755 << 16) if name in programs else (0, 0)
            zf.writestr(entry, b"MZ" + name.encode())
    return data.getvalue()


SD_ARCHIVE = enhance.PARTS["detail"]["files"][0]["name"]
ARCHIVES = {  # name -> (its repo and tag, its bytes, whether GitHub gives its sum)
    "windows.zip": ("TNTwise/rife-ncnn-vulkan", "20250112", archive(
        [RIFE_ROOT + n for n in ("rife-ncnn-vulkan.exe", "vcomp140.dll", "LICENSE", "README.md",
                                 "rife-v4.26/flownet.param", "rife-v4.26/flownet.bin", "rife-v4.25/flownet.bin")]),
        False),
    "realesrgan-ncnn-vulkan-20220424-windows.zip": ("xinntao/Real-ESRGAN", "v0.2.5.0", archive(
        ["realesrgan-ncnn-vulkan.exe", "vcomp140.dll", "input.jpg", "models/realesrgan-x4plus.param",
         "models/realesrgan-x4plus.bin", "models/realesr-animevideov3-x2.bin"]), False),
    # (M3.3) a Mac's: RIFE's in its folder `macos/`, its program with the bit to run; Real-ESRGAN's flat, without it
    "macos.zip": ("TNTwise/rife-ncnn-vulkan", "20250112", archive(
        ["macos/" + n for n in ("rife-ncnn-vulkan", "LICENSE", "rife-v4.26/flownet.param", "rife-v4.26/flownet.bin",
                                "rife-v4.25/flownet.bin")], programs=("macos/rife-ncnn-vulkan",)), False),
    "realesrgan-ncnn-vulkan-20220424-macos.zip": ("xinntao/Real-ESRGAN", "v0.2.5.0", archive(
        ["realesrgan-ncnn-vulkan", "input.jpg", "README_macos.md", "models/realesrgan-x4plus.param",
         "models/realesrgan-x4plus.bin", "models/realesr-animevideov3-x2.bin"]), False),
    SD_ARCHIVE: (engines.SD_CPP, enhance.SD_TAG, archive(["sd-cli.exe", "sd-server.exe", "ggml-cuda.dll"]), True),
    engines.SD_RUNTIME: (engines.SD_CPP, enhance.SD_TAG, archive(enhance.RUNTIME_DLLS), True),
}  # fmt: skip
WEIGHTS = {spec["path"]: spec["role"].encode() * 70000 for spec in enhance.weights("detail")}


class FakeSources(BaseHTTPRequestHandler):
    """GitHub's releases of the three programs with their archives, and RelayVSR's files on Hugging Face."""

    port = 0
    corrupt: ClassVar[set] = set()  # the archives that come with a wrong byte
    asked: ClassVar[list] = []
    slow = 0.0  # seconds an archive takes to come, in pieces; 0 - at once

    def log_message(self, *args):
        pass

    def _send(self, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        if not self.slow or kind == "application/json":
            self.wfile.write(data)
            return
        step = max(1, len(data) // 20)
        for at in range(0, len(data), step):
            self.wfile.write(data[at : at + step])
            self.wfile.flush()
            time.sleep(self.slow / 20)

    def do_GET(self):
        type(self).asked.append(self.path)
        url = f"http://127.0.0.1:{self.port}/download/"
        for repo, tag in {(r, t) for r, t, _d, _s in ARCHIVES.values()}:
            if self.path == f"/repos/{repo}/releases/tags/{tag}":
                assets = [{"name": name, "size": len(data), "browser_download_url": url + name,
                           "digest": "sha256:" + hashlib.sha256(data).hexdigest() if summed else None}
                          for name, (r, t, data, summed) in ARCHIVES.items() if (r, t) == (repo, tag)]  # fmt: skip
                return self._send({"tag_name": tag, "assets": assets})
        if self.path.startswith("/download/") and (name := self.path.removeprefix("/download/")) in ARCHIVES:
            data = ARCHIVES[name][2]
            return self._send(b"X" + data[1:] if name in self.corrupt else data, "application/zip")
        for spec in enhance.weights("detail"):
            if self.path == f"/{spec['hf']}/resolve/{spec['revision']}/{spec['path']}":
                return self._send(WEIGHTS[spec["path"]], "application/octet-stream")
        self.send_response(404)
        self.end_headers()


@pytest.fixture
def stand(hub, monkeypatch, tmp_path):  # noqa: F811
    """The hub with the stand-ins: GitHub, Hugging Face, the programs; the pins - the stand-ins' files'; a card of 16
    GB; what the programs were asked - `hub.asked()`."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeSources)
    FakeSources.port, FakeSources.corrupt, FakeSources.asked, FakeSources.slow = server.server_port, set(), [], 0.0
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv(hf.BASE_ENV, f"http://127.0.0.1:{server.server_port}")
    by_name = {name: data for name, (_r, _t, data, _s) in ARCHIVES.items()}
    for part, spec in enhance.PARTS.items():
        if enhance.on_torch(part):  # (56) an engine on PyTorch: tests/test_torch_engines.py
            continue
        files = tuple(f | {"size": len(by_name[f["name"]]), "sha256": hashlib.sha256(by_name[f["name"]]).hexdigest()}
                      if "repo" in f else
                      f | {"size": len(WEIGHTS[f["path"]]), "sha256": hashlib.sha256(WEIGHTS[f["path"]]).hexdigest()}
                      for f in spec["files"])  # fmt: skip
        monkeypatch.setitem(enhance.PARTS, part, spec | {"files": files})
    monkeypatch.setattr(enhance, "command", lambda program: [sys.executable, str(FAKE), program.name])
    monkeypatch.setattr(enhance, "TICK_S", 0.05)
    log = tmp_path / "programs.jsonl"
    monkeypatch.setenv("FAKE_ENHANCE_LOG", str(log))
    hub.app.state.enhance.machine = lambda: {"build": "cuda12", "memory_gib": 15.9}
    hub.asked = lambda: [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.is_file() \
        else []  # fmt: skip
    yield hub
    server.shutdown()


def part(state, name):
    return next(p for p in state["parts"] if p["id"] == name)


def wait_part(hub, name, *states, timeout=20.0):  # noqa: F811
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = part(hub.get("/v1/enhance").json(), name)
        if found["state"] in states:
            return found
        time.sleep(0.05)
    raise AssertionError(f"{name} is still {found}")


def install(hub, name):  # noqa: F811
    assert hub.post(f"/v1/enhance/parts/{name}").status_code == 200
    return wait_part(hub, name, "ready", "missing")


def test_download_of_an_improving_part_pressed_twice_at_once_is_one_download(stand):
    """The Studio's audit, Б19 (two «Скачать») - «Улучшить ролик»'s parts, as the sound's: two requests in the same
    instant both saw «not fetched» and both began - two downloads into one file. Now one."""
    hub = stand  # noqa: F811
    service = hub.app.state.enhance

    async def twice():
        return await asyncio.gather(service.install("smooth"), service.install("smooth"))

    hub.portal.call(twice)
    assert wait_part(hub, "smooth", "ready", "missing")["state"] == "ready"
    asked = [p for p in FakeSources.asked if p.endswith("macos.zip" if MAC else "windows.zip")]  # RIFE's (M3.3)
    assert len(asked) == 1, asked  # the old code: 2


def files_in(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def test_the_programs_that_improve_a_video_are_fetched_as_parts_and_keep_only_what_they_run(stand):
    """54.2: «Скачать» fetches a part's archive (pinned by size and sha256: RIFE's and Real-ESRGAN's have no sum on
    GitHub - ours is checked), keeps of it the program and the model it runs, and nothing of the download. RelayVSR's
    part is the newer sd.cpp build - its CUDA libraries linked from the filming build's folder, their archive not
    fetched - and the weights; on a card of less than 16 GB it is not offered. A wrong byte - said, nothing put in."""
    hub = stand  # noqa: F811
    service = hub.app.state.enhance
    was = hub.get("/v1/enhance").json()
    sizes = {name: len(data) for name, (_r, _t, data, _s) in ARCHIVES.items()}
    weights = sum(len(w) for w in WEIGHTS.values())
    assert [(p["id"], p["state"], p["size"]) for p in was["parts"][:3]] == [
        ("smooth", "missing", sizes[enhance.PARTS["smooth"]["files"][0]["name"]]),
        ("sharp", "missing", sizes[enhance.PARTS["sharp"]["files"][0]["name"]]),
        ("detail", "missing", sizes[SD_ARCHIVE] + sizes[engines.SD_RUNTIME] + weights)]  # fmt: skip
    # (56, 58, 59, 57) the engines on PyTorch after them
    assert [p["id"] for p in was["parts"][3:]] == ["select", "replace", "depth", "camera", "lips"]
    assert hub.post("/v1/enhance/parts/sparkle").status_code == 404

    FakeSources.corrupt = {enhance.PARTS["smooth"]["files"][0]["name"]}
    broken = install(hub, "smooth")
    assert broken["state"] == "missing" and "sha256" in broken["error"]
    assert enhance.find(service.tools, "smooth") is None and not (service.tools / "enhance" / "smooth.part").exists()
    FakeSources.corrupt = set()
    assert install(hub, "smooth")["state"] == "ready"
    assert files_in(enhance.folder(service.tools, "smooth")) == sorted(
        ["LICENSE", RIFE, "rife-v4.26/flownet.bin", "rife-v4.26/flownet.param", *RUNTIME])  # fmt: skip
    assert not (service.tools / "downloads" / "enhance" / "smooth").exists()
    told = [payload for kind, payload in hub.seen if kind == "enhance.changed"]
    assert any(part(p, "smooth")["state"] == "loading" for p in told) and part(told[-1], "smooth")["state"] == "ready"

    assert install(hub, "sharp")["state"] == "ready"
    assert files_in(enhance.folder(service.tools, "sharp")) == sorted(
        ["models/realesrgan-x4plus.bin", "models/realesrgan-x4plus.param", SHARP, *RUNTIME])  # fmt: skip
    if os.name != "nt":  # (M3.3) each program ready to run - Real-ESRGAN's zip for a Mac gives it no bit to run
        for name, program in (("smooth", RIFE), ("sharp", SHARP)):
            assert os.access(enhance.folder(service.tools, name) / program, os.X_OK), name

    filming = engines_home() / "stable-diffusion.cpp" / f"{engines.SD_TAG}-cuda12"  # the filming build's libraries
    filming.mkdir(parents=True)
    for name in enhance.RUNTIME_DLLS:
        (filming / name).write_bytes(b"MZ" + name.encode())
    assert part(hub.get("/v1/enhance").json(), "detail")["size"] == sizes[SD_ARCHIVE] + weights
    FakeSources.asked.clear()
    assert install(hub, "detail")["state"] == "ready"
    assert not any(engines.SD_RUNTIME in path for path in FakeSources.asked)
    built = enhance.folder(service.tools, "detail")
    assert files_in(built) == sorted(["ggml-cuda.dll", "sd-cli.exe", "sd-server.exe", *enhance.RUNTIME_DLLS])
    assert (built / "cudart64_12.dll").stat().st_ino == (filming / "cudart64_12.dll").stat().st_ino  # a hard link
    for spec in enhance.weights("detail"):
        assert enhance.weight_file(models_home(), spec).read_bytes() == WEIGHTS[spec["path"]]

    assert hub.delete("/v1/enhance/parts/detail").json()["parts"][2]["state"] == "missing"
    assert not built.exists() and not any(enhance.weight_file(models_home(), w).exists()
                                          for w in enhance.weights("detail"))  # fmt: skip
    engines.remove_tree(filming)  # no filming build: the libraries' own archive
    assert install(hub, "detail")["state"] == "ready"
    assert any(engines.SD_RUNTIME in path for path in FakeSources.asked)
    assert (built / "cublasLt64_12.dll").read_bytes() == b"MZcublasLt64_12.dll"

    service.machine = lambda: {"build": "vulkan", "memory_gib": 16.0, "card": "Radeon"}
    hub.delete("/v1/enhance/parts/detail")
    small = part(hub.get("/v1/enhance").json(), "detail")
    assert small["state"] == "unavailable" and "NVIDIA" in small["why"]
    refused = hub.post("/v1/enhance/parts/detail")
    assert refused.status_code == 422 and "NVIDIA" in refused.json()["detail"]


@pytest.mark.skipif(not MAC, reason="a Mac's builds of the programs")
def test_a_macs_programs_are_the_same_releases_builds_for_macos():
    """M3.3: on a Mac «Плавность» and «Быстрое увеличение» are the same releases' builds for macOS, pinned by size and
    sha256 (taken 2026-12-05, GitHub gives no sum for them: universal programs - arm64 among them, not through
    Rosetta -, MoltenVK built in, only the system's frameworks); the programs without «.exe», no Windows library
    beside; what is kept - the program and the model it runs."""
    smooth, sharp = enhance.PARTS["smooth"], enhance.PARTS["sharp"]
    assert smooth["program"] == "rife-ncnn-vulkan" and sharp["program"] == "realesrgan-ncnn-vulkan"
    assert smooth["keep"] == ("rife-ncnn-vulkan", "LICENSE", f"{enhance.RIFE_MODEL}/*")
    assert sharp["keep"] == ("realesrgan-ncnn-vulkan", f"models/{enhance.SHARP_MODEL}.*")
    rife = {"repo": "TNTwise/rife-ncnn-vulkan", "tag": "20250112", "name": "macos.zip", "size": 830643776,
            "sha256": "543bf845a6160d8ad29a10c2b7a0713e78781dc2505c62185f7d14c3265bb4c0"}  # fmt: skip
    esrgan = {"repo": "xinntao/Real-ESRGAN", "tag": "v0.2.5.0", "size": 51817124,
              "name": "realesrgan-ncnn-vulkan-20220424-macos.zip",
              "sha256": "e0ad05580abfeb25f8d8fb55aaf7bedf552c375b5b4d9bd3c8d59764d2cc333a"}  # fmt: skip
    assert smooth["files"] == (rife,) and sharp["files"] == (esrgan,)


def test_a_macs_chip_is_refused_in_words_what_wants_an_nvidia_card_before_its_licence_is_asked(stand):
    """M3.3: a Mac's chip (`unified`, the installer's look) runs RIFE and Real-ESRGAN (Vulkan through MoltenVK) and
    SAM 2.1 (PyTorch on MPS) - from 8 GB of the chip's memory; RelayVSR and the other engines on PyTorch want CUDA:
    they are «unavailable» in words, and their «Скачать» is refused in them before anything is fetched - MuseTalk's
    licence (62) not asked first: a part that cannot work here is no question of the person's."""
    hub = stand  # noqa: F811
    service = hub.app.state.enhance
    service.machine = lambda: {"build": "metal", "memory_gib": 10.7, "unified": True, "card": "Apple M4"}
    parts = {p["id"]: p for p in hub.get("/v1/enhance").json()["parts"]}
    assert {k for k, p in parts.items() if p["state"] == "missing"} == {"smooth", "sharp", "select"}
    for name in ("detail", "replace", "depth", "camera", "lips"):
        assert parts[name]["state"] == "unavailable" and "на Mac — нет" in parts[name]["why"], name
        refused = hub.post(f"/v1/enhance/parts/{name}")
        assert refused.status_code == 422 and "на Mac — нет" in refused.json()["detail"], name
    assert not FakeSources.asked
    service.machine = lambda: {"build": "metal", "memory_gib": 5.3, "unified": True, "card": "Apple M2"}
    small = part(hub.get("/v1/enhance").json(), "select")
    assert small["state"] == "unavailable" and "8 ГБ" in small["why"] and "NVIDIA" not in small["why"]
    assert part(hub.get("/v1/enhance").json(), "smooth")["state"] == "missing"


def test_a_parts_download_tells_its_speed(stand):
    """«Стабилизация» 2026-11-27, «у "Улучшить" нет скорости скачивания»: a part's download told its percent alone;
    now its speed too - bytes a second over its last seconds (`hf.measure`) -, the window's «МБ/с» and time left. Its
    next stage, or one begun again (`got` going back), begins it anew; a part no longer coming says none."""
    hub = stand  # noqa: F811
    FakeSources.slow = 2.0  # the archive comes over two seconds
    assert install(hub, "smooth")["state"] == "ready"
    told = [part(p, "smooth") for kind, p in hub.seen if kind == "enhance.changed"]
    going = [p for p in told if p["state"] == "loading" and p["got"]]
    assert going and max(p["speed"] for p in going) > 0, going
    assert told[-1]["speed"] == 0

    load = {"got": 0}
    assert hf.measure(load, 100.0) == 0.0
    load["got"] = 4_000_000
    assert hf.measure(load, 100.5) == 0.0  # under a second: not yet
    load["got"] = 10_000_000
    assert hf.measure(load, 101.0) == 10_000_000.0
    for second in range(2, 8):  # over the last few seconds only: an older stretch is let go
        load["got"] += 2_000_000 if second < 5 else 1_000_000
        hf.measure(load, 100.0 + second)
    assert 1_000_000 <= load["speed"] < 1_500_000
    load["got"] = 1_000  # the next stage
    assert hf.measure(load, 108.0) == 0.0


def test_a_part_whose_licence_forbids_commercial_use_is_fetched_only_with_the_persons_consent(stand, monkeypatch):
    """62 (the user's word 2026-11-21): a part that says its licence forbids commercial use (`commercial` False) - its
    «Скачать» refused before anything is fetched, 409 with the code the window asks by; with «Понимаю, скачать»
    (`licence_ok`) - fetched as any other; the others are not asked about."""
    hub = stand  # noqa: F811
    monkeypatch.setitem(enhance.PARTS, "sharp", enhance.PARTS["sharp"] | {"commercial": False})
    refused = hub.post("/v1/enhance/parts/sharp")
    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert (detail["code"], detail["name"], detail["licence"]) == ("licence", "Быстрое увеличение", "BSD-3-Clause")
    assert not FakeSources.asked and part(hub.get("/v1/enhance").json(), "sharp")["state"] == "missing"
    assert hub.post("/v1/enhance/parts/sharp", json={"licence_ok": False}).status_code == 409
    assert hub.post("/v1/enhance/parts/sharp", json={"licence_ok": True}).status_code == 200
    assert wait_part(hub, "sharp", "ready", "missing")["state"] == "ready"
    assert install(hub, "smooth")["state"] == "ready"  # MIT: not asked


def test_a_part_runs_its_program_in_its_folder_and_stop_kills_it(stand, tmp_path, monkeypatch):
    """54.2: a piece is made by the part's program - a real process, in the program's folder (its model lies there);
    «Стоп» kills it at once; its failure is said in its words; a card too small for RelayVSR is said plainly; a part
    not fetched is said so."""
    hub = stand  # noqa: F811
    service = hub.app.state.enhance
    source, target = tmp_path / "in", tmp_path / "out"
    source.mkdir()
    target.mkdir()
    for n in range(1, 4):
        (source / f"{n:06d}.png").write_bytes(b"frame %d" % n)

    def run(name, args, stop_after=None):
        async def go():
            cancel = asyncio.Event()
            if stop_after is not None:
                asyncio.get_running_loop().call_later(stop_after, cancel.set)
            return await service.run(name, args, cancel)

        return hub.portal.call(go)

    with pytest.raises(enhance.EnhanceError) as missing:
        run("smooth", enhance.smooth_args(source, target, 7))
    assert missing.value.status == 422 and "Плавность" in str(missing.value)
    install(hub, "smooth")
    run("smooth", enhance.smooth_args(source, target, 7))
    # (58) frame k is at k × 3 / 7 of the inputs - where the real RIFE puts them
    assert [f.read_bytes() for f in sorted(target.iterdir())] == [b"frame %d" % n for n in (1, 1, 1, 2, 2, 3, 3)]
    asked = hub.asked()[-1]
    assert asked["program"] == RIFE and Path(asked["cwd"]) == enhance.folder(service.tools, "smooth")
    assert asked["args"][asked["args"].index("-m") + 1] == enhance.RIFE_MODEL

    monkeypatch.setenv("FAKE_ENHANCE_SLOW", "30")
    began = time.monotonic()
    with pytest.raises(enhance.EnhanceError, match="остановлено"):
        run("smooth", enhance.smooth_args(source, target, 7), stop_after=0.5)
    assert time.monotonic() - began < 10
    monkeypatch.delenv("FAKE_ENHANCE_SLOW")

    monkeypatch.setenv("FAKE_ENHANCE_FAIL", "vkCreateDevice failed -3")
    with pytest.raises(enhance.EnhanceError) as failed:
        run("smooth", enhance.smooth_args(source, target, 7))
    assert failed.value.status == 502 and "vkCreateDevice failed -3" in str(failed.value)

    install(hub, "detail")
    monkeypatch.setenv("FAKE_ENHANCE_FAIL", "oom")
    with pytest.raises(enhance.EnhanceError, match="не хватило памяти видеокарты"):
        run("detail", enhance.detail_args(models_home(), source, target, frames=3, fps=24))
    monkeypatch.delenv("FAKE_ENHANCE_FAIL")
    out = tmp_path / "up"
    out.mkdir()
    run("detail", enhance.detail_args(models_home(), source, out, frames=3, fps=24))
    assert sorted(f.name for f in out.iterdir()) == ["000001.png", "000002.png", "000003.png"]
    asked = hub.asked()[-1]["args"]
    assert asked[asked.index("--vsr-window-size") + 1] == "3"  # the window takes the whole piece (54.1)


def two_shots(target, side=64):
    """A video as a film may be: 48 frames of a moving picture, a hard cut, 24 frames of red - 24 a second, a tone of
    440 Hz all along."""
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc=size={side}x{side}:rate=24:duration=2", "-f", "lavfi", "-i",
                    f"color=c=red:size={side}x{side}:rate=24:duration=1", "-f", "lavfi", "-i",
                    "sine=frequency=440:sample_rate=48000:duration=3", "-filter_complex",
                    "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-pix_fmt",
                    "yuv420p", "-g", "1", "-c:a", "aac", str(target)], check=True, timeout=60)  # fmt: skip


def described(video):
    """What ffmpeg says of a video: its frames a second, its size, whether it has sound, its length."""
    said = subprocess.run([FFMPEG, "-hide_banner", "-i", str(video)], capture_output=True, timeout=60,
                          check=False).stderr.decode("utf-8", "replace")  # fmt: skip
    picture = re.search(r"Video: .*?, (\d+)x(\d+).*?, ([\d.]+) fps", said)
    hours, minutes, seconds = re.search(r"Duration: (\d+):(\d+):([\d.]+)", said).groups()
    return {"fps": float(picture.group(3)), "size": (int(picture.group(1)), int(picture.group(2))),
            "sound": " Audio: " in said, "seconds": int(hours) * 3600 + int(minutes) * 60 + float(seconds)}  # fmt: skip


def frames_of(video, into):
    into.mkdir()
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(video), "-fps_mode", "passthrough",
                    str(into / "%d.png")], check=True, timeout=60)  # fmt: skip
    return sorted(into.iterdir(), key=lambda f: int(f.stem))


def red(frame):
    from PySide6.QtGui import QImage

    image = QImage(str(frame))
    pixel = image.pixelColor(image.width() // 2, image.height() // 2)
    return pixel.red() > 200 and pixel.green() < 60 and pixel.blue() < 60


def make(hub, source, target, *, stop_after=None, **how):  # noqa: F811
    shares = []

    async def told(share):
        shares.append(share)

    async def go():
        cancel = asyncio.Event()
        if stop_after is not None:
            asyncio.get_running_loop().call_later(stop_after, cancel.set)
        return await hub.app.state.enhance.make(source, target, cancel, ffmpeg=Path(FFMPEG), told=told, **how)

    hub.portal.call(go)
    return shares


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_a_video_is_made_smoother_or_slower_shot_by_shot_and_keeps_its_sound(stand, tmp_path, monkeypatch):
    """54.3: «60 кадров в секунду» - ffmpeg takes the video apart into frames, finds where a new shot begins, RIFE
    makes the frames between shot by shot (none across the cut), ffmpeg puts them together at 60 a second, the
    video's sound with them; the same length. «Замедлить ×4» - four times the frames at the video's own rate, four
    times longer, without sound. «Стоп» - nothing is left, not even the frames."""
    hub = stand  # noqa: F811
    source = tmp_path / "two-shots.mp4"
    two_shots(source)
    assert ffmpeg.cuts(Path(FFMPEG), source) == [48]  # the red shot begins at frame 48
    install(hub, "smooth")

    smooth = tmp_path / "smooth.mp4"
    assert make(hub, source, smooth, fps=24, motion="fps60") == [0.5, 1.0]  # told after each shot
    asked = [a["args"] for a in hub.asked() if a["program"] == RIFE]
    assert [a[a.index("-n") + 1] for a in asked] == ["120", "60"]  # 48 frames → 2 s at 60; 24 → 1 s
    shown = described(smooth)
    assert shown["fps"] == 60 and shown["sound"] and abs(shown["seconds"] - 3.0) < 0.1
    frames = frames_of(smooth, tmp_path / "smooth")
    assert len(frames) == 180 and not red(frames[119]) and red(frames[120])  # the cut where it was: none across
    assert not list(tmp_path.glob(".*.work"))

    slow = tmp_path / "slow.mp4"
    make(hub, source, slow, fps=24, motion="slow4")
    shown = described(slow)
    assert shown["fps"] == 24 and not shown["sound"] and abs(shown["seconds"] - 12.0) < 0.1
    assert len(frames_of(slow, tmp_path / "slow")) == 288

    with pytest.raises(enhance.EnhanceError, match="уже 60"):
        make(hub, smooth, tmp_path / "again.mp4", fps=60, motion="fps60")
    monkeypatch.setenv("FAKE_ENHANCE_SLOW", "30")
    stopped = tmp_path / "stopped.mp4"
    began = time.monotonic()
    with pytest.raises(enhance.EnhanceError, match="остановлено"):
        make(hub, source, stopped, fps=24, motion="fps60", stop_after=1.0)
    assert time.monotonic() - began < 15
    assert not stopped.exists() and not list(tmp_path.glob(".*.work")) and not list(tmp_path.glob("*.part"))


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_a_video_is_made_twice_as_large_piece_by_piece_then_smoother(stand, tmp_path, monkeypatch):
    """54.4: «Увеличить ×2» - fast: Real-ESRGAN makes each frame of a piece four times larger and ffmpeg brings the
    piece to twice at once; with details: RelayVSR, its window the whole piece. Pieces go shot by shot, a long shot in
    even pieces; the video's sound stays. Larger and smoother at once: enlarged first, then the frames between - at
    the new size. A video larger than RelayVSR fits on the card - said, the fast way named."""
    hub = stand  # noqa: F811
    source = tmp_path / "two-shots.mp4"
    two_shots(source)
    install(hub, "smooth")
    install(hub, "sharp")
    install(hub, "detail")

    both = tmp_path / "both.mp4"
    shares = make(hub, source, both, fps=24, size="sharp", motion="fps60")
    assert shares == [0.25, 0.5, 0.75, 1.0]  # two pieces enlarged, two shots made smoother
    asked = hub.asked()
    assert [a["program"] for a in asked] == [SHARP] * 2 + [RIFE] * 2
    assert [a["args"][a["args"].index("-s") + 1] for a in asked[:2]] == ["4", "4"]
    shown = described(both)
    assert shown["size"] == (128, 128) and shown["fps"] == 60 and shown["sound"]
    frames = frames_of(both, tmp_path / "both")
    assert len(frames) == 180 and not red(frames[119]) and red(frames[120])
    assert not list(tmp_path.glob(".*.work"))

    monkeypatch.setattr(enhance, "PIECE_FRAMES", 20)  # a long shot in even pieces
    large = tmp_path / "large.mp4"
    make(hub, source, large, fps=24, size="detail")
    windows = [a["args"][a["args"].index("--vsr-window-size") + 1] for a in hub.asked()
               if a["program"] == "sd-cli.exe"]  # fmt: skip
    assert windows == ["16", "16", "16", "12", "12"]  # 48 frames in three, 24 in two: none across the cut
    shown = described(large)
    assert shown["size"] == (128, 128) and shown["fps"] == 24 and shown["sound"] and abs(shown["seconds"] - 3) < 0.1
    frames = frames_of(large, tmp_path / "large")
    assert len(frames) == 72 and not red(frames[47]) and red(frames[48])

    monkeypatch.setattr(enhance, "DETAIL_PIXELS", 64 * 64 - 1)
    with pytest.raises(enhance.EnhanceError, match="быстрое увеличение") as refused:
        make(hub, source, tmp_path / "too-large.mp4", fps=24, size="detail")
    assert refused.value.status == 422 and not list(tmp_path.glob(".*.work"))
    with pytest.raises(enhance.EnhanceError, match="выберите"):
        make(hub, source, tmp_path / "nothing.mp4", fps=24)


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_cleaning_old_pictures_leaves_the_folders_of_a_video_being_improved(stand, tmp_path, monkeypatch):
    """The Studio's audit, А5: the cleaning of old pictures (at the hub's start, every six hours, «Очистить сейчас»)
    removed every empty folder of data/media it met. «Улучшить» makes its folders before it fills them - the frames
    of a shot go into `.<video>.work/piece-out` only when RIFE has made them - so a cleaning in that time took the
    folder from under the program and the improvement failed; the same with a month's folder made before its first
    picture. Now the cleaning removes only the folders it emptied itself."""
    from hub import retention

    hub = stand  # noqa: F811
    source = tmp_path / "two-shots.mp4"
    two_shots(source)
    install(hub, "smooth")
    media = tmp_path / "media"
    target = media / "2026-12" / "improved.mp4"
    target.parent.mkdir(parents=True)
    old = media / "2026-01" / "old.png"
    old.parent.mkdir()
    old.write_bytes(b"x" * 100)
    long_ago = time.time() - 120 * 86400
    os.utime(old, (long_ago, long_ago))
    (media / "2027-01").mkdir()  # a month's folder just made: its first picture is on its way
    monkeypatch.setenv("FAKE_ENHANCE_SLOW", "2")
    ended = []

    def improve():
        try:
            ended.append(make(hub, source, target, fps=24, motion="fps60"))
        except Exception as exc:  # said below, in the test's own thread
            ended.append(exc)

    going = threading.Thread(target=improve)
    going.start()
    work = media / "2026-12" / ".improved.work"
    deadline = time.monotonic() + 30
    while not (work / "piece-out").is_dir():  # RIFE is at the first shot: nothing in its folder yet
        assert time.monotonic() < deadline and not ended, ended
        time.sleep(0.02)
    assert retention.prune_copies(media, "*/*", days=90, max_bytes=10**12) == 1
    assert not old.parent.exists()  # the month it emptied goes, as before
    assert (work / "piece-out").is_dir() and (work / "smooth").is_dir()  # the old code: both gone
    assert (media / "2027-01").is_dir()
    going.join(60)
    assert ended == [[0.5, 1.0]], ended  # the old code: the improvement failed
    assert described(target)["fps"] == 60 and not work.exists()


@pytest.mark.parametrize("whose", ["enhance", "sound"])
def test_what_a_program_of_the_studio_started_goes_with_it(whose, tmp_path, monkeypatch):
    """The Studio's audit, Б10 (the programs): the programs of «Улучшить» and of sound were started outside any job
    of Windows. Stopped, the program was killed - and what it had started itself lived on; a hub that died left
    the program itself at its work, for up to hours, the card and the files held. Now each runs in a job that is
    closed with it and with the hub: whatever it started goes too."""
    import psutil

    from hub import audio_cpp

    pid_file = tmp_path / "child.pid"
    monkeypatch.setenv("FAKE_ENHANCE_SLOW", "60")
    monkeypatch.setenv("FAKE_ENHANCE_CHILD", str(pid_file))
    for module in (enhance, audio_cpp):  # a real process that starts one of its own, and waits
        monkeypatch.setattr(module, "command", lambda program: [sys.executable, str(FAKE), program.name])
    program, halt, ended = tmp_path / "rife-ncnn-vulkan.exe", threading.Event(), []

    def work():
        try:
            if whose == "enhance":
                enhance.run(program, [], halt)
            else:
                audio_cpp._started(program, [], halt, 120.0)
        except Exception as exc:  # said below, in the test's own thread
            ended.append(exc)

    going = threading.Thread(target=work)
    going.start()
    deadline = time.monotonic() + 30
    while not (pid_file.is_file() and pid_file.read_text().strip()):
        assert time.monotonic() < deadline and not ended, ended
        time.sleep(0.05)
    child = int(pid_file.read_text())
    try:
        assert psutil.pid_exists(child)
        halt.set()
        going.join(40)
        assert len(ended) == 1 and isinstance(ended[0], enhance.Stopped | audio_cpp.Stopped), ended
        deadline = time.monotonic() + 10
        while psutil.pid_exists(child) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not psutil.pid_exists(child)  # the old code: it lived on for its minute
    finally:
        with contextlib.suppress(psutil.Error):
            psutil.Process(child).kill()


def a_video_job(hub, *, side=64):  # noqa: F811
    """A video the Studio filmed with sound, as it lies in data/media: the engine's WebM, its poster, its MP4."""
    visual, job_id = hub.app.state.visual, uuid.uuid4().hex[:12]
    (visual.media / "2026-11").mkdir(parents=True, exist_ok=True)
    two_shots(visual.media / f"2026-11/{job_id}.mp4", side)
    (visual.media / f"2026-11/{job_id}.webm").write_bytes(b"\x1a\x45\xdf\xa3 the engine's clip")
    (visual.media / f"2026-11/{job_id}.jpg").write_bytes(b"\xff\xd8\xff poster")
    hub.app.state.db.call(lambda conn: conn.execute(
        "INSERT INTO visual_jobs (id, kind, prompt, model_id, width, height, seed, status, file, fps, sound, frames) "
        "VALUES (?, 'video', 'a lamp', 'film', ?, ?, 1, 'done', ?, 24, 1, 72)",
        (job_id, side, side, f"2026-11/{job_id}.webm")))  # fmt: skip
    return job_id


def wait_job(hub, job_id, *statuses, timeout=30.0):  # noqa: F811
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = hub.get(f"/v1/visual/jobs/{job_id}").json()["job"]
        if found["status"] in statuses:
            return found
        time.sleep(0.05)
    raise AssertionError(f"{job_id} is still {found}")


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_an_improvement_waits_for_a_local_answer_going_on_and_its_stop_ends_the_wait(stand, monkeypatch):
    """The Studio's audit, Б11 - «Улучшить ролик», as a piece of sound (tests/test_sound.py): every model llama-swap
    holds is unloaded before its programs work on the card, and a local answer going on was cut by it. Now the unload
    waits for the answer; ✕ of the improvement ends the wait - nothing unloaded, the answer goes on."""
    from tests.test_visual import FakeDrawSwap, answering

    hub = stand  # noqa: F811
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: Path(FFMPEG))
    source_id = a_video_job(hub)
    install(hub, "smooth")
    FakeDrawSwap.steps_s = 0.1
    answer, _got = answering(hub, ["слово "] * 20)  # two seconds of an answer
    job_id = hub.post("/v1/visual/improve", json={"from_job": source_id, "motion": "fps60"}).json()["job"]["id"]
    done = wait_job(hub, job_id, "done", "failed", "cancelled")
    assert answer.result(20) == ("stop", "слово " * 20)  # the old code: «broken_off» and a part of it
    assert done["status"] == "done" and FakeDrawSwap.unloaded.count("unload") == 1  # unloaded - after it

    answer, got = answering(hub, ["слово "] * 200)  # twenty seconds
    waiting = hub.post("/v1/visual/improve", json={"from_job": source_id, "motion": "slow2"}).json()["job"]["id"]
    wait_job(hub, waiting, "running")
    time.sleep(0.5)
    began, came = time.monotonic(), len(got)
    assert hub.post(f"/v1/visual/jobs/{waiting}/cancel").status_code == 200
    stopped = wait_job(hub, waiting, "cancelled", "failed", "done")
    assert stopped["status"] == "cancelled" and stopped["error"] == "" and time.monotonic() - began < 3
    assert FakeDrawSwap.unloaded.count("unload") == 1 and not list(hub.app.state.visual.media.glob(f"*/{waiting}*"))
    time.sleep(0.5)
    assert len(got) > came and not answer.done()  # the answer goes on
    FakeDrawSwap.cut = True  # the test's end: the stand-in stops talking
    assert answer.result(20)[0] == "broken_off"


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_an_improvement_that_waits_for_a_local_answer_says_so(stand, monkeypatch):
    """«Доделки» П11 (problem 152, Ц3): an improvement waiting for a local answer going on to end before it unloads
    the models was «улучшаю…», 0 % - as if it went on. Now the hub says what it waits for: the job's progress says
    «chat» while the answer goes on, and nothing once the wait is over - the improvement's own steps follow. The
    answer is a real one, over HTTP, from the stand-in of llama-swap."""
    from tests.test_visual import FakeDrawSwap, answering

    hub = stand  # noqa: F811
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: Path(FFMPEG))
    source_id = a_video_job(hub)
    install(hub, "smooth")
    FakeDrawSwap.steps_s = 0.1
    answer, _got = answering(hub, ["слово "] * 20)  # two seconds of an answer

    def said(job_id):
        return [p.get("waits") for kind, p in list(hub.seen) if kind == "visual.progress" and p["id"] == job_id]

    job_id = hub.post("/v1/visual/improve", json={"from_job": source_id, "motion": "fps60"}).json()["job"]["id"]
    deadline = time.monotonic() + 10
    while "chat" not in said(job_id) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert said(job_id)[:1] == ["chat"]  # the old code: no word of it - «улучшаю…», 0 %
    # and a window that reads the list meanwhile - opened, reconnected - hears it too, not only from the event
    listed = next(j for j in hub.get("/v1/visual/jobs").json()["jobs"] if j["id"] == job_id)
    assert listed.get("waits") == "chat" and hub.get(f"/v1/visual/jobs/{job_id}").json()["job"].get("waits") == "chat"
    done = wait_job(hub, job_id, "done", "failed", "cancelled")
    assert answer.result(20) == ("stop", "слово " * 20) and done["status"] == "done"
    assert said(job_id)[1] == ""  # the wait is over: said before the improvement's own steps
    assert hub.get(f"/v1/visual/jobs/{job_id}").json()["job"].get("waits") == ""


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_joining_a_film_anew_leaves_its_improved_videos_and_deleting_it_takes_them(stand, monkeypatch):
    """The Studio's audit, А3: «Собрать заново» removed «the videos joined before» by the mask `film-<id>-*.mp4` -
    which is also the name of the film's improved videos («Улучшить…», 54.5: kept while the film is) and of the joined
    video an improvement that waits or goes on is made from. The improved videos were left «готово» with no file,
    and the improvement going on ended «исходного ролика уже нет». Now a new join leaves both. And a film deleted
    took its files while the rows of its improved videos stayed in «Последние» with nothing behind them: they go
    with the film, one going on stopped first."""
    from hub import director

    hub = stand  # noqa: F811
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: Path(FFMPEG))
    media, db = hub.app.state.visual.media, hub.app.state.db
    install(hub, "smooth")
    scene_job = a_video_job(hub)
    film_id = db.call(lambda conn: director.new_film(conn, idea="Ролик о лампе", seconds=3, checks=False))["id"]
    first = f"2026-11/film-{film_id}-joined.mp4"
    shutil.copyfile(media / f"2026-11/{scene_job}.mp4", media / first)

    def filmed(conn):
        conn.execute("UPDATE visual_jobs SET file = ? WHERE id = ?", (f"2026-11/{scene_job}.mp4", scene_job))
        conn.execute("INSERT INTO film_scenes (film_id, n, mode, words, prompt, frames, job_id, status) VALUES "
                     "(?, 1, 'picture', 'Лампа', 'a lamp', 72, ?, 'done')", (film_id, scene_job))  # fmt: skip
        director.update_film(conn, film_id, file=first, status="ready", sound=0)

    db.call(filmed)

    def film():
        return hub.get(f"/v1/films/{film_id}").json()["film"]

    def joined_anew(before):
        assert hub.post(f"/v1/films/{film_id}/join").status_code == 200
        deadline = time.monotonic() + 30
        while (now := film())["status"] != "ready" or now["file"] == before:
            assert time.monotonic() < deadline and not now["error"], now
            time.sleep(0.05)
        return now["file"]

    slow = hub.post("/v1/visual/improve", json={"film": film_id, "motion": "slow2"}).json()["job"]["id"]
    improved = wait_job(hub, slow, "done", "failed", "cancelled")
    assert improved["status"] == "done" and (media / improved["file"]).is_file()
    monkeypatch.setenv("FAKE_ENHANCE_SLOW", "30")  # ... and one more, going on: made from the film as it is joined
    going = hub.post("/v1/visual/improve", json={"film": film_id, "motion": "fps60"}).json()["job"]["id"]
    wait_job(hub, going, "running")

    second = joined_anew(first)
    assert (media / second).is_file()
    assert (media / improved["file"]).is_file()  # the old code: gone, its row still «done»
    assert (media / first).is_file()  # the source of the improvement going on; the old code: gone
    assert hub.get(f"/v1/visual/jobs/{slow}/file").status_code == 200

    assert hub.post(f"/v1/visual/jobs/{going}/cancel").status_code == 200
    assert wait_job(hub, going, "cancelled", "failed", "done")["status"] == "cancelled"
    monkeypatch.delenv("FAKE_ENHANCE_SLOW")
    third = joined_anew(second)
    assert not (media / first).exists() and not (media / second).exists()  # nobody's source now: joined before
    assert (media / third).is_file() and (media / improved["file"]).is_file()

    monkeypatch.setenv("FAKE_ENHANCE_SLOW", "30")
    last = hub.post("/v1/visual/improve", json={"film": film_id, "motion": "fps60"}).json()["job"]["id"]
    wait_job(hub, last, "running")
    assert hub.delete(f"/v1/films/{film_id}").status_code == 200
    assert not list(media.glob(f"*/film-{film_id}-*"))
    left = db.call(lambda conn: conn.execute("SELECT id FROM visual_jobs WHERE film_id = ?", (film_id,)).fetchall())
    assert left == []  # the old code: three rows, two of them «done» with no file
    gone = {p["id"] for kind, p in hub.seen if kind == "visual.deleted"}
    assert {slow, going, last} <= gone and hub.get(f"/v1/visual/jobs/{scene_job}").status_code == 200


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_a_film_is_improved_by_itself_once_it_is_joined(stand, monkeypatch):
    """63.1к (DirectorIssues, recommendation Я): a film was joined, and then each improvement was asked for by hand.
    Now the film keeps what is to be done with its joined video (`after`: twice as large, smoother, or both), and
    the join begins that improvement by itself - a job of the Studio's queue, the film's own, as «Улучшить…» by hand
    makes one. What cannot be done is refused when it is chosen - a part that is not here, no such improvement; one
    that does not begin after a join (its part deleted since) is the film's word, and the film is joined all the
    same. Nothing chosen - nothing begins."""
    from hub import director

    hub = stand  # noqa: F811
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: Path(FFMPEG))
    media, db = hub.app.state.visual.media, hub.app.state.db
    scene_job = a_video_job(hub)
    film_id = db.call(lambda conn: director.new_film(conn, idea="Ролик о лампе", seconds=3, checks=False))["id"]

    def filmed(conn):
        conn.execute("UPDATE visual_jobs SET file = ? WHERE id = ?", (f"2026-11/{scene_job}.mp4", scene_job))
        conn.execute("INSERT INTO film_scenes (film_id, n, mode, words, prompt, frames, job_id, status) VALUES "
                     "(?, 1, 'picture', 'Лампа', 'a lamp', 72, ?, 'done')", (film_id, scene_job))  # fmt: skip
        director.update_film(conn, film_id, status="ready", sound=0)

    db.call(filmed)

    def film():
        return hub.get(f"/v1/films/{film_id}").json()["film"]

    def joined():
        before = film()["file"]
        assert hub.post(f"/v1/films/{film_id}/join").status_code == 200
        deadline = time.monotonic() + 30
        while (now := film())["status"] != "ready" or now["file"] == before:
            assert time.monotonic() < deadline, now
            time.sleep(0.05)
        return now

    assert film()["after"] == {} and joined()["improved"] == []  # nothing chosen: nothing begins
    refused = hub.patch(f"/v1/films/{film_id}", json={"after": {"motion": "fps60"}})
    assert refused.status_code == 422 and "Скачать" in refused.json()["detail"]  # the part is not here
    assert hub.patch(f"/v1/films/{film_id}", json={"after": {"size": "huge"}}).status_code == 422
    install(hub, "smooth")
    chosen = hub.patch(f"/v1/films/{film_id}", json={"after": {"motion": "fps60"}})
    assert chosen.status_code == 200 and chosen.json()["film"]["after"] == {"motion": "fps60"}

    made = joined()
    assert made["error"] == "" and len(made["improved"]) == 1  # the old code: the film joined, and nothing more
    job = wait_job(hub, made["improved"][0]["id"], "done", "failed", "cancelled")
    assert job["status"] == "done" and job["enhance"]["motion"] == "fps60" and (media / job["file"]).is_file()
    assert job["enhance"]["source"] == made["file"]  # made from the film as it was joined just now

    # the part deleted since: the film is joined all the same, and says what did not begin
    assert hub.delete("/v1/enhance/parts/smooth").status_code == 200
    late = joined()
    assert (media / late["file"]).is_file() and "не начато" in late["error"] and len(late["improved"]) == 1

    cleared = hub.patch(f"/v1/films/{film_id}", json={"after": {}}).json()["film"]
    assert cleared["after"] == {} and joined()["error"] == ""


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_an_improved_video_is_a_job_of_the_studios_queue_beside_its_source(stand, tmp_path, monkeypatch):
    """54.5: «Улучшить ролик» - a job of the Studio's queue, in turn with the rest: the models llama-swap holds leave
    the card, how far it is goes to the window as a video's steps do, its result a new MP4 with a poster beside, the
    source as it was. A part not fetched, nothing chosen, no such video - refused at once. ✕ - its program killed,
    nothing left. A film's joined video improved - named as the film's own (the cleanup leaves it while the film is),
    listed with the film; slowed - without sound."""
    from hub import director, retention
    from tests.test_visual import FakeDrawSwap

    hub = stand  # noqa: F811
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: Path(FFMPEG))
    media = hub.app.state.visual.media
    source_id = a_video_job(hub)
    source = media / f"2026-11/{source_id}.mp4"
    before = source.read_bytes()

    refused = hub.post("/v1/visual/improve", json={"from_job": source_id, "motion": "fps60"})
    assert refused.status_code == 422 and "не установлено" in refused.json()["detail"]
    install(hub, "smooth")
    install(hub, "sharp")
    assert hub.post("/v1/visual/improve", json={"from_job": source_id}).status_code == 422
    assert hub.post("/v1/visual/improve", json={"from_job": "nothing", "motion": "fps60"}).status_code == 404
    assert hub.post("/v1/visual/improve", json={"from_job": source_id, "motion": "fast"}).status_code == 422

    asked = hub.post("/v1/visual/improve", json={"from_job": source_id, "size": "sharp", "motion": "fps60"})
    assert asked.status_code == 200, asked.text
    job_id = asked.json()["job"]["id"]
    assert asked.json()["job"]["enhance"] == {"source": f"2026-11/{source_id}.mp4", "job": source_id, "fps": 24,
                                              "size": "sharp", "motion": "fps60", "sound": True}  # fmt: skip
    done = wait_job(hub, job_id, "done", "failed", "cancelled")
    assert done["status"] == "done", done
    month = done["file"].split("/")[0]
    assert done["file"] == f"{month}/{job_id}.mp4" and done["frames"] == 180 and done["fps"] == 60
    assert (done["width"], done["height"], done["sound"]) == (128, 128, 1)
    improved = media / done["file"]
    shown = described(improved)
    assert shown["size"] == (128, 128) and shown["fps"] == 60 and shown["sound"] and abs(shown["seconds"] - 3) < 0.1
    assert (media / f"{month}/{job_id}.jpg").read_bytes()[:3] == b"\xff\xd8\xff"  # the poster the lists show
    assert source.read_bytes() == before  # the source as it was
    assert "unload" in FakeDrawSwap.unloaded  # llama-swap's models left the card first
    steps = [p["step"] for kind, p in hub.seen if kind == "visual.progress" and p["id"] == job_id]
    assert steps == [25, 50, 75, 100] and all(p["steps"] == 100 for kind, p in hub.seen
                                              if kind == "visual.progress" and p["id"] == job_id)  # fmt: skip
    served = hub.get(f"/v1/visual/jobs/{job_id}/file")
    assert served.status_code == 200 and served.headers["content-type"] == "video/mp4"
    assert hub.get(f"/v1/visual/jobs/{job_id}/mp4").content == improved.read_bytes()
    assert not [p for p in media.rglob("*") if p.name.startswith(".") or p.suffix == ".part"]

    again = hub.post("/v1/visual/improve", json={"from_job": job_id, "motion": "fps60"})  # an improved one, again
    assert again.status_code == 422 and "уже 60" in again.json()["detail"]

    monkeypatch.setenv("FAKE_ENHANCE_SLOW", "30")
    stopping = hub.post("/v1/visual/improve", json={"from_job": source_id, "motion": "slow2"}).json()["job"]["id"]
    wait_job(hub, stopping, "running")
    time.sleep(0.5)
    began = time.monotonic()
    assert hub.post(f"/v1/visual/jobs/{stopping}/cancel").status_code == 200
    stopped = wait_job(hub, stopping, "cancelled", "failed", "done")
    assert stopped["status"] == "cancelled" and stopped["error"] == "" and time.monotonic() - began < 15
    assert not list(media.glob(f"*/{stopping}*")) and not [p for p in media.rglob("*") if p.name.startswith(".")]
    # («мелочи» С7) its programs run past llama-swap: nothing to unload there - llama-swap was asked for «enhance»
    assert "enhance" not in FakeDrawSwap.unloaded
    monkeypatch.delenv("FAKE_ENHANCE_SLOW")

    db = hub.app.state.db
    film_id = db.call(lambda conn: director.new_film(conn, idea="Ролик о лампе", seconds=3, checks=False))["id"]
    joined = f"2026-11/film-{film_id}-joined.mp4"
    shutil.copyfile(source, media / joined)

    def filmed(conn):
        conn.execute("INSERT INTO film_scenes (film_id, n, mode, words, prompt, frames, job_id, status) VALUES "
                     "(?, 1, 'picture', 'Лампа', 'a lamp', 73, ?, 'done')", (film_id, source_id))  # fmt: skip
        director.update_film(conn, film_id, file=joined, status="ready")

    db.call(filmed)
    slow = hub.post("/v1/visual/improve", json={"film": film_id, "motion": "slow2"})
    assert slow.status_code == 200, slow.text
    slowed = wait_job(hub, slow.json()["job"]["id"], "done", "failed", "cancelled")
    assert slowed["status"] == "done" and slowed["film_id"] == film_id and not slowed["sound"]
    assert slowed["file"] == f"{month}/film-{film_id}-{slowed['id']}.mp4" and slowed["frames"] == 144
    shown = described(media / slowed["file"])
    assert shown["fps"] == 24 and not shown["sound"] and abs(shown["seconds"] - 6) < 0.1
    assert retention.owner(Path(slowed["file"]).name) in db.call(director.kept)  # kept as long as the film
    listed = hub.get(f"/v1/films/{film_id}").json()["film"]["improved"]
    assert [(i["id"], i["status"], i["file"]) for i in listed] == [(slowed["id"], "done", slowed["file"])]
    assert hub.post("/v1/visual/improve", json={"film": "nothing", "motion": "slow2"}).status_code == 404

    left = uuid.uuid4().hex[:12]  # the hub went away while a video was being improved
    db.call(lambda conn: conn.execute(
        "INSERT INTO visual_jobs (id, kind, prompt, model_id, width, height, seed, status, enhance) VALUES "
        "(?, 'video', 'a lamp', 'enhance', 64, 64, 0, 'running', ?)",
        (left, json.dumps({"source": joined}))))  # fmt: skip
    assert hub.portal.call(hub.app.state.visual.start) == 1
    assert wait_job(hub, left, "failed")["error"] == "хаб перезапускался — ролик не улучшен"


def pitch(video, begins, into):
    """The pitch of a video's sound over the second from `begins`, Hz - a tone's crossings of zero counted; 0 - no
    sound there."""
    import itertools
    import struct
    import wave

    into.mkdir(exist_ok=True)
    wav = into / f"{video.stem}-{begins}.wav"
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-ss", str(begins), "-t", "1", "-i",
                    str(video), "-vn", "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", str(wav)],
                   check=False, timeout=60)  # fmt: skip
    if not wav.is_file():
        return 0.0
    with contextlib.closing(wave.open(str(wav), "rb")) as sound:
        samples = struct.unpack(f"<{sound.getnframes()}h", sound.readframes(sound.getnframes()))
    if len(samples) < 24000 or max(map(abs, samples)) < 300:
        return 0.0
    crossings = sum(1 for a, b in itertools.pairwise(samples) if (a < 0) != (b < 0))
    return crossings / 2 / (len(samples) / 48000)


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_a_slowed_video_keeps_its_sound_stretched_when_asked(stand, tmp_path, monkeypatch):
    """63.3а (DirectorIssues, problem 26, Э): a video slowed two or four times was always made without its sound - a
    sound slowed with it goes low and drawn out. Asked to stretch it (`stretch`), the hub keeps the sound: as long as
    the slowed picture, to its end, its pitch its own - a tone of 440 Hz stays 440, not 220 or 110 (ffmpeg's atempo).
    Not asked - no sound, as before. Stretching is a slowed video's alone: asked of another one - refused; a video
    that has no sound has nothing to stretch - made without, and its job says so."""
    hub = stand  # noqa: F811
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: Path(FFMPEG))
    media = hub.app.state.visual.media
    install(hub, "smooth")
    source_id = a_video_job(hub)  # 3 s at 24 a second, a tone of 440 Hz all along
    assert abs(pitch(media / f"2026-11/{source_id}.mp4", 1.0, tmp_path / "heard") - 440) < 10

    for motion, times in (("slow2", 2), ("slow4", 4)):
        asked = hub.post("/v1/visual/improve", json={"from_job": source_id, "motion": motion, "stretch": True})
        assert asked.status_code == 200, asked.text
        job = asked.json()["job"]
        assert job["sound"] == 1 and job["enhance"]["sound"] is True and job["enhance"].get("stretch") is True
        done = wait_job(hub, job["id"], "done", "failed", "cancelled", timeout=60)
        assert done["status"] == "done" and done["sound"] == 1 and done["frames"] == 72 * times, done
        slowed = media / done["file"]
        shown = described(slowed)
        assert shown["fps"] == 24 and shown["sound"] and abs(shown["seconds"] - 3.0 * times) < 0.15
        for begins in (0.5, 3.0 * times - 1.5):  # at its beginning and near its end: the sound goes on, not lower
            assert abs(pitch(slowed, begins, tmp_path / "heard") - 440) < 15, (motion, begins)

    plain = hub.post("/v1/visual/improve", json={"from_job": source_id, "motion": "slow2"}).json()["job"]
    assert "stretch" not in plain["enhance"] and plain["enhance"]["sound"] is False and not plain["sound"]
    done = wait_job(hub, plain["id"], "done", "failed", "cancelled", timeout=60)
    assert done["status"] == "done" and not described(media / done["file"])["sound"]

    refused = hub.post("/v1/visual/improve", json={"from_job": source_id, "motion": "fps60", "stretch": True})
    assert refused.status_code == 422 and "замедленного" in refused.json()["detail"], refused.text  # not slowed

    hub.app.state.db.call(lambda conn: conn.execute("UPDATE visual_jobs SET sound = 0 WHERE id = ?", (source_id,)))
    mute = hub.post("/v1/visual/improve", json={"from_job": source_id, "motion": "slow2", "stretch": True})
    assert mute.status_code == 200, mute.text  # the video has no sound: made as a slowed one is - without
    assert "stretch" not in mute.json()["job"]["enhance"] and not mute.json()["job"]["sound"]
    assert wait_job(hub, mute.json()["job"]["id"], "done", "failed", "cancelled", timeout=60)["status"] == "done"


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_a_stop_at_the_very_end_of_an_improvement_is_a_stop_and_waiting_for_it_does_not_spin(stand, monkeypatch):
    """The Studio's audit, Б9 (the end of «Улучшить») and Б18. ✕ or a film's «Стоп» while the improved video was
    being put together of its frames, or its poster made: nothing looked at the stop there, and the job ended
    «готово» - the video the person had just refused lay in «Последние». Now it ends «отменено» with nothing left.
    And the one waiting for a stopped job to end (`Visual.until_done`: a film's shooting, a chat's tool) asked the
    database for it without a pause for as long as the job went on ending - thousands of reads a second, each
    taking the database's lock from the rest of the hub. Now it asks at the usual step."""
    from hub import visual

    hub = stand  # noqa: F811
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: Path(FFMPEG))
    install(hub, "smooth")
    source_id = a_video_job(hub)
    at, go, put, stops = threading.Event(), threading.Event(), ffmpeg.from_frames, []

    def held(*args, **kwargs):  # the video is being put together of its frames - the hub's own, a real ffmpeg
        stops.append(kwargs.get("cancel"))
        at.set()
        go.wait(30)
        return put(*args, **kwargs)

    monkeypatch.setattr(ffmpeg, "from_frames", held)
    job_id = hub.post("/v1/visual/improve", json={"from_job": source_id, "motion": "slow2"}).json()["job"]["id"]
    assert at.wait(30), "the improvement did not come to its end"
    reads, job_of = [], visual.job

    def counted(conn, wanted):
        reads.append(wanted)
        return job_of(conn, wanted)

    monkeypatch.setattr(visual, "job", counted)
    ended = []

    async def stopped():  # as a film's «Стоп» does: the job is stopped, and waited for
        stop = asyncio.Event()
        stop.set()
        return await hub.app.state.visual.until_done(job_id, stop)

    waiting = threading.Thread(target=lambda: ended.append(hub.portal.call(stopped)))
    waiting.start()
    time.sleep(1.0)
    spun = len(reads)
    go.set()
    waiting.join(30)
    assert ended and ended[0]["status"] == "cancelled" and ended[0]["error"] == ""  # the old code: «done»
    assert spun < 100, spun  # the old code: thousands in that second
    assert stops[0] is not None and stops[0].is_set()  # (step 12) ffmpeg has the job's stop: it is killed by it
    media = hub.app.state.visual.media
    assert not [path.name for path in media.rglob("*") if path.is_file() and path.name.startswith(job_id)]
    assert (media / f"2026-11/{source_id}.mp4").is_file()


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_the_windows_client_improves_a_video_through_the_hub(stand, monkeypatch):
    """54.6: what the window asks, as it asks it (app/hub_client.py) - the parts, «Скачать», «Стоп», «Удалить»,
    «Улучшить», the job - against the real hub; what the hub refuses comes as its words; `enhance.*` reaches the
    window."""
    from app.events import TOPICS
    from app.hub_client import HubClient, HubError
    from hub.events import matches

    hub = stand  # noqa: F811
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: Path(FFMPEG))
    client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
    # (57) «Губы под голос», (59) «Глубина кадра» and «Камера» too
    assert [p["state"] for p in client.enhance()["parts"]] == ["missing"] * 8
    assert client.install_enhance("smooth")["parts"][0]["state"] in ("loading", "ready")
    wait_part(hub, "smooth", "ready")
    assert any(kind == "enhance.changed" for kind, _p in hub.seen) and matches("enhance.changed", tuple(TOPICS))
    source_id = a_video_job(hub)
    with pytest.raises(HubError, match="не установлено"):
        client.visual_improve({"from_job": source_id, "size": "sharp", "motion": None})
    job = client.visual_improve({"from_job": source_id, "size": None, "motion": "slow2"})["job"]
    assert job["enhance"]["motion"] == "slow2" and job["status"] in ("queued", "running")
    done = wait_job(hub, job["id"], "done", "failed", "cancelled")
    assert done["status"] == "done" and client.visual_job(job["id"])["job"]["file"] == done["file"]
    assert client.visual_mp4(job["id"]) == (hub.app.state.visual.media / done["file"]).read_bytes()
    assert client.remove_enhance("smooth")["parts"][0]["state"] == "missing"
    with pytest.raises(HubError, match="нет такой части"):
        client.stop_enhance("nothing")


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_the_frame_to_click_the_object_on_is_the_one_the_engine_is_given(stand, tmp_path, monkeypatch):
    """56.5: «Только предмет» - the window shows a frame of the video to click the object on: a share of its length
    is the frame of the same number the engine gets (`round(share * (frames - 1))`): of 72 frames, 48 moving and
    24 red, 0.66 is frame 47 - still moving -, 0.68 frame 48 - red. A Studio's video and a film's joined one; no
    such video, a share past the video - refused; the hub's words reach the window."""
    from app.hub_client import HubClient, HubError
    from hub import director

    hub = stand  # noqa: F811
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: Path(FFMPEG))
    client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
    source_id = a_video_job(hub, side=96)

    def shown(data, name):
        assert data[:3] == b"\xff\xd8\xff"  # a JPEG
        (tmp_path / name).write_bytes(data)
        return red(tmp_path / name)

    assert not shown(client.improve_frame({"from_job": source_id}, 0.66), "47.jpg")
    assert shown(client.improve_frame({"from_job": source_id}, 0.68), "48.jpg")
    assert not shown(client.improve_frame({"from_job": source_id}, 0.0), "0.jpg")
    db, media = hub.app.state.db, hub.app.state.visual.media
    film_id = db.call(lambda conn: director.new_film(conn, idea="Ролик о кружке", seconds=3, checks=False))["id"]
    with pytest.raises(HubError, match="ролик фильма ещё не собран"):
        client.improve_frame({"film": film_id}, 1.0)
    joined = f"2026-11/film-{film_id}-joined.mp4"
    shutil.copyfile(media / f"2026-11/{source_id}.mp4", media / joined)
    db.call(lambda conn: director.update_film(conn, film_id, file=joined, status="ready"))
    assert shown(client.improve_frame({"film": film_id}, 1.0), "film.jpg")
    with pytest.raises(HubError, match="нет такого ролика"):
        client.improve_frame({"from_job": "nothing"}, 0.5)
    past = hub.get("/v1/visual/improve/frame", params={"from_job": source_id, "share": 1.5})
    assert past.status_code == 422


def test_a_video_is_cut_into_pieces_by_its_shots_and_its_length():
    """54.4: the pieces enlarged at once - shot by shot, a long shot in even pieces, a shot of one frame with its
    neighbour (RelayVSR takes no video of one frame)."""
    assert enhance.pieces(72, [48], longest=121) == [(0, 48), (48, 72)]
    assert enhance.pieces(250, [], longest=121) == [(0, 83), (83, 167), (167, 250)]
    assert enhance.pieces(50, [20, 21], longest=121) == [(0, 21), (21, 50)]
    assert enhance.pieces(30, [1], longest=121) == [(0, 30)]

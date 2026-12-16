"""The first-run wizard's hub side (stage 10.2, D37): whether the computer needs the engine, the engine fetched from a
stand-in GitHub (the build the card wants, archives checked and unpacked), llama-swap's first config and the window's
choice of it, the hub starting it; the first model for each purpose; a word on a small page file."""

import contextlib
import functools
import hashlib
import io
import json
import os
import sys
import tarfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest
from starlette.testclient import TestClient

from common import hardware
from common.paths import HOME_ENV, data_paths
from hub import autostart, engines, setup
from hub import llama_config as lc
from hub.server import create_app
from hub.settings import HubSettings
from tests.test_engines import yaml_reads
from tests.test_llama_config import HELP
from tests.test_tools import BASE, hub  # noqa: F401 - the hub fixture

ENGINES = pytest.mark.skipif(
    sys.platform != "win32",
    reason="llama-swap.exe started as Windows starts it; a Mac's own engine - test_a_macs_engine_from_its_own_archives",
)
MAC = pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's own engine: its tar.gz, its programs' bit to run")


def archive(*names):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as zf:
        for name in names:
            zf.writestr(name, b"MZ" + name.encode())
    return data.getvalue()


FILES = {
    "llama-b200-bin-win-vulkan-x64.zip": archive("llama-server.exe", "ggml-vulkan.dll"),
    "llama-b200-bin-win-cuda-13.4-x64.zip": archive("llama-server.exe", "ggml-cuda.dll"),
    "cudart-llama-bin-win-cuda-13.4-x64.zip": archive("cudart64_13.dll"),
    "llama-swap_300_windows_amd64.zip": archive("llama-swap.exe", "LICENSE.md"),
    "llama-b100-bin-win-vulkan-x64.zip": archive("llama-server.exe", "ggml-vulkan.dll"),
    "llama-b100-bin-win-cuda-13.4-x64.zip": archive("llama-server.exe", "ggml-cuda.dll"),
    "llama-b120-bin-win-vulkan-x64.zip": archive("llama-server.exe", "ggml-vulkan.dll"),
}
B200 = ["llama-b200-bin-win-vulkan-x64.zip", "llama-b200-bin-win-cuda-13.4-x64.zip",
        "cudart-llama-bin-win-cuda-13.4-x64.zip"]  # fmt: skip


def tar_archive(top, programs, files=(), links=()):
    """A Mac's tar.gz as llama.cpp's and llama-swap's release jobs pack it (M2.3): its files under `top` ('' - at
    the archive's top), programs with their bit to run, libraries behind links."""
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as tf:
        if top:
            folder = tarfile.TarInfo(top)
            folder.type, folder.mode = tarfile.DIRTYPE, 0o755
            tf.addfile(folder)
        for name, mode in [*((n, 0o755) for n in programs), *((n, 0o644) for n in files)]:
            body = b"\xcf\xfa\xed\xfe" + name.encode()
            info = tarfile.TarInfo(f"{top}/{name}" if top else name)
            info.size, info.mode = len(body), mode
            tf.addfile(info, io.BytesIO(body))
        for name, target in links:
            info = tarfile.TarInfo(f"{top}/{name}" if top else name)
            info.type, info.linkname, info.mode = tarfile.SYMTYPE, target, 0o755
            tf.addfile(info)
    return data.getvalue()


FILES |= {
    "llama-b200-bin-macos-arm64.tar.gz": tar_archive("llama-b200", ["llama-server"], ["libggml-metal.0.dylib"],
                                                     [("libggml-metal.dylib", "libggml-metal.0.dylib")]),
    "llama-b200-bin-macos-x64.tar.gz": tar_archive("llama-b200", ["llama-server"]),  # an Intel Mac's: not taken
    "llama-swap_300_darwin_arm64.tar.gz": tar_archive("", ["llama-swap"], ["LICENSE.md"]),
    "llama-swap_300_darwin_amd64.tar.gz": tar_archive("", ["llama-swap"]),
}  # fmt: skip
SWAP_ARCHIVES = ["llama-swap_300_darwin_amd64.tar.gz", "llama-swap_300_darwin_arm64.tar.gz",
                 "llama-swap_300_windows_amd64.zip"]  # fmt: skip


class FakeGitHub(BaseHTTPRequestHandler):
    port = 0
    asked: ClassVar[list] = []  # the paths asked for (39.1: GitHub allows 60 an hour)
    limited = False  # 403 to every question: the hour's limit is spent
    builds: ClassVar[dict] = {}  # llama.cpp's releases, the newest first: tag -> its archives

    def log_message(self, *args):
        pass

    def _send(self, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _assets(self, *names):
        return [{"name": n, "size": len(FILES[n]), "digest": "sha256:" + hashlib.sha256(FILES[n]).hexdigest(),
                 "browser_download_url": f"http://127.0.0.1:{self.port}/download/{n}"} for n in names]  # fmt: skip

    def do_GET(self):
        FakeGitHub.asked.append(self.path)
        if self.limited and self.path.startswith("/repos/"):
            self.send_response(403)
            self.send_header("content-length", "0")
            self.end_headers()
        elif self.path.startswith("/repos/ggml-org/llama.cpp/releases/tags/"):
            tag = self.path.rsplit("/", 1)[1]
            if tag not in self.builds:
                self.send_response(404)
                self.send_header("content-length", "0")
                self.end_headers()
            else:
                self._send({"tag_name": tag, "assets": self._assets(*self.builds[tag])})
        elif self.path.startswith("/repos/ggml-org/llama.cpp/releases"):
            found = [{"tag_name": t, "assets": self._assets(*names)} for t, names in self.builds.items()]
            self._send([{"tag_name": "v0.7.0", "assets": []}, *found])
        elif self.path == "/repos/mostlygeek/llama-swap/releases/latest":
            self._send({"tag_name": "v300", "assets": self._assets(*SWAP_ARCHIVES)})
        elif self.path.startswith("/download/"):
            self._send(FILES[self.path.removeprefix("/download/")], "application/zip")
        else:
            self.send_response(404)
            self.end_headers()


def windows_engines(monkeypatch):
    """The wizard as on Windows - its builds, its archives, its programs' names (on a Mac too: the same steps)."""
    monkeypatch.setattr(setup, "BUILDS", setup.WINDOWS_BUILDS)
    for name, value in (("SYSTEM", "windows"), ("SYSTEM_NAME", "Windows"), ("SERVER", "llama-server.exe"),
                        ("SWAP", "llama-swap.exe")):  # fmt: skip
        monkeypatch.setattr(engines, name, value)


@pytest.fixture
def mac_engines(github, monkeypatch):
    """The wizard as on a Mac (M2.3): its builds, llama.cpp's macOS arm64 archive, its programs without `.exe`."""
    monkeypatch.setattr(setup, "BUILDS", setup.MAC_BUILDS)
    for name, value in (("SYSTEM", "mac"), ("SYSTEM_NAME", "macOS"), ("SERVER", "llama-server"),
                        ("SWAP", "llama-swap")):  # fmt: skip
        monkeypatch.setattr(engines, name, value)
    FakeGitHub.builds = {"b200": ["llama-b200-bin-macos-x64.tar.gz", "llama-b200-bin-macos-arm64.tar.gz",
                                  *B200]}  # fmt: skip
    return github


@pytest.fixture(autouse=True)
def vulkan_not_asked(monkeypatch):
    """(stage 95.1) The cards here are stand-ins: this computer's own Vulkan devices are not theirs - not known, as a
    probe that did not answer (a test that needs them says its own)."""
    monkeypatch.setattr(hardware, "vulkan_devices", lambda: None)


@pytest.fixture
def github(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHub)
    FakeGitHub.port, FakeGitHub.asked, FakeGitHub.limited = server.server_port, [], False
    FakeGitHub.builds = {"b200": B200}
    monkeypatch.setattr(engines, "LLAMA_TAG", "b200", raising=False)  # 12а: the checked build is on GitHub
    windows_engines(monkeypatch)  # the stand-in's builds are Windows' on each system; a Mac's - mac_engines
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{server.server_port}")
    yield server
    server.shutdown()


def test_the_page_file_and_the_first_models():
    assert setup.page_file({"commit_limit_gib": 95.4, "ram_total_gib": 63.4}) == {"gib": 32.0, "advice": ""}
    small = setup.page_file({"commit_limit_gib": 36.0, "ram_total_gib": 32.0})
    assert small["gib"] == 4.0 and "Виртуальная память" in small["advice"] and setup.page_file(None)["gib"] is None
    # a Mac (M2.1): no commit limit - its swap grows itself, nothing to set
    mac = {"ram_used_gib": 9.7, "ram_total_gib": 16.0, "swap_used_gib": 0.0}
    assert setup.page_file(mac) == {"gib": None, "advice": ""}

    def model(mid, purposes, size, verdict):
        return {"id": mid, "purposes": purposes, "recommended": {"size": size, "verdict": verdict}}

    found = setup.suggestions([model("small", ["chat"], 2, "gpu"), model("big", ["chat", "code"], 12, "gpu"),
                               model("huge", ["chat"], 40, "split"), model("eyes", ["vision"], 30, "split"),
                               model("eyes2", ["vision"], 20, "split"), {"id": "no", "purposes": ["code"],
                               "recommended": None}])  # fmt: skip
    assert {p: m["id"] if m else None for p, m in found.items()} == {"chat": "big", "code": "big", "vision": "eyes2"}


def test_the_wizard_shows_the_card_afo_runs_on_first(hub, monkeypatch):  # noqa: F811
    """The fix after 0.1.15, the user's main computer: the wizard showed «Intel(R) Graphics — 37 ГБ» first - the
    registry gives the integrated graphics the shared memory as its own after a restart. Now the card AFO runs on
    comes first, though another has more memory, and the integrated one has no video memory of its own."""
    registry = [
        {"name": "Intel(R) Graphics", "vendor": "intel", "vram_gib": 37.0, "driver": "32.0.101.9033"},
        {"name": "Radeon RX 7900 XTX", "vendor": "amd", "vram_gib": 24.0, "driver": "32.0"},
        {"name": "NVIDIA GeForce RTX 5080", "vendor": "nvidia", "vram_gib": 15.9, "driver": "32.0.16.2114"},
    ]
    seen = [{"name": "Intel(R) Graphics", "vendor": "intel", "dedicated_gib": 0.1, "shared_gib": 47.4}]  # fmt: skip
    monkeypatch.setattr(hardware, "adapters", lambda: hardware.with_dxgi(registry, seen))
    monkeypatch.setattr(hardware, "nvidia_driver", lambda: {"version": "596.14", "cuda": 13030, "compute": [12, 0]})
    state = hub.get("/v1/setup").json()
    assert (state["build"]["build"], state["build"]["card"]) == ("cuda-13", "NVIDIA GeForce RTX 5080")
    assert [(c["name"], c["vram_gib"]) for c in state["cards"]] == [
        ("NVIDIA GeForce RTX 5080", 15.9), ("Radeon RX 7900 XTX", 24.0), ("Intel(R) Graphics", 0.0)]  # fmt: skip


def test_the_builds_are_the_systems_own():
    """M2.1: Windows' builds are for its cards; a Mac's llama.cpp is one program - Metal on the chip's graphics, the
    processor where there is none (GitHub's virtual Mac) - the build is which of them the models are put on."""
    assert set(setup.WINDOWS_BUILDS) == {"cuda-13", "cuda-12", "vulkan", "cpu"}
    assert set(setup.MAC_BUILDS) == {"metal", "cpu"}
    assert setup.BUILDS is (setup.MAC_BUILDS if sys.platform == "darwin" else setup.WINDOWS_BUILDS)


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's own wizard (the macOS plan, M2.1)")
def test_the_wizard_on_this_mac(hub):  # noqa: F811
    """The real look of the wizard on this Mac: its build is one of a Mac's, its chip the card (none on a virtual
    Mac), no page file and no word on one."""
    state = hub.get("/v1/setup").json()
    assert state["build"]["build"] in setup.MAC_BUILDS and set(state["builds"]) == set(setup.MAC_BUILDS)
    assert state["page_file"] == {"gib": None, "advice": ""}
    assert "commit_limit_gib" not in state["memory"] and state["memory"]["ram_total_gib"] > 0
    if state["build"]["build"] == "metal":
        (card,) = state["cards"]
        assert card["vendor"] == "apple" and card["unified"] and card["name"] == state["build"]["card"]
    else:
        assert state["cards"] == []


@ENGINES
def test_the_engine_for_a_computer_that_has_none(hub, github, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(hardware, "adapters", lambda: [{"name": "Radeon RX 9070", "vendor": "amd", "vram_gib": 16.0,
                                                        "driver": "32.0"}])  # fmt: skip
    monkeypatch.setattr(hardware, "nvidia_driver", lambda: None)
    started = []

    async def fake_start(url, script, wanted, log_file, **kwargs):
        started.append((url, script, autostart.start_command(script, url)))
        return "started"

    monkeypatch.setattr(autostart, "ensure_llama_swap", fake_start)
    first = hub.get("/v1/setup").json()
    assert first["needed"] and first["build"]["build"] == "vulkan" and first["cards"][0]["name"] == "Radeon RX 9070"
    assert first["engine"]["config_found"] is False and first["job"]["status"] == "idle"
    assert hub.post("/v1/setup/engine", json={"build": "metal"}).status_code == 422

    job = hub.post("/v1/setup/engine", json={}).json()["job"]
    assert job["status"] == "downloading" and job["build"] == "vulkan"
    deadline = time.monotonic() + 20
    while hub.get("/v1/setup").json()["job"]["status"] in ("downloading", "starting"):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    done = hub.get("/v1/setup").json()["job"]
    assert done["status"] == "done", done
    swap = tmp_path / "localchat-home" / "engines" / "llama-swap"
    server = tmp_path / "localchat-home" / "engines" / "llama.cpp" / "b200-vulkan" / "llama-server.exe"
    assert server.read_bytes() == b"MZllama-server.exe" and (swap / "llama-swap.exe").exists()
    text = (swap / "config.yaml").read_text(encoding="utf-8")
    assert lc.macros(text)["llama_server"] == '"' + str(server).replace("\\", "/") + '"'
    assert lc.configured == swap / "config.yaml" and autostart.configured_start == swap / "llama-swap.exe"
    _url, script, command = started[0]
    assert script == swap / "llama-swap.exe" and command[1:3] == ["--config", str(lc.config_path())]
    monkeypatch.delenv(lc.CONFIG_ENV)
    monkeypatch.delenv(autostart.LLAMA_SWAP_START_ENV)
    after = hub.get("/v1/setup").json()
    assert not after["needed"] and after["engine"]["server"] == "${llama_server}"  # the wizard's config, chosen
    events = hub.get("/v1/feed", params={"types": "setup.changed"}).json()["events"]
    assert "done" in [e["payload"]["job"]["status"] for e in events]

    refused = hub.post("/v1/setup/engine", json={"build": "cuda-13"})  # (95.3) a build this card cannot run
    assert refused.status_code == 422 and refused.json()["detail"] == "нужна видеокарта NVIDIA"
    rtx = {"name": "NVIDIA GeForce RTX 5080", "vendor": "nvidia", "vram_gib": 15.9, "driver": "32.0"}
    monkeypatch.setattr(hardware, "adapters", lambda: [rtx])  # an NVIDIA card put in: its build beside the other
    cards = [{"index": 0, "name": rtx["name"], "compute": [12, 0], "memory_gib": 15.9}]
    monkeypatch.setattr(hardware, "nvidia_driver",
                        lambda: {"version": "596.14", "cuda": 13030, "compute": [12, 0], "cards": cards})  # fmt: skip
    again = hub.post("/v1/setup/engine", json={"build": "cuda-13"}).json()["job"]  # another build beside it
    while hub.get("/v1/setup").json()["job"]["status"] in ("downloading", "starting"):
        time.sleep(0.05)
    assert again["build"] == "cuda-13"
    cuda = tmp_path / "localchat-home" / "engines" / "llama.cpp" / "b200-cuda-13"
    assert (cuda / "cudart64_13.dll").exists() and (cuda / "llama-server.exe").exists()
    assert (swap / "config.yaml").read_text(encoding="utf-8") == text  # an existing config is never overwritten

    async def taken_start(url, script, wanted, log_file, **kwargs):
        return "taken"  # 23.4: another program holds llama-swap's port

    monkeypatch.setattr(autostart, "ensure_llama_swap", taken_start)
    monkeypatch.setattr(autostart, "port_taken", lambda url: {"port": 8080, "pid": 4242, "name": "strata.exe"})
    hub.post("/v1/setup/engine", json={"build": "cuda-13"})
    while hub.get("/v1/setup").json()["job"]["status"] in ("downloading", "starting"):
        time.sleep(0.05)
    failed = hub.get("/v1/setup").json()["job"]
    assert failed["status"] == "failed" and "порт 8080 занят: strata.exe (pid 4242)" in failed["error"]


@MAC
def test_a_macs_engine_from_its_own_archives(hub, mac_engines, monkeypatch, tmp_path):  # noqa: F811
    """M2.3: the wizard on a Mac puts llama.cpp's macOS arm64 build (Metal and the processor, one program) and
    llama-swap's darwin arm64 one - tar.gz, unpacked with their bit to run and the libraries' links - and starts
    llama-swap by its own name, without `.exe`; a Windows build is none of a Mac's."""
    monkeypatch.setattr(hardware, "adapters", lambda: [{"name": "Apple M1 Pro", "vendor": "apple", "vram_gib": 11.8,
                                                        "ram_gib": 16.0, "unified": True, "cores": 16,
                                                        "driver": "26.2"}])  # fmt: skip
    started = []

    async def fake_start(url, script, wanted, log_file, **kwargs):
        started.append((script, autostart.start_command(script, url)))
        return "started"

    monkeypatch.setattr(autostart, "ensure_llama_swap", fake_start)
    first = hub.get("/v1/setup").json()
    assert first["needed"] and first["build"]["build"] == "metal" and set(first["builds"]) == {"metal", "cpu"}
    assert hub.post("/v1/setup/engine", json={"build": "vulkan"}).status_code == 422

    job = hub.post("/v1/setup/engine", json={}).json()["job"]
    assert job["build"] == "metal"
    deadline = time.monotonic() + 20
    while hub.get("/v1/setup").json()["job"]["status"] in ("downloading", "starting"):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    done = hub.get("/v1/setup").json()["job"]
    assert done["status"] == "done", done
    home = tmp_path / "localchat-home" / "engines"
    server = home / "llama.cpp" / "b200-metal" / "llama-b200" / "llama-server"  # one folder down, as packed
    swap = home / "llama-swap" / "llama-swap"
    assert os.access(server, os.X_OK) and os.access(swap, os.X_OK)
    link = server.parent / "libggml-metal.dylib"
    assert link.is_symlink() and os.readlink(link) == "libggml-metal.0.dylib"
    assert not (home / "llama-swap" / "llama-swap.exe").exists()
    assert engines.running_build(server) == {"tag": "b200", "build": "metal"}
    text = (home / "llama-swap" / "config.yaml").read_text(encoding="utf-8")
    assert lc.macros(text)["llama_server"] == f'"{server}"'
    assert autostart.configured_start == swap
    script, command = started[0]
    assert script == swap and command[:3] == [str(swap), "--config", str(lc.config_path())]
    assert "/download/llama-b200-bin-macos-arm64.tar.gz" in FakeGitHub.asked
    assert not any(a.endswith(("x64.tar.gz", "amd64.tar.gz", ".zip")) for a in FakeGitHub.asked)

    FakeGitHub.builds = {"b200": ["llama-b200-bin-win-vulkan-x64.zip"]}  # GitHub has no Mac archive of the build
    hub.post("/v1/setup/engine", json={"build": "cpu"})
    while hub.get("/v1/setup").json()["job"]["status"] in ("downloading", "starting"):
        time.sleep(0.05)
    failed = hub.get("/v1/setup").json()["job"]
    assert failed["status"] == "failed" and failed["error"] == "в последних выпусках llama.cpp нет сборки cpu для macOS"


@ENGINES
def test_the_wizard_says_in_words_why_llama_swap_did_not_start(hub, github, monkeypatch):  # noqa: F811
    """«План доделок», П14: the engine in place, llama-swap not started - the wizard said «llama-swap не запустился
    (remote)», ensure_llama_swap's own English word. Now in the person's words. A real run: the engine fetched from the
    stand-in GitHub, unpacked, its config written, the real ensure_llama_swap asked - with llama-swap's address not
    this computer's (127.0.0.2 is no address AFO starts llama-swap at), so nothing is started."""
    monkeypatch.setattr(hardware, "adapters", lambda: [{"name": "Radeon RX 9070", "vendor": "amd", "vram_gib": 16.0,
                                                        "driver": "32.0"}])  # fmt: skip
    monkeypatch.setattr(hardware, "nvidia_driver", lambda: None)
    setup_ = hub.app.state.setup
    monkeypatch.setattr(setup_, "_url", "http://127.0.0.2:9")
    assert hub.post("/v1/setup/engine", json={}).json()["job"]["status"] == "downloading"
    failed = until_ended(setup_)
    assert failed["status"] == "failed", failed
    assert failed["error"] == "llama-swap не запустился: его адрес — не этого компьютера"  # the old code: «(remote)»
    for state in ("slow", "off", "missing", "remote", "taken", "exited"):  # each of its words, none in English
        words = autostart.state_words(state)
        assert words != state and not any("a" <= c <= "z" for c in words), (state, words)


class Tomcat(BaseHTTPRequestHandler):
    """Another program on llama-swap's port (Tomcat in IntelliJ on 8080): it answers - 404 to all."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(404)
        self.send_header("content-length", "0")
        self.end_headers()


class OwnSwap(Tomcat):
    """The person's own llama-swap, run in a way AFO does not know (in Docker, say): its /running answers."""

    def do_GET(self):
        if self.path != "/running":
            return super().do_GET()
        data = json.dumps({"running": []}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def test_the_engine_is_judged_by_its_files_not_by_who_answers_on_its_port(hub, monkeypatch):  # noqa: F811
    """39.1 (2026-11-12, the plan's finding 1): on a laptop with Tomcat on 8080 and no llama-swap at all, the wizard
    said the engine was there - Tomcat answers 404, below 500, and that was taken for llama-swap; no «Установить
    движок». Now the files on the disk say it: llama-swap's program, its config, llama-server. A llama-swap that
    answers as llama-swap counts as there too - the person's own; any other program on its port does not."""
    for handler, needed in ((Tomcat, True), (OwnSwap, False)):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            monkeypatch.setattr(hub.app.state.setup, "_url", f"http://127.0.0.1:{server.server_port}")
            state = hub.get("/v1/setup").json()
        finally:
            server.shutdown()
        assert (state["needed"], state["answering"]) == (needed, not needed), handler.__name__
        assert {m["what"] for m in state["resources"]["missing"]} == {"llama-swap", "config"}  # nothing on the disk
        assert not state["resources"]["ready"]


def a_bare_computer(monkeypatch, tmp_path) -> list:
    """No llama-swap here: the isolation's paths taken away, and the author's own llama-swap beside the checkout
    (D:/AI model/llama-swap) out of sight; llama-swap's start only noted - the real one never starts in a test."""
    monkeypatch.delenv(lc.CONFIG_ENV)
    monkeypatch.delenv(autostart.LLAMA_SWAP_START_ENV)
    monkeypatch.setattr(autostart, "DEFAULT_LLAMA_SWAP_START", tmp_path / "none" / "start-llama-swap.cmd")
    monkeypatch.setattr(lc, "DEFAULT_CONFIG", tmp_path / "none" / "config.yaml")
    monkeypatch.setattr(hardware, "adapters", lambda: [{"name": "Radeon RX 9070", "vendor": "amd", "vram_gib": 16.0,
                                                        "driver": "32.0"}])  # fmt: skip
    monkeypatch.setattr(hardware, "nvidia_driver", lambda: None)
    started = []

    async def fake_start(url, script, wanted, log_file, **kwargs):
        started.append(script)
        return "started"

    monkeypatch.setattr(autostart, "ensure_llama_swap", fake_start)
    return started


@contextlib.contextmanager
def fetching_hub():
    settings = HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                           process_interval_s=0, fetch_engines=True)  # fmt: skip
    with TestClient(create_app(settings), base_url=BASE) as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        yield client


def until_ended(setup_, *, timeout=20.0):
    deadline = time.monotonic() + timeout
    while setup_.job["status"] in ("idle", "downloading", "starting"):
        assert time.monotonic() < deadline, setup_.job
        time.sleep(0.05)
    return setup_.job


def test_a_computer_with_nothing_gets_the_engine_by_itself(github, monkeypatch, tmp_path):
    """39.1 (2026-11-12, the user's word: «Программы AFO скачивает сам при входе: сканер видит, чего нет, и
    докачивает»): a hub started on a computer with no llama-swap fetches the engine itself - the build its graphics
    card wants, into AFO's engines folder - with no wizard; the window asks again when it comes. A llama-swap the
    person chose outside AFO's folder is never touched: what it lacks is said, nothing is fetched."""
    started = a_bare_computer(monkeypatch, tmp_path)
    with fetching_hub() as client:
        setup_ = client.app.state.setup
        until_ended(setup_)
        assert (setup_.job["status"], setup_.job["build"], setup_.job["auto"]) == ("done", "vulkan", True)
        swap = tmp_path / "localchat-home" / "engines" / "llama-swap"
        assert (swap / "llama-swap.exe").exists() and (swap / "config.yaml").exists() and started == [
            swap / "llama-swap.exe"]  # fmt: skip
        assert client.post("/v1/setup/check").json()["resources"]["status"] == "ready"

        mine = tmp_path / "mine" / "llama-swap.exe"
        client.app.state.db.call(lambda conn: autostart.set_choice(conn, autostart.START_SETTING, str(mine)))
        checked = client.post("/v1/setup/check").json()
        assert checked["resources"]["status"] == "own" and str(mine) in checked["resources"]["detail"]
        # (DirectorIssues 193б) the words a person reads say the engine; its program and the path - in the detail
        assert checked["resources"]["words"].startswith("Движок — ваш собственный")
        assert "llama-swap" not in checked["resources"]["words"] and str(mine) not in checked["resources"]["words"]
        assert checked["job"]["status"] == "done"  # nothing fetched again


def test_the_engines_fetch_meets_github_s_limit_an_antivirus_and_a_full_disk(github, monkeypatch, tmp_path):
    """39.1 (the plan's risks): GitHub answers 60 questions an hour - a fetch that failed (its limit, no network) is
    tried again by itself later, not at each look; a program gone after the install (an antivirus took it) is not
    fetched again and again - the words say so; a disk with too little room is said before the download."""
    from hub import model_install as mi
    from hub import resources

    a_bare_computer(monkeypatch, tmp_path)
    monkeypatch.setattr(resources, "RETRY_S", 5.0)
    FakeGitHub.limited = True
    with fetching_hub() as client:
        setup_ = client.app.state.setup
        failed = until_ended(setup_)
        assert (failed["status"], failed["auto"]) == ("failed", True) and "слишком много запросов" in failed["error"]
        asked = len(FakeGitHub.asked)
        checked = client.post("/v1/setup/check").json()["resources"]  # the window came: not asked again yet
        assert checked["status"] == "failed" and "Попробую снова" in checked["words"]
        assert len(FakeGitHub.asked) == asked

        FakeGitHub.limited = False  # the hour is over: the scanner tries again by itself
        deadline = time.monotonic() + 25
        while setup_.job["status"] != "done":
            assert time.monotonic() < deadline, setup_.job
            time.sleep(0.05)
        assert client.post("/v1/setup/check").json()["resources"]["status"] == "ready"

        exe = tmp_path / "localchat-home" / "engines" / "llama-swap" / "llama-swap.exe"
        exe.unlink()  # an antivirus took it
        asked = len(FakeGitHub.asked)
        gone = client.post("/v1/setup/check").json()
        assert gone["resources"]["status"] == "vanished" and "антивирус" in gone["resources"]["words"]
        assert str(exe) in gone["resources"]["words"] and gone["job"]["status"] == "done"
        assert len(FakeGitHub.asked) == asked  # not fetched again

        monkeypatch.setattr(mi, "DISK_MARGIN_GIB", 10.0**9)  # «Установить движок» on a full disk
        client.post("/v1/setup/engine", json={})
        full = until_ended(setup_)
        assert full["status"] == "failed" and "не хватает места" in full["error"]
        assert not exe.exists()


def test_which_build_runs_and_the_macro_it_lives_in(tmp_path):
    cuda = tmp_path / "llama.cpp" / "b11899"
    cuda.mkdir(parents=True)
    for name in ("llama-server.exe", "ggml-cuda.dll", "cudart64_13.dll"):
        (cuda / name).write_bytes(b"MZ")
    assert engines.running_build(cuda / "llama-server.exe") == {"tag": "b11899", "build": "cuda-13"}
    vulkan = tmp_path / "engines" / "llama.cpp" / "b200-vulkan"
    vulkan.mkdir(parents=True)
    (vulkan / "llama-server.exe").write_bytes(b"MZ")
    (vulkan / "ggml-vulkan.dll").write_bytes(b"MZ")
    assert engines.running_build(vulkan / "llama-server.exe") == {"tag": "b200", "build": "vulkan"}
    assert engines.running_build(tmp_path / "nowhere" / "llama-server.exe") is None
    text = """macros:
  llama_server: '"D:/old/llama-server.exe"'   # the build
  other: "x"
models:
  "a":
    cmd: |
      ${llama_server} -m a.gguf
"""
    new = lc.set_macro(text, "llama_server", "'\"E:/new/llama-server.exe\"'")
    assert lc.macros(new) == {"llama_server": '"E:/new/llama-server.exe"', "other": "x"}
    assert "# the build" in new and new.replace("E:/new", "D:/old") == text


def test_the_engine_is_updated_beside_the_old_one(hub, github, monkeypatch, tmp_path):  # noqa: F811
    old = tmp_path / "llama.cpp" / "b100"
    old.mkdir(parents=True)
    for name in ("llama-server.exe", "ggml-vulkan.dll"):
        (old / name).write_bytes(b"MZ")
    config = tmp_path / "config.yaml"
    config.write_text(f"""macros:
  llama_server: '"{(old / "llama-server.exe").as_posix()}"'
models:
  "a":
    cmd: |
      ${{llama_server}} -m a.gguf
      -md d.gguf --spec-type draft-simple --draft-max 8
      --port ${{PORT}}
""", encoding="utf-8")  # fmt: skip
    monkeypatch.setenv(lc.CONFIG_ENV, str(config))
    monkeypatch.setattr(lc, "RELOAD_S", 0.5)  # no llama-swap here: the write is kept, not checked
    asked = []  # the new build's --help (42.1): its stand-in here is no program - what b11899 says
    monkeypatch.setattr(lc, "server_flags", lambda server: asked.append(server) or lc.parse_help(HELP))
    found = hub.get("/v1/setup/update").json()
    assert found == {"current": "b100", "build": "vulkan", "checked": "b200", "latest": "b200", "state": "older",
                     "newer": True, "newest_newer": True, "server": str(old / "llama-server.exe")}  # fmt: skip
    job = hub.post("/v1/setup/update").json()["job"]
    assert job["status"] == "downloading" and job["update"]
    deadline = time.monotonic() + 20
    while hub.get("/v1/setup").json()["job"]["status"] in ("downloading", "starting"):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    done = hub.get("/v1/setup").json()["job"]
    assert done["status"] == "done", done
    new = tmp_path / "localchat-home" / "engines" / "llama.cpp" / "b200-vulkan" / "llama-server.exe"
    text = config.read_text(encoding="utf-8")
    assert lc.macros(text)["llama_server"] == '"' + new.as_posix() + '"' and set(lc.model_blocks(text)) == {"a"}
    # the flags as the new build takes them, in the same write: its --draft-max is gone (42.1)
    assert asked == [new] and "      -md d.gguf --spec-type draft-simple --spec-draft-n-max 8" in text.splitlines()
    assert (old / "llama-server.exe").exists()  # the old build stays (a model may still run on it)
    assert list(tmp_path.glob("config.yaml.bak-*"))  # a copy of the config first
    assert hub.get("/v1/setup/update").json()["newer"] is False


VULKAN = {tag: f"llama-{tag}-bin-win-vulkan-x64.zip" for tag in ("b100", "b120")}


def run_build(monkeypatch, tmp_path, tag):
    """llama-swap's config running the person's own llama.cpp `tag` (Vulkan): its path."""
    folder = tmp_path / "own" / tag
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("llama-server.exe", "ggml-vulkan.dll"):
        (folder / name).write_bytes(b"MZ")
    config = tmp_path / "own" / "config.yaml"
    config.write_text(f"""macros:
  llama_server: '"{(folder / "llama-server.exe").as_posix()}"'
models:
  "a":
    cmd: |
      ${{llama_server}} -m a.gguf
      --port ${{PORT}}
""", encoding="utf-8")  # fmt: skip
    monkeypatch.setenv(lc.CONFIG_ENV, str(config))
    return config


def macro(config):
    return lc.macros(config.read_text(encoding="utf-8"))["llama_server"]


def test_the_engine_is_the_build_afo_was_checked_on(hub, github, monkeypatch, tmp_path):  # noqa: F811
    """0.1.16, step 12а (the user's word, 2026-11-16): a computer without the engine gets the llama.cpp build AFO was
    checked on, not the newest - llama.cpp publishes several a day and AFO never ran on them. One with an older build
    is offered the checked one; one with a newer keeps it - AFO replaces nothing by itself; the newest only when asked
    for. The checked one gone from GitHub, or there without this card's archive - the newest, and the job says so."""
    monkeypatch.setattr(engines, "LLAMA_TAG", "b100", raising=False)
    FakeGitHub.builds = {"b120": [VULKAN["b120"]], "b100": [VULKAN["b100"]]}
    monkeypatch.setattr(hardware, "adapters", lambda: [{"name": "Radeon RX 9070", "vendor": "amd", "vram_gib": 16.0,
                                                        "driver": "32.0"}])  # fmt: skip
    monkeypatch.setattr(hardware, "nvidia_driver", lambda: None)

    async def fake_start(url, script, wanted, log_file, **kwargs):
        return "started"

    monkeypatch.setattr(autostart, "ensure_llama_swap", fake_start)
    monkeypatch.setattr(lc, "RELOAD_S", 0.5)  # no llama-swap here: the write is kept, not checked
    monkeypatch.setattr(lc, "server_flags", lambda server: lc.parse_help(HELP))
    setup_ = hub.app.state.setup
    builds = tmp_path / "localchat-home" / "engines" / "llama.cpp"

    hub.post("/v1/setup/engine", json={})  # a computer without the engine
    job = until_ended(setup_)
    assert (builds / "b100-vulkan" / "llama-server.exe").exists(), job  # the old code: b120, the newest
    assert not (builds / "b120-vulkan").exists()
    assert (job["status"], job["tag"], job["unchecked"]) == ("done", "b100", False)

    def running(tag):
        config = run_build(monkeypatch, tmp_path, tag)
        found = hub.get("/v1/setup/update").json()
        return config, {k: found[k] for k in ("current", "checked", "state", "newer", "latest", "newest_newer")}

    _config, found = running("b100")
    assert found == {"current": "b100", "checked": "b100", "state": "checked", "newer": False, "latest": "b120",
                     "newest_newer": True}  # fmt: skip
    config, found = running("b90")  # older than the checked: «Обновить» puts the checked one, not the newest
    assert (found["state"], found["newer"]) == ("older", True)
    hub.post("/v1/setup/update")
    job = until_ended(setup_)
    assert job["status"] == "done" and macro(config) == f'"{(builds / "b100-vulkan" / "llama-server.exe").as_posix()}"'
    _config, found = running("b120")  # newer than the checked («не проверялась»): it stays
    assert (found["state"], found["newer"], found["newest_newer"]) == ("newer", False, False)

    config, _found = running("b100")  # the newest - only when asked for
    hub.portal.call(functools.partial(setup_.start, "vulkan", update=True, newest=True))
    job = until_ended(setup_)
    assert (job["status"], job["tag"], job["unchecked"]) == ("done", "b120", False)
    assert macro(config) == f'"{(builds / "b120-vulkan" / "llama-server.exe").as_posix()}"'

    for gone in ({"b120": [VULKAN["b120"]]},  # the checked one is no longer on GitHub
                 {"b120": [VULKAN["b120"]], "b100": ["llama-b100-bin-win-cuda-13.4-x64.zip",
                                                     "cudart-llama-bin-win-cuda-13.4-x64.zip"]}):  # fmt: skip
        FakeGitHub.builds = gone  # (or there without this card's archive): the newest, and the job says so
        hub.post("/v1/setup/engine", json={})
        job = until_ended(setup_)
        assert (job["status"], job["tag"], job["unchecked"], job["checked"]) == ("done", "b120", True, "b100"), gone


def test_the_window_asks_which_build_to_put(hub, github, monkeypatch, tmp_path):  # noqa: F811
    """0.1.16, step 12б: the window asks the hub for the checked build («Поставить проверенную» on a computer with a
    newer one) or the newest («Поставить самую новую»: a new model may need it); nothing to change - said, nothing is
    downloaded. A request without a body is the checked one, as the window before 12в asks."""
    monkeypatch.setattr(engines, "LLAMA_TAG", "b100", raising=False)
    FakeGitHub.builds = {"b120": [VULKAN["b120"]], "b100": [VULKAN["b100"]]}
    monkeypatch.setattr(lc, "RELOAD_S", 0.5)  # no llama-swap here: the write is kept, not checked
    monkeypatch.setattr(lc, "server_flags", lambda server: lc.parse_help(HELP))
    setup_ = hub.app.state.setup
    builds = tmp_path / "localchat-home" / "engines" / "llama.cpp"
    config = run_build(monkeypatch, tmp_path, "b100")  # the checked one runs

    hub.post("/v1/setup/update", json={"target": "newest"})
    assert until_ended(setup_)["status"] == "done"
    newest = f'"{(builds / "b120-vulkan" / "llama-server.exe").as_posix()}"'
    assert macro(config) == newest  # the old code: the body unread - the checked b100 put again
    again = hub.post("/v1/setup/update", json={"target": "newest"})
    assert again.status_code == 409 and "новее сборки нет" in again.json()["detail"] and macro(config) == newest

    hub.post("/v1/setup/update", json={"target": "checked"})  # back: «Поставить проверенную»
    assert until_ended(setup_)["status"] == "done"
    assert macro(config) == f'"{(builds / "b100-vulkan" / "llama-server.exe").as_posix()}"'
    for body in ({"target": "checked"}, None):
        again = hub.post("/v1/setup/update", json=body)
        assert again.status_code == 409 and "проверенная сборка уже стоит" in again.json()["detail"], body
    assert hub.post("/v1/setup/update", json={"target": "metal"}).status_code == 422


def test_an_update_under_a_folder_with_an_apostrophe_leaves_the_config_valid(hub, github, monkeypatch, tmp_path):  # noqa: F811
    """The audit of internal errors, ВО22: the update writes the new llama-server's path into the macro, inside YAML
    single quotes - with AFO's folder in the profile of a user named O'Brien the lone `'` made the config no YAML at
    all: the job said «done», and llama-swap did not start the next time. Now it is doubled, the hub reads it back as
    one, and the build it names is the one that came."""
    home = tmp_path / "O'Brien" / "AppData" / "Local" / "AFO"
    monkeypatch.setenv(HOME_ENV, str(home))
    monkeypatch.setattr(lc, "RELOAD_S", 0.5)  # no llama-swap here: the write is kept, not checked
    monkeypatch.setattr(lc, "server_flags", lambda server: lc.parse_help(HELP))
    config = run_build(monkeypatch, tmp_path, "b100")
    hub.post("/v1/setup/update")
    job = until_ended(hub.app.state.setup)
    assert job["status"] == "done", job
    new = home / "engines" / "llama.cpp" / "b200-vulkan" / "llama-server.exe"
    text = config.read_text(encoding="utf-8")
    assert yaml_reads(text, "llama_server") == f'"{new.as_posix()}"'  # the old code: «not YAML»
    assert lc.server_of(text) == new and new.is_file() and set(lc.model_blocks(text)) == {"a"}
    assert lc.arguments(lc.model_view(text, "a")["command"])[0] == new.as_posix()
    found = hub.get("/v1/setup/update").json()  # the hub finds the build it has just put: nothing more to fetch
    assert (found["current"], found["newer"], found["server"]) == ("b200", False, str(new))


CUDA12 = {"llama-b200-bin-win-cuda-12.4-x64.zip": archive("llama-server.exe", "ggml-cuda.dll"),
          "cudart-llama-bin-win-cuda-12.4-x64.zip": archive("cudart64_12.dll")}  # fmt: skip
P2000 = {"name": "NVIDIA Quadro P2000", "vendor": "nvidia", "vram_gib": 4.0, "driver": ""}


def test_an_engine_the_card_cannot_run_is_replaced_by_itself_and_by_the_settings(hub, github, monkeypatch, tmp_path):  # noqa: F811
    """Stage 95.4 (the user's Quadro P2000, 2026-12-16; their word: «Менять самому но только ещё в настройках нужно
    добавить пункт для замены»): AFO's own llama.cpp of CUDA 13 - chosen for this card by the old code - has no code
    for it, and its models did not start. The hub says the build cannot run here, puts the one that fits by itself -
    the checked version, beside the old one, the config pointed at it - and says nothing more once it fits. «Движок
    моделей» in the settings puts another build the card can run; one it cannot - refused, in words, by the wizard
    too. A model that did not start meanwhile says the engine was the cause."""
    for name, data in CUDA12.items():
        monkeypatch.setitem(FILES, name, data)
    FakeGitHub.builds = {"b200": [*B200, *CUDA12]}
    monkeypatch.setattr(lc, "RELOAD_S", 0.5)  # no llama-swap here: the write is kept, not checked
    monkeypatch.setattr(lc, "server_flags", lambda server: lc.parse_help(HELP))
    monkeypatch.setattr(hardware, "adapters", lambda: [P2000])
    cards = [{"index": 0, "name": P2000["name"], "compute": [6, 1], "memory_gib": 4.0}]
    monkeypatch.setattr(hardware, "nvidia_driver",
                        lambda: {"version": "580.88", "cuda": 13000, "compute": [6, 1], "cards": cards})  # fmt: skip
    seen = [{"name": P2000["name"], "vendor": "nvidia", "type": "discrete", "api": "1.3"}]
    monkeypatch.setattr(hardware, "vulkan_devices", lambda: seen)
    old = tmp_path / "own" / "b200-cuda-13"
    old.mkdir(parents=True)
    for name in ("llama-server.exe", "ggml-cuda.dll", "cudart64_13.dll"):
        (old / name).write_bytes(b"MZ")
    config = tmp_path / "own" / "config.yaml"
    config.write_text(f"""macros:
  llama_server: '"{(old / "llama-server.exe").as_posix()}"'
models:
  "a":
    cmd: |
      ${{llama_server}} -m a.gguf
      --port ${{PORT}}
""", encoding="utf-8")  # fmt: skip
    monkeypatch.setenv(lc.CONFIG_ENV, str(config))
    setup_, builds = hub.app.state.setup, tmp_path / "localchat-home" / "engines" / "llama.cpp"

    state = hub.get("/v1/setup").json()
    assert state["build"]["build"] == "cuda-12"  # the old code: cuda-13
    assert state["build"]["options"]["cuda-13"] == "эта видеокарта для CUDA 13 слишком старая"
    refused = hub.post("/v1/setup/engine", json={"build": "cuda-13"})
    assert refused.status_code == 422 and refused.json()["detail"] == "эта видеокарта для CUDA 13 слишком старая"
    assert hub.portal.call(setup_.unfit) == {"running": "cuda-13", "wanted": "cuda-12",
                                             "why": "эта видеокарта для CUDA 13 слишком старая"}  # fmt: skip
    said = hub.portal.call(hub.app.state.installer._not_started, {"error": "upstream command exited prematurely"})
    assert "движок не умеет эту видеокарту" in said and "Повторить" in said

    words = hub.portal.call(hub.app.state.resources._fit_engine)  # the scanner's look: by itself
    assert words.startswith("Ставлю движок, который умеет эту видеокарту")
    job = until_ended(setup_)
    assert (job["status"], job["auto"], job["update"], job["build"]) == ("done", True, True, "cuda-12"), job
    assert macro(config) == f'"{(builds / "b200-cuda-12" / "llama-server.exe").as_posix()}"'
    assert (old / "llama-server.exe").exists()  # the old build stays beside it
    assert hub.portal.call(setup_.unfit) is None and hub.portal.call(hub.app.state.resources._fit_engine) == ""

    # «Движок моделей»: another build this card can run, by the person; one it cannot - refused
    assert hub.post("/v1/setup/update", json={"target": "checked", "build": "vulkan"}).status_code == 200
    assert until_ended(setup_)["status"] == "done"
    assert macro(config) == f'"{(builds / "b200-vulkan" / "llama-server.exe").as_posix()}"'
    refused = hub.post("/v1/setup/update", json={"target": "checked", "build": "cuda-13"})
    assert refused.status_code == 422 and "слишком старая" in refused.json()["detail"]
    assert hub.post("/v1/setup/update", json={"target": "checked", "build": "metal"}).status_code == 422

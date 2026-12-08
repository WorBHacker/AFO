"""AFO's own updates (step 10.4d): the newest release on GitHub (a tag vX.Y.Z with AFO-Setup-X.Y.Z.exe and its
.sha256), the installer downloaded and kept only whole and with its sha256, and run silently over the installed
program at the person's word - never over a checkout of the code. GitHub is a stand-in on this computer here.

A Mac (the macOS plan, M4.2): the release's AFO-X.Y.Z.dmg - a real disk image of an AFO.app frame here, opened by
hdiutil and its AFO.app taken out and checked once downloaded; the update replaces AFO.app whole (a real /bin/sh
script) and opens it again."""

import asyncio
import functools
import hashlib
import json
import plistlib
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import httpx
import pytest

from common import __version__
from hub import engines, release
from hub.auth import create_client
from installer import build
from tests.test_tools import hub  # noqa: F401 - the hub fixture

MAC = sys.platform == "darwin"
NAME = release.asset_name("0.2.0")


def app_frame(app: Path, version: str, bundle_id: str = build.BUNDLE_ID) -> Path:
    """An AFO.app as the build lays it out, without the libraries: Info.plist, the Python in Contents/Resources (a
    script here) and its link in Contents/MacOS."""
    macos, bin_ = app / "Contents" / "MacOS", app / "Contents" / "Resources" / "python" / "bin"
    bin_.mkdir(parents=True)
    macos.mkdir()
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({**build.info_plist(version),
                                                                  "CFBundleIdentifier": bundle_id}))  # fmt: skip
    (bin_ / "python3.14").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (bin_ / "python3.14").chmod(0o755)
    (macos / "python").symlink_to(Path("..", "Resources", "python", "bin", "python3.14"))
    return app


@functools.cache
def disk_image(version: str = "0.2.0", bundle_id: str = build.BUNDLE_ID) -> bytes:
    """AFO-<version>.dmg as installer/build.py makes it, of an AFO.app frame signed ad hoc."""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="afo-dmg-test-") as scratch:
        app = app_frame(Path(scratch) / "AFO.app", version, bundle_id)
        build.sign(app)
        return build.dmg(app, Path(scratch) / "out", version).read_bytes()


def program(version: str = "0.2.0") -> bytes:
    """The release's file of this system: Windows' installer (bytes are enough), a Mac's disk image (opened)."""
    return disk_image(version) if MAC else b"MZ" + b"afo" * 4000


class FakeGitHub(BaseHTTPRequestHandler):
    port = 0
    release: dict | None = None
    files: ClassVar[dict[str, bytes]] = {}
    asked = 0  # how many times the newest release was asked for
    hold: threading.Event | None = None  # set: the answer waits for it - GitHub silent

    def log_message(self, *args):
        pass

    def _send(self, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == f"/repos/{release.REPO}/releases/latest":
            FakeGitHub.asked += 1
            if self.hold is not None:
                self.hold.wait(60)
        if self.path == f"/repos/{release.REPO}/releases/latest" and self.release is not None:
            self._send(self.release)
        elif self.path.startswith("/download/") and self.path.removeprefix("/download/") in self.files:
            self._send(self.files[self.path.removeprefix("/download/")], "application/octet-stream")
        else:
            self.send_response(404)
            self.end_headers()


def published(tag="v0.2.0", setup=None, *, digest=True, sums=True, name=NAME):
    """A release as GitHub's API gives it, its files served by the stand-in (the program: the tag's version)."""
    setup = program(tag.removeprefix("v")) if setup is None else setup
    url = f"http://127.0.0.1:{FakeGitHub.port}/download/"
    sha = hashlib.sha256(setup).hexdigest()
    FakeGitHub.files = {name: setup, f"{name}.sha256": f"{sha}  {name}\n".encode()}
    assets = [{"name": name, "size": len(setup), "browser_download_url": url + name,
               "digest": f"sha256:{sha}" if digest else None}]  # fmt: skip
    if sums:
        assets.append({"name": f"{name}.sha256", "size": 86, "browser_download_url": url + f"{name}.sha256",
                       "digest": None})  # fmt: skip
    FakeGitHub.release = {
        "tag_name": tag,
        "html_url": f"https://github.com/{release.REPO}/releases/tag/{tag}",
        "body": "Что нового: всё.",
        "published_at": "2026-11-05T10:00:00Z",
        "assets": assets,
    }
    return sha


@pytest.fixture
def github(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHub)
    FakeGitHub.port = server.server_port
    FakeGitHub.release, FakeGitHub.asked, FakeGitHub.hold = None, 0, None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{server.server_port}")
    yield server
    if FakeGitHub.hold is not None:
        FakeGitHub.hold.set()
    server.shutdown()


async def newest():
    async with httpx.AsyncClient(timeout=10, follow_redirects=True) as http:
        return await release.latest(http)


def test_versions_compare_as_numbers():
    assert release.version("v0.10.0") == (0, 10, 0, 0) and release.version("0.1.0") == (0, 1, 0, 0)
    assert release.version("b5000") is None and release.version("v1.2") is None
    assert release.newer("0.10.0", "0.9.1") and release.newer("1.0.0", "0.99.99")
    assert not release.newer("0.1.0", "0.1.0") and not release.newer("0.0.9", "0.1.0")
    assert not release.newer("nightly", "0.1.0")


def test_a_release_of_four_numbers_is_seen(hub, github):  # noqa: F811
    """The user's word of 2026-11-19, on «0.1.17.1»: AFO 0.1.17 read a release's number as three numbers only - a tag
    v0.1.17.1 was «not a release of this kind», no update was offered. Now a number has three or four (Windows' file
    version holds four): 0.1.18 is 0.1.18.0, older than 0.1.18.1; the installer is named by the tag's own number."""
    assert release.newer("0.1.17.1", "0.1.17") and release.newer("0.1.18", "0.1.17.1"), "a fourth number not seen"
    assert not release.newer("0.1.17.0", "0.1.17") and not release.newer("0.1.17", "0.1.17.0")
    assert release.version("v0.1.2.3.4") is None
    ours = [int(n) for n in __version__.split(".")]  # three numbers or four (0.1.18.1): the next one has four
    later = ".".join(map(str, [*ours, 1] if len(ours) == 3 else [*ours[:3], ours[3] + 1]))
    published(tag=f"v{later}", name=release.asset_name(later))
    found = hub.post("/v1/release/check").json()
    assert found["newer"] and found["latest"] == later
    assert hub.post("/v1/release/download").json()["job"]["status"] == "downloading"
    assert wait_for(hub, "ready")["job"]["version"] == later


def test_the_newest_release_and_its_installer(github):
    sha = published()
    found = asyncio.run(newest())
    assert (found["version"], found["sha256"], found["size"], found["name"]) == ("0.2.0", sha, len(program()), NAME)
    assert found["url"].endswith("/releases/tag/v0.2.0") and found["notes"] == "Что нового: всё."
    published(digest=False)  # the .sha256 beside it is enough
    assert asyncio.run(newest())["sha256"] == sha
    published(digest=False, sums=False)  # no checksum at all: a changed file would be run
    with pytest.raises(release.ReleaseError, match="контрольн"):
        asyncio.run(newest())
    published()
    FakeGitHub.files[f"{NAME}.sha256"] = b"0" * 64 + b"  " + NAME.encode()  # the two disagree
    with pytest.raises(release.ReleaseError, match="не совпада"):
        asyncio.run(newest())
    published(name=release.asset_name("0.3.0"))  # the tag says 0.2.0, the installer another version
    with pytest.raises(release.ReleaseError, match="установщик"):
        asyncio.run(newest())
    published(tag="nightly")
    assert asyncio.run(newest()) is None  # not a release of this kind
    published()
    FakeGitHub.release["assets"][0]["browser_download_url"] = f"http://example.org/{NAME}"
    with pytest.raises(release.ReleaseError, match="адрес"):
        asyncio.run(newest())  # a download from anywhere but GitHub (or this computer, in tests) is refused
    FakeGitHub.release = None
    assert asyncio.run(newest()) is None  # no release yet


class OddGitHub(BaseHTTPRequestHandler):
    """Every release asked for, of the tag asked (AFO's newest: v0.2.0), its assets of another shape: a word, and one
    with no name and no address."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        tag = self.path.rsplit("/", 1)[-1] if "/releases/tags/" in self.path else "v0.2.0"
        data = json.dumps({"tag_name": tag, "assets": ["x", {"size": 1}]}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def test_a_release_whose_assets_are_of_another_shape_is_said_in_words(monkeypatch):
    """ВО-мельче (after ВО93): only the engines' and the pictures' readers of GitHub's releases passed over an asset of
    another shape (engines._assets); ffmpeg's, ripgrep's, Strata's, audio.cpp's, the video enhancer's and AFO's own
    update's took `asset["name"]` as it came - a TypeError, a KeyError or an AttributeError, a 500 or a silent end of
    a fetch. Each says in words now that the release has no file it needs. A real HTTP stand-in for GitHub."""
    from hub import audio_cpp, enhance, ffmpeg, ripgrep, strata

    server = ThreadingHTTPServer(("127.0.0.1", 0), OddGitHub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{server.server_port}")

    async def read(reader):
        async with httpx.AsyncClient(timeout=10) as http:
            return await reader(http)

    # (M3.2) a Mac's ffmpeg is pinned in AFO and asks GitHub nothing: GitHub's reader is asked for Windows' build there
    readers = {"ffmpeg": (lambda http: ffmpeg.latest(http, mac=False), engines.EngineError),
               "ripgrep": (ripgrep.latest, engines.EngineError),
               "strata": (strata.release, strata.StrataError),
               "audio.cpp": (lambda http: audio_cpp.latest(http, "cpu"), engines.EngineError),
               "enhance": (lambda http: enhance.assets(http, "smooth", False), engines.EngineError),
               "release": (release.latest, release.ReleaseError)}  # fmt: skip
    said = {}
    try:
        for name, (reader, words) in readers.items():
            try:
                asyncio.run(read(reader))
                said[name] = "nothing said"
            except words as exc:
                said[name] = "words" if "нет" in str(exc) else str(exc)
            except Exception as exc:  # the old code: TypeError, KeyError or AttributeError
                said[name] = type(exc).__name__
    finally:
        server.shutdown()
    assert said == dict.fromkeys(readers, "words")


def wait_for(hub, status, timeout=15.0):  # noqa: F811
    deadline = time.monotonic() + timeout
    while True:
        found = hub.get("/v1/release").json()
        if found["job"]["status"] == status:
            return found
        assert time.monotonic() < deadline, found
        time.sleep(0.05)


def test_the_hub_checks_and_downloads_only_a_whole_file(hub, github):  # noqa: F811
    published()
    first = hub.get("/v1/release").json()
    assert first["current"] == __version__ and first["auto"] is True and first["latest"] == "" and not first["newer"]
    assert first["installed"] is False  # this checkout: the installer is not for it
    found = hub.post("/v1/release/check").json()
    assert (found["latest"], found["newer"], found["size"], found["error"]) == ("0.2.0", True, len(program()), "")
    assert hub.post("/v1/release/download").json()["job"]["status"] == "downloading"
    ready = wait_for(hub, "ready")
    kept = Path(ready["job"]["file"])
    assert kept.name == NAME and kept.read_bytes() == program() and kept.parent.name == "updates"
    # a file that is not the published one is thrown away
    kept.unlink()
    release.shutil.rmtree(kept.with_name("AFO-0.2.0.app"), ignore_errors=True)
    FakeGitHub.files[NAME] = program()[:-1] + b"!"
    hub.post("/v1/release/download")
    failed = wait_for(hub, "failed")
    assert "sha256" in failed["job"]["error"] and not any(kept.parent.iterdir())
    # the person may turn the checks off; other clients may not touch any of it
    assert hub.put("/v1/release", json={"auto": False}).json()["auto"] is False
    assert hub.get("/v1/release").json()["auto"] is False
    other = hub.app.state.db.call(lambda c: create_client(c, "cline"))
    assert hub.post("/v1/release/check", headers={"Authorization": f"Bearer {other}"}).status_code == 403


def test_a_new_download_keeps_its_own_half_downloaded_file(hub, github, monkeypatch):  # noqa: F811
    """A download cut off leaves `<file>.part` beside it, hf.download goes on from it: the release's next download
    keeps it, the older releases' files go (one installer kept, the newest; M4.2 kept it so)."""
    published()
    hub.post("/v1/release/check")
    folder = hub.app.state.releases.folder
    folder.mkdir(parents=True, exist_ok=True)
    half = folder / f"{NAME}.part"
    half.write_bytes(b"half")
    older = [folder / "AFO-Setup-0.0.9.exe", folder / "AFO-0.0.9.dmg"]
    for file in older:
        file.write_bytes(b"old")
    seen = []
    whole = release.hf.download

    def download(url, dest, **kwargs):
        seen.append((half.is_file(), [f.exists() for f in older]))
        half.unlink(missing_ok=True)
        return whole(url, dest, **kwargs)

    monkeypatch.setattr(release.hf, "download", download)
    hub.post("/v1/release/download")
    wait_for(hub, "ready")
    assert seen == [(True, [False, False])]


def test_the_installer_runs_over_the_installed_program_only(hub, github, monkeypatch, tmp_path):  # noqa: F811
    published()
    hub.post("/v1/release/check")
    hub.post("/v1/release/download")
    ready = wait_for(hub, "ready")
    refused = hub.post("/v1/release/install")
    assert refused.status_code == 409 and "git" in refused.json()["detail"]  # a checkout updates with git
    program = tmp_path / "Programs" / "AFO"
    started = []

    class Started:
        def __init__(self, command, **options):
            started.append((command, options))

        def poll(self):  # still running: it stops the hub, as the real one does (Н19's watch waits)
            return None

    if MAC:  # a Mac's AFO.app (M4.2)
        program = app_frame(tmp_path / "Applications" / "AFO.app", __version__)
    monkeypatch.setattr(release, "program_folder", lambda: program)
    monkeypatch.setattr(release.subprocess, "Popen", Started)
    assert hub.get("/v1/release").json()["installed"] is True
    found = hub.post("/v1/release/install").json()
    assert found["job"]["status"] == "installing"
    ((command, options),) = started
    setup = Path(ready["job"]["file"])
    if MAC:  # the script that replaces AFO.app whole, in a session of its own: it outlives the hub it stops
        script, log = setup.parent / release.MAC_SCRIPT, setup.parent / "install.log"
        assert command == ["/bin/sh", str(script), str(program), ready["job"]["app"], str(log), release.OPEN]
        assert script.read_text(encoding="utf-8") == release.MAC_UPDATE and options.get("start_new_session") is True
        assert not options.get("creationflags")
    else:
        assert command[0] == str(setup) and {"/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE=1",
                                            "/LANG=russian"} <= set(command)  # fmt: skip
        log = Path(next(c for c in command if c.startswith("/LOG=")).removeprefix("/LOG="))
        assert options.get("creationflags")  # on its own: the hub is stopped by it
    assert log.parent == setup.parent
    pending = json.loads((setup.parent / release.PENDING).read_text(encoding="utf-8"))
    assert pending == {"from": __version__, "to": "0.2.0", "log": str(log)}


@pytest.mark.skipif(MAC, reason="Windows' installer (install_command); a Mac's script: the Mac session's own test")
def test_an_installer_that_did_not_start_or_ended_while_the_hub_lives_is_said(hub, github, monkeypatch, tmp_path):  # noqa: F811
    """The settings' audit (Н19, and «рядом» 5 of its check): nobody watched the installer - one that ended before it
    stopped the hub (a refusal of its own, a file held) left the sheet at «Ставится AFO…» with no button till the hub
    restarted; and one that did not start at all was the hub's 500 with `pending.json` left behind («не установилась»
    at the next start). A start that fails is said, the download kept; an installer that ends while the hub lives
    makes the job «failed» in words, its note gone. The start runs off the hub's loop."""
    published()
    hub.post("/v1/release/check")
    hub.post("/v1/release/download")
    wait_for(hub, "ready")
    pending = hub.app.state.releases.folder / release.PENDING
    monkeypatch.setattr(release, "program_folder", lambda: tmp_path / "Programs" / "AFO")
    monkeypatch.setattr(release, "install_command", lambda setup, log: [str(tmp_path / "нет такого.exe")])
    refused = hub.post("/v1/release/install")
    assert refused.status_code == 409 and "установщик не запустился" in refused.json()["detail"]
    assert not pending.exists() and hub.get("/v1/release").json()["job"]["status"] == "ready"
    ends = [sys.executable, "-c", "import sys, time; time.sleep(0.5); sys.exit(2)"]  # a real installer that gives up
    monkeypatch.setattr(release, "install_command", lambda setup, log: ends)
    assert hub.post("/v1/release/install").json()["job"]["status"] == "installing"
    assert json.loads(pending.read_text(encoding="utf-8"))["to"] == "0.2.0"  # for the hub after it, as before
    failed = wait_for(hub, "failed")
    assert failed["job"]["error"] == "Установщик закрылся, не поставив AFO 0.2.0: код выхода 2"
    assert not pending.exists()


@pytest.mark.skipif(not MAC, reason="a Mac's update")
def test_a_macs_update_that_did_not_start_or_ended_while_the_hub_lives_is_said(hub, github, monkeypatch, tmp_path):  # noqa: F811
    """Н19 on a Mac (M4.2): the update's script (`MAC_UPDATE`, in a session of its own) is the installer the hub
    watches. One the updates folder does not take - a folder in the script's place - did not start: said, the download
    kept, no note left; a real script that ends while the hub lives - it gave up before it stopped the hub - makes the
    job «failed» in the words of its log's «Error» line, its note gone. A normal update never ends so: its first step
    (`python -m hub stop --program`) waits until this hub's process has ended."""
    published()
    hub.post("/v1/release/check")
    hub.post("/v1/release/download")
    wait_for(hub, "ready", timeout=60)
    folder = hub.app.state.releases.folder
    pending = folder / release.PENDING
    program = app_frame(tmp_path / "Applications" / "AFO.app", __version__)
    monkeypatch.setattr(release, "program_folder", lambda: program)
    (folder / release.MAC_SCRIPT).mkdir()  # the script cannot be written: nothing to start
    refused = hub.post("/v1/release/install")
    assert refused.status_code == 409 and "установщик не запустился" in refused.json()["detail"]
    assert not pending.exists() and hub.get("/v1/release").json()["job"]["status"] == "ready"
    (folder / release.MAC_SCRIPT).rmdir()
    gives_up = '#!/bin/sh\nexec >>"$3" 2>&1\nsleep 0.5\necho "Error: AFO.app was not replaced ($1)"\nexit 2\n'
    monkeypatch.setattr(release, "MAC_UPDATE", gives_up)  # a real script: <installed> <new> <log> <open>
    assert hub.post("/v1/release/install").json()["job"]["status"] == "installing"
    assert json.loads(pending.read_text(encoding="utf-8"))["to"] == "0.2.0"  # for the hub after it, as before
    failed = wait_for(hub, "failed")
    said = f"Error: AFO.app was not replaced ({program})"
    assert failed["job"]["error"] == f"Установщик закрылся, не поставив AFO 0.2.0: {said}"
    assert not pending.exists()


def test_after_an_update_the_hub_says_how_it_went(tmp_path):
    """The installer stops the hub; the hub that starts after it reads the note left before and tells the window."""
    folder = tmp_path / "updates"
    folder.mkdir()
    (folder / "AFO-Setup-0.0.9.exe").write_bytes(b"old")
    (folder / "AFO-0.0.9.dmg").write_bytes(b"old")  # a Mac's (M4.2): the image, the AFO.app taken out, the script
    (folder / "AFO-0.0.9.dmg.part").write_bytes(b"half")
    (folder / "AFO-0.0.9.app" / "Contents").mkdir(parents=True)
    (folder / release.MAC_SCRIPT).write_text(release.MAC_UPDATE, encoding="utf-8")
    (folder / release.PENDING).write_text(json.dumps({"from": "0.0.9", "to": __version__, "log": ""}), "utf-8")
    told = []

    class Bus:
        async def publish(self, kind, payload, persist=True):
            told.append((kind, payload))

    keeper = release.Releases(None, Bus(), folder)
    asyncio.run(keeper.after_update())
    assert keeper.job == {"status": "updated", "version": __version__, "from": "0.0.9"}
    assert [k for k, _ in told] == ["release.updated"] and not any(folder.iterdir())  # the old installer goes too
    log = folder / "install.log"
    log.write_text("…\n2026-11-05 Error: the file is in use: hub.dll\n", "utf-8")
    (folder / release.PENDING).write_text(json.dumps({"from": __version__, "to": "9.9.9", "log": str(log)}), "utf-8")
    keeper = release.Releases(None, Bus(), folder)
    asyncio.run(keeper.after_update())
    assert keeper.job["status"] == "failed" and "9.9.9" in keeper.job["error"] and "in use" in keeper.job["error"]
    assert not (folder / release.PENDING).exists()


def test_a_version_newer_than_the_update_just_made_can_be_taken(hub, github):  # noqa: F811
    """Live on 2026-11-05: AFO updated itself to 0.1.2, and 0.1.3 came out the same day - the hub found it, but its
    «updated» kept the window from offering it until the hub restarted. A version newer than the one just put in
    makes that update the past; one that is not newer leaves its word."""
    keeper = hub.app.state.releases
    keeper.job = {"status": "updated", "version": __version__, "from": "0.0.9"}
    published(tag=f"v{__version__}", name=release.asset_name(__version__))  # the version just put in: nothing newer
    found = hub.post("/v1/release/check").json()
    assert not found["newer"] and found["job"]["status"] == "updated"
    published()
    found = hub.post("/v1/release/check").json()
    assert found["newer"] and found["job"] == {"status": "idle"}
    assert hub.post("/v1/release/download").json()["job"]["status"] == "downloading"
    assert wait_for(hub, "ready")["job"]["version"] == "0.2.0"


def test_a_newer_release_found_after_a_download_is_offered_in_its_place(hub, github):  # noqa: F811
    """The settings' audit (Н16): a check found 0.3.0 while 0.2.0 lay downloaded - «ready» stayed with 0.2.0, so the
    window asked «Установить AFO 0.3.0?» and would put in 0.2.0, and 0.3.0 could not be downloaded till 0.2.0 was in.
    A «ready» or «failed» download of an older version than the one found goes back to idle; the newer one downloads
    in its place, and the older installer goes."""
    published()
    hub.post("/v1/release/check")
    hub.post("/v1/release/download")
    old = Path(wait_for(hub, "ready")["job"]["file"])
    newer = program("0.3.0") if MAC else b"MZ" + b"new" * 4000  # a Mac's: the release's disk image (M4.2)
    published(tag="v0.3.0", setup=newer, name=release.asset_name("0.3.0"))
    found = hub.post("/v1/release/check").json()
    assert (found["latest"], found["job"]) == ("0.3.0", {"status": "idle"})
    assert hub.post("/v1/release/download").json()["job"]["version"] == "0.3.0"
    ready = wait_for(hub, "ready")
    assert Path(ready["job"]["file"]).read_bytes() == newer and not old.exists()
    published(tag="v0.3.0", setup=newer, name=release.asset_name("0.3.0"))
    assert hub.post("/v1/release/check").json()["job"]["status"] == "ready"  # the same version found: kept


def test_one_check_at_a_time_and_a_silent_github_is_said_in_time(hub, github, monkeypatch):  # noqa: F811
    """The settings' audit (Н17, and «рядом» 6 of its check): «Проверить обновления» with GitHub slow waited 30 s and
    more (two requests of 30 s each), past the window's own 30 s - «хаб не отвечает» while the check went on; each
    click and the 12-hourly check asked GitHub again, the slower answer winning. One check goes at a time - a second
    caller waits for it - and it ends in CHECK_LIMIT_S with «GitHub не ответил за … с»."""
    monkeypatch.setattr(release, "CHECK_LIMIT_S", 1.0, raising=False)
    published()
    FakeGitHub.hold = threading.Event()
    first = hub.portal.start_task_soon(hub.app.state.releases.check)
    deadline = time.monotonic() + 10
    while FakeGitHub.asked == 0:
        assert time.monotonic() < deadline, "the first check did not ask GitHub"
        time.sleep(0.02)
    started = time.monotonic()
    said = hub.post("/v1/release/check").json()  # a second click while the first check goes on
    assert time.monotonic() - started < 10 and FakeGitHub.asked == 1
    assert said["error"] == "GitHub не ответил за 1 с" and not said["newer"] and said["checked"]
    assert first.result(10)["error"] == said["error"]
    FakeGitHub.hold.set()
    found = hub.post("/v1/release/check").json()  # GitHub answers again: a new check, the version found
    assert (found["latest"], found["error"], FakeGitHub.asked) == ("0.2.0", "", 2)


def test_the_wizard_opens_the_window_again_after_a_silent_update():
    """A silent install shows nothing and starts nothing - except an update AFO started (`/UPDATE=1`): then the
    window opens again on the new version (and starts the hub)."""
    iss = build.ISS.read_text(encoding="utf-8")
    assert "ExpandConstant('{param:update|0}') = '1'" in iss
    assert 'Parameters: "-m app"; WorkingDir: "{app}"; Flags: nowait; Check: IsUpdate' in iss


def test_each_system_takes_its_own_file_of_a_release():
    """M4.2: a release holds Windows' installer and a Mac's disk image (release.yml, M4.1) - each system's hub takes
    its own, by the name installer/build.py gives it."""
    assert release.asset_name("1.2.3") == ("AFO-1.2.3.dmg" if MAC else "AFO-Setup-1.2.3.exe")
    assert release.BUNDLE_ID == build.BUNDLE_ID  # the AFO.app the hub updates is the one the build makes


@pytest.mark.skipif(not MAC, reason="a Mac's AFO.app")
def test_a_macs_installed_program_is_its_app(tmp_path, monkeypatch):
    """M4.2: on a Mac the installed program is AFO.app - its Python by the link in Contents/MacOS (the path the Mac
    takes the process for the app by, not the file it leads to) and AFO's identifier in its Info.plist; a checkout's
    Python, or an app of another identifier, is not."""
    app = app_frame(tmp_path / "Applications" / "AFO.app", __version__)
    monkeypatch.setattr(release.sys, "executable", str(app / "Contents" / "MacOS" / "python"))
    assert release.program_folder() == app
    real = app / "Contents" / "Resources" / "python" / "bin" / "python3.14"  # the file the link leads to
    monkeypatch.setattr(release.sys, "executable", str(real))
    assert release.program_folder() is None
    other = app_frame(tmp_path / "Other" / "AFO.app", __version__, bundle_id="org.example.other")
    monkeypatch.setattr(release.sys, "executable", str(other / "Contents" / "MacOS" / "python"))
    assert release.program_folder() is None
    monkeypatch.setattr(release.sys, "executable", str(Path(build.ROOT) / ".venv" / "bin" / "python3"))
    assert release.program_folder() is None


@pytest.mark.skipif(not MAC, reason="a Mac's disk image")
def test_a_macs_download_is_ready_once_its_app_is_out_and_checked(hub, github):  # noqa: F811
    """M4.2: the disk image downloaded whole is opened (hdiutil, read-only, not shown in Finder), its AFO.app copied
    out beside it and checked - its signature holds, it is AFO's, of the release's version - and the image let go;
    only then is the update ready. An image of another version, or of another program, is refused in words."""
    published()
    hub.post("/v1/release/check")
    hub.post("/v1/release/download")
    ready = wait_for(hub, "ready", timeout=60)
    app = Path(ready["job"]["app"])
    assert app == Path(ready["job"]["file"]).with_name("AFO-0.2.0.app")
    assert plistlib.loads((app / "Contents" / "Info.plist").read_bytes())["CFBundleShortVersionString"] == "0.2.0"
    build.verify(app)
    mounted = subprocess.run(["hdiutil", "info"], capture_output=True, text=True, check=True).stdout
    assert str(app.parent) not in mounted  # the image is let go
    for image, said in ((disk_image("0.3.0"), "0.3.0"), (disk_image("0.2.0", "org.example.other"), "AFO")):
        release.shutil.rmtree(app, ignore_errors=True)
        published(setup=image)
        hub.post("/v1/release/check")
        hub.post("/v1/release/download")
        failed = wait_for(hub, "failed", timeout=60)
        assert said in failed["job"]["error"] and not app.exists(), failed["job"]


def swap(tmp_path: Path, *, new_version: str | None = "0.2.0") -> tuple[subprocess.CompletedProcess, dict]:
    """The update's script run for real: the installed AFO.app (its Python a script that writes what it was asked),
    the new one taken out of the image beside the download, and `open` - a script that writes what it opened."""
    old = app_frame(tmp_path / "Applications" / "AFO.app", "0.1.0")
    said = tmp_path / "said.txt"
    stop = old / "Contents" / "Resources" / "python" / "bin" / "python3.14"
    stop.write_text(f'#!/bin/sh\necho "stop $*" >> "{said}"\n', encoding="utf-8")
    updates = tmp_path / "updates"
    updates.mkdir()
    new = updates / "AFO-0.2.0.app"
    if new_version:
        app_frame(new, new_version)
    opener = tmp_path / "open.sh"
    opener.write_text(f'#!/bin/sh\necho "open $*" >> "{said}"\n', encoding="utf-8")
    opener.chmod(0o755)
    script = updates / release.MAC_SCRIPT
    script.write_text(release.MAC_UPDATE, encoding="utf-8")
    log = updates / "install.log"
    done = subprocess.run(["/bin/sh", str(script), str(old), str(new), str(log), str(opener)], capture_output=True,
                          text=True, timeout=60)  # fmt: skip
    return done, {"old": old, "new": new, "said": said.read_text(encoding="utf-8").splitlines(), "log": log,
                  "updates": updates}  # fmt: skip


@pytest.mark.skipif(not MAC, reason="a Mac's update")
def test_a_macs_update_replaces_the_app_whole_and_opens_it_again(tmp_path):
    """M4.2: the script stops the hub and lets the program's other processes go (`python -m hub stop --program`, as
    the Windows installer does), puts the installed AFO.app aside, the new one in its place, removes the old, and
    opens AFO again - the hub that starts says how it went (pending.json)."""
    done, seen = swap(tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    old = seen["old"]
    assert plistlib.loads((old / "Contents" / "Info.plist").read_bytes())["CFBundleShortVersionString"] == "0.2.0"
    assert (old / "Contents" / "MacOS" / "python").is_symlink() and not seen["new"].exists()
    assert sorted(p.name for p in old.parent.iterdir()) == ["AFO.app"]  # nothing put aside is left
    assert sorted(p.name for p in seen["updates"].iterdir()) == ["install.log", release.MAC_SCRIPT]
    assert seen["said"] == ["stop -m hub stop --program", f"open {old}"]


@pytest.mark.skipif(not MAC, reason="a Mac's update")
def test_a_macs_update_that_cannot_put_the_new_app_in_keeps_the_old_one(tmp_path):
    """M4.2: the new AFO.app is not there (taken away since) - the installed one is put back where it was, the log
    says why (the next hub tells the window: «AFO 0.2.0 не установилась: …»), and AFO opens again as it was."""
    done, seen = swap(tmp_path, new_version=None)
    assert done.returncode != 0
    old = seen["old"]
    assert plistlib.loads((old / "Contents" / "Info.plist").read_bytes())["CFBundleShortVersionString"] == "0.1.0"
    assert sorted(p.name for p in old.parent.iterdir()) == ["AFO.app"]
    assert "Error" in release._said(str(seen["log"]))
    assert seen["said"] == ["stop -m hub stop --program", f"open {old}"]


@pytest.mark.skipif(not MAC, reason="a Mac's update")
def test_a_mac_whose_app_folder_is_not_writable_is_told_to_drag_the_new_one(hub, github, monkeypatch, tmp_path):  # noqa: F811
    """M4.2: AFO.app in a folder this user may not write in (/Applications of a standard account) cannot be
    replaced by the hub: said in words, the image opened for the person to drag AFO.app themselves - nothing is
    started."""
    published()
    hub.post("/v1/release/check")
    hub.post("/v1/release/download")
    wait_for(hub, "ready", timeout=60)
    folder = tmp_path / "Applications"
    app = app_frame(folder / "AFO.app", __version__)
    opened = []
    monkeypatch.setattr(release, "program_folder", lambda: app)
    monkeypatch.setattr(release.subprocess, "Popen", lambda command, **options: opened.append(command))
    folder.chmod(0o555)
    try:
        refused = hub.post("/v1/release/install")
    finally:
        folder.chmod(0o755)
    assert refused.status_code == 409 and str(folder) in refused.json()["detail"]
    assert opened == [[release.OPEN, hub.get("/v1/release").json()["job"]["file"]]]

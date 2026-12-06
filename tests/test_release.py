"""AFO's own updates (step 10.4d): the newest release on GitHub (a tag vX.Y.Z with AFO-Setup-X.Y.Z.exe and its
.sha256), the installer downloaded and kept only whole and with its sha256, and run silently over the installed
program at the person's word - never over a checkout of the code. GitHub is a stand-in on this computer here."""

import asyncio
import hashlib
import json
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

SETUP = b"MZ" + b"afo" * 4000
NAME = "AFO-Setup-0.2.0.exe"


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


def published(tag="v0.2.0", setup=SETUP, *, digest=True, sums=True, name=NAME):
    """A release as GitHub's API gives it, its files served by the stand-in."""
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
    published(tag=f"v{later}", name=f"AFO-Setup-{later}.exe")
    found = hub.post("/v1/release/check").json()
    assert found["newer"] and found["latest"] == later
    assert hub.post("/v1/release/download").json()["job"]["status"] == "downloading"
    assert wait_for(hub, "ready")["job"]["version"] == later


def test_the_newest_release_and_its_installer(github):
    sha = published()
    found = asyncio.run(newest())
    assert (found["version"], found["sha256"], found["size"], found["name"]) == ("0.2.0", sha, len(SETUP), NAME)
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
    published(name="AFO-Setup-0.3.0.exe")  # the tag says 0.2.0, the installer another version
    with pytest.raises(release.ReleaseError, match="установщик"):
        asyncio.run(newest())
    published(tag="nightly")
    assert asyncio.run(newest()) is None  # not a release of this kind
    published()
    FakeGitHub.release["assets"][0]["browser_download_url"] = "http://example.org/AFO-Setup-0.2.0.exe"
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

    readers = {"ffmpeg": (ffmpeg.latest, engines.EngineError), "ripgrep": (ripgrep.latest, engines.EngineError),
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
    assert (found["latest"], found["newer"], found["size"], found["error"]) == ("0.2.0", True, len(SETUP), "")
    assert hub.post("/v1/release/download").json()["job"]["status"] == "downloading"
    ready = wait_for(hub, "ready")
    kept = Path(ready["job"]["file"])
    assert kept.name == NAME and kept.read_bytes() == SETUP and kept.parent.name == "updates"
    # a file that is not the published one is thrown away
    kept.unlink()
    FakeGitHub.files[NAME] = SETUP[:-1] + b"!"
    hub.post("/v1/release/download")
    failed = wait_for(hub, "failed")
    assert "sha256" in failed["job"]["error"] and not any(kept.parent.iterdir())
    # the person may turn the checks off; other clients may not touch any of it
    assert hub.put("/v1/release", json={"auto": False}).json()["auto"] is False
    assert hub.get("/v1/release").json()["auto"] is False
    other = hub.app.state.db.call(lambda c: create_client(c, "cline"))
    assert hub.post("/v1/release/check", headers={"Authorization": f"Bearer {other}"}).status_code == 403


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

    monkeypatch.setattr(release, "program_folder", lambda: program)
    monkeypatch.setattr(release.subprocess, "Popen", Started)
    assert hub.get("/v1/release").json()["installed"] is True
    found = hub.post("/v1/release/install").json()
    assert found["job"]["status"] == "installing"
    ((command, options),) = started
    setup = Path(ready["job"]["file"])
    assert command[0] == str(setup) and {"/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE=1",
                                        "/LANG=russian"} <= set(command)  # fmt: skip
    log = Path(next(c for c in command if c.startswith("/LOG=")).removeprefix("/LOG="))
    assert log.parent == setup.parent and options.get("creationflags")  # on its own: the hub is stopped by it
    pending = json.loads((setup.parent / release.PENDING).read_text(encoding="utf-8"))
    assert pending == {"from": __version__, "to": "0.2.0", "log": str(log)}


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


def test_after_an_update_the_hub_says_how_it_went(tmp_path):
    """The installer stops the hub; the hub that starts after it reads the note left before and tells the window."""
    folder = tmp_path / "updates"
    folder.mkdir()
    (folder / "AFO-Setup-0.0.9.exe").write_bytes(b"old")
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
    published(tag=f"v{__version__}", name=f"AFO-Setup-{__version__}.exe")  # the version just put in: nothing newer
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
    newer = b"MZ" + b"new" * 4000
    published(tag="v0.3.0", setup=newer, name="AFO-Setup-0.3.0.exe")
    found = hub.post("/v1/release/check").json()
    assert (found["latest"], found["job"]) == ("0.3.0", {"status": "idle"})
    assert hub.post("/v1/release/download").json()["job"]["version"] == "0.3.0"
    ready = wait_for(hub, "ready")
    assert Path(ready["job"]["file"]).read_bytes() == newer and not old.exists()
    published(tag="v0.3.0", setup=newer, name="AFO-Setup-0.3.0.exe")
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

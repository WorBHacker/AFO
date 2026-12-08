"""AFO's own updates (step 10.4d): the hub learns of a newer AFO from the releases on GitHub (WorBHacker/AFO: a tag
vX.Y.Z with AFO-Setup-X.Y.Z.exe and its .sha256, ARCHITECTURE §7), downloads the installer - its sha256 checked, one
GitHub gives none for is refused - and, at the person's word, runs it silently over the installed program. The
installer stops the hub and the window, replaces the code and the libraries, keeps the data and the models, and
opens the window again (`/UPDATE=1`, installer/afo.iss); the hub that starts after it says how it went.

On a Mac (the macOS plan, M4.2) the release's file is AFO-X.Y.Z.dmg (installer/build.py, M4.1): once downloaded
whole the hub opens it, copies its AFO.app out and checks it (its signature, AFO's identifier, the release's
version); at the person's word a script of its own (`MAC_UPDATE`, in a session of its own) stops the hub and the
program's other processes, replaces AFO.app whole and opens it again - the hub after it says how it went, as on
Windows. AFO.app in a folder this user may not write in: the image is opened for them to drag AFO.app themselves.

A checkout of the code is updated with git, not by the installer (it would put a second AFO beside it): there the hub
only says that a newer version is out."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import plistlib
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from common import __version__, i18n
from common.i18n import N_, tr

from . import engines, hf
from .db import utc_now

log = logging.getLogger("hub.release")

REPO = "WorBHacker/AFO"
# a release's number: three numbers or four (the user's word of 2026-11-19 - 0.1.17 read three only, a v0.1.17.1 would
# not have been seen); Windows' file version, the installer's, holds four at most
TAG = re.compile(r"^v?(\d+(?:\.\d+){2,3})$")
HOSTS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")
HERE = ("127.0.0.1", "localhost", "::1")  # the tests' stand-in for GitHub
AUTO_KEY = "release.auto"
PENDING = "pending.json"  # left for the next hub: which version the installer was to put in
WIZARD = {"ru": "russian", "en": "english"}  # the installer's languages (installer/afo.iss)
FIRST_CHECK_S = 60.0  # after the hub starts: the window and the models first
CHECK_EVERY_S = 12 * 3600.0
CHECK_LIMIT_S = 20.0  # a check's longest, all its requests together: below the window's 30 s (the settings' audit, Н17)
PROGRESS_S = 1.0
INSTALLER_POLL_S = 1.0  # how often the started installer is looked at while the hub lives (Н19)
NOTES_CHARS = 4000
DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP: it outlives the hub
BREAKAWAY = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB: out of a job the hub may be in, when the job lets it
# a Mac's AFO.app (M4.2): its identifier (installer/build.py's BUNDLE_ID), what opens it again, the update's script
BUNDLE_ID = "local.afo.app"
OPEN = "/usr/bin/open"
MAC_SCRIPT = "update.sh"
MAC_UPDATE = """#!/bin/sh
# AFO's update on a Mac (hub/release.py, M4.2): <the installed AFO.app> <the new one> <log> <open>, run by the hub in a
# session of its own. The hub and the program's other processes stop (as the Windows installer stops them), the
# installed AFO.app goes aside, the new one takes its place and the old one is removed - or, when the new one cannot
# be put in, the old one goes back. AFO opens again either way; the next hub reads an «Error» line here.
old=$1 new=$2 log=$3 open=$4
exec >>"$log" 2>&1
echo "$(date '+%Y-%m-%d %H:%M:%S') AFO's update: $new -> $old"
"$old/Contents/MacOS/python" -m hub stop --program
aside="$new.old"
rm -rf "$aside"
if ! mv "$old" "$aside"; then
    echo "Error: the installed AFO.app could not be moved aside ($old)"
    "$open" "$old"
    exit 1
fi
if mv "$new" "$old"; then
    rm -rf "$aside"
    echo "done"
    "$open" "$old"
    exit 0
fi
echo "Error: the new AFO.app could not be put in place of the installed one ($old)"
mv "$aside" "$old"
"$open" "$old"
exit 1
"""
# what updates leave in their folder: a new download keeps one of these - its own - and a half-downloaded file (its
# .part, to go on from), the hub after an update that went through keeps none
DOWNLOADS = ("AFO-Setup-*.exe", "AFO-*.dmg", "AFO-*.app", "AFO-*.app.old", "AFO-*.mount", MAC_SCRIPT)
LEFTOVERS = ("AFO-Setup-*", "AFO-*.dmg*", *DOWNLOADS[2:])


class ReleaseError(Exception):
    """A release cannot be read, fetched or put in; the message is for the window."""


def number_of(tag: str) -> str | None:
    """A release's number as its tag says it (v0.1.18 -> 0.1.18), or None: not a release of this kind."""
    found = TAG.match(tag or "")
    return found[1] if found else None


def version(tag: str) -> tuple[int, ...] | None:
    """A release's number to compare, four numbers: 0.1.18 is 0.1.18.0, older than 0.1.18.1."""
    said = number_of(tag)
    if said is None:
        return None
    numbers = [int(n) for n in said.split(".")]
    return (*numbers, *[0] * (4 - len(numbers)))


def newer(latest: str, current: str) -> bool:
    ours, theirs = version(current), version(latest)
    return ours is not None and theirs is not None and theirs > ours


def trusted(url: str) -> bool:
    """An installer comes from GitHub over https - or, in the tests, from this computer."""
    parts = urlsplit(url or "")
    return (parts.scheme == "https" and parts.hostname in HOSTS) or (
        parts.scheme in ("http", "https") and parts.hostname in HERE
    )


async def _listed(http: httpx.AsyncClient, asset: dict[str, Any] | None) -> str | None:
    """The sha256 written in the release's AFO-Setup-X.Y.Z.exe.sha256, if it has one."""
    if asset is None or not trusted(asset.get("browser_download_url", "")):
        return None
    try:
        response = await http.get(asset["browser_download_url"])
    except httpx.HTTPError:
        return None
    first = response.text.split()[0].lower() if response.status_code == 200 and response.text.split() else ""
    return first if re.fullmatch(r"[0-9a-f]{64}", first) else None


def asset_name(number: str) -> str:
    """The release's file of this system: Windows' installer, a Mac's disk image (installer/build.py, M4.1)."""
    return f"AFO-{number}.dmg" if sys.platform == "darwin" else f"AFO-Setup-{number}.exe"


async def latest(http: httpx.AsyncClient) -> dict[str, Any] | None:
    """AFO's newest release with its installer, or None when there is none of this kind."""
    try:
        data = await engines.github(http, REPO, "releases/latest", missing_ok=True)
    except engines.EngineError as exc:
        raise ReleaseError(str(exc)) from exc
    number = number_of(str((data or {}).get("tag_name") or ""))
    if number is None:
        return None
    name = asset_name(number)
    assets = {a["name"]: a for a in engines._assets(data)}  # (ВО93) those of their shape
    setup = assets.get(name)
    if setup is None:
        raise ReleaseError(tr("в выпуске {tag} нет установщика {name}", tag=data["tag_name"], name=name))
    if not trusted(setup.get("browser_download_url", "")):
        raise ReleaseError(tr("установщик лежит не на GitHub — адрес {url} не принят",
                              url=setup.get("browser_download_url", "")))  # fmt: skip
    digest = str(setup.get("digest") or "")
    digest = digest.removeprefix("sha256:").lower() if digest.startswith("sha256:") else None
    listed = await _listed(http, assets.get(name + ".sha256"))
    if digest and listed and digest != listed:
        raise ReleaseError(tr("контрольные суммы установщика {name} не совпадают — он не скачивается", name=name))
    if not (digest or listed):
        raise ReleaseError(tr("GitHub не дал контрольную сумму установщика {name}: без неё он не скачивается",
                              name=name))  # fmt: skip
    return {"version": number, "tag": data["tag_name"], "name": name, "download": setup["browser_download_url"],
            "size": int(setup.get("size") or 0), "sha256": digest or listed, "url": data.get("html_url") or "",
            "notes": str(data.get("body") or "")[:NOTES_CHARS],
            "published": data.get("published_at") or ""}  # fmt: skip


def mac_app(python: Path) -> Path | None:
    """The AFO.app whose Python `python` is (M4.2): its link in Contents/MacOS - the path the Mac takes the process
    for the app by - and the app's Info.plist naming AFO; anything else: None."""
    macos = python.parent
    app = macos.parent.parent
    if python.name != "python" or macos.name != "MacOS" or macos.parent.name != "Contents" or app.suffix != ".app":
        return None
    return app if _app_info(app).get("CFBundleIdentifier") == BUNDLE_ID else None


def launcher_app(exe: str | Path) -> Path | None:
    """The AFO.app whose launcher `exe` is - Contents/MacOS/<its CFBundleExecutable>, the Info.plist naming AFO: the
    window's process on a Mac, Python running inside the launcher (M5.4д); anything else: None."""
    path = Path(exe)
    app = path.parent.parent.parent
    if path.parent.name != "MacOS" or path.parent.parent.name != "Contents" or app.suffix != ".app":
        return None
    info = _app_info(app)
    return app if info.get("CFBundleIdentifier") == BUNDLE_ID and info.get("CFBundleExecutable") == path.name else None


def _app_info(app: Path) -> dict[str, Any]:
    try:
        info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    except OSError, ValueError:
        return {}
    return info if isinstance(info, dict) else {}


def program_folder() -> Path | None:
    """The installed program's folder - the embedded Python (its ._pth beside it) in `python`, the uninstaller beside
    that; a Mac's AFO.app (M4.2); a checkout's Python is not that: None."""
    if sys.platform == "darwin":
        return mac_app(Path(sys.executable))
    python = Path(sys.executable).resolve().parent
    if any(python.glob("python*._pth")) and (python.parent / "unins000.exe").is_file():
        return python.parent
    return None


def install_command(setup: Path, log_file: Path) -> list[str]:
    """The installer, silent, over the installed program (the same folder: Inno Setup remembers it), in the window's
    language, opening the window again when it is done."""
    return [str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/UPDATE=1",
            f"/LANG={WIZARD.get(i18n.language(), 'english')}", f"/LOG={log_file}"]  # fmt: skip


def _tool(command: list[str], failed: str, **said: Any) -> None:
    """One of the Mac's tools, its error in the words given (the tool's own last line after them)."""
    try:
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as exc:
        output = getattr(exc, "stderr", "") or getattr(exc, "stdout", "") or str(exc)
        why = (output.strip().splitlines() or [""])[-1][:300]
        raise ReleaseError(tr(failed, **said, why=why)) from exc


def take_out(image: Path, version: str) -> Path:
    """A Mac's update, downloaded (M4.2): the disk image opened - read-only, not shown in Finder -, its AFO.app copied
    out beside it as AFO-<version>.app and the image let go; the copy checked - it is AFO's, of the release's version,
    its signature holds (codesign, strictly). One that is not is removed and said in words."""
    app = image.with_name(f"AFO-{version}.app")
    shutil.rmtree(app, ignore_errors=True)
    mount = image.with_name(f"AFO-{version}.mount")
    mount.mkdir(exist_ok=True)
    try:
        _tool(["hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", "-mountpoint", str(mount), str(image)],
              N_("образ {name} не открылся: {why}"), name=image.name)  # fmt: skip
        try:
            if not (mount / "AFO.app").is_dir():
                raise ReleaseError(tr("в образе {name} нет AFO.app", name=image.name))
            _tool(["ditto", str(mount / "AFO.app"), str(app)], N_("AFO.app не скопировалась из образа {name}: {why}"),
                  name=image.name)  # fmt: skip
        finally:
            done = subprocess.run(["hdiutil", "detach", str(mount)], capture_output=True)
            if done.returncode != 0:
                subprocess.run(["hdiutil", "detach", "-force", str(mount)], capture_output=True)
    finally:
        with contextlib.suppress(OSError):
            mount.rmdir()
    try:
        try:
            info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
        except OSError, ValueError:
            info = {}
        found = info.get("CFBundleIdentifier") if isinstance(info, dict) else None
        if found != BUNDLE_ID:
            raise ReleaseError(tr("в образе {name} — не AFO ({found}): он не ставится", name=image.name,
                                  found=found or "?"))  # fmt: skip
        if info.get("CFBundleShortVersionString") != version:
            raise ReleaseError(tr("в образе {name} — AFO {found}, а выпуск — {version}: он не ставится",
                                  name=image.name, found=info.get("CFBundleShortVersionString") or "?",
                                  version=version))  # fmt: skip
        _tool(["codesign", "--verify", "--deep", "--strict", str(app)],
              N_("подпись AFO.app из образа {name} не сходится: {why}"), name=image.name)  # fmt: skip
    except BaseException:
        shutil.rmtree(app, ignore_errors=True)
        raise
    return app


def auto(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (AUTO_KEY,)).fetchone()
    return bool(json.loads(row[0])) if row else True


def set_auto(conn: sqlite3.Connection, on: bool) -> None:
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
        " value = excluded.value, updated_at = excluded.updated_at",
        (AUTO_KEY, json.dumps(bool(on)), utc_now()),
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _remove(path: Path) -> None:
    """A file or a folder (a Mac's AFO.app taken out of its image) gone, whichever it is."""
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def _said(log_file: str) -> str:
    """The installer's last error from its log (Inno Setup writes «Error» lines in English)."""
    try:
        lines = Path(log_file).read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return ""
    errors = [line for line in lines if "rror" in line]
    return (errors or [line for line in lines if line.strip()] or [""])[-1].strip()[:300]


class Releases:
    """AFO's newest release, checked now and then (unless the person turned it off), its installer's download and
    its run."""

    def __init__(self, db, bus, folder: Path):
        self._db = db
        self._bus = bus
        self.folder = folder  # <data>/updates
        self.found: dict[str, Any] | None = None
        self.error = ""
        self.checked = ""
        self.job: dict[str, Any] = {"status": "idle"}  # idle | downloading | ready | installing | failed | updated
        self._task: asyncio.Task | None = None
        self._watch_task: asyncio.Task | None = None
        self._checking: asyncio.Task | None = None  # the check going on: a second caller waits for it (Н17)
        self._installer: asyncio.Task | None = None  # the installer started, watched while the hub lives (Н19)
        self._cancel = threading.Event()
        self._shown = 0.0

    async def start(self) -> None:
        await self.after_update()
        self._watch_task = asyncio.create_task(self._watch())

    async def stop(self) -> None:
        self._cancel.set()
        for task in (self._watch_task, self._task, self._checking, self._installer):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task

    async def _watch(self) -> None:
        await asyncio.sleep(FIRST_CHECK_S)
        while True:
            if await self._db.acall(auto):
                await self.check()
            await asyncio.sleep(CHECK_EVERY_S)

    async def _publish(self, persist: bool = True) -> None:
        await self._bus.publish("release.changed", {"job": dict(self.job)}, persist=persist)

    async def state(self) -> dict[str, Any]:
        found = self.found or {}
        return {"current": __version__, "latest": found.get("version", ""),
                "newer": bool(found) and newer(found["version"], __version__), "size": found.get("size", 0),
                "url": found.get("url", ""), "notes": found.get("notes", ""), "published": found.get("published", ""),
                "auto": await self._db.acall(auto), "installed": program_folder() is not None,
                "checked": self.checked, "error": self.error, "job": dict(self.job)}  # fmt: skip

    async def check(self) -> dict[str, Any]:
        """A look at GitHub for a newer AFO. One at a time (the settings' audit, Н17): a second caller - another
        click, the 12-hourly check - waits for the one going on, and none takes longer than CHECK_LIMIT_S - below the
        window's 30 s, which said «хаб не отвечает» while GitHub's two answers of 30 s each went on."""
        if self._checking is None or self._checking.done():
            self._checking = asyncio.create_task(self._check())
        return await asyncio.shield(self._checking)  # a caller gone does not stop it for the others

    async def _check(self) -> dict[str, Any]:
        try:
            async with asyncio.timeout(CHECK_LIMIT_S), httpx.AsyncClient(timeout=30.0, follow_redirects=True) as http:
                self.found = await latest(http)  # the limit of all its requests together is the one that ends it
            self.error = ""
        except ReleaseError as exc:
            self.error = str(exc)
            log.info("AFO's releases: %s", exc)
        except TimeoutError:
            self.error = tr("GitHub не ответил за {seconds} с", seconds=f"{CHECK_LIMIT_S:g}")
            log.info("AFO's releases: GitHub did not answer in %s s", CHECK_LIMIT_S)
        self.checked = utc_now()
        if self.found and newer(self.found["version"], __version__):
            log.info("AFO %s is out (this is %s)", self.found["version"], __version__)
            if self.job.get("status") == "updated":  # the update just made is the past now: the newer one may come
                self.job = {"status": "idle"}  # (live on 2026-11-05 «updated» kept 0.1.3 from being offered)
            elif self.job.get("status") in ("ready", "failed") and newer(self.found["version"], self.job["version"]):
                # the settings' audit (Н16): an older version's installer is not the one to offer - the newer one
                # downloads in its place (and its download removes the older file)
                self.job = {"status": "idle"}
        await self._publish()
        return await self.state()

    def download(self) -> dict[str, Any]:
        found = self.found
        if not found or not newer(found["version"], __version__):
            raise ReleaseError(tr("нет версии новее этой — проверьте обновления ещё раз"))
        if self._task is not None and not self._task.done():
            return dict(self.job)
        self._cancel = threading.Event()
        self.job = {"status": "downloading", "version": found["version"], "done": 0, "total": found["size"],
                    "error": "", "file": ""}  # fmt: skip
        self._task = asyncio.create_task(self._download(found, self.folder / found["name"]))
        return dict(self.job)

    async def _download(self, found: dict[str, Any], dest: Path) -> None:
        loop = asyncio.get_running_loop()

        def report(done: int) -> None:  # in the download's thread
            self.job["done"] = done
            now = time.monotonic()
            if now - self._shown >= PROGRESS_S:
                self._shown = now
                asyncio.run_coroutine_threadsafe(self._publish(persist=False), loop)

        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            for pattern in DOWNLOADS:  # one installer kept: the newest
                for old in self.folder.glob(pattern):
                    if old.name != dest.name:
                        _remove(old)
            whole = dest.is_file() and await asyncio.to_thread(_sha256, dest) == found["sha256"]
            if not whole:
                await asyncio.to_thread(hf.download, found["download"], dest, size=found["size"],
                                        sha256=found["sha256"], token=None, report=report,
                                        cancel=self._cancel)  # fmt: skip
            app = await asyncio.to_thread(take_out, dest, found["version"]) if sys.platform == "darwin" else None
            self.job.update(status="ready", done=found["size"], file=str(dest), **({"app": str(app)} if app else {}))
        except hf.Cancelled:
            self.job.update(status="idle")
        except (hf.HubError, OSError, ReleaseError) as exc:
            self.job.update(status="failed", error=str(exc))
        await self._publish()

    def cancel(self) -> dict[str, Any]:
        self._cancel.set()
        return dict(self.job)

    async def install(self) -> dict[str, Any]:
        """The installer started over the installed program, and watched (the settings' audit, Н19): it stops this hub
        before it writes anything (installer/afo.iss, LetGo), so one that ends while the hub lives did not put AFO in
        - the job is «failed» in words, not «Ставится AFO…» with no button till the hub's restart. The disk and the
        start go off the hub's loop («рядом» 5 of its check); two clicks start one installer."""
        if self.job.get("status") != "ready":
            raise ReleaseError(tr("сначала скачайте новую версию"))
        self.job.update(status="installing")  # before any await: a second click finds it so
        try:
            process, log_file = await asyncio.to_thread(self._start_installer, Path(self.job.get("file", "")),
                                                        self.job["version"])  # fmt: skip
        except ReleaseError:
            self.job.update(status="ready")
            raise
        log.info("installing AFO %s over %s", self.job["version"], __version__)
        self._installer = asyncio.create_task(self._installer_ended(process, self.job["version"], log_file))
        return dict(self.job)

    def _start_installer(self, setup: Path, version: str) -> tuple[subprocess.Popen, Path]:
        """In a thread: the installer started; the note for the hub after it written once it runs. A Mac's (M4.2): a
        script of its own (`MAC_UPDATE`) replaces AFO.app whole - in a session of its own, it outlives the hub it
        stops; AFO.app in a folder this account cannot write - the image opened in Finder, to drag it in by hand."""
        program = program_folder()
        if program is None:
            raise ReleaseError(tr("Это рабочая копия AFO: её обновляют через git (git pull), а установщик поставил бы "
                                  "рядом отдельную программу."))  # fmt: skip
        mac = sys.platform == "darwin"
        if not setup.is_file() or (mac and not Path(self.job.get("app", "")).is_dir()):
            raise ReleaseError(tr("сначала скачайте новую версию"))
        log_file = self.folder / "install.log"
        log_file.unlink(missing_ok=True)  # what it says is this run's, not an earlier one's
        options = {"cwd": str(self.folder), "close_fds": True, "stdin": subprocess.DEVNULL,
                   "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}  # fmt: skip
        if mac and not (os.access(program.parent, os.W_OK) and os.access(program, os.W_OK)):
            subprocess.Popen([OPEN, str(setup)], **options)  # the image in Finder: AFO.app to drag from it
            raise ReleaseError(tr("AFO.app лежит в папке {folder}, куда этой учётной записи писать нельзя: образ новой "
                                  "версии открыт — перетащите из него AFO.app в эту папку сами",
                                  folder=program.parent))  # fmt: skip
        try:
            if mac:
                script = self.folder / MAC_SCRIPT
                script.write_text(MAC_UPDATE, encoding="utf-8", newline="\n")
                command = ["/bin/sh", str(script), str(program), self.job["app"], str(log_file), OPEN]
                process = subprocess.Popen(command, start_new_session=True, **options)
            else:
                command = install_command(setup, log_file)
                try:
                    process = subprocess.Popen(command, creationflags=DETACHED | BREAKAWAY, **options)
                except OSError:  # the hub's job does not let its children out: the installer still outlives the hub
                    process = subprocess.Popen(command, creationflags=DETACHED, **options)
        except OSError as exc:  # no note left: the next hub would say «не установилась» of what never ran
            raise ReleaseError(tr("установщик не запустился: {error}", error=exc)) from exc
        note = {"from": __version__, "to": version, "log": str(log_file)}
        try:
            (self.folder / PENDING).write_bytes(json.dumps(note).encode("utf-8"))
        except OSError as exc:  # it runs all the same; the hub after it will not say how it went
            log.warning("the note for the hub after the installer was not written: %s", exc)
        return process, log_file

    async def _installer_ended(self, process: subprocess.Popen, version: str, log_file: Path) -> None:
        """Waits for the installer while the hub lives (a look each INSTALLER_POLL_S - no thread held, the hub's
        own end is not kept waiting); ended - it did not put AFO in: its note gone, the job «failed» with its words."""
        while (code := process.poll()) is None:
            await asyncio.sleep(INSTALLER_POLL_S)
        await asyncio.to_thread((self.folder / PENDING).unlink, missing_ok=True)
        why = await asyncio.to_thread(_said, str(log_file)) or tr("код выхода {code}", code=code)
        error = tr("Установщик закрылся, не поставив AFO {version}: {why}", version=version, why=why)
        self.job = {"status": "failed", "version": version, "error": error}
        log.warning("the installer of AFO %s ended while the hub lives (code %s): %s", version, code, why)
        await self._publish()

    async def after_update(self) -> None:
        """The hub after the installer: the note left before it says which version was to come."""
        marker = self.folder / PENDING
        try:
            note = json.loads(marker.read_text(encoding="utf-8"))
        except OSError, ValueError:
            return
        marker.unlink(missing_ok=True)
        if note.get("to") == __version__:
            for old in [*(o for pattern in LEFTOVERS for o in self.folder.glob(pattern)), self.folder / "install.log"]:
                _remove(old)
            self.job = {"status": "updated", "version": __version__, "from": note.get("from", "")}
            log.info("updated from %s to %s", note.get("from"), __version__)
            await self._bus.publish("release.updated", {"version": __version__, "from": note.get("from", "")})
            return
        why = _said(note.get("log", "")) or tr("установщик не сказал почему")
        error = tr("AFO {version} не установилась: {why}", version=note.get("to", ""), why=why)
        self.job = {"status": "failed", "version": note.get("to", ""), "error": error}
        log.warning("the update to %s did not happen: %s", note.get("to"), why)

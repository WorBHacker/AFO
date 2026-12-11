"""A picture of a web page for a model that sees pictures (61.7): how a page its tasks made looks.

Microsoft Edge (in Windows 11 already) draws the page without a window - `--headless=new --screenshot` - with its own
empty profile in a temporary folder: the person's tabs, passwords and cookies are not touched, and the folder goes
when the picture is taken. Only this computer's pages - http(s) on localhost, 127.0.0.1 or [::1], not the ports of
AFO itself (the hub, llama-swap) - and the HTML files of a project or of a task's copy; sites of the internet are
web_fetch's (D19). Nothing leaves the computer while the page is drawn: every request but this computer's goes to a
proxy that is not there, so a page's fonts or pictures from the internet are not fetched. The page's scripts get a
few seconds (`--virtual-time-budget`) before the picture is taken.

An HTML file is not opened as file:// (ВО2: such a page drew the project's `.env` and any file of the disk in its
frames, and the picture went to the model): it comes through a server of the hub's own (`Files`) on 127.0.0.1, on a
port the system chose, there for the one picture only. The server gives the files inside the page's folder (the
project or the task's copy), never a secret one and never the hub's own data; anything else is 404. A page that came
over http cannot open a file: address, so a frame to a file beside the project stays empty. AFO's own ports are
closed to whatever the page asks for as well - a frame, a script's request, a redirect - by Edge's host rule
(`closed`).

A Mac has no Edge of its own (M5.3в): Edge from a folder of programs, else Google Chrome - the same program inside, the
same switches, and the Keychain not asked (`QUIET`: Chrome's passwords' key, a window of the Mac's own).

ВО74: the server's address has a mark of the picture's own as the first part of its path, and its first answer gives
Edge the mark as a cookie (for addresses from the root, `/assets/app.js`): another program of this computer that
finds the port while the page is drawn gets nothing. A text file it gives goes through the secret filter - a key in
an ordinary file is not drawn. The ports of the models' own servers - the programs llama-swap started - are closed
as AFO's are, read from the system's list of connections: llama-swap is asked nothing."""

from __future__ import annotations

import contextlib
import hmac
import logging
import mimetypes
import os
import secrets
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import psutil

from .processes import listening_sockets
from .projects import ProjectError, resolve_inside, secret_file
from .secret_filter import clean, is_secret_file

log = logging.getLogger("hub.snapshot")

TIMEOUT_S = 30.0  # Edge took 1-2 s for a page on this computer (2026-11-20)
SCRIPTS_MS = 3000  # the page's own time to run its scripts before the picture
WIDTH, HEIGHT = 1280, 800
SIZES = {"width": (320, 1920), "height": (240, 3000)}
LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
PAGES = (".html", ".htm")
NOWHERE = "http://127.0.0.1:9"  # the proxy every request but this computer's goes to: nothing listens there
PNG = b"\x89PNG\r\n\x1a\n"
IEND = b"\x00\x00\x00\x00IEND\xaeB`\x82"  # the last chunk of every PNG: the file is whole
LOOK_S = 0.1  # how often the picture is looked for
COUNT_S = 1.0  # how often Edge's processes are counted while the picture is not there
QUIT_S = 3.0  # Edge's own time to end after the picture
HOST = "127.0.0.1"  # where the server of a file's page listens: this computer only
IDLE_S = 10.0  # a connection to that server that says or takes nothing for this long is closed
CHUNK = 64 * 1024  # of a file, at a time
# why the server gives no file - its 404's own words, which Edge's console repeats and page_check tells the model
NO_FILE = "no such file"
SECRET = "a file of secrets: it is not shown"
OUTSIDE = "not a file of the project: it is not shown"
TOO_BIG = "a text file too big to be looked through for keys: it is not shown"
REFUSALS = (NO_FILE, SECRET, OUTSIDE, TOO_BIG)
TYPES = mimetypes.MimeTypes()  # Python's own table: the registry of Windows may call .js text/plain
COOKIE = "afo-page"  # the picture's mark, for the page's addresses from the root (ВО74)
TEXT_MAX = 8 * 1024 * 1024  # a text file is read whole to go through the secret filter (ВО74): no bigger one is given
BINARY = frozenset({"application/octet-stream", "application/wasm", "application/pdf", "application/zip",
                    "application/gzip", "application/x-tar", "application/vnd.ms-fontobject"})  # fmt: skip

PAGE_SNAPSHOT: dict[str, Any] = {
    "name": "page_snapshot",
    "description": "A picture of a web page as a browser draws it - to see how a page your tasks made looks. A page "
    "of this computer (`url`: http://localhost:PORT/...) or an HTML file (`path`) of a task's copy (`task_id`) or of "
    "your project. The picture comes to you after the result. Not for sites of the internet: the page is drawn "
    "without them.",
    "parameters": {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "A page of this computer: http://localhost:PORT/..."},
            "path": {"type": "string", "description": "An HTML file, as the task's or the project's files name it."},
            "task_id": {"type": "string", "description": "The task whose copy holds `path`, as your batch named it."},
            "project": {"type": "string", "description": "Which project, when there are several."},
            "width": {"type": "integer", "description": f"The window's width in pixels, {WIDTH} if not given."},
            "height": {"type": "integer", "description": f"The window's height in pixels, {HEIGHT} if not given."},
        },
    },
}
NAME = PAGE_SNAPSHOT["name"]
# a Mac's browsers for pages, the first one there: Edge as on Windows, else Chrome (M5.3в)
MAC_BROWSERS = ("Microsoft Edge", "Google Chrome")
MAC_FOLDERS = (Path("/Applications"), Path.home() / "Applications")
# a Mac's Chrome asks the Keychain for its passwords' key at start - a window of the Mac's own; a test keychain instead
QUIET = ["--use-mock-keychain"] if sys.platform == "darwin" else []


class SnapshotError(Exception):
    """The picture cannot be taken; the message is for the model."""


def edge(folders: Iterable[Path] = MAC_FOLDERS) -> Path | None:
    """The browser's program: Edge - where Windows says it is (App Paths), else where it is put; on a Mac Edge, else
    Chrome, in a folder of programs (`folders`), the program inside its .app."""
    if sys.platform == "darwin":
        for name in MAC_BROWSERS:
            for folder in folders:
                program = Path(folder) / f"{name}.app" / "Contents" / "MacOS" / name
                if program.is_file() and os.access(program, os.X_OK):
                    return program
        return None
    found: list[str] = []
    try:
        import winreg

        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
                with winreg.OpenKey(root, key) as opened:
                    found.append(str(winreg.QueryValueEx(opened, "")[0]))
            except OSError:
                continue
    except ImportError:  # not Windows
        pass
    for folder in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        if os.environ.get(folder):
            found.append(str(Path(os.environ[folder]) / "Microsoft" / "Edge" / "Application" / "msedge.exe"))
    return next((Path(p.strip('"')) for p in found if p and Path(p.strip('"')).is_file()), None)


def who(program: Path) -> str:
    """The browser in what the model is told: Edge (Windows' msedge.exe, a Mac's Microsoft Edge), or Chrome."""
    return "Chrome" if "chrome" in program.name.lower() else "Edge"


def missing(tool: str) -> str:
    """No browser for `tool`: which would do."""
    if sys.platform == "darwin":
        return f"neither Microsoft Edge nor Google Chrome is found on this Mac: {tool} needs one of them"
    return f"Microsoft Edge is not found on this computer: {tool} needs it"


def page_url(url: Any, own_ports: set[int]) -> str:
    """A page of this computer the model may see, or SnapshotError: http(s), localhost or a loopback address, not a
    port of AFO itself."""
    text = str(url or "").strip()
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise SnapshotError("`url`: a page of this computer, http://localhost:PORT/... (an HTML file: `path`)")
    if parts.hostname.lower() not in LOOPBACK:
        raise SnapshotError(f"{parts.hostname} is not this computer: only pages of this computer are drawn here - "
                            "localhost, 127.0.0.1, [::1]; web_fetch reads sites of the internet")  # fmt: skip
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise SnapshotError(f"`url`: {exc}") from None
    if port in own_ports:
        raise SnapshotError(f"port {port} is AFO's own (the hub or llama-swap): its pages are not shown")
    return text


@dataclass(frozen=True)
class FilePage:
    """An HTML file of a project or of a task's copy, as take() and pagecheck.check() open it: through a server of
    its folder (`Files`)."""

    root: Path  # the project's folder or the task's copy: what the page may load
    rel: str  # the file inside it, with `/`


class _Server(socketserver.ThreadingTCPServer):
    """The listening socket of `Files`: a thread a connection, and the connections it holds now."""

    daemon_threads = True  # a connection still open does not hold the hub's end
    allow_reuse_address = False  # the port is the system's choice: nobody needs it again
    request_queue_size = 64  # Edge opens several connections at once

    def __init__(self, handler: type[BaseHTTPRequestHandler]):
        self.held: set[socket.socket] = set()
        self.holding = threading.Lock()
        super().__init__((HOST, 0), handler)

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows: no other program binds the same port beside the hub
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, client_address) -> None:
        with self.holding:
            self.held.add(request)
        super().process_request(request, client_address)

    def shutdown_request(self, request) -> None:
        with self.holding:
            self.held.discard(request)
        super().shutdown_request(request)

    def handle_error(self, request, client_address) -> None:  # Edge closed a connection: not a traceback on stderr
        log.debug("the page's server: a connection ended early", exc_info=True)

    def drop(self) -> None:
        """The connections still open end now: their threads with them."""
        with self.holding:
            held = list(self.held)
        for request in held:
            with contextlib.suppress(OSError):
                request.shutdown(socket.SHUT_RDWR)


class Files:
    """The hub's own server for one picture of an HTML file (ВО2): http://127.0.0.1:<a port the system chose>/, its
    files those inside `root` - not a secret one (D10), not the hub's own data, not what a link or another spelling
    of a path leads out to. Everything else is 404, and what was refused is written down (`refused`, the hub's log).
    It listens from its making to close(), in a thread of its own; each picture has its own."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.refused: list[tuple[str, str]] = []  # (the path asked for, without the mark; why not)
        self.mark = secrets.token_urlsafe(16)  # the first part of the page's address: no other program knows it
        files = self

        class Handler(BaseHTTPRequestHandler):
            timeout = IDLE_S
            server_version, sys_version = "AFO", ""

            def log_message(self, *_args) -> None:  # not to stderr
                pass

            def do_GET(self) -> None:
                files._answer(self, body=True)

            def do_HEAD(self) -> None:
                files._answer(self, body=False)

        self._server = _Server(Handler)
        self.port: int = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05},
                                        name=f"afo-page-files-{self.port}", daemon=True)  # fmt: skip
        try:
            self._thread.start()
        except BaseException:
            self._server.server_close()
            raise

    def address(self, rel: str) -> str:
        """The address of a file inside the root, for Edge: after the picture's mark."""
        return f"http://{HOST}:{self.port}/{self.mark}/{quote(rel)}"

    def _unmarked(self, request: BaseHTTPRequestHandler) -> tuple[str, bool]:
        """The path a request asks for inside the server, and whether it is the picture's own (ВО74): its path
        begins with the mark, or it carries the cookie the page's first answer gave Edge - an address from the root."""
        path, mark = request.path, f"/{self.mark}"
        if path == mark or path.startswith(mark + "/"):
            return path[len(mark) :] or "/", True
        for part in request.headers.get("Cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE and hmac.compare_digest(value.encode(), self.mark.encode()):
                return path, True
        return path, False

    def close(self) -> None:
        """The server is gone: nothing listens on its port, its thread has ended, its open connections are cut."""
        try:
            self._server.shutdown()
            self._thread.join(5)
        finally:
            self._server.server_close()
            self._server.drop()

    def find(self, host: str, asked: str) -> Path | str:
        """The file a request names (`host`: its Host header, `asked`: its path), or why it is not given - one of
        REFUSALS. The path is decoded once (`%2e%2e` is `..`, `%5c` is `\\`) and resolved as the system would open
        it, links followed; what is not inside the root after that is not given. Refused before the disk is asked:
        another name than the server's own (a page of the internet that names this computer), `\\` and `:` (a drive,
        a share, another stream of a file - `page.html::$DATA`), `..`, a name that ends with a dot or a space
        (Windows opens `.env.` as `.env`). Short names (`SECRET~1.ENV`) and links are judged by the file they are;
        git's own folder is no page's file."""
        if host != f"{HOST}:{self.port}":
            return OUTSIDE
        rel = unquote(asked.split("?", 1)[0].split("#", 1)[0]).strip("/")
        if "\\" in rel or ":" in rel or "\0" in rel or any(part != part.rstrip(". ") for part in rel.split("/")):
            return OUTSIDE
        if not rel:
            return NO_FILE  # a folder is not listed
        try:
            if secret_file(self.root, rel):
                return SECRET
            target = resolve_inside(self.root, rel)
            inside = target.relative_to(self.root).as_posix()
            if is_secret_file(inside):  # a link to a folder of secrets
                return SECRET
            if inside.casefold().split("/")[0] == ".git":  # git's own: its config may hold a token in an address
                return OUTSIDE
            return target if target.is_file() else NO_FILE
        except ProjectError:
            return OUTSIDE
        except OSError, ValueError:
            return NO_FILE

    def _answer(self, request: BaseHTTPRequestHandler, *, body: bool) -> None:
        path, ours = self._unmarked(request)
        if ours:
            found = self.find(request.headers.get("Host", ""), path)
        else:  # (ВО74) another program, or a page that is not this picture's: Edge's icon only
            found = NO_FILE if path == "/favicon.ico" else OUTSIDE
        opened = None
        if isinstance(found, Path):
            try:
                opened = found.open("rb")
            except OSError:  # another program holds it, or it went meanwhile
                found = NO_FILE
        with opened or contextlib.nullcontext():
            kind, packed = TYPES.guess_type(found.name) if isinstance(found, Path) else (None, None)
            text = _text(opened, kind, packed) if opened is not None else None
            if text == TOO_BIG:
                found, opened = TOO_BIG, None
            if opened is None:
                if found != NO_FILE:
                    self.refused.append((path, str(found)))
                    log.warning("a page asked its server for %s: %s", path, found)
                icon = found == NO_FILE and path == "/favicon.ico"  # Edge's own question, not the page's
                request.send_response(204 if icon else 404, None if icon else str(found))
                request.send_header("Content-Length", "0")
                request.end_headers()
                return
            left = len(text) if isinstance(text, bytes) else os.fstat(opened.fileno()).st_size
            request.send_response(200)
            if kind and not packed:  # else Edge looks at the bytes, as it did with a file
                request.send_header("Content-Type", kind)
            request.send_header("Content-Length", str(left))
            request.send_header("Cache-Control", "no-store")
            if request.path.startswith(f"/{self.mark}"):  # the page's own addresses from the root come with it
                request.send_header("Set-Cookie", f"{COOKIE}={self.mark}; Path=/; HttpOnly; SameSite=Strict")
            request.end_headers()
            if isinstance(text, bytes):
                if body:
                    request.wfile.write(text)
                return
            while body and left > 0 and (piece := opened.read(min(CHUNK, left))):
                request.wfile.write(piece)
                left -= len(piece)


def _text(opened: Any, kind: str | None, packed: str | None) -> bytes | str | None:
    """A text file's bytes as the page gets them - through the secret filter (ВО74): a key in an ordinary file was
    given as it was, and drawn -, TOO_BIG for one too big to look through, None for a file given as it is (a picture,
    a font, anything with a NUL in its first 8 KB)."""
    if packed or (kind is not None and kind != "image/svg+xml"
                  and (kind.startswith(("image/", "audio/", "video/", "font/")) or kind in BINARY)):  # fmt: skip
        return None
    head = opened.read(8192)
    if b"\0" in head:
        opened.seek(0)
        return None
    if os.fstat(opened.fileno()).st_size > TEXT_MAX:
        return TOO_BIG
    data = head + opened.read()
    try:
        return clean(data.decode("utf-8")).encode("utf-8")
    except UnicodeDecodeError:  # another code page: its letters stay as they are, a key is ASCII
        return clean(data.decode("latin-1")).encode("latin-1", "replace")


@contextlib.contextmanager
def served(page: str | FilePage) -> Iterator[str]:
    """The address Edge opens for `page` (blocking): a page of this computer - as it is; an HTML file - through its
    own server, which is there while the caller draws and gone after it, whatever happened meanwhile."""
    if isinstance(page, str):
        yield page
        return
    try:
        files = Files(page.root)
    except OSError as exc:
        raise SnapshotError(f"the server for the page's files did not start: {exc}") from None
    try:
        yield files.address(page.rel)
    finally:
        files.close()


def closed(own_ports: Iterable[int]) -> list[str]:
    """Edge's flag that closes AFO's own ports (the hub's, llama-swap's) to whatever a page asks for - a frame, a
    script's request, a redirect - under any name of this computer: such a host is «not found». The models' own
    servers llama-swap started are closed too (ВО74)."""
    ports = set(own_ports)
    rules = ", ".join(f"MAP *:{port} ~NOTFOUND" for port in sorted(ports | started_by(ports)))
    return [f"--host-resolver-rules={rules}"] if rules else []


def started_by(ports: set[int]) -> set[int]:
    """The ports the programs started by whoever listens on `ports` listen on - llama-swap's models' own servers
    (llama-server, sd-server), which a page could reach as it could llama-swap (ВО74). The hub itself is not looked
    into: what its terminals start is the person's. From the system's list of connections - a Mac gives it to root
    alone, and there each process's own sockets are read (processes.listening_sockets, M1.3б): nobody is asked."""
    listening = listening_sockets()
    holders = {pid for pid, _address, port in listening if port in ports and pid != os.getpid()}
    family: set[int] = set()
    for pid in holders:
        with contextlib.suppress(psutil.Error):
            family |= {child.pid for child in psutil.Process(pid).children(recursive=True)}
    return {port for pid, _address, port in listening if pid in family}


def page_file(root: Path, path: Any) -> FilePage:
    """An HTML file inside `root` as take() opens it, or SnapshotError: inside, an HTML file, there, not secret. A
    full path is read as the hub's tools read it - on a Mac from `/` (M1.4б): into the project, or refused."""
    rel = str(path or "").replace("\\", "/").strip()
    rel = rel.rstrip("/") if os.name != "nt" and rel.startswith("/") else rel.strip("/")
    if not rel:
        raise SnapshotError("`path`: the HTML file, as the files name it")
    if Path(rel).suffix.lower() not in PAGES:
        raise SnapshotError(f"{rel}: only an HTML file (.html, .htm) is drawn")
    if secret_file(root, rel):
        raise SnapshotError(f"{rel} is a file of secrets (D10): it is not shown")
    try:
        found = resolve_inside(root, rel)
    except ProjectError as exc:
        raise SnapshotError(str(exc)) from None
    if not found.is_file():
        raise SnapshotError(f"{rel}: there is no such file")
    return FilePage(root, found.relative_to(root).as_posix())


def size(args: dict[str, Any]) -> tuple[int, int]:
    """The window's width and height the model asked for, or SnapshotError."""
    out = []
    for name, default in (("width", WIDTH), ("height", HEIGHT)):
        value = args.get(name, default) or default
        low, high = SIZES[name]
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise SnapshotError(f"`{name}`: a whole number from {low} to {high}")
        out.append(value)
    return out[0], out[1]


def take(page: str | FilePage, width: int = WIDTH, height: int = HEIGHT, *, own_ports: Iterable[int] = (),
         program: Path | None = None, timeout_s: float = TIMEOUT_S) -> bytes:  # fmt: skip
    """The PNG of `page` (blocking): Edge without a window, its own empty profile, the internet and AFO's
    `own_ports` cut off; an HTML file - through its own server, gone when this returns or raises. SnapshotError when
    Edge is not there, does not end in time or leaves no picture."""
    program = program or edge()
    if program is None:
        raise SnapshotError(missing("page_snapshot"))
    with served(page) as address:
        return _take(address, width, height, closed(own_ports), program, timeout_s)


def _take(page: str, width: int, height: int, rules: list[str], program: Path, timeout_s: float) -> bytes:
    folder = Path(tempfile.mkdtemp(prefix="afo-snapshot-"))
    shot = folder / "page.png"
    command = [str(program), "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
               "--disable-extensions", "--disable-sync", "--disable-background-networking",
               "--disable-component-update", "--hide-scrollbars", f"--proxy-server={NOWHERE}", *rules, *QUIET,
               f"--user-data-dir={folder / 'profile'}", f"--window-size={width},{height}",
               f"--virtual-time-budget={SCRIPTS_MS}", f"--screenshot={shot}", page]  # fmt: skip
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    began = time.monotonic()
    try:
        edge_run = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, creationflags=flags)  # fmt: skip
    except OSError as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise SnapshotError(f"{who(program)} did not start: {exc}") from None
    data: bytes | None = None
    try:
        data = _drawn(edge_run, shot, folder.name, began + timeout_s)
    finally:
        _stop(edge_run, folder.name, drawn=data is not None)
        _remove(folder)
    if data is None:
        raise SnapshotError(f"the page was not drawn in {timeout_s:.0f} s")
    if not data.startswith(PNG):
        raise SnapshotError(f"{who(program)} drew no picture of the page")
    return data


def _drawn(edge_run: subprocess.Popen, shot: Path, mark: str, deadline: float) -> bytes | None:
    """The picture once Edge has written all of it; b"" when Edge ended without one; None when the time is out. The
    Edge started may hand the page to a process of its own and end at once (Edge 157, 2026-11-22: it ends in 0.04 s,
    the picture comes 0.4 s later) - the picture is waited for, not the process started."""
    counted = 0.0
    while True:
        data = _whole(shot)
        if data is not None:
            return data
        now = time.monotonic()
        if now >= deadline:
            return None
        if edge_run.poll() is not None and now - counted >= COUNT_S:
            if not _left(mark):  # nobody of this Edge is drawing any more
                return _whole(shot) or b""
            counted = time.monotonic()
        time.sleep(LOOK_S)


def _whole(shot: Path) -> bytes | None:
    """The picture's bytes when the file is a whole PNG (its last chunk is there), else None."""
    try:
        data = shot.read_bytes()
    except OSError:  # not there yet, or Edge is writing it
        return None
    return data if data.startswith(PNG) and data.endswith(IEND) else None


def _left(mark: str) -> list[psutil.Process]:
    """Edge's processes of this picture: its profile's folder in their command line - the person's own Edge is not
    one of them. On a Mac the browser's (Microsoft Edge Helper (Renderer), Google Chrome Helper (GPU), ...)."""
    found = []
    for process in psutil.process_iter(["name", "cmdline"]):
        name = (process.info.get("name") or "").lower()
        ours = name.startswith(("microsoft edge", "google chrome")) if sys.platform == "darwin" else name.startswith(
            "msedge")  # fmt: skip
        if ours and any(mark in arg for arg in process.info.get("cmdline") or []):
            found.append(process)
    return found


def _stop(edge_run: subprocess.Popen, mark: str, *, drawn: bool) -> None:
    """Edge ends before its profile goes: after the picture it gets a moment to end by itself; a page not drawn in
    time - stopped at once, the process started and the ones it left drawing."""
    with contextlib.suppress(subprocess.TimeoutExpired):
        edge_run.wait(QUIT_S if drawn else 0)
    if edge_run.poll() is None:
        _kill(edge_run)
    family = _left(mark)
    if drawn and family:
        _, family = psutil.wait_procs(family, timeout=QUIT_S)
    for member in family:
        with contextlib.suppress(psutil.Error):
            member.kill()
    psutil.wait_procs(family, timeout=5)


def _kill(edge_run: subprocess.Popen) -> None:
    """Edge and the processes it started: a page that did not end in time."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(edge_run.pid)], capture_output=True, check=False,
                       creationflags=subprocess.CREATE_NO_WINDOW)  # fmt: skip
    else:
        edge_run.kill()
    with contextlib.suppress(subprocess.TimeoutExpired):
        edge_run.wait(5)


def _remove(folder: Path) -> None:
    """The temporary profile goes; a helper of Edge may hold a file of it a moment longer."""
    for _ in range(10):
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(0.3)

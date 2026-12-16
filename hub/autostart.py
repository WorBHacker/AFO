"""Starting by itself (Q8): AFO at login (Windows' Run key, a Mac's LaunchAgent), llama-swap together with the hub.

- At login: a value in the user's Run key (HKCU\\...\\CurrentVersion\\Run, "AFO") that runs `pythonw -m app --tray` -
  AFO in the tray (43.4, the user's word 2026-11-13), its window starts the hub; no console, no administrator rights.
  Off until the user turns it on in Settings (or the installer's task); off again removes the value. A value under an
  old name ("AFO hub" - the hub alone, before 43.4; "LocalChat hub", before 10.4b) becomes this one when the hub
  starts. On a Mac the same value is the user's LaunchAgent (LaunchAgentStore, M1.5а).
- llama-swap: when the hub starts and llama-swap does not answer on this computer, the hub starts it hidden and on
  its own - it keeps running when the hub stops, as the hub does when the window closes (D2). What it starts:
  LOCALCHAT_LLAMA_SWAP_START, else the script or llama-swap.exe chosen in Settings (10.3), else the start script beside
  the checkout on the computer it was built on, else the llama-swap.exe the first-run wizard put in AFO's engines
  (10.2) - an .exe gets the config (hub/llama_config.py) and the address. On unless the user turns it off in
  Settings. Its output goes to data/logs/llama-swap.out.log. When another program holds its port (Tomcat or a model
  of Strata on 8080), an .exe is told to listen on a free port after it, kept in the database (39.2, llama_swap_url,
  chosen at the hub's start); a script listens where it says - it is not started, and the hub says who holds the
  port (23.4).
- The hub's own port: when another program holds it, the hub listens on a free one after it and stays there, kept in
  the database too (43.9, hub_port); hub.json says where it is.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx
import psutil

from common import samepath
from common.i18n import N_, tr
from common.paths import PROJECT_ROOT, engines_home

from . import processes
from .db import read_only, utc_now

log = logging.getLogger("hub.autostart")

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "AFO"
OLD_RUN_VALUES = ("AFO hub", "LocalChat hub")  # the hub alone (before 43.4), and before the name AFO (10.4b)
RUN_STORE_ENV = "LOCALCHAT_RUN_KEY"  # "memory": tests and throwaway runs never touch the registry
LAUNCH_AGENTS_ENV = "LOCALCHAT_LAUNCH_AGENTS"  # a Mac's LaunchAgents folder elsewhere: tests
LAUNCH_LABEL = "local.afo.tray"  # AFO's LaunchAgent on a Mac (M1.5а)
LLAMA_SWAP_START_ENV = "LOCALCHAT_LLAMA_SWAP_START"
SWAP_PROGRAM = "llama-swap.exe" if os.name == "nt" else "llama-swap"  # llama-swap's own program (the wizard's, 10.2)
SCRIPTS = (".cmd", ".bat") if os.name == "nt" else (".sh", ".command")  # a start script (M1.5б: a Mac's - the shell's)
DEFAULT_LLAMA_SWAP_START = PROJECT_ROOT.parent / "llama-swap" / ("start-llama-swap" + SCRIPTS[0])
LLAMA_SWAP_SETTING = "autostart.llama_swap"
START_SETTING = "llama_swap.start"  # the script or llama-swap.exe chosen in the window (10.3)
configured_start: Path | None = None  # the chosen one, as the hub read it from its settings
FOUND_START_SETTING = "llama_swap.found_start"  # the running llama-swap's program, kept
found_start: Path | None = None
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
START_KINDS = (".exe" if os.name == "nt" else "", *SCRIPTS)  # what may start llama-swap ("" - a Mac's program)
CONFIG_KINDS = (".yaml", ".yml")
READY_TIMEOUT_S = 60.0  # llama-swap itself starts in a second; models load only when asked
PORT_SETTING = "llama_swap.port"  # where AFO's own llama-swap moved when another program held its port (39.2)
PORTS_TRIED = 20  # the ports after the default one it may move to (llama-swap, the hub)
HUB_PORT_SETTING = "hub.port"  # where the hub moved when another program held its port, and which it wanted (43.9)
BREAKAWAY = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB
STOP_WAIT_S = 10.0  # llama-swap and what it runs, after «Выход» (43.2): then killed
HEALTH_WAIT_S = 1.0  # another AFO hub's /v1/health, asked before «Выход» touches a llama-swap it may share


class RunStore(Protocol):
    def get(self) -> str | None: ...
    def set(self, command: str) -> None: ...
    def delete(self) -> None: ...


class RegistryRunStore:
    """A value in the user's Run key in the Windows registry."""

    def __init__(self, name: str = RUN_VALUE) -> None:
        self.name = name

    def get(self) -> str | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                return str(winreg.QueryValueEx(key, self.name)[0])
        except FileNotFoundError:
            return None

    def set(self, command: str) -> None:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.SetValueEx(key, self.name, 0, winreg.REG_SZ, command)

    def delete(self) -> None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, self.name)
        except FileNotFoundError:
            pass


class MemoryRunStore:
    def __init__(self) -> None:
        self.value: str | None = None

    def get(self) -> str | None:
        return self.value

    def set(self, command: str) -> None:
        self.value = command

    def delete(self) -> None:
        self.value = None


class LaunchAgentStore:
    """AFO at a Mac's login (the macOS plan, M1.5а): the user's LaunchAgent - ~/Library/LaunchAgents/<label>.plist,
    which launchd runs at login (RunAtLoad); what the program started - the hub, llama-swap - stays when it ends
    (AbandonProcessGroup). The value is the command as the Run key holds it (`"<python>" -m app --tray`); the file
    gives it back. Written whole, as the registry's value is: a half-written file is never read."""

    def __init__(self, folder: Path | None = None) -> None:
        self.folder = folder or Path(os.environ.get(LAUNCH_AGENTS_ENV) or Path.home() / "Library" / "LaunchAgents")
        self.path = self.folder / f"{LAUNCH_LABEL}.plist"

    def get(self) -> str | None:
        import plistlib

        try:
            args = plistlib.loads(self.path.read_bytes()).get("ProgramArguments") or []
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:  # a file that is not a plist: there, but not AFO's to read
            log.warning("the LaunchAgent %s could not be read: %s", self.path, exc)
            return f'"{self.path}"'
        return f'"{args[0]}" ' + " ".join(args[1:]) if args else None

    def set(self, command: str) -> None:
        import plistlib

        value = command.strip()
        rest = value.split('"', 2)[2] if value.startswith('"') else value.partition(" ")[2]
        job = {"Label": LAUNCH_LABEL, "ProgramArguments": [str(login_program(value)), *rest.split()],
               "RunAtLoad": True, "AbandonProcessGroup": True, "ProcessType": "Interactive",
               "WorkingDirectory": str(PROJECT_ROOT)}  # fmt: skip
        self.folder.mkdir(parents=True, exist_ok=True)
        part = self.path.with_name(self.path.name + ".part")
        part.write_bytes(plistlib.dumps(job))
        os.replace(part, self.path)

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)


def default_run_store(name: str = RUN_VALUE) -> RunStore:
    """The registry's Run key on Windows; a Mac's LaunchAgent - for AFO's own name only, the old names have none."""
    if os.environ.get(RUN_STORE_ENV, "").lower() == "memory":
        return MemoryRunStore()
    if os.name == "nt":
        return RegistryRunStore(name)
    if sys.platform == "darwin" and name == RUN_VALUE:
        return LaunchAgentStore()
    return MemoryRunStore()


def renamed(store: RunStore, olds: list[RunStore]) -> None:
    """The hub at login under an old name becomes AFO's «AFO» - AFO in the tray now (10.4b, 43.4); one set already
    stays."""
    for old in olds:
        try:
            if old.get():
                if not store.get():
                    store.set(login_command())
                old.delete()
        except OSError as exc:
            log.warning("the login value under an old name stays: %s", exc)


def login_command() -> str:
    """`pythonw -m app --tray` of this installation: AFO in the tray, no console window (43.4); it starts the hub."""
    exe = Path(sys.executable)
    windowless = exe.with_name("pythonw.exe")
    return f'"{windowless if windowless.exists() else exe}" -m app --tray'


def login_enabled(store: RunStore) -> bool:
    """AFO starts at login - this copy of it (2026-11-27): a value that runs another copy is not «on» here."""
    value = store.get()
    return bool(value) and login_other(value) is None


def login_program(value: str) -> Path:
    """The program a login value runs: its first part, in quotes or not."""
    value = value.strip()
    if value.startswith('"'):
        return Path(value[1:].split('"', 1)[0])
    return Path(value.split(" ", 1)[0])


def copy_folder(program: Path) -> Path:
    """The AFO copy a Python belongs to: <copy>\\python\\pythonw.exe (installed), <copy>\\.venv\\Scripts\\pythonw.exe (a
    checkout; a Mac's: <copy>/.venv/bin/python3), a Mac's AFO.app/Contents/MacOS/python (M4.1)."""
    folder = program.parent
    if folder.name == "MacOS" and folder.parent.name == "Contents" and folder.parent.parent.suffix == ".app":
        return folder.parent.parent
    if folder.name.lower() in ("scripts", "bin"):
        folder = folder.parent
    return folder.parent if folder.name.lower() in ("python", ".venv", "venv") else folder


def login_other(value: str | None) -> Path | None:
    """The folder of another AFO copy the login value runs - None: none set, or it is this one (python.exe and
    pythonw.exe beside it are one copy). The user's word 2026-11-27, «создаёт в трей ещё одну afo»: the value ran the
    development folder's copy - its own data, lock and tray icon - and the installed AFO, opened later, was a second;
    its switch said «on», as it said for any value."""
    if not value:
        return None
    theirs = login_program(value).parent
    ours = Path(sys.executable).parent
    if samepath.key(os.path.abspath(theirs)) == samepath.key(os.path.abspath(ours)):  # as the disk compares names
        return None
    return copy_folder(login_program(value))


def set_login(store: RunStore, on: bool) -> None:
    if on:
        store.set(login_command())
    else:
        store.delete()


# --- llama-swap ---


def llama_swap_script() -> Path:
    """What starts llama-swap: a .cmd script or llama-swap.exe (see the module's text for the order)."""
    if os.environ.get(LLAMA_SWAP_START_ENV):
        return Path(os.environ[LLAMA_SWAP_START_ENV])
    if configured_start is not None:
        return configured_start
    if DEFAULT_LLAMA_SWAP_START.is_file():
        return DEFAULT_LLAMA_SWAP_START
    return found_start if found_start is not None else engines_home() / "llama-swap" / SWAP_PROGRAM


def start_source() -> str:
    """Where llama_swap_script() comes from: env | chosen | found | default."""
    if os.environ.get(LLAMA_SWAP_START_ENV):
        return "env"
    if configured_start is not None:
        return "chosen"
    return "found" if found_start is not None and not DEFAULT_LLAMA_SWAP_START.is_file() else "default"


def _flag(args: list[str], name: str) -> str | None:
    """A Go program's flag: -name value, --name value, -name=value, --name=value."""
    for i, arg in enumerate(args):
        for prefix in (f"-{name}", f"--{name}"):
            if arg == prefix and i + 1 < len(args):
                return args[i + 1]
            if arg.startswith(prefix + "="):
                return arg.split("=", 1)[1]
    return None


def llama_swap_process(url: str) -> psutil.Process | None:
    """The llama-swap process listening at `url`'s port: by its name and its `-listen` (:8080 when not given)."""
    port = str(urlsplit(url).port or 8080)
    for process in psutil.process_iter(["name", "exe", "cmdline", "cwd"]):
        info = process.info
        args = info.get("cmdline") or []
        if not (info.get("name") or "").lower().startswith("llama-swap") or not args:
            continue
        if (_flag(args, "listen") or ":8080").rsplit(":", 1)[-1] == port:
            return process
    return None


def running_llama_swap(url: str) -> tuple[Path, Path] | None:
    """The llama-swap running at `url`'s port - one the person ran before AFO came, say: its program and its config,
    from its command line (`-config` relative to its folder)."""
    process = llama_swap_process(url)
    if process is None:
        return None
    info = process.info
    args = info["cmdline"]
    config = Path(_flag(args, "config") or "config.yaml")
    if not config.is_absolute():
        config = Path(info.get("cwd") or ".") / config
    return Path(info.get("exe") or args[0]), config


def local_port(url: str) -> int | None:
    """The port of a llama-swap on this computer (8080 when the address names none); None for one elsewhere."""
    parts = urlsplit(url)
    return (parts.port or 8080) if (parts.hostname or "") in LOCAL_HOSTS else None


def _listening_pythons() -> list[int]:
    """The ports Python programs other than this hub listen on here, loopback or every address: where another AFO
    hub may be (the installed copy and the development folder each run one - the audit of complaint 16, point 3)."""
    me, ports = os.getpid(), set()
    for pid, address, port in processes.listening_sockets():
        if pid == me or address not in ("127.0.0.1", "0.0.0.0", "::1", "::"):
            continue
        with contextlib.suppress(psutil.Error, OSError):
            if psutil.Process(pid).name().lower().startswith("python"):
                ports.add(port)
    return sorted(ports)


async def hubs_sharing(url: str, transport: httpx.AsyncBaseTransport | None = None) -> list[dict[str, Any]]:
    """The other AFO hubs running on this computer that go through the llama-swap at `url` (a local one), as their
    open /v1/health says them: {port, version}. One too old to say its llama-swap's port (0.1.18.x) is taken to be on
    the default one, 8080 - as the user's two copies were."""
    mine = local_port(url)
    if mine is None:
        return []

    async def ask(http: httpx.AsyncClient, port: int) -> dict[str, Any] | None:
        with contextlib.suppress(httpx.HTTPError, ValueError):
            health = (await http.get(f"http://127.0.0.1:{port}/v1/health")).json()
            if health.get("service") == "localchat-hub" and health.get("llama_swap_port", 8080) == mine:
                return {"port": port, "version": str(health.get("version") or "")}
        return None

    ports = await asyncio.to_thread(_listening_pythons)
    async with httpx.AsyncClient(timeout=HEALTH_WAIT_S, transport=transport) as http:
        found = await asyncio.gather(*(ask(http, port) for port in ports))
    return [hub for hub in found if hub is not None]


async def stop_llama_swap(url: str, wanted: bool, transport: httpx.AsyncBaseTransport | None = None) -> str:
    """«Выход» in the tray (43.2, the user's word: everything stops): llama-swap's models unloaded; llama-swap itself
    stopped when AFO starts it (`wanted`) - with what it runs (llama-server, Strata), or they would hold the card.
    One the person runs and AFO does not start - only unloaded. Another AFO hub going through it (the other copy, the
    audit of complaint 16, point 3) - left as it is: neither unloaded nor stopped, or that copy's models and answers
    would go. "stopped", "unloaded", "shared" or "none" (nothing answered)."""
    if sharing := await hubs_sharing(url):
        log.info("llama-swap left running with its models: another AFO hub goes through it (%s)",
                 ", ".join(f"port {hub['port']}, AFO {hub['version']}" for hub in sharing))  # fmt: skip
        return "shared"
    unloaded = False
    with contextlib.suppress(httpx.HTTPError):
        async with httpx.AsyncClient(timeout=30.0, transport=transport) as http:
            unloaded = (await http.post(f"{url.rstrip('/')}/api/models/unload")).status_code < 400
    said = "unloaded" if unloaded else "none"
    if not wanted or (urlsplit(url).hostname or "") not in LOCAL_HOSTS:
        return said
    process = await asyncio.to_thread(llama_swap_process, url)
    if process is None:
        return said
    await asyncio.to_thread(_end_tree, process)
    log.info("llama-swap stopped (pid %s) with what it ran: everything stops", process.pid)
    return "stopped"


def _end_tree(process: psutil.Process) -> None:
    """A program and what it started, stopped (Windows: at once - there is no gentler signal for a console-less one)."""
    with contextlib.suppress(psutil.Error):
        family = [*process.children(recursive=True), process]
        for member in family:
            with contextlib.suppress(psutil.Error):
                member.terminate()
        _, alive = psutil.wait_procs(family, timeout=STOP_WAIT_S)
        for member in alive:
            with contextlib.suppress(psutil.Error):
                member.kill()


class ChoiceError(ValueError):
    """The message is fit to show."""


def network_path(path: str) -> bool:
    """A path on another computer - \\\\host\\share, //host/share, \\\\?\\UNC\\…: to ask whether the file is there is to
    go to that host (a local disk's long form, \\\\?\\C:\\…, is not one)."""
    p = path.replace("/", "\\")
    if p.lower().startswith("\\\\?\\") and p[5:6] == ":":
        return False
    return p.startswith("\\\\")


def checked_choice(path: str, kinds: tuple[str, ...], what: str, *, here_only: bool = False) -> str:
    """A file chosen to start llama-swap or as its config - in the window, or in a file of settings (the settings'
    audit, Н1: the file's was taken by its existence alone, a .vbs or a note too): a whole path to a file of its kind
    that is here, a config that parses. '' passes: the default comes back. `here_only` (a file from someone else,
    Н63): a network path is refused before any disk is asked - Windows would go to the host it names, with the
    person's login. Blocking: call it in a thread."""
    from . import llama_config

    if not path:
        return ""
    if here_only and network_path(path):
        raise ChoiceError(tr("{what}: сетевой путь {path} — выберите файл на этом компьютере", what=what, path=path))
    found = Path(path).expanduser()
    if not found.is_absolute() or not found.is_file():
        raise ChoiceError(tr("{what}: нет такого файла — {path}", what=what, path=path))
    if found.suffix.lower() not in kinds:
        shown = [kind or SWAP_PROGRAM for kind in kinds]  # "" - a Mac's program, without an extension
        raise ChoiceError(tr("{what}: нужен файл {kinds}", what=what, kinds=tr(" или ").join(shown)))
    if kinds == CONFIG_KINDS:
        try:
            llama_config.model_blocks(llama_config.read(found))
        except (OSError, UnicodeDecodeError, llama_config.ConfigError) as exc:
            raise ChoiceError(tr("Это не файл настроек движка: {error}", error=exc)) from exc  # (193) the window's
    return str(found)


def needs_finding() -> bool:
    """Neither the environment nor the window chose llama-swap's config or start, and the files the hub would use
    are not there: AFO's own engine is not installed (and none was found before)."""
    from .llama_config import config_path, config_source

    return (config_source() == "default" and not config_path().is_file()) or (
        start_source() == "default" and not llama_swap_script().is_file())  # fmt: skip


def keep_found(conn: sqlite3.Connection, found: tuple[Path, Path]) -> None:
    """The running llama-swap's program and config, kept: a hub started later uses them, and can start it itself."""
    from . import llama_config

    for key, path in ((FOUND_START_SETTING, found[0]), (llama_config.FOUND_SETTING, found[1])):
        conn.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
            " value = excluded.value, updated_at = excluded.updated_at",
            (key, json.dumps(str(path)), utc_now()),
        )
    load_choices(conn)


async def find_running(db, url: str) -> bool:
    """When the hub needs it (needs_finding), the running llama-swap's program and config are found and kept."""
    if not needs_finding():
        return False
    found = await asyncio.to_thread(running_llama_swap, url)
    if found is None:
        return False
    await db.acall(lambda conn: keep_found(conn, found))
    log.info("llama-swap found running: %s with %s", found[0], found[1])
    return True


def is_program(path: Path) -> bool:
    """llama-swap itself - told its config and where to listen - not a script that says them: an .exe on Windows, a
    file without an extension on a Mac (llama-swap's builds for it)."""
    return path.suffix.lower() == ".exe" if os.name == "nt" else not path.suffix


START_VARIABLE = "AFO_START"  # a start script's path, given to Windows' cmd in its environment (start_env)


def start_command(script: Path, url: str) -> list[str] | str:
    """The command for a script - Windows' cmd, a Mac's `/bin/sh` (it needs no x bit and no #! line) - or for
    llama-swap itself with the config and the address it should listen on.

    On Windows a script is run inside quotes that cmd keeps (the settings' audit, Н55): `cmd /c <path>` read `&`,
    `(`, `)` of a folder's name as cmd's own signs and split the path - `/s` takes off only the outer pair, and inside
    the inner one they are letters. The path itself comes in the environment (start_env, N1 б): cmd expands the
    variable once and does not read its value again, so a `%` in a folder's name (`a%PATH%b`) is a letter too - in
    the command, or after `call`, cmd took it for a variable of its own."""
    if not is_program(script):
        return f'cmd.exe /d /s /c ""%{START_VARIABLE}%""' if os.name == "nt" else ["/bin/sh", str(script)]
    from .llama_config import config_path

    parts = urlsplit(url)
    listen = f"{parts.hostname or '127.0.0.1'}:{parts.port or 8080}"
    return [str(script), "--config", str(config_path()), "--listen", listen, "--watch-config"]


def start_env(script: Path) -> dict[str, str] | None:
    """What start_command's command needs in its environment besides the hub's own: a script's path on Windows;
    (stage 67.6) with two NVIDIA cards of different generations, the cards its llama.cpp has code for."""
    env = {START_VARIABLE: str(script)} if os.name == "nt" and not is_program(script) else {}
    try:
        from common import hardware

        from .setup import running_build_now

        env |= hardware.cuda_devices_env("llama.cpp", running_build_now(), hardware.nvidia_driver())
    except Exception:  # a config not read, NVML silent: llama-swap starts as it always did
        log.debug("the cards llama.cpp may see were not worked out", exc_info=True)
    return env or None


def load_choices(conn: sqlite3.Connection) -> None:
    """The paths chosen in the window (10.3) into this module and llama_config (at the hub's start and on a change)."""
    from . import llama_config

    def chosen(key: str) -> Path | None:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        value = json.loads(row["value"]) if row else ""
        return Path(value) if value else None

    global configured_start, found_start
    configured_start = chosen(START_SETTING)
    found_start = chosen(FOUND_START_SETTING)
    llama_config.configured = chosen(llama_config.CONFIG_SETTING)
    llama_config.found = chosen(llama_config.FOUND_SETTING)


def set_choice(conn: sqlite3.Connection, key: str, path: str) -> None:
    """A path chosen in the window ('' - back to the default)."""
    if path:
        conn.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
            " value = excluded.value, updated_at = excluded.updated_at",
            (key, json.dumps(path), utc_now()),
        )
    else:
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))
    load_choices(conn)


def llama_swap_wanted(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (LLAMA_SWAP_SETTING,)).fetchone()
    return json.loads(row["value"]) if row else True


def set_llama_swap_wanted(conn: sqlite3.Connection, on: bool) -> None:
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
        " value = excluded.value, updated_at = excluded.updated_at",
        (LLAMA_SWAP_SETTING, json.dumps(bool(on)), utc_now()),
    )


def port_taken(url: str) -> dict[str, Any] | None:
    """Another program than llama-swap listens on llama-swap's port here: {port, pid, name, exe} - llama-swap cannot
    start, and what answers there is not it (23.4). None: nobody, llama-swap, another computer's port, or a program
    whose name cannot be read (llama-swap run as an administrator, maybe)."""
    parts = urlsplit(url)
    if (parts.hostname or "") not in LOCAL_HOSTS:
        return None
    port = parts.port or 8080
    holder = processes.listener(port)
    if holder is None or not holder["name"] or holder["name"].lower().startswith("llama-swap"):
        return None
    return {"port": port, **holder}


def _with_port(url: str, port: int) -> str:
    parts = urlsplit(url)
    return parts._replace(netloc=f"{parts.hostname}:{port}").geturl()


def _kept_port(conn: sqlite3.Connection) -> int | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (PORT_SETTING,)).fetchone()
    return json.loads(row["value"]) if row else None


def _keep_port(conn: sqlite3.Connection, port: Any, key: str = PORT_SETTING) -> None:
    if port is None:
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        return
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
        " value = excluded.value, updated_at = excluded.updated_at",
        (key, json.dumps(port), utc_now()),
    )


def free_port(host: str, ports: list[int]) -> int | None:
    """The first of the ports nobody listens on and this process can bind (blocking: psutil and a socket)."""
    for port in ports:
        if processes.listener(port) is not None:
            continue
        with socket.socket() as probe:
            if os.name != "nt":  # bound as the server binds there (asyncio, uvicorn): the closed connections a stopped
                # hub left on its port (TIME_WAIT) do not hold it - a Mac took its own port, freed a moment ago, for
                # taken, and the hub moved its address at a restart (M1.7); on Windows the flag would take a held port
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((host, port))
            except OSError:
                continue
        return port
    return None


def hub_port(host: str, wanted: int, kept: int | None) -> int | None:
    """Where the hub listens (43.9, the user's word 2026-11-13): the port it moved to before comes first, though its
    own is free again - the address the person gave other programs holds, and a program that starts after AFO at
    login (a Docker container on 8765 at the author's) finds its port free; then its own; then the next free one."""
    ports = [kept] if kept and kept != wanted else []
    return free_port(host, [*ports, wanted, *(p for p in range(wanted + 1, wanted + 1 + PORTS_TRIED) if p != kept)])


def kept_hub_port(db_file: Path, wanted: int) -> int | None:
    """The port the hub moved to before, when it wanted this one: read before the hub opens its database, without
    changing it (none yet, an older one: nothing kept)."""
    try:
        conn = read_only(db_file)
    except sqlite3.Error:
        return None
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (HUB_PORT_SETTING,)).fetchone()
        kept = json.loads(row[0]) if row else None
    except sqlite3.Error, ValueError, TypeError:
        return None
    finally:
        conn.close()
    if isinstance(kept, dict) and kept.get("wanted") == wanted and isinstance(kept.get("port"), int):
        return kept["port"]
    return None


def keep_hub_port(conn: sqlite3.Connection, wanted: int | None, port: int) -> None:
    """Where the hub moved, for the port it wanted; on its own port again (`wanted` None), nothing is kept."""
    _keep_port(conn, None if wanted is None else {"wanted": wanted, "port": port}, HUB_PORT_SETTING)


async def llama_swap_url(db, url: str) -> str:
    """Where llama-swap listens (39.2): its default port - or, when another program holds it (Tomcat on 8080) and the
    llama-swap AFO starts is a program it tells where to listen (is_program, not a script), a free port after it, kept
    in the database. AFO's llama-swap still running on the kept port (it outlives the hub, D2) is found there; with
    nothing there and the default free, back on the default."""
    from .resources import llama_swap_answers

    parts = urlsplit(url)
    if (parts.hostname or "") not in LOCAL_HOSTS:
        return url
    kept = await db.acall(_kept_port)
    if kept and await llama_swap_answers(_with_port(url, kept)):
        return _with_port(url, kept)
    if await asyncio.to_thread(port_taken, url) is None or not is_program(llama_swap_script()):
        await db.acall(lambda conn: _keep_port(conn, None))
        return url
    default = parts.port or 8080
    ports = [p for p in [kept, *range(default + 1, default + 1 + PORTS_TRIED)] if p]
    port = await asyncio.to_thread(free_port, parts.hostname or "127.0.0.1", ports)
    if port is None:
        log.warning("port %s is taken and none of the next %s is free: llama-swap stays", default, PORTS_TRIED)
        return url
    await db.acall(lambda conn: _keep_port(conn, port))
    log.info("port %s is taken by another program: llama-swap listens on %s", default, port)
    return _with_port(url, port)


ANSWER_S = 2.0  # how long llama-swap may take to answer whether it is there
# («доделки» П3) the connection to this computer itself: Windows refuses a closed port only after ≈2 s (it sends its
# first packet again), so each look at a llama-swap that is down cost the whole ANSWER_S, and a step of the wait for
# its start 2.6 s instead of 0.5; a port that listens accepts in milliseconds - «localhost» after its try of ::1
# (0.25 s). One slow to answer is still given ANSWER_S
CONNECT_S = {"127.0.0.1": 0.5, "::1": 0.5, "localhost": 1.0}


async def answers(url: str, transport: httpx.AsyncBaseTransport | None = None) -> bool:
    connect = CONNECT_S.get(urlsplit(url).hostname or "", ANSWER_S)
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(ANSWER_S, connect=connect), transport=transport) as http:
            response = await http.get(f"{url.rstrip('/')}/v1/models")
    except httpx.HTTPError:
        return False
    return response.status_code < 500


def spawn(command: list[str] | str, cwd: Path, log_file: Path,
          env: dict[str, str] | None = None) -> subprocess.Popen | None:  # fmt: skip
    """The command on its own, hidden: it outlives the hub (D2). Inside a job that forbids leaving, it ends with it. A
    process group of its own on Windows, a session of its own on a Mac (M1.3а): Ctrl+C to the hub is not its end.
    `env`: variables it gets besides the hub's own (start_env). The process started - its end is looked at while
    the hub waits for llama-swap to answer (ensure_llama_swap)."""
    log_file.parent.mkdir(parents=True, exist_ok=True)
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    with open(log_file, "ab") as out:
        for extra in (BREAKAWAY, 0) if os.name == "nt" else (0,):
            try:
                return subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out,
                                        stderr=subprocess.STDOUT, creationflags=flags | extra, close_fds=True,
                                        start_new_session=os.name != "nt",
                                        env={**os.environ, **env} if env else None)  # fmt: skip
            except PermissionError:
                continue
    return None


async def ensure_llama_swap(url: str, script: Path, wanted: bool, log_file: Path, *, starter=spawn,
                            transport: httpx.AsyncBaseTransport | None = None,
                            ready_timeout: float = READY_TIMEOUT_S) -> str:  # fmt: skip
    """running (it answered), started (and now answers), slow (started, not answering yet), off, missing, remote,
    taken (another program holds its port: it answers there, if it does, and llama-swap could not listen), exited
    (what was started ended with a code other than 0 before it answered: the wait - and the start's lock - is not
    held for nothing, N1 в; a script ending with 0 may have left llama-swap started on its own: waited for)."""
    if (urlsplit(url).hostname or "") not in LOCAL_HOSTS:
        return "remote"
    taken = await asyncio.to_thread(port_taken, url)
    if taken is not None:
        log.warning("port %s is taken by %s (pid %s): llama-swap cannot listen there", taken["port"], taken["name"],
                    taken["pid"])  # fmt: skip
        return "taken"
    if await answers(url, transport):
        return "running"
    if not wanted:
        return "off"
    if not script.is_file():
        return "missing"
    log.info("llama-swap does not answer on %s: starting %s", url, script)
    process = await asyncio.to_thread(starter, start_command(script, url), script.parent, log_file,
                                      env=start_env(script))  # fmt: skip
    deadline = asyncio.get_running_loop().time() + ready_timeout
    while asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.5)
        if await answers(url, transport):
            return "started"
        if isinstance(process, subprocess.Popen) and (code := process.poll()) not in (None, 0):
            log.warning("llama-swap's start ended with code %s before it answered: see %s", code, log_file)
            return "exited"
    return "slow"


def exited_words(log_file: Path) -> str:
    """What the person is told of a llama-swap that ended at once after its start ("exited")."""
    return tr("llama-swap закрылся сразу после запуска — подробности в журнале {log}", log=log_file)


# («доделки» П14) ensure_llama_swap's states that are no start, in the person's words: the wizard said «llama-swap не
# запустился (remote)»
STATE_WORDS = {
    "slow": N_("он запущен, но ещё не отвечает"),
    "off": N_("его запуск выключен в настройках"),
    "missing": N_("нет файла, которым он запускается"),
    "remote": N_("его адрес — не этого компьютера"),
    "taken": N_("его порт занят другой программой"),
    "exited": N_("он закрылся сразу после запуска"),
}


def state_words(state: str) -> str:
    """What a state of ensure_llama_swap means, in words; one not known - as it is."""
    return tr(STATE_WORDS[state]) if state in STATE_WORDS else state


KEEP_AGAIN_S = 60.0  # llama-swap brought up again at most once in this time (the settings' audit, Н46)


class SwapKeeper:
    """llama-swap while the hub runs (the settings' audit, Н46, Н10): brought up when it is gone - the switch turned
    on, a local request that did not reach it - not only at the hub's start; and started again with the config
    chosen since. One start at a time (the hub's start and the wizard's take the same lock); a llama-swap another
    AFO hub goes through is never stopped."""

    def __init__(self, url: str, db, bus, log_file: Path, *, manage: bool, catalog=None) -> None:
        self.url = url
        self.lock = asyncio.Lock()
        self.again_s = KEEP_AGAIN_S
        self._db, self._bus, self._log_file, self._manage, self._catalog = db, bus, log_file, manage, catalog
        self._tried = -1e18
        self._tasks: set[asyncio.Task] = set()

    def soon(self, why: str) -> None:
        """`bring_up` in the background: a request that failed is not kept waiting for it."""
        task = asyncio.get_running_loop().create_task(self.bring_up(why))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def bring_up(self, why: str) -> str:
        """llama-swap started when it does not answer and AFO starts it (the switch) - not more than once in
        `again_s`: one that falls at once is not started over and over."""
        if not self._manage:
            return "off"
        async with self.lock:  # a start going on is waited for: then it answers, or it is started here
            if time.monotonic() - self._tried < self.again_s:
                return "soon"
            self._tried = time.monotonic()
            wanted = await self._db.acall(llama_swap_wanted)
            started = await ensure_llama_swap(self.url, llama_swap_script(), wanted, self._log_file)
        log.info("llama-swap (%s): %s", why, started)
        await self._started(started)
        return started

    async def _started(self, started: str) -> None:
        if started in ("started", "slow"):
            await self._bus.publish("llama_swap.started", {"ready": started == "started"})
            if self._catalog is not None:
                with contextlib.suppress(Exception):
                    await self._catalog()

    async def not_restartable(self) -> str:
        """'' when AFO may start llama-swap again with the config chosen (Н10); else why not, in words - the window's,
        «движок» (DirectorIssues 193): the line in «Запуск» shows it."""
        if not self._manage:
            return tr("этот хаб не запускает движок сам")
        if local_port(self.url) is None:
            return tr("движок работает на другом компьютере")
        if not await self._db.acall(llama_swap_wanted):
            return tr("выключено «Хаб сам запускает движок»")
        if not is_program(llama_swap_script()):
            return tr("движок запускается вашим скриптом — перезапустите его сами")
        if await hubs_sharing(self.url):  # its port: the hub's log's
            return tr("через этот движок работает другой хаб AFO — его не трогаю")
        return ""

    async def restart(self) -> str:
        """llama-swap stopped with what it runs and started again - with the config chosen now (Н10). ChoiceError
        when it may not, or did not start."""
        async with self.lock:
            if why := await self.not_restartable():
                raise ChoiceError(why)
            process = await asyncio.to_thread(llama_swap_process, self.url)
            if process is not None:
                await asyncio.to_thread(_end_tree, process)
                log.info("llama-swap (pid %s) stopped, to start again with the config chosen", process.pid)
            started = await ensure_llama_swap(self.url, llama_swap_script(), True, self._log_file)
            self._tried = time.monotonic()
        if started == "missing":
            raise ChoiceError(tr("нет программы движка: {path}", path=llama_swap_script()))
        if started == "taken":
            raise ChoiceError(tr("место движка занято другой программой"))
        if started == "exited":
            raise ChoiceError(exited_words(self._log_file))
        await self._started("started" if started == "running" else started)
        return started

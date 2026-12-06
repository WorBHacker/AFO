"""The console of a terminal on Windows (stage 2, D4; the macOS plan, M1.1): a Windows pseudo-console (ConPTY, through
pywinpty), the shells Windows has and how each reads its command line.

hub/terminals.py runs every terminal through this layer and knows nothing of the console under it: `shell_launch` or
`program_launch` says what to run, `spawn` starts it in a new console, and the `Console` it gives back is read, written,
resized and closed; a failure of the console is a `ConsoleError`. The layer is taken on Windows alone - pywinpty has no
build for another system; a Mac's own console is hub/pty_mac.py.

What a terminal started is held (`hold`, ВО39): a Windows job with its program in it - a program a command started
apart from itself (`Start-Process`) too, which is nobody's child and which a walk down the children does not find.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import psutil
import winpty

from . import winjob
from .processes import stop_tree

log = logging.getLogger("hub.terminals")

SHELLS = ("pwsh", "powershell", "cmd")


class ConsoleError(Exception):
    """The message is fit to show."""


@dataclass(frozen=True)
class Launch:
    """What a terminal runs: `kind` - the shell's ("pwsh", "powershell", "cmd") or "program"; the program, and its
    command line after its own name as Windows hands it over."""

    kind: str
    program: str
    line: str

    @property
    def shown(self) -> str:
        """The command as the terminal's row says it."""
        return f"{subprocess.list2cmdline([self.program])} {self.line}".rstrip()


def find_shell(name: str = "") -> tuple[str, str]:
    """(kind, full path) of the shell: the one asked for, else PowerShell 7, Windows PowerShell, cmd."""
    for kind in (name,) if name else SHELLS:
        path = shutil.which(kind)
        if path:
            return kind, path
    raise ConsoleError(f"no shell found: {name or ', '.join(SHELLS)}")


def shell_args(kind: str, command: str | None) -> list[str]:
    """PowerShell's arguments for an interactive shell, or for running one command and ending with its exit code."""
    return ["-NoLogo", "-Command", command] if command else ["-NoLogo"]


def shell_line(kind: str, command: str | None) -> str:
    """The shell's command line after its own name. PowerShell reads it as any program does (`\\"` is a quote). cmd
    does not (ВО42: `echo "a b"` printed `\\"a b\\"`, a program by a quoted path with a space did not start): it
    gets `/s /c "…"` - with /s cmd takes off that first quote and the last one, and what is between is the command as
    it was written."""
    if kind == "cmd":
        return f'/d /s /c "{command}"' if command else "/d"
    return subprocess.list2cmdline(shell_args(kind, command))


def shell_launch(shell: str, command: str | None) -> Launch:
    """A shell - the one asked for, else the first of SHELLS there is - running `command`, or interactive."""
    kind, program = find_shell(shell)
    return Launch(kind, program, shell_line(kind, command))


def program_launch(argv: list[str]) -> Launch:
    """A program of the hub's choice, run directly."""
    return Launch("program", argv[0], subprocess.list2cmdline(argv[1:]))


class Console:
    """A running console and the program in it."""

    def __init__(self, pty: winpty.PTY):
        self._pty = pty
        self.pid: int = pty.pid

    def read(self) -> str:
        """What the program printed since the last read, "" for nothing yet: it does not wait (ConPTY hands output
        over a line or two at a time)."""
        try:
            return self._pty.read(blocking=False)
        except winpty.WinptyError as exc:
            raise ConsoleError(str(exc)) from exc

    def write(self, data: str) -> None:
        try:
            self._pty.write(data)
        except winpty.WinptyError as exc:
            raise ConsoleError(str(exc)) from exc

    def resize(self, cols: int, rows: int) -> None:
        self._pty.set_size(cols, rows)

    def alive(self) -> bool:
        return self._pty.isalive()

    def exit_code(self) -> int | None:
        """The program's exit code; None while it runs, and for a moment after it ends."""
        try:
            return self._pty.get_exitstatus()
        except winpty.WinptyError as exc:
            raise ConsoleError(str(exc)) from exc

    def close(self) -> None:
        """Nothing to let go of here: pywinpty closes the console with the object."""


class Held:
    """A terminal's job and its program: `end` stops the program and its children, then all else in the job; `active`
    - how many processes are in it; `close` lets go of it, and Windows ends what is still in it. Asked from several
    threads: a closed job's kill does nothing."""

    def __init__(self, pid: int, job: winjob.Job):
        self._pid = pid
        self._job = job

    def end(self, wait_s: float) -> None:
        stop_tree(self._pid, wait_s)
        self._job.kill()

    def active(self) -> int:
        return self._job.active()

    def close(self) -> None:
        self._job.close()


def hold(pid: int) -> Held | None:
    """A job with the terminal's program in it, and what the program has started in the instant before - the console
    starts it running, not held. None, with a line in the log: the terminal runs without one, as before (blocking)."""
    try:
        job = winjob.Job(None)
    except OSError as exc:
        log.warning("no job for the terminal's program %s: %s", pid, exc)
        return None
    try:
        job.add_pid(pid)
    except OSError as exc:  # a command that has ended already: nothing of it is left to hold
        log.info("the terminal's program %s is in no job: %s", pid, exc)
        job.close()
        return None
    with contextlib.suppress(psutil.Error):
        for child in psutil.Process(pid).children(recursive=True):
            with contextlib.suppress(OSError):
                job.add_pid(child.pid)
    return Held(pid, job)


def spawn(launch: Launch, cwd: Path, env: dict[str, str] | None, cols: int, rows: int) -> Console:
    """`launch` started in a new console of cols x rows in `cwd`, with `env` set on top of the hub's own variables
    (blocking: off the event loop)."""
    pty = winpty.PTY(cols, rows)
    block = "".join(f"{k}={v}\0" for k, v in {**os.environ, **env}.items()) if env else None
    try:
        spawned = pty.spawn(launch.program, cmdline=" " + launch.line, cwd=str(cwd), env=block)
    except winpty.WinptyError as exc:
        raise ConsoleError(f"the terminal did not start: {exc}") from exc
    if not spawned:
        raise ConsoleError("the terminal did not start")
    return Console(pty)

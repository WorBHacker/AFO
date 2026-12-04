"""The console of a terminal on a Mac (the macOS plan, M1.2): a pseudo-terminal of the system (`os.openpty`), the
person's login shell and how it is given a command.

The same for hub/terminals.py as hub/pty_win.py: `shell_launch` or `program_launch` says what to run, `spawn` starts
it, and the `Console` it gives back is read, written, resized and closed; a failure is a `ConsoleError`.

- The program gets the terminal as its controlling one - else Ctrl+C reaches nothing and a shell has no job control. A
  new session takes it only by asking (TIOCSCTTY), and a hub with threads may not run Python between fork and exec to
  ask: a small helper of the hub's own Python asks and then becomes the interactive shell (`TAKE`, ~20 ms). For a
  command or a program it stays the session's leader and waits for it (`STAY`, M1.3в): a leader holding the terminal
  that ends takes with it what is just starting - a server started `… &` or `nohup … &` by a command that then ends
  died 20 times of 20 before its first line; the helper takes the terminal back first, and its end touches nobody.
- The terminal's session is what it started (`Session`, ВО39 on a Mac, M1.3в): a program started apart from the shell
  is in it too, nobody's child then. Stopping the terminal tells the whole session to end (HUP, TERM, CONT - as a
  closed window of Terminal.app; an interactive shell does not hear TERM alone), KILL after the time given; no wait of
  psutil's on the program - it takes kqueue's «no such process» for an end and collects the end itself.
- The shell is a login shell (`-l`): it reads the person's profile, so a terminal has their PATH (Homebrew's) even
  when AFO was started from the Finder. A command goes to it as one argument (`-c`): nothing of AFO's quoting.
- Output comes as bytes: a letter split between two reads is joined (an incremental UTF-8 decoder). A pty hands it
  over a little at a time, and the next read comes before the program has written more: a read waits GATHER_WAIT_S for
  what follows, so a flood of output wakes the hub rarely (D46, step 13.7: 487 wakes for 20 000 lines on GitHub's Mac
  without it).
- The pty's descriptor is the console's: a write or a resize in flight when the terminal ends holds off its closing, so
  a number closed and given to another file never gets this terminal's input.
- The program's end and its exit code are collected here alone (os.waitpid); an end by a signal is 128 + its number, as
  a shell says it (Ctrl+C - 130). One collected by another (psutil, stopping it) has no known code: None, not 0.
"""

from __future__ import annotations

import codecs
import contextlib
import errno
import fcntl
import logging
import os
import pwd
import select
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import termios
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import psutil

log = logging.getLogger("hub.terminals")

TAKE = "import fcntl, os, sys, termios; fcntl.ioctl(0, termios.TIOCSCTTY, 0); os.execv(sys.argv[1], sys.argv[1:])"
# a command's or a program's: the helper leads the session, the program is its child in front; at its end the helper
# takes the terminal back (its own group is in front then: its end signals nobody) and ends with the program's code.
# HUP and TERM it hears and waits on: stopping the terminal ends the program, and its code is the terminal's
STAY = """import fcntl, os, signal, sys, termios
fcntl.ioctl(0, termios.TIOCSCTTY, 0)
pid = os.fork()
if pid == 0:
    os.setpgid(0, 0)
    signal.signal(signal.SIGTTOU, signal.SIG_IGN)
    os.tcsetpgrp(0, os.getpgrp())
    signal.signal(signal.SIGTTOU, signal.SIG_DFL)
    os.execv(sys.argv[1], sys.argv[1:])
signal.signal(signal.SIGTTOU, signal.SIG_IGN)
for each in (signal.SIGHUP, signal.SIGTERM):
    signal.signal(each, lambda *_: None)
try:
    os.setpgid(pid, pid)
except OSError:
    pass
status = os.waitpid(pid, 0)[1]
try:
    os.tcsetpgrp(0, os.getpgrp())
except OSError:
    pass
code = os.waitstatus_to_exitcode(status)
os._exit(128 - code if code < 0 else code)
"""
TERM = "xterm-256color"  # what the window's emulator answers to, as Terminal.app and VS Code say it
GATHER_WAIT_S = 0.005  # output read: what follows within this goes with it
READ_MAX = 64 * 1024
WRITE_WAIT_S = 5.0  # input the program takes none of for so long: refused, not waited for
CLOSE_WAIT_S = 10.0  # longer than a write may wait
LOOK_S = 0.02  # how often a stop looks whether the session has ended


class ConsoleError(Exception):
    """The message is fit to show."""


@dataclass(frozen=True)
class Launch:
    """What a terminal runs: `kind` - the shell's name ("zsh", "bash"...) or "program"; its whole command line, the
    program's full path first; `interactive` - a shell a person types into, which itself leads its session."""

    kind: str
    argv: tuple[str, ...]
    interactive: bool = False

    @property
    def shown(self) -> str:
        """The command as the terminal's row says it - as a shell would read it."""
        return shlex.join(self.argv)


def login_shell() -> str:
    """The person's login shell, as their account names it; zsh, a Mac's own, when that cannot be read."""
    with contextlib.suppress(KeyError):
        shell = pwd.getpwuid(os.getuid()).pw_shell
        if shell and os.access(shell, os.X_OK):
            return shell
    return "/bin/zsh"


def find_shell(name: str = "") -> tuple[str, str]:
    """(kind, full path) of the shell: the one asked for by name, else the person's login shell."""
    path = shutil.which(name) if name else login_shell()
    if not path:
        raise ConsoleError(f"no shell found: {name}")
    return Path(path).name, path


def shell_launch(shell: str, command: str | None) -> Launch:
    """A login shell running `command` - as one argument, the shell reads it - or interactive."""
    kind, path = find_shell(shell)
    return Launch(kind, (path, "-l", "-c", command)) if command else Launch(kind, (path, "-l", "-i"), interactive=True)


def program_launch(argv: list[str]) -> Launch:
    """A program of the hub's choice, run directly."""
    path = shutil.which(argv[0])
    if not path:
        raise ConsoleError(f"no such program: {argv[0]}")
    return Launch("program", (path, *argv[1:]))


def _size(cols: int, rows: int) -> bytes:
    return struct.pack("HHHH", rows, cols, 0, 0)


class Console:
    """A running pseudo-terminal and the program in it."""

    def __init__(self, process: subprocess.Popen, fd: int):
        self.pid: int = process.pid
        self._process = process  # held, so that subprocess does not collect the program's end unasked
        self._fd = fd
        self._lock = threading.Lock()
        self._idle = threading.Condition(self._lock)
        self._users = 0  # reads, writes and resizes in flight
        self._closing = False
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._eof = False
        self._ended = False
        self._code: int | None = None

    @contextlib.contextmanager
    def _using(self) -> Iterator[int]:
        with self._lock:
            if self._closing:
                raise ConsoleError("the terminal has ended")
            self._users += 1
        try:
            yield self._fd
        finally:
            with self._lock:
                self._users -= 1
                if not self._users:
                    self._idle.notify_all()

    def read(self) -> str:
        """What the program printed since the last read, "" for nothing yet: it does not wait for output to come, only
        GATHER_WAIT_S for more once some has."""
        with self._using() as fd:
            if self._eof:
                return ""
            chunks: list[bytes] = []
            size = 0
            while size < READ_MAX:
                try:
                    data = os.read(fd, READ_MAX - size)
                except BlockingIOError:
                    if chunks and select.select([fd], [], [], GATHER_WAIT_S)[0]:
                        continue
                    break
                except OSError as exc:
                    if exc.errno != errno.EIO:  # EIO: the other side is closed (Linux says so; a Mac gives b"")
                        raise ConsoleError(str(exc)) from exc
                    data = b""
                if not data:
                    self._eof = True
                    break
                chunks.append(data)
                size += len(data)
            return self._decoder.decode(b"".join(chunks), final=self._eof)

    def write(self, data: str) -> None:
        """All of `data`, as fast as the program takes it; refused after WRITE_WAIT_S with none of it taken."""
        rest = data.encode("utf-8")
        with self._using() as fd:
            deadline = time.monotonic() + WRITE_WAIT_S
            while rest:
                try:
                    rest = rest[os.write(fd, rest) :]
                    deadline = time.monotonic() + WRITE_WAIT_S
                except BlockingIOError:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise ConsoleError("the terminal takes no more input") from None
                    select.select([], [fd], [], min(left, 0.1))
                except OSError as exc:
                    raise ConsoleError(str(exc)) from exc

    def resize(self, cols: int, rows: int) -> None:
        """The program in front is told (SIGWINCH)."""
        with self._using() as fd:
            try:
                fcntl.ioctl(fd, termios.TIOCSWINSZ, _size(cols, rows))
            except OSError as exc:
                raise ConsoleError(str(exc)) from exc

    def _collect(self) -> None:
        with self._lock:
            if self._ended:
                return
            try:
                pid, status = os.waitpid(self.pid, os.WNOHANG)
            except ChildProcessError:  # collected by another - stopping it: its code is not known
                pid, status = self.pid, None
            if not pid:
                return
            self._ended = True
            if status is not None:
                code = os.waitstatus_to_exitcode(status)
                self._code = 128 - code if code < 0 else code
            self._process.returncode = self._code if self._code is not None else -1  # subprocess waits no more

    def alive(self) -> bool:
        self._collect()
        return not self._ended

    def exit_code(self) -> int | None:
        """The program's exit code; None while it runs, and when its end was collected by another."""
        self._collect()
        return self._code

    def close(self) -> None:
        """The pty let go of (blocking: off the event loop). A read, write or resize in flight is waited for; one
        after it is refused. Still in use after CLOSE_WAIT_S - the descriptor is left open rather than given away."""
        with self._lock:
            if self._closing:
                return
            self._closing = True
            if not self._idle.wait_for(lambda: not self._users, CLOSE_WAIT_S):
                return
        os.close(self._fd)


def _running(process: psutil.Process) -> bool:
    """Still going: an end not yet collected (a zombie) is an end."""
    try:
        return process.is_running() and process.status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


def _until_gone(processes: list[psutil.Process], wait_s: float) -> list[psutil.Process]:
    """Those still going after `wait_s` (blocking); none - all have ended."""
    deadline = time.monotonic() + wait_s
    while True:
        left = [p for p in processes if _running(p)]
        if not left or time.monotonic() >= deadline:
            return left
        time.sleep(LOOK_S)


class Session:
    """What a terminal started, held (ВО39 on a Mac): its session - the terminal's program leads it (`spawn`), and all
    it starts is in it, a program started apart from the shell too. The session's number is its leader's pid: once
    nobody is in it, the number may become another session's - from then on it holds nothing. Asked from several
    threads, as the job of Windows: each look reads the processes anew."""

    def __init__(self, sid: int, started: float):
        self.sid = sid
        self._started = started  # the leader's start: what is in the session began after it
        self._empty = False

    def _members(self) -> list[psutil.Process]:
        if self._empty:
            return []
        found: dict[int, psutil.Process] = {}
        try:
            leader = psutil.Process(self.sid)
            if abs(leader.create_time() - self._started) > 0.01:  # the number is another process's now
                self._empty = True
                return []
            if _running(leader):  # what left the session (setsid) still ends with it while it is the leader's
                found.update((child.pid, child) for child in leader.children(recursive=True))
        except psutil.Error:
            pass
        for pid in psutil.pids():
            try:
                if os.getsid(pid) != self.sid:
                    continue
                process = psutil.Process(pid)
                if process.create_time() + 0.01 >= self._started and _running(process):
                    found[pid] = process
            except OSError, psutil.Error:
                continue
        if not found:
            self._empty = True
        return list(found.values())

    def active(self) -> int:
        """How many of its processes are still going."""
        return len(self._members())

    def end(self, wait_s: float) -> None:
        """Every process of it ends: told to (HUP, TERM, and CONT for one stopped), killed after `wait_s` (blocking)."""
        members = self._members()
        for process in members:
            for each in (signal.SIGHUP, signal.SIGTERM, signal.SIGCONT):
                with contextlib.suppress(psutil.Error):
                    process.send_signal(each)
        left = _until_gone(members, wait_s)
        for process in left:
            with contextlib.suppress(psutil.Error):
                process.kill()
        _until_gone(left, wait_s)

    def close(self) -> None:
        """Let go of: what is still in it is killed at once, as a closed Windows job kills what is in it."""
        for process in self._members():
            with contextlib.suppress(psutil.Error):
                process.kill()
        self._empty = True


def hold(pid: int) -> Session | None:
    """The session the terminal's program leads (`spawn` made it: its number is the pid); None, with a line in the log,
    when the program cannot be read - the terminal runs without it, as before."""
    try:
        return Session(pid, psutil.Process(pid).create_time())
    except psutil.Error as exc:
        log.info("the terminal's program %s is not held: %s", pid, exc)
        return None


def _environment(extra: dict[str, str] | None) -> dict[str, str]:
    env = {**os.environ, **(extra or {}), "TERM": TERM}
    if not any(env.get(name) for name in ("LC_ALL", "LC_CTYPE", "LANG")):  # started from the Finder: no locale
        env["LC_CTYPE"] = "UTF-8"  # the shell and its programs print letters, not ? or \320\277
    return env


def spawn(launch: Launch, cwd: Path, env: dict[str, str] | None, cols: int, rows: int) -> Console:
    """`launch` started in a new pseudo-terminal of cols x rows in `cwd`, in a session of its own with the terminal as
    its controlling one, with `env` set on top of the hub's own variables (blocking: off the event loop)."""
    fd, other = os.openpty()
    helper = TAKE if launch.interactive else STAY
    try:
        fcntl.ioctl(other, termios.TIOCSWINSZ, _size(cols, rows))
        process = subprocess.Popen([sys.executable, "-I", "-S", "-c", helper, *launch.argv], cwd=cwd,
                                   env=_environment(env), stdin=other, stdout=other, stderr=other,
                                   start_new_session=True)  # fmt: skip
    except OSError as exc:
        os.close(fd)
        raise ConsoleError(f"the terminal did not start: {exc}") from exc
    finally:
        os.close(other)
    os.set_blocking(fd, False)
    return Console(process, fd)

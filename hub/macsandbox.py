"""The agent's scripts (run_python, D40) in a Mac's sandbox (the macOS plan, M1.4г) - what hub/appcontainer.py is on
Windows: the network closed by the system, not by a patched socket module, and nothing outside the script's own folder.

`sandbox-exec` (part of macOS) starts the script's Python under a profile: everything denied, then allowed - what any
program needs from the system (Apple's `system.sb`: its libraries, /System, /usr/lib, /usr/share), the Python the
hub runs on (its folder: read, and its interpreter: run - no other program), the script's own folder (read and
write), the names of the folders above it (a path is resolved through them; their content is not listed), and with
the task's network - the internet, never this computer's own addresses (`localhost`: the hub, llama-swap) - names
resolved and certificates read. The sandbox holds what the script starts too; ctypes or `_socket` change nothing.

The profile's paths are the ones the disk keeps (`fcntl F_GETPATH`): the sandbox compares the real path, and a folder
spelled in another case or NFD would match nothing. `sandbox-exec` is marked deprecated by Apple and still in every
macOS (26 included); its profiles are Apple's private interface - a macOS that refuses one says so, and the script
is not run outside it.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
F_GETPATH = 50  # <sys/fcntl.h>
PATH_MAX = 1024
BASE = """(version 1)
(deny default)
(import "system.sb")
(allow process-fork)
(allow process-exec (subpath (param "PYTHON")))
(allow file-read* (subpath (param "PYTHON")))
(allow file-read* file-write* (subpath (param "FOLDER")))
(allow signal (target self))
(allow sysctl-read)
"""
NETWORK = """(system-network)
(allow network-outbound (remote ip "*:*"))
(deny network-outbound (remote ip "localhost:*"))
(allow network-outbound (literal "/private/var/run/mDNSResponder"))
(allow file-read* (literal "/private/etc/hosts") (literal "/private/etc/services") (literal "/private/etc/protocols")
       (literal "/private/var/run/resolv.conf") (subpath "/private/etc/ssl"))
"""


class SandboxError(RuntimeError):
    """The sandbox could not be set up; the message is fit to show."""


def available() -> bool:
    return sys.platform == "darwin" and os.access(SANDBOX_EXEC, os.X_OK)


def on_disk(path: Path) -> str:
    """The path as the disk keeps it: every link followed, each name in the case and form it was made with."""
    import fcntl  # not Windows': hub/agent_tools.py imports this module there too

    fd = os.open(path, os.O_RDONLY)
    try:
        return fcntl.fcntl(fd, F_GETPATH, b"\0" * PATH_MAX).split(b"\0", 1)[0].decode()
    finally:
        os.close(fd)


def python() -> tuple[str, str]:
    """(the interpreter, its folder) the hub runs on - not a venv's link to it: the sandbox runs and reads the real
    ones."""
    home = on_disk(Path(sys.base_prefix))
    executable = on_disk(Path(os.path.realpath(getattr(sys, "_base_executable", sys.executable))))
    if not Path(executable).is_relative_to(home):
        raise SandboxError(f"the Python is not in its folder ({executable})")
    return executable, home


def _literal(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def profile(folder: str, home: str, *, network: bool) -> str:
    above = sorted({str(p) for p in (*Path(folder).parents, *Path(home).parents)})
    names = "".join(f"(allow file-read-metadata (literal {_literal(p)}))\n" for p in above)
    return BASE + names + (NETWORK if network else "")


def command(folder: Path, argv: list[str], *, network: bool) -> list[str]:
    """The command line that runs the hub's Python with `argv` in the sandbox of `folder`."""
    if not available() or shutil.which(SANDBOX_EXEC) is None:
        raise SandboxError("this Mac has no sandbox-exec")
    try:
        executable, home = python()
        own = on_disk(folder)
    except OSError as exc:
        raise SandboxError(f"the sandbox's folders could not be read: {exc}") from exc
    return [SANDBOX_EXEC, "-p", profile(own, home, network=network), "-D", f"PYTHON={home}", "-D", f"FOLDER={own}",
            executable, *argv]  # fmt: skip

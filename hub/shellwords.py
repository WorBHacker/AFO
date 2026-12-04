"""The shell a model's commands run in, as the hub words it (the macOS plan, M1.6): PowerShell on Windows; on a Mac the
person's login shell - zsh, as a Mac comes - the one a terminal of the hub runs (hub/pty_mac.py). A model told
«PowerShell» on a Mac wrote `Test-Path` and `& "…"`, which zsh does not know; a project's checks called a program the
PowerShell way too (hub/checks.py).
"""

from __future__ import annotations

import os
import shlex
from pathlib import Path

WINDOWS = os.name == "nt"
NO_QUESTIONS = "-y / --yes / -Confirm:$false" if WINDOWS else "-y / --yes"  # how a command is told not to ask
ENVIRONMENT = "Scripts" if WINDOWS else "bin"  # where a Python environment keeps its programs


def name() -> str:
    """The shell's name, as a model should hear it."""
    if WINDOWS:
        return "PowerShell"
    from .pty_mac import login_shell

    return Path(login_shell()).name


def quoted(path: str | os.PathLike[str]) -> str:
    """A path as one word of the shell's command line."""
    return f'"{os.fspath(path)}"' if WINDOWS else shlex.quote(os.fspath(path))


def call(program: str | os.PathLike[str]) -> str:
    """A program by its full path, as the shell's command line calls it: PowerShell's `&` before the quoted path, a
    Mac shell's quoted path alone."""
    return f"& {quoted(program)}" if WINDOWS else quoted(program)


def file_check(name: str) -> str:
    """A check a goal's criterion may be: the file `name` is in the folder - exit 0, else 1."""
    return f"if (Test-Path {name}) {{ exit 0 }} else {{ exit 1 }}" if WINDOWS else f"test -f {shlex.quote(name)}"


FILE_CHECK = file_check("done.txt")  # the goal draft's example


def program(folder: Path, stem: str) -> Path:
    """A program's file in `folder`: `<stem>.exe` on Windows, `<stem>` on a Mac."""
    return folder / (f"{stem}.exe" if WINDOWS else stem)

"""A stand-in program the hub starts as it starts a real one (the macOS plan, M1.7): a .cmd on Windows - Windows
starts it as a program -, a shell script without an extension on a Mac, as a Mac's llama-server is named."""

from __future__ import annotations

import os
import sys
from pathlib import Path

WINDOWS = os.name == "nt"
REMARK = "rem" if WINDOWS else "#"  # a line the stand-in's script does not run


def program_file(folder: Path, name: str) -> Path:
    """Where `runs_python` puts the stand-in `name`."""
    return folder / (f"{name}.cmd" if WINDOWS else name)


def runs_python(folder: Path, name: str, script: str) -> Path:
    """`name` (without `.exe`) in `folder`: it runs the Python script `script` beside it with the words it got."""
    program = program_file(folder, name)
    if WINDOWS:
        program.write_text(f'@"{sys.executable}" "%~dp0{script}" %*\n', encoding="utf-8")
        return program
    program.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/{script}" "$@"\n', encoding="utf-8")
    program.chmod(0o755)
    return program

"""Paths as the disk compares names (the macOS plan, M1.4б). Windows' disks take `DATA\\hub.db` for `data\\hub.db`,
and so does a Mac's (APFS as it comes) - which also takes a name written in NFC and in NFD for one; Python's
PosixPath compares paths as written, so on a Mac a check of «inside the hub's data» by `is_relative_to` let
`DATA/hub.db` through a project to the hub's database. Wherever the protection decides whether a path is a folder's or
the same file, it asks here.

- Windows: as before - `normcase`, and WindowsPath's own comparison (without case).
- A Mac: NFC, and in lower case (`casefold`) where the disk takes names without case - `pathconf` says it of the disk
  under the path (`_PC_CASE_SENSITIVE`, its number 11: Python's `pathconf_names` lacks it); a folder, and what is
  compared with it, are spelled by the folder's disk.
- Elsewhere: as written.
"""

from __future__ import annotations

import os
import sys
import unicodedata
from pathlib import Path, PurePosixPath

MAC = sys.platform == "darwin"
PC_CASE_SENSITIVE = 11  # <sys/unistd.h>: 1 - the volume tells a name's case apart, 0 - it does not


def folds(path: str | os.PathLike[str]) -> bool:
    """Whether the disk under `path` takes names without case: the nearest folder of it that exists is asked. A disk
    that will not say is taken as a Mac's comes - without case (the protection refuses more, never less, of the hub's
    data)."""
    if not MAC:
        return os.name == "nt"
    probe = os.fspath(path)
    while True:
        try:
            return os.pathconf(probe, PC_CASE_SENSITIVE) == 0
        except FileNotFoundError, NotADirectoryError:
            parent = os.path.dirname(probe)
            if not parent or parent == probe:
                return True
            probe = parent
        except OSError, ValueError:
            return True


def spelled(path: str | os.PathLike[str], fold: bool) -> str:
    """`path` in the one spelling its disk gives the names: NFC on a Mac, in lower case when `fold`."""
    text = os.fspath(path)
    if os.name == "nt":
        return os.path.normcase(text)
    if not MAC:
        return text
    text = unicodedata.normalize("NFC", text)
    return unicodedata.normalize("NFC", text.casefold()) if fold else text


def key(path: str | os.PathLike[str]) -> str:
    """One spelling for one place on the disk, for comparing two paths: give it resolved ones."""
    return spelled(path, folds(path))


def inside(path: str | os.PathLike[str], folder: str | os.PathLike[str]) -> bool:
    """`path` is `folder` or lies within it, as the folder's disk compares names; both resolved by the caller."""
    if os.name == "nt":
        return Path(path).is_relative_to(folder)
    fold = folds(folder)
    return PurePosixPath(spelled(path, fold)).is_relative_to(spelled(folder, fold))


def below(path: str | os.PathLike[str], folder: str | os.PathLike[str]) -> tuple[str, ...] | None:
    """The names of `path` below `folder` as `path` spells them (() - the folder itself); None - not inside it."""
    if not inside(path, folder):
        return None
    return Path(path).parts[len(Path(folder).parts) :]

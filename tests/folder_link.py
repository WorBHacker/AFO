"""A folder that leads to another, as the system makes one (the macOS plan, M1.7): a junction on Windows - what the
tests were written with -, a symbolic link on a Mac. The protection asks the disk where a path leads, either way."""

from __future__ import annotations

import os
from pathlib import Path


def folder_link(target: Path, link: Path) -> None:
    """`link`, a new folder's name, leads to the folder `target`."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def remove_folder_link(link: Path) -> None:
    """The link alone, not the folder it leads to: a junction goes as an empty folder, a symbolic link as a file."""
    if os.name == "nt":
        os.rmdir(link)
    else:
        os.unlink(link)


def is_folder_link(path: Path) -> bool:
    """`path` is a link the way `folder_link` makes one on this system."""
    return os.path.isjunction(path) if os.name == "nt" else os.path.islink(path)

"""Where AFO keeps its data (D29) and what it installs (stage 10.3, D37).

AFO's own folder is `%LOCALAPPDATA%/AFO` - on a Mac `~/Library/Application Support/AFO` (the macOS plan, M1.4) -,
LOCALCHAT_HOME overrides it: its data (database, logs, snapshots...), the engines the first-run wizard brings
(llama.cpp, llama-swap), tools (ripgrep), on a Mac the models too. A checkout that kept its data in `<project>/data`
before (the first computer it was built on) keeps it there; so does a folder under the old name, LocalChat, that
already holds data (10.4b).
"""

from __future__ import annotations

import functools
import hashlib
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR_ENV = "LOCALCHAT_DATA_DIR"
HOME_ENV = "LOCALCHAT_HOME"
MODELS_ENV = "LOCALCHAT_MODELS_DIR"
NAME = "AFO"  # the program's name in its folders (10.4b, Q18): the short name only, never spelled out
OLD_NAME = "LocalChat"  # its name before 10.4b


@dataclass(frozen=True)
class DataPaths:
    root: Path

    @property
    def mark(self) -> str:
        """Which data folder this is, for where its path may not be said: the hub's open /v1/health gives it, and a
        window or an adapter knows the hub of its own folder by it (ВО47) - another copy's hub is not theirs."""
        return hashlib.sha256(str(self.root.resolve()).lower().encode("utf-8")).hexdigest()[:16]

    @property
    def db(self) -> Path:
        return self.root / "hub.db"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def refused(self) -> Path:
        """Why the last hub would not start on this data (a database not the program's, ВО110): the window waiting
        for it reads it at once instead of waiting out its time; a hub that starts removes it."""
        return self.logs / "hub-refused.txt"

    @property
    def terminals(self) -> Path:
        return self.root / "terminals"

    @property
    def snapshots(self) -> Path:
        return self.root / "snapshots"

    @property
    def blobs(self) -> Path:
        return self.root / "blobs"

    @property
    def made_files(self) -> Path:
        """(73.3) The files a model made in a chat: data/files/<chat>/<name>."""
        return self.root / "files"

    @property
    def media(self) -> Path:
        """The pictures and videos the hub made (D55, 29.4)."""
        return self.root / "media"

    @property
    def backups(self) -> Path:
        return self.root / "backups"

    @property
    def computer(self) -> Path:
        """Which computer this is (D58, 35.2): the window reads it before the hub is up."""
        return self.root / "computer.json"

    @property
    def hf_answers(self) -> Path:
        """What Hugging Face said about the models offered (D58, 35.3)."""
        return self.root / "hf_answers.json"

    @property
    def tokens(self) -> Path:
        """Client token files the hub hands to local clients (the app reads tokens/app.token)."""
        return self.root / "tokens"

    @property
    def hub_info(self) -> Path:
        """Written by a running hub: pid, address, version. Clients read it to find the hub."""
        return self.root / "hub.json"

    @property
    def hub_lock(self) -> Path:
        """Held locked by the running hub, so a second copy refuses to start."""
        return self.root / "hub.lock"

    def ensure(self) -> DataPaths:
        """Creates the data folder and its subfolders if they are missing."""
        for folder in (self.root, self.logs, self.terminals, self.snapshots, self.blobs, self.backups, self.tokens):
            folder.mkdir(parents=True, exist_ok=True)
        return self


def app_home() -> Path:
    """AFO's own folder: $LOCALCHAT_HOME, else %LOCALAPPDATA%/AFO (a Mac's ~/Library/Application Support/AFO,
    ~/.local/share/AFO elsewhere). A folder under the old name that already holds data stays the one: llama-swap's
    config and the database point into it."""
    override = os.environ.get(HOME_ENV)
    if override:
        return Path(override)
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    old = base / OLD_NAME
    return old if (old / "data").is_dir() and not (base / NAME / "data").is_dir() else base / NAME


def engines_home() -> Path:
    """Where the first-run wizard puts llama.cpp and llama-swap (10.2)."""
    return app_home() / "engines"


def models_home() -> Path:
    """Where the installer puts models unless told otherwise (10.1; 2026-10-28, the user's word): the `model` folder
    in AFO's own folder - the program's root; $LOCALCHAT_MODELS_DIR overrides it (tests); a program folder one
    may not write to (an install under Program Files) gives AFO's app folder instead. A Mac's are always in AFO's app
    folder (M1.4): a program in /Applications is replaced whole when it updates, and a file written inside a signed
    program breaks its signature."""
    override = os.environ.get(MODELS_ENV)
    if override:
        return Path(override)
    inside = sys.platform != "darwin" and writable(PROJECT_ROOT)
    return (PROJECT_ROOT if inside else app_home()) / "model"


@functools.cache
def writable(folder: Path) -> bool:
    """Whether a file can be made in `folder` - asked by making one, which is gone as it is closed. `os.access(…,
    W_OK)` says «yes» of every folder on Windows: it reads the read-only mark, which a folder has not, and does not
    look at the rights (seen: C:\\Program Files and System32 - True). Asked once in a process for a folder."""
    try:
        with tempfile.TemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def data_paths() -> DataPaths:
    """The data folder: $LOCALCHAT_DATA_DIR when set (tests use it); <project>/data when a checkout already keeps its
    data there; otherwise <AFO's own folder>/data."""
    override = os.environ.get(DATA_DIR_ENV)
    if override:
        return DataPaths(Path(override))
    legacy = PROJECT_ROOT / "data"
    return DataPaths(legacy if legacy.is_dir() else app_home() / "data")

import os
import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest

from common import paths as paths_module
from common import samepath
from common.paths import DATA_DIR_ENV, HOME_ENV, MODELS_ENV, app_home, data_paths


def test_env_override_is_used(isolated_data_dir):
    assert data_paths().root == isolated_data_dir


def test_default_is_the_checkouts_data_folder_or_afos_own(monkeypatch, tmp_path):
    """A checkout that keeps its data in <project>/data goes on with it; one without - a new clone, a git worktree -
    has AFO's own folder's (the test expected <project>/data always and failed in every worktree, 2026-11-28)."""
    monkeypatch.delenv(DATA_DIR_ENV)
    checkout = tmp_path / "checkout"
    monkeypatch.setattr(paths_module, "PROJECT_ROOT", checkout)
    assert data_paths().root == app_home() / "data"
    (checkout / "data").mkdir(parents=True)
    assert data_paths().root == checkout / "data"


def test_ensure_creates_every_folder(isolated_data_dir):
    paths = data_paths().ensure()
    for folder in (paths.root, paths.logs, paths.terminals, paths.snapshots, paths.blobs, paths.backups, paths.tokens):
        assert folder.is_dir()
    assert paths.db == isolated_data_dir / "hub.db"
    assert not paths.db.exists()  # the database is created by the hub, not by ensure()
    assert paths.hub_info.parent == paths.hub_lock.parent == isolated_data_dir


# --- the audit of internal errors, part 10 (step 10.4): a folder one may not write to is asked by writing ---


@pytest.mark.skipif(os.name != "nt", reason="Windows' rights on a folder")
def test_a_program_folder_one_may_not_write_to_gives_afos_own_folder(tmp_path, monkeypatch):
    """`models_home` asked `os.access(folder, W_OK)` whether AFO's program folder takes files - and on Windows that is
    «yes» of every folder (it reads the read-only mark, which a folder has not; the rights are not looked at), so
    AFO's own folder never stood in for one under Program Files. Now a file is made there to know. A real folder
    whose rights refuse this user a new file."""
    monkeypatch.delenv(MODELS_ENV)
    free, program = tmp_path / "free" / "AFO", tmp_path / "Program Files" / "AFO"
    free.mkdir(parents=True)
    program.mkdir(parents=True)
    monkeypatch.setattr(paths_module, "PROJECT_ROOT", free)
    assert paths_module.models_home() == free / "model" and list(free.iterdir()) == []  # asking leaves nothing behind
    who = subprocess.run(["whoami"], capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run(["icacls", str(program), "/deny", f"{who}:(WD,AD)"], capture_output=True, check=True)
    try:
        assert os.access(program, os.W_OK)  # what was asked before
        with pytest.raises(PermissionError):
            (program / "a.gguf").write_bytes(b"")
        monkeypatch.setattr(paths_module, "PROJECT_ROOT", program)
        assert paths_module.models_home() == app_home() / "model"
    finally:
        subprocess.run(["icacls", str(program), "/remove:d", who], capture_output=True, check=True)


# --- the macOS plan, M1.4а: a Mac's folders ---


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's folders")
def test_a_macs_own_folder_is_in_its_library_and_the_models_are_not_in_the_program(tmp_path, monkeypatch):
    """AFO's own folder on a Mac is where a Mac keeps a program's data - ~/Library/Application Support/AFO (it was
    ~/.local/share/AFO, Linux's place, and XDG_DATA_HOME is Linux's word); the models go there and never into the
    program's folder, writable or not: a program in /Applications is replaced whole when it updates (M4.2), and a file
    written inside a signed program breaks its signature."""
    monkeypatch.delenv(HOME_ENV)
    monkeypatch.delenv(MODELS_ENV)
    monkeypatch.delenv(DATA_DIR_ENV)
    monkeypatch.setenv("HOME", str(tmp_path / "me"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    program = tmp_path / "AFO.app" / "Contents" / "Resources"
    program.mkdir(parents=True)
    monkeypatch.setattr(paths_module, "PROJECT_ROOT", program)
    assert paths_module.writable(program)  # a program one may write into
    home = tmp_path / "me" / "Library" / "Application Support" / "AFO"
    assert app_home() == home
    assert paths_module.models_home() == home / "model"
    assert paths_module.engines_home() == home / "engines"
    assert data_paths().root == home / "data"
    assert list(program.iterdir()) == []


# --- the macOS plan, M1.4б: a path as the disk compares names ---


def test_a_path_is_compared_as_its_disk_compares_names(tmp_path):
    """Windows' disk and a Mac's (APFS as it comes) take a name in any case, and a Mac's in NFC or NFD, for one: a path
    inside a folder is so by the disk's comparison, not by its letters - `DATA/hub.db` is the hub's database. A path
    that is not there yet is spelled by its nearest folder's disk."""
    folder = tmp_path / "Мой Проект"
    (folder / "src").mkdir(parents=True)
    (folder / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    other = tmp_path / "МОЙ ПРОЕКТ" / "SRC" / "APP.PY"
    if not other.exists():
        pytest.skip("a disk that tells a name's case apart (Linux)")
    assert samepath.folds(tmp_path) and samepath.folds(tmp_path / "нет" / "такой")
    assert samepath.inside(other, folder) and samepath.inside(folder, folder)
    assert samepath.key(other) == samepath.key(folder / "src" / "app.py")
    assert not samepath.inside(tmp_path / "Мой Проект 2" / "x", folder) and not samepath.inside(tmp_path, folder)
    assert samepath.below(other, folder) == ("SRC", "APP.PY") and samepath.below(folder, folder) == ()
    assert samepath.below(tmp_path / "x", folder) is None
    if sys.platform == "darwin":  # a name in NFD is the one in NFC («й» - «и» and a breve)
        nfd = Path(unicodedata.normalize("NFD", str(folder / "src" / "app.py")))
        assert nfd.exists() and str(nfd) != str(folder / "src" / "app.py")
        assert samepath.inside(nfd, folder) and samepath.key(nfd) == samepath.key(folder / "src" / "app.py")


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's disk that tells case apart")
def test_a_macs_disk_that_tells_case_apart_is_compared_with_case(tmp_path):
    """An APFS disk made case-sensitive (a disk image here) holds `data` and `DATA` as two folders: there a path in
    another case is another path, and the comparison says so."""
    image, mount = tmp_path / "cs.dmg", tmp_path / "mnt"
    made = subprocess.run(["hdiutil", "create", "-size", "8m", "-fs", "Case-sensitive APFS", "-volname", "cs",
                           str(image)], capture_output=True, text=True)  # fmt: skip
    if made.returncode != 0:
        pytest.skip(f"no disk image here: {made.stderr.strip()}")
    mount.mkdir()
    subprocess.run(["hdiutil", "attach", "-nobrowse", "-mountpoint", str(mount), str(image)], capture_output=True,
                   check=True)  # fmt: skip
    try:
        (mount / "data").mkdir()
        (mount / "DATA").mkdir()  # a folder of its own
        assert not samepath.folds(mount) and not samepath.folds(mount / "data" / "нет")
        assert samepath.inside(mount / "data" / "hub.db", mount / "data")
        assert not samepath.inside(mount / "DATA" / "hub.db", mount / "data")
        assert samepath.key(mount / "DATA") != samepath.key(mount / "data")
        assert samepath.folds(tmp_path)  # the disk it is mounted on still does not
    finally:
        subprocess.run(["hdiutil", "detach", "-force", str(mount)], capture_output=True)

import contextlib
import json
import logging
import os
import sqlite3
import subprocess
import sys
import threading
import uuid
from datetime import datetime
from pathlib import Path

import pytest

from common import i18n
from common.paths import DATA_DIR_ENV, HOME_ENV, MODELS_ENV, data_paths
from hub import secret_filter
from hub.autostart import LLAMA_SWAP_START_ENV, RUN_STORE_ENV
from hub.claude_code import CLI_ENV
from hub.codex import CLI_ENV as CODEX_ENV
from hub.engines import GITHUB_ENV
from hub.gpu_prefs import KEY as GPU_PREFS_KEY
from hub.gpu_prefs import KEY_ENV as GPU_PREFS_KEY_ENV
from hub.gpu_prefs import MOVED_SETTING, preference, with_preference
from hub.hf import BASE_ENV as HF_ENV
from hub.llama_config import CONFIG_ENV as LLAMA_SWAP_CONFIG_ENV
from hub.secrets import STORE_ENV

KEYS_ENV = "LOCALCHAT_KEYS"  # app/ui/hotkeys.py's: here as a word, so the tests' setup loads no Qt

pytest_plugins = ("pytester",)  # the suite's own hooks tried on a real child pytest (test_failures_file.py)

FAILURES_ENV = "LOCALCHAT_TEST_FAILURES"  # the file each failure goes to the moment it happens (ВО104)
FAILURES_FILE = ".pytest-failures.log"  # else this one, in the run's rootdir
_failures: dict[str, object] = {}  # this run's file, and the line that begins its part of it (written once)


def pytest_configure(config):
    _failures["path"] = Path(os.environ.get(FAILURES_ENV) or config.rootpath / FAILURES_FILE)
    args = " ".join(config.invocation_params.args)
    _failures["head"] = f"=== {datetime.now():%Y-%m-%d %H:%M:%S}, pid {os.getpid()}: pytest {args} ===\n"


TEST_KEYS_ENV = "LOCALCHAT_TEST_KEYS"  # where the tests' own registry keys lie, when not in TEST_KEYS (a test's own)
TEST_KEYS = r"Software\AFO-tests"  # under HKCU: a key of its own for each test (`isolation`), gone with it (`drop_key`)
STALE_KEY_S = 24 * 3600.0  # a key there not written for so long is nobody's: no run of the tests goes on for a day


def keys_root() -> str:
    """Where this run's tests keep their registry keys: TEST_KEYS, or the place a test of the cleaning names - only
    one that begins as TEST_KEYS does: nothing else in the registry is ever the tests' to take away."""
    named = os.environ.get(TEST_KEYS_ENV) or TEST_KEYS
    return named if named.lower().startswith(TEST_KEYS.lower()) and ".." not in named else TEST_KEYS


def _key_written(key) -> float:
    """When a registry key was last written, as time.time() counts: Windows keeps it in 100 ns since 1601."""
    import winreg

    return winreg.QueryInfoKey(key)[2] / 1e7 - 11_644_473_600


def _tree_written(path: str) -> tuple[float, list[str]]:
    """A key with the keys below it: when the latest of them was written (a value written in a key below is not the
    key's own write), and their paths, the deepest first - as they are deleted. OSError - it cannot be read."""
    import winreg

    latest, below = 0.0, []
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
        latest = _key_written(key)
        children = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
    for child in children:
        written, paths = _tree_written(rf"{path}\{child}")
        latest, below = max(latest, written), below + paths
    return latest, [*below, path]


def sweep_stale_keys(root: str | None = None, *, older_s: float = STALE_KEY_S, now: float | None = None) -> list[str]:
    """(DirectorIssues, problem 158; Х4) The tests' registry keys nobody took away: a test stopped or killed leaves
    its copy of Windows' «Графика» - the person's programs by name - under `root`, and they piled up (eleven by
    2026-12-07). A key there with nothing written into it for `older_s` is no running test's: gone, with the keys
    below it; a younger one may be a test's that runs now, in this run or in another - left. Which went. Nothing but
    what lies under `root` is looked at; without Windows - nothing to do."""
    if sys.platform != "win32":
        return []
    import time
    import winreg

    root = root or keys_root()
    if not root.lower().startswith(TEST_KEYS.lower()) or ".." in root:
        return []  # not the tests' place: never looked at
    now = time.time() if now is None else now
    gone = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, root) as top:
            names = [winreg.EnumKey(top, i) for i in range(winreg.QueryInfoKey(top)[0])]
    except OSError:
        return []
    for name in names:
        with contextlib.suppress(OSError):  # taken away meanwhile by its own test, or held: the next run's
            written, paths = _tree_written(rf"{root}\{name}")
            if now - written < older_s:
                continue
            for path in paths:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
            gone.append(name)
    with contextlib.suppress(OSError):  # the tests' place itself, once empty
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, root)
    return gone


def pytest_sessionstart(session):
    """A run of the tests begins by taking away what the runs before it left in the registry (problem 158)."""
    with contextlib.suppress(Exception):  # no run fails for the cleaning
        sweep_stale_keys()


def pytest_runtest_logreport(report):
    """Each failure - an ERROR of a setup or a teardown too - written the moment it happens, not only in the summary at
    the run's end: a run that dies (an access violation, faulthandler's exit after 10 minutes) keeps what failed
    before it (ВО104: an ERROR whose text was lost so; ВО90, ВО94)."""
    path = _failures.get("path")
    if not report.failed or not isinstance(path, Path):
        return
    head = _failures.pop("head", "")
    with contextlib.suppress(OSError), path.open("a", encoding="utf-8") as out:  # closed: on the disk at once
        out.write(f"{head}FAILED {report.nodeid} ({report.when})\n{report.longreprtext}\n\n")


def isolation(folder: Path) -> dict[str, str]:
    """The environment that keeps a test - or the shots of the window (tests/shots.py) - off the person's own things:
    its own data folder and in-memory secrets, so nothing touches the real data/ folder, the Windows Credential
    Manager or the user's Claude Code (subprocesses inherit all three through the environment)."""
    return {
        DATA_DIR_ENV: str(folder / "data"),
        STORE_ENV: "memory",
        RUN_STORE_ENV: "memory",  # nor the Windows registry's Run key (autostart)
        CLI_ENV: str(folder / "no-claude.exe"),  # the user's Claude Code CLI is never found or run
        CODEX_ENV: str(folder / "no-codex.exe"),  # nor their Codex, with their ChatGPT subscription behind it
        HF_ENV: "http://127.0.0.1:9",  # nor Hugging Face: a test that forgets its stand-in fails fast
        GITHUB_ENV: "http://127.0.0.1:9",  # nor GitHub (the wizard's engines, the system check)
        # nor the user's llama-swap (its config, its start script) or LocalChat's own folder in %LOCALAPPDATA% (10.3)
        LLAMA_SWAP_CONFIG_ENV: str(folder / "no-llama-swap" / "config.yaml"),
        LLAMA_SWAP_START_ENV: str(folder / "no-llama-swap" / "start-llama-swap.cmd"),
        HOME_ENV: str(folder / "localchat-home"),
        MODELS_ENV: str(folder / "localchat-model"),  # nor models into the checkout's `model` folder
        # nor Windows' «Графика» setting of the person's programs (43.5): a key of its own, gone afterwards (drop_key)
        GPU_PREFS_KEY_ENV: rf"{keys_root()}\{uuid.uuid4().hex}\UserGpuPreferences",
        KEYS_ENV: "off",  # nor the person's keys from any program (the dictation's, 68.5), nor their microphone by one
    }


def out_of_the_way(window) -> None:
    """A test's real window that is seen on the screen (a Mac's glass, as the window server draws it) stands on a
    screen that is not the main one, where there is one: the person works on the main one (the user, 2026-12-11:
    «можешь тесты в втором экране сделать»). With one screen it stays where Qt puts it."""
    from PySide6.QtGui import QGuiApplication

    others = [screen for screen in QGuiApplication.screens() if screen != QGuiApplication.primaryScreen()]
    if others:
        window.setScreen(others[0])
        at = others[0].availableGeometry()
        window.setPosition(at.x() + 40, at.y() + 40)


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Every test gets the environment of `isolation`."""
    env = isolation(tmp_path)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    yield Path(env[DATA_DIR_ENV])
    drop_key(env[GPU_PREFS_KEY_ENV])


PERSONS_KEYS = (  # the person's own registry values a stray hub could write: «Графика» (43.5), AFO at sign-in (43.4)
    (GPU_PREFS_KEY, None),
    (r"Software\Microsoft\Windows\CurrentVersion\Run", ("AFO", "AFO hub", "LocalChat hub")),
)
PERSONS_DB = data_paths().db  # the person's own AFO's database: read before any test sets a data folder of its own


def _persons_moved() -> dict[str, dict]:
    """What the person's own AFO says it wrote in «Графика» (43.5: `gpu.moved` in its hub.db, read only), by the
    program's path in lower case; {} - no such AFO, or its database not read."""
    try:
        with contextlib.closing(sqlite3.connect(f"{PERSONS_DB.as_uri()}?mode=ro", uri=True)) as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (MOVED_SETTING,)).fetchone()
        moved = json.loads(row[0]) if row else {}
    except sqlite3.Error, ValueError, TypeError, OSError:
        return {}
    return {exe.lower(): record for exe, record in moved.items() if isinstance(record, dict)}


def _preference(value) -> int | None:
    """A «Графика» value's GpuPreference - (data, kind) or None; Windows' other fields are not looked at (ВО71)."""
    return preference(value[0]) if value is not None and isinstance(value[0], str) else None


def persons_afo_did(name: str, old, new, moved_before: dict[str, dict], moved_after: dict[str, dict]) -> bool:
    """Whether the person's own AFO, running beside the tests (it starts with Windows, 43.4), made this change of a
    «Графика» value: it wrote what its record says it wrote, or gave back what it had written - its own work, which
    the guard must not take back (2026-11-14: it took back the AFO's Wallpaper Engine, and the AFO, holding its record,
    would not write it again). Judged by the GpuPreference field, as its own give-back does: Windows writes fields of
    its own beside it (ВО71). `old`, `new` - (data, kind) or None."""
    low = name.lower()
    now, then = moved_after.get(low), moved_before.get(low)
    wrote = preference(now.get("wrote")) if now is not None else None
    if new is not None and wrote is not None and _preference(new) == wrote:
        return True
    if then is None or now is not None or old is None or _preference(old) != preference(then.get("wrote")):
        return False
    return _preference(new) == preference(then.get("before"))


def tests_did(name: str, old, new, moved_before: dict[str, dict], moved_after: dict[str, dict]) -> bool:
    """Whether a change of a «Графика» value is a test's, to be put back: its GpuPreference changed - the one field a
    stray hub writes - and not by the person's own AFO. Windows' own fields (`SwapEffectUpgradeEnable` added to a
    value AFO wrote, `DirectXUserGlobalSettings`) are not looked at (ВО71: the guard took them back, and failed)."""
    return _preference(old) != _preference(new) and not persons_afo_did(name, old, new, moved_before, moved_after)


def put_back(old, new):
    """A value as the guard leaves it after a test changed its GpuPreference: that field as it was, Windows' fields as
    they are now; a value taken away comes back whole. (data, kind), or None - no value."""
    if new is None or not isinstance(new[0], str):
        return old
    data = with_preference(new[0], _preference(old))
    return None if data is None else (data, new[1])


def _values(path: str, names) -> dict[str, object]:
    import winreg

    out: dict[str, object] = {}
    with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
        i = 0
        while True:
            try:
                name, value, kind = winreg.EnumValue(key, i)
            except OSError:
                break
            i += 1
            if names is None or name in names:
                out[name] = (value, kind)
    return out


@pytest.fixture(scope="session", autouse=True)
def persons_registry_untouched():
    """Whatever a test starts (a hub with too little of the isolation in its environment wrote the person's «Графика»
    once, 2026-11-13): the person's values as they were before the run - put back if changed, and the run fails.
    In «Графика» only a GpuPreference a test changed (tests_did): what the person's own AFO did meanwhile
    (persons_afo_did) and Windows' own fields are the person's - they stay (ВО71)."""
    if sys.platform != "win32":
        yield
        return
    import winreg

    moved_before = _persons_moved()
    before = {path: _values(path, names) for path, names in PERSONS_KEYS}
    yield
    moved_after = _persons_moved()
    changed = []
    for path, names in PERSONS_KEYS:
        now = _values(path, names)
        kept = dict(before[path])
        if path == GPU_PREFS_KEY:
            for name in set(now) | set(kept):
                old, new = kept.get(name), now.get(name)
                value = put_back(old, new) if tests_did(name, old, new, moved_before, moved_after) else new
                if value is None:
                    kept.pop(name, None)
                else:
                    kept[name] = value
        if now == kept:
            continue
        changed.append(path)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
            for name in set(now) - set(kept):
                winreg.DeleteValue(key, name)
            for name, (value, kind) in kept.items():
                if now.get(name) != (value, kind):
                    winreg.SetValueEx(key, name, 0, kind, value)
    assert not changed, f"tests changed the person's registry (put back): {changed}"


def drop_key(path: str) -> None:
    """A test's registry key and the keys above it the test made (the topmost only when empty)."""
    if sys.platform != "win32":
        return
    import winreg

    while path.count("\\") >= 1:  # never HKCU\Software itself
        with contextlib.suppress(OSError):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
        path = path.rsplit("\\", 1)[0]


@pytest.fixture(autouse=True)
def secrets_masked_per_test(monkeypatch):
    """The values the secret filter masks by themselves (a hub's kept keys, its old tokens) are the test's own: a fake
    key of one test does not turn into [REDACTED] in another (22.1)."""
    monkeypatch.setattr(secret_filter, "_exact", None)
    monkeypatch.setattr(secret_filter, "_exact_values", set())


@pytest.fixture(autouse=True)
def russian(monkeypatch):
    """Russian - the code's own texts, which the tests compare - in the test and in the hubs it starts, whatever this
    computer's language and whatever language a test switched to (10.5)."""
    monkeypatch.setenv(i18n.ENV, i18n.SOURCE)
    i18n.set_language(i18n.SOURCE)
    yield
    i18n.set_language(i18n.SOURCE)


class StandInClipboard:
    """The clipboard as the window uses it - text, a picture, copied files' URLs - kept in the test."""

    def __init__(self):
        self.held_text = ""
        self.held_image = None
        self.held_urls: list[str] = []

    def setText(self, text):  # Qt's names
        self.held_text = text

    def text(self):
        return self.held_text

    def image(self):
        from PySide6.QtGui import QImage

        return self.held_image if self.held_image is not None else QImage()

    def mimeData(self):
        from PySide6.QtCore import QMimeData, QUrl

        data = QMimeData()
        if self.held_urls:
            data.setUrls([QUrl(u) for u in self.held_urls])
        return data


@pytest.fixture(autouse=True)
def clipboard_stand_in(monkeypatch):
    """No test touches the user's clipboard (2026-10-30: copy buttons and Ctrl+V tests replaced what the user had
    copied): the window's reads and writes go to a stand-in, the test's own."""
    board = StandInClipboard()
    monkeypatch.setattr("app.ui.controller.Controller._clipboard", lambda _self: board)
    return board


@pytest.fixture
def restore_logging():
    """setup_logging changes process-wide state; put it back after the test."""
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    hooks = sys.excepthook, threading.excepthook
    yield
    for handler in [h for h in root.handlers if h not in handlers]:
        root.removeHandler(handler)
        handler.close()
    root.setLevel(level)
    sys.excepthook, threading.excepthook = hooks


def run_git(root, *args):
    subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=t@example.com", *args],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path):
    """A small repository: committed files, an ignored file and folder, then a change and a new file."""
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "build").mkdir()
    (root / "README.md").write_text("# Проект\n", encoding="utf-8", newline="\n")
    (root / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8", newline="\n")
    (root / ".gitignore").write_text("secret.txt\nbuild/\n", encoding="utf-8", newline="\n")
    (root / "secret.txt").write_text("token", encoding="utf-8", newline="\n")
    (root / "build" / "out.bin").write_bytes(b"\0\1\2")
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "add", ".")
    run_git(root, "commit", "-q", "-m", "first")
    (root / "src" / "app.py").write_text("print('hi')\nprint('new line')\n", encoding="utf-8", newline="\n")
    (root / "notes.txt").write_text("свежий файл\n", encoding="utf-8", newline="\n")
    return root


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """A failed test with a hub says what each goal check found: its turn, time, route, fingerprint and each command's
    exit code and output - GitHub's Mac now and then took the same failure for another, and the routes alone did not
    say why (M1.7)."""
    report = yield
    hub = item.funcargs.get("hub") if report.when == "call" and report.failed else None
    state = getattr(getattr(hub, "app", None), "state", None)
    if state is not None and hasattr(state, "db"):
        with contextlib.suppress(Exception):
            rows = state.db.call(lambda conn: conn.execute(
                "SELECT goal_id, turn, route, verdict, created_at, fingerprint, failing, results, missing "
                "FROM goal_checks ORDER BY id").fetchall())  # fmt: skip
            if rows:
                report.sections.append(("Captured goal checks", "\n".join(_check_line(row) for row in rows)))
    return report


def _check_line(row) -> str:
    goal_id, turn, route, verdict, at, fingerprint, failing, results, missing = row
    said = [(r.get("n"), r.get("kind"), r.get("met"), r.get("exit_code"), r.get("why"), (r.get("tail") or "")[-300:])
            for r in json.loads(results)]  # fmt: skip
    return (
        f"{goal_id} turn {turn} {route} {verdict} at {at} fingerprint {fingerprint} failing {failing}: {said} "
        f"missing {json.loads(missing)}"
    )

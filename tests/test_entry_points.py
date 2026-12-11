"""The real processes: `python -m hub` serves and refuses a second copy; `python -m hub token`; `python -m app`."""

import contextlib
import json
import os
import re
import socket
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit

import httpx
import psutil
import pytest

from common import crashes, i18n
from common.paths import DATA_DIR_ENV, PROJECT_ROOT
from hub.settings import DEFAULT_LLAMA_SWAP_URL, LLAMA_SWAP_URL_ENV, PORT_ENV


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def env(isolated_data_dir):
    # nor the person's llama-swap on 8080 (ВО82): port 9, where nothing listens
    return {**os.environ, DATA_DIR_ENV: str(isolated_data_dir), PORT_ENV: str(free_port()),
            LLAMA_SWAP_URL_ENV: "http://127.0.0.1:9"}  # fmt: skip


def run(env, *args, timeout=60):
    return subprocess.run(
        [sys.executable, "-m", *args],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",  # the hub writes UTF-8 to pipes
        timeout=timeout,
    )


def wait_healthy(port: int, timeout: float = 30) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            return httpx.get(f"http://127.0.0.1:{port}/v1/health", timeout=1).json()
        except httpx.HTTPError:
            time.sleep(0.2)
    raise TimeoutError("the hub did not answer /v1/health")


def stop_tree(process: subprocess.Popen) -> None:
    """A venv's python.exe on Windows is a launcher that starts the real interpreter as a child, so
    stopping only `process` could leave the hub running. Stop the whole tree."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, check=False)
    else:
        process.terminate()
    process.wait(timeout=30)


def test_the_hubs_started_here_never_reach_the_persons_llama_swap(env):
    """ВО82: the environment of this file's hubs and windows had no llama-swap address, so they took the default -
    the person's own llama-swap on 8080: its models into the test's catalog, `/running` in the status loop."""
    assert urlsplit(env.get(LLAMA_SWAP_URL_ENV, DEFAULT_LLAMA_SWAP_URL)).port != urlsplit(DEFAULT_LLAMA_SWAP_URL).port


@pytest.mark.skipif(sys.platform == "win32", reason="Windows' terminals are ConPTY's: pywinpty is its own")
def test_the_hub_imports_where_there_is_no_pywinpty(env):
    """The macOS plan, M1.1: pywinpty has no build for a Mac, and the hub's code imports without it - Windows' console
    layer (hub/pty_win.py) alone takes it, and is taken on Windows alone."""
    code = "import importlib.util; assert not importlib.util.find_spec('winpty'); import hub.server, hub.mcp_server"
    done = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, env=env, capture_output=True, text=True,
                          encoding="utf-8", timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr


def test_hub_serves_and_refuses_a_second_copy(env, isolated_data_dir):
    port = int(env[PORT_ENV])
    hub = subprocess.Popen([sys.executable, "-m", "hub"], cwd=PROJECT_ROOT, env=env)
    try:
        assert wait_healthy(port)["status"] == "ok"
        info = json.loads((isolated_data_dir / "hub.json").read_text(encoding="utf-8"))
        assert info["port"] == port
        assert isinstance(info["pid"], int)  # the real interpreter's pid, not necessarily hub.pid
        token = (isolated_data_dir / "tokens" / "app.token").read_text(encoding="utf-8")
        me = httpx.get(f"http://127.0.0.1:{port}/v1/info", headers={"Authorization": f"Bearer {token}"}).json()
        assert me["client"]["name"] == "app"

        second = run(env, "hub", timeout=30)
        assert second.returncode == 3, second.stderr
        assert "already running" in (isolated_data_dir / "logs" / "hub.log").read_text(encoding="utf-8")

        stopped = run(env, "hub", "stop", timeout=60)
        assert stopped.returncode == 0, stopped.stderr
        assert "Хаб остановлен" in stopped.stdout
        assert hub.wait(timeout=30) == 0
        assert not (isolated_data_dir / "hub.json").exists()
        log_text = (isolated_data_dir / "logs" / "hub.log").read_text(encoding="utf-8")
        assert "hub stopped" in log_text
    finally:
        if hub.poll() is None:
            stop_tree(hub)
    with pytest.raises(httpx.HTTPError):
        httpx.get(f"http://127.0.0.1:{port}/v1/health", timeout=2)  # nothing left listening
    assert run(env, "hub", "stop").returncode == 1  # not running any more


def test_token_cli(env):
    created = run(env, "hub", "token", "create", "cline")
    assert created.returncode == 0, created.stderr
    token = created.stdout.strip().splitlines()[-1]
    assert len(token) >= 40
    assert run(env, "hub", "token", "create", "cline").returncode == 1  # the name is taken
    listed = run(env, "hub", "token", "list")
    assert "cline" in listed.stdout
    assert "облачный" in listed.stdout  # readable Cyrillic through a pipe
    assert run(env, "hub", "token", "revoke", "cline").returncode == 0
    assert run(env, "hub", "token", "revoke", "cline").returncode == 1


def test_db_restore_lists_the_copies_and_waits_for_the_hub_to_stop(env, isolated_data_dir):
    from hub import backup
    from hub.singleton import InstanceLock

    assert run(env, "hub", "token", "create", "first").returncode == 0  # makes the database
    folder = isolated_data_dir / "backups"
    assert "Копий базы нет" in run(env, "hub", "db", "restore").stdout
    copy = backup.back_up(isolated_data_dir / "hub.db", folder, date(2026, 11, 2))
    assert run(env, "hub", "token", "create", "second").returncode == 0  # after the copy
    listed = run(env, "hub", "db", "restore")
    assert listed.returncode == 0 and copy.name in listed.stdout and "схема" in listed.stdout

    with InstanceLock(isolated_data_dir / "hub.lock"):  # as if a hub ran
        busy = run(env, "hub", "db", "restore", copy.name)
    assert busy.returncode == 3 and "Остановите" in busy.stderr
    assert run(env, "hub", "db", "restore", "nothing.db").returncode == 1

    restored = run(env, "hub", "db", "restore", copy.name)
    assert restored.returncode == 0, restored.stderr
    assert "восстановлена" in restored.stdout and "replaced-" in restored.stdout
    names = run(env, "hub", "token", "list").stdout
    assert "first" in names and "second" not in names


def test_app_entry_point_builds_the_window(env, isolated_data_dir):
    result = run({**env, "QT_QPA_PLATFORM": "offscreen"}, "app", "--smoke")
    assert result.returncode == 0, result.stderr
    log_text = (isolated_data_dir / "logs" / "app.log").read_text(encoding="utf-8")
    assert "AFO app" in log_text
    assert "the window was built" in log_text


def wait_for(check, timeout: float = 60) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() > deadline:
            raise TimeoutError("not in time")
        time.sleep(0.2)


def test_a_second_start_shows_the_first_window_and_leaves(env, isolated_data_dir):
    """43.1: AFO in the tray (`--tray`, Windows' login) is one: a second start - a shortcut, the login again - asks
    the first to show its window (or, from the login, nothing) and leaves; no second window, no second tray icon."""
    offscreen = {**env, "QT_QPA_PLATFORM": "offscreen"}
    log = isolated_data_dir / "logs" / "app.log"

    def said(words: str) -> bool:
        return log.is_file() and words in log.read_text(encoding="utf-8", errors="replace")

    first = subprocess.Popen([sys.executable, "-m", "app", "--tray"], cwd=PROJECT_ROOT, env=offscreen)
    try:
        wait_for(lambda: said("one window: waits for a second start"))
        assert wait_healthy(int(env[PORT_ENV]), timeout=60)["status"] == "ok"  # the window started its hub
        second = run(offscreen, "app", timeout=60)
        assert second.returncode == 0, second.stderr
        assert said("AFO runs already: asked it to show")
        wait_for(lambda: said("a second start asks: show"))
        again = run(offscreen, "app", "--tray", timeout=60)
        assert again.returncode == 0 and said("AFO runs already: asked it to tray")
        wait_for(lambda: said("a second start asks: tray"))
        assert first.poll() is None  # the first goes on
    finally:
        stop_tree(first)
        run(env, "hub", "stop")


def test_a_native_crash_of_the_window_leaves_a_trace(env, isolated_data_dir):
    """A crash inside Qt has no Python traceback: the stacks go to app-crash.log, Qt's warnings to app.log."""
    code = (
        "import faulthandler\n"
        "from PySide6.QtCore import qWarning\n"
        "from app.__main__ import watch_for_crashes\n"
        "from common.logging_setup import setup_logging\n"
        "watch_for_crashes(setup_logging('app', console=False))\n"
        "qWarning('QObject: a warning from Qt')\n"
        "faulthandler._sigsegv()\n"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, env=env, capture_output=True, timeout=60)
    assert result.returncode != 0
    logs = isolated_data_dir / "logs"
    assert "Segmentation fault" in (logs / "app-crash.log").read_text(encoding="utf-8")
    assert "app.qt: QObject: a warning from Qt" in (logs / "app.log").read_text(encoding="utf-8")


def test_a_native_crash_of_the_hub_leaves_a_trace(env, isolated_data_dir):
    """A crash in tree-sitter or winpty has no Python traceback either: the stacks go to hub-crash.log (D46)."""
    code = (
        "import faulthandler\n"
        "from common.paths import data_paths\n"
        "from hub.__main__ import watch_for_crashes\n"
        "watch_for_crashes(data_paths().ensure())\n"
        "faulthandler._sigsegv()\n"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, env=env, capture_output=True, timeout=60)
    assert result.returncode != 0
    assert "Segmentation fault" in (isolated_data_dir / "logs" / "hub-crash.log").read_text(encoding="utf-8")


@pytest.mark.skipif(sys.platform != "win32", reason="an exception Windows itself raises and catches")
def test_a_caught_windows_exception_is_not_a_crash_and_a_crash_is_found_at_the_next_start(env, isolated_data_dir):
    """23.2: faulthandler writes an exception that was caught too - 0x800706be, a COM call that failed: 29.10 the window
    went on after it and closed normally. Only a record its session did not live through is a crash."""
    start = (
        "import ctypes, faulthandler\n"
        "from common.paths import data_paths\n"
        "from hub.__main__ import watch_for_crashes\n"
        "watch_for_crashes(data_paths().ensure())\n"
    )
    caught = "try:\n    ctypes.windll.kernel32.RaiseException(0x800706BE, 0, 0, None)\nexcept OSError:\n    pass\n"

    def session(code=""):
        return subprocess.run([sys.executable, "-c", start + code], cwd=PROJECT_ROOT, env=env, capture_output=True,
                              timeout=60).returncode  # fmt: skip

    log = isolated_data_dir / "logs" / "hub-crash.log"
    since = datetime.now() - timedelta(hours=1)
    assert session(caught) == 0 and session() == 0
    text = log.read_text(encoding="utf-8")
    assert "Windows fatal exception: code 0x800706be" in text and "an exception Windows caught, not a crash" in text
    assert crashes.found(log, since) == []
    assert session("faulthandler._sigsegv()\n") != 0
    assert crashes.found(log, since) == []  # the next start says it
    assert session() == 0 and session() == 0
    found = crashes.found(log, since)
    assert [what for _when, what in found] == ["Fatal Python error: Segmentation fault"]
    assert since < found[0][0] <= datetime.now()


SHARING = """
import sys
from pathlib import Path
from common import crashes
crashes.watch(Path(sys.argv[1]))
print("watching", flush=True)
sys.stdin.readline()  # lives until told to end
"""


def test_a_window_that_shares_its_crash_log_with_the_next_one_ends_without_a_caught_mark(tmp_path):
    """M5.4ж (the live check of M5.4е, 2026-12-08): another language starts the new window while the old one still
    lives, both write to app-crash.log - the new one its start, the old one its end. Each took the other's line for
    an exception faulthandler wrote (the file grew) and ended with «an exception Windows caught». Now only this
    process's own writes count. Real processes, one file; a caught exception is still marked
    (test_a_caught_windows_exception_is_not_a_crash_and_a_crash_is_found_at_the_next_start)."""
    log = tmp_path / "app-crash.log"

    def window() -> subprocess.Popen:
        started = subprocess.Popen([sys.executable, "-c", SHARING, str(log)], cwd=PROJECT_ROOT, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, text=True)  # fmt: skip
        assert started.stdout.readline().strip() == "watching"
        return started

    old = window()
    new = None
    try:
        new = window()  # the new window starts while the old one lives
        old.stdin.close()
        assert old.wait(timeout=60) == 0  # the old one ends after the new one's start
        new.stdin.close()
        assert new.wait(timeout=60) == 0  # the new one ends after the old one's end
    finally:
        for process in (old, new):
            if process is not None and process.poll() is None:
                process.kill()
    ends = [line for line in log.read_text(encoding="utf-8").splitlines() if "ended normally" in line]
    assert len(ends) == 2 and not any(crashes.CAUGHT in line for line in ends), ends


FIRST_WINDOW = """
import ctypes, sys
from PySide6.QtWidgets import QApplication
from app.__main__ import watch_for_crashes
from app.single import first
from common.logging_setup import setup_logging
from common.paths import data_paths

paths = data_paths().ensure()
app = QApplication(sys.argv[:1])
single = first(paths.root)  # the one window: the lock and the ear, as `python -m app` has them
watch_for_crashes(setup_logging("app", console=False))
try:  # what Windows does now and then inside Qt: an exception it raises and catches itself - faulthandler writes it
    ctypes.windll.kernel32.RaiseException(0x800706BE, 0, 0, None)
except OSError:
    pass
print("ready", flush=True)
sys.exit(app.exec())
"""


@pytest.mark.skipif(sys.platform != "win32", reason="an exception Windows itself raises and catches")
def test_a_second_start_does_not_write_the_living_window_down_as_crashed(env, isolated_data_dir):
    """ВО4 (the audit of internal errors, step 10.1): the window looked into app-crash.log before it knew it was the
    only one - a second start (a shortcut, Windows' login) found the living window's record of a caught exception,
    with no end of its session after it, and wrote «crashed»: «Проверить систему» showed a crash that never was. Now
    only the one window reads and writes the file; a second start, and the `--smoke` check, leave it alone."""
    offscreen = {**env, "QT_QPA_PLATFORM": "offscreen"}
    log = isolated_data_dir / "logs" / "app-crash.log"
    since = datetime.now() - timedelta(hours=1)
    first = subprocess.Popen([sys.executable, "-c", FIRST_WINDOW], cwd=PROJECT_ROOT, env=offscreen,
                             stdout=subprocess.PIPE, text=True)  # fmt: skip
    try:
        assert first.stdout.readline().strip() == "ready"
        before = log.read_text(encoding="utf-8")
        assert "Windows fatal exception: code 0x800706be" in before and before.count("started") == 1
        second = run(offscreen, "app", timeout=90)
        assert second.returncode == 0, second.stderr  # it asked the first to show its window, and left
        smoke = run(offscreen, "app", "--smoke", timeout=90)
        assert smoke.returncode == 0, smoke.stderr
        assert first.poll() is None
        assert log.read_text(encoding="utf-8") == before  # neither of them touched the living window's file
        assert crashes.found(log, since) == []
    finally:
        stop_tree(first)
    # the window killed: its record has no end - the next start of the one window writes it down, as before
    third = subprocess.Popen([sys.executable, "-c", FIRST_WINDOW], cwd=PROJECT_ROOT, env=offscreen,
                             stdout=subprocess.PIPE, text=True)  # fmt: skip
    try:
        assert third.stdout.readline().strip() == "ready"
    finally:
        stop_tree(third)
    assert [what for _when, what in crashes.found(log, since)] == ["Windows fatal exception: code 0x800706be"]


ENDING = """
import sys
from PySide6.QtCore import QTimer, QUrl
from PySide6.QtQml import QQmlComponent
from PySide6.QtWidgets import QApplication
from app.__main__ import watch_for_crashes
from app.single import first
from app.ui.main import QuickApp
from common import i18n
from common.logging_setup import setup_logging
from common.paths import data_paths

paths = data_paths().ensure()
app = QApplication(sys.argv[:1])
single = first(paths.root)  # the one window: the lock and the ear, as `python -m app` has them
watch_for_crashes(setup_logging("app", console=False))
quick = QuickApp(app, paths, connect=False)
quick.single = single
quick.controller.set_tray(True)  # the offscreen platform has no tray: as on the desktop, where «Выход» lives in it
app.setQuitOnLastWindowClosed(False)
if sys.argv[1] == "exit":  # the tray's «Выход», the window open
    QTimer.singleShot(300, quick.quit_all)
else:  # another language picked in Settings: App.setLanguage from a QML handler, as SettingsLookSheet's list calls it
    other = next(code for code in i18n.LANGUAGES if code != i18n.language())
    picker = QQmlComponent(quick.engine)
    qml = 'import QtQuick\\nTimer { interval: 300; running: true; onTriggered: App.setLanguage("%s") }' % other
    picker.setData(qml.encode(), QUrl())
    picked = picker.create(quick.engine.rootContext())
    picked.setParent(quick.window)  # inside the window, as the list is: it goes with the window
    print("to", other, flush=True)
print("ready", flush=True)
code = app.exec()
print("closed", code, flush=True)
sys.exit(code)
"""


def window_ends(env, tmp_path, how: str) -> tuple[int, str]:
    """A real window (offscreen) ended `how`; its exit code and what it printed - into a file, not a pipe: a window
    it starts (another language) would hold a pipe open."""
    out = tmp_path / f"{how}.out"
    mine = {k: v for k, v in env.items() if k != i18n.ENV}  # the saved choice speaks, as on the person's computer
    offscreen = {**mine, "QT_QPA_PLATFORM": "offscreen"}
    with out.open("w", encoding="utf-8") as sink:
        window = subprocess.Popen([sys.executable, "-c", ENDING, how], cwd=PROJECT_ROOT, env=offscreen, stdout=sink,
                                  stderr=subprocess.STDOUT)  # fmt: skip
        code = window.wait(timeout=120)
    return code, out.read_text(encoding="utf-8", errors="replace")


def test_the_trays_exit_ends_an_open_window_without_a_crash(env, isolated_data_dir, tmp_path):
    """M5.4е (the live check on a Mac, 2026-12-08: «AFO неожиданно завершило работу»): «Выход» in the tray closed
    the window, its hiding quit AFO - and PySide6 6.12's `quit()` ends the window at once, inside the caller: the QML
    engine and its window were deleted while Qt was still closing that window (SIGSEGV in QWindowPrivate::setVisible).
    The same Qt on Windows. Now the window ends on the event loop's next turn."""
    code, said = window_ends(env, tmp_path, "exit")
    assert code == 0 and "closed 0" in said, said
    record = (isolated_data_dir / "logs" / "app-crash.log").read_text(encoding="utf-8")
    assert "ended normally" in record and "Fatal Python error" not in record


def test_another_language_opens_a_new_window_and_the_old_one_ends_without_a_crash(env, isolated_data_dir, tmp_path):
    """M5.4е: another language (Settings, 10.5) - App.setLanguage from the list's QML handler started the new window
    and quit this one at once, inside that handler: its object was deleted with the window while it ran, and Qt
    stopped AFO itself («destroyed while one of its QML signal handlers is in progress», SIGABRT). Now the old window
    ends cleanly, and the new one comes in the other language."""
    logs = isolated_data_dir / "logs"

    def started() -> list[int]:
        record = logs / "app-crash.log"
        text = record.read_text(encoding="utf-8") if record.is_file() else ""
        return [int(pid) for pid in re.findall(r"pid (\d+) started", text)]

    try:
        code, said = window_ends(env, tmp_path, "language")
        assert code == 0 and "closed 0" in said, said
        other = said.split("to ", 1)[1].split()[0]
        wait_for(lambda: len(started()) == 2)  # the new window holds the lock the old one let go
        wait_for(lambda: f"language: {other}" in (logs / "app.log").read_text(encoding="utf-8", errors="replace"))
        record = (logs / "app-crash.log").read_text(encoding="utf-8")
        assert record.count("ended normally") == 1 and "Fatal Python error" not in record
    finally:  # the new window - it comes even when the old one fell - and the hub it starts
        with contextlib.suppress(TimeoutError):
            wait_for(lambda: len(started()) == 2)
        if len(started()) == 2:
            with contextlib.suppress(TimeoutError):
                wait_healthy(int(env[PORT_ENV]), timeout=60)
            with contextlib.suppress(psutil.NoSuchProcess):
                window = psutil.Process(started()[1])
                window.terminate()
                window.wait(timeout=30)
        run(env, "hub", "stop")


RESTARTED_WINDOW = """
import ctypes, os, sys
from PySide6.QtWidgets import QApplication
from app.__main__ import watch_for_crashes
from app.single import first
from app.ui.main import hand_over
from common.logging_setup import setup_logging
from common.paths import data_paths

paths = data_paths().ensure()
app = QApplication(sys.argv[:1])
single = first(paths.root)  # the one window: the lock and the ear, as `python -m app` has them
if single is None:
    sys.exit(3)
watch_for_crashes(setup_logging("app", console=False))
if sys.argv[1:] == ["caught"]:  # an exception Windows raised and caught inside Qt: faulthandler wrote it
    try:
        ctypes.windll.kernel32.RaiseException(0x800706BE, 0, 0, None)
    except OSError:
        pass
print("ready", os.getpid(), flush=True)
sys.stdin.readline()  # another language picked
hand_over(single)  # what QuickApp.restart does before it starts the new window
print("handed over", flush=True)
sys.stdin.readline()  # the new window is up: this one goes, as `quit` lets it
"""


@pytest.mark.skipif(sys.platform != "win32", reason="an exception Windows itself raises and catches")
def test_a_restart_for_another_language_writes_the_old_window_down_as_ended_not_crashed(env, isolated_data_dir):
    """The settings' audit, Н21 (and «рядом» 7): a restart for another language let the one window's lock go and
    started the new window while the old still lived - the new one, the one window now, found the old one's record of
    an exception Windows had caught with no end of its session after it, and wrote «crashed» («Проверить систему»
    showed a crash that never was); and an old window with no such record, ending after the new one's start was
    written, said «an exception Windows caught» of its normal end. Now the old window's end is written before the lock
    goes (`hand_over`), and its exit writes nothing more."""
    offscreen = {**env, "QT_QPA_PLATFORM": "offscreen"}
    log = isolated_data_dir / "logs" / "app-crash.log"
    since = datetime.now() - timedelta(hours=1)
    windows = []

    def start(*args):
        window = subprocess.Popen([sys.executable, "-c", RESTARTED_WINDOW, *args], cwd=PROJECT_ROOT, env=offscreen,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)  # fmt: skip
        windows.append(window)
        word, pid = window.stdout.readline().split()
        assert word == "ready"
        return window, pid

    def restart(old):
        old.stdin.write("\n")
        old.stdin.flush()
        assert old.stdout.readline().strip() == "handed over"
        new = start()  # the new window starts while the old one lives
        old.stdin.close()
        assert old.wait(timeout=30) == 0
        return new

    try:
        first, first_pid = start("caught")
        second, second_pid = restart(first)
        assert crashes.found(log, since) == []  # the old code: «crashed at …: Windows fatal exception: 0x800706be»
        _third, _third_pid = restart(second)
        ends = {line.split(" pid ")[1].split()[0]: line.partition("ended normally")[2]
                for line in log.read_text(encoding="utf-8").splitlines() if "ended normally" in line}  # fmt: skip
        assert ends[first_pid] == ": " + crashes.CAUGHT  # its own record
        assert ends[second_pid] == ""  # the old code: «an exception Windows caught» - the third's start mark
        assert crashes.found(log, since) == []
    finally:
        for window in windows:
            if window.poll() is None:
                stop_tree(window)

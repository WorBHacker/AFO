"""The suite's own hooks (tests/conftest.py) on a real child pytest: what a run that dies keeps, and what a run takes
away of the runs that died before it."""

import contextlib
import sys
import uuid
from pathlib import Path

import pytest

FAILURES_ENV = "LOCALCHAT_TEST_FAILURES"  # as tests/conftest.py names them; .gitignore holds the file's name
FAILURES_FILE = ".pytest-failures.log"
TEST_KEYS_ENV = "LOCALCHAT_TEST_KEYS"  # the tests' place in the registry (HKCU), when a test names its own
TEST_KEYS = r"Software\AFO-tests"
SUITE_CONFTEST = Path(__file__).with_name("conftest.py")
ROOT = Path(__file__).resolve().parents[1]

# the child's conftest takes the suite's hooks (not its fixtures), loaded under a name of their own
CHILD_CONFTEST = f"""
import importlib.util

spec = importlib.util.spec_from_file_location("afo_suite_conftest", {str(SUITE_CONFTEST)!r})
suite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(suite)
globals().update({{name: getattr(suite, name) for name in dir(suite)
                  if name.startswith("pytest_") and name != "pytest_plugins"}})
"""


def test_a_failure_is_on_the_disk_before_the_run_dies(pytester, monkeypatch):
    """ВО104: an ERROR in a full run whose text was lost - the run died before its summary. Each failure is written
    the moment it happens: one test fails, the next ends the process (as an access violation or faulthandler's exit
    after 10 minutes would) - the file names the first, with its assertion."""
    monkeypatch.delenv(FAILURES_ENV, raising=False)  # the child's own rootdir, not a file this run writes to
    monkeypatch.setenv("PYTHONPATH", str(ROOT))  # the suite's conftest imports the hub from this checkout
    pytester.makeini("[pytest]\n")  # the child's rootdir: its own folder
    pytester.makeconftest(CHILD_CONFTEST)
    pytester.makepyfile(
        test_dies_mid_run="""
        import os

        def test_sum():
            assert 1 + 1 == 3, "the sum is wrong"

        def test_dies():
            os._exit(3)
        """
    )
    result = pytester.runpytest_subprocess(timeout=120)
    assert result.ret == 3, result.stdout.str() + result.stderr.str()  # died: no summary was written
    kept = pytester.path / FAILURES_FILE
    assert kept.is_file(), "no file of the run's failures"
    text = kept.read_text(encoding="utf-8")
    assert "FAILED test_dies_mid_run.py::test_sum (call)" in text
    assert "AssertionError: the sum is wrong" in text and "assert (1 + 1) == 3" in text
    assert "test_dies" not in text.replace("test_dies_mid_run.py", "")


def _key_there(path: str) -> bool:
    import winreg

    try:
        winreg.OpenKey(winreg.HKEY_CURRENT_USER, path).Close()
    except OSError:
        return False
    return True


def _aged(path: str, days: float) -> None:
    """A registry key's last write moved `days` back - what only time does to a key a dead test left (Windows lets a
    key's writer set it: NtSetInformationKey, KeyWriteTimeInformation)."""
    import ctypes
    import time
    import winreg

    stamp = ctypes.c_longlong(int((time.time() - days * 86400 + 11_644_473_600) * 10_000_000))
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as key:
        status = ctypes.windll.ntdll.NtSetInformationKey(ctypes.c_void_p(int(key)), 0, ctypes.byref(stamp), 8)
    assert status == 0, f"the key's time was not set: {status:#x}"


@pytest.mark.skipif(sys.platform != "win32", reason="the registry is Windows'")
def test_a_run_takes_away_the_registry_keys_that_dead_tests_left(pytester, monkeypatch):
    """63.4д (DirectorIssues, problem 158; Х4): each test has a registry key of its own for Windows' «Графика» and
    takes it away at its end - one stopped or killed leaves it, the person's programs by name in it, and they piled
    up under HKCU\\Software\\AFO-tests (eleven by 2026-12-07). A run of the tests begins by taking away the keys there
    that nothing was written into for a day - a real child pytest with the suite's hooks, a real key three days old;
    one written today stays: it may be a test's that runs now, in another run. The tests' place is only what begins
    as it does: a place named wrongly is not looked at."""
    import winreg

    root = rf"{TEST_KEYS}-cleaning-{uuid.uuid4().hex}"  # this test's own place: nobody else's keys are near
    dead, live = rf"{root}\{'d' * 32}", rf"{root}\{'a' * 32}"
    try:
        for path in (dead, live):
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{path}\UserGpuPreferences") as key:
                winreg.SetValueEx(key, r"C:\Games\game.exe", 0, winreg.REG_SZ, "GpuPreference=1;")
        for path in (rf"{dead}\UserGpuPreferences", dead):
            _aged(path, 3)
        monkeypatch.setenv(TEST_KEYS_ENV, root)
        monkeypatch.setenv("PYTHONPATH", str(ROOT))
        pytester.makeini("[pytest]\n")
        pytester.makeconftest(CHILD_CONFTEST)
        pytester.makepyfile(test_runs="def test_one():\n    assert True\n")
        result = pytester.runpytest_subprocess(timeout=120)
        assert result.ret == 0, result.stdout.str() + result.stderr.str()
        assert not _key_there(dead), "the key a dead test left three days ago is still there"
        assert _key_there(rf"{live}\UserGpuPreferences"), "a key written today went: it may be a running test's"
        from tests.conftest import keys_root

        assert keys_root() == root
        monkeypatch.setenv(TEST_KEYS_ENV, r"Software\Microsoft")  # not the tests': theirs is where it always was
        assert keys_root() == TEST_KEYS
    finally:
        for path in (rf"{dead}\UserGpuPreferences", dead, rf"{live}\UserGpuPreferences", live, root):
            with contextlib.suppress(OSError):
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)

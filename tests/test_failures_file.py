"""The suite's own hooks (tests/conftest.py) on a real child pytest: what a run that dies keeps."""

from pathlib import Path

FAILURES_ENV = "LOCALCHAT_TEST_FAILURES"  # as tests/conftest.py names them; .gitignore holds the file's name
FAILURES_FILE = ".pytest-failures.log"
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

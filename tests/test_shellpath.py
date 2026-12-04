"""The macOS plan, M1.5в: AFO started from the Finder or its LaunchAgent has launchd's PATH, without Homebrew, nvm's
node or ~/.local/bin; the person's login shell gives its own. A real zsh with a home of the test's own."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

import psutil
import pytest

from common import shellpath
from common.paths import PROJECT_ROOT

ZSH = shutil.which("zsh")
LAUNCHD = "/usr/bin:/bin:/usr/sbin:/sbin"  # what launchd gives an app
pytestmark = pytest.mark.skipif(os.name == "nt" or ZSH is None, reason="a Mac's login shell")


def home_with(tmp_path, zshrc: str):
    (tmp_path / ".zprofile").write_text('export PATH="/afo-test/profile/bin:$PATH"\n', encoding="utf-8")
    (tmp_path / ".zshrc").write_text(zshrc, encoding="utf-8")
    return {"HOME": str(tmp_path), "PATH": LAUNCHD, "USER": os.environ.get("USER", "afo"), "SHELL": ZSH}


def gone(pid: int) -> bool:
    """The process ended (a zombie not yet reaped by launchd has ended too)."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            if psutil.Process(pid).status() == psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            return True
        time.sleep(0.05)
    return False


def test_the_login_shell_says_its_path(tmp_path):
    """.zprofile is a login shell's (Homebrew's `brew shellenv`), .zshrc an interactive one's (nvm): both are read;
    what an rc file prints itself is not taken for the PATH."""
    env = home_with(tmp_path, 'echo "hello from rc: /not/a/path"\nexport PATH="$PATH:/afo-test/rc bin"\n')
    found = shellpath.login_path(ZSH, env=env, timeout=30)
    assert found is not None and found[0] == "/afo-test/profile/bin" and found[-1] == "/afo-test/rc bin"
    assert {"/usr/bin", "/bin"} <= set(found) and "/not/a/path" not in " ".join(found)
    assert shellpath.merged(found, LAUNCHD).split(":")[0] == "/afo-test/profile/bin"
    assert shellpath.merged(["/opt/homebrew/bin", "/usr/bin"], LAUNCHD + ":/Applications/x") == (
        "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin:/Applications/x")  # fmt: skip


def test_a_shell_that_hangs_is_stopped_with_what_it_started(tmp_path):
    """An rc file that waits (for input, a network) - the PATH stays; the shell and its program are stopped."""
    env = home_with(tmp_path, f"sleep 60 &\necho $! > {tmp_path}/sleep.pid\nwait\n")
    started = time.monotonic()
    assert shellpath.login_path(ZSH, env=env, timeout=1) is None
    assert time.monotonic() - started < 10
    assert gone(int((tmp_path / "sleep.pid").read_text()))


def test_a_program_an_rc_file_leaves_running_does_not_hold_the_answer(tmp_path):
    """A background program of an rc file keeps the shell's output open after it has ended: the PATH is taken at its
    second mark, not at the end of the output - and the program is stopped."""
    env = home_with(tmp_path, f"sleep 60 &\necho $! > {tmp_path}/sleep.pid\n")
    started = time.monotonic()
    found = shellpath.login_path(ZSH, env=env, timeout=30)
    assert found is not None and found[0] == "/afo-test/profile/bin" and time.monotonic() - started < 10
    assert gone(int((tmp_path / "sleep.pid").read_text()))


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's start")
def test_a_mac_started_from_the_finder_gets_the_shells_path(tmp_path):
    """A real Python started with launchd's PATH: its PATH is the shell's after adopt(), and what it starts inherits
    it with the mark - the hub the window starts does not ask the shell again."""
    env = home_with(tmp_path, 'export PATH="$PATH:/afo-test/rc"\n')
    again = "from common import shellpath; print(shellpath.adopt())"
    script = ("import os, subprocess, sys\nfrom common import shellpath\nprint(shellpath.adopt())\n"
              f"print(os.environ['PATH'])\nprint(subprocess.run([sys.executable, '-c', {again!r}],"
              " capture_output=True, text=True).stdout)")  # fmt: skip
    out = subprocess.run([sys.executable, "-c", script], env=env, cwd=PROJECT_ROOT, capture_output=True, text=True,
                         timeout=60).stdout.split("\n")  # fmt: skip
    path = out[1].split(":")
    assert out[0] == "True" and out[2] == "False"
    assert path[0] == "/afo-test/profile/bin" and "/afo-test/rc" in path and set(LAUNCHD.split(":")) <= set(path)

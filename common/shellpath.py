"""A Mac's PATH as the person's shell has it (the macOS plan, M1.5в). AFO started from the Finder, the Dock or its
LaunchAgent gets launchd's PATH - /usr/bin:/bin:/usr/sbin:/sbin - without Homebrew (/opt/homebrew/bin: git, node),
nvm's node, ~/.local/bin (claude): what a project's checks, Claude Code and VS Code need was «not found», though the
Terminal finds it. And Apple's /usr/bin/git without the developer tools asks to install them in a window of the system.

At the start of the window and of the hub (once: the hub started by the window has it already) the person's login
shell is asked - interactive too: .zprofile (Homebrew's `brew shellenv`) is read by a login shell, .zshrc (nvm) by an
interactive one - to print its PATH between two marks; its folders go first, in its order, the ones it lacks after
them. The shell is not waited for long (TIMEOUT_S): an rc file that waits for input or a network is stopped with all
it started, and the PATH stays as it was.
"""

from __future__ import annotations

import contextlib
import logging
import os
import selectors
import signal
import subprocess
import sys
import time

log = logging.getLogger("common.shellpath")

MARK = "__AFO_LOGIN_PATH__"
TIMEOUT_S = 5.0
DONE_ENV = "LOCALCHAT_LOGIN_PATH"  # "done": this process, or the one that started it, has the shell's PATH


def login_shell() -> str | None:
    """The person's shell: $SHELL, else the one of their account; None - neither is a program."""
    for shell in (os.environ.get("SHELL"), _account_shell()):
        if shell and os.path.isabs(shell) and os.access(shell, os.X_OK):
            return shell
    return None


def _account_shell() -> str | None:
    import pwd  # not Windows': the window and the hub import this module there too

    try:
        return pwd.getpwuid(os.getuid()).pw_shell
    except KeyError:
        return None


def login_path(shell: str, *, env: dict[str, str] | None = None, timeout: float = TIMEOUT_S) -> list[str] | None:
    """The folders of the PATH `shell` has as a login, interactive shell; None - it did not say in `timeout`, or failed.
    `printenv` prints it: the same in zsh, bash and fish. The shell runs in a session of its own and is stopped with
    what it started as soon as it has said it - a background program of an rc file holds its output open."""
    command = f"echo {MARK}; /usr/bin/printenv PATH; echo {MARK}"
    try:
        process = subprocess.Popen([shell, "-l", "-i", "-c", command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, env=env, start_new_session=True)  # fmt: skip
    except OSError as exc:
        log.info("the login shell did not start (%s): %s", shell, exc)
        return None
    try:
        said = _read_until_marked(process, timeout)
    finally:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        process.stdout.close()
        process.wait()
    if said is None:
        log.info("the login shell said no PATH in %s s (%s)", timeout, shell)
        return None
    return [folder for folder in said.strip().split(os.pathsep) if folder]


def _read_until_marked(process: subprocess.Popen, timeout: float) -> str | None:
    deadline = time.monotonic() + timeout
    out = b""
    mark = MARK.encode()
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while out.count(mark) < 2:
            left = deadline - time.monotonic()
            if left <= 0 or not selector.select(left):
                return None
            chunk = os.read(process.stdout.fileno(), 65536)
            if not chunk:  # the shell ended without both marks: it failed
                return None
            out += chunk
    # an rc file may print before the command runs: what is between the last two marks is printenv's
    return out.rsplit(mark, 2)[-2].decode(errors="replace").replace("\r", "")


def merged(login: list[str], current: str) -> str:
    """The login shell's folders in its order, then the ones of `current` it lacks."""
    seen: list[str] = []
    for folder in (*login, *current.split(os.pathsep)):
        if folder and folder not in seen:
            seen.append(folder)
    return os.pathsep.join(seen)


def adopt() -> bool:
    """On a Mac: this process's PATH becomes its login shell's (the module's text); what it starts inherits it."""
    if sys.platform != "darwin" or os.environ.get(DONE_ENV) == "done":
        return False
    os.environ[DONE_ENV] = "done"  # asked once, even when the shell would not say
    shell = login_shell()
    login = login_path(shell) if shell else None
    if not login:
        return False
    before = os.environ.get("PATH", "")
    os.environ["PATH"] = merged(login, before)
    added = [f for f in login if f not in before.split(os.pathsep)]
    log.info("PATH of the login shell %s: %s folder(s) added %s", shell, len(added), added)
    return True

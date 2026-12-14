"""OpenAI's Codex program under the hub: the way to the person's ChatGPT subscription (2026-12-14, the user's word:
models of other companies' subscriptions in the chat, as OpenAI's; hub/gateway/chatgpt_provider.py makes models of it).

Codex - an app and a CLI of OpenAI's - signs in to ChatGPT by itself; the hub never sees the sign-in, nor asks for it.
`codex app-server` speaks JSON-RPC over stdin and stdout, a message a line: the hub asks (`ask`), Codex answers, says
what happens in a thread (`listen`) and asks in its turn - for the result of a tool the hub gave it.

Codex is an agent of its own, with a shell, a browser, the desktop, skills, plugins, MCP servers and hooks the person
set up for it. None of that is wanted here: a chat's model works with the hub's tools alone, under the chat's rights,
and a project only local models may see stays unseen (D10). So it starts with all of it off (`switches`), in an empty
folder, and its models are given to it without its own tools (`plain_catalog`). The person's own Codex is not touched:
the switches are this process's alone, its threads are kept nowhere.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from common import __version__

from .processes import stop_tree
from .secret_filter import clean

log = logging.getLogger("hub.codex")

CLI_ENV = "LOCALCHAT_CODEX"  # the CLI to run, when it is not where the hub looks
# what would make it bill an API key or ask another service instead of the subscription
NOT_PASSED = {"OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_ORGANIZATION", "OPENAI_PROJECT", "CODEX_API_KEY",
              "CODEX_ACCESS_TOKEN"}  # fmt: skip
ASK_S = 30.0  # a request of the hub's is answered at once: the model's work comes as notes
STOP_WAIT_S = 3.0  # with its input closed it leaves by itself
CATALOG_S = 30.0
STDERR_LINES = 20
# its own tools and instructions: none of them in a chat of the hub
OFF = (
    "apps", "plugins", "remote_plugin", "multi_agent", "multi_agent_v2", "skill_search", "tool_suggest", "shell_tool",
    "unified_exec", "view_image", "image_generation", "goals", "sleep_tool", "browser_use", "browser_use_external",
    "in_app_browser", "computer_use", "code_mode", "code_mode_host", "hooks", "workspace_dependencies",
    "shell_snapshot", "memories", "skill_mcp_dependency_install",
)  # fmt: skip
SETTINGS = {
    "model_provider": '"openai"',  # the person's config may name another service
    "web_search": '"disabled"',
    "include_apps_instructions": "false",
    "include_permissions_instructions": "false",
    "include_environment_context": "false",
    "include_collaboration_mode_instructions": "false",
    "skills.include_instructions": "false",
    "skills.bundled.enabled": "false",
    "project_doc_max_bytes": "0",  # no AGENTS.md of its folder
    "developer_instructions": '""',
    "notify": "[]",
    "model_verbosity": '"medium"',  # its models are told to be terse: an answer in a chat is as the API gives it
    "model_auto_compact_token_limit": "1000000000",  # the hub shortens a long chat itself (hub/fit.py)
}
# a model as the hub wants it: no tools of Codex's own (they would go past the chat's rights), and a tool's result whole
# - the hub has cut it already. Only what a model's row has is set: another version names it otherwise
PLAIN = {
    "tool_mode": None,
    "multi_agent_version": None,
    "apply_patch_tool_type": None,
    "experimental_supported_tools": [],
    "supports_search_tool": False,
    "truncation_policy": {"mode": "tokens", "limit": 10_000_000},
}


class CodexError(Exception):
    """Codex refused, failed or went away; its words, with nothing secret in them."""


def find_cli(environ: dict[str, str] | None = None) -> list[str] | None:
    """The command that runs the `codex` CLI: $LOCALCHAT_CODEX, the Codex app's own copy (the newest), then PATH and
    where npm and Homebrew put it. An npm shim is run through node directly, so no cmd.exe stands between."""
    env = os.environ if environ is None else environ
    if chosen := env.get(CLI_ENV, "").strip():
        return _runnable(Path(chosen))
    on_path = shutil.which("codex", path=env.get("PATH"))
    if sys.platform == "darwin":
        home = Path(env.get("HOME") or Path.home())
        candidates = [Path("/Applications/Codex.app/Contents/Resources/codex"),
                      home / "Applications" / "Codex.app" / "Contents" / "Resources" / "codex", on_path,
                      Path("/opt/homebrew/bin/codex"), Path("/usr/local/bin/codex")]  # fmt: skip
    else:
        home = Path(env.get("USERPROFILE") or Path.home())
        local = Path(env.get("LOCALAPPDATA") or home / "AppData" / "Local")
        appdata = Path(env.get("APPDATA") or home / "AppData" / "Roaming")
        candidates = [_newest(local / "OpenAI" / "Codex" / "bin"), on_path, appdata / "npm" / "codex.cmd"]
    for found in candidates:
        if found and (command := _runnable(Path(found))):
            return command
    return None


def _newest(root: Path) -> Path | None:
    """The Codex app keeps its CLI as bin/<build>/codex.exe and leaves the older builds there: the last one put."""
    found = []
    for path in root.glob("*/codex.exe") if root.is_dir() else ():
        with contextlib.suppress(OSError):  # an update takes the old one away right now
            found.append((path.stat().st_mtime, str(path)))
    return Path(max(found)[1]) if found else None


def _runnable(path: Path) -> list[str] | None:
    if not path.is_file():
        return None
    if path.suffix.lower() in (".cmd", ".bat"):
        script = path.parent / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
        node = shutil.which("node")
        if script.is_file() and node:
            return [node, str(script)]
    return [str(path)]


def child_env(environ: dict[str, str] | None = None) -> dict[str, str]:
    return {k: v for k, v in (os.environ if environ is None else environ).items() if k.upper() not in NOT_PASSED}


def switches(servers: list[str] | None = None, catalog: Path | None = None) -> list[str]:
    """The arguments that leave of Codex only its models: its tools, instructions and the person's MCP `servers` off,
    the models from `catalog`."""
    out = [*(f"features.{name}=false" for name in OFF), *(f"{key}={value}" for key, value in SETTINGS.items())]
    if servers:  # a table, not a dotted key: a server's name may have a dot or a space in it
        out.append("mcp_servers={" + ",".join(f"{json.dumps(name)}={{enabled=false}}" for name in servers) + "}")
    if catalog is not None:
        out.append(f"model_catalog_json={json.dumps(str(catalog))}")
    return [part for setting in out for part in ("-c", setting)]


def plain_catalog(raw: Any) -> dict[str, Any]:
    """Codex's models (`codex debug models`) without its own tools (PLAIN)."""
    models = raw.get("models") if isinstance(raw, dict) else None
    if not isinstance(models, list) or not models:
        raise CodexError("it names no models")
    return {**raw, "models": [{**m, **{k: v for k, v in PLAIN.items() if k in m}} for m in models
                              if isinstance(m, dict) and m.get("slug")]}  # fmt: skip


def write_catalog(command: list[str], folder: Path) -> tuple[Path, dict[str, dict[str, Any]]]:
    """Codex's models as it knows them now, plain, in a file for its `model_catalog_json` (blocking): the file and the
    models by name. The file is put in place whole: a Codex starting this moment reads the old one or the new one."""
    try:
        ran = subprocess.run([*command, "debug", "models"], capture_output=True, stdin=subprocess.DEVNULL, check=False,
                             timeout=CATALOG_S, cwd=folder, env=child_env(), creationflags=_flags())  # fmt: skip
        found = plain_catalog(json.loads(ran.stdout.decode("utf-8", "replace")))
    except subprocess.TimeoutExpired as exc:
        raise CodexError(f"its list of models did not come in {CATALOG_S:g} s") from exc
    except OSError as exc:
        raise CodexError(f"it did not start ({exc})") from exc
    except ValueError as exc:
        said = safe(ran.stderr.decode("utf-8", "replace"))
        raise CodexError(f"its list of models could not be read: {said}" if said
                         else "its list of models could not be read") from exc  # fmt: skip
    path = folder / "models.json"
    fresh = folder / f"models.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        fresh.write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
        os.replace(fresh, path)
    except OSError as exc:
        with contextlib.suppress(OSError):
            fresh.unlink()
        raise CodexError(f"its list of models was not written ({exc})") from exc
    return path, {m["slug"]: m for m in found["models"]}


_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_MAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def safe(text: str, limit: int = 300) -> str:
    """Codex's own words for a log or a person: one line, with no colours, no account's address, nothing secret."""
    line = clean(_MAIL.sub("…", " ".join(_ANSI.sub("", text).split())))
    return line if len(line) <= limit else line[: limit - 1] + "…"


def _flags() -> int:
    return subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


class AppServer:
    """One running `codex app-server`. Its pipes are read and written in threads of their own (the hub's loop does not
    wait on them); what comes is handed to the loop: an answer - to whoever asked, a thread's note or question - to the
    queue of whoever listens to that thread, the rest - to `on_note`. When it ends, everyone waiting hears it."""

    def __init__(self, command: list[str], folder: Path, on_note: Callable[[str, dict[str, Any]], None] | None = None):
        self._argv = command
        self._folder = folder
        self._on_note = on_note
        self._process: subprocess.Popen | None = None
        self._out: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()  # what goes to its stdin, in order
        self._waiting: dict[int, asyncio.Future] = {}
        self._threads: dict[str, asyncio.Queue] = {}
        self._said: deque[str] = deque(maxlen=STDERR_LINES)
        self._number = 0
        self._closing = self.ended = False
        self._starting: asyncio.Task | None = None

    async def ready(self) -> None:
        """Started and shaken hands with - once, whoever asks first. A caller stopped meanwhile does not stop it: the
        process has begun, and whoever holds the server closes it."""
        if self._starting is None:
            self._starting = asyncio.create_task(self._start())
        await asyncio.shield(self._starting)

    async def _start(self) -> None:
        loop = asyncio.get_running_loop()

        def launch() -> subprocess.Popen:
            return subprocess.Popen(self._argv, cwd=self._folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, env=child_env(), creationflags=_flags())  # fmt: skip

        try:
            self._process = process = await asyncio.to_thread(launch)
        except OSError as exc:
            self.ended = True
            raise CodexError(f"it did not start ({exc})") from exc

        def deliver(line: bytes | None) -> None:
            with contextlib.suppress(RuntimeError):  # the loop is gone: so is whoever waited
                loop.call_soon_threadsafe(self._heard, line)

        def read() -> None:
            with contextlib.suppress(OSError, ValueError), process.stdout:
                for line in process.stdout:
                    deliver(line)
            errors.join(1.0)  # its last words say why it ended
            deliver(None)

        def read_errors() -> None:
            with contextlib.suppress(OSError, ValueError), process.stderr:
                for line in process.stderr:
                    self._said.append(line.decode("utf-8", "replace"))

        def write() -> None:
            with contextlib.suppress(OSError, ValueError), process.stdin:  # closed: it leaves
                while (data := self._out.get()) is not None:
                    process.stdin.write(data)
                    process.stdin.flush()

        errors = threading.Thread(target=read_errors, name="codex-read_errors", daemon=True)
        errors.start()
        for work in (read, write):
            threading.Thread(target=work, name=f"codex-{work.__name__}", daemon=True).start()
        if self._closing:  # closed while it was starting
            self._out.put(None)
        await self.ask("initialize", {"clientInfo": {"name": "afo", "title": "AFO", "version": __version__},
                                      "capabilities": {"experimentalApi": True}})  # fmt: skip
        self._send({"method": "initialized", "params": {}})

    @property
    def alive(self) -> bool:
        return not self.ended and not self._closing

    def _send(self, message: dict[str, Any]) -> None:
        self._out.put(json.dumps(message, ensure_ascii=False).encode("utf-8", "replace") + b"\n")

    async def ask(self, method: str, params: dict[str, Any] | None = None, *, wait_s: float = ASK_S) -> dict[str, Any]:
        if self.ended:
            raise CodexError(self.end_words())
        self._number += 1
        number = self._number
        answer = self._waiting[number] = asyncio.get_running_loop().create_future()
        self._send({"method": method, "id": number, "params": params or {}})
        try:
            return await asyncio.wait_for(answer, wait_s)
        except TimeoutError as exc:
            raise CodexError(f"no answer in {wait_s:g} s ({method})") from exc
        finally:
            self._waiting.pop(number, None)

    def tell(self, method: str, params: dict[str, Any]) -> None:
        """A request whose answer nobody waits for."""
        self._number += 1
        self._send({"method": method, "id": self._number, "params": params})

    def answer(self, request: Any, result: dict[str, Any]) -> None:
        self._send({"id": request, "result": result})

    def refuse(self, request: Any, why: str) -> None:
        self._send({"id": request, "error": {"code": -32601, "message": why}})

    def listen(self, thread: str) -> asyncio.Queue:
        """What is said of this thread from now on: (method, params, request number or None); None - Codex ended."""
        found = self._threads[thread] = asyncio.Queue()
        if self.ended:
            found.put_nowait(None)
        return found

    def forget(self, thread: str) -> None:
        self._threads.pop(thread, None)

    def _heard(self, line: bytes | None) -> None:
        if line is None:
            self._ended()
            return
        try:
            message = json.loads(line)
        except ValueError:
            log.debug("codex said no JSON: %s", safe(line.decode("utf-8", "replace")))
            return
        if not isinstance(message, dict):
            return
        method, number = message.get("method"), message.get("id")
        if method is None:
            waiting = self._waiting.get(number)
            if waiting is not None and not waiting.done():
                if "error" in message:
                    error = message["error"] if isinstance(message["error"], dict) else {}
                    waiting.set_exception(CodexError(safe(str(error.get("message") or "it refused"))))
                else:
                    waiting.set_result(message.get("result") or {})
            return
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        listener = self._threads.get(str(params.get("threadId") or ""))
        if listener is not None:
            listener.put_nowait((method, params, number))
        elif number is not None:
            self.refuse(number, "not here")
        elif self._on_note is not None:
            self._on_note(method, params)

    def _ended(self) -> None:
        self.ended = True
        self._out.put(None)  # the writing thread leaves too
        if not self._closing:
            log.warning("codex ended by itself: %s", self.end_words())
        for waiting in self._waiting.values():
            if not waiting.done():
                waiting.set_exception(CodexError(self.end_words()))
        for listener in self._threads.values():
            listener.put_nowait(None)

    def end_words(self) -> str:
        said = safe(self._said[-1]) if self._said else ""
        return f"it ended: {said}" if said else "it ended"

    async def close(self) -> None:
        """Its input is closed at once: it ends by itself; one still there a little later is stopped."""
        self._closing = True
        self._out.put(None)
        if self._starting is not None and not self._starting.done():
            await asyncio.wait({self._starting}, timeout=STOP_WAIT_S)
        if self._starting is not None and self._starting.done() and not self._starting.cancelled():
            self._starting.exception()  # looked at: whoever waited has heard it
        if (process := self._process) is not None:
            await asyncio.to_thread(_leave, process)


def _leave(process: subprocess.Popen) -> None:
    try:
        process.wait(STOP_WAIT_S)
    except subprocess.TimeoutExpired:
        stop_tree(process.pid, STOP_WAIT_S)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(STOP_WAIT_S)

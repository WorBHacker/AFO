"""(76.1) The catalog of connections: checked ones, their versions pinned - what each is, its licence, its tools and
their classes, what it needs and whether that is here (`state`).

Built in: «Почта» (hub/mail.py: one mailbox by an app password - the decision В1 of stage 76: no sign-in to Google),
«Календарь по ссылке» (hub/calendar.py: the private iCal link, read only), «Поиск в сети» (hub/websearch.py),
«Telegram» (hub/telegram.py). Outside servers (MCP), their versions pinned, started by AFO itself: «Git»
(mcp-server-git, by uv - AFO's own, or the person's) and «Браузер» (@playwright/mcp, by Node.js 20 or newer - the
person's own: AFO has none). An outside server's reading tools are allowed as the catalog classes them; its writing
ones are turned off till the person turns them on (76.6).

(76.3, В4) The person's letters and calendar go to a cloud model only when they turn that on for the connection; a
chat may turn a connection off for itself (76.7)."""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

from common.i18n import N_, tr

from .db import utc_now

CLOUD_KEY = "connectors.cloud"  # settings: {connector: true} - a personal one a cloud model may read
NODE_LEAST = 20  # @playwright/mcp's «engines»
READING_CLASSES = ("read", "network")  # a catalog server's tools of these classes are on from the start (76.6)

CATALOG: tuple[dict[str, Any], ...] = (
    {"id": "mail", "kind": "builtin", "name": N_("Почта"),
     "about": N_("Письма вашего ящика: список, чтение, поиск по дате. Отправка — только у агента, с подтверждением."),
     "version": N_("встроено"), "licence": "AFO", "personal": True, "needs": "mail",
     "tools": {"mail_list": "read", "mail_read": "read"}},
    {"id": "calendar", "kind": "builtin", "name": N_("Календарь по ссылке"),
     "about": N_("События по закрытой ссылке iCal из Google, Outlook или iCloud — только чтение."),
     "version": N_("встроено"), "licence": "AFO", "personal": True, "needs": "calendar",
     "tools": {"calendar_events": "read"}},
    {"id": "web", "kind": "builtin", "name": N_("Поиск в сети"),
     "about": N_("Поиск через ваш SearXNG, Tavily или Brave: запрос уходит в сеть, каждый раз с вашего разрешения."),
     "version": N_("встроено"), "licence": "AFO", "personal": False, "needs": "web",
     "tools": {"web_search": "network"}},
    {"id": "telegram", "kind": "builtin", "name": N_("Telegram"),
     "about": N_("Ваш бот: вопросы и задачи с телефона, ответы и отчёты туда же."),
     "version": N_("встроено"), "licence": "AFO", "personal": True, "needs": "telegram", "tools": {}},
    {"id": "git", "kind": "mcp", "name": N_("Git"),
     "about": N_("История и изменения репозитория на этом компьютере: состояние, разница, журнал. Запись выключена."),
     "package": "mcp-server-git", "version": "2026.12.11", "licence": "MIT", "personal": False, "needs": "uv",
     "runner": "uv", "args": ["mcp-server-git@2026.12.11", "--repository", "{folder}"],
     "tools": {"git_status": "read", "git_diff_unstaged": "read", "git_diff_staged": "read", "git_diff": "read",
               "git_log": "read", "git_show": "read", "git_branch": "read", "git_add": "write",
               "git_commit": "write", "git_reset": "write", "git_create_branch": "write", "git_checkout": "write"}},
    {"id": "browser", "kind": "mcp", "name": N_("Браузер для агента"),
     "about": N_("Отдельный браузер без окна, со своим профилем: агент открывает сайты, читает и заполняет формы. "
                 "Отправка формы — каждый раз с вашего «да»; оплату и пароли вводите сами."),
     "package": "@playwright/mcp", "version": "0.0.87", "licence": "Apache-2.0", "personal": True, "needs": "node",
     "runner": "npx", "args": ["-y", "@playwright/mcp@0.0.87", "--headless", "--browser", "{browser}",
                               "--user-data-dir", "{profile}"],
     "tools": {"browser_navigate": "network", "browser_snapshot": "read", "browser_take_screenshot": "read",
               "browser_tabs": "read", "browser_click": "write", "browser_type": "write",
               "browser_fill_form": "write", "browser_press_key": "write", "browser_select_option": "write"}},
)  # fmt: skip
NEEDS = {
    "mail": N_("Нужен пароль приложения почты"),
    "calendar": N_("Нужна закрытая ссылка календаря"),
    "web": N_("Нужен поисковик: адрес SearXNG, ключ Tavily или Brave"),
    "telegram": N_("Нужен бот Telegram"),
    "uv": N_("Нужен uv: AFO скачивает его вместе с движками картинок, или поставьте uv сами"),
    "node": N_("Нужен Node.js 20 или новее — nodejs.org"),
    "edge": N_("Нужен браузер Microsoft Edge (на Mac — Edge или Chrome)"),
}


class ConnectorError(ValueError):
    """What is wrong, in the person's words."""


def get(connector_id: str) -> dict[str, Any] | None:
    return next((c for c in CATALOG if c["id"] == connector_id), None)


def tool_class(connector_id: str, tool: str) -> str:
    """(76.6) A catalog server's tool at the start: a reading one as the catalog classes it; a writing one - off till
    the person turns writing on (it is then asked as its class says); one the catalog does not name - off."""
    found = ((get(connector_id) or {}).get("tools") or {}).get(tool, "off")
    return found if found in READING_CLASSES else "off"


# ---------------------------------------------------------------- an outside server of the catalog: what runs it


def own_uv() -> tuple[str, dict[str, str]]:
    """AFO's own uv - fetched with the engines on PyTorch - and its folders (no setting of the person's is read); else
    the person's own uv on PATH, with theirs; ('', {}) - none."""
    from . import torch_engines as te

    base = te.home()
    if te.uv_exe(base).is_file():
        return str(te.uv_exe(base)), {k: v for k, v in te.uv_env(base).items() if k.startswith("UV_")}
    return shutil.which("uv") or "", {}


def missing_runner(entry: dict[str, Any]) -> list[str]:
    """What a catalog server needs to start that this computer has not: [] - nothing."""
    runner = entry.get("runner")
    if entry.get("id") == "browser" and browser_program() is None:
        return ["edge"]
    if runner == "uv":
        return [] if own_uv()[0] else ["uv"]
    if runner == "npx":
        return [] if node_version() >= NODE_LEAST and shutil.which("npx") else ["node"]
    return []


def browser_program() -> Path | None:
    """(78.1) The browser the agent's one drives and «Войти самому» opens: the system's Edge (a Mac's Edge or
    Chrome) - as the page check finds it."""
    from . import snapshot

    return snapshot.edge()


def browser_channel(program: Path | None) -> str:
    """Playwright's name of that browser."""
    return "chrome" if program is not None and "chrome" in program.name.lower() else "msedge"


def command_of(entry: dict[str, Any], folder: str = "", profile: str = "") -> list[str]:
    """The server's command, its version pinned: AFO's own uv runs a Python one (`uv tool run pkg@version`), Node.js's
    npx a JavaScript one, AFO's own Python one of its own (the tests' stand-in). (78.1) The browser's own profile -
    a folder in AFO's data, never the person's everyday one."""
    values = {"{folder}": folder, "{profile}": profile, "{browser}": browser_channel(browser_program())}
    args = []
    for arg in entry["args"]:
        for key, value in values.items():
            arg = arg.replace(key, value)
        args.append(arg)
    if entry["runner"] == "uv":
        return [own_uv()[0], "tool", "run", *args]
    if entry["runner"] == "npx":
        return [shutil.which("npx") or "npx", *args]
    return [sys.executable, *args]


def env_of(server: dict[str, Any]) -> dict[str, str]:
    """A catalog server's environment beside the system's safe one: AFO's own uv's folders, the entry's own."""
    entry = get(server.get("catalog") or "")
    if entry is None:
        return {}
    uv, env = own_uv() if entry.get("runner") == "uv" else ("", {})
    return {**(env if uv and server.get("command") == uv else {}), **entry.get("env", {})}


def open_profile(program: Path, profile: Path) -> Any:
    """(78.3) «Войти самому»: the browser's own profile in a window of its own, for the person to sign in to their
    sites; the agent's browser goes on with what it holds once the window is closed."""
    profile.mkdir(parents=True, exist_ok=True)
    argv = [str(program), f"--user-data-dir={profile}", "--no-first-run", "--new-window", "about:blank"]
    return subprocess.Popen(argv, creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))


def repository(folder: Path) -> bool:
    """A Git working tree: the folder or one above it holds .git."""
    try:
        folder = folder.resolve()
    except OSError:
        return False
    return folder.is_dir() and any((p / ".git").exists() for p in (folder, *folder.parents))


# ---------------------------------------------------------------- what is here


def node_version() -> int:
    """Node.js's major version on this computer's PATH; 0 - none."""
    node = shutil.which("node")
    if not node:
        return 0
    try:
        said = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout  # fmt: skip
    except OSError, subprocess.TimeoutExpired:
        return 0
    found = re.match(r"v?(\d+)", said.strip())
    return int(found.group(1)) if found else 0


def uv_program(own: Path | None) -> str:
    """AFO's own uv (torch engines' folder) if it is there, else the person's; '' - none."""
    if own is not None and own.is_file():
        return str(own)
    return shutil.which("uv") or ""


def cloud_allowed(conn: sqlite3.Connection) -> dict[str, bool]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (CLOUD_KEY,)).fetchone()
    found = json.loads(row[0]) if row else {}
    return {k: bool(v) for k, v in (found if isinstance(found, dict) else {}).items()}


def set_cloud(conn: sqlite3.Connection, connector_id: str, allowed: bool) -> dict[str, bool]:
    if get(connector_id) is None:
        raise ConnectorError(tr("нет такого подключения"))
    now = {**cloud_allowed(conn), connector_id: bool(allowed)}
    conn.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
                 " value = excluded.value, updated_at = excluded.updated_at",
                 (CLOUD_KEY, json.dumps(now), utc_now()))  # fmt: skip
    return now


def cloud_ok(conn: sqlite3.Connection, connector_id: str) -> bool:
    """A cloud model may use it: not a personal one, or the person turned it on for the cloud."""
    entry = get(connector_id)
    return entry is None or not entry["personal"] or cloud_allowed(conn).get(connector_id, False)


# ---------------------------------------------------------------- a chat's own


def chat_off(conn: sqlite3.Connection, conversation_id: str) -> set[str]:
    rows = conn.execute("SELECT connector FROM conversation_connectors WHERE conversation_id = ? AND enabled = 0",
                        (conversation_id,)).fetchall()  # fmt: skip
    return {r["connector"] for r in rows}


def set_chat(conn: sqlite3.Connection, conversation_id: str, connector: str, enabled: bool) -> set[str]:
    conn.execute("INSERT INTO conversation_connectors (conversation_id, connector, enabled) VALUES (?, ?, ?)"
                 " ON CONFLICT (conversation_id, connector) DO UPDATE SET enabled = excluded.enabled",
                 (conversation_id, connector, int(enabled)))  # fmt: skip
    return chat_off(conn, conversation_id)


def refusal(conn: sqlite3.Connection, conversation_id: str, connector: str, cloud: bool) -> str:
    """Why a chat's model may not use this connection now - '' when it may."""
    if connector in chat_off(conn, conversation_id):
        return "not done: the user turned this connection off for this chat"
    if cloud and not cloud_ok(conn, connector):
        return ("not done: this connection is closed to cloud models - the user's letters and calendar are read only "
                "by a local model, unless the user opens it for the cloud in Connections")  # fmt: skip
    return ""


def tool_connector(name: str) -> str:
    """The built-in connection a tool belongs to; '' - none."""
    return next((c["id"] for c in CATALOG if c["kind"] == "builtin" and name in c["tools"]), "")


# ---------------------------------------------------------------- the catalog as the window shows it


def shown(entry: dict[str, Any], *, ready: bool, connected: bool, missing: list[str], cloud: bool) -> dict[str, Any]:
    return {"id": entry["id"], "kind": entry["kind"], "name": tr(entry["name"]), "about": tr(entry["about"]),
            "version": tr(entry["version"]) if entry["kind"] == "builtin" else entry["version"],
            "package": entry.get("package", ""), "licence": entry["licence"], "personal": entry["personal"],
            "tools": [{"tool": t, "class": c} for t, c in entry["tools"].items()], "ready": ready,
            "connected": connected, "missing": [tr(NEEDS[m]) for m in missing], "cloud": cloud,
            "command": command_text(entry) if entry["kind"] == "mcp" else ""}  # fmt: skip


def command_text(entry: dict[str, Any]) -> str:
    """The server's command as the window shows it, whole: what runs it, its version pinned, its arguments."""
    head = {"uv": ["uv", "tool", "run"], "npx": ["npx"]}.get(entry["runner"], ["python"])
    return " ".join([*head, *entry["args"]])

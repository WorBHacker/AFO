"""The Qt Quick window: its controller against a fake hub client, its row builders, and the real QML loaded with
history and a streamed answer (no QML warnings allowed). Offscreen, software scene graph."""

import base64
import copy
import hashlib
import itertools
import json
import os
import shutil
import struct
import sys
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import ClassVar

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings, QSize, Qt, QUrl
from PySide6.QtGui import QGuiApplication as QApplication  # a QML window needs no widgets
from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface

from app import palette
from app.hub_client import HubError
from app.ui import commands, editor, install_view, project_rows, rows
from app.ui.controller import Controller
from app.ui.models import TREE_ROLES, RowModel
from app.ui.theme import Theme, qml_colour
from common.paths import data_paths
from tests.test_visual import PICTURE

QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software)

NOW = datetime.now(UTC)
MODELS = [
    {
        "id": "anthropic/claude-opus-5-5",
        "model_ref": "claude-opus-5-5",
        "name": "Claude Opus 5.5",
        "locality": "cloud",
        "prices": {"input": 4.0, "output": 20.0},
        "capabilities": {"context": 1_000_000},
    },
    {"id": "llama-swap/coder", "model_ref": "coder", "name": "Coder", "locality": "local", "prices": {}},
]
STATUS = {
    "gpu": {"name": "RTX", "vram_used_mib": 8192, "vram_total_mib": 16384, "util_pct": 5, "temp_c": 40},
    "memory": {"ram_used_gib": 30.0, "ram_total_gib": 64.0, "commit_used_gib": 40.0, "commit_limit_gib": 79.0},
    "local": {"reachable": True, "running": [{"model": "coder", "state": "ready"}]},
    "busy": [],
}
HISTORY = {
    "id": "c1",
    "title": "Первый",
    "busy": False,
    "messages": [
        {"id": 1, "role": "user", "model_id": None, "content": [{"type": "text", "text": "привет"}], "usage": None},
        {
            "id": 2,
            "role": "assistant",
            "model_id": "anthropic/claude-opus-5-5",
            "content": [
                {"type": "reasoning", "text": "подумать"},
                {"type": "text", "text": "**Привет!**\n\n```python\nprint(1)\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |"},
            ],
            "usage": {"output_tokens": 12, "cost_usd": 0.0003, "stats": {"tok_s": 30.0, "think_s": 2.5}},
        },
    ],
}
BUDGET = {
    "id": 1,
    "scope": "total",
    "scope_ref": "",
    "period": "month",
    "soft_usd": 5.0,
    "hard_usd": 10.0,
    "hard_action": "ask",
    "spent_usd": 1.25,
    "state": "ok",
}
REACHED = {
    "id": 1,
    "scope": "total",
    "scope_ref": "",
    "period": "month",
    "soft_usd": 5.0,
    "hard_usd": 10.0,
    "hard_action": "ask",
    "spent_usd": 10.4,
    "state": "hard",
}
PROJECT = {"id": "p1", "name": "LocalChat", "path": "D:/Code/LocalChat", "exists": True}
TREE = {
    "": [
        {"name": "src", "path": "src", "dir": True, "size": 0},
        {"name": "logo.png", "path": "logo.png", "dir": False, "size": 2048},
        {"name": "README.md", "path": "README.md", "dir": False, "size": 12},
    ],
    "src": [
        {"name": "deep", "path": "src/deep", "dir": True, "size": 0},
        {"name": "app.py", "path": "src/app.py", "dir": False, "size": 26},
    ],
    "src/deep": [{"name": "x.txt", "path": "src/deep/x.txt", "dir": False, "size": 1}],
}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


FILES = {"src/app.py": "print('hi')\nprint('new')\n", "README.md": "# Проект\n", "src/deep/x.txt": "x"}
FEED = [
    {"id": 9, "ts": "2026-10-27T01:05:00.000Z", "type": "port.opened", "project_id": "p1",
     "payload": {"project_id": "p1", "port": 8000, "pid": 10, "name": "python.exe", "args": "-m http.server 8000"}},
    {"id": 8, "ts": "2026-10-27T01:04:00.000Z", "type": "chat.message", "project_id": None, "payload": {}},
    {"id": 7, "ts": "2026-10-27T01:03:00.000Z", "type": "git.head", "project_id": "p1",
     "payload": {"project_id": "p1", "kind": "commit", "branch": "main", "sha": "abc1234", "subject": "fix",
                 "author": "Test"}},
    {"id": 6, "ts": "2026-10-27T01:02:00.000Z", "type": "chat.done", "project_id": None,
     "payload": {"conversation_id": "c1", "usage": {"output_tokens": 1200}, "cost_usd": 0.0123}},
    {"id": 5, "ts": "2026-10-20T10:00:00.000Z", "type": "terminal.exited", "project_id": "p1",
     "payload": {"terminal_id": "t1", "exit_code": 2, "title": "npm test", "stopped": False}},
]  # fmt: skip
TOOL_HISTORY = {
    "id": "ct",
    "title": "Про проект",
    "busy": False,
    "projects": ["p1"],
    "messages": [
        {"id": 11, "role": "user", "model_id": None, "content": [{"type": "text", "text": "что в README?"}],
         "usage": None},
        {"id": 111, "role": "system", "model_id": None, "usage": None, "content": [
            {"type": "context", "key": "header", "text": "[LocalChat context]"},
            {"type": "context", "key": "map", "text": "Projects on this computer:\n- LocalChat", "digest": "a"},
            {"type": "context", "key": "project:p1", "project": "LocalChat", "cloud_ok": False, "digest": "b",
             "text": '<project name="LocalChat">\nStack: Python\n</project>'},
            {"type": "context", "key": "live:p1", "project": "LocalChat", "cloud_ok": False,
             "text": "<live_state>git: branch main</live_state>"},
            {"type": "context", "key": "tools", "text": "Attached projects: LocalChat."},
        ]},
        {"id": 12, "role": "assistant", "model_id": "llama-swap/coder", "usage": None, "content": [
            {"type": "text", "text": "Смотрю."},
            {"type": "tool_call", "id": "c1", "name": "read_file",
             "input": {"project": "LocalChat", "path": "README.md"}},
            {"type": "tool_call", "id": "c2", "name": "search_code", "input": {"project": "LocalChat", "query": "x"}},
        ]},
        {"id": 13, "role": "tool", "model_id": None, "usage": None, "content": [
            {"type": "tool_result", "id": "c1", "name": "read_file", "output": "README.md (lines 1-1 of 1)\n1| # Hi"},
            {"type": "tool_result", "id": "c2", "name": "search_code", "output": "no project 'x'", "error": True},
        ]},
        {"id": 14, "role": "assistant", "model_id": "llama-swap/coder", "usage": None,
         "content": [{"type": "text", "text": "В README заголовок Hi."}]},
    ],
}  # fmt: skip
TERMINAL = {
    "id": "t1", "project_id": "p1", "title": "powershell", "command": "powershell.exe -NoLogo",
    "cwd": "D:\\Code\\LocalChat", "cols": 120, "rows": 30, "pid": 500, "status": "running", "exit_code": None,
    "created_by": "app", "created_at": "2026-10-27T00:00:00.000Z", "ended_at": None, "log_bytes": 10,
    "log_deleted": False,
}  # fmt: skip
TAIL = "PS D:\\Code> "
PROCESSES = {
    "p1": [
        {"pid": 10, "ppid": 1, "name": "python.exe", "exe": "C:\\py\\python.exe", "cwd": "",
         "cmdline": "C:\\py\\python.exe -m http.server 8000", "started_at": "2026-10-27T00:00:00Z", "cpu": 1.5,
         "memory_mb": 30, "ports": [8000], "hub": False, "depth": 0},
        {"pid": 11, "ppid": 10, "name": "node.exe", "exe": "C:\\node\\node.exe", "cwd": "web",
         "cmdline": '"C:\\node\\node.exe" vite', "started_at": "2026-10-27T00:00:01Z", "cpu": 0.0,
         "memory_mb": 2048, "ports": [5173, 8000], "hub": False, "depth": 1},
        {"pid": 99, "ppid": 1, "name": "python.exe", "exe": "C:\\py\\python.exe", "cwd": "",
         "cmdline": "C:\\py\\python.exe -m hub", "started_at": "2026-10-27T00:00:02Z", "cpu": 0.2,
         "memory_mb": 80, "ports": [8765], "hub": True, "depth": 0},
    ]
}  # fmt: skip
GIT = {
    "repo": True,
    "branch": "main",
    "ahead": 1,
    "behind": 0,
    "changes": [
        {"path": "src/app.py", "index": " ", "worktree": "M"},
        {"path": "notes.txt", "index": "?", "worktree": "?"},
        {"path": "old.py", "index": "D", "worktree": " "},
    ],
    "log": [{"sha": "abc1234", "author": "Test", "when": "2 hours ago", "subject": "first"}],
}


STATS = {"model_id": "llama-swap/coder", "requests": 56, "errors": 14, "error_rate": 0.2, "tok_s": 102.1,
         "ttft_s": 0.49, "answer_s": 1.65, "cost_usd": 0.0, "estimate_usd": 0.0, "runs": 3, "runs_done": 2}  # fmt: skip

AGENT = {
    "id": "a1",
    "name": "Ревьюер",
    "version": 3,
    "instructions": "Читай код и говори, что не так.",
    "model_id": "llama-swap/coder",
    "tools": ["read_file"],
    "mode": "read_only",
    "project_ids": ["p1"],
    "max_steps": 20,
    "max_minutes": 15,
    "budget_usd": None,
}
RUN = {
    "id": "r1",
    "conversation_id": "r1",
    "profile_name": "Ревьюер",
    "task": "Проверь   hub/chat.py",
    "status": "running",
    "shown_status": "waiting",
    "detail": None,
    "steps": 3,
    "cost_usd": 0,
    "created_at": "2026-10-27T06:00:00.000Z",
}

CHANGE = {
    "id": 3,
    "created_at": "2026-10-27T04:00:00.000Z",
    "project_id": "p1",
    "path": "src/app.py",
    "before_hash": "aa",
    "after_hash": "bb",
    "tool": "edit_file",
    "conversation_id": "c1",
    "approval_id": "ap0",
    "reverted_at": None,
    "chat": "Первый",
}

PROGRAMS = [
    {"id": "p7z", "name": "7-Zip", "publisher": "Igor Pavlov", "version": "26.02", "kind": "desktop",
     "exe": "C:\\Program Files\\7-Zip\\7zFM.exe", "folder": "C:\\Program Files\\7-Zip", "aumid": "",
     "decision": "allow", "decided_at": "2026-10-27T15:00:00Z", "first_seen": "2026-10-27T14:00:00Z",
     "removed": False, "fresh": False},
    {"id": "pnp", "name": "Блокнот", "publisher": "Microsoft Corporation", "version": "11.2607", "kind": "store",
     "exe": "", "folder": "C:\\Program Files\\WindowsApps\\Notepad", "aumid": "Notepad!App", "decision": None,
     "decided_at": None, "first_seen": "2026-10-27T14:00:00Z", "removed": False, "fresh": False},
    {"id": "ptg", "name": "Telegram", "publisher": "", "version": "", "kind": "desktop", "exe": "C:\\T\\Telegram.exe",
     "folder": "C:\\T", "aumid": "", "decision": None, "decided_at": None, "first_seen": "2026-10-27T16:00:00Z",
     "removed": False, "fresh": True},
    {"id": "pgo", "name": "Старая", "publisher": "", "version": "", "kind": "desktop", "exe": "C:\\Old\\old.exe",
     "folder": "C:\\Old", "aumid": "", "decision": None, "decided_at": None, "first_seen": "2026-10-20T10:00:00Z",
     "removed": True, "fresh": False},  # gone and never decided: not shown
]  # fmt: skip
APPROVAL = {
    "id": "ap1",
    "created_at": "2026-10-27T01:02:03.000Z",
    "conversation_id": "c1",
    "project_id": "p1",
    "client": "hub-claude-code",
    "tool": "Edit",
    "kind": "write",
    "destructive": False,
    "status": "pending",
    "input": {"file_path": "D:\\Code\\LocalChat\\hub\\chat.py", "old_string": "a", "new_string": "b"},
    "preview": {
        "kind": "diff",
        "note": "D:\\Code\\LocalChat\\hub\\chat.py",
        "text": "--- a/hub/chat.py\n+++ b/hub/chat.py\n@@ -1,2 +1,2 @@\n x = 1\n-a\n+b\n",
    },
}


PARTED_HUNKS = [{"index": i, "header": f"@@ -{n},4 +{n},4 @@", "text": f" # {n}\n-x = 1\n+x = 2\n # {n + 2}\n"}
                for i, n in enumerate((1, 17, 37))]  # fmt: skip
PARTED = {
    "kind": "diff",
    "note": "conf.py",
    "hunks": PARTED_HUNKS,
    "text": "--- a/conf.py\n+++ b/conf.py\n" + "".join(f"{h['header']}\n{h['text']}" for h in PARTED_HUNKS),
}


LLAMA = [
    {"id": "coder", "name": "Coder", "engine": "strata", "editable": False, "ttl": 0,
     "profile": "C:/Strata/launch/coder.json"},
    {"id": "big", "name": "Big", "engine": "llama.cpp", "editable": True, "ttl": 0, "file": "F:/big.gguf",
     "mmproj": "", "mmproj_on_gpu": True, "context": 32768, "gpu_layers": "all", "flash_attn": "on",
     "cache_type": "q8_0", "parallel": 1,
     "info": {"layers": 64, "kv_layers": 16, "kv_heads": 4, "key_length": 256, "value_length": 256,
              "size_bytes": 12 * 1024**3}},
]  # fmt: skip
AUTO_RUN = {**RUN, "id": "auto1", "conversation_id": "auto1", "kind": "autonomous", "goal": "Посчитать строки",
            "status": "running", "shown_status": "running", "model_id": "llama-swap/coder", "report": None,
            "steps": 4, "cost_usd": 0}  # fmt: skip
AUTO_PLAN = {"goal": "Посчитать строки", "done_when": "число названо", "autonomy": "plan", "report": None,
             "paused": False, "plans": [{"version": 2, "reason": "сбивался", "approved": "user", "steps": [
                 {"n": 1, "title": "Прочитать", "check": "файл прочитан", "status": "done", "attempts": 0,
                  "note": "прочитан · проверка: 9 строк",
                  "files": [{"path": "README.md", "status": "changed", "added": 1, "removed": 0}],
                  "mismatch": "условие «не трогать: README.md» — изменён README.md"},
                 {"n": 2, "title": "Посчитать", "check": "дважды", "status": "running", "attempts": 1, "note": ""}]}],
             "questions": [{"id": "q1", "question": "Считать пустые?", "status": "pending"}]}  # fmt: skip
PRESETS = {
    "precise": {"temperature": 0.2, "top_p": 0.9, "top_k": 20},
    "creative": {"temperature": 1.0, "top_p": 0.98, "top_k": 100},
}


class FakeClient:
    token = "t"
    base_url = "http://127.0.0.1:8765"
    events_url = "ws://127.0.0.1:1/v1/events"
    unkept = ""  # why the hub's store of secrets keeps nothing past a restart (ВО48); "" - it keeps

    def __init__(self):
        self.sent = []
        self.cancelled = []
        self.deleted = []
        self.over_budget = None
        self.renamed = []
        self.saved_budgets = []
        self.deleted_budgets = []
        self.secret_calls = []
        self.key = False
        self.password = None  # the connections' (D13)
        self.started = {"login": False, "llama_swap": True, "llama_swap_found": True, "llama_swap_script": "x.cmd"}
        self.languages = []  # what the window told the hub (10.5)
        self.release_state = {
            "current": "0.1.0",
            "latest": "",
            "newer": False,
            "size": 0,
            "url": "",
            "notes": "",
            "published": "",
            "auto": True,
            "installed": True,
            "checked": "",
            "error": "",
            "job": {"status": "idle"},
        }  # AFO's own updates (10.4d)
        self.release_calls = []
        self.ticket = ""
        self.chosen = []
        self.project_list = [dict(PROJECT)]
        self.tree_data = copy.deepcopy(TREE)
        self.files = dict(FILES)
        self.tree_calls = []  # a folder's path for GET …/tree, a tuple of them for GET …/trees
        self.old_hub = False
        self.stopped = []
        self.term_list = [dict(TERMINAL)]
        self.term_text = TAIL  # all a terminal printed; the hub's memory keeps the last `term_kept` characters of it
        self.term_kept = 1_000_000
        self.output_asked = []  # `since` of each read of a terminal's output
        self.inputs = []
        self.resized = []
        self.term_stopped = []
        self.term_removed = []
        self.file_calls = []
        self.saves = []  # the editor's saves: (pid, path, text, encoding, base)
        self.unsaved = []  # what the editor told the hub it holds unsaved, each time (14.2c)
        self.updates = []
        self.searches = []
        self.symbol_calls = []
        self.log = []
        self.histories = {"ct": TOOL_HISTORY}
        self.chat_list = None  # the chats the hub lists, in its order (none: the two usual ones)
        self.created = 0  # the chats made
        self.own_ids = False  # each chat made has an id of its own ("c2", "c3"…); else every one is "c2"
        self.making = None  # a threading.Event: the making of a chat waits for it (a hub that takes its time)
        self.read = []  # each read of a chat's history, by the chat
        self.slow = None  # a threading.Event: a chat's history, once read, is held back until it is set
        self.map_by_default = ["p1"]  # a chat's map with no ticks: its own projects and those linked to them
        self.note_list = []
        self.link_list = []
        self.card_state = {"confirmed": None, "draft": None, "versions": [], "missing": [], "drafting": False}
        self.pending = [dict(APPROVAL)]
        self.change_list = [dict(CHANGE)]
        self.rule_list = [{"id": 7, "project_id": "p1", "grant_key": "edit_file", "created_by": "app"}]
        self.stale = True  # the changed file was edited since: an undo needs force
        self.agent_list = [dict(AGENT)]
        self.advice_calls = []
        self.run_list = [dict(RUN)]
        self.program_list = [dict(p) for p in PROGRAMS]
        self.program_offer = None
        self.program_calls = []
        self.answers = []
        self.claude_terminals = []
        self.model_saved = {}  # model id -> [settings of each version]
        self.exported = {}
        self.auto_calls = []
        self.scheduled = []
        self.mailbox = None
        self.mail_calls = []
        self.keys = []
        self.key_calls = []
        self.sandboxed = []
        self.task_sandboxes = []  # a coordinator's tasks' sandboxes (16.2)
        self.boards = {}  # a coordinator's run -> its tasks (16.4)
        self.sandbox_calls = []
        self.schedule_calls = []
        self.install_calls = []
        self.install_jobs_list = []
        self.not_for_work = {}  # (62) a repository, picture set or part -> its licence: refused as the hub does
        self.part_calls = []  # (62) «Скачать» of a part of «Улучшить ролик» or of sound: (kind, part, licence_ok)
        self.visual_calls = []  # «Нарисовать» (29.5)
        self.visual_jobs_list = []
        self.visual_files_asked = []  # the jobs whose picture was asked for, each time
        self.visual_gone = set()  # the jobs whose file is not on the disk any more: 404
        self.visual_rungs = {}  # the rung each model came out on here (29.4б)
        self.visual_owns = {}  # each model's own settings (portion 5)
        self.visual_videos = []  # the video models (29.8)
        self.film_calls = []  # «Режиссёр» (50.9)
        self.films_list = []
        self.sound_calls = []  # a film's added sound (53.6): the engine's parts
        self.piece_list = []  # the Studio's «Аудио» (portion 5): its pieces, the newest first
        self.sound_state = {
            "engine": {"tag": "v0.9.5", "build": "cuda-13", "ready": False},
            "parts": [{"id": part, "name": name, "about": about, "size": size, "licence": "Apache-2.0",
                       "state": "missing", "got": 0, "total": size, "error": ""}
                      for part, name, about, size in (
                          ("voice", "Голос диктора", "Qwen3-TTS 1.7B: девять голосов", 2817055200),
                          ("music", "Музыка", "ACE-Step 1.5 turbo: музыка без слов по описанию", 6185468096),
                          ("effects", "Звуки сцен", "MOSS-SoundEffect v2: звук сцены по описанию", 4001175520),
                          ("listener", "Слушатель", "CED small: узнаёт, что слышно в звуке сцены", 86607904))],
            "voices": [{"id": "ryan", "name": "Райан — мужской"}, {"id": "serena", "name": "Серена — женский"}],
        }  # fmt: skip
        self.enhance_calls = []  # «Улучшить ролик» (54.6): its parts
        self.frame_calls, self.frame = [], PICTURE  # (56) the frames asked to click the object on
        self.enhance_state = {"parts": [
            {"id": "smooth", "name": "Плавность", "about": "RIFE 4.26: 60 кадров в секунду и замедление в 2 и 4 раза",
             "size": 33555661, "state": "ready", "why": ""},
            {"id": "sharp", "name": "Быстрое увеличение", "about": "Real-ESRGAN: ролик вдвое больше — кадр за кадром",
             "size": 45474481, "state": "missing", "why": ""},
            {"id": "detail", "name": "Увеличение с дорисовкой", "about": "RelayVSR: вдвое больше, с новыми деталями",
             "size": 5703420209, "state": "unavailable",
             "why": "нужна видеокарта NVIDIA от 16 ГБ, здесь — 12 ГБ"}]}  # fmt: skip
        for part in self.enhance_state["parts"]:
            part |= {"licence": "MIT", "got": 0, "total": part["size"], "error": ""}
        self.found = {"job": {"status": "idle"}, "at": "", "models": []}  # the models on the drives (15.1)
        self.tune_status = {"job": {"status": "idle", "queue": []}, "results": {}, "auto": True}  # 15.2
        self.tune_calls = []
        self.llama_spec = {"type": "", "draft": ""}  # guessing ahead in «big»'s command (42.6)
        self.llama_big = {}  # «big» otherwise: a Mixture-of-Experts model, its experts where (44.5)
        self.setup = {
            "needed": False,
            "answering": True,
            "engine": {},
            "cards": [],
            "builds": {},
            "job": {"status": "idle"},
        }
        self.build_info = {  # the llama.cpp build running against the checked one (12а): older here
            "current": "b11800",
            "build": "cuda-13",
            "checked": "b11899",
            "latest": "b11946",
            "state": "older",
            "newer": True,
            "newest_newer": True,
            "server": "x",
        }
        self.quiet = {"enabled": True, "from": "23:00", "to": "08:00"}
        self.memory_calls = []
        self.access = {
            "folders": [{"path": "D:/Reports", "write": False}],
            "domains": ["pypi.org"],
            "default_domains": ["docs.python.org", "pypi.org"],
        }
        self.access_calls = []
        self.mcp = [
            {
                "name": "broken",
                "transport": "stdio",
                "target": "nope --stdio",
                "enabled": True,
                "state": "error",
                "detail": "FileNotFoundError: nope",
                "env": [],
                "tools": [],
            }
        ]
        self.mcp_calls = []
        self.fact_list = [
            {
                "id": 1,
                "text": "Отчёты — в Markdown",
                "about": "отчёты",
                "source": "run:auto1",
                "personal": False,
                "cloud_ok": True,
                "created_at": "2026-10-27T20:00:00Z",
            },
            {
                "id": 2,
                "text": "Почта ivan@mail.ru",
                "about": "",
                "source": "user",
                "personal": True,
                "cloud_ok": False,
                "created_at": "2026-10-27T21:00:00Z",
            },
        ]
        self.skill_list = [
            {
                "id": 1,
                "name": "Подсчёт строк",
                "goal": "Посчитать строки",
                "uses": 2,
                "steps": [{"title": "Прочитать", "check": ""}, {"title": "Посчитать", "check": ""}],
                "created_at": "2026-10-27T22:00:00Z",
            }
        ]
        self.imported = []
        self.model_calls = []
        self.settings_calls = []

    def models(self):
        return MODELS

    # --- the models' settings (stage 8) ---

    def _model_info(self, model_id):
        versions = self.model_saved.get(model_id, [])
        accepts = [] if not model_id else ["max_tokens", "stop"] if model_id.startswith("anthropic/") else [
            "max_tokens", "min_p", "repeat_penalty", "stop", "temperature", "thinking", "top_k", "top_p"]  # fmt: skip
        return {"model_id": model_id, "model": next((m for m in MODELS if m["id"] == model_id), None),
                "version": len(versions), "settings": versions[-1] if versions else {},
                "history": [{"version": n + 1, "settings": v, "created_at": "2026-10-27T18:00:00.000Z", "by": "app"}
                            for n, v in reversed(list(enumerate(versions)))],
                "accepts": accepts, "presets": PRESETS}  # fmt: skip

    def model_settings(self, model_id):
        self.model_calls.append(("read", model_id))
        return self._model_info(model_id)

    def save_model_settings(self, model_id, settings):
        self.model_calls.append(("save", model_id, settings))
        if settings.get("params", {}).get("temperature", 0) > 2:
            raise HubError("температура: от 0 до 2")
        self.model_saved.setdefault(model_id, []).append(settings)
        return self._model_info(model_id)

    def revert_model_settings(self, model_id, version):
        self.model_calls.append(("revert", model_id, version))
        self.model_saved[model_id].append(self.model_saved[model_id][version - 1])
        return self._model_info(model_id)

    def tune_state(self):
        return json.loads(json.dumps(self.tune_status))

    def tune(self, model_id):
        self.tune_calls.append(("tune", model_id))
        self.tune_status["job"] = {"status": "measuring", "model_id": model_id, "done": 0, "total": 12, "queue": []}
        return self.tune_state()

    def tune_all(self):
        self.tune_calls.append(("all",))
        return self.tune_state()

    def tune_cancel(self):
        self.tune_calls.append(("cancel",))
        self.tune_status["job"] = {"status": "idle", "queue": []}
        return self.tune_state()

    def set_tune_auto(self, on):
        self.tune_calls.append(("auto", on))
        self.tune_status["auto"] = on
        return self.tune_state()

    llama_reserve = 1.0  # the video memory a model may not count on, as the hub says it (38.3)

    llama_extra: ClassVar[list] = []  # models of the config beside LLAMA (45.1в: one of AFO's own Strata)
    strata_answer: ClassVar[dict] = {"ready": False, "models": []}  # GET /v1/install/strata (45.2г)

    def llama_models(self):
        big = {"spec": dict(self.llama_spec), **self.llama_big}
        models = [{**m, **big} if m["id"] == "big" else dict(m) for m in [*LLAMA, *self.llama_extra]]
        return {"models": models, "vram_total_mib": 16384, "vram_reserve_gib": self.llama_reserve,
                "backups": []}  # fmt: skip

    def speed_up(self, model_id):
        self.tune_calls.append(("speedup", model_id))
        return {"model_id": model_id, "drafting": {}}

    def speedup_state(self):
        return {"drafting": {}}

    def change_llama_model(self, model_id, changes):
        self.model_calls.append(("launch", model_id, changes))
        LLAMA_DONE = [{**m, **changes} if m["id"] == model_id else m for m in LLAMA]
        return {"changed": True, "verified": True, "backup": "config.yaml.bak-2026-10-27-230000",
                "models": LLAMA_DONE}  # fmt: skip

    def trial_llama_model(self, model_id):
        self.model_calls.append(("trial", model_id))
        return {"ok": False, "error": "llama-swap: upstream command exited", "restored": "config.yaml.bak-1"}

    def memory_facts(self, query=""):
        return [f for f in self.fact_list if query.lower() in f["text"].lower()]

    def add_fact(self, text, about="", personal=False):
        self.memory_calls.append(("add", text, personal))
        return {"id": 9}

    def change_fact(self, fact_id, **changes):
        self.memory_calls.append(("change", fact_id, changes))
        return {"id": fact_id}

    def delete_fact(self, fact_id):
        self.memory_calls.append(("delete", fact_id))

    def skills(self, query=""):
        return self.skill_list

    def add_skill(self, run_id, name=""):
        self.memory_calls.append(("skill", run_id, name))
        return {"id": 1, "name": name}

    def delete_skill(self, skill_id):
        self.memory_calls.append(("delete skill", skill_id))

    def agent_access(self):
        return dict(self.access)

    def set_agent_access(self, **changes):
        self.access_calls.append(changes)
        self.access = {**self.access, **changes}
        return dict(self.access)

    def support_check(self):
        self.install_calls.append(("check",))
        return {
            "lines": [
                {"id": "hub", "title": "Хаб", "ok": True, "text": "работает", "advice": ""},
                {
                    "id": "disk-F",
                    "title": "Диск F:",
                    "ok": None,
                    "text": "жёсткий диск",
                    "advice": "Модели на жёстком диске загружаются в разы медленнее.",
                },
            ]
        }

    def support_report(self):
        self.install_calls.append(("report",))
        return {"path": "C:/data/reports/afo-report.zip", "folder": "", **self.support_check()}

    def setup_state(self):
        return dict(self.setup)

    def setup_models(self):
        best = {"quant": "Q8_0", "size": 8_030_000_000, "verdict": "gpu", "words": "помещается в видеопамять — быстро"}
        return {
            "models": {
                "chat": {
                    "name": "Gemma 4 E4B",
                    "repo": "ggml-org/gemma-4-E4B-it-GGUF",
                    "recommended": best,
                    "installed": [],
                },
                "code": {
                    "name": "Qwen2.5 Coder 7B",
                    "repo": "Qwen/Qwen2.5-Coder-7B-Instruct-GGUF",
                    "recommended": {**best, "size": 8_100_000_000},
                    "installed": ["x"],
                },
                "vision": None,
                "image": {
                    "name": "FLUX.2 [klein] 4B",
                    "repo": "pictures:flux2-klein-4b",
                    "recommended": {"quant": "", "size": 4_930_000_000, "verdict": "gpu", "words": "быстро"},
                    "installed": [],
                },
            }
        }

    def install_pictures(self):
        return {
            "models": [
                {
                    "id": "sdxs-512",
                    "name": "SDXS 512",
                    "purposes": ["image"],
                    "purpose_words": ["Рисовать"],
                    "tier": "light",
                    "license": "openrail++",
                    "about": {"ru": "Самая лёгкая"},
                    "size": 690_000_000,
                    "verdict": "fast",
                    "words": "быстро",
                    "recommended": False,
                    "installed": ["sdxs-512"],
                },
                {
                    "id": "z-image-turbo",
                    "name": "Z-Image-Turbo",
                    "purposes": ["image"],
                    "purpose_words": ["Рисовать"],
                    "tier": "quality",
                    "license": "apache-2.0",
                    "about": {"ru": "Качественнее"},
                    "size": 6_250_000_000,
                    "verdict": "slow",
                    "words": "медленно — минуты на картинку",
                    "recommended": False,
                    "installed": [],
                },
            ],
            "machine": {"build": "cuda12", "pictures": "main"},
        }

    def visual_models(self):
        models = [{"model_id": "flux2-klein-4b", "name": "FLUX.2 [klein] 4B", "tier": "main", "size": 1024,
                   "steps": 4, "cfg": 1.0},
                  {"model_id": "z-image-turbo", "name": "Z-Image-Turbo", "tier": "quality", "size": 1024,
                   "steps": 8, "cfg": 1.0}]  # fmt: skip
        return {"models": [{"pixels": 0, "instead": "", **m, **self.visual_rungs.get(m["model_id"], {}),
                            "own": dict(self.visual_owns.get(m["model_id"]) or {})} for m in models],
                "default": "flux2-klein-4b", "videos": self.visual_videos}  # fmt: skip

    def visual_own(self, model_id, values):
        self.visual_calls.append(("own", model_id, values))
        kept = {k: v for k, v in (values or {}).items() if v not in (None, "")}
        self.visual_owns[model_id] = kept
        return {"own": kept}

    def visual_video(self, spec):
        self.visual_calls.append(("video", spec))
        job = {"id": f"v{len(self.visual_calls)}", "kind": "video", "prompt": spec["prompt"], "model_id": spec["model"],
               "status": "queued", "width": 832, "height": 480, "frames": 49, "fps": 24, "seed": 7, "error": "",
               "seconds": None, "file": ""}  # fmt: skip
        self.visual_jobs_list.insert(0, job)
        return {"job": job}

    def visual_draw(self, spec):
        self.visual_calls.append(("draw", spec))
        # from a picture («По картинке») no size is sent: the hub sizes it by the picture's shape
        job = {"id": f"v{len(self.visual_calls)}", "prompt": spec["prompt"], "model_id": spec["model"],
               "status": "queued", "width": spec.get("width", 1024), "height": spec.get("height", 1024), "seed": 7,
               "error": "", "seconds": None, "file": ""}  # fmt: skip
        self.visual_jobs_list.insert(0, job)
        return {"job": job}

    def visual_jobs(self, limit=30):
        return {"jobs": list(self.visual_jobs_list)}

    def visual_cancel(self, job_id):
        """As the hub answers «Стоп» (`Visual.cancel`): the job's row as it is now - one waiting is «cancelled» at
        once; one going on stays so until its worker stops; one that ended meanwhile says how."""
        self.visual_calls.append(("cancel", job_id))
        at = next(i for i, j in enumerate(self.visual_jobs_list) if j["id"] == job_id)
        if self.visual_jobs_list[at]["status"] == "queued":
            self.visual_jobs_list[at] = {**self.visual_jobs_list[at], "status": "cancelled"}
        return {"job": dict(self.visual_jobs_list[at])}

    def visual_job(self, job_id):
        return {"job": next(j for j in self.visual_jobs_list if j["id"] == job_id)}

    def visual_delete(self, job_id):
        """As the hub deletes (2026-11-25): a film's scene (`scene_of` here) refused in its words; else the job's own
        files - by the hub's own functions, the window's data folder's real files - and it is gone from the list."""
        from hub import visual as hv

        self.visual_calls.append(("delete", job_id))
        found = next(j for j in self.visual_jobs_list if j["id"] == job_id)
        if found.get("scene_of"):
            film = found["scene_of"]
            raise HubError(f"это сцена фильма «{film}» — удалите фильм или переснимите сцену в «Режиссёре»")
        hv.unlink_all(hv.own_files(data_paths().media, found))
        self.visual_jobs_list.remove(found)
        return {"deleted": job_id}

    def visual_improve(self, spec):
        self.visual_calls.append(("improve", spec))
        how = {"source": "2026-11/x.mp4", "job": spec.get("from_job", ""), "fps": 24, "size": spec["size"],
               "motion": spec["motion"], "sound": True}  # fmt: skip
        how |= {"select": spec["select"]} if "select" in spec else {}
        how |= {"lips": {"voice": spec["lips"]["voice"]}} if "lips" in spec else {}  # (57)
        job = {"id": f"e{len(self.visual_calls)}", "kind": "video", "prompt": "дождь на улице", "model_id": "enhance",
               "status": "queued", "width": 64, "height": 64, "frames": 0, "fps": 24, "seed": 0, "error": "",
               "seconds": None, "file": "", "enhance": how, "film_id": spec.get("film") or None}  # fmt: skip
        self.visual_jobs_list.insert(0, job)
        if (spec.get("lips") or {}).get("voice") == "file":  # (57) as the hub says a voice shorter than the video
            return {"job": job | {"note": "голос короче ролика на 2,0 с — дальше ролик без звука, губы как были"}}
        return {"job": job}

    def improve_frame(self, target, share):  # (56) the frame «Только предмет» is clicked on
        self.frame_calls.append((target, share))
        return self.frame

    def enhance(self):
        return copy.deepcopy(self.enhance_state)

    def _enhance_part(self, call, part, **fields):
        self.enhance_calls.append((call, part))
        next(p for p in self.enhance_state["parts"] if p["id"] == part).update(fields)
        return self.enhance()

    def _licensed(self, key, name, agreed):
        """(62) As the hub answers a download whose licence forbids commercial use, without the person's word."""
        if key in self.not_for_work and not agreed:
            licence = self.not_for_work[key]
            raise HubError(f"«{name}»: лицензия {licence} запрещает коммерческое использование", code="licence",
                           data={"code": "licence", "name": name, "licence": licence})  # fmt: skip

    def install_enhance(self, part, licence_ok=False):
        named = next((p["name"] for p in self.enhance_state["parts"] if p["id"] == part), part)  # as the hub names it
        self._licensed(part, named, licence_ok)
        self.part_calls.append(("enhance", part, licence_ok))
        return self._enhance_part("install", part, state="loading", got=0, error="")

    def stop_enhance(self, part):
        return self._enhance_part("stop", part, state="missing", got=0)

    def remove_enhance(self, part):
        return self._enhance_part("remove", part, state="missing", got=0)

    def visual_file(self, job_id):
        self.visual_files_asked.append(job_id)
        if job_id in self.visual_gone:  # as the hub answers for a job whose file the cleaning took
            raise HubError("картинки ещё нет", status=404)
        return PICTURE

    def visual_mp4(self, job_id):
        self.visual_calls.append(("mp4", job_id))
        return b"MP4 of " + job_id.encode()

    def visual_picture(self, blob):
        self.visual_calls.append(("picture", blob))
        return PICTURE

    def visual_picture_mp4(self, blob):
        self.visual_calls.append(("picture mp4", blob))
        return b"MP4 of " + blob.encode()

    def films(self):
        return {"films": list(self.films_list)}

    def _film(self, film_id, **fields):
        at = next(i for i, f in enumerate(self.films_list) if f["id"] == film_id)
        self.films_list[at] = {**self.films_list[at], **fields}
        return {"film": self.films_list[at]}

    def new_film(self, spec):
        self.film_calls.append(("new", spec))
        film_id = f"f{len(self.films_list) + 1}"
        film = {"id": film_id, "idea": spec["idea"], "seconds": spec["seconds"], "shape": spec.get("shape", "wide"),
                "photo": f"2026-11/film-{film_id}-photo.png" if spec.get("photo_png") else "",
                "director": spec.get("director", ""),
                "model_id": "", "status": "draft", "error": "", "file": "", "fade": 0.0, "tokens": 0,
                "cost_usd": 0.0, "checks": spec.get("checks", True), "checking": 0,
                "sound": spec.get("sound", True), "voice": spec.get("voice", ""), "music": spec.get("music", ""),
                "music_words": spec.get("music_words", ""), "music_file": "", "scenes": []}  # fmt: skip
        self.films_list.insert(0, film)
        return {"film": film}

    def update_film(self, film_id, fields):
        self.film_calls.append(("update", film_id, fields))
        kept = {k: v for k, v in fields.items() if k in ("idea", "seconds", "shape", "fade", "checks", "sound",
                                                         "voice", "music", "music_words", "director")}  # fmt: skip
        if fields.get("music_path"):  # the user's own music: the hub keeps its copy beside the film
            kept |= {"music": "file", "music_file": f"2026-11/film-{film_id}-own-1.mp3"}
        return self._film(film_id, **kept)

    def sound(self):
        return copy.deepcopy(self.sound_state)

    def _sound_part(self, call, part, **fields):
        self.sound_calls.append((call, part))
        next(p for p in self.sound_state["parts"] if p["id"] == part).update(fields)
        return self.sound()

    def install_sound(self, part, licence_ok=False):
        self._licensed(part, part, licence_ok)
        self.part_calls.append(("sound", part, licence_ok))
        return self._sound_part("install", part, state="loading", got=0, error="")

    def stop_sound(self, part):
        return self._sound_part("stop", part, state="missing", got=0)

    def remove_sound(self, part):
        return self._sound_part("remove", part, state="missing", got=0)

    def sound_pieces(self, limit=50):
        return {"pieces": copy.deepcopy(self.piece_list[:limit])}

    def make_sound(self, spec):
        self.sound_calls.append(("piece", spec))
        made = {"id": f"s{len(self.sound_calls)}", "kind": spec["kind"], "words": spec["words"],
                "voice": spec.get("voice", ""), "seconds": spec.get("seconds"), "status": "queued", "error": "",
                "file": ""}  # fmt: skip
        self.piece_list.insert(0, made)
        return {"piece": copy.deepcopy(made)}

    def cancel_sound(self, piece_id):
        self.sound_calls.append(("cancel", piece_id))
        found = next(p for p in self.piece_list if p["id"] == piece_id)
        found["status"] = "cancelled"
        return {"piece": copy.deepcopy(found)}

    def remove_sound_piece(self, piece_id):
        self.sound_calls.append(("remove", piece_id))
        self.piece_list = [p for p in self.piece_list if p["id"] != piece_id]
        return {"removed": piece_id}

    def delete_film(self, film_id):
        self.film_calls.append(("delete", film_id))
        self.films_list = [f for f in self.films_list if f["id"] != film_id]
        return {"deleted": film_id}

    def write_film(self, film_id):
        self.film_calls.append(("write", film_id))
        return self._film(film_id, status="writing", error="")

    def update_scene(self, film_id, n, fields):
        self.film_calls.append(("scene", film_id, n, fields))
        if "speaks" in fields:  # (57.4) «Говорит в кадре», as the hub keeps it
            film = next(f for f in self.films_list if f["id"] == film_id)
            next(s for s in film["scenes"] if s["n"] == n)["speaks"] = fields["speaks"]
        return self._film(film_id)

    def shoot_film(self, film_id, scene=None):
        self.film_calls.append(("shoot", film_id, scene))
        return self._film(film_id, status="filming", error="")

    def stop_film(self, film_id):
        self.film_calls.append(("stop", film_id))
        film = next(f for f in self.films_list if f["id"] == film_id)
        return self._film(film_id, status="ready" if film["scenes"] else "draft")

    def join_film(self, film_id, fade=None):
        self.film_calls.append(("join", film_id, fade))
        return self._film(film_id, status="joining", error="")

    def install_strata(self):
        return self.strata_answer

    def install_strata_start(self, spec):
        self.install_calls.append(("strata", spec))
        job = {"id": "s1", "repo": "Niko1221/Strata", "quant": "IQ1_M", "name": "Qwen3.8-Flash-Next Coder IQ1_M",
               "model_id": spec["id"], "status": "queued", "done_bytes": 0, "total_bytes": 58_400_000_000,
               "percent": 0.0, "error": "", "trial": {}, "files": [], "plan": {"engine": "strata",
                                                                               "strata": spec["id"]}}  # fmt: skip
        self.install_jobs_list = [job]
        return {"job": job}

    def strata_settings(self, model_id, changes):
        self.model_calls.append(("strata", model_id, changes))
        return {"job": {**self.install_jobs_list[0], "status": "queued"} if self.install_jobs_list else {}}

    def install_pictures_start(self, spec):
        self._licensed(spec["id"], spec["id"], spec.get("licence_ok"))
        self.install_calls.append(("pictures", spec))
        job = {"id": "p1", "repo": "leejet/Z-Image-Turbo-GGUF", "quant": "Q4_K", "name": "Z-Image-Turbo",
               "model_id": "z-image-turbo", "status": "queued", "done_bytes": 0, "total_bytes": 6_250_000_000,
               "percent": 0.0, "error": "", "trial": {}, "files": [], "plan": {"set": spec["id"]}}  # fmt: skip
        self.install_jobs_list = [job]
        return {"job": job}

    def setup_check(self):
        self.install_calls.append(("check",))
        return {
            "resources": {"status": "fetching" if self.setup["needed"] else "ready"},
            "job": dict(self.setup["job"]),
        }

    def setup_engine(self, build=""):
        self.install_calls.append(("engine", build))
        self.setup["job"] = {"status": "downloading", "build": build, "done": 0, "total": 0, "step": ""}
        return {"job": dict(self.setup["job"])}

    def setup_update_info(self):
        return dict(self.build_info)

    def setup_update(self, target="checked"):
        self.install_calls.append(("update", target))
        return {"job": {"status": "downloading", "update": True, "done": 0, "total": 0}}

    def setup_cancel(self):
        self.install_calls.append(("engine-cancel",))
        return {"job": {"status": "cancelled"}}

    def install_system(self):
        return {
            "space": {"gpu": "RTX 5080", "vram_total_gib": 15.9, "vram_gib": 14.2, "ram_gib": 42.0, "loaded": []},
            "drives": [
                {"letter": "D", "kind": "nvme", "words": "NVMe", "free_gib": 456.5},
                {"letter": "F", "kind": "hdd", "words": "жёсткий диск (медленно)", "free_gib": 233.0},
            ],
            "fits_params": 22_400_000_000,
            "server": "${llama_server}",
            "problem": "",
            "folder": "D:\\AI model\\LocalChat\\model",
            "home": {
                "folder": "D:\\AI model\\LocalChat\\model",
                "letter": "D",
                "words": "NVMe",
                "kind": "nvme",
                "free_gib": 456.5,
            },
            "token": False,
            "reserve": {**self.reserved, "default": {"vram_gib": 1.0, "ram_gib": 3.0}},
        }

    reserved: ClassVar[dict] = {"vram_gib": 1.0, "ram_gib": 3.0}  # what a model may not count on (38.3)

    def install_reserve(self, vram_gib, ram_gib):
        self.log.append(("reserve", vram_gib, ram_gib))
        self.reserved = {"vram_gib": vram_gib, "ram_gib": ram_gib}
        return self.install_system()

    def install_catalog(self):
        best = {"quant": "Q8_0", "size": 8_030_000_000, "verdict": "gpu", "words": "помещается в видеопамять — быстро"}
        return {
            "models": [
                {
                    "id": "gemma-4-e4b",
                    "repo": "ggml-org/gemma-4-E4B-it-GGUF",
                    "name": "Gemma 4 E4B",
                    "purposes": ["chat", "vision"],
                    "purpose_words": ["Разговоры", "Картинки"],
                    "about": {"ru": "Небольшая"},
                    "license": "apache-2.0",
                    "gated": False,
                    "recommended": best,
                    "installed": [],
                    "moe": False,
                },
                {
                    "id": "gpt-oss-120b",
                    "repo": "ggml-org/gpt-oss-120b-GGUF",
                    "name": "gpt-oss 120B",
                    "purposes": ["chat", "code"],
                    "purpose_words": ["Разговоры", "Код"],
                    "about": {"ru": "Очень большая"},
                    "license": "apache-2.0",
                    "recommended": None,
                    "smallest": {"quant": "MXFP4", "size": 63_390_000_000},
                    "installed": [],
                },
            ]
        }

    def install_search(self, query, *, task="", size="", sort="downloads", plain=False, **more):
        self.install_calls.append(
            (
                "search",
                {
                    "q": query,
                    "task": task,
                    "size": size,
                    "sort": sort,
                    "plain": plain,
                    **{k: v for k, v in more.items() if v},
                },
            )
        )  # 41.2: those picked
        if query == "nothing":
            return {"models": []}
        return {
            "models": [
                {
                    "repo": "someone/Tiny-abliterated-GGUF",
                    "downloads": 1_234_567,
                    "likes": 12,
                    "params": 27_320_000_000,
                    "license": "mit",
                    "unrestricted": True,
                    "gated": False,
                    "updated": "2026-10-01",
                    "fit": {"gb": 16.7, "quant": "Q4_K_M", "verdict": "split", "words": "часть в ОЗУ — медленнее"},
                }
            ]
        }

    def install_repo(self, repo):
        return {
            "repo": repo,
            "license": "gemma",  # Gemma's own: for work too, on its terms (41.2)
            "license_kind": "terms",
            "params": 7_600_000_000,
            "context_trained": 131072,
            "unrestricted": False,
            "gated": False,
            "page": "https://huggingface.co/" + repo,
            "projector": {"file": "mmproj-Q8_0.gguf", "size": 560_000_000},
            "variants": [
                {
                    "quant": "Q4_0",
                    "size": 4_590_000_000,
                    "bits": 4.9,
                    "quality": "near",
                    "verdict": "gpu",
                    "words": "помещается в видеопамять — быстро",
                    "recommended": False,
                    "files": [{}],
                },
                {
                    "quant": "Q8_0",
                    "size": 8_030_000_000,
                    "bits": 8.5,
                    "quality": "same",
                    "verdict": "gpu",
                    "words": "помещается в видеопамять — быстро",
                    "recommended": True,
                    "files": [{}],
                },
            ],
        }

    def install(self, spec):
        self._licensed(spec["repo"], f"{spec['repo'].rsplit('/', 1)[-1]} {spec['quant']}", spec.get("licence_ok"))
        self.install_calls.append(("install", spec))
        job = {
            "id": "j1",
            "repo": spec["repo"],
            "quant": spec["quant"],
            "name": "Gemma 4 E4B " + spec["quant"],
            "model_id": "gemma-4-e4b-it-q8_0",
            "status": "queued",
            "done_bytes": 0,
            "total_bytes": 8_590_000_000,
            "percent": 0.0,
            "error": "",
            "trial": {},
            "files": [],
        }
        self.install_jobs_list = [job]
        return {"job": job}

    def install_jobs(self):
        return {"jobs": list(self.install_jobs_list)}

    def install_act(self, job_id, action):
        self.install_calls.append((action, job_id))
        job = next((j for j in self.install_jobs_list if j["id"] == job_id), self.install_jobs_list[0])
        status = {"pause": "paused", "resume": "queued", "trial": "trialwait"}.get(action, "cancelled")
        return {"job": {**job, "status": status}}

    def install_trial(self):  # «Пробный запуск» (34.5): those added, in the order added
        self.install_calls.append(("trial",))
        added = sorted((j for j in self.install_jobs_list if j["status"] == "added"), key=lambda j: j["created_at"])
        return {"jobs": [{**j, "status": "trialwait"} for j in added]}

    def install_trial_stop(self):  # those the list has as waiting go back
        self.install_calls.append(("trial-stop",))
        return {"jobs": [{**j, "status": "added"} for j in self.install_jobs_list if j["status"] == "trialwait"]}

    def install_forget(self, job_id):
        self.install_calls.append(("forget", job_id))
        return {"forgotten": job_id}

    def install_found(self):
        return json.loads(json.dumps(self.found))

    def install_scan(self):
        self.install_calls.append(("scan",))
        self.found["job"] = {"status": "scanning", "folders": 0, "files": 0, "drive": ""}
        return self.install_found()

    def install_scan_cancel(self):
        self.install_calls.append(("scan-cancel",))
        self.found["job"] = {"status": "cancelled"}
        return self.install_found()

    def install_local(self, path, projector="", name=""):
        self.install_calls.append(("local", path, projector, name))
        name = path.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".gguf")
        return {"job": {"id": "l1", "name": name, "model_id": "mine", "repo": "", "status": "queued", "files": [],
                        "own_files": 0, "total_bytes": 1, "done_bytes": 1}}  # fmt: skip

    def install_remove(self, model_id):
        self.install_calls.append(("remove", model_id))
        return {"job": {**self.install_jobs_list[0], "status": "removed"}}

    def sandbox(self, conversation_id):
        return {"projects": [dict(x) for x in self.sandboxed], "tasks": [dict(x) for x in self.task_sandboxes]}

    def chat_folder(self, conversation_id):  # Claude Code's folder in a chat with no project (31.7)
        found = getattr(self, "folders", {}).get(conversation_id)
        return dict(found) if found else {"path": "", "files": [], "count": 0, "truncated": False}

    def run_tasks(self, run_id):  # a coordinator's board (16.4); another run or a chat - none
        if run_id not in self.boards:
            raise HubError(f"no such run: {run_id}")
        return {"tasks": [dict(t) for t in self.boards[run_id]]}

    def apply_tasks(self, run_id, files=None, hunks=None):
        said = ("apply all", run_id) + ((files,) if files is not None or hunks is not None else ())
        self.sandbox_calls.append(said + ((hunks,) if hunks is not None else ()))
        self.task_sandboxes = []
        return getattr(self, "tasks_answer", None) or {
            "applied": [{"task_id": "a", "project": "proj", "files": ["src/app.py"], "conflicts": []},
                        {"task_id": "b", "project": "proj", "files": ["src/app.py", "x.py"], "conflicts": []}],
            "kept": ["c"]}  # fmt: skip

    def discard_tasks(self, run_id):
        self.sandbox_calls.append(("discard all", run_id))
        self.task_sandboxes = []
        return {"discarded": ["a"]}

    def apply_sandbox(self, conversation_id, project_id, files=None, hunks=None):
        said = ("apply", conversation_id, project_id, files) + ((hunks,) if hunks is not None else ())
        self.sandbox_calls.append(said)
        self.sandboxed = []
        return {"applied": ["src/app.py"], "conflicts": ["README.md"], "kept": ["docs.md"] if files else []}

    def discard_sandbox(self, conversation_id, project_id):
        self.sandbox_calls.append(("discard", conversation_id, project_id))
        self.sandboxed = []
        return {"discarded": project_id}

    def agent_keys(self):
        return {"keys": [dict(k) for k in self.keys]}

    def set_agent_key(self, name, body, ticket):
        self._open(ticket)
        self.key_calls.append((name, body))
        self.keys = [k for k in self.keys if k["name"] != name] + [
            {"name": name, "host": body["host"], "header": body["header"], "prefix": body["prefix"], "set": True}
        ]
        return self.agent_keys() | ({"kept": False} if self.unkept else {})  # as the hub (ВО115)

    def delete_agent_key(self, name, ticket):
        self._open(ticket)
        self.keys = [k for k in self.keys if k["name"] != name]
        return self.agent_keys()

    def mail(self):
        return {"account": self.mailbox, "password": self.mailbox is not None}

    def set_mail(self, body, ticket):
        self._open(ticket)
        self.mail_calls.append(("set", body))
        self.mailbox = {"address": body["address"], "imap_host": "imap.yandex.ru", "imap_port": 993,
                        "smtp_host": "smtp.yandex.ru", "smtp_port": 465}  # fmt: skip
        return self.mail() | ({"kept": False} if self.unkept else {})  # as the hub (ВО115)

    def check_mail(self, ticket):
        self._open(ticket)
        return {"ok": True, "detail": "почта работает: входящие читаются, отправка доступна"}

    def delete_mail(self, ticket):
        self._open(ticket)
        self.mail_calls.append(("delete",))
        self.mailbox = None
        return self.mail()

    def schedules(self):
        return {"schedules": [dict(x) for x in self.scheduled], "quiet": dict(self.quiet)}

    def add_schedule(self, body):
        self.schedule_calls.append(("add", body))
        found = {"id": f"s{len(self.scheduled) + 1}", "title": body["title"], "goal": body["goal"],
                 "trigger": body["trigger"], "computer": body["computer"], "enabled": True,
                 "next_at": "2026-10-29T09:00", "waiting_until": None, "pending": [], "last_error": None,
                 "last_run_id": None}  # fmt: skip
        self.scheduled.append(found)
        return found

    def set_schedule(self, sid, **change):
        self.schedule_calls.append(("set", sid, change))
        found = next(x for x in self.scheduled if x["id"] == sid)
        found.update(change)
        return found

    def delete_schedule(self, sid):
        self.schedule_calls.append(("delete", sid))
        self.scheduled = [x for x in self.scheduled if x["id"] != sid]
        return {"removed": sid}

    def run_schedule(self, sid):
        self.schedule_calls.append(("run", sid))
        return {"run_id": "auto1"}

    def set_quiet(self, **change):
        if "from" in change and ":" not in change["from"]:
            raise HubError("quiet from: a time like 09:30")
        self.quiet = {**self.quiet, **change}
        return dict(self.quiet)

    def start_autonomous(self, body):
        self.auto_calls.append(("start", body))
        return {**AUTO_RUN, "id": "auto2", "conversation_id": "auto2", "goal": body["goal"]}

    def run_plan(self, run_id):
        return AUTO_PLAN if run_id == "auto1" else {**AUTO_PLAN, "plans": [], "questions": []}

    def retention(self):
        return {"days": 90, "max_gb": 2.0, "usage": {"snapshots": {"bytes": 12 * 1024**2, "files": 3},
                                                     "screens": {"bytes": 0, "files": 0},
                                                     "terminals": {"bytes": 3 * 1024**3, "files": 9},
                                                     "replaced": {"bytes": 5 * 1024**2, "files": 2}}}  # fmt: skip

    def set_retention(self, days, max_gb):
        self.log.append(("retention", days, max_gb))
        return {**self.retention(), "days": days, "max_gb": max_gb}

    def prune_kept(self):
        self.log.append(("prune",))
        return {**self.retention(), "removed": {"snapshots": 2, "screens": 0, "terminals": 1}}

    def answer_question(self, run_id, question_id, answer):
        self.auto_calls.append(("answer", run_id, question_id, answer))
        return {"id": question_id}

    def message_run(self, run_id, text):
        self.auto_calls.append(("message", run_id, text))
        waiting = run_id == "auto1" and not any(c[0] == "message" for c in self.auto_calls[:-1])
        return {"answered": "q1"} if waiting else {"noted": True}

    def set_autonomy(self, run_id, autonomy):
        self.auto_calls.append(("autonomy", run_id, autonomy))
        return {"autonomy": autonomy, "answered": []}

    def pause_run(self, run_id):
        self.auto_calls.append(("pause", run_id))

    def resume_run(self, run_id):
        self.auto_calls.append(("resume", run_id))

    def edit_run_plan(self, run_id, steps, reason):
        self.auto_calls.append(("plan", run_id, steps, reason))

    def export_model_settings(self):
        return self.exported

    def import_model_settings(self, data):
        self.imported.append(data)
        return {"saved": list(data.get("models") or {}), "skipped": [], "errors": {}}

    def export_settings(self):
        return {
            "kind": "localchat-settings",
            "version": 1,
            "exported_at": "2026-11-03T10:00:00Z",
            "redacted": 1,
            "projects": [{"path": r"C:\site", "name": "Сайт"}],
            "mcp": [{"name": "files", "target": "npx f"}],
        }

    def _settings_parts(self, data, parts, ticket):
        out = []
        for pid, title, behind in (("projects", "Проекты и их правила", False), ("mcp", "MCP-серверы", True)):
            if pid in data and (parts is None or pid in parts):
                item = {"what": data[pid][0].get("path") or data[pid][0]["name"], "action": "add", "detail": "",
                        "warn": "придёт выключенным" if behind else ""}  # fmt: skip
                out.append({"id": pid, "title": title, "locked": behind and (not ticket or ticket != self.ticket),
                            "items": [item]})  # fmt: skip
        return {"exported_at": data.get("exported_at", ""), "parts": out}

    def preview_settings(self, data, parts, ticket=""):
        self.settings_calls.append(("preview", parts, ticket))
        return self._settings_parts(data, parts, ticket)

    def import_settings(self, data, parts, ticket=""):
        self.settings_calls.append(("import", parts, ticket))
        return self._settings_parts(data, parts, ticket)

    def check_model(self, model_id):
        self.model_calls.append(("check", model_id))
        return {"ok": True, "text": "на связи", "ttft_s": 0.3, "tok_s": 88.0, "seconds": 1.2, "cost_usd": 0}

    def conversations(self):
        if self.chat_list is not None:
            return {"conversations": [dict(c) for c in self.chat_list], "busy": []}
        recent = datetime.now(UTC).isoformat().replace("+00:00", "Z")  # "now" is today even at midnight
        old = (NOW - timedelta(days=30)).isoformat().replace("+00:00", "Z")
        return {
            "conversations": [
                {"id": "c1", "title": "Первый", "updated_at": recent, "last_model_id": "anthropic/claude-opus-5-5"},
                {"id": "c0", "title": "Старый", "updated_at": old, "last_model_id": "llama-swap/coder"},
            ],
            "busy": [],
        }

    def conversation(self, cid):
        found = self.histories.get(cid, HISTORY)
        self.read.append(cid)
        if self.slow is not None:  # a hub that takes its time: what it has read waits here
            self.slow.wait(5)
        return found

    def set_context(self, cid, **settings):
        self.log.append(("context", cid, settings))
        out = {"map": True, "live": True, "pinned": [], **settings}
        if "map_projects" in settings:  # the map's projects as the hub says them back («Стабилизация», portion 5)
            out |= {"map_shown": settings["map_projects"], "map_chosen": True}
        if settings.get("map_default"):
            out |= {"map_projects": None, "map_shown": list(self.map_by_default), "map_chosen": False}
        return out

    def set_chat_projects(self, cid, project_ids):
        self.log.append(("projects", cid, list(project_ids)))
        return list(project_ids)

    def status(self):
        return STATUS

    def usage(self):
        return {"today_cost_usd": 0.0003, "total_cost_usd": 0.5}

    def budgets(self):
        return [BUDGET]

    def set_budget(self, **body):
        if body.get("soft_usd") and body.get("hard_usd") and body["soft_usd"] > body["hard_usd"]:
            raise HubError("the soft limit (warning) must not be above the hard limit")
        self.saved_budgets.append(body)
        return body

    def delete_budget(self, budget_id):
        self.deleted_budgets.append(budget_id)

    def connections(self, ticket=""):
        unlocked = bool(ticket) and ticket == self.ticket
        rows = [
            {"name": "anthropic_api_key", "title": "Anthropic", "kind": "key", "purpose": "Модели Claude",
             "site": "https://console.anthropic.com/settings/keys", "hint": "sk-ant-…", "set": self.key,
             "tail": "-123" if self.key and unlocked else ""},
            {"name": "searxng_url", "title": "SearXNG", "kind": "address", "purpose": "Свой поисковик",
             "site": "https://docs.searxng.org/", "hint": "http://127.0.0.1:8888", "set": False, "value": ""},
            {"name": "telegram_bot_token", "title": "Telegram-бот", "kind": "token", "purpose": "С телефона",
             "site": "https://t.me/BotFather", "hint": "123456789:AA…", "set": False, "tail": ""},
        ]  # fmt: skip
        return {"password": self.password is not None, "unlocked": unlocked, "connections": rows,
                "telegram": {"linked": False}, "storage": {"kept": not self.unkept, "detail": self.unkept}}  # fmt: skip

    def set_connections_password(self, password, old=""):
        if self.password is not None and old != self.password:
            raise HubError("неверный пароль", code="wrong_password")
        self.password, self.ticket = password, ""
        return {"password": True}

    def unlock_connections(self, password):
        if password != self.password:
            raise HubError("неверный пароль", code="wrong_password")
        self.ticket = "ticket-1"
        return self.ticket

    def lock_connections(self, ticket):
        self.secret_calls.append(("lock", ticket))
        self.ticket = ""

    def _open(self, ticket):
        if not ticket or ticket != self.ticket:
            raise HubError("подключения закрыты: введите пароль", code="locked")

    def mcp_servers(self):
        return {"servers": [dict(s) for s in self.mcp], "classes": ["read", "write"]}

    def add_mcp_server(self, name, target, env, ticket):
        self._open(ticket)
        self.mcp_calls.append(("add", name, target, env))
        server = {"name": name, "transport": "stdio", "target": target, "enabled": True, "state": "ready",
                  "detail": "", "env": [line.split("=")[0] for line in env.splitlines()],
                  "tools": [{"tool": "list_notes", "name": f"mcp__{name}__list_notes", "description": "Заметки.\nВсе.",
                             "class": "read", "default": "read"},
                            {"tool": "wipe_notes", "name": f"mcp__{name}__wipe_notes", "description": "",
                             "class": "destructive", "default": "destructive"}]}  # fmt: skip
        self.mcp.append(server)
        return server | ({"kept": False} if self.unkept and env else {})  # as the hub (ВО115)

    def set_mcp_server(self, name, ticket, **change):
        self._open(ticket)
        self.mcp_calls.append(("set", name, change))
        server = next(s for s in self.mcp if s["name"] == name)
        if "enabled" in change:
            server.update(enabled=change["enabled"], state="ready" if change["enabled"] else "off")
        return server | ({"kept": False} if self.unkept and change.get("env") else {})  # as the hub (ВО115)

    def restart_mcp_server(self, name):
        self.mcp_calls.append(("restart", name))
        return next(s for s in self.mcp if s["name"] == name)

    def set_mcp_tool_class(self, name, tool, cls, ticket):
        self._open(ticket)
        self.mcp_calls.append(("class", name, tool, cls))
        server = next(s for s in self.mcp if s["name"] == name)
        next(t for t in server["tools"] if t["tool"] == tool)["class"] = cls
        return server

    def delete_mcp_server(self, name, ticket):
        self._open(ticket)
        self.mcp_calls.append(("delete", name))
        self.mcp = [s for s in self.mcp if s["name"] != name]
        return {"removed": name}

    def set_connection(self, name, value, ticket):
        self._open(ticket)
        self.secret_calls.append(("set", name, value))
        self.key = self.key or name == "anthropic_api_key"
        return {"name": name, "set": True, "catalog": {"synced": 2}} | ({"kept": False} if self.unkept else {})

    def delete_connection(self, name, ticket):
        self._open(ticket)
        self.secret_calls.append(("delete", name))
        self.key = self.key and name != "anthropic_api_key"
        return {"name": name, "set": False}

    def check_connection(self, name, ticket):
        self._open(ticket)
        return {"name": name, "ok": True, "detail": "ключ работает: моделей — 2"}

    def telegram_link(self, ticket):
        self._open(ticket)
        return {"code": "123456", "valid_s": 600}

    def telegram_unlink(self, ticket):
        self._open(ticket)
        return {"linked": False}

    def provider_models(self, name):
        models = [
            {"id": "qwen/qwen3.8-coder", "name": "Qwen3.8 Coder", "input": 0.2, "output": 0.8, "context": 262144},
            {"id": "deepseek/deepseek-v4-pro", "name": "DeepSeek V4 Pro", "input": 0.66, "output": 1.98},
        ]
        return {"models": models, "chosen": list(self.chosen)}

    def choose_models(self, name, ids, ticket):
        self._open(ticket)
        self.chosen = list(ids)
        return {"chosen": self.chosen, "catalog": {"synced": 3}}

    def rename(self, cid, title):
        self.renamed.append((cid, title))
        return {"id": cid, "title": title}

    def create_conversation(self, title="", home_project=None):
        if home_project:  # a project's session (2026-10-28); an ordinary chat's making is not logged
            self.log.append(("create", home_project))
        self.created += 1
        made = f"c{self.created + 1}" if self.own_ids else "c2"
        if self.making is not None:
            self.making.wait(5)
        return made

    def goal(self, cid):  # a chat's goal (D44): none here
        return {"goal": None, "checks": [], "steering": [], "checking": False}

    def claude_code_limits(self):  # Claude Code's subscription limits (20.3): none known
        return {"limits": []}

    def gpu(self):  # «Видеокарта — моделям» (43.6): nothing said - the view keeps what it has
        return {}

    def send(self, cid, text, model_id, effort, confirm_over_budget=False, files=None):
        if self.over_budget is not None and not (confirm_over_budget and self.over_budget):
            data = {"code": "budget_exceeded", "budgets": [REACHED], "can_confirm": self.over_budget}
            raise HubError("budget reached", code="budget_exceeded", data=data)
        self.sent.append((cid, text, model_id, effort, confirm_over_budget))
        self.log.append(("send", cid, text))
        if files:
            self.files_sent = files
        return {}

    def cancel(self, cid):
        self.cancelled.append(cid)
        return True

    def chat_questions(self, cid):  # the model's questions to the user in a chat that answers: none waiting
        return {"questions": []}

    def continue_answer(self, cid, effort):  # «Продолжить» (Э2): taken, as the hub takes it
        self.log.append(("continue", cid, effort))
        return {"goes_on": self.histories.get(cid, HISTORY)["messages"][-1]["id"]}

    def sync_models(self):  # «Обновить список» of the models
        return {"synced": len(MODELS), "errors": []}

    def probe_tools(self, model_id):  # «Проверить», whether the model calls tools
        self.model_calls.append(("probe", model_id))
        return {"result": "native", "at": "2026-10-27T18:00:00.000Z"}

    def delete_conversation(self, cid):
        self.deleted.append(cid)

    # --- projects ---

    def projects(self):
        return list(self.project_list)

    def add_project(self, path, name=""):
        if any(p["path"] == path for p in self.project_list):
            raise HubError(f"already a project: {path}")
        project = {"id": "p2", "name": path.rstrip("/").rsplit("/", 1)[-1], "path": path, "exists": True}
        self.project_list.append(project)
        return project

    def update_project(self, pid, **changes):
        self.updates.append((pid, changes))
        project = next(p for p in self.project_list if p["id"] == pid)
        project.update(changes)
        return dict(project)

    def remove_project(self, pid):
        self.project_list = [p for p in self.project_list if p["id"] != pid]

    def tree(self, pid, path=""):
        self.tree_calls.append(path)
        return self.tree_data[path]

    def trees(self, pid, paths):
        if self.old_hub:  # a hub from before GET …/trees: the route is not there
            raise HubError("Not Found", status=404)
        self.tree_calls.append(tuple(paths))
        return {path: self.tree_data[path] for path in paths if path in self.tree_data}

    def card(self, pid):
        return dict(self.card_state)

    def notes(self, pid):
        return [dict(n) for n in self.note_list]

    def links(self):
        return [dict(link) for link in self.link_list]

    def scan_links(self):
        evidence = "LocalChat/hub/settings.py:12 обращается к :8080; в папке llama-swap его слушает llama-swap.exe"
        found = {"id": 7, "a_id": "p1", "b_id": "p2", "a_name": "LocalChat", "b_name": "llama-swap", "kind": "uses",
                 "description": "", "status": "proposed", "evidence": [evidence]}  # fmt: skip
        self.link_list = [found]
        return {"added": 1, "links": self.links()}

    def set_link(self, link_id, **changes):
        self.log.append(("link", link_id, changes))
        link = next(x for x in self.link_list if x["id"] == link_id)
        link.update(changes)
        return dict(link)

    def delete_link(self, link_id):
        self.link_list = [x for x in self.link_list if x["id"] != link_id]

    def add_note(self, pid, text):
        note = {"id": len(self.note_list) + 1, "project_id": pid, "text": text}
        self.note_list.append(note)
        return note

    def update_note(self, note_id, text):
        note = next(n for n in self.note_list if n["id"] == note_id)
        note["text"] = text
        return dict(note)

    def delete_note(self, note_id):
        self.note_list = [n for n in self.note_list if n["id"] != note_id]

    def draft_card(self, pid, model_id, *, update=False):
        self.log.append(("draft", pid, model_id) + (("update",) if update else ()))
        self.card_state = {**self.card_state, "drafting": True}
        return {"drafting": True}

    def card_export(self, pid):
        modes = {"claude": "create", "agents": "append", "cline": "unchanged"}
        paths = {"claude": "CLAUDE.md", "agents": "AGENTS.md", "cline": ".clinerules/localchat.md"}
        targets = [{"target": t, "path": paths[t], "mode": m, "exists": m != "create"} for t, m in modes.items()]
        return {"targets": targets, "block": "<!-- LocalChat -->"}

    def export_card(self, pid, targets):
        self.log.append(("export", pid, list(targets)))
        return {"files": [{"target": t} for t in targets]}

    def confirm_card(self, pid, text):
        version = len(self.card_state["versions"]) + 1
        confirmed = {"version": version, "text": text, "model_id": None, "created_at": "2026-10-27T03:00:00Z"}
        self.card_state = {**self.card_state, "confirmed": confirmed, "draft": None, "drafting": False,
                           "versions": [confirmed, *self.card_state["versions"]]}  # fmt: skip
        self.log.append(("confirm", pid, text))
        return dict(self.card_state)

    def restore_card(self, pid, version):
        self.log.append(("restore", pid, version))
        return dict(self.card_state)

    def drop_card_draft(self, pid):
        self.card_state = {**self.card_state, "draft": None}
        self.log.append(("drop", pid))

    def search(self, pid, text, *, regex=False, case="smart", limit=500):
        self.searches.append((text, regex, case))
        found = []
        for path, content in sorted(self.files.items()):
            matches = [
                {"line": n, "text": line, "ranges": [[line.find(text), line.find(text) + len(text)]]}
                for n, line in enumerate(content.splitlines(), 1)
                if text in line
            ]
            if matches:
                found.append({"path": path, "matches": matches})
        return {"engine": "fake", "files": found, "matches": sum(len(f["matches"]) for f in found), "truncated": False}

    def find_files(self, pid, part, limit=20):
        return [path for path in sorted(self.files) if part.casefold() in path.casefold()][:limit]

    def symbols(self, pid, *, q="", path="", kind="", limit=200):
        self.symbol_calls.append((q, path))
        defs = [
            {"path": "src/app.py", "name": "App", "kind": "class", "line": 1, "end_line": 2, "container": "",
             "signature": "class App:"},
            {"path": "src/app.py", "name": "run", "kind": "method", "line": 2, "end_line": 2, "container": "App",
             "signature": "def run(self): print('hi')"},
        ]  # fmt: skip
        if path:
            return {"path": path, "symbols": [{k: v for k, v in d.items() if k != "path"} for d in defs]}
        found = [d for d in defs if q.casefold() in d["name"].casefold()]
        return {"symbols": found, "total": len(found), "complete": q != "partial"}

    def file(self, pid, path):
        self.file_calls.append(path)
        if path == "logo.png":
            return {"path": path, "size": 2048, "truncated": False, "binary": True, "text": "", "encoding": ""}
        if path not in self.files:
            raise HubError(f"not a file: {path}")
        text = self.files[path]
        return {"path": path, "size": len(text.encode()), "truncated": False, "binary": False, "text": text,
                "encoding": "utf-8", "sha256": sha(text), "eol": "CRLF" if "\r\n" in text else "LF"}  # fmt: skip

    def save_file(self, pid, path, text, encoding, base):
        """As the hub does it (14.1): the version the editing began from, else 409 with what is on the disk."""
        self.saves.append((pid, path, text, encoding, base))
        now = self.files.get(path)
        if (now is None and base) or (now is not None and sha(now) != base):
            reason = "gone" if now is None else "changed" if base else "exists"
            raise HubError("conflict", data={"reason": reason, "message": reason,
                                             "file": None if now is None else self.file(pid, path)})  # fmt: skip
        self.files[path] = text
        return {"path": path, "sha256": sha(text), "size": len(text.encode()), "encoding": encoding, "eol": "LF",
                "created": now is None, "change": None}  # fmt: skip

    def editor_unsaved(self, files):
        self.unsaved.append(files)
        return {"files": files}

    edit_answer = "    return sum(items)"  # the model's edit of a selection (14.7)
    edit_refused = None  # (reason, message): the hub's 409 instead

    def editor_edit(self, project_id, path, selected, before, after, instruction):
        self.edits = [*getattr(self, "edits", []), {"path": path, "selected": selected, "before": before,
                                                    "after": after, "instruction": instruction}]  # fmt: skip
        if self.edit_refused:
            raise HubError(self.edit_refused[1], data={"reason": self.edit_refused[0], "message": self.edit_refused[1]})
        return {"replacement": self.edit_answer, "model": "editor/fix"}

    complete_pieces = ("('ok')",)  # the model's grey text, as the hub streams it (14.6)
    complete_paused = None  # (reason, message): the hub's pause instead
    complete_delay = 0.0

    def complete(self, project_id, path, before, after, *, load=False, stop=lambda: False):
        asked = {"project_id": project_id, "path": path, "before": before, "after": after, "load": load,
                 "stopped": False}  # fmt: skip
        self.completions = [*getattr(self, "completions", []), asked]
        if self.complete_paused:
            yield {"paused": self.complete_paused[0], "message": self.complete_paused[1]}
            return
        yield {"model": "llama-swap/coder", "how": "infill"}
        for piece in self.complete_pieces:
            time.sleep(self.complete_delay)
            if stop():
                asked["stopped"] = True  # the window closed the stream: the hub would cancel its request
                return
            yield {"text": piece}
        yield {"done": True}

    def terminals(self, project_id=None):
        return [dict(t) for t in self.term_list if project_id in (None, t["project_id"])]

    def approvals(self):
        return [dict(a) for a in self.pending]

    def blocked(self):
        return [dict(a) for a in getattr(self, "blocked_list", [])]

    def pass_blocked(self, approval_id):
        if approval_id == "gone":
            raise HubError("this was let through already")
        self.passed = [*getattr(self, "passed", []), approval_id]
        self.blocked_list = [{**a, "pass": "open"} if a["id"] == approval_id else a for a in self.blocked_list]
        return next(dict(a) for a in self.blocked_list if a["id"] == approval_id)

    def programs(self):
        return {"programs": [dict(p) for p in self.program_list], "scanning": False,
                "scanned_at": "2026-10-27T15:00:00Z", "error": "", "offer": self.program_offer}  # fmt: skip

    def scan_programs(self):
        self.program_calls.append(("scan",))
        return {"scanning": True}

    def decide_program(self, program_id, decision):
        self.program_calls.append(("decide", program_id, decision))
        for p in self.program_list:
            if p["id"] == program_id:
                p.update(decision=decision, fresh=False)
                return dict(p)
        raise HubError("no such program")

    def put_off_program(self, program_id):
        self.program_calls.append(("later", program_id))
        for p in self.program_list:
            if p["id"] == program_id:
                p["fresh"] = False
        return {}

    def add_program(self, path):
        self.program_calls.append(("add", path))
        program = {**PROGRAMS[0], "id": "pm", "name": "Portable", "kind": "manual", "exe": path, "fresh": False,
                   "decision": None, "decided_at": None}  # fmt: skip
        self.program_list.append(program)
        return dict(program)

    def remove_program(self, program_id):
        self.program_calls.append(("remove", program_id))
        self.program_list = [p for p in self.program_list if p["id"] != program_id]

    def dismiss_programs_offer(self):
        self.program_calls.append(("dismiss",))
        self.program_offer = None

    def advice(self, *, conversation_id=None, project_ids=None, priority="balanced"):
        self.advice_calls.append((conversation_id, project_ids, priority))  # apart from `log`: it comes often
        reasons = ["уже в видеопамяти", "102 т/с здесь", "бесплатно", "ещё"]
        return {"recommended": "llama-swap/coder", "priority": priority, "options": [
            {"model_id": "llama-swap/coder", "score": 0.8, "reasons": reasons, "blocked": None, "estimate_usd": 0},
            {"model_id": "anthropic/claude-opus-5-5", "score": 0.5, "reasons": [],
             "blocked": "«LocalChat» — только для локальных моделей (D10)", "estimate_usd": 0.03},
        ]}  # fmt: skip

    def agent_estimate(self, agent_id):
        return {"estimate_usd": 0.0042, "basis": "по 2 прошлым задачам этого агента"}

    def stats(self, days=30):
        return {
            "days": days,
            "models": [dict(STATS)],
            "spending": {
                "month_to_date_usd": 1.0,
                "daily_avg_7d_usd": 0.05,
                "forecast_month_usd": 1.23,
                "days_left": 4.5,
                "by_model_usd": {},
                "subscription_estimate_usd": 0.4,
            },
        }

    def agents(self):
        return {"agents": [dict(a) for a in self.agent_list], "tools": ["read_file", "edit_file", "run_command",
                "delegate_tasks"], "default_tools": ["read_file", "edit_file", "run_command"]}  # fmt: skip

    def save_agent(self, body, agent_id=None):
        if not body["model_id"]:
            raise HubError("unknown model ''")
        self.log.append(("save_agent", agent_id, body))
        saved = {**AGENT, **body, "id": agent_id or "a2", "version": 2 if agent_id else 1}
        self.agent_list = [a for a in self.agent_list if a["id"] != saved["id"]] + [saved]
        return saved

    def delete_agent(self, agent_id):
        self.agent_list = [a for a in self.agent_list if a["id"] != agent_id]

    def start_run(self, agent_id, task, project_ids=None):
        self.log.append(("run", agent_id, task))
        run = {**RUN, "id": "r2", "conversation_id": "r2", "task": task, "status": "queued", "shown_status": "queued"}
        self.run_list.insert(0, run)
        return run

    def runs(self, limit=30):
        return [dict(r) for r in self.run_list]

    def cancel_run(self, run_id):
        self.log.append(("cancel_run", run_id))
        return {"cancelled": True}

    def changes(self, project_id):
        return [dict(c) for c in self.change_list]

    def rules(self, project_id):
        return [dict(r) for r in self.rule_list]

    def history(self, project_id, path=""):  # a project file's versions (stage 26): tests/test_history_ui.py
        return []

    def delete_rule(self, rule_id):
        self.rule_list = [r for r in self.rule_list if r["id"] != rule_id]

    def revert_change(self, change_id, *, force=False):
        if self.stale and not force:
            # the hub's answer (Х4): its code, the words in the window's language
            raise HubError("src/app.py изменился после этой правки: откат потерял бы эти изменения", code="changed")
        self.log.append(("revert", change_id, force))
        self.change_list = [{**c, "reverted_at": "2026-10-27T05:00:00Z"} for c in self.change_list]
        return self.change_list[0]

    def answer_approval(self, approval_id, *, allow, scope="once", comment="", hunks=None):
        if approval_id == "gone":
            raise HubError("no open approval gone: it was answered already, or never asked")
        self.answers.append((approval_id, allow, scope, comment, *([hunks] if hunks is not None else [])))
        self.pending = [a for a in self.pending if a["id"] != approval_id]
        return {"id": approval_id, "status": "allowed" if allow else "denied"}

    def unload_local(self):
        self.unloaded = getattr(self, "unloaded", 0) + 1
        return {"unloaded": True}

    def gpu_continue(self):  # 48.9д
        self.log.append(("gpu_continue",))
        return {"card": {"given": False, "studio_held": False}}

    def autostart(self):
        return dict(self.started)

    def set_autostart(self, **change):
        self.started.update(change)
        return dict(self.started)

    def restart_llama_swap(self):
        self.log.append(("restart llama-swap",))
        self.started.update(llama_swap_config_running="", llama_swap_restart=False)
        return dict(self.started)

    def release(self):
        return json.loads(json.dumps(self.release_state))

    def release_check(self):
        self.release_calls.append("check")
        return self.release()

    def release_download(self):
        self.release_calls.append("download")
        self.release_state["job"] = {"status": "downloading", "version": "0.2.0", "done": 0, "total": 88_000_000}
        return self.release()

    def release_cancel(self):
        self.release_calls.append("cancel")
        return self.release()

    def release_install(self):
        self.release_calls.append("install")
        self.release_state["job"] = {**self.release_state["job"], "status": "installing"}
        return self.release()

    def set_release_auto(self, on):
        self.release_calls.append(("auto", on))
        self.release_state["auto"] = on
        return self.release()

    def set_language(self, code, timeout=None):
        self.languages.append(code)
        return {"language": code}

    def claude_code(self):
        return {"installed": True, "command": ["claude.exe"], "detail": "", "running": []}

    def claude_code_terminal(self, project_id, cols=120, rows=30):
        info = {**TERMINAL, "id": f"t{len(self.term_list) + 1}", "project_id": project_id, "title": "Claude Code",
                "cols": cols, "rows": rows, "created_at": "2026-10-27T01:00:00.000Z"}  # fmt: skip
        self.term_list.append(info)
        self.claude_terminals.append(project_id)
        return dict(info)

    def start_terminal(self, project_id, *, cols, rows, path="", command=None):
        info = {**TERMINAL, "id": f"t{len(self.term_list) + 1}", "project_id": project_id, "cols": cols, "rows": rows,
                "created_at": "2026-10-27T01:00:00.000Z"}  # fmt: skip
        self.term_list.append(info)
        return dict(info)

    def terminal_output(self, terminal_id, since=None):
        self.output_asked.append(since)
        text, end = self.term_text, len(self.term_text)
        first = max(0, end - self.term_kept)
        start = since if since is not None and first <= since <= end else first
        return {"data": text[start:], "start": start, "end": end, "running": True}

    def terminal_input(self, terminal_id, data):
        self.inputs.append((terminal_id, data))

    def resize_terminal(self, terminal_id, cols, rows):
        self.resized.append((terminal_id, cols, rows))

    def stop_terminal(self, terminal_id):
        self.term_stopped.append(terminal_id)

    def remove_terminal(self, terminal_id):
        self.term_removed.append(terminal_id)
        self.term_list = [t for t in self.term_list if t["id"] != terminal_id]

    def feed(self, *, limit=100, before=None, project_id="", types=""):
        events = [e for e in FEED if before is None or e["id"] < before]
        events = [e for e in events if not project_id or e["project_id"] == project_id]
        return {"events": events[:limit], "more": len(events) > limit}

    def processes(self):
        return copy.deepcopy(PROCESSES)

    def stop_process(self, pid):
        self.stopped.append(pid)
        return {"stopped": True, "pids": [pid]}

    def git(self, pid, log=20):
        return GIT

    def diff(self, pid, path="", staged=False):
        text = "--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +1,2 @@\n print('hi')\n+print('new')\n"
        return {"path": path, "staged": staged, "diff": text, "truncated": False}

    def close(self):
        pass


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def wait_until(condition, timeout=5.0, message="condition not met"):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, message
        QApplication.processEvents()
        time.sleep(0.01)
    QApplication.processEvents()


@pytest.fixture
def app(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "app.ini"), QSettings.Format.IniFormat)
    theme = Theme("dark")
    controller = Controller(data_paths().ensure(), settings, theme)
    controller.attach(FakeClient(), start_events=False)
    wait_until(lambda: not controller.bg.busy)
    yield controller
    controller.shutdown()
    theme.setMode("dark")


def opened(app):
    app.openChat("c1")
    wait_until(lambda: len(app.messages.rows) == 2)
    return app.messages.rows


def send(app, event_type, payload):
    """An event from the hub, through the controller's entry point, so its routing is tested too."""
    app.on_event({"type": event_type, "payload": payload})


def event(event_type, **payload):
    return {"type": event_type, "payload": {"conversation_id": "c1", **payload}}


# --- rows (no Qt) ---


def test_rows_split_answers_and_group_chats():
    with_code = rows.segments("текст\n\n```python\nx = 1\n```")
    assert [s["kind"] for s in with_code] == ["prose", "code"]
    assert with_code[1]["lang"] == "python" and with_code[1]["code"] == "x = 1"
    now = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)
    assert rows.day_section("2026-10-27T09:00:00.000Z", now) == "Сегодня"
    assert rows.day_section("2026-10-26T09:00:00.000Z", now) == "Вчера"
    assert rows.day_section("2026-10-22T09:00:00.000Z", now) == "Последние 7 дней"
    assert rows.day_section("2026-09-01T09:00:00.000Z", now) == "Ранее"
    assert qml_colour("rgba(255, 255, 255, 0.08)") == "#14ffffff"


def test_picker_lists_local_first_and_marks_what_is_in_vram():
    items = rows.picker_items(MODELS, {"coder"}, "anthropic/claude-opus-5-5")
    assert [i.get("section") or i["name"] for i in items] == [
        "Локальные · на этой видеокарте",
        "Coder",
        "Облако",
        "Claude Opus 5.5",
    ]
    assert items[1]["loaded"] and items[1]["note"] == "загружена в видеопамять"
    assert items[3]["selected"] and items[3]["note"] == "$4 / $20 за 1M · контекст 1000K"


# --- the controller ---


def test_models_chats_status_and_session(app):
    assert app.modelName == "Coder" and not app.modelCloud  # local first by default
    assert app.modelCountText == "2 модели"
    chats = app.chats
    assert [(c["title"], c["section"], c["cloud"]) for c in chats] == [
        ("Первый", "Сегодня", True),
        ("Старый", "Ранее", False),
    ]
    assert app.status["vramText"] == "8.0/16.0 ГБ" and app.status["local"] == "coder · готова"
    assert app.hubState == "up" and app.hubPort == ":8765"
    assert app.sessionText == "Сессия: 0 ток. · $0"


def test_the_window_says_the_hub_moved_off_its_port(qapp, tmp_path, monkeypatch):
    """43.9: another program held the hub's port, the hub listens on another one - the window says it once per new
    port (the flash and, with the window hidden in the tray, a notice), and «Настройки → Хаб» says it while it lasts:
    where the address was typed by hand (Cline, the VS Code extension), the new one goes."""
    from hub.settings import PORT_ENV

    monkeypatch.delenv(PORT_ENV, raising=False)
    settings = QSettings(str(tmp_path / "app.ini"), QSettings.Format.IniFormat)
    controller = Controller(data_paths().ensure(), settings, Theme("dark"))
    told = []
    controller.noticed.connect(lambda title, text: told.append((title, text)))
    moved, home = FakeClient(), FakeClient()
    moved.base_url = "http://127.0.0.1:8766"
    said = "Порт 8765 занят другой программой — хаб AFO теперь на 127.0.0.1:8766"
    try:
        controller.attach(moved, start_events=False)
        assert controller.flashText.startswith(said) and "Cline" in controller.flashText
        assert controller.hubMoved == controller.flashText and controller.hubPort == ":8766"
        assert told == [("AFO", controller.hubMoved)]
        wait_until(lambda: not controller.bg.busy)
        controller.attach(moved, start_events=False)  # the next start, on the same port: said already
        assert len(told) == 1 and not controller.flashText.startswith(said)
        assert controller.hubMoved.startswith(said)  # the settings still say it
        wait_until(lambda: not controller.bg.busy)
        controller.attach(home, start_events=False)  # on its own port again
        assert controller.hubMoved == "" and len(told) == 1
        wait_until(lambda: not controller.bg.busy)
        controller.attach(moved, start_events=False)  # moved again: said again
        assert len(told) == 2
        wait_until(lambda: not controller.bg.busy)
    finally:
        controller.shutdown()


def test_history_title_meta_and_the_chats_model(app):
    user, answer = opened(app)
    assert user["role"] == "user" and user["text"] == "привет"
    assert answer["author"] == "Claude Opus 5.5" and not answer["local"]
    assert answer["thinking"] == {"text": "подумать", "seconds": "2.5 с", "running": False, "open": False}
    assert [s["kind"] for s in answer["segments"]] == ["prose", "code", "prose"]
    assert 'border="1"' in answer["segments"][2]["html"]  # the table has its grid
    assert answer["footer"] == "30.0 т/с · 12 ток. · $0.0003"
    assert app.currentTitle == "Первый"
    assert app.currentMeta == "2 сообщения · Claude Opus 5.5 · $0.0003"
    assert app.modelId == "anthropic/claude-opus-5-5"  # the chat continues with its model
    app.toggleThinking(1)
    assert app.messages.rows[1]["thinking"]["open"] is True


def test_the_open_chat_read_anew_keeps_its_model_and_the_windows_mode(app):
    """The «Чаты» audit, step 16 (finding Ч10): every new read of the open chat - a click on it in the list, the link
    to the hub back, «Стоп» with nothing at the hub - put the model of its last answer back in place of the one chosen
    since (the next message could go to a paid model), and a reconnect took the window from «Проекты» to «Чаты». A
    chat takes its model once, as it is opened; read anew, it is not opened."""
    opened(app)
    assert app.modelId == "anthropic/claude-opus-5-5"
    app.chooseModel("llama-swap/coder")  # the next message is for the local one
    app.openChat("c1")  # a click on the same chat
    wait_until(lambda: not app.bg.busy)
    assert app.modelId == "llama-swap/coder"  # the old code: Claude Opus again
    app._on_connected(False)
    app._on_connected(True)
    wait_until(lambda: not app.bg.busy)
    assert app.modelId == "llama-swap/coder"
    app.busy.add("c1")  # an answer whose end did not reach the window: «Стоп» finds nothing at the hub
    app.client.cancel = lambda cid: False
    app.stop()
    wait_until(lambda: not app.bg.busy)
    assert not app.busyNow and app.modelId == "llama-swap/coder" and len(app.messages.rows) == 2

    app.setMode("projects")  # the chat stays behind «Проекты»
    app._on_connected(False)
    app._on_connected(True)
    wait_until(lambda: not app.bg.busy)
    assert app.mode == "projects"  # the old code: «Чаты»

    app.setMode("chats")
    app.openChat("c0")  # another chat: it goes on with its model, as before
    wait_until(lambda: not app.bg.busy)
    assert app.modelId == "anthropic/claude-opus-5-5"


def test_a_streamed_answer(app):
    opened(app)
    on = app.on_event
    on(event("chat.run_started", model_id="llama-swap/coder"))
    assert app.busyNow
    live = app.messages.find("live")
    assert live == 2 and app.messages.rows[live]["streaming"]
    on(event("chat.loading", text="llama-swap loading model: coder\n"))
    wait_until(lambda: app.messages.rows[live]["notice"].startswith("Загрузка модели"))
    short = "сейчас свободно 0.4 ГБ видеопамяти из 6 — закройте лишние программы, иначе модель будет работать медленно"
    on(event("chat.loading", text="Done! (0.4s)\n", memory=short))  # other programs hold the memory (38.2)
    wait_until(lambda: app.messages.rows[live]["notice"].endswith("Done! (0.4s)\n" + short))
    on(event("chat.delta", kind="reasoning", text="хм"))
    wait_until(lambda: (app.messages.rows[live]["thinking"] or {}).get("running") is True)
    on(event("chat.delta", kind="content", text="Ответ `код`"))
    wait_until(lambda: app.messages.rows[live]["segments"])
    assert app.messages.rows[live]["thinking"]["running"] is False
    final = {
        "id": 3,
        "role": "assistant",
        "model_id": "llama-swap/coder",
        "content": [{"type": "text", "text": "Ответ"}],
    }
    on(event("chat.message", message=final))
    usage = {"input_tokens": 40, "output_tokens": 2}
    on(event("chat.done", message_id=3, usage=usage, stats={"tok_s": 99.0}, cost_usd=0.0, cancelled=False))
    assert app.messages.find("live") == -1 and app.messages.find("m3") == 2
    assert app.messages.rows[2]["footer"] == "99.0 т/с · 2 ток."
    assert app.currentMeta == "3 сообщения · Coder · $0.0003"  # the subtitle follows the conversation
    assert not app.busyNow
    assert app.sessionText == "Сессия: 42 ток. · $0"


def test_a_run_that_ended_with_no_message_leaves_no_answering_row(app):
    """The «Чаты» audit, step 15 (finding Ч17): «Стоп» before the first word - Claude Code's, and a run stopped while
    it was paused - ends with `chat.done` whose `message_id` is None. The row «отвечает» stayed: the next question
    went under it and its answer was written into that old row, above the question. What such a run had written
    stays, as a cut answer."""
    opened(app)
    on = app.on_event
    on(event("chat.run_started", model_id="llama-swap/coder"))
    assert app.messages.find("live") == 2
    on(event("chat.done", message_id=None, usage={}, stats={}, cancelled=True))
    assert not app.busyNow
    assert [row["key"] for row in app.messages.rows] == ["m1", "m2"]  # the old code: «live» after them
    question = {"id": 3, "role": "user", "model_id": None, "content": [{"type": "text", "text": "ещё раз"}]}
    on(event("chat.message", message=question))
    on(event("chat.run_started", model_id="llama-swap/coder"))
    on(event("chat.delta", kind="content", text="пол"))
    app._render_live()
    # the old code: m1, m2, live, m3 - the answer over its question
    assert [row["key"] for row in app.messages.rows] == ["m1", "m2", "m3", "live"]
    on(event("chat.done", message_id=None, usage={}, stats={}, cancelled=True))  # stopped again, some of it written
    cut = app.messages.rows[-1]
    assert cut["key"].startswith("cut") and cut["markdown"] == "пол" and not cut["streaming"] and len(
        app.messages.rows) == 4  # fmt: skip


def test_an_answer_that_wrote_nothing_up_to_its_limit_says_the_model_looped(app):
    """«Стабилизация» portion 10, step 3 (the live check 2026-11-30; DirectorIssues, problem 57, Б3): gemma4-12b
    wrote 13 780 tokens after a tool's result and showed none of them - the window had an empty answer with «обрезано
    по лимиту» under it. Now an answer with no word and no call, stopped at its limit, says the model seems to have
    looped - live and when the chat is opened again; one with text cut at its limit says what it said before."""
    opened(app)
    on = app.on_event
    on(event("chat.run_started", model_id="llama-swap/coder"))
    empty = {"id": 3, "role": "assistant", "model_id": "llama-swap/coder", "content": [{"type": "text", "text": ""}]}
    on(event("chat.message", message=empty))
    usage = {"input_tokens": 2604, "output_tokens": 13780}
    on(event("chat.done", message_id=3, usage=usage, stats={}, cost_usd=0.0, cancelled=False, stop_reason="length"))
    footer = app.messages.rows[app.messages.find("m3")]["footer"]
    assert "зациклилась" in footer and "обрезано по лимиту" not in footer, footer  # the old code: «обрезано по лимиту»
    kept = {**empty, "usage": {**usage, "stop_reason": "length"}}
    assert "зациклилась" in rows.assistant_row(kept, {})["footer"]  # opened again
    said = {**kept, "content": [{"type": "text", "text": "Половина ответа"}]}
    assert rows.assistant_row(said, {})["footer"].endswith("обрезано по лимиту")
    called = {**kept, "content": [{"type": "tool_call", "id": "c1", "name": "write_file", "input": {}}]}
    assert "зациклилась" not in rows.assistant_row(called, {})["footer"]
    stopped = {**kept, "usage": {**kept["usage"], "cancelled": True}}
    assert "зациклилась" not in rows.assistant_row(stopped, {})["footer"]


def test_an_answer_the_hub_lost_does_not_keep_the_chat_busy(app):
    """The hub restarted (or stopped) mid-answer: no chat.done or chat.error ever comes. The chat was "answering"
    forever, sending stopped instead of sending, until the window restarted."""
    opened(app)
    app.on_event(event("chat.run_started", model_id="llama-swap/coder"))
    app.on_event(event("chat.delta", kind="content", text="половина ответа"))
    app._render_live()
    assert app.busyNow
    app._on_connected(False)
    app._on_connected(True)  # back: the hub's status lists no running chat
    wait_until(lambda: not app.busyNow)
    wait_until(lambda: not app.bg.busy)  # the chat is read again, too: the mark survives that, whatever came first
    assert app.messages.find("live") == -1
    assert app.messages.rows[-1]["role"] == "error" and "прервался" in app.messages.rows[-1]["text"]
    assert sum(row["role"] == "error" for row in app.messages.rows) == 1
    assert not app.live and app._stale_runs == set() and app._interrupted == set()
    for status_first in (True, False):  # the status and the chat come back in either order
        app.on_event(event("chat.run_started", model_id="llama-swap/coder"))
        app._stale_runs = {"c1"}
        steps = [lambda: app._show_status({**STATUS, "busy": []}),
                 lambda: app._show_conversation("c1", copy.deepcopy(HISTORY))]  # fmt: skip
        for step in steps if status_first else steps[::-1]:
            step()
        assert [row["role"] for row in app.messages.rows] == ["user", "assistant", "error"], status_first
        assert not app.busyNow and not app._interrupted

    app.on_event(event("chat.run_started", model_id="llama-swap/coder"))
    app.on_event(event("chat.delta", kind="content", text="ещё"))
    app.refresh_status()  # a run that started after the break is the hub's: a status does not end it
    wait_until(lambda: not app.bg.busy)
    assert app.busyNow
    send(app, "hub.stopping", {})
    assert not app.busyNow and app.messages.find("live") == -1


def test_an_answer_that_ended_while_the_link_was_down_is_not_called_cut(app):
    """The «Чаты» audit, step 15 (finding Ч16): the link to the hub broke with the hub alive and the answer ended
    meanwhile. Back, the answer was marked as one the break had caught, its message and its end were replayed - and
    the hub's status, saying the chat is free, drew «Ответ прервался: хаб остановился.» under the whole answer: an
    answer's own end did not take that mark off."""
    opened(app)
    on = app.on_event
    on(event("chat.run_started", model_id="llama-swap/coder"))
    on(event("chat.delta", kind="content", text="половина"))
    app._render_live()
    app._on_connected(False)
    final = {"id": 3, "role": "assistant", "model_id": "llama-swap/coder", "content": [{"type": "text", "text": "Всё"}]}
    app.client.histories["c1"] = {**HISTORY, "messages": [*HISTORY["messages"], final]}
    app._on_connected(True)  # back: the status and the chat are asked for, and the hub replays what the break hid
    on(event("chat.message", message=final))
    on(event("chat.done", message_id=3, usage={}, stats={}))
    wait_until(lambda: not app.bg.busy)
    assert [row["key"] for row in app.messages.rows] == ["m1", "m2", "m3"]  # the old code: an error row after them
    assert not app.busyNow and app._stale_runs == set() and app._interrupted == set()

    # the status may come back before the replay does: the card it draws goes when the answer's own end comes
    on(event("chat.run_started", model_id="llama-swap/coder"))
    on(event("chat.delta", kind="content", text="половина"))
    app._render_live()
    app._on_connected(False)
    last = {**final, "id": 4}
    app.client.histories["c1"] = {**HISTORY, "messages": [*HISTORY["messages"], final, last]}
    app._on_connected(True)
    app._show_status({**STATUS, "busy": []})  # the chat is free at the hub: the run looks lost
    assert app.messages.rows[-1]["role"] == "error"
    on(event("chat.message", message=last))
    on(event("chat.done", message_id=4, usage={}, stats={}))
    wait_until(lambda: not app.bg.busy)
    # the code before: the card again after m4, put back by the chat's read
    assert [row["key"] for row in app.messages.rows] == ["m1", "m2", "m3", "m4"]
    assert not app.busyNow and app._stale_runs == set() and app._interrupted == set()


def test_a_chat_read_while_its_answer_ended_is_read_again(app):
    """The «Чаты» audit, step 15 (finding Ч3): a chat's history is read on a pool thread, and the answer's last
    message and its end reached the window before that read did - the older history was laid over them: the answer
    was gone, the chat was «busy» again with «ответ идёт…» in its row, and only «Стоп» or a reconnect healed it. Now
    a history older than the chat's events is read again - for a chat just opened and for one read anew alike; and a
    read that says the chat is free frees it here too («busy» was only ever added to)."""
    import threading

    client = app.client

    def ends_while_read(message_id):
        """The hub reads the chat while it answers; the answer's message and end come before that read does."""
        answer = {"id": message_id, "role": "assistant", "model_id": "llama-swap/coder",
                  "content": [{"type": "text", "text": "Ответ"}]}  # fmt: skip
        before = client.histories.get("c1", HISTORY)
        client.histories["c1"] = {**before, "busy": True}
        send(app, "chat.run_started", {"conversation_id": "c1", "model_id": "llama-swap/coder"})
        client.slow, reads = threading.Event(), len(client.read)
        app.openChat("c1")
        wait_until(lambda: len(client.read) == reads + 1)  # read: the chat answers, the answer is not there yet
        client.histories["c1"] = {**before, "messages": [*before["messages"], answer]}  # what the hub has from now
        send(app, "chat.message", {"conversation_id": "c1", "message": answer})
        send(app, "chat.done", {"conversation_id": "c1", "message_id": message_id, "usage": {}, "stats": {}})
        held, client.slow = client.slow, None
        held.set()
        wait_until(lambda: not app.bg.busy)
        shown = [(row["key"], row.get("notice") or "") for row in app.messages.rows][2:]
        # the old code: busy for good, [("live", "ответ идёт…")] in place of the answer
        assert (app.busyNow, shown) == (False, [(f"m{n}", "") for n in range(3, message_id + 1)])
        assert not app.live and client.read[reads:] == ["c1", "c1"]  # read once more, and no more than that

    ends_while_read(3)  # the chat is opened as its answer ends
    ends_while_read(4)  # the open chat is read anew (a click on it, a reconnect) as its next answer ends

    # the list of chats, read as the answer ended, said the chat was answering: the chat's own read says it is free
    app._set_conversations({"conversations": app.conversations, "busy": ["c1"]})
    assert app.busyNow
    app.openChat("c1")
    wait_until(lambda: not app.bg.busy)
    assert not app.busyNow and app.messages.find("live") == -1  # the old code: busy until «Стоп»


def test_a_chat_read_before_its_answers_events_shows_the_answer_once(app):
    """The «Чаты» audit, step 15 (to findings Ч3 and Ч17), the other order: the chat's read comes back with the answer
    whole and the chat free, and only then do the answer's message and its end reach the window (the read and the
    events come by two ways). The message was known by then and left the row that had been writing it alone: that row
    stayed for good on the old code, and after step 15 it ended as a second, cut copy of the answer. A row whose
    message is already shown has said its part."""
    opened(app)
    on = app.on_event
    on(event("chat.run_started", model_id="llama-swap/coder"))
    on(event("chat.delta", kind="content", text="Отв"))
    app._render_live()
    said = [{"type": "text", "text": "Ответ"}]
    final = {"id": 3, "role": "assistant", "model_id": "llama-swap/coder", "content": said}
    app.client.histories["c1"] = {**HISTORY, "messages": [*HISTORY["messages"], final]}
    app.openChat("c1")  # a click on it, the link back: the hub has the whole answer already
    wait_until(lambda: not app.bg.busy)
    on(event("chat.message", message=final))
    on(event("chat.done", message_id=3, usage={"output_tokens": 2}, stats={"tok_s": 9.0}, cost_usd=0.0))
    # step 15's code before this: m1, m2, m3 and «cut1» with «Отв»; the code before step 15: m1, m2, m3, live
    assert [row["key"] for row in app.messages.rows] == ["m1", "m2", "m3"] and not app.busyNow
    assert "9.0 т/с" in app.messages.rows[2]["footer"]


def test_the_answer_after_a_tool_step_keeps_its_model(app):
    """The step with the tool calls is a message of its own; the answer that follows is the same run's: its
    author is that model, not a nameless cloud one."""
    opened(app)
    app.on_event(event("chat.run_started", model_id="llama-swap/coder"))
    step = {"id": 3, "role": "assistant", "model_id": "llama-swap/coder",
            "content": [{"type": "tool_call", "id": "t1", "name": "read_file", "input": {"path": "a.py"}}]}  # fmt: skip
    app.on_event(event("chat.message", message=step))
    app.on_event(event("chat.delta", kind="content", text="дальше"))
    app._render_live()
    live = app.messages.rows[app.messages.find("live")]
    assert live["author"] == "Coder" and live["local"]


def test_a_paragraphs_words_keep_their_size_while_the_answer_streams(app):
    """«Стабилизация» 2026-11-27, «слова в абзаце растут»: a piece of an answer ending in a line of «-» or «=» alone -
    «Вот варианты:\\n-» - is a heading in markdown (setext): the paragraph's words grew to 125 % and, with «- первый»,
    went back. While it streams that line waits for its next word; a heading written so stays one once the answer is
    there whole, and an answer cut off keeps its last line."""
    opened(app)
    app.on_event(event("chat.run_started", model_id="llama-swap/coder"))

    def shown():
        app._render_live()
        return "".join(s["html"] for s in app.messages.rows[app.messages.find("live")]["segments"])

    for piece, heading in (("Вот варианты:\n-", "<h2"), ("Итог\n=", "<h1"), ("Итог\n  ---  ", "<h2")):
        app.live[app.current].text = piece
        html = shown()
        assert heading not in html and ("Вот варианты:" in html or "Итог" in html), (piece, html)
    app.live[app.current].text = "Вот варианты:\n- первый\n- второй"
    html = shown()
    assert "<h2" not in html and "<li" in html and "первый" in html
    live = {**app.messages.rows[app.messages.find("live")], "markdown": "Итог\n="}  # a theme switch meanwhile
    assert live["streaming"] and "<h1" not in "".join(s["html"] for s in rows.restyled(live)["segments"])
    assert "<h1" in rows.segments("Итог\n=")[0]["html"]  # whole: a heading
    app.live[app.current].text = "Итог\n="
    shown()
    app._drop_live_row()  # cut off: what came stays, whole
    assert "<h1" in app.messages.rows[-1]["segments"][0]["html"]


def test_parallel_calls_each_get_their_result(app):
    """Claude Code stores parallel calls as separate messages; one tool message answers them all, by id."""

    def call(mid, cid, path):
        block = {"type": "tool_call", "id": cid, "name": "read_file", "input": {"path": path}}
        return {"id": mid, "role": "assistant", "model_id": "llama-swap/coder", "content": [block]}

    results = {"id": 12, "role": "tool", "model_id": None, "content": [
        {"type": "tool_result", "id": "a", "name": "read_file", "output": "A", "error": False},
        {"type": "tool_result", "id": "b", "name": "read_file", "output": "B", "error": False}]}  # fmt: skip
    shown = rows.rows_for([call(10, "a", "a.py"), call(11, "b", "b.py"), results], {})
    assert [(t["state"], t["output"]) for row in shown for t in row["tools"]] == [("ok", "A"), ("ok", "B")]

    opened(app)  # the same live: each step's calls stay in their own row
    app.on_event(event("chat.run_started", model_id="llama-swap/coder"))
    app.on_event(event("chat.message", message=call(10, "a", "a.py")))
    app.on_event(event("chat.message", message=call(11, "b", "b.py")))
    app.on_event(event("chat.message", message=results))
    states = [t["state"] for row in app.messages.rows for t in row.get("tools") or []]
    assert states == ["ok", "ok"]


def test_an_answer_cut_at_the_step_limit_says_so(app):
    """31.3 (live, 2026-11-08): `coder` building an app hit the step limit mid-work - the answer ended on a refused
    call, with no text, and the window said nothing. A card says so in plain words now, live and when the chat is
    opened again; an answer the model went on to give after the refusal needs none."""
    from hub.chat import STEP_LIMIT

    block = {"type": "tool_call", "id": "a", "name": "run_command", "input": {"command": "x"}}
    call = {"id": 10, "role": "assistant", "model_id": "llama-swap/coder", "content": [block]}
    refused = {"id": 11, "role": "tool", "model_id": None, "content": [
        {"type": "tool_result", "id": "a", "name": "run_command", "output": STEP_LIMIT, "error": True}]}  # fmt: skip
    shown = rows.rows_for([call, refused], {})
    assert [r["role"] for r in shown] == ["assistant", "error"]
    assert shown[-1]["title"] == "Модель остановилась на пределе шагов" and "продолжай" in shown[-1]["hint"]
    answer = {"id": 12, "role": "assistant", "model_id": "llama-swap/coder",
              "content": [{"type": "text", "text": "Готово"}]}  # fmt: skip
    assert [r["role"] for r in rows.rows_for([call, refused, answer], {})] == ["assistant", "assistant"]

    opened(app)  # live: chat.done says the answer was cut
    app.on_event(event("chat.run_started", model_id="llama-swap/coder"))
    app.on_event(event("chat.message", message=call))
    app.on_event(event("chat.message", message=refused))
    app.on_event(event("chat.done", message_id=10, limited=True, usage={}, stats={}))
    last = app.messages.rows[-1]
    assert last["role"] == "error" and last["title"] == "Модель остановилась на пределе шагов"


def test_claude_codes_folder_shows_over_the_composer(app):
    """31.7 (the user's choice, 2026-11-08): what Claude Code made in a chat with no project lay in a folder the
    window never showed. A bar over the composer says how many files, the newest by name, and opens the folder;
    it is read again when an answer ends, and another chat has its own (or none)."""
    from app.ui import chat_folder

    folder = "C:/data/claude-code/chats/c1"
    files = [{"path": p, "size": 10} for p in ("site/index.html", "style.css", "README.md", "logo.svg")]
    app.client.folders = {"c1": {"path": folder, "files": files[:1], "count": 1, "truncated": False}}
    opened(app)
    wait_until(lambda: app.chat_folder.shown)
    assert app.chat_folder.summary == "Папка чата · 1 файл: index.html" and app.chat_folder.path == folder
    app.client.folders["c1"] = {"path": folder, "files": files, "count": 4, "truncated": False}
    app.on_event(event("chat.done", message_id=2, usage={}, stats={}))
    wait_until(lambda: "4 файла" in app.chat_folder.summary)
    assert app.chat_folder.summary == "Папка чата · 4 файла: index.html, style.css, README.md…"
    five = chat_folder.summary({"count": 5, "files": files})
    assert five == "Папка чата · 5 файлов: index.html, style.css, README.md…"
    app.chat_folder.copyPath()
    assert app._clipboard().text() == folder
    app.newChat()  # another chat: not this folder
    assert not app.chat_folder.shown


def test_a_new_message_is_not_a_chat_switch(app):
    """The line under the title changes with every message; only another chat resets the view's place (the
    reader scrolled up was pulled to the bottom by each step) and the composer's suggestions."""
    opened(app)
    switches = []
    app.currentChanged.connect(lambda: switches.append(1))
    user = {"id": 5, "role": "user", "model_id": None, "content": [{"type": "text", "text": "ещё вопрос"}]}
    app.on_event(event("chat.message", message=user))
    app.on_event(event("chat.titled", title="Новое имя"))
    assert switches == [] and app.currentTitle == "Новое имя" and app.currentMeta.startswith("3 сообщения")
    app.openChat("c2")
    assert switches == [1]


def test_a_slow_render_is_rendered_less_often(app, monkeypatch):
    """A long answer costs more to render: the next render waits RENDER_SHARE times as long, up to a limit, so the
    window never spends all its time on it (it froze on long answers)."""
    from app.ui import controller

    opened(app)
    app.on_event(event("chat.run_started", model_id="llama-swap/coder"))
    app._render_live()
    assert app._render_timer.interval() == controller.RENDER_INTERVAL_MS  # a quick render: the usual pace
    took = []

    def slow():  # how long it really took: a sleep of 0.05 s took 0.185 s on GitHub's Mac (M1.7)
        started = time.perf_counter()
        time.sleep(0.05)
        took.append(time.perf_counter() - started)

    monkeypatch.setattr(app, "_render_live_row", slow)
    app._render_live()

    def paced(seconds: float) -> int:  # the interval after a render of `seconds`
        return min(controller.RENDER_INTERVAL_MAX_MS, round(seconds * 1000 * controller.RENDER_SHARE))

    # the window's own measure holds the call too: up to 30 ms more on a busy machine
    assert paced(took[0]) <= app._render_timer.interval() <= paced(took[0] + 0.03)
    monkeypatch.setattr(app, "_render_live_row", lambda: time.sleep(0.4))
    app._render_live()
    assert app._render_timer.interval() == controller.RENDER_INTERVAL_MAX_MS


def test_the_apps_own_fonts_and_icons(qapp):
    """Inter and JetBrains Mono come with the app (nothing installed into Windows); every icon the window names
    exists and draws - Lucide's files, a few of the app's own."""
    import re
    from pathlib import Path

    from PySide6.QtCore import QByteArray
    from PySide6.QtSvg import QSvgRenderer

    from app.ui import icons
    from app.ui.theme import Theme, load_fonts

    assert {"Inter", "JetBrains Mono"} <= set(load_fonts())
    theme = Theme("dark")
    assert (theme.uiFont, theme.monoFont) == ("Inter", "JetBrains Mono")
    qml = "\n".join(p.read_text(encoding="utf-8") for p in Path("app/ui/qml").glob("*.qml"))
    named = set(re.findall(r"\b(?:name|iconName):\s*\"([a-z-]+)\"", qml))
    named |= {row[2] for row in commands.ACTIONS}
    assert named and named <= icons.NAMES, named - icons.NAMES
    for name in icons.NAMES:
        drawn = QSvgRenderer(QByteArray(icons.svg(name, "#ff0000").encode()))
        assert drawn.isValid(), name
    assert 'stroke-width="1.75"' in icons.svg("shield", "#ff0000") and "currentColor" not in icons.svg("key", "#1")


def test_the_menu_bars_icon_is_the_logos_strokes(qapp):
    """The macOS plan, M1.6: a Mac's menu bar draws an app's icon in one colour from its shape - black on a light bar,
    white on a dark one (a template image); the logo, white inside its bubble, would stand there as a white blot on a
    dark bar. On a Mac the tray's icon is the logo's strokes alone, as a mask; Windows' notification area keeps the
    logo in colour."""
    from app.ui import brand, notify

    image = brand.strokes(512)
    for x, y in ((150, 380), (256, 100), (30, 30)):  # white inside the bubble, transparent around it
        assert image.pixelColor(x, y).alpha() == 0, (x, y)
    stroke = image.pixelColor(256, 250)  # the logo's blue line
    assert stroke.alpha() > 200 and (stroke.red(), stroke.green(), stroke.blue()) == (0, 0, 0)
    assert brand.menu_bar_icon().isMask() and not brand.menu_bar_icon().isNull()
    assert notify.tray_icon().isMask() == (sys.platform == "darwin")


def test_code_colours_are_kept_per_theme():
    """Finished code blocks of a streamed answer are coloured once (a cache), but a theme switch colours anew."""
    from app import render

    first = render.highlight_code("def f():\n    return 1", "python")
    assert render.highlight_code("def f():\n    return 1", "python") is first  # the same string: from the cache
    before = palette.current()
    palette.use(palette.LIGHT if before is palette.DARK else palette.DARK)
    try:
        assert render.highlight_code("def f():\n    return 1", "python") != first
    finally:
        palette.use(before)
    assert all(set(s) == {"kind", "lang", "html", "code"} for s in rows.segments("text\n\n```py\nx\n```\n\nmore"))


def test_refusal_is_a_row_with_its_cost(app):
    opened(app)
    app.on_event(event("chat.run_started", model_id="x"))
    payload = {"detail": "Claude declined.", "refusal": True, "cost_usd": 0.002, "usage": {"output_tokens": 5}}
    app.on_event(event("chat.error", **payload))
    error = app.messages.rows[-1]
    assert error["role"] == "error" and "$0.0020" in error["text"]
    assert app.messages.find("live") == -1
    assert app.sessionText == "Сессия: 5 ток. · $0.0020"


def test_an_error_in_a_chat_that_is_not_open_is_said_and_shown_when_it_is_opened(app):
    """The «Чаты» audit, Ч2: an answer's error drew its card only in the chat open at that moment; in another chat
    it was shown nowhere - the question stayed with nothing under it, then and whenever the chat was opened. Now the
    window says in whose chat the error is, and the chat's read (the hub says the error its last answer ended with)
    puts the card under the question - once: over the card the event drew, too, and not while an answer is written."""
    opened(app)
    app.on_event({"type": "chat.error", "payload": {"conversation_id": "c0", "detail": "llama-swap: 502"}})
    assert app.flashError and "Старый" in app.flashText, app.flashText
    assert [r["role"] for r in app.messages.rows].count("error") == 0  # not the open chat's
    refused = {"detail": "Claude declined.", "refusal": True, "cost_usd": 0.002, "ts": "2026-12-05T10:00:00.000Z"}
    app.client.histories["c0"] = {**HISTORY, "id": "c0", "title": "Старый", "messages": HISTORY["messages"][:1],
                                  "error": refused}  # fmt: skip
    app.openChat("c0")
    wait_until(lambda: not app.bg.busy and len(app.messages.rows) == 2)
    card = app.messages.rows[-1]
    assert card["role"] == "error" and "Claude declined." in card["text"] and "$0.0020" in card["text"]
    app.openChat("c0")  # read anew in its place: the card is there once
    wait_until(lambda: not app.bg.busy)
    assert [r["role"] for r in app.messages.rows] == ["user", "error"]

    # the open chat: the event draws the card, and the chat's read after it does not draw a second one
    app.client.histories["c1"] = {**HISTORY, "messages": HISTORY["messages"][:1]}
    app.openChat("c1")
    wait_until(lambda: not app.bg.busy and len(app.messages.rows) == 1)
    app.on_event(event("chat.run_started", model_id="x"))
    app.on_event(event("chat.error", detail="llama-swap: 502"))
    drawn = app.messages.rows[-1]["key"]
    app.client.histories["c1"] = {**app.client.histories["c1"], "error": {"detail": "llama-swap: 502"}}
    app.openChat("c1")
    wait_until(lambda: not app.bg.busy)
    assert [(r["role"], r["key"]) for r in app.messages.rows][1:] == [("error", drawn)]

    # an answer is being written (the read is older than its start): the last one's error is not put under it
    app.on_event(event("chat.run_started", model_id="x"))
    app.openChat("c1")
    wait_until(lambda: not app.bg.busy)
    assert app.messages.rows[-1]["key"] == "live" and "error" not in [r["role"] for r in app.messages.rows]


def test_budget_question_then_confirmed_send(app):
    app.client.over_budget = True
    app.chooseModel("anthropic/claude-opus-5-5")
    app.send("дорогой вопрос")
    wait_until(lambda: bool(app.question))
    assert app.question["title"] == "Бюджет исчерпан"
    assert "$10.40 из $10.00" in app.question["text"]
    app.answer(True)
    wait_until(lambda: app.client.sent)
    assert app.client.sent == [("c2", "дорогой вопрос", "anthropic/claude-opus-5-5", "medium", True)]
    assert app.question == {}


def test_declining_the_budget_restores_the_draft_and_removes_the_new_chat(app):
    drafts = []
    app.draftRestored.connect(drafts.append)
    app.client.over_budget = True
    app.chooseModel("anthropic/claude-opus-5-5")
    app.send("дорогой вопрос")
    wait_until(lambda: bool(app.question))
    app.answer(False)
    wait_until(lambda: app.client.deleted == ["c2"])
    assert drafts == ["дорогой вопрос"] and app.client.sent == []


def held_sends(client):
    """The stand-in's `send` waits for the returned gate: the hub has not answered the POST yet."""
    import threading

    gate, real = threading.Event(), client.send

    def held(*args, **kwargs):
        gate.wait(5)
        return real(*args, **kwargs)

    client.send = held
    return gate


def test_a_chat_whose_turn_ended_before_the_hub_took_the_message_is_not_busy(app):
    """«План исправлений мелочей», step О2 а: `_sent` put the chat among the busy ones by the answer to the POST - the
    turn's `chat.error` (or `chat.done`), come before it over the events' link, left the chat «отвечает» for good."""
    opened(app)
    gate = held_sends(app.client)
    app.send("вопрос")
    app.on_event(event("chat.run_started", model_id="anthropic/claude-opus-5-5"))
    app.on_event(event("chat.error", detail="llama-swap: 502"))
    assert not app.busyNow
    gate.set()
    wait_until(lambda: not app.bg.busy and not app.sendingNow)
    assert not app.busyNow  # the old code: busy, with no run going at the hub


def test_a_new_chat_made_for_a_message_is_removed_when_the_resend_after_the_budget_fails(app):
    """«План исправлений мелочей», step О2 б: after the budget's question «Отправить» sends the message again to the
    chat made for it; when that send failed too, nothing removed the chat - it stayed, empty, in the list."""
    client = app.client
    real = client.send

    def refusing(cid, text, model_id, effort, confirm_over_budget=False, files=None):
        if confirm_over_budget:
            raise HubError("сервис не ответил")
        return real(cid, text, model_id, effort, confirm_over_budget, files)

    client.send, client.over_budget = refusing, True
    drafts = []
    app.draftRestored.connect(drafts.append)
    app.chooseModel("anthropic/claude-opus-5-5")
    app.send("дорогой вопрос")
    wait_until(lambda: bool(app.question))
    app.answer(True)
    wait_until(lambda: not app.bg.busy and not app.sendingNow)
    assert client.deleted == ["c2"]  # the old code: []
    assert drafts == ["дорогой вопрос"] and app.current is None


def test_files_of_a_message_that_did_not_go_out_go_back_to_its_own_chat(app, tmp_path):
    """«План исправлений мелочей», step О2 в: the files of a message that failed came back into whatever chat was open
    then - the window had one list of them. They wait for the chat they were sent from."""
    paper = tmp_path / "отчёт.txt"
    paper.write_bytes(b"x")
    opened(app)
    app.attachFiles([str(paper)])
    gate = held_sends(app.client)
    app.client.over_budget = False  # the hub refuses this one: a budget's hard limit
    app.send("вот файл")
    assert app.attachments == []
    app.openChat("c0")
    gate.set()
    wait_until(lambda: not app.bg.busy and app.current == "c0")
    assert app.attachments == []  # the old code: the file in «Старый»'s composer
    app.openChat("c1")
    assert [f["name"] for f in app.attachments] == ["отчёт.txt"]


def test_blocks_opened_by_hand_stay_open_when_the_chat_is_read_anew(app):
    """«План исправлений мелочей», step О3 г: the open chat read anew (the link back, a click on it in the list) put
    each row's thinking and tool calls back as the history makes them - closed: what the reader had opened shut."""
    opened(app)
    app.toggleThinking(1)
    reads = len(app.client.read)
    app._read_chat("c1")
    wait_until(lambda: len(app.client.read) > reads and not app.bg.busy)
    assert app.messages.rows[1]["thinking"]["open"] is True  # the old code: False
    app.openChat("ct")
    wait_until(lambda: len(app.messages.rows) == 3 and not app.bg.busy)
    app.toggleTool(1, 0)
    reads = len(app.client.read)
    app._read_chat("ct")
    wait_until(lambda: len(app.client.read) > reads and not app.bg.busy)
    assert [t["open"] for t in app.messages.rows[1]["tools"]] == [True, False]  # the old code: [False, False]


def test_the_chat_lists_dot_follows_the_busy_chats(app):
    """«План исправлений мелочей», step О3 д: the list of chats was made anew only on `chatsChanged`; the hub's status
    and a chat's read change which chats answer with `busyChanged` alone - the dot stayed as it was."""
    app._show_status({**STATUS, "busy": ["c1"]})
    assert next(r for r in app.chat_list.rows if r["key"] == "c1")["busy"] is True  # the old code: False
    app._show_status({**STATUS, "busy": []})
    assert next(r for r in app.chat_list.rows if r["key"] == "c1")["busy"] is False


def test_a_model_chosen_while_the_chat_is_read_stays_chosen(app):
    """«План исправлений мелочей», step О3 е: a chat opened goes on with its last answer's model - and a model chosen
    while its history was still on its way was replaced by that one when it came: the next message went to it."""
    import threading

    app.client.slow = threading.Event()
    app.openChat("c1")  # its last answer is Claude Opus 5.5's
    app.chooseModel("llama-swap/coder")
    app.client.slow.set()
    wait_until(lambda: len(app.messages.rows) == 2 and not app.bg.busy)
    assert app.modelId == "llama-swap/coder"  # the old code: anthropic/claude-opus-5-5
    app.openChat("c0")  # opened with nothing chosen meanwhile: its last answer's model, as before
    wait_until(lambda: app.current == "c0" and not app.bg.busy)
    app.openChat("c1")
    wait_until(lambda: app.current == "c1" and not app.bg.busy)
    assert app.modelId == "anthropic/claude-opus-5-5"


def test_a_new_chats_first_message_on_its_way_holds_the_next(app):
    """The «Чаты» audit, step 17 (finding Ч11): the window had no «is being sent». In a new chat a second Enter before
    the hub answered the first (with files that is seconds) made a second chat; so did a goal's card asking for the
    chat meanwhile. Now the chat a message is on its way to holds the next message - its words stay in the input -
    and whoever needs the new chat meanwhile gets the one being made."""
    import threading

    client = app.client
    client.own_ids, client.making = True, threading.Event()
    restored = []
    app.draftRestored.connect(restored.append)
    app.send("первое")
    wait_until(lambda: client.created == 1)
    app.send("второе")  # Enter again before the hub answered
    held, client.making = client.making, None
    held.set()
    wait_until(lambda: not app.bg.busy)
    # the old code: two chats, «второе» sent to the second one
    assert (client.created, [sent[:2] for sent in client.sent]) == (1, [("c2", "первое")])
    assert restored == ["второе"] and app.current == "c2" and not app.sendingNow

    app.newChat()  # a goal before any message has the chat made, too: one chat for all that ask meanwhile
    client.making, got = threading.Event(), []
    app.ensure_chat(got.append, got.append)
    assert app.sendingNow
    app.ensure_chat(got.append, got.append)
    app.send("и сообщение")
    held, client.making = client.making, None
    held.set()
    wait_until(lambda: not app.bg.busy)
    assert client.created == 2 and got == ["c3", "c3"] and len(client.sent) == 1
    assert restored == ["второе", "и сообщение"] and app.current == "c3" and not app.sendingNow

    app.newChat()  # and the other way round: the chat is being made for a message when the goal's card asks for it
    client.making = threading.Event()
    app.send("сначала сообщение")
    app.ensure_chat(got.append, got.append)
    held, client.making = client.making, None
    held.set()
    wait_until(lambda: not app.bg.busy)
    assert client.created == 3 and got[2:] == ["c4"] and app.current == "c4" and not app.sendingNow
    del got[2:]

    app.newChat()  # the chat could not be made: all that asked for it hear so, and the new chat is free again
    client.create_conversation = lambda **_: (_ for _ in ()).throw(HubError("хаб занят"))
    app.ensure_chat(got.append, got.append)
    app.ensure_chat(got.append, got.append)
    wait_until(lambda: not app.bg.busy)
    assert [str(e) for e in got[2:]] == ["хаб занят", "хаб занят"] and not app.sendingNow and app.current is None


def test_a_message_that_did_not_go_out_comes_back_to_its_own_chat(app):
    """The «Чаты» audit, step 17 (finding Ч11): the text of a message the hub refused came back only into an empty
    input of whatever chat was open by then - words typed meanwhile cost the message, and after a switch it landed
    in another chat. It comes back to the chat it was written in, before what was typed there since."""
    restored = []
    app.draftRestored.connect(restored.append)
    opened(app)
    app.client.over_budget = False  # the hub refuses: a budget's hard limit
    app.send("вопрос")
    app.keepDraft("мысль вдогонку")  # typed before the refusal came
    wait_until(lambda: not app.bg.busy)
    # the old code: «вопрос» alone, for an input that had to be empty to take it
    assert restored == ["вопрос\nмысль вдогонку"] and app.draftFor("c1") == "вопрос\nмысль вдогонку"
    assert not app.sendingNow
    app.keepDraft("")
    app.send("другой вопрос")
    app.openChat("c0")  # the user went to another chat before the refusal came
    wait_until(lambda: not app.bg.busy)
    assert len(restored) == 1  # the old code: «другой вопрос» into the input of the other chat
    assert app.draftFor("c1") == "другой вопрос" and app.draftFor("c0") == ""


def test_each_chat_keeps_its_draft_through_switches_and_a_restart(app, tmp_path):
    """The composer's text is the open chat's draft (D46): another chat has its own, a new chat too, and app.ini keeps
    them all - a crash or a restart loses at most the last moment of typing."""
    app.keepDraft("для нового чата")
    opened(app)
    assert app.draftFor("c1") == "" and app.draftFor("") == "для нового чата"
    app.keepDraft("про первый")
    app.newChat()
    assert app.draftFor(app.currentId) == "для нового чата" and app.draftFor("c1") == "про первый"
    wait_until(lambda: not app._drafts_timer.isActive())  # saved a moment after the last key
    again = Controller(data_paths().ensure(), QSettings(str(tmp_path / "app.ini"), QSettings.Format.IniFormat),
                       app.theme)  # fmt: skip
    assert again.draftFor("c1") == "про первый" and again.draftFor("") == "для нового чата"

    app.askDeleteChat("c1")  # a deleted chat's draft goes with it
    app.answer(True)
    wait_until(lambda: app.client.deleted == ["c1"])
    assert app.draftFor("c1") == ""

    app.keepDraft("")  # sent from a new chat: the composer let its text go, and the next words are typed at once
    app.send("вопрос")
    app.keepDraft("следующий")
    wait_until(lambda: app.current == "c2")
    assert app.draftFor("c2") == "следующий" and app.draftFor("") == ""  # they belong to the chat made for it


def test_the_composer_shows_each_chats_draft(qapp):
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        area = item_named(quick.window.contentItem(), "composerInput")
        area.setProperty("text", "начал писать")
        opened(app)
        assert area.property("text") == ""
        area.setProperty("text", "в первом чате")
        app.newChat()
        assert area.property("text") == "начал писать"
        app.openChat("c1")
        assert area.property("text") == "в первом чате"
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_closed_window_leaves_no_drafts_thread(qapp):
    """ВО90: late in a full run more than 100 «drafts_0» threads were alive - each closed window's code editor kept
    its disk worker (the close even made it, waiting for the drafts' work), and faulthandler, which writes at most 100
    threads, newest first, showed neither the main thread nor the test of a crash. A closed window ends it."""
    import threading

    from app.ui.main import QuickApp

    def drafts():
        return {t for t in threading.enumerate() if t.name.startswith("drafts") and t.is_alive()}

    before = drafts()
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    quick.controller.attach(FakeClient(), start_events=False)
    wait_until(lambda: not quick.controller.bg.busy)
    quick.close()  # the window object itself is still held here, as whatever kept the closed ones
    deadline = time.monotonic() + 2
    while drafts() - before and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not drafts() - before, [t.name for t in drafts() - before]


def test_the_stand_in_hub_answers_what_a_new_window_asks(qapp, caplog):
    """«Мельче» of the internal errors' audit (after ВО78): the tests' FakeClient had no `claude_code_limits` nor
    `gpu`, so every window test logged an AttributeError as a bug of the window's (app/tasks.py) - and a real one did
    not stand out among them. A window that starts asks nothing the stand-in cannot answer."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        quick.controller.attach(FakeClient(), start_events=False)
        wait_until(lambda: not quick.controller.bg.busy)
    finally:
        quick.close()
    assert [r.getMessage() + ": " + (r.exc_text or "") for r in caplog.records if r.name == "app.tasks"] == []


def test_the_stand_in_hub_answers_what_a_window_asks_on_its_clicks(qapp, caplog):
    """«План исправлений мелочей», step О1: the stand-in had no `chat_questions` (asked whenever a chat that answers is
    opened), `continue_answer`, `probe_tools`, `sync_models` nor `telegram_unlink` - each an AttributeError logged as
    the window's bug. A busy chat opened, «Продолжить», «Проверить» tools, «Обновить список», Telegram unlinked."""
    from app.ui.main import QuickApp

    broken = copy.deepcopy(HISTORY) | {"id": "cb"}
    broken["messages"][-1]["usage"] = {"output_tokens": 12, "stop_reason": "broken_off"}
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, client = quick.controller, FakeClient()
        client.histories |= {"c1": {**HISTORY, "busy": True}, "cb": broken}
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.openChat("c1")
        wait_until(lambda: not app.bg.busy and len(app.messages.rows) >= 2)
        app.openChat("cb")
        wait_until(lambda: not app.bg.busy and any(r.get("broken") for r in app.messages.rows))
        app.continueAnswer()
        app.syncModels()
        app.model_setup.open("llama-swap/coder")
        wait_until(lambda: not app.bg.busy)
        app.model_setup.probeTools()
        app.connections.unlinkTelegram()
        wait_until(lambda: not app.bg.busy)
    finally:
        quick.close()
    assert [r.getMessage() + ": " + (r.exc_text or "") for r in caplog.records if r.name == "app.tasks"] == []


def test_the_composer_holds_the_next_message_while_one_is_on_its_way(qapp):
    """The «Чаты» audit, step 17 (finding Ч11), the input itself: Enter while the message before is on its way keeps the
    words in the input (they were sent, into a second chat), and a refused message's words come back before what was
    typed meanwhile (they came back only into an empty input)."""
    import threading

    from PySide6.QtCore import QMetaObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, client = quick.controller, FakeClient()
        client.own_ids, client.making = True, threading.Event()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        composer = item_named(quick.window.contentItem(), "composer")
        area = item_named(composer, "composerInput")
        area.setProperty("text", "первое")
        QMetaObject.invokeMethod(composer, "submit")
        assert area.property("text") == ""
        wait_until(lambda: client.created == 1)
        area.setProperty("text", "второе")
        QMetaObject.invokeMethod(composer, "submit")  # Enter before the hub answered
        assert area.property("text") == "второе"  # the old code: taken, a second chat made for it
        held, client.making = client.making, None
        held.set()
        wait_until(lambda: not app.bg.busy)
        assert client.created == 1 and app.current == "c2" and area.property("text") == "второе"

        area.setProperty("text", "вопрос")
        client.over_budget = False  # the hub refuses this one: a budget's hard limit
        QMetaObject.invokeMethod(composer, "submit")
        area.setProperty("text", "мысль вдогонку")
        wait_until(lambda: not app.bg.busy)
        assert area.property("text") == "вопрос\nмысль вдогонку"  # the old code: «мысль вдогонку», the question gone
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_chat_is_laid_out_off_the_windows_thread(app, monkeypatch):
    """Opening a chat made every message's Markdown and code into rich text on the window's thread: frozen for 0.7 s
    on 1000 messages (D46, step 13.7). The rows are made on the worker thread with the history; a theme switched
    meanwhile has them made again in its colours."""
    import threading

    where = []
    rows_for = rows.rows_for

    def made(*args):
        where.append(threading.current_thread() is threading.main_thread())
        return rows_for(*args)

    monkeypatch.setattr(rows, "rows_for", made)
    opened(app)
    assert where == [False]

    def made_then_switched(*args):
        built = made(*args)
        monkeypatch.setattr(palette, "_current", palette.LIGHT)  # the user switched the theme meanwhile
        return built

    monkeypatch.setattr(rows, "rows_for", made_then_switched)
    app.newChat()
    app.openChat("c1")
    wait_until(lambda: len(app.messages.rows) == 2)
    assert palette.LIGHT.text_soft in app.messages.rows[1]["segments"][0]["html"]


def test_the_language_switch_keeps_the_choice_tells_the_hub_and_opens_the_window_again(app):
    """Settings → «Язык · Language» (10.5): the choice is kept in app.ini, the hub hears it at once (it heard the
    window's language on connect too), and the window opens again - its texts are made as it starts."""
    from app.ui.translator import LANGUAGE_KEY

    assert app.language == "ru" and [(x["id"], x["name"]) for x in app.languages] == [("ru", "Русский"),
                                                                                       ("en", "English")]  # fmt: skip
    assert app.client.languages == ["ru"]  # told on connect
    again = []
    app.restartRequested.connect(lambda: again.append(True))
    app.setLanguage("ru")
    app.setLanguage("xx")
    assert again == [] and app.client.languages == ["ru"]  # the same language, or none AFO speaks: nothing
    app.setLanguage("en")
    assert app.settings.value(LANGUAGE_KEY) == "en" and app.client.languages == ["ru", "en"] and again == [True]


def test_the_language_switch_waits_for_a_silent_hub_a_moment_only(app):
    """The settings' audit, Н20: the language is told to the hub on the window's own thread, at once - the window goes
    next -, and a hub that did not answer held the whole window for the client's 30 s. Now the window waits for it
    a few seconds: the hub hears the language at the next connect anyway."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from app.hub_client import HubClient
    from app.ui.translator import LANGUAGE_KEY

    let_go, heard = threading.Event(), []

    class Silent(BaseHTTPRequestHandler):  # a hub that takes the request and never answers it
        def do_PUT(self):
            heard.append(self.path)
            let_go.wait(40)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Silent)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    again = []
    app.restartRequested.connect(lambda: again.append(True))
    app.client = HubClient(f"http://127.0.0.1:{server.server_address[1]}", "t")
    try:
        started = time.monotonic()
        app.setLanguage("en")
        took = time.monotonic() - started
    finally:
        let_go.set()
        server.shutdown()
        server.server_close()
    assert heard == ["/v1/language"] and again == [True] and app.settings.value(LANGUAGE_KEY) == "en"
    assert took < 5, took  # the old code: 30 s


def test_afos_own_update_from_the_settings(app):
    """Settings → «О программе» (10.4d): a newer AFO said once in the status line, downloaded on a click, installed
    after a question - the window closes and opens again on the new version; a checkout is updated with git."""
    view = app.release_view
    assert view.text == "AFO 0.1.0" and not view.canDownload and not view.canInstall and view.auto
    newer = {
        "latest": "0.2.0",
        "newer": True,
        "size": 88_253_434,
        "checked": "2026-11-05T10:00:00Z",
        "url": "https://github.com/WorBHacker/AFO/releases/tag/v0.2.0",
    }
    app.client.release_state.update(newer)
    view.check()
    wait_until(lambda: view.canDownload)
    assert app.client.release_calls == ["check"] and view.text == "Есть AFO 0.2.0 (84,2 МБ) — у вас 0.1.0"
    assert view.notesUrl.endswith("/v0.2.0") and "0.2.0" in app._flash  # said once, in the status line
    app._set_flash("")
    view.load()
    wait_until(lambda: not app.bg.busy)
    assert app._flash == ""  # the same version is not said again
    view.download()
    wait_until(lambda: view.busy)
    assert view.text.startswith("Скачивается AFO 0.2.0") and not view.canDownload
    send(app, "release.changed", {"job": {"status": "downloading", "version": "0.2.0", "done": 44_000_000,
                                          "total": 88_000_000}})  # fmt: skip
    assert view.progress == 0.5
    ready = {"status": "ready", "version": "0.2.0", "done": 88_000_000, "total": 88_000_000, "file": "x.exe"}
    app.client.release_state["job"] = ready
    send(app, "release.changed", {"job": ready})
    wait_until(lambda: view.canInstall)
    view.install()
    assert app.question["confirm"] == "Установить" and "0.2.0" in app.question["title"]
    app.answer(True)
    wait_until(lambda: "install" in app.client.release_calls)
    view.setAuto(False)
    wait_until(lambda: ("auto", False) in app.client.release_calls)
    # just updated, and a newer one already out (live on 2026-11-05: «AFO обновлена до 0.1.2» hid 0.1.3)
    app.client.release_state["job"] = {"status": "updated", "version": "0.1.0", "from": "0.0.9"}
    view.load()
    wait_until(lambda: view.canDownload)
    assert view.text == "Есть AFO 0.2.0 (84,2 МБ) — у вас 0.1.0"
    # a checkout: the newer version is said, the installer is not offered
    app.client.release_state.update(installed=False, job={"status": "idle"})
    view.load()
    wait_until(lambda: not view.canInstall and "git pull" in view.note)
    assert not view.canDownload


def test_a_newer_release_found_after_a_download_can_be_downloaded_and_the_question_names_the_one_ready(app):
    """The settings' audit, Н16 (the window's part): 0.2.0 downloaded and ready, then a check found 0.3.0 - the sheet
    asked «Установить AFO 0.3.0?» and installed 0.2.0's installer, and 0.3.0 could not be downloaded until 0.2.0 was
    installed. Now the question names the version downloaded, and the newer one is offered beside it."""
    view = app.release_view
    ready = {"status": "ready", "version": "0.2.0", "done": 88_000_000, "total": 88_000_000, "file": "x.exe"}
    app.client.release_state.update(latest="0.3.0", newer=True, size=90_000_000, job=ready)
    view.load()
    wait_until(lambda: not app.bg.busy and view.canInstall)
    assert view.canDownload and view.latest == "0.3.0"  # the old code: no «Скачать» while one is ready
    assert view.text == "AFO 0.2.0 скачана — можно ставить; вышла и AFO 0.3.0"
    view.install()
    assert app.question["title"] == "Установить AFO 0.2.0?"  # the old code: 0.3.0
    app.answer(False)
    app.client.release_state["latest"] = "0.2.0"  # the one downloaded is the newest: nothing more to fetch
    view.load()
    wait_until(lambda: not app.bg.busy and not view.canDownload)
    assert view.canInstall and view.text == "AFO 0.2.0 скачана — можно ставить"


def test_check_for_updates_says_it_goes_and_goes_once(qapp):
    """The settings' audit, Н17 (the window's part): «Проверить обновления» showed nothing while the hub asked GitHub
    (up to 30 s with a slow one), and each click more sent another check - four held all four of the window's
    threads. Now the button says «Проверяю…» and is off until the answer; a click meanwhile sends nothing."""
    import threading

    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    let_go = threading.Event()

    class Slow(FakeClient):
        def release_check(self):
            let_go.wait(10)
            return super().release_check()

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, view = quick.controller, quick.controller.release_view
        client = Slow()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and view.known)
        sheet = quick.window.findChild(QObject, "settingsAbout")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened"))
        button = quick.window.findChild(QObject, "releaseCheck")
        click(quick.window, button)
        click(quick.window, button)
        said = (button.property("text"), button.property("enabled"), view.property("checking"))
        let_go.set()
        wait_until(lambda: not app.bg.busy)
        assert client.release_calls == ["check"]  # the old code: two
        assert said == ("Проверяю…", False, True)
        assert button.property("text") == "Проверить обновления" and button.property("enabled")
        assert quick.warnings == []
    finally:
        let_go.set()
        quick.close()


def test_two_quick_picks_of_the_auto_check_end_as_the_last_one(app):
    """The settings' audit, Н23: each pick of «Проверять обновления сами» went to the hub at once, two quick ones
    side by side - the hub could keep the first, or the window show the first answer after the second. Now one goes
    at a time, the last pick after it; the switch shows the pick at once."""
    import threading

    let_go = threading.Event()
    set_auto = app.client.set_release_auto

    def slow_set_auto(on):
        if on is False:  # the first pick («выкл») is answered slowly
            let_go.wait(10)
        return set_auto(on)

    app.client.set_release_auto = slow_set_auto
    view = app.release_view
    wait_until(lambda: view.known)
    view.setAuto(False)
    view.setAuto(True)
    assert view.auto  # the last pick, shown at once
    let_go.set()
    wait_until(lambda: not app.bg.busy and app.client.release_calls[-1:] == [("auto", True)])
    wait_until(lambda: not app.bg.busy)
    assert [c for c in app.client.release_calls if c[0] == "auto"] == [("auto", False), ("auto", True)]
    assert app.client.release_state["auto"] is True and view.auto


def test_the_about_sheet_with_no_hub_says_so_and_shows_no_auto_check(qapp):
    """The settings' audit, Н18: with no hub, «Проверить обновления» (and the other buttons of «О программе») did
    nothing - not a word - and «Проверять обновления сами» showed «вкл», a state the hub had not said. Now a button
    says the hub is not connected, and the switch shows neither choice and takes no click until the hub has said."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, view = quick.controller, quick.controller.release_view
        sheet = quick.window.findChild(QObject, "settingsAbout")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened"))
        view.check()
        assert app.flashError and "Хаб ещё не подключён" in app.flashText
        auto = quick.window.findChild(QObject, "releaseAuto")
        assert auto.property("value") == "" and not auto.property("enabled")
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy and auto.property("value") == "on")
        assert auto.property("enabled") and view.known
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_about_sheet_says_when_the_window_and_the_hub_are_not_the_same_afo(app):
    """The settings' audit, Н22: «О программе» showed the window's version on top and the hub's update state under it -
    after `git pull` and a restart of the window alone: «AFO 0.1.19 …» and «Есть AFO 0.1.19 — у вас 0.1.18». Now,
    when the two differ, the sheet says both and what to do."""
    from common import __version__

    view = app.release_view
    wait_until(lambda: view.text)
    assert app.client.release_state["current"] == "0.1.0" != __version__  # the hub is another AFO than the window
    assert f"Окно — AFO {__version__}, хаб — AFO 0.1.0" in view.note and "остановите хаб" in view.note
    app.client.release_state["current"] = __version__
    view.load()
    wait_until(lambda: not app.bg.busy and view.note == "")


def test_theme_switch_rerenders_the_html(app):
    """A row's HTML is rendered again in the new theme when the chat view asks for it - a row in sight (24.3)."""
    opened(app)
    app.setTheme("light")
    assert palette.current() is palette.LIGHT
    assert palette.LIGHT.text_soft not in app.messages.rows[1]["segments"][0]["html"]  # not in sight: not yet
    app.restyleRow(1)
    assert palette.LIGHT.text_soft in app.messages.rows[1]["segments"][0]["html"]
    app.restyleRow(1)  # once is enough
    assert app.theme.p["window"] == palette.LIGHT.window
    assert app.settings.value("ui/theme") == "light"


def test_a_theme_switch_renders_again_only_the_rows_in_sight(qapp, monkeypatch):
    """24.3: in a long chat a theme switch renders again the rows on screen and near it at once, the others when the
    scroll comes to them - all at once, 1000 messages held the window 0.66 s."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.setTheme("dark")  # what the switch goes from
        client = FakeClient()
        code = "\n".join(f"total += {n}" for n in range(12))
        messages = []
        for n in range(150):
            messages.append({"id": len(messages) + 1, "role": "user", "model_id": None, "usage": None,
                             "content": [{"type": "text", "text": f"вопрос {n}"}]})  # fmt: skip
            answer = f"Ответ {n}\n\n```python\n{code}\n```"
            messages.append({"id": len(messages) + 1, "role": "assistant", "model_id": "llama-swap/coder",
                             "usage": None, "content": [{"type": "text", "text": answer}]})  # fmt: skip
        client.histories["c1"] = {"id": "c1", "title": "Длинный", "busy": False, "messages": messages}
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.openChat("c1")
        wait_until(lambda: len(app.messages.rows) == 300)
        for _ in range(30):
            QApplication.processEvents()
        made = []
        real = rows.restyled
        monkeypatch.setattr(rows, "restyled", lambda row: made.append(row["key"]) or real(row))
        app.setTheme("light")
        for _ in range(10):
            QApplication.processEvents()

        def light(index: int) -> bool:  # an answer's row: its words in the light theme's colour
            return palette.LIGHT.text_soft in app.messages.rows[index]["segments"][0]["html"]

        assert 0 < len(made) < 40 and light(299) and not light(1)  # the end in sight, the start not
        conversation = next(o for o in quick.window.findChildren(QObject)
                            if o.metaObject().className().startswith("ChatView"))  # fmt: skip
        QMetaObject.invokeMethod(conversation, "positionViewAtBeginning")
        for _ in range(10):
            QApplication.processEvents()
        # the rows in sight at the start too, and the few the list makes on its way as the frames go: not the 300
        # (83-85 on a Mac with the window's other tests in one process, M1.7)
        assert light(1) and len(made) < 100
        assert quick.warnings == []
    finally:
        quick.close()
        quick.theme.setMode("dark")


def test_copy_puts_text_on_the_clipboard(app, clipboard_stand_in):
    app.copy("print(1)")
    assert clipboard_stand_in.text() == "print(1)"
    assert app.flashText == "Скопировано"


# --- the real QML ---


def test_the_qml_window_shows_history_and_a_stream_without_warnings(qapp, tmp_path):
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        app.toggleThinking(1)
        app.on_event(event("chat.run_started", model_id="llama-swap/coder"))
        app.on_event(event("chat.delta", kind="reasoning", text="хм"))
        app.on_event(event("chat.delta", kind="content", text="Ответ\n\n```js\nlet a = 1\n```"))
        wait_until(lambda: app.messages.rows[-1]["segments"])
        app.setTheme("light")
        for _ in range(30):
            QApplication.processEvents()
        image = quick.window.grabWindow()
        assert not image.isNull() and image.width() > 0
        from PySide6.QtCore import QObject

        conversation = next(
            o for o in quick.window.findChildren(QObject) if o.metaObject().className().startswith("ChatView")
        )
        # history with code, a table and an answer being streamed: well over one screen line per message
        assert conversation.property("count") == 3
        assert conversation.property("contentHeight") > 400
        assert quick.warnings == []
    finally:
        quick.close()
        quick.theme.setMode("dark")


def long_chat_with_tools(steps: int = 8) -> dict:
    """A chat like the user's: long answers with reasoning between short questions, steps with many tool calls."""
    messages: list[dict] = []
    for n in range(steps):
        messages.append({"id": len(messages) + 1, "role": "user", "model_id": None, "usage": None,
                         "content": [{"type": "text", "text": f"вопрос {n}"}]})  # fmt: skip
        calls = [{"type": "tool_call", "id": f"c{n}-{k}", "name": "web_fetch", "input": {"url": f"http://x/{k}"}}
                 for k in range(2 + n % 4)]  # fmt: skip
        messages.append({"id": len(messages) + 1, "role": "assistant", "model_id": "llama-swap/coder", "usage": None,
                         "content": [{"type": "reasoning", "text": "думаю " * 200}, *calls]})  # fmt: skip
        messages.append({"id": len(messages) + 1, "role": "tool", "model_id": None, "usage": None,
                         "content": [{"type": "tool_result", "id": c["id"], "name": "web_fetch",
                                      "output": "страница\n" * (5 + n), "error": False} for c in calls]})  # fmt: skip
        body = "\n\n".join(f"Абзац {k}: " + "текст ответа, " * (10 + 25 * (n % 3)) for k in range(1 + n % 5))
        if n % 2:
            body += "\n\n```python\n" + "print('строка')\n" * (3 + 8 * n) + "```"
        messages.append({"id": len(messages) + 1, "role": "assistant", "model_id": "llama-swap/coder", "usage": None,
                         "content": [{"type": "text", "text": body}]})  # fmt: skip
    return {"id": "c1", "title": "Длинный", "busy": False, "messages": messages}


def test_open_reasoning_streams_in_parts_that_add_up_to_it(qapp):
    """Open reasoning shows in parts cut at line ends while it streams, so a tick lays out only the last part (one
    TextEdit of 100k characters laid all of it out on every tick). Read back, the parts are exactly the reasoning.
    Finished, it is one text - a selection goes through it (24.2)."""
    import random

    from PySide6.QtCore import QMetaObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)

        def texts() -> list:
            quick.window.grabWindow()  # a frame: the list lays out (and creates) the rows it shows
            todo, found = [quick.window.contentItem()], []
            while todo:
                item = todo.pop(0)
                todo.extend(item.childItems())
                if item.objectName() == "thinkingParts":
                    found.append([child for child in item.childItems() if child.property("part") is not None])
            return next(p for p in found if p and p[0].property("text").startswith("Старт"))

        def parts() -> list[str]:
            return [item.property("text") for item in texts()]

        app.on_event(event("chat.run_started", model_id="llama-swap/coder"))
        app.on_event(event("chat.delta", kind="reasoning", text="Старт.\n"))
        app._render_live()
        app.toggleThinking(app.messages.find("live"))
        rng, sent = random.Random(3), "Старт.\n"
        for n in range(120):  # lines, blank lines, and a stretch with no line end at all
            piece = rng.choice(["строка рассуждения " * rng.randint(1, 30), "\n", "\n\n", "x" * 900]) + rng.choice(
                ["", "\n"]
            )
            sent += piece
            app.on_event(event("chat.delta", kind="reasoning", text=piece))
            if n % 7 == 0:
                app._render_live()
                quick.window.grabWindow()
        app._render_live()
        for _ in range(5):
            QApplication.processEvents()
        shown = parts()
        assert len(shown) > 3 and "\n".join(shown) == sent
        live = app.messages.find("live")
        app.toggleThinking(live)  # folded and opened again: built anew, the same text
        app.toggleThinking(live)
        for _ in range(5):
            QApplication.processEvents()
        assert "\n".join(parts()) == sent

        # the answer begins: the reasoning is finished - one text, selected through (24.2)
        app.on_event(event("chat.delta", kind="text", text="Ответ."))
        app._render_live()
        for _ in range(5):
            QApplication.processEvents()
        assert parts() == [sent]
        body = next(item for item in texts() if item.property("text") == sent)
        QMetaObject.invokeMethod(body, "selectAll")
        assert body.property("selectedText") == sent

        # finished but longer than WHOLE: still in parts (laid out at once, 100 000 characters took 13 ms)
        long = ("строка рассуждения " * 20 + "\n") * 400
        assert len(long) > 100_000
        app.client.histories["c2"] = {"id": "c2", "title": "Длинное", "busy": False, "messages": [
            {"id": 1, "role": "user", "model_id": None, "usage": None, "content": [{"type": "text", "text": "?"}]},
            {"id": 2, "role": "assistant", "model_id": "llama-swap/coder", "usage": None,
             "content": [{"type": "reasoning", "text": "Старт.\n" + long}, {"type": "text", "text": "Ответ."}]},
        ]}  # fmt: skip
        app.openChat("c2")
        wait_until(lambda: len(app.messages.rows) == 2)
        app.toggleThinking(1)
        for _ in range(5):
            QApplication.processEvents()
        shown = parts()
        assert len(shown) > 10 and "\n".join(shown) == "Старт.\n" + long
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_window_rests_while_an_answer_waits_and_after_it(qapp):
    """24.5: the window draws only when something changes. The pulsing dots were endless animations: the window drew
    ~60 frames a second all through an answer (a dot steps twice a second now). And after an answer in a long chat it
    went on drawing: the list's highlight - unused, but there - crept towards its current row (the first) across
    estimated heights that the answer had moved."""
    from app.ui.main import QuickApp
    from tests.stress.test_chat import answer

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        quick.window.resize(2560, 1400)
        app = quick.controller
        client = FakeClient()
        messages = []
        for n in range(500):
            messages.append({"id": len(messages) + 1, "role": "user", "model_id": None, "usage": None,
                             "content": [{"type": "text", "text": f"Вопрос {n}"}]})  # fmt: skip
            messages.append({"id": len(messages) + 1, "role": "assistant", "model_id": "llama-swap/coder",
                             "usage": None, "content": [{"type": "text", "text": answer(n)}]})  # fmt: skip
        client.histories["c1"] = {"id": "c1", "title": "Длинный", "busy": False, "messages": messages}
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.openChat("c1")
        wait_until(lambda: len(app.messages.rows) == 1000, timeout=30)
        swapped = []
        quick.window.frameSwapped.connect(lambda: swapped.append(1))

        def frames_in_a_second() -> int:
            for _ in range(50):
                QApplication.processEvents()
                time.sleep(0.01)
            swapped.clear()
            began = time.monotonic()
            while time.monotonic() - began < 1:
                QApplication.processEvents()
                time.sleep(0.002)
            return len(swapped)

        assert frames_in_a_second() == 0
        app.on_event(event("chat.run_started", model_id="llama-swap/coder"))
        app.on_event(event("chat.delta", kind="content", text="Ответ идёт"))
        app._render_live()
        assert frames_in_a_second() <= 5  # the answer waits: the sidebar's dot steps
        app.on_event(event("chat.done", message_id=1001))
        app._render_live()
        assert frames_in_a_second() <= 2
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_long_chat_with_tools_rests_at_its_end(qapp):
    """An open chat does nothing while nothing happens. Its rows have very different heights, and those out of view
    were estimates: following the end through positionViewAtEnd() on every contentHeight change moved them, and
    the view re-laid itself out forever (the window ~95% busy, the reader's place drifting)."""
    from PySide6.QtCore import Q_RETURN_ARG, QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.conversations_by_id = {"c1": long_chat_with_tools()}
        client.conversation = lambda cid: copy.deepcopy(client.conversations_by_id["c1"])
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.openChat("c1")
        wait_until(lambda: len(app.messages.rows) > 10)
        view = next(o for o in quick.window.findChildren(QObject) if o.metaObject().className().startswith("ChatView"))

        def gap() -> float:
            direct = Qt.ConnectionType.DirectConnection
            return QMetaObject.invokeMethod(view, "endGap", direct, Q_RETURN_ARG("QVariant"))

        for _ in range(50):
            QApplication.processEvents()
        rest = view.property("contentY")
        for _ in range(50):
            QApplication.processEvents()
            time.sleep(0.002)
        assert view.property("contentY") == rest and abs(gap()) <= 1 and view.property("follow")

        # tool results: a folded one is not laid out, and opening one leaves the other calls' items alone
        import shiboken6

        def texts() -> dict[str, list[int]]:
            found: dict[str, list[int]] = {}
            todo = [quick.window.contentItem()]
            while todo:
                item = todo.pop()
                todo.extend(item.childItems())
                text = item.property("text")
                if isinstance(text, str) and text:
                    found.setdefault(text, []).append(shiboken6.getCppPointer(item)[0])
            return found

        last_step = max(i for i, row in enumerate(app.messages.rows) if row.get("tools"))
        labels = [tool["label"] for tool in app.messages.rows[last_step]["tools"]]
        before = texts()
        output = "страница\nстраница"  # a result itself, not its one-line summary
        assert not any(output in text for text in before)  # every result folded: no output text at all
        app.toggleTool(last_step, 1)
        for _ in range(10):
            QApplication.processEvents()
        after = texts()
        assert sum(output in text for text in after) == 1
        assert after[labels[0]] == before[labels[0]]  # the first call's line is the same item
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_open_chat_read_anew_keeps_the_readers_place(qapp):
    """The «Чаты» audit, step 16 (finding Ч10): a new read of the open chat put its rows anew (a model reset), and the
    view of a reader who had scrolled up went to the chat's start. The rows change only where the history does now: the
    place stays - after a click on the chat in the list, after the link's coming back, and while its answer goes on."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.histories["c1"] = long_chat_with_tools()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.openChat("c1")
        wait_until(lambda: len(app.messages.rows) > 10)
        view = next(o for o in quick.window.findChildren(QObject) if o.metaObject().className().startswith("ChatView"))

        def settle() -> float:
            wait_until(lambda: not app.bg.busy)
            for _ in range(50):
                QApplication.processEvents()
                time.sleep(0.002)
            return view.property("contentY")

        end = settle()
        view.setProperty("contentY", end - 1500)  # the reader goes up to read
        place = settle()
        assert place == end - 1500 and not view.property("follow")
        app.openChat("c1")  # a click on the same chat
        assert abs(settle() - place) < 1  # the old code: the chat's start
        app._on_connected(False)
        app._on_connected(True)
        assert abs(settle() - place) < 1
        app.on_event(event("chat.run_started", model_id="llama-swap/coder"))
        app.on_event(event("chat.delta", kind="content", text="Ответ идёт"))
        app._render_live()
        client.histories["c1"] = {**client.histories["c1"], "busy": True}
        app.openChat("c1")
        assert abs(settle() - place) < 1
        assert app.messages.rows[-1]["markdown"] == "Ответ идёт"  # the answer being written keeps its row
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_streamed_answer_redraws_only_its_last_piece(qapp):
    """While an answer streams, the pieces it already finished stay the same items: rebuilding every piece on each
    render made a long answer freeze the window."""
    import shiboken6

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)

        def pieces() -> dict[str, int]:
            """The answer's pieces by a word in them -> their C++ object (a list's rows have no QObject parent, so
            the visual tree is walked)."""
            found, todo = {}, [quick.window.contentItem()]
            while todo:
                item = todo.pop()
                todo.extend(item.childItems())
                html = item.property("html") if item.metaObject().className().startswith(("Prose", "CodeBlock")) else ""
                for mark in ("Сначала", "streamed", "потом"):
                    if html and mark in html:
                        found[mark] = shiboken6.getCppPointer(item)[0]
            return found

        app.on_event(event("chat.run_started", model_id="llama-swap/coder"))
        app.on_event(event("chat.delta", kind="content", text="Сначала код:\n\n```js\nlet streamed = 1\n```\n\nпотом"))
        wait_until(lambda: len(app.messages.rows[-1]["segments"]) == 3)
        wait_until(lambda: len(pieces()) == 3)
        before = pieces()
        app.on_event(event("chat.delta", kind="content", text=" ещё текст"))
        wait_until(lambda: "ещё текст" in app.messages.rows[-1]["segments"][-1]["html"])
        for _ in range(10):
            QApplication.processEvents()
        after = pieces()
        assert after["Сначала"] == before["Сначала"] and after["streamed"] == before["streamed"]
        assert quick.warnings == []
    finally:
        quick.close()


# --- step 6.2: the palette, budgets, the key, chat actions ---


def test_palette_items_and_highlight():
    chats = [{"id": "c1", "title": "Бюджет <на> месяц", "section": "Сегодня", "cloud": True}]
    everything = commands.palette_items("", chats=chats, models=MODELS, budgets=[BUDGET], has_current=False)
    sections = [i["section"] for i in everything if i.get("section")]
    assert sections == ["Действия", "Недавние чаты"]
    ids = [i["id"] for i in everything]
    assert "action:new" in ids and "action:rename" not in ids  # chat actions need an open chat
    found = commands.palette_items("бюдж", chats=chats, models=MODELS, budgets=[BUDGET], has_current=True)
    names = {i["id"]: i["name"] for i in found if i.get("id")}
    assert names["action:budgets"] == "<b>Бюдж</b>еты…"
    assert names["chat:c1"] == "<b>Бюдж</b>ет &lt;на&gt; месяц"  # the rest is escaped
    assert "budget:1" in names
    models = commands.palette_items("coder", chats=[], models=MODELS, budgets=[], has_current=False)
    assert [i["id"] for i in models if i.get("id")] == ["model:llama-swap/coder"]
    assert commands.palette_items("zzz", chats=chats, models=MODELS, budgets=[BUDGET], has_current=True) == []


def test_budget_cards_and_scopes():
    (card,) = commands.budget_items([BUDGET])
    assert (card["title"], card["spent"], card["limit"]) == ("Все платные модели за месяц", "$1.25", "из $10.00")
    assert card["ratio"] == 0.125 and card["softAt"] == 0.5
    assert card["note"] == "Предупредить с $5.00 · после лимита — спрашивать"
    assert (card["scopeKey"], card["soft"], card["hard"]) == ("total:", "5", "10")
    scopes = commands.budget_scopes(MODELS, [BUDGET])
    assert [s["id"] for s in scopes] == ["total:", "provider:anthropic"]


def test_commands_open_panels_and_act(app):
    asked = []
    app.uiRequested.connect(asked.append)
    app.runCommand("action:budgets")
    app.runCommand("action:key")
    app.runCommand("model:anthropic/claude-opus-5-5")
    assert asked == ["budgets", "connections"] and app.modelId == "anthropic/claude-opus-5-5"
    app.runCommand("chat:c1")
    wait_until(lambda: len(app.messages.rows) == 2)
    app.runCommand("action:theme:light")
    assert app.theme.mode == "light"
    app.runCommand("action:rename")
    assert asked[-1] == "rename"


def test_budgets_are_saved_checked_and_deleted(app):
    errors = []
    app.budgetError.connect(errors.append)
    assert app.budgetItems[0]["title"] == "Все платные модели за месяц"
    app.saveBudget("provider:anthropic", "day", "1,5", "3", "block")
    wait_until(lambda: app.client.saved_budgets)
    assert app.client.saved_budgets[0] == {
        "scope": "provider",
        "provider": "anthropic",
        "period": "day",
        "soft_usd": 1.5,
        "hard_usd": 3.0,
        "hard_action": "block",
    }
    app.saveBudget("total:", "month", "много", "", "ask")
    assert errors == ["Суммы — числа в долларах, например 5 или 2.50"]
    app.saveBudget("total:", "month", "9", "3", "ask")
    wait_until(lambda: len(errors) == 2)
    assert "soft limit" in errors[1]
    app.deleteBudget(1)
    wait_until(lambda: app.client.deleted_budgets == [1])


def test_connections_behind_the_password(app):
    conns = app.connections
    wait_until(lambda: conns.state == "new")  # no password yet: the sheet asks to make one up
    conns.createPassword("12345", "12345")
    assert conns.error == "Пароль — не короче 6 символов"
    conns.createPassword("секрет-1", "секрет-2")
    assert conns.error == "Пароли не совпадают"
    conns.createPassword("секрет-1", "секрет-1")
    wait_until(lambda: conns.state == "open")
    assert app.keySet is False

    conns.save("anthropic_api_key", "  sk-ant-test  ")
    wait_until(lambda: app.keySet)
    assert app.client.secret_calls == [("set", "anthropic_api_key", "sk-ant-test")]
    wait_until(lambda: conns.items[0]["status"] == "задан · …-123")
    conns.check("anthropic_api_key")
    wait_until(lambda: conns.items[0]["note"] == "ключ работает: моделей — 2")
    assert conns.items[0]["noteOk"] is True and conns.items[1]["secret"] is False
    conns.linkTelegram()
    wait_until(lambda: conns.linkCode == "123456")
    conns.remove("anthropic_api_key")
    assert app.question["title"] == "Удалить подключение «Anthropic»?"
    app.answer(True)
    wait_until(lambda: not app.keySet)

    conns.lock()  # the sheet closed
    assert conns.state == "locked" and conns.linkCode == ""
    wait_until(lambda: ("lock", "ticket-1") in app.client.secret_calls)  # the hub forgets the ticket too
    conns.unlock("не тот")
    wait_until(lambda: conns.error == "неверный пароль")
    conns.unlock("секрет-1")
    wait_until(lambda: conns.state == "open" and conns.error == "")
    app.client.ticket = "lapsed"  # ten minutes without a change: the hub forgot the ticket
    conns.save("anthropic_api_key", "sk-ant-again")
    wait_until(lambda: conns.state == "locked")
    assert conns.error == "Подключения закрылись: введите пароль снова"


def test_a_second_enter_while_saving_sends_nothing_more(app):
    """The settings' audit (Н42 d, «рядом» 6): Enter in a field fired the button's `clicked()` past its `enabled` (off
    while busy), so a second Enter sent a second save, unlock or new password while the first was on its way."""
    conns = app.connections
    wait_until(lambda: conns.state == "new")
    conns.createPassword("секрет-1", "секрет-1")
    conns.createPassword("секрет-1", "секрет-1")  # Enter again in «Ещё раз»: nothing more
    wait_until(lambda: conns.state == "open" and not app.bg.busy)
    conns.save("anthropic_api_key", "sk-ant-1")
    conns.save("anthropic_api_key", "sk-ant-1")  # Enter again while the first is on its way
    wait_until(lambda: not conns.busy and not app.bg.busy)
    assert [c for c in app.client.secret_calls if c[0] == "set"] == [("set", "anthropic_api_key", "sk-ant-1")]
    conns.lock()
    wait_until(lambda: ("lock", "ticket-1") in app.client.secret_calls)
    conns.unlock("секрет-1")
    conns.unlock("секрет-1")  # Enter again in the password field
    wait_until(lambda: conns.state == "open" and not app.bg.busy)
    assert conns.error == ""


def test_a_check_that_fails_does_not_stay_checking(app):
    """The settings' audit (Н38): «Проверить» whose call fails (the hub slow, gone) - the row says why, not
    «Проверяю…» until the sheet is opened again."""
    conns = app.connections
    wait_until(lambda: conns.state == "new")
    conns.createPassword("секрет-1", "секрет-1")
    wait_until(lambda: conns.state == "open")

    def timed_out(name, ticket):
        raise HubError("хаб не отвечает (ReadTimeout)")

    app.client.check_connection = timed_out
    conns.check("anthropic_api_key")
    assert conns.items[0]["note"] == "Проверяю…"
    wait_until(lambda: conns.error and not conns.busy)
    wait_until(lambda: not app.bg.busy)  # the list read again after the failure
    assert "ReadTimeout" in conns.items[0]["note"] and conns.items[0]["noteOk"] is False


class HubDown(FakeClient):
    def __init__(self):
        super().__init__()
        self.down = True

    def connections(self, ticket=""):
        if self.down:
            raise HubError("хаб не отвечает (ConnectError)")
        return super().connections(ticket)


def test_connections_say_the_hub_did_not_answer(qapp):
    """The settings' audit (Н39): «Подключения» opened while the hub does not answer - the sheet says why instead of
    an empty page with no buttons; the hub's answer later takes the words away."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = HubDown()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        conns = app.connections
        sheet = quick.window.findChild(QObject, "connectionsSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and conns.error)
        assert conns.state == "loading" and conns.error.startswith("Хаб не отвечает — подключения не прочитаны")
        assert "ConnectError" in conns.error
        wait_until(lambda: quick.window.findChild(QObject, "connectionsError").property("visible"))
        client.down = False
        conns.load()
        wait_until(lambda: conns.state == "new")
        assert conns.error == ""
    finally:
        quick.close()


def closed_sheet(quick, sheet) -> None:
    """Closes a sheet and draws frames until it is gone (offscreen, frames drive its slide-out)."""
    from PySide6.QtCore import QMetaObject

    QMetaObject.invokeMethod(sheet, "close")
    for _ in range(150):
        quick.window.grabWindow()
        QApplication.processEvents()
        if not sheet.property("visible"):
            return
        time.sleep(0.02)
    raise AssertionError("the sheet did not close")


def test_what_was_typed_goes_with_the_closed_sheet(qapp):
    """The settings' audit (Н33): a key typed and not saved, a password half typed - the sheet is closed, and they are
    gone from its fields (they were back at the next opening); the locked list no longer shows a key's last
    characters («задан · …-123»), only while the sheet is open."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.key = True  # a key saved before
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        conns = app.connections
        sheet = quick.window.findChild(QObject, "connectionsSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and conns.state == "new")
        body = sheet.property("contentItem")
        item_named(body, "newPassword").setProperty("text", "полпаро")
        closed_sheet(quick, sheet)
        assert item_named(body, "newPassword").property("text") == ""

        conns.createPassword("секрет-1", "секрет-1")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and conns.state == "open" and not app.bg.busy)
        wait_until(lambda: conns.items[0]["status"] == "задан · …-123")
        typed = {"value_anthropic_api_key": "sk-ant-typed", "mcpNewEnv": "TOKEN=t-1", "keyValue": "w-1",
                 "mailPassword": "app-pass"}  # fmt: skip
        for name, text in typed.items():
            item_named(body, name).setProperty("text", text)
        closed_sheet(quick, sheet)  # not saved: closed
        assert {name: item_named(body, name).property("text") for name in typed} == dict.fromkeys(typed, "")
        assert conns.state == "locked" and conns.items[0]["status"] == "задан"  # no «…-123» once locked
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_refused_save_keeps_what_was_typed(qapp):
    """The settings' audit (Н34): a field was emptied by the click, before the hub answered - ten minutes idle, a
    long key pasted, «Сохранить» → «Подключения закрылись», and the key was gone. Now each field empties when its save
    succeeded; a refused one keeps the text for the next try. Enter twice in a field still saves once (Н42 d)."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        conns = app.connections
        sheet = quick.window.findChild(QObject, "connectionsSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and conns.state == "new")
        conns.createPassword("секрет-1", "секрет-1")
        wait_until(lambda: conns.state == "open" and not app.bg.busy)
        body = sheet.property("contentItem")
        typed = {"value_anthropic_api_key": "sk-ant-long", "keyName": "weather", "keyHost": "api.weather.example",
                 "keyValue": "w-1", "mailAddress": "anna@ya.ru", "mailPassword": "app-pass", "mcpNewName": "notes",
                 "mcpNewTarget": "python server.py", "mcpNewEnv": "TOKEN=t-1"}  # fmt: skip
        for name, text in typed.items():
            item_named(body, name).setProperty("text", text)
        client.ticket = "lapsed"  # ten minutes without a change: the hub forgot the ticket

        def press(name: str) -> None:
            QMetaObject.invokeMethod(item_named(body, name), "clicked")

        press("save_anthropic_api_key")
        wait_until(lambda: conns.error == "Подключения закрылись: введите пароль снова" and not app.bg.busy)
        press("keySave")
        wait_until(lambda: app.agent_keys.error and not app.bg.busy)
        press("mailSave")
        wait_until(lambda: app.mail_view.note and not app.mail_view.busy and not app.bg.busy)
        press("mcpAdd")
        wait_until(lambda: app.mcp_view.error and not app.mcp_view.busy and not app.bg.busy)
        assert {name: item_named(body, name).property("text") for name in typed} == typed  # all kept
        assert client.secret_calls == [] and client.key_calls == [] and client.mail_calls == []

        conns.unlock("секрет-1")
        wait_until(lambda: conns.state == "open" and not app.bg.busy)
        value = item_named(body, "value_anthropic_api_key")
        QMetaObject.invokeMethod(value, "accepted")
        QMetaObject.invokeMethod(value, "accepted")  # Enter twice: once
        wait_until(lambda: not conns.busy and not app.bg.busy)
        wait_until(lambda: item_named(body, "value_anthropic_api_key").property("text") == "")  # the hub has it
        assert client.secret_calls == [("set", "anthropic_api_key", "sk-ant-long")]
        for button in ("keySave", "mailSave", "mcpAdd"):
            press(button)
            wait_until(lambda: not app.bg.busy and not app.mail_view.busy and not app.mcp_view.busy)
        wait_until(lambda: all(item_named(body, name).property("text") == "" for name in
                               ("keyValue", "mailPassword", "mcpNewName", "mcpNewTarget", "mcpNewEnv")))  # fmt: skip
        assert client.key_calls[0][1]["value"] == "w-1" and client.mail_calls[0][1]["password"] == "app-pass"
        assert client.mcp_calls[0] == ("add", "notes", "python server.py", "TOKEN=t-1")

        # «План исправлений мелочей», step О9 (N5): the list went to its Repeater whole - a row's change (a check's
        # «Проверяю…», its answer) made every row anew, and what was typed in another row's field was gone
        address = item_named(body, "value_searxng_url")
        address.setProperty("text", "http://127.0.0.1:8888")
        conns.check("anthropic_api_key")
        wait_until(lambda: not conns.busy and not app.bg.busy)
        QApplication.processEvents()
        assert "ключ работает" in next(r["note"] for r in conns.items if r["name"] == "anthropic_api_key")
        assert item_named(body, "value_searxng_url").property("text") == "http://127.0.0.1:8888"  # the old code: ""
        assert quick.warnings == []
    finally:
        quick.close()


def test_autostart(app):
    wait_until(lambda: app.autostart.get("llama_swap") is True)
    app.setAutostart("login", True)
    wait_until(lambda: app.autostart["login"] is True)
    assert app.client.started["login"] is True
    app.setAutostart("nonsense", True)  # ignored
    assert "nonsense" not in app.client.started


def test_a_config_chosen_while_llama_swap_runs_says_it_waits_for_a_restart(qapp):
    """The settings' audit, Н10 (the window's part): a config chosen while llama-swap runs is read by the hub at once,
    by llama-swap only when it starts again - the window said just «Конфиг llama-swap: …». Now «Запуск» says that the
    running llama-swap has the old config and the new one comes with its restart, and offers «Перезапустить
    llama-swap» when AFO may (it starts it, and no other AFO copy goes through it) - asked first."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    class Running(FakeClient):
        def __init__(self):
            super().__init__()
            self.started |= {"llama_swap_config": r"D:\new\config.yaml", "llama_swap_config_source": "chosen",
                             "llama_swap_config_found": True, "llama_swap_config_running": r"C:\old\config.yaml",
                             "llama_swap_restart": False,
                             "llama_swap_restart_why": "через этот llama-swap работает другой хаб AFO (порт 8766) — "
                                                       "его не трогаю"}  # fmt: skip

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = Running()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.autostart)
        sheet = quick.window.findChild(QObject, "settingsStartup")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy)
        line = quick.window.findChild(QObject, "llamaSwapOldConfig")
        restart = quick.window.findChild(QObject, "restartLlamaSwap")
        assert line is not None and line.property("visible")  # the old code: no such line
        # «План исправлений мелочей», step О8 г: not AFO's to restart - the line says why, its button is not there
        assert line.property("text") == ("llama-swap сейчас работает со старым конфигом (C:\\old\\config.yaml). "
                                         "Новый вступит в силу после перезапуска llama-swap. Перезапустить отсюда "
                                         "нельзя: через этот llama-swap работает другой хаб AFO (порт 8766) — его не "
                                         "трогаю.")  # fmt: skip
        assert not restart.property("visible")  # not AFO's to restart (another copy goes through it, or not its own)
        app._set_autostart({**app.autostart, "llama_swap_restart": True, "llama_swap_restart_why": ""})
        QApplication.processEvents()
        assert restart.property("visible")
        assert line.property("text") == ("llama-swap сейчас работает со старым конфигом (C:\\old\\config.yaml). "
                                         "Новый вступит в силу после перезапуска llama-swap.")  # fmt: skip
        click(quick.window, restart)
        assert app.question["title"] == "Перезапустить llama-swap?" and not [e for e in client.log if e[0] ==
                                                                              "restart llama-swap"]  # fmt: skip
        app.answer(True)
        wait_until(lambda: not app.bg.busy and ("restart llama-swap",) in client.log)
        assert not line.property("visible") and not restart.property("visible")
        assert app.flashText == "llama-swap перезапущен с конфигом D:\\new\\config.yaml"
        # refused: the hub's words
        client.restart_llama_swap = lambda: (_ for _ in ()).throw(HubError("llama-swap запущен не AFO", status=409))
        app._set_autostart({**app.autostart, "llama_swap_config_running": r"C:\old\config.yaml",
                            "llama_swap_restart": True})  # fmt: skip
        app.restartLlamaSwap()
        app.answer(True)
        wait_until(lambda: not app.bg.busy and app.flashError)
        assert app.flashText == "llama-swap не перезапущен: llama-swap запущен не AFO"
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_place_set_by_an_environment_variable_offers_no_choice(qapp):
    """The settings' audit, Н47 (the window's part): with LOCALCHAT_LLAMA_SWAP_CONFIG (or _START) set, «Выбрать…»
    saved a choice that changed nothing - the variable goes first - and the window said the variable's path as if it
    were the one chosen. The hub refuses such a choice now; the sheet offers no «Выбрать…» for that place and says
    why."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.started |= {"llama_swap_config": r"D:\env\config.yaml", "llama_swap_config_source": "env",
                           "llama_swap_config_found": True, "llama_swap_script_source": "chosen"}  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.autostart)
        sheet = quick.window.findChild(QObject, "settingsStartup")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy)
        content = sheet.property("contentItem")
        assert not item_named(content, "choose_llama_swap_config").isVisible()  # the old code: offered
        assert item_named(content, "choose_llama_swap_start").isVisible()
        note = item_named(content, "envNote_llama_swap_config")
        assert note.isVisible() and note.property("text") == "задан переменной окружения — выбор здесь не действует"
        assert not item_named(content, "envNote_llama_swap_start").isVisible()
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_switch_goes_back_when_the_hub_did_not_take_it(qapp):
    """The settings' audit, Н9: a switch flips itself at the click (`OnOff` is checkable); the hub refused, did not
    answer or was not there - an error line, and the switch went on showing the state the hub never took, until the
    next reload («Запуск» and «Трей» even disagreed about the start at login). Now the window says it and the switch
    goes back: «Запускать AFO при входе» in both sheets, «Хаб сам запускает llama-swap», «Переводить неигровые
    программы…»."""
    from PySide6.QtCore import QMetaObject, QObject
    from PySide6.QtQuick import QQuickItem

    from app.ui.main import QuickApp

    class Refusing(FakeClient):
        def gpu(self):
            return {"available": True, "on": False, "integrated": "Intel(R) Graphics", "card": "RTX", "programs": []}

        def set_gpu(self, on):
            raise HubError("хаб не отвечает (timed out)")

        def set_autostart(self, **change):
            raise HubError("хаб не отвечает (timed out)")

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(Refusing(), start_events=False)
        wait_until(lambda: not app.bg.busy and app.autostart and app.gpu_view.available)
        for ui, name, switches in (("settings-startup", "settingsStartup", ("autostartLogin", "autostartLlamaSwap")),
                                   ("settings-tray", "settingsTray", ("trayLogin", "gpuOn"))):  # fmt: skip
            sheet = quick.window.findChild(QObject, name)
            app.openUi(ui)
            wait_until(lambda s=sheet: s.property("opened") and not app.bg.busy)
            for switch in switches:
                item = quick.window.findChild(QQuickItem, switch)
                was = item.property("checked")
                app._set_flash("")
                click(quick.window, item)
                wait_until(lambda: not app.bg.busy and app.flashText)
                assert app.flashError and "хаб не отвечает" in app.flashText, switch
                assert item.property("checked") is was, switch  # back as the hub keeps it
            QMetaObject.invokeMethod(sheet, "close")
            wait_until(lambda s=sheet: not s.property("opened"))
        app.client = None  # no hub: the same
        app.openUi("settings-startup")
        sheet = quick.window.findChild(QObject, "settingsStartup")
        wait_until(lambda: sheet.property("opened"))
        item = quick.window.findChild(QQuickItem, "autostartLogin")
        click(quick.window, item)
        assert app.flashError and "Хаб ещё не подключён" in app.flashText and not item.property("checked")
        assert quick.warnings == []
    finally:
        quick.close()


def test_connection_rows():
    from app.ui.connections import connection_rows

    data = {"connections": [
        {"name": "a", "title": "A", "kind": "key", "purpose": "", "site": "", "hint": "", "set": True, "tail": ""},
        {"name": "u", "title": "U", "kind": "address", "purpose": "", "site": "", "hint": "", "set": True,
         "value": "http://127.0.0.1:8888"},
        {"name": "t", "title": "T", "kind": "token", "purpose": "", "site": "", "hint": "", "set": False},
        {"name": "v", "title": "V", "kind": "file", "purpose": "", "site": "", "hint": "", "set": True, "tail": "cafe"},
    ]}  # fmt: skip
    shown = connection_rows(data, {"t": {"ok": False, "text": "Telegram: Unauthorized"}})
    assert [r["status"] for r in shown] == ["задан", "http://127.0.0.1:8888", "не задан", "задан · …cafe"]
    assert shown[2]["note"] == "Telegram: Unauthorized" and shown[2]["noteOk"] is False
    assert [r["file"] for r in shown] == [False, False, False, True] and shown[3]["secret"] is True


def test_a_key_file_goes_to_the_hub_as_it_is(app, tmp_path):
    conns = app.connections
    wait_until(lambda: conns.state == "new")
    conns.createPassword("секрет-1", "секрет-1")
    wait_until(lambda: conns.state == "open")
    key_file = tmp_path / "project-1234-0123456789ab.json"
    key_file.write_text('{\n  "type": "service_account"\n}\n', encoding="utf-8")
    conns.saveFile("vertex_service_account", key_file.as_uri())
    wait_until(lambda: app.client.secret_calls and not conns.busy)
    assert app.client.secret_calls == [("set", "vertex_service_account", '{\n  "type": "service_account"\n}')]

    def refused(file: str) -> str:
        """The file read off the window's thread (the settings' audit, Н42 b: a key file on a dead network share
        held the window for the share's time-out): nothing is said yet when saveFile returns; then why not."""
        conns.saveFile("vertex_service_account", (tmp_path / file).as_uri())
        assert conns.error == "" and conns.busy
        wait_until(lambda: not conns.busy)
        assert len(app.client.secret_calls) == 1
        return conns.error

    assert refused("gone.json").startswith("Файл не прочитан")
    # the settings' audit (Н32): the window's limit is the hub's - 20 000 characters; past it the hub refused in
    # pydantic's English, and a file of 20 001-64K went that way
    (tmp_path / "big.json").write_text("x" * 20_001, encoding="utf-8")
    assert refused("big.json") == "Это не файл ключа: он длиннее 20 000 знаков"
    (tmp_path / "big.json").write_text("x" * 70_000, encoding="utf-8")
    assert refused("big.json") == "Это не файл ключа: он длиннее 20 000 знаков"
    (tmp_path / "wide.json").write_text("я" * 20_000 + "\n", encoding="utf-8")  # 40 000 bytes, 20 000 characters
    conns.saveFile("vertex_service_account", (tmp_path / "wide.json").as_uri())
    wait_until(lambda: len(app.client.secret_calls) == 2 and not conns.busy)
    assert app.client.secret_calls[-1] == ("set", "vertex_service_account", "я" * 20_000)

    from hub.gateway.vertex_provider import NO_ROLE

    app.client.check_connection = lambda name, ticket: {"name": name, "ok": False, "detail": f"vertex: {NO_ROLE}"}
    conns.check("vertex_service_account")  # the hub's words, and under them what to do
    note = lambda: next(r for r in conns.items if r["name"] == "anthropic_api_key")["note"]  # noqa: E731
    wait_until(lambda: "Предоставить доступ" in conns._notes.get("vertex_service_account", {}).get("text", ""))
    assert conns._notes["vertex_service_account"]["text"].startswith(f"vertex: {NO_ROLE}\n") and note() == ""


def test_rename_and_delete_a_chat(app):
    opened(app)
    app.renameChat("", "  Новое имя  ")  # "" - the open chat
    wait_until(lambda: app.client.renamed)
    assert app.client.renamed == [("c1", "Новое имя")]
    assert app.chatTitle("c1") == "Первый"
    app.askDeleteChat("c1")
    assert app.question["title"] == "Удалить чат «Первый»?"
    app.answer(True)
    wait_until(lambda: app.client.deleted == ["c1"])
    wait_until(lambda: app.current is None)  # the open chat was the deleted one


def item_named(root, name):
    """An item below `root` by objectName, through the visual tree (a Repeater's items are not QObject children)."""
    for child in root.childItems():
        if child.objectName() == name:
            return child
        if (found := item_named(child, name)) is not None:
            return found
    return None


def item_saying(root, text):
    """The visible item below `root` whose text is this - a Text, a button: a switch's option says it in its label."""
    for child in root.childItems():
        if child.isVisible() and child.property("text") == text:
            return child
        if child.isVisible() and (found := item_saying(child, text)) is not None:
            return found
    return None


def click(window, item):
    """A person's click: the mouse pressed and let go in the middle of the item, in the window. Offscreen, the window
    lays its items out only when it is drawn - drawn first, or the click lands where the item was; a sheet scrolled
    to the item when it is below the fold."""
    from PySide6.QtCore import QObject, QPoint, QPointF
    from PySide6.QtTest import QTest

    for tip in window.findChildren(QObject):  # a hint the mouse brought up takes the next press to close itself
        if tip.inherits("QQuickToolTip") and tip.property("visible"):
            tip.setProperty("visible", False)
    window.grabWindow()
    flicks, parent = [], item.parentItem()
    while parent is not None:
        if parent.inherits("QQuickFlickable"):
            flicks.append(parent)
        parent = parent.parentItem()
    for flick in flicks:  # the innermost first: each scrolled so the item stands in its upper third
        top, view = item.mapToItem(flick, QPointF(0, 0)).y(), flick.height()
        if top < 0 or top + item.height() > view:
            room = max(flick.property("contentHeight") - view, 0.0)
            flick.setProperty("contentY", min(max(flick.property("contentY") + top - view / 3, 0.0), room))
            window.grabWindow()
    middle = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    assert 0 <= middle.x() < window.width() and 0 <= middle.y() < window.height(), "not on screen"
    for flick in flicks:
        inside = item.mapToItem(flick, QPointF(item.width() / 2, item.height() / 2))
        assert 0 <= inside.y() <= flick.height(), (
            f"scrolled out of sight: {item.property('text')!r} at {inside.y():.0f} of {flick.height():.0f}, "
            f"contentY {flick.property('contentY'):.0f} of {flick.property('contentHeight'):.0f}"
        )
    point = QPoint(int(middle.x()), int(middle.y()))
    QTest.mouseMove(window, point)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point, 1)
    for _ in range(5):
        QApplication.processEvents()


def test_the_palette_sheets_and_rename_dialog_open_without_warnings(qapp):
    from PySide6.QtCore import QMetaObject, QObject
    from PySide6.QtQuick import QQuickItem

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        wait_until(lambda: app.approvals.count == 1)
        assert quick.window.findChild(QObject, "approvalsButton").property("visible")  # the shield, with its count
        sample = data_paths().root / "settings.json"  # a settings file being looked at: its parts and lines drawn
        sample.write_text(json.dumps(app.client.export_settings()), encoding="utf-8")
        assert app.transfer_view.openFile(sample.as_uri())
        wait_until(lambda: app.transfer_view.parts)
        for name in (
            "palette",
            "budgetsSheet",
            "settingsSheet",
            "settingsLook",
            "settingsModels",
            "settingsAgent",
            "settingsStartup",
            "settingsHub",
            "settingsTransfer",
            "settingsAbout",
            "renameDialog",
            "approvalsList",
            "agentsSheet",
            "connectionsSheet",
            "transferSheet",
        ):
            popup = quick.window.findChild(QObject, name)
            assert popup is not None, name
            QMetaObject.invokeMethod(popup, "open")
            wait_until(lambda p=popup: p.property("opened"))  # after the enter animation
            if name == "palette":
                items = popup.property("items")  # a QJSValue or already a list, depending on how it was set
                assert len(items.toVariant() if hasattr(items, "toVariant") else items) > 4
            if name == "approvalsList":  # who waits: the open chat, its card on top with its answers
                wait_until(lambda p=popup: item_named(p.property("contentItem"), "waiting_c1") is not None)
                card = quick.window.findChild(QQuickItem, "chatApprovalCard")
                assert item_named(card, "approveOnce") is not None
                assert item_named(card, "approveChat").property("visible")
            if name == "agentsSheet":  # the profile in the editor, its run in the list
                wait_until(lambda: app.agents.runs)
                assert quick.window.findChild(QQuickItem, "agentName").property("text") == "Ревьюер"
                assert item_named(quick.window.findChild(QQuickItem, "agentRuns"), "") is not None
                # (the agents' audit, #12) a number out of its bounds: the field returns to the one that is kept
                from PySide6.QtTest import QTest

                steps = quick.window.findChild(QQuickItem, "profileSteps")
                click(quick.window, steps)
                QTest.keyClick(quick.window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
                for key in (Qt.Key.Key_5, Qt.Key.Key_0, Qt.Key.Key_0):
                    QTest.keyClick(quick.window, key)
                assert steps.property("text") == "500"
                QTest.keyClick(quick.window, Qt.Key.Key_Return)
                wait_until(lambda field=steps: field.property("text") == "20")  # the old code: «500» stayed
                assert app.flashText == "Шагов: целое число от 1 до 200"
                # ... and a task not given - the agent has unsaved edits - stays in its field
                app.agents.setField("mode", "trusted")
                task = quick.window.findChild(QQuickItem, "profileTask")
                click(quick.window, task)
                for key in (Qt.Key.Key_G, Qt.Key.Key_O):
                    QTest.keyClick(quick.window, key)
                QTest.keyClick(quick.window, Qt.Key.Key_Return)
                wait_until(lambda: "сохраните" in app.flashText)
                assert task.property("text") == "go" and not any(e[0] == "run" for e in app.client.log)
                app.agents.editProfile("a1")
            QMetaObject.invokeMethod(popup, "close")
            for _ in range(20):
                QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()
        quick.theme.setMode("dark")


def test_enter_in_the_rename_dialog_does_not_save_an_empty_title(qapp):
    """The «Чаты» audit, step 19 (finding Ч20): in «Переименовать чат» only the button looked whether the title was
    empty - Enter in the field saved an empty one, and the chat was «Новый чат» in the list from then on. Enter with
    nothing but spaces does nothing now; with a title it saves it, trimmed."""
    from PySide6.QtCore import Q_ARG, QMetaObject, QObject
    from PySide6.QtTest import QTest

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, client, window = quick.controller, FakeClient(), quick.window
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        window.show()
        window.requestActivate()
        opened(app)
        dialog = window.findChild(QObject, "renameDialog")
        QMetaObject.invokeMethod(dialog, "openFor", Q_ARG("QVariant", "c1"))
        wait_until(lambda: dialog.property("opened"))
        title = item_named(dialog.property("contentItem"), "renameTitle")
        assert title.property("text") == "Первый" and title.property("activeFocus")
        title.setProperty("text", "   ")
        QTest.keyClick(window, Qt.Key.Key_Return)
        for _ in range(20):
            QApplication.processEvents()
        wait_until(lambda: not app.bg.busy)
        assert client.renamed == []  # the old code: [("c1", "")]
        assert dialog.property("opened")  # still there, for a title
        title.setProperty("text", " Новое имя ")
        QTest.keyClick(window, Qt.Key.Key_Return)
        wait_until(lambda: client.renamed == [("c1", "Новое имя")] and not dialog.property("visible"))
        app.renameChat("c1", "  ")  # by any other way to it, too
        wait_until(lambda: not app.bg.busy)
        assert client.renamed == [("c1", "Новое имя")]
        assert quick.warnings == []
    finally:
        quick.close()


def test_f2_renames_a_chat_made_by_its_first_message(qapp):
    """The «Чаты» audit, step 19 (finding Ч20): a new chat becomes a chat with its first message, and the window took
    its number without a word to the QML (`currentId` is told by `currentChanged`, and that is the sign of another
    chat opened) - F2 stayed switched off in it until another chat was opened and this one again."""
    from PySide6.QtCore import QObject
    from PySide6.QtTest import QTest

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        window.show()
        window.requestActivate()
        dialog = window.findChild(QObject, "renameDialog")

        def f2() -> bool:
            QTest.keyClick(window, Qt.Key.Key_F2)
            for _ in range(50):
                QApplication.processEvents()
                time.sleep(0.002)
            return bool(dialog.property("visible"))

        assert not f2()  # a chat not made yet: nothing to rename
        switches = []
        app.currentChanged.connect(lambda: switches.append(1))
        app.send("привет")
        wait_until(lambda: app.current == "c2" and not app.bg.busy)
        assert switches == []  # the same chat, made: not another one opened (the view, the input stay as they are)
        assert f2(), "F2 does nothing in a chat just made"  # the old code: nothing
        assert dialog.property("chatId") == "c2" and quick.warnings == []
    finally:
        quick.close()


def test_the_card_on_top_of_the_chat(qapp):
    """The open chat's requests (D38): a card over the conversation, "1 из N", the next after an answer; a comment
    being typed stays while other requests come and go; the keys; "Показать всё"; the shield's list."""
    from PySide6.QtCore import QEvent, QMetaObject, QObject
    from PySide6.QtGui import QKeyEvent

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)

    def drawn(condition) -> None:
        """Offscreen, frames drive the card's slide and the list's fade: draw them while waiting."""
        for _ in range(150):
            quick.window.grabWindow()
            QApplication.processEvents()
            if condition():
                return
            time.sleep(0.02)
        assert condition()

    def key(item, code, modifiers=Qt.KeyboardModifier.NoModifier) -> None:
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(item, QKeyEvent(kind, code, modifiers))

    try:
        app = quick.controller
        client = FakeClient()
        diff = "\n".join(["--- a/x", "+++ b/x", "@@ -1,30 +1,30 @@"] + [f"+line {n}" for n in range(30)])
        client.pending = [{**APPROVAL, "preview": {"kind": "diff", "note": "", "text": diff}},
                          {**APPROVAL, "id": "ap2", "tool": "Bash", "kind": "command", "input": {"command": "pytest"},
                           "preview": {"kind": "command", "text": "pytest"}}]  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.approvals.count == 2)
        banner = quick.window.findChild(QObject, "approvalBanner")
        assert not banner.property("visible")  # no chat open yet
        opened(app)
        drawn(lambda: banner.property("opacity") == 1)
        card = quick.window.findChild(QObject, "chatApprovalCard")
        assert quick.window.findChild(QObject, "approvalPosition").property("text").startswith("1 из 2")
        lines = quick.window.findChild(QObject, "approvalLines")
        shown = lambda: sum(1 for c in lines.childItems() if c.property("text") is not None)  # noqa: E731
        assert shown() == 12  # a few lines; all 33 on "Показать всё"
        quick.window.findChild(QObject, "approvalShowAll").linkActivated.emit("x")
        drawn(lambda: shown() == 33)
        assert card.property("activeFocus")  # nobody was typing: the card has the keyboard

        comment = item_named(card, "approvalComment")
        key(card, Qt.Key.Key_Escape)  # Esc: to the comment
        assert comment.property("activeFocus")
        comment.setProperty("text", "сначала линтер")
        key(comment, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)  # never allows from the comment
        later = {**APPROVAL, "id": "ap9", "conversation_id": "other"}
        app.on_event({"type": "approval.requested", "payload": {"approval": later}})  # another chat's comes
        app.on_event({"type": "approval.requested", "payload": {"approval": {**later, "id": "ap10",
                                                                              "conversation_id": "c1"}}})  # fmt: skip
        drawn(lambda: quick.window.findChild(QObject, "approvalPosition").property("text").startswith("1 из 3"))
        assert comment.property("text") == "сначала линтер" and client.answers == []
        key(comment, Qt.Key.Key_Return)  # Enter in the comment: denied with it
        wait_until(lambda: client.answers == [("ap1", False, "once", "сначала линтер")])
        drawn(lambda: item_named(card, "approvalTitle").property("text") == "Claude Code: Выполнить команду")
        assert comment.property("text") == "" and quick.window.findChild(QObject, "approvalShowAll") is not None
        assert not quick.window.findChild(QObject, "approvalShowAll").property("visible")  # one line: nothing more

        card.forceActiveFocus()
        key(card, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)  # Ctrl+Enter: allowed once
        wait_until(lambda: client.answers[-1] == ("ap2", True, "once", ""))
        rm = {**APPROVAL, "id": "ap11", "conversation_id": "c1", "tool": "run_command", "kind": "command",
              "destructive": True, "input": {"command": "rm -rf build"},
              "preview": {"kind": "command", "text": "rm -rf build"}}  # fmt: skip
        app.approvals.answer("ap10", True, "chat", "")
        app.on_event({"type": "approval.requested", "payload": {"approval": rm}})
        drawn(lambda: app.approvals.card.get("id") == "ap11")
        card.forceActiveFocus()
        key(card, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)  # destructive: only its button allows
        for _ in range(10):
            QApplication.processEvents()
        assert all(a[0] != "ap11" for a in client.answers)
        assert not item_named(card, "approveChat").property("visible")

        # the shield's list: who waits elsewhere; a row opens that chat, from the projects mode too
        app.setMode("projects")
        drawn(lambda: banner.property("opacity") == 0)
        client.pending = [later, rm]  # the hub's queue now: the list reloads it on opening
        QMetaObject.invokeMethod(quick.window.findChild(QObject, "approvalsList"), "open")
        listed = quick.window.findChild(QObject, "approvalsList")
        drawn(lambda: listed.property("opened") and item_named(listed.property("contentItem"), "waiting_other"))
        item_named(listed.property("contentItem"), "waiting_other").clicked.emit()
        assert app.mode == "chats" and app.current == "other"
        drawn(lambda: not listed.property("visible") and app.approvals.card.get("id") == "ap9")
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_write_allowed_in_part_on_the_card(qapp):
    """17.3 (D51): a write of several hunks shows each with a tick; a digit ticks one from the keyboard; unticked,
    the button says «Разрешить отмеченное (N из M)», a part is allowed this once only (no «for the chat»), and the
    comment goes with it - the agent reads why the rest was left out."""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtGui import QKeyEvent

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)

    def key(item, code, modifiers=Qt.KeyboardModifier.NoModifier) -> None:
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(item, QKeyEvent(kind, code, modifiers))

    def settle() -> None:
        for _ in range(10):
            quick.window.grabWindow()
            QApplication.processEvents()

    try:
        app = quick.controller
        client = FakeClient()
        client.pending = [{**APPROVAL, "preview": PARTED}]
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.approvals.count == 1)
        opened(app)
        card = quick.window.findChild(QObject, "chatApprovalCard")
        wait_until(lambda: item_named(card, "approvalHunk_2") is not None)
        allow = item_named(card, "approveOnce")
        assert allow.property("text") == "Разрешить" and item_named(card, "approveChat").property("visible")
        card.forceActiveFocus()
        key(card, Qt.Key.Key_2)  # the second hunk off
        settle()
        assert app.approvals.card["ticked"] == 2 and allow.property("text") == "Разрешить отмеченное (2 из 3)"
        assert not item_named(card, "approveChat").property("visible")  # a part: this once only
        item_named(card, "approvalHunk_1").clicked.emit()  # and on again by its tick
        settle()
        assert app.approvals.card["ticked"] == 3 and item_named(card, "approveChat").property("visible")
        key(card, Qt.Key.Key_2)
        settle()
        item_named(card, "approvalComment").setProperty("text", "x на 20-й строке не трогай")
        card.forceActiveFocus()
        key(card, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
        wait_until(lambda: client.answers == [("ap1", True, "once", "x на 20-й строке не трогай", [0, 2])])
        for n in (1, 2, 3):
            app.approvals.tickHunk("ap1", n - 1)  # an answered request's ticks: gone with it
        assert app.approvals._skipped == {}

        client.pending = [{**APPROVAL, "id": "ap5", "preview": PARTED}]
        app.approvals.load()
        wait_until(lambda: app.approvals.card.get("id") == "ap5")
        for n in range(3):
            app.approvals.tickHunk("ap5", n)
        settle()
        assert app.approvals.card["ticked"] == 0 and not item_named(card, "approveOnce").property("enabled")
        app.approvals.answer("ap5", True, "once", "")  # nothing ticked: nothing to allow
        settle()
        assert len(client.answers) == 1 and app.approvals.count == 1
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_request_with_no_chat_is_answered_in_the_list(qapp):
    """An outside MCP client's request has no chat: it is a card in the shield's list, and a comment typed in one
    such card stays while another is answered or arrives (each card is its own row)."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.pending = [{**APPROVAL, "conversation_id": None, "client": "cline"},
                          {**APPROVAL, "id": "ap2", "conversation_id": None, "client": "cline", "tool": "Bash",
                           "kind": "command", "input": {"command": "pytest"},
                           "preview": {"kind": "command", "text": "pytest"}}]  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.approvals.looseCount == 2)
        listed = quick.window.findChild(QObject, "approvalsList")
        QMetaObject.invokeMethod(listed, "open")
        wait_until(lambda: listed.property("opened"))

        def fields() -> list:
            found, todo = [], [quick.window.findChild(QObject, "looseApprovals")]
            while todo:
                item = todo.pop(0)
                todo.extend(item.childItems())
                if item.objectName() == "approvalComment":
                    found.append(item)
            return found

        wait_until(lambda: len(fields()) == 2)
        fields()[1].setProperty("text", "сначала линтер")
        app.approvals.answer(APPROVAL["id"], True, "once", "")  # the first card goes
        later = {**APPROVAL, "id": "ap9", "conversation_id": None}
        app.on_event({"type": "approval.requested", "payload": {"approval": later}})  # a new one comes
        for _ in range(10):
            QApplication.processEvents()
        assert [f.property("text") for f in fields()] == ["сначала линтер", ""]
        assert not item_named(quick.window.findChild(QObject, "looseApprovals"), "approveChat").property("visible")
        assert quick.warnings == []
    finally:
        quick.close()


# --- step 9.6a: the programs the agent may control (D43) ---


def test_model_setup_fields_back_and_forth():
    from app.ui import model_setup as ms

    settings = {"hidden": True, "name": "Кодер", "capabilities": {"context": 65536, "tools": False},
                "prices": {"input": 1.5}, "params": {"temperature": 0.2, "top_k": 20, "stop": ["###", "END"],
                                                     "thinking": False}, "preset": "precise", "effort": "high",
                "system_prompt": "Кратко."}  # fmt: skip
    draft = ms.draft_of(settings)
    assert (draft["context"], draft["tools"], draft["vision"], draft["temperature"], draft["top_k"]) == (
        "65536", "no", "", "0.2", "20")  # fmt: skip
    assert draft["stop"] == "###\nEND" and draft["thinking"] == "off" and draft["price_input"] == "1.5"
    every = ["max_tokens", "min_p", "repeat_penalty", "stop", "temperature", "thinking", "top_k", "top_p"]
    assert ms.settings_of(draft, every) == settings  # there and back unchanged
    assert ms.settings_of({**draft, "temperature": "0,7"}, every)["params"]["temperature"] == 0.7  # a comma counts
    assert "temperature" not in ms.settings_of(draft, ["max_tokens", "stop"])["params"]  # Claude takes none
    for field, value, said in (("temperature", "abc", "не число"), ("top_k", "2.5", "целое")):
        with pytest.raises(ValueError, match=said):
            ms.settings_of({**draft, field: value}, every)
    assert ms.settings_of({**draft, "system_prompt": "  Всем.  "}, [], general=True) == {"system_prompt": "Всем."}
    assert ms.settings_of(dict(ms.BLANK), every) == {}  # nothing set: everything as the provider says
    models = [{**MODELS[0], "provider": "anthropic", "hidden": True, "settings_version": 2, "provider_name": "Opus"},
              {**MODELS[1], "provider": "llama-swap"}]  # fmt: skip
    items = ms.choices(models, "llama-swap/coder")
    assert [i.get("section") or i["name"] for i in items] == [
        "Все модели — общий системный промпт",
        "Локальные · llama-swap",
        "Coder",
        "Claude",
        "Claude Opus 5.5",
    ]
    assert items[4]["note"] == "скрыта в выборе · своё имя, у поставщика «Opus» · настройки v2" and items[2]["selected"]
    said = ms.check_text({"ok": True, "text": "да", "ttft_s": 0.2, "tok_s": 50.0, "seconds": 1.0, "cost_usd": 0})
    assert said == "«да» · первое слово через 0.2 с · 50.0 ток/с · всего 1.0 с · бесплатно"
    assert ms.check_text({"ok": False, "error": "нет ключа"}) == "Не ответила: нет ключа"


def test_the_models_sheet_in_the_window(qapp):
    from PySide6.QtCore import Q_ARG, QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.models)
        setup = app.model_setup
        sheet = quick.window.findChild(QObject, "modelsSheet")
        QMetaObject.invokeMethod(sheet, "openFor", Q_ARG("QVariant", "llama-swap/coder"))
        wait_until(lambda: sheet.property("opened") and setup.modelId == "llama-swap/coder" and not setup.loading)
        assert [f["id"] for f in setup.numberFields] == ["temperature", "top_p", "top_k", "min_p", "repeat_penalty",
                                                         "max_tokens"]  # fmt: skip
        setup.applyPreset("precise")
        assert (setup.draft["temperature"], setup.draft["top_k"], setup.draft["preset"], setup.dirty) == (
            "0.2", "20", "precise", True)  # fmt: skip
        setup.setField("temperature", "0,4")  # one's own number: no longer the preset
        setup.setField("system_prompt", "Отвечай кодом.")
        setup.setFlag("hidden", True)
        setup.save()
        wait_until(lambda: not app.bg.busy and not setup.dirty)
        saved = next(c for c in reversed(client.model_calls) if c[0] == "save")
        assert saved[0] == "save" and saved[2] == {"hidden": True, "params": {"temperature": 0.4, "top_p": 0.9,
                                                   "top_k": 20}, "system_prompt": "Отвечай кодом."}  # fmt: skip
        assert setup.version == 1 and "Сохранено" in app.flashText
        setup.setField("temperature", "9")
        setup.save()
        wait_until(lambda: not app.bg.busy and setup.error)
        assert "от 0 до 2" in setup.error and setup.dirty  # the hub's refusal, the draft kept
        setup.discard()
        setup.check()
        wait_until(lambda: not app.bg.busy and not setup.checking)
        assert setup.checkText.startswith("«на связи» · первое слово через 0.3 с")
        setup.open("anthropic/claude-opus-5-5")
        wait_until(lambda: not app.bg.busy and setup.modelId == "anthropic/claude-opus-5-5" and not setup.loading)
        assert setup.numberFields == [{"id": "max_tokens", "name": "Предел ответа", "hint": "токенов"}]
        setup.open("*")
        wait_until(lambda: not app.bg.busy and setup.general)
        assert client.model_calls[-1] == ("read", "")
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_model_whose_settings_were_not_read_shows_and_saves_nothing_of_another(app):
    """The settings' audit, Н24: a model opened after another and whose settings the hub did not give kept the other
    model's draft - its name, prompt and prices in the fields -, and an edit and «Сохранить» wrote them into this one
    as its new version. Now the fields are emptied at the opening, and a model not read saves nothing: it says to open
    it again."""
    client, setup = app.client, app.model_setup
    client.model_saved["llama-swap/coder"] = [{"name": "Кодер", "system_prompt": "Кратко."}]
    read = client.model_settings

    def model_settings(model_id):
        if model_id == "anthropic/claude-opus-5-5":
            client.model_calls.append(("read", model_id))
            raise HubError("хаб не отвечает (timed out)")
        return read(model_id)

    client.model_settings = model_settings
    setup.open("llama-swap/coder")
    wait_until(lambda: not app.bg.busy and not setup.loading and setup.draft["name"] == "Кодер")
    setup.open("anthropic/claude-opus-5-5")
    wait_until(lambda: not app.bg.busy and not setup.loading)
    assert (setup.draft["name"], setup.draft["system_prompt"]) == ("", "")  # the old code: the coder's
    assert "Настройки не прочитаны: хаб не отвечает" in setup.error and setup.unread
    setup.setField("max_tokens", "500")
    setup.save()
    wait_until(lambda: not app.bg.busy)
    assert not [c for c in client.model_calls if c[0] == "save"]
    assert setup.error.endswith("сохранять нечего, откройте модель снова")
    setup.open("llama-swap/coder")  # read: saved as before
    wait_until(lambda: not app.bg.busy and not setup.loading and setup.draft["name"] == "Кодер")
    assert not setup.unread and setup.error == ""


def test_what_is_typed_in_the_models_sheet_stays_while_the_hub_answers(qapp):
    """The settings' audit, Н28 and beside it: the answer to «Сохранить» put the draft back to what had been sent - a
    prompt changed while the save was on its way was gone, not even marked unsaved; and the sheet's fields were bound
    to the draft through the sheet's common signal - a check, a probe, the tuning, the launch read each took back a
    name or a number being typed. Now a change made while the save goes is kept, and a field is set when the draft
    changes - the one being typed in only when the draft is replaced (another model, «Отменить», a preset)."""
    from PySide6.QtCore import Q_ARG, QMetaObject, QObject

    from app.ui.main import QuickApp

    class Slow(FakeClient):
        def save_model_settings(self, model_id, settings):
            time.sleep(1.0)
            return super().save_model_settings(model_id, settings)

    def visible(name):
        found = [quick.window.contentItem()]
        while found:
            item = found.pop()
            if item.objectName() == name and item.isVisible():
                return item
            found.extend(item.childItems())
        return None

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = Slow()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.models)
        setup = app.model_setup
        sheet = quick.window.findChild(QObject, "modelsSheet")
        QMetaObject.invokeMethod(sheet, "openFor", Q_ARG("QVariant", "llama-swap/coder"))
        wait_until(lambda: sheet.property("opened") and setup.modelId == "llama-swap/coder" and not setup.loading)
        setup.setField("system_prompt", "А")
        setup.save()
        setup.setField("system_prompt", "Б")  # while the save is on its way
        wait_until(lambda: not app.bg.busy and setup.version == 1)
        assert [c[2] for c in client.model_calls if c[0] == "save"] == [{"system_prompt": "А"}]
        assert setup.draft["system_prompt"] == "Б" and setup.dirty  # the old code: «А», nothing unsaved
        assert visible("area_system_prompt").property("text") == "Б"

        name = visible("field_name")
        click(quick.window, name)
        typed(quick.window, [SELECT_ALL, Qt.Key.Key_M, Qt.Key.Key_Y])
        setup.check()  # «Спрашиваю модель…», then its answer: the sheet's common signal twice
        wait_until(lambda: not app.bg.busy and not setup.checking)
        assert name.property("text") == "my"  # the old code: «»
        setup.save()  # the name not given yet, the answer comes while it is typed on
        typed(quick.window, [Qt.Key.Key_A])
        wait_until(lambda: not app.bg.busy and setup.version == 2)
        assert name.property("text") == "mya"
        typed(quick.window, [Qt.Key.Key_Return])
        assert setup.draft["name"] == "mya" and setup.dirty
        setup.discard()  # the draft replaced: the field being typed in takes it too
        assert name.property("text") == "" and setup.draft["system_prompt"] == "Б"

        # «План исправлений мелочей», step О7 а: a launch field was bound to the launch draft through the sheet's
        # common signal too - a check, a probe, the tuning took back a number being typed in «Контекст»
        app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                                   "provider": "llama-swap", "prices": {}}])  # fmt: skip
        QMetaObject.invokeMethod(sheet, "openFor", Q_ARG("QVariant", "llama-swap/big"))
        wait_until(lambda: setup.modelId == "llama-swap/big" and setup.launch.get("editable") and not app.bg.busy)
        context = visible("launch_context")
        assert context.property("text") == "32768"
        click(quick.window, context)
        typed(quick.window, [SELECT_ALL, Qt.Key.Key_6, Qt.Key.Key_5])
        setup.check()  # «Спрашиваю модель…», then its answer: the sheet's common signal twice
        wait_until(lambda: not app.bg.busy and not setup.checking)
        assert context.property("text") == "65"  # the old code: «32768»
        setup.applyLaunchPreset("quality")  # the launch draft replaced: the field being typed in takes it too
        assert context.property("text") == "65536"
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_number_of_the_models_sheet_refuses_inf_and_nan_in_words(app):
    """The settings' audit, Н25: «inf» (or 1e999) in «Контекст», «Предел ответа» or a budget made `int(inf)` - an
    OverflowError `save` did not catch: «Сохранить» did nothing, not a word; «nan» there - «cannot convert float NaN to
    integer»; «inf» or «nan» in a price or the temperature passed the window and came back from the client's JSON as
    «Out of range float values are not JSON compliant» (and a bug in the log). Each is «не число» now, as any word."""
    setup = app.model_setup
    setup.open("llama-swap/coder")
    wait_until(lambda: not app.bg.busy and setup.modelId == "llama-swap/coder" and not setup.loading)
    for field, value in (("context", "inf"), ("max_tokens", "1e999"), ("context", "nan"), ("price_input", "nan"),
                         ("temperature", "inf"), ("budget_map", "-inf")):  # fmt: skip
        setup.discard()
        setup.setField(field, value)
        setup.save()
        wait_until(lambda: not app.bg.busy)
        assert "не число" in setup.error, (field, value, setup.error)
    assert not [c for c in app.client.model_calls if c[0] == "save"]


def test_the_picker_leaves_hidden_models_out_and_a_model_sets_its_depth(app):
    hidden = [{**MODELS[0], "hidden": True}, {**MODELS[1], "effort": "low"}]
    items = rows.picker_items(hidden, set(), "llama-swap/coder")
    assert [i["id"] for i in items if i["id"]] == ["llama-swap/coder"]
    assert "anthropic/claude-opus-5-5" in [i["id"] for i in rows.picker_items(hidden, set(), MODELS[0]["id"])]
    app._set_models(hidden)
    app.chooseEffort("max")
    app.chooseModel("anthropic/claude-opus-5-5")
    app.chooseModel("llama-swap/coder")
    assert app._effort == "low"  # the model's own depth (D39)


def test_the_depth_menu_offers_what_the_model_takes(app):
    """0.1.13: Qwen3.8's chat template takes xhigh, medium and low only (the hub reads them into its capabilities):
    the depth menu offers those, the chip and a message say the nearest at or below the chosen one; back on a model
    that takes any, the depth chosen is as it was."""
    qwen = {"id": "llama-swap/qwen38", "model_ref": "qwen38", "name": "Qwen3.8", "locality": "local", "prices": {},
            "capabilities": {"efforts": ["low", "medium", "xhigh"]}}  # fmt: skip
    app._set_models([*MODELS, qwen])
    app.chooseModel("anthropic/claude-opus-5-5")
    app.chooseEffort("max")
    assert len(app.efforts) == 5
    app.chooseModel("llama-swap/qwen38")
    assert [e["value"] for e in app.efforts] == ["low", "medium", "xhigh"]
    assert (app.effort, app.effortLabel) == ("xhigh", "очень высокая")
    app.send("привет")
    wait_until(lambda: app.client.sent)
    assert app.client.sent[-1][2:4] == ("llama-swap/qwen38", "xhigh")
    app.chooseEffort("high")  # not one of its own: as near as it takes
    assert app.effort == "medium"
    app.chooseModel("anthropic/claude-opus-5-5")
    assert app.effort == "high" and len(app.efforts) == 5  # the depth chosen, as it was
    # the models sheet's own depth for a model: «as in the chat» and the ones it takes
    from app import presenter

    assert presenter.model_efforts(qwen) == ["low", "medium", "xhigh"] and len(presenter.model_efforts(MODELS[0])) == 5
    assert [v for v, _ in presenter.efforts(["xhigh", "low"])] == ["low", "xhigh"]


def test_program_rows_filters_and_questions():
    from app.ui import programs

    shown = programs.program_rows(PROGRAMS, "all", "")
    assert [r["name"] for r in shown] == ["7-Zip", "Блокнот", "Telegram"]  # gone and undecided: not shown
    assert shown[0]["detail"] == "Igor Pavlov · 26.02" and shown[1]["detail"].endswith("Microsoft Store")
    assert shown[2]["fresh"] and shown[1]["path"].endswith("Notepad")
    assert [r["name"] for r in programs.program_rows(PROGRAMS, "undecided", "")] == ["Блокнот", "Telegram"]
    assert [r["name"] for r in programs.program_rows(PROGRAMS, "new", "")] == ["Telegram"]
    assert [r["name"] for r in programs.program_rows(PROGRAMS, "all", "pavlov")] == ["7-Zip"]  # by publisher too
    assert programs.counts(PROGRAMS) == {"all": 3, "allowed": 1, "denied": 0, "undecided": 2, "new": 1}
    assert [q["name"] for q in programs.questions(PROGRAMS)] == ["Telegram"]
    gone_but_allowed = {**PROGRAMS[3], "decision": "allow"}  # its decision is worth seeing
    assert programs.program_rows([gone_but_allowed], "all", "")[0]["detail"] == "не найдена на компьютере"
    # 25.2: a Steam game by its folder, a program seen by its open window
    game = {"id": "g", "name": "Witcher", "kind": "game", "exe": "", "folder": "D:\\Steam\\common\\Witcher",
            "decision": None, "fresh": True, "removed": False}  # fmt: skip
    seen = {"id": "w", "name": "Terminal (mintty)", "kind": "window", "publisher": "Thomas Wolff",
            "exe": "C:\\Git\\usr\\bin\\mintty.exe", "decision": None, "fresh": True, "removed": False}  # fmt: skip
    rows_ = programs.program_rows([game, seen], "all", "")
    assert [(r["detail"], r["path"]) for r in rows_] == [("игра Steam", "D:\\Steam\\common\\Witcher"),
                                                         ("Thomas Wolff · найдена по открытому окну",
                                                          "C:\\Git\\usr\\bin\\mintty.exe")]  # fmt: skip


SHOWN = "Показать в Finder" if sys.platform == "darwin" else "Показать в проводнике"  # a file's button (M1.6)


def picked(windows: str, mac: str) -> tuple[str, str]:
    """A file dialog's answer - a file:// address - and the path the window takes from it, as the system writes one:
    Windows' or a Mac's (the macOS plan, M1.7; `file:///D:/x` is `/D:/x` on a Mac)."""
    path = windows if os.name == "nt" else mac
    return QUrl.fromLocalFile(path).toString(), path


def test_the_programs_window_part(app):
    progs, client = app.programs, app.client
    wait_until(lambda: progs.rows.rows)
    assert [r["name"] for r in progs.rows.rows] == ["7-Zip", "Блокнот", "Telegram"]
    assert [q["name"] for q in progs.pending] == ["Telegram"] and progs.offer == 0
    assert progs.filters[0]["name"] == "Все 3" and "Агенту разрешено программ: 1" in progs.status
    # the settings' audit (Н11): an undecided program is not a denied one - opened after asking, «Полный» drives it
    assert "«Полный»" in progs.status and "спросив" in progs.status and "запрещённая" not in progs.status

    asked = []
    progs.pendingChanged.connect(lambda: asked.append(len(progs.pending)))
    progs.decide("ptg", "allow")  # from the question: the list and the question follow at once
    assert progs.pending == [] and asked == [0]
    assert next(r for r in progs.rows.rows if r["id"] == "ptg")["decision"] == "allow"
    wait_until(lambda: ("decide", "ptg", "allow") in client.program_calls)
    progs.decide("ptg", "")  # taking it back: not decided (no)
    wait_until(lambda: ("decide", "ptg", None) in client.program_calls)

    progs.setView("undecided")
    assert [r["name"] for r in progs.rows.rows] == ["Блокнот", "Telegram"]
    progs.setQuery("блок")
    assert [r["name"] for r in progs.rows.rows] == ["Блокнот"]
    progs.setQuery("")
    progs.setView("all")

    # a new program found by the hub: a notice outside the window, and the question
    client.program_list.append({**PROGRAMS[2], "id": "pnew", "name": "Новая", "first_seen": "2026-10-27T17:00:00Z"})
    notices = []
    progs.requested.connect(lambda title, text: notices.append((title, text)))
    send(app, "programs.found", {"programs": [{"id": "pnew", "name": "Новая"}]})
    wait_until(lambda: [q["id"] for q in progs.pending] == ["pnew"])
    assert notices == [("Новая программа", "Новая — разрешить автономному агенту?")]
    progs.later("pnew")
    assert progs.pending == []
    wait_until(lambda: ("later", "pnew") in client.program_calls)

    # after the first look: one offer, and "choose" opens the list on the undecided
    client.program_offer = {"count": 223}
    progs.load()
    wait_until(lambda: progs.offer == 223)
    opened_ui = []
    app.uiRequested.connect(opened_ui.append)
    progs.openList()
    assert progs.offer == 0 and opened_ui == ["programs"] and progs.view == "undecided"
    wait_until(lambda: ("dismiss",) in client.program_calls)

    url, path = picked("C:/Tools/portable.exe", "/Applications/Portable.app")
    progs.addProgram(url)
    wait_until(lambda: any(r["name"] == "Portable" for r in progs.rows.rows))
    assert ("add", path) in client.program_calls
    progs.removeProgram("pm")
    wait_until(lambda: all(r["id"] != "pm" for r in progs.rows.rows))
    progs.scan()
    assert progs.scanning
    wait_until(lambda: ("scan",) in client.program_calls)
    from app.ui import feed_rows

    found = feed_rows.describe({"type": "programs.found", "payload": {"programs": [{"name": "Telegram"}]}},
                               projects={}, chats={})  # fmt: skip
    assert found["title"] == "Найдена новая программа: «Telegram»" and found["group"] == "agent"
    decided = {"type": "program.decided", "payload": {"name": "Telegram", "decision": "deny"}}
    assert feed_rows.describe(decided, projects={}, chats={})["title"] == "Программа «Telegram»: запрещена агенту"


def test_quick_decisions_about_a_program_reach_the_hub_in_their_order(app):
    """The settings' audit (Н42 a): «Разрешена», then «Запрещена» quickly - two calls on the window's pool raced, the
    first could reach the hub last, and the hub kept «allow» while the person's last click was «deny». Now a program
    has one call at a time; the latest choice goes when the one before has answered."""
    import threading

    progs, client = app.programs, app.client
    wait_until(lambda: progs.rows.rows)
    held, decide = threading.Event(), client.decide_program
    first = []

    def slow(program_id, decision):
        if not first:  # the first call is slow to come; a second, sent meanwhile, would overtake it
            first.append(decision)
            held.wait(5)
        return decide(program_id, decision)

    client.decide_program = slow
    progs.decide("ptg", "allow")
    progs.decide("ptg", "")
    progs.decide("ptg", "deny")  # the last click
    time.sleep(0.2)
    held.set()
    wait_until(lambda: not app.bg.busy)
    calls = [c for c in client.program_calls if c[0] == "decide"]
    assert calls == [("decide", "ptg", "allow"), ("decide", "ptg", "deny")]  # the one between never mattered
    assert next(p for p in client.program_list if p["id"] == "ptg")["decision"] == "deny"
    assert next(r for r in progs.rows.rows if r["id"] == "ptg")["decision"] == "deny"


def test_the_program_question_and_list_in_the_window(qapp):
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)

    def drawn(condition) -> None:
        """Offscreen, frames drive a popup's fade in and out: draw them while waiting."""
        for _ in range(150):
            quick.window.grabWindow()
            QApplication.processEvents()
            if condition():
                return
            time.sleep(0.02)
        assert condition()

    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.programs.pending)
        for _ in range(10):
            QApplication.processEvents()
        popup = quick.window.findChild(QObject, "newProgramPopup")
        drawn(lambda: popup.property("opened"))
        assert quick.window.findChild(QObject, "newProgramName").property("text") == "Telegram"
        quick.window.findChild(QObject, "denyProgram").clicked.emit()
        wait_until(lambda: ("decide", "ptg", "deny") in client.program_calls)
        drawn(lambda: not popup.property("visible"))

        client.program_offer = {"count": 223}  # the first look's offer
        app.programs.load()
        drawn(lambda: popup.property("opened"))
        quick.window.findChild(QObject, "chooseProgramsOffer").clicked.emit()
        sheet = quick.window.findChild(QObject, "programsSheet")
        drawn(lambda: sheet.property("opened"))
        listed = quick.window.findChild(QObject, "programList")
        assert listed.property("count") == 1  # the undecided: Блокнот
        QMetaObject.invokeMethod(sheet, "close")
        assert quick.warnings == []
    finally:
        quick.close()


# --- stage 2: projects ---


def test_project_rows():
    marks = project_rows.marks(GIT["changes"])
    assert marks == {"src/app.py": "M", "src": "•", "notes.txt": "U", "old.py": "D"}
    assert project_rows.mark({"index": "R", "worktree": " "}) == "R"
    assert project_rows.mark({"index": "U", "worktree": "U"}) == "!"
    assert project_rows.git_summary(GIT) == "main · ↑1 ↓0 · 3 изменения"
    assert project_rows.git_summary({"repo": False}) == "не git-репозиторий"
    assert [(c["name"], c["folder"], c["label"]) for c in project_rows.change_rows(GIT["changes"])] == [
        ("app.py", "src", "изменён"),
        ("notes.txt", "", "новый"),
        ("old.py", "", "удалён"),
    ]
    rows_ = project_rows.tree_rows(TREE[""], 0, marks)
    assert [(r["name"], r["depth"], r["status"]) for r in rows_] == [
        ("src", 0, "•"),
        ("logo.png", 0, ""),
        ("README.md", 0, ""),
    ]
    # one text (24.1), its colours the editor's highlighter's: the lexer's name; the last newline is no empty line
    code = project_rows.code_view("".join(f"x = {n}\r\n" for n in range(10)) + "\tlong = 1\n", "a.py")
    assert code["text"] == "".join(f"x = {n}\n" for n in range(10)) + "\tlong = 1" and "chunks" not in code
    assert (code["lexer"], code["lines"], code["digits"]) == ("python", 11, 2)
    assert code["columns"] == project_rows.TAB_COLUMNS + len("long = 1")  # the width, without a layout
    plain = project_rows.code_view("<b>не html</b>", "notes.unknownext")
    assert plain["text"] == "<b>не html</b>" and plain["lexer"] == ""
    big = project_rows.code_view("x = 1\n" * 200_000, "big.py")  # 1.2 MB: in pieces, plain
    assert "text" not in big and big["lexer"] == "" and len(big["chunks"]) == 667  # of 300 lines
    diff = project_rows.diff_view("@@ -1 +1 @@\n-old <x>\n+new\n same\n")
    assert diff == {"text": "@@ -1 +1 @@\n-old <x>\n+new\n same", "lexer": "diff", "columns": 11, "digits": 0}
    view = project_rows.file_view({"path": "src/app.py", "size": 26, "text": FILES["src/app.py"], "encoding": "utf-8"})
    assert (view["name"], view["folder"], view["linesText"], view["sizeText"]) == ("app.py", "src", "2 строки", "26 Б")
    assert view["lang"] == "python" and view["lexer"] == "python"  # the header's language, the viewer's colours


def test_projects_tree_files_and_git(app, clipboard_stand_in):
    projects = app.projects
    assert [p["id"] for p in projects.projectList] == ["p1"] and projects.currentId == ""
    projects.openProject("p1")
    wait_until(lambda: len(projects.tree.rows) == 3 and projects.git.get("repo"))
    assert app.settings.value("projects/current") == "p1"
    assert projects.git["summary"] == "main · ↑1 ↓0 · 3 изменения"
    assert projects.tree.rows[0]["status"] == "•"  # a folder with a change inside
    projects.toggleDir(0)
    wait_until(lambda: len(projects.tree.rows) == 5)
    assert [(r["name"], r["depth"], r["status"]) for r in projects.tree.rows[:3]] == [
        ("src", 0, "•"),
        ("deep", 1, ""),
        ("app.py", 1, "M"),
    ]
    projects.toggleDir(1)
    wait_until(lambda: len(projects.tree.rows) == 6)
    assert projects.tree.rows[2]["path"] == "src/deep/x.txt" and projects.tree.rows[2]["depth"] == 2
    projects.refresh()  # open folders stay open
    wait_until(lambda: not app.bg.busy)
    assert len(projects.tree.rows) == 6 and projects.tree.rows[1]["open"]
    projects.toggleDir(0)  # closing a folder closes what is open inside it
    assert [r["name"] for r in projects.tree.rows] == ["src", "logo.png", "README.md"]

    projects.openFile("src/app.py", False)
    wait_until(lambda: projects.file.get("path") == "src/app.py")
    assert projects.file["lexer"] == "python" and projects.file["hasDiff"] and projects.file["mark"] == "M"
    assert projects.file["linesText"] == "2 строки"
    assert projects.openPath == "src/app.py"  # what the tree's rows read: not the whole file each
    assert "chunks" not in projects.file and "text" not in projects.file  # the text goes to the viewer alone
    assert projects.fileShown["key"] == "src/app.py" and projects.fileShown["lexer"] == "python"
    assert projects.fileShown["text"] == FILES["src/app.py"].rstrip("\n")
    projects.copyFile()
    assert clipboard_stand_in.text() == FILES["src/app.py"]
    projects.showDiff(True)
    wait_until(lambda: projects.file.get("diffMode"))
    assert "+print('new')" in projects.fileShown["text"] and projects.fileShown["lexer"] == "diff"
    assert projects.fileShown["key"] == "src/app.py:diff" and projects.fileShown["digits"] == 0
    projects.openFile("logo.png", False)
    wait_until(lambda: projects.file.get("path") == "logo.png")
    assert projects.file["binary"] and not projects.file["hasDiff"]
    projects.openFile("old.py", True)  # deleted: only its diff
    wait_until(lambda: projects.file.get("path") == "old.py")
    assert projects.file["missing"] and projects.file["diffMode"]
    shown = projects.fileShown
    app.setTheme("light")
    assert projects.fileShown == shown  # the colours are the viewer's highlighter's: the text is not sent again
    projects.closeFile()
    assert projects.file == {} and projects.openPath == "" and projects.fileShown == {}


def test_adding_and_removing_projects(app):
    projects = app.projects
    url, path = picked("D:/Work/new", "/Users/me/Work/new")
    projects.addProject(url)
    wait_until(lambda: projects.currentId == "p2")
    assert app.client.project_list[-1]["path"] == path
    assert [p["name"] for p in projects.projectList] == ["LocalChat", "new"]
    projects.addProject(path)
    wait_until(lambda: app.flashError)
    assert "already a project" in app.flashText
    projects.askRemoveProject("p2")
    wait_until(lambda: app.question)
    assert "new" in app.question["title"] and "терминал" not in app.question["text"]  # it has none
    app.answer(True)
    wait_until(lambda: projects.currentId == "")
    assert [p["id"] for p in projects.projectList] == ["p1"] and projects.tree.rows == []
    # ВО37: a project's terminals end with it - the question says how many are running, before the answer
    app.client.term_list.append({**TERMINAL, "id": "t2", "status": "exited", "exit_code": 0})
    app.client.term_list.append({**TERMINAL, "id": "t3"})
    projects.askRemoveProject("p1")
    wait_until(lambda: app.question)
    assert "Работающие терминалы проекта (2) закроются" in app.question["text"]
    app.answer(False)
    asked, app.client.terminals = app.client.terminals, lambda _pid: (_ for _ in ()).throw(HubError("no hub"))
    projects.askRemoveProject("p1")  # the hub does not say: the question is asked all the same
    wait_until(lambda: app.question)
    assert "LocalChat" in app.question["title"] and "терминал" not in app.question["text"]
    app.answer(False)
    app.client.terminals = asked
    assert [p["id"] for p in projects.projectList] == ["p1"]
    projects.openProject("p1")
    wait_until(lambda: projects.tree.rows)
    send(app, "project.removed", {"id": "p1"})  # removed elsewhere
    assert projects.currentId == "" and projects.projectList == []


def test_the_window_subscribes_to_every_event_it_handles():
    """An event type the controller handles but the event thread does not subscribe to never arrives (project
    events were missed this way once): every handled type must match the subscription."""
    import re
    from pathlib import Path

    from app import events
    from hub.events import matches

    handled = set()
    for name in ("controller.py", "projects.py", "terminals.py", "feed_rows.py"):
        source = (Path(events.__file__).parent / "ui" / name).read_text(encoding="utf-8")
        handled |= set(re.findall(r'case "([a-z_]+\.[a-z_.]+)"', source))
        handled |= set(re.findall(r'\| "([a-z_]+\.[a-z_.]+)"', source))
        for group in re.findall(r'kind (?:==|in) (\("[^)]*\)|"[^"]*")', source):
            handled |= {k for k in re.findall(r'"([a-z_]+\.[a-z_.]+)"', group)}
        handled |= {f"{prefix}x" for prefix in re.findall(r'kind\.startswith\("([a-z_]+\.)"\)', source)}
    assert {"chat.delta", "project.files", "project.git", "budget.warning", "system.status", "git.head",
            "port.opened", "terminal.output"} <= handled  # fmt: skip
    missing = sorted(k for k in handled if not matches(k, tuple(events.TOPICS)))
    assert missing == []


def test_row_model_sync_changes_only_what_differs(qapp):
    model = RowModel(roles=TREE_ROLES)
    seen = []
    model.modelReset.connect(lambda: seen.append("reset"))
    model.rowsInserted.connect(lambda _p, first, last: seen.append(("insert", first, last)))
    model.rowsRemoved.connect(lambda _p, first, last: seen.append(("remove", first, last)))
    model.dataChanged.connect(lambda top, _b, _r: seen.append(("change", top.row())))

    def row(key, status=""):
        return {"key": key, "name": key, "path": key, "depth": 0, "dir": False, "open": False, "status": status}

    model.sync([row("a"), row("b"), row("c")])
    assert seen == [("insert", 0, 2)]
    seen.clear()
    model.sync([row("a"), row("new"), row("b"), row("c", "M")])  # one inserted, one changed in place
    assert seen == [("insert", 1, 1), ("change", 3)]
    seen.clear()
    model.sync([row("a"), row("c", "M")])
    assert seen == [("remove", 1, 2)]
    assert [r["key"] for r in model.rows] == ["a", "c"] and "reset" not in seen


def test_projects_follow_the_hubs_events(app):
    projects, client = app.projects, app.client
    projects.openProject("p1")
    wait_until(lambda: len(projects.tree.rows) == 3 and projects.git.get("repo"))
    projects.toggleDir(0)
    wait_until(lambda: len(projects.tree.rows) == 5)
    projects.openFile("src/app.py", False)
    wait_until(lambda: projects.file.get("path") == "src/app.py")

    # a new file in an open folder, and the open file changed on disk
    client.tree_data["src"].append({"name": "new.py", "path": "src/new.py", "dir": False, "size": 3})
    client.files["src/app.py"] = "print('changed')\n"
    send(app, "project.files", {"project_id": "p1", "changed": ["src/new.py", "src/app.py"],
                                        "folders": ["src"], "more": False})  # fmt: skip
    wait_until(lambda: any(r["path"] == "src/new.py" for r in projects.tree.rows))
    wait_until(lambda: "changed" in projects.fileShown["text"])
    assert projects.file["linesText"] == "1 строка"
    # the «Проекты» audit, finding 10: the tree is read again in one request - the hub asks git once for all the
    # open folders; it was a request, and git asked anew, for each of them
    assert client.tree_calls[-1] == ("", "src"), client.tree_calls

    # a hub older than the window (it lives on while a checkout is updated) has no such request: folder by folder
    client.old_hub = True
    client.tree_data["src"].append({"name": "newer.py", "path": "src/newer.py", "dir": False, "size": 3})
    send(app, "project.files", {"project_id": "p1", "changed": ["src/newer.py"], "folders": ["src"], "more": False})
    wait_until(lambda: any(r["path"] == "src/newer.py" for r in projects.tree.rows))
    assert sorted(client.tree_calls[-2:]) == ["", "src"]
    client.old_hub = False

    # a change in a closed folder or in another project costs nothing
    calls = len(client.tree_calls)
    send(app, "project.files", {"project_id": "p1", "changed": ["src/deep/x.txt"], "folders": ["src/deep"]})
    send(app, "project.files", {"project_id": "p9", "changed": [], "folders": [""]})
    wait_until(lambda: not app.bg.busy)
    assert len(client.tree_calls) == calls

    # git says the work was committed: the marks go, the open file has no diff any more
    send(app, "project.git", {**GIT, "project_id": "p1", "changes": [], "log": []})
    assert projects.git["summary"] == "main · ↑1 ↓0 · без изменений"
    assert all(r["status"] == "" for r in projects.tree.rows)
    assert projects.file["hasDiff"] is False and projects.file["mark"] == ""

    # the open file is deleted: shown as deleted, no error
    del client.files["src/app.py"]
    send(app, "project.files", {"project_id": "p1", "changed": ["src/app.py"], "folders": ["src"]})
    wait_until(lambda: projects.file.get("missing"))
    assert projects.file["path"] == "src/app.py" and not app.flashError


def test_project_processes(app):
    projects, client = app.projects, app.client
    projects.openProject("p1")
    wait_until(lambda: len(projects.processes) == 3)
    rows_ = projects.processes
    assert [(r["name"], r["depth"], r["args"]) for r in rows_[:2]] == [
        ("python.exe", 0, "-m http.server 8000"),
        ("node.exe", 1, "vite"),
    ]
    assert rows_[0]["cpu"] == "1.5%" and rows_[1]["cpu"] == "" and rows_[1]["memory"] == "2.0 ГБ"
    assert rows_[1]["folder"] == "web" and rows_[2]["hub"]
    assert projects.processesSummary == "3 процесса · порты 5173, 8000, 8765"

    projects.askStopProcess(99)  # the hub itself: not offered
    assert app.question == {}
    projects.askStopProcess(11)
    assert "node.exe" in app.question["title"]
    app.answer(True)
    wait_until(lambda: client.stopped == [11])

    # the hub's scan arrives as an event; another project's processes do not touch this one
    send(app, "processes.changed", {"projects": {"p1": PROCESSES["p1"][:1], "p9": PROCESSES["p1"]}})
    assert len(projects.processes) == 1 and projects.processesSummary == "1 процесс · порт 8000"
    send(app, "processes.changed", {"projects": {}})
    assert projects.processes == [] and projects.processesSummary == ""

    # ВО95: one the hub runs under (AFO's own folder a project: the window that started it) - not offered either
    send(app, "processes.changed", {"projects": {"p1": [{**PROCESSES["p1"][0], "holds_hub": True}]}})
    assert projects.processes[0]["holds_hub"] and not projects.processes[0]["hub"]
    projects.askStopProcess(10)
    assert app.question == {}


def test_a_goal_whose_first_turn_did_not_begin_is_not_said_to_have_begun(app):
    """«Мельче» of the internal errors' audit (after ВО71): a goal whose first turn did not begin comes back from the
    hub «ждёт вас», with why - the window still said «модель начала работу». It says what stands, and why."""
    opened(app)
    detail = "следующий ход не начался: модель не отвечает"
    app.client.set_goal = lambda cid, contract: {"id": "g1", "conversation_id": cid, "status": "blocked",
                                                 "detail": detail}  # fmt: skip
    view = app.goal_view
    view.openEditor("Тесты проходят")
    view.addCriterion("semantic")
    view.setCriterion(0, "rule", "README описывает запуск")
    view.start()
    wait_until(lambda: not app.bg.busy and app.flashText)
    assert app.flashText == f"Цель поставлена, но ждёт вас: {detail}"


def test_search_in_a_project(app):
    projects, client = app.projects, app.client
    projects.openProject("p1")
    wait_until(lambda: projects.tree.rows)
    projects.search("pri", False, False)
    projects.search("print", False, False)  # typing: only the last one goes out
    assert projects.searchActive and projects.searchSummary == "поиск…"
    wait_until(lambda: projects.searchRows)
    assert client.searches == [("print", False, "smart")]
    assert [(r["kind"], r["path"], r["line"]) for r in projects.searchRows] == [
        ("file", "src/app.py", 0),
        ("match", "src/app.py", 1),
        ("match", "src/app.py", 2),
    ]
    assert projects.searchRows[0]["count"] == 2
    assert projects.searchRows[1]["html"].startswith('<span style="background-color:')  # the match is marked
    assert projects.searchSummary == "2 совпадения в 1 файле"
    projects.search("print", True, True)
    wait_until(lambda: len(client.searches) == 2)
    assert client.searches[-1] == ("print", True, "sensitive")

    projects.openFileAt("src/app.py", 2)
    wait_until(lambda: projects.file.get("gotoSeq"))
    assert projects.file["gotoLine"] == 2 and projects.file["gotoOffset"] == len("print('hi')\n")
    calls, seq = len(client.file_calls), projects.file["gotoSeq"]
    projects.openFileAt("src/app.py", 1)  # the same file: no reload, just another place
    assert projects.file["gotoOffset"] == 0 and projects.file["gotoSeq"] == seq + 1
    assert len(client.file_calls) == calls
    projects.openFile("README.md", False)  # from the tree: from the top
    wait_until(lambda: projects.file.get("path") == "README.md")
    assert projects.file["gotoOffset"] == -1

    projects.search("nothing-here", False, False)
    wait_until(lambda: projects.searchSummary == "ничего не найдено")
    projects.clearSearch()
    assert not projects.searchActive and projects.searchRows == []


def test_symbols_in_the_window(app):
    projects, client = app.projects, app.client
    projects.openProject("p1")
    wait_until(lambda: projects.tree.rows)
    projects.search("ru", False, False)
    wait_until(lambda: client.searches)
    projects.setSymbolSearch(True)  # the same query again, now in the symbol index
    assert projects.symbolSearch
    wait_until(lambda: client.symbol_calls)
    wait_until(lambda: projects.searchRows and projects.searchRows[0]["kind"] == "symbol")
    assert client.symbol_calls == [("ru", "")]
    row = projects.searchRows[0]
    assert (row["name"], row["container"], row["folder"], row["badge"], row["line"]) == (
        "run",
        "App",
        "src/app.py:2",
        "ƒ",
        2,
    )
    assert row["tip"] == "метод: def run(self): print('hi')"
    assert projects.searchSummary == "1 определение"
    projects.search("partial", False, False)
    wait_until(lambda: projects.searchSummary == "определений не найдено · индекс ещё строится")
    projects.setSymbolSearch(False)
    wait_until(lambda: client.searches[-1] == ("partial", False, "smart"))

    from app.ui import project_rows

    many = {"symbols": [{"path": "a.py", "name": "x", "kind": "function", "line": 1, "end_line": 1, "container": "",
                         "signature": "def x():"}], "total": 120, "complete": True}  # fmt: skip
    assert project_rows.search_summary(many) == "120 определений (показаны первые)"

    # the outline of the open file
    projects.openFile("README.md", False)
    wait_until(lambda: projects.file.get("path") == "README.md")
    assert not projects.file["outline"]  # not code
    projects.openFile("src/app.py", False)
    wait_until(lambda: projects.file.get("path") == "src/app.py")
    assert projects.file["outline"] and projects.outline["rows"] == []
    projects.loadOutline()
    assert projects.outline["state"] == "loading"
    wait_until(lambda: projects.outline["state"] == "ready")
    assert [(r["name"], r["depth"], r["badge"], r["line"]) for r in projects.outline["rows"]] == [
        ("App", 0, "C", 1),
        ("run", 1, "ƒ", 2),
    ]
    assert client.symbol_calls[-1] == ("", "src/app.py")
    projects.openFile("README.md", False)
    wait_until(lambda: projects.file.get("path") == "README.md")
    assert projects.outline["rows"] == []  # it belonged to the other file


def test_feed_rows():
    from datetime import datetime

    from app.ui import feed_rows

    now = datetime.fromisoformat("2026-10-27T12:00:00+00:00")
    rows_ = feed_rows.feed_rows(FEED, projects={"p1": "LocalChat"}, chats={"c1": "Первый"}, now=now)
    assert [r.get("section") or r["title"] for r in rows_] == [
        "Сегодня",
        "Открыт порт :8000 — python.exe",
        "Коммит в main: fix",
        "Ответ в чате «Первый»",
        "20 октября",
        "Терминал «npm test» завершился с кодом 2",
    ]  # chat.message is plumbing, not news
    assert rows_[1]["project"] == "LocalChat" and rows_[1]["detail"] == "-m http.server 8000"
    assert rows_[3]["detail"] == "1.2K ток. ответа · $0.01" and rows_[5]["level"] == "error"
    git_only = feed_rows.feed_rows(FEED, projects={}, chats={}, group="git", now=now)
    assert [r.get("section") or r["title"] for r in git_only] == ["Сегодня", "Коммит в main: fix"]
    assert feed_rows.day_label("2025-01-03T10:00:00Z", now) == "3 января 2025"
    assert feed_rows.describe({"type": "budget.changed", "payload": {}}, projects={}, chats={})["group"] == "budgets"
    stopped = {"type": "terminal.exited", "payload": {"title": "dev", "stopped": True, "exit_code": 1}}
    assert feed_rows.describe(stopped, projects={}, chats={})["title"] == "Терминал «dev» остановлен"
    titles = {kind: feed_rows.describe({"type": kind, "payload": payload}, projects={}, chats={})["title"]
              for kind, payload in [("secrets.changed", {"title": "Google Gemini", "set": True}),
                                    ("connections.denied", {"wait": 30}),
                                    ("llama_swap.started", {"ready": True})]}  # fmt: skip
    assert titles == {"secrets.changed": "Подключение «Google Gemini» задано",
                      "connections.denied": "Неверный пароль подключений",
                      "llama_swap.started": "Хаб запустил llama-swap"}  # fmt: skip


def test_the_feed(app):
    feed = app.feed
    feed.load()
    wait_until(lambda: feed.items)
    assert [r["id"] for r in feed.items if not r.get("section")] == [9, 7, 6, 5]
    feed.setGroup("processes")
    assert [r["id"] for r in feed.items if not r.get("section")] == [9]
    feed.setGroup("all")
    # a stored event that comes live joins at the top; a live-only one does not
    app.on_event({"id": 10, "ts": "2026-10-27T01:06:00.000Z", "type": "port.closed", "project_id": "p1",
                  "payload": {"project_id": "p1", "port": 8000, "name": "python.exe"}})  # fmt: skip
    app.on_event({"id": None, "type": "port.closed", "payload": {"port": 1}})
    assert [r["id"] for r in feed.items if not r.get("section")][:2] == [10, 9]
    # the open project's latest events, for its overview
    app.projects.openProject("p1")
    wait_until(lambda: feed.recent)
    assert [r["id"] for r in feed.recent] == [9, 7, 5]
    app.on_event({"id": 11, "ts": "2026-10-27T01:07:00.000Z", "type": "terminal.started", "project_id": "p1",
                  "payload": {"terminal": {"title": "PowerShell", "cwd": "D:/x"}}})  # fmt: skip
    assert [r["id"] for r in feed.recent][:2] == [11, 9]
    assert feed.items[1]["title"] == "Запущен терминал: PowerShell"
    # a window open for days does not keep every event: the oldest wait for "show more"
    from app.ui.feed import KEPT

    for n in range(KEPT):
        app.on_event({"id": 100 + n, "ts": "2026-10-27T02:00:00.000Z", "type": "port.closed", "project_id": "p1",
                      "payload": {"project_id": "p1", "port": n, "name": "python.exe"}})  # fmt: skip
    assert len(feed._events) == KEPT and feed.more and feed._events[0]["id"] == 100 + KEPT - 1


def test_project_settings(app):
    projects, client = app.projects, app.client
    projects.openProject("p1")
    wait_until(lambda: projects.currentId == "p1")
    assert not projects.currentCloud and projects.currentDescription == ""
    projects.saveSettings("  Мой хаб ", "бэкенд   и\nокно", True)
    wait_until(lambda: client.updates)
    assert client.updates == [("p1", {"name": "Мой хаб", "description": "бэкенд и окно", "cloud_ok": True})]
    wait_until(lambda: projects.currentCloud)
    assert projects.currentName == "Мой хаб" and projects.currentDescription == "бэкенд и окно"
    rows_ = project_rows.tree_rows([{"name": ".env", "path": ".env", "dir": False, "secret": True}], 0, {})
    assert rows_[0]["secret"] is True


def test_tool_rows():
    assert rows.tool_label("read_file", {"path": "a.py", "start_line": 301}) == "Читаю a.py со строки 301"
    assert rows.tool_label("search_code", {"query": "budget"}) == "Ищу «budget»"
    assert rows.tool_label("list_files", {}) == "Смотрю файлы проекта"
    assert rows.tool_label("terminal_output", {"terminal": "dev"}) == "Читаю терминал «dev»"
    assert rows.tool_label("mystery", None) == "mystery"
    batch = {"tasks": [{"task_id": "a", "agent_profile": "Писатель", "prompt": "x"},
                       {"task_id": "b", "agent_profile": "Тестер", "prompt": "y", "dependencies": ["a"]},
                       {"task_id": "c", "agent_profile": "Писатель", "prompt": "z"}]}  # fmt: skip
    assert rows.tool_label("delegate_tasks", batch) == "Поручаю 3 задачи: «Писатель», «Тестер»"  # 16.1, D50
    assert rows.tool_label("delegate_tasks", {}) == "Поручаю 0 задач"
    assert rows.tool_label("generate_image", {"prompt": "рыжая лиса в снегу"}) == "Рисую «рыжая лиса в снегу»"  # 29.6а
    assert rows.tool_label("generate_video", {"prompt": "лиса бежит"}) == "Снимаю видео «лиса бежит»"  # 29.8б
    film = {"id": "f1", "name": "generate_video", "input": {"prompt": "лиса"}, "state": "running"}
    (filmed,) = rows.with_results([film], [{"type": "tool_result", "id": "f1", "name": "generate_video",
                                            "output": "Filmed", "error": False, "blob": "ef" * 32,
                                            "media_type": "image/webp"}])  # fmt: skip
    assert (filmed["video"], filmed["picture"]) == ("ef" * 32, "")  # a video plays from its file, not a provider
    from app.ui.install_view import picture_rows

    # 29.8а: a video model where videos are only in the cloud
    clip = {"id": "wan", "name": "Wan", "verdict": "no", "words": "видео на этом компьютере — только в облаке",
            "installed": [], "size": 9_000_000_000}  # fmt: skip
    (shown,) = picture_rows([clip])
    assert (shown["tone"], shown["canInstall"], shown["words"]) == ("error", False, clip["words"])
    from app.ui import agents as agent_view

    assert agent_view.TOOL_LABELS["delegate_tasks"] == "давать задачи пачкой, параллельно (координатор)"
    # (the agents' audit, #12) every tool an agent may be given has its words: three were shown by their code names
    from hub.agents import TOOL_NAMES

    assert sorted(set(TOOL_NAMES) - set(agent_view.TOOL_LABELS)) == []  # the old code: ask_user, git_log, web_search
    assert agent_view.TOOL_LABELS["generate_image"] == "рисовать картинки"
    call = {"id": "g1", "name": "generate_image", "input": {"prompt": "лиса"}, "state": "running"}
    drawn = {"type": "tool_result", "id": "g1", "name": "generate_image", "output": "Drawn: 640×384", "error": False,
             "blob": "ab" * 32, "media_type": "image/png", "size": 100}  # fmt: skip
    (shown,) = rows.with_results([call], [drawn])
    assert shown["picture"] == "image://pictures/blob/" + "ab" * 32 and shown["state"] == "ok"
    (plain,) = rows.with_results([call], [{**drawn, "blob": "", "error": True}])
    assert plain["picture"] == ""
    built = rows.rows_for(TOOL_HISTORY["messages"], {m["id"]: m for m in MODELS})
    assert [r["role"] for r in built] == ["user", "assistant", "assistant"]  # the results are not rows
    first, second = built[1]["tools"]
    assert (first["label"], first["state"], first["summary"], first["icon"]) == (
        "Читаю README.md", "ok", "README.md (lines 1-1 of 1)", "file")  # fmt: skip
    assert (second["state"], second["project"]) == ("error", "LocalChat")
    assert built[2]["tools"] == []


def test_a_chat_with_a_project_warns_of_a_model_that_takes_no_tools_or_little_context(qapp):
    """«Стабилизация», portion 6 (the user's words: «В списке моделей нет отметки, какие умеют работать с
    инструментами. В режиме проекта предупреждать, если выбранная модель не умеет»; «Контекст 8 тыс. … описание
    инструментов занимает 2,1 тыс.»): the picker says it at each local model the hub knows of; a chat with a project
    and a local model without tools, or with under 16K of context, says so above the input. Real QML."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy and app.projects.items)
        window.resize(1200, 800)
        window.show()
        coder = app.models["llama-swap/coder"]

        def caps(**these):  # the hub's catalog, as the window takes it
            app._set_models([{**m, "capabilities": these} if m["id"] == coder["id"] else m for m in app.model_list])

        caps(tools=False, context=32768)
        app.chooseModel("llama-swap/coder")
        note = quick.window.findChild(QObject, "projectWarning")
        assert app.projectWarning == "" and not note.property("visible")  # no project yet

        def local_note():  # in the section of local models, not the advice's
            return [i for i in app.pickerItems if i.get("id") == "llama-swap/coder"][-1]["note"]

        assert local_note().endswith(" · без инструментов")  # the old code: no word of it
        app.toggleChatProject("p1")
        assert app.projectWarning.startswith("«Coder» не умеет вызывать инструменты")
        wait_until(lambda: note.property("visible") and note.property("height") > 0)
        caps(tools=True, context=8192)
        assert app.projectWarning.startswith("У «Coder» 8 тыс. контекста")
        assert local_note().endswith(" · с инструментами")
        caps(tools=True, context=32768)
        wait_until(lambda: app.projectWarning == "" and not note.property("visible"))
        app.chooseModel("anthropic/claude-opus-5-5")  # a cloud one: its tools are its provider's
        assert app.projectWarning == "" and quick.warnings == []
    finally:
        quick.close()


def test_chat_projects_and_tool_calls(app):
    client = app.client
    wait_until(lambda: app.projects.items)
    assert [c["id"] for c in app.chatProjectChoices] == ["p1"] and app.chatProjects == []
    # a new chat: the project is attached with its first message, before it goes out
    app.toggleChatProject("p1")
    assert [p["name"] for p in app.chatProjects] == ["LocalChat"] and client.log == []
    app.chooseModel("anthropic/claude-opus-5-5")
    assert app.chatProjects[0]["hidden"] is True  # a cloud model, a local-only project
    app.chooseModel("llama-swap/coder")
    assert app.chatProjects[0]["hidden"] is False
    app.send("что в README?")
    wait_until(lambda: client.sent)
    assert client.log[:2] == [("projects", "c2", ["p1"]), ("send", "c2", "что в README?")]

    # a chat with tool calls: they show under the answer that made them, results joined
    app.openChat("ct")
    wait_until(lambda: len(app.messages.rows) == 3)
    assert app.chatProjects[0]["id"] == "p1" and app.currentMeta.startswith("3 сообщения")
    tools = app.messages.rows[1]["tools"]
    assert [t["state"] for t in tools] == ["ok", "error"]
    app.toggleTool(1, 0)
    assert app.messages.rows[1]["tools"][0]["open"] is True
    app.toggleChatProject("p1")  # an existing chat: the hub hears at once
    wait_until(lambda: client.log[-1] == ("projects", "ct", []))
    send(app, "chat.projects", {"conversation_id": "ct", "projects": ["p1"]})
    assert [p["id"] for p in app.chatProjects] == ["p1"]

    # live: an answer asking for a tool, then its result
    call = {"type": "tool_call", "id": "c9", "name": "git_status", "input": {"project": "LocalChat"}}
    send(app, "chat.message", {"conversation_id": "ct", "message": {"id": 21, "role": "assistant",
         "model_id": "llama-swap/coder", "content": [call]}})  # fmt: skip
    assert app.messages.rows[-1]["tools"][0]["state"] == "running"
    result = {"type": "tool_result", "id": "c9", "name": "git_status", "output": "branch main"}
    send(app, "chat.message", {"conversation_id": "ct", "message": {"id": 22, "role": "tool", "content": [result]}})
    assert app.messages.rows[-1]["tools"][0]["summary"] == "branch main" and len(app.messages.rows) == 4

    app.newChatAbout("p1")  # a session of the project: it stays in «Проекты» (2026-10-28, the user's word)
    assert app.mode == "projects" and app.showProjectChat and app.currentId == ""
    assert [p["id"] for p in app.chatProjects] == ["p1"]
    app.setMode("chats")


def test_the_context_inspector(app):
    client = app.client
    wait_until(lambda: app.projects.items)
    blocks = rows.context_rows(TOOL_HISTORY["messages"])
    assert [b["label"] for b in blocks] == ["Карта проектов", "Проект «LocalChat»", "Сейчас в «LocalChat»",
                                            "Инструменты и правила"]  # fmt: skip
    assert blocks[1]["local"] is True and blocks[0]["tokens"] == 10
    app.openChat("ct")
    wait_until(lambda: app.contextBlocks)
    assert app.contextTokens > 20 and app.contextSettings["map"] is True
    app.toggleContextBlock(1)
    assert app.contextBlocks[1]["open"] is True
    app.setContextLayer("live", False)
    wait_until(lambda: ("context", "ct", {"live": False}) in client.log)
    assert app.contextSettings["live"] is False
    app.pinFile("p1", "src/app.py")
    wait_until(lambda: any(e[0] == "context" and e[2].get("pinned") for e in client.log))
    assert app.contextSettings["pinned"][0]["name"] == "LocalChat/src/app.py"
    app.unpinFile(0)
    wait_until(lambda: client.log[-1] == ("context", "ct", {"pinned": []}))
    app.newChat()
    app.pinFile("p1", "x.py")  # no chat yet: nothing to pin to
    assert app.flashError and app.contextBlocks == []


def test_the_maps_projects_are_ticked_in_the_context_sheet(qapp):
    """«Стабилизация», portion 5 (the user's complaint 3 of 2026-11-27: «нужно сделать так, чтобы пользователь сам
    выбрал касаемые проекты»): «Контекст чата» lists every project with a tick - by default the chat's own and those
    linked to them, as the hub says, the chat's own first; a click on a project ticks it (the hub gets the whole list:
    the ticks are the user's from then on), «Как по умолчанию» forgets them. The map's switch is «Карта проектов»."""
    from PySide6.QtCore import QMetaObject, QObject
    from PySide6.QtQuick import QQuickItem

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.project_list += [{"id": "p2", "name": "Бэкенд", "path": "D:/back", "exists": True},
                                {"id": "p3", "name": "Архив", "path": "D:/old", "exists": True}]  # fmt: skip
        client.map_by_default = ["p1", "p2"]
        client.histories["ct"] = {**TOOL_HISTORY, "context": {
            "map": True, "live": True, "pinned": [], "mode": "ask", "map_projects": None, "map_shown": ["p1", "p2"],
            "map_chosen": False}}  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and len(app.projects.items) == 3)
        app.openChat("ct")
        wait_until(lambda: not app.bg.busy and app.currentId == "ct" and app.contextSettings.get("map_shown"))
        sheet = quick.window.findChild(QObject, "contextSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy)
        assert quick.window.findChild(QQuickItem, "contextMap").property("text") == "Карта проектов"
        assert [(r["name"], r["on"], r["note"]) for r in app.contextMapRows] == [
            ("LocalChat", True, "проект чата"),
            ("Архив", False, ""),
            ("Бэкенд", True, "связан с проектом чата"),
        ]
        reset = quick.window.findChild(QQuickItem, "mapDefault")
        column = quick.window.findChild(QQuickItem, "contextMapProjects")
        assert column.isVisible() and not reset.isVisible()

        def tick(name):  # a Repeater's row: among the column's items, not the window's children
            return next(c for c in column.childItems() if c.objectName() == f"mapProject_{name}")

        click(quick.window, tick("Архив"))
        wait_until(lambda: ("context", "ct", {"map_projects": ["p1", "p2", "p3"]}) in client.log and not app.bg.busy)
        assert [r["on"] for r in app.contextMapRows] == [True, True, True] and app.contextSettings["map_chosen"]
        assert [r["note"] for r in app.contextMapRows] == ["проект чата", "", ""]  # ticked: «linked» is not said
        wait_until(lambda: reset.isVisible())
        click(quick.window, tick("Бэкенд"))
        wait_until(lambda: ("context", "ct", {"map_projects": ["p1", "p3"]}) in client.log and not app.bg.busy)
        click(quick.window, reset)
        wait_until(lambda: ("context", "ct", {"map_default": True}) in client.log and not app.bg.busy)
        assert not app.contextSettings["map_chosen"] and [r["on"] for r in app.contextMapRows] == [True, False, True]
    finally:
        quick.close()


def test_project_cards(app):
    projects, client = app.projects, app.client
    projects.openProject("p1")
    wait_until(lambda: projects.currentId == "p1")
    wait_until(lambda: projects.card.get("state") == "none")
    app.chooseModel("anthropic/claude-opus-5-5")  # a cloud model chosen: the draft still goes to a local one
    projects.draftCard()
    wait_until(lambda: any(e[0] == "draft" for e in client.log))
    assert ("draft", "p1", "llama-swap/coder") in client.log and projects.card["state"] == "drafting"

    draft = {"text": "## Назначение\nДемо", "model_id": "llama-swap/coder", "version": 0}
    client.card_state = {**client.card_state, "drafting": False, "draft": draft}
    send(app, "card.drafted", {"project_id": "p1", "name": "LocalChat", "model_id": "llama-swap/coder"})
    wait_until(lambda: projects.card["state"] == "draft")
    assert projects.card["draft"] == "## Назначение\nДемо" and projects.card["draftModel"] == "Coder"

    projects.confirmCard("## Назначение\nДемо, поправлено")
    wait_until(lambda: projects.card["state"] == "confirmed")
    assert projects.card["version"] == 1 and projects.card["segments"][0]["kind"] == "prose"
    assert projects.card is projects.card  # read by some twenty bindings: built once, not once per read
    first = projects.card
    projects.cardChanged.emit()  # a theme switch, say: same inputs, same card
    assert projects.card is first
    app.chooseModel("llama-swap/coder")  # the writer is part of the card: a new one
    assert projects.card is not first and projects.card["writer"] == "Coder"
    send(app, "card.failed", {"project_id": "p1", "detail": "модель молчит"})
    wait_until(lambda: app.flashError)
    assert "модель молчит" in app.flashText
    assert projects.card["changes"] == ""  # the project has not moved since

    # the project moved on: the overview says so and offers an update; the draft shows what it changed (D24)
    changes = {"commits": 23, "new_folders": ["docs"], "gone_folders": [], "dependencies": ["pyproject.toml"],
               "significant": True}  # fmt: skip
    client.card_state = {**client.card_state, "changes": changes}
    projects.load_card()
    wait_until(lambda: projects.card["changes"])
    said = "С подтверждения карточки: 23 коммита; изменились pyproject.toml; новые папки: docs/"
    assert projects.card["changes"] == said
    projects.updateCard()
    wait_until(lambda: client.log[-1][-1] == "update")
    assert client.log[-1] == ("draft", "p1", "llama-swap/coder", "update")
    update = {"text": "## Назначение\nДемо, поправлено\n## Устройство\nновое", "model_id": "llama-swap/coder"}
    client.card_state = {**client.card_state, "drafting": False, "draft": update}
    send(app, "card.drafted", {"project_id": "p1", "name": "LocalChat", "model_id": "llama-swap/coder"})
    wait_until(lambda: projects.card["state"] == "draft")
    assert projects.card["changedSections"] == ["Устройство"]

    from app.ui import feed_rows, project_rows

    assert project_rows.changed_sections("## А\nраз\n## Б\nдва", "## А\nраз, правка\n## В\nтри") == [
        "А", "В", "Б (убран)"
    ]  # fmt: skip
    assert project_rows.card_changes({"commits": 2, "significant": False}) == ""
    lacks = ["Ключевые механизмы и где они"]  # 18.2: a card older than the section is worth an update too
    assert project_rows.card_changes({"commits": 2, "significant": False}, lacks) == (
        "В карточке нет раздела «Ключевые механизмы и где они»")  # fmt: skip
    assert project_rows.card_changes({"commits": 25, "significant": True}, lacks) == (
        "С подтверждения карточки: 25 коммитов; в карточке нет раздела «Ключевые механизмы и где они»")  # fmt: skip
    from datetime import UTC, datetime

    utc = datetime(2026, 10, 27, 0, 3, tzinfo=UTC)
    assert project_rows.local_time("2026-10-27T00:03:00Z") == utc.astimezone().strftime("%d.%m.%Y %H:%M")
    assert projects.card["versions"][0]["when"] == project_rows.local_time(projects.card["versions"][0]["created_at"])

    payload = {"name": "LocalChat", "version": 3, "restored_from": 1}
    shown = feed_rows.describe({"type": "card.confirmed", "payload": payload}, projects={}, chats={})
    assert shown["title"] == "Карточка «LocalChat» подтверждена, версия 3 (возвращена версия 1)"


def test_project_notes(app):
    projects = app.projects
    projects.openProject("p1")
    wait_until(lambda: projects.currentId == "p1")
    projects.addNote("деплой только из main")
    wait_until(lambda: projects.notes)
    assert projects.notes[0]["text"] == "деплой только из main"
    projects.updateNote(projects.notes[0]["id"], "деплой из main и release")
    wait_until(lambda: projects.notes[0]["text"].endswith("release"))
    projects.addNote("   ")  # nothing to add
    projects.deleteNote(projects.notes[0]["id"])
    wait_until(lambda: projects.notes == [])
    app.client.note_list.append({"id": 9, "project_id": "p1", "text": "из другого окна"})
    send(app, "note.changed", {"project_id": "p1"})
    wait_until(lambda: [n["text"] for n in projects.notes] == ["из другого окна"])


def test_mentions_in_the_composer(app):
    mentions, client = app.mentions, app.client
    wait_until(lambda: app.projects.items)
    app.newChat()
    mentions.typed("смотри @Lo", 10)
    assert mentions.start == 7 and [i["name"] for i in mentions.items] == ["LocalChat"]
    mentions.typed("смотри @LocalChat/ap", 20)  # a project's files, from the hub
    wait_until(lambda: mentions.items and mentions.items[0]["kind"] == "file")
    assert mentions.items[0]["insert"] == "@LocalChat/src/app.py "
    mentions.typed("смотри @LocalChat/src/app.py готово", 35)  # the cursor is past the mention
    assert mentions.items == [] and mentions.start == -1

    # a project named in passing is offered; waved away, it stays away in this chat
    mentions.typed("почему localchat упал?", 5)
    assert mentions.suggestions == [{"id": "p1", "name": "LocalChat"}]
    mentions.waveAway()
    assert mentions.suggestions == []
    app.newChat()  # another chat: offered again
    assert mentions.suggestions == [{"id": "p1", "name": "LocalChat"}]
    mentions.attachSuggested()
    assert [p["id"] for p in app.chatProjects] == ["p1"] and mentions.suggestions == []
    assert client.log == []  # a new chat: the project goes with its first message

    # @project attaches, @project/file pins the file - both before the message goes out
    app.newChat()
    app.send("глянь @LocalChat/src/app.py, что там?")
    wait_until(lambda: client.sent)
    assert client.log == [
        ("projects", "c2", ["p1"]),
        ("context", "c2", {"pinned": [{"project_id": "p1", "path": "src/app.py"}]}),
        ("send", "c2", "глянь @LocalChat/src/app.py, что там?"),
    ]
    assert "В контексте чата: проект LocalChat, файл src/app.py" in app.flashText


def test_links_between_projects(app):
    projects, client = app.projects, app.client
    projects.openProject("p1")
    wait_until(lambda: projects.currentId == "p1")
    assert projects.links["confirmed"] == [] and projects.links["proposed"] == []
    projects.scanLinks()
    wait_until(lambda: projects.links["proposed"])
    proposal = projects.links["proposed"][0]
    assert proposal["title"] == "LocalChat → llama-swap: использует" and "8080" in proposal["evidence"][0]
    assert "Найдено новых связей: 1" in app.flashText
    projects.confirmLink(7, "OpenAI-совместимый API на :8080")
    wait_until(lambda: projects.links["confirmed"])
    link = projects.links["confirmed"][0]
    assert (link["arrow"], link["other"], link["kind"]) == ("→", "llama-swap", "использует")
    assert client.log[-1] == ("link", 7, {"status": "confirmed", "description": "OpenAI-совместимый API на :8080"})
    projects.deleteLink(7)
    wait_until(lambda: projects.links["confirmed"] == [])

    from app.ui import feed_rows

    payload = {"a_name": "LocalChat", "b_name": "llama-swap", "kind": "uses", "description": ":8080"}
    shown = feed_rows.describe({"type": "link.confirmed", "payload": payload}, projects={}, chats={})
    assert shown["title"] == "Связь: LocalChat → llama-swap, использует (:8080)"


def test_key_sequences():
    from app.ui.terminals import ALT, CTRL, SHIFT, key_sequence

    k = Qt.Key
    assert key_sequence(k.Key_Up.value, 0, "") == "\x1b[A"
    assert key_sequence(k.Key_Up.value, 0, "", app_cursor=True) == "\x1bOA"  # what vim and less ask for
    assert key_sequence(k.Key_Left.value, CTRL, "") == "\x1b[1;5D"
    assert key_sequence(k.Key_Delete.value, 0, "") == "\x1b[3~"
    assert key_sequence(k.Key_F1.value, 0, "") == "\x1bOP"
    assert key_sequence(k.Key_F5.value, 0, "") == "\x1b[15~"
    assert key_sequence(k.Key_Return.value, 0, "\r") == "\r"
    assert key_sequence(k.Key_Backspace.value, 0, "\x08") == "\x7f"
    assert key_sequence(k.Key_C.value, CTRL, "\x03") == "\x03"
    assert key_sequence(k.Key_Tab.value, SHIFT, "") == "\x1b[Z"
    assert key_sequence(k.Key_X.value, ALT, "x") == "\x1bx"
    assert key_sequence(0x0436, 0, "ж") == "ж"
    assert key_sequence(k.Key_Shift.value, SHIFT, "") == ""


MAC = sys.platform == "darwin"


def test_a_macs_keys_in_the_terminal():
    """The macOS plan, M1.2b: Qt on a Mac gives Cmd as Control and the key marked Control as Meta. The console's
    Control is the key marked so; Option gives the letter the keyboard's layout makes (@ and brackets on many layouts),
    as in Terminal.app, where Alt elsewhere is Meta; Cmd is the window's, but Cmd+V pastes."""
    from app.ui.terminals import ALT, CTRL, META, SHIFT, console_modifiers, key_sequence, window_keeps

    k = Qt.Key
    assert console_modifiers(META | SHIFT, mac=True) == CTRL | SHIFT  # the key marked Control
    assert console_modifiers(CTRL | SHIFT, mac=True) == SHIFT  # Cmd: none of the console's
    assert console_modifiers(CTRL | META, mac=False) == CTRL | META  # elsewhere as Qt gives them
    assert key_sequence(k.Key_C.value, console_modifiers(META, mac=True), "\x03") == "\x03"
    assert key_sequence(k.Key_At.value, ALT, "@", mac=True) == "@"  # Option+L on a German Mac
    assert key_sequence(k.Key_Left.value, ALT, "", mac=True) == "\x1b[1;3D"  # a key with no letter: as ever
    assert key_sequence(k.Key_X.value, ALT, "x") == "\x1bx"
    assert window_keeps(k.Key_Q.value, CTRL, mac=True) and window_keeps(k.Key_J.value, CTRL, mac=True)
    assert not window_keeps(k.Key_V.value, CTRL, mac=True)  # Cmd+V: pasted into the terminal
    assert not window_keeps(k.Key_J.value, META, mac=True)  # Control+J: the terminal's
    assert window_keeps(k.Key_J.value, CTRL, mac=False) and not window_keeps(k.Key_L.value, CTRL, mac=False)


def test_the_terminals_keys_in_the_window(qapp):
    """Real QML (M1.2b): the key marked Control gives the terminal its Control - Ctrl+C, the interrupt - and Ctrl+L
    stays the terminal's; the window keeps its own shortcuts, and on a Mac every Cmd one but Cmd+V, which pastes:
    Cmd+Q quits AFO rather than being typed into the shell."""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtGui import QKeyEvent

    from app.ui.main import QuickApp

    mods = Qt.KeyboardModifier
    control = mods.MetaModifier if MAC else mods.ControlModifier  # the key marked Control, as Qt gives it
    command = mods.ControlModifier  # Cmd on a Mac, Ctrl elsewhere: the window's shortcuts

    def overrides(item, code, modifiers) -> bool:
        event = QKeyEvent(QEvent.Type.ShortcutOverride, code, modifiers)
        event.ignore()
        QApplication.sendEvent(item, event)
        return event.isAccepted()

    def press(item, code, modifiers, text="") -> None:
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(item, QKeyEvent(kind, code, modifiers, text))

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, client = quick.controller, FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.setMode("projects")
        app.projects.openProject("p1")
        terms = app.terminals
        wait_until(lambda: terms.tabs)
        terms.setPanelOpen(True)
        terms.openTerminal("t1")
        wait_until(lambda: terms._emus["t1"].loaded)
        keys = quick.window.findChild(QObject, "terminalKeys")
        press(keys, Qt.Key.Key_C, control, "\x03")
        wait_until(lambda: [d for _, d in client.inputs] == ["\x03"])
        assert overrides(keys, Qt.Key.Key_L, control)  # Ctrl+L, the shell's clear: not the window's
        assert not overrides(keys, Qt.Key.Key_J, command)  # the window's panels
        if MAC:
            assert not overrides(keys, Qt.Key.Key_Q, command)
            assert overrides(keys, Qt.Key.Key_V, command)
            app.copy("pasted")
            press(keys, Qt.Key.Key_V, command)
            wait_until(lambda: [d for _, d in client.inputs][-1:] == ["pasted"])
        assert quick.warnings == []
    finally:
        quick.close()


def test_terminal_panel(app):
    from app.ui.terminals import CTRL, META

    control = META if MAC else CTRL  # the key marked Control, as Qt gives it

    terms, client = app.terminals, app.client
    app.setMode("projects")
    app.projects.openProject("p1")
    wait_until(lambda: terms.tabs)
    assert [(t["title"], t["running"], t["note"]) for t in terms.tabs] == [("PowerShell", True, "работает")]
    terms.setViewSize(40, 5)
    terms.setPanelOpen(True)
    terms.openTerminal("t1")
    wait_until(lambda: terms._emus["t1"].loaded)
    assert terms.lines.rows[0]["html"] == "PS&nbsp;D:\\Code&gt;"
    assert terms.cursorVisible and (terms.cursorX, terms.cursorY) == (len(TAIL), 0)

    # an event that overlaps the tail: only its new part is played - and laid out only while the panel shows
    app.setMode("chats")
    send(app, "terminal.output", {"terminal_id": "t1", "offset": len(TAIL) - 3, "data": "e> dir\r\n"})
    assert terms.lines.rows[0]["html"] == "PS&nbsp;D:\\Code&gt;"
    app.setMode("projects")
    assert terms.lines.rows[0]["html"] == "PS&nbsp;D:\\Code&gt;&nbsp;dir"
    send(app, "terminal.output", {"terminal_id": "t1", "offset": len(TAIL) + 5,
                                  "data": "".join(f"\x1b[32mline {n}\x1b[0m\r\n" for n in range(8))})  # fmt: skip
    keys = [r["key"] for r in terms.lines.rows]
    assert len(keys) == 5 + 5 and keys[:5] == [f"h{n}" for n in range(5)]  # 5 lines scrolled into history
    assert any("color:#0dbc79" in html for html in shown_lines(terms))  # green, from the dark palette

    # keys go out in order; Ctrl+C is the interrupt
    assert terms.key(Qt.Key.Key_A.value, 0, "a")
    assert terms.key(Qt.Key.Key_Return.value, 0, "\r")
    assert terms.key(Qt.Key.Key_C.value, control, "\x03")
    wait_until(lambda: len(client.inputs) == 3)
    assert [d for _, d in client.inputs] == ["a", "\r", "\x03"]
    terms.setViewSize(50, 6)
    # the hub hears the last size; the one the terminal opened with (40x5) too, where the test took longer than
    # RESIZE_DELAY_MS from the opening to here - GitHub's Mac (M1.7)
    wait_until(lambda: client.resized[-1:] == [("t1", 50, 6)])
    assert set(client.resized) <= {("t1", 40, 5), ("t1", 50, 6)}

    # it ends: no more typing, the tab says how
    send(app, "terminal.exited", {"terminal_id": "t1", "exit_code": 0})
    assert terms.tabs[0]["note"] == "завершён, код 0" and not terms.currentRunning and not terms.cursorVisible
    assert not terms.key(Qt.Key.Key_A.value, 0, "a")

    # a new one; another project's terminal is not shown
    terms.newTerminal()
    wait_until(lambda: terms.currentId == "t2")
    assert terms.panelOpen and [t["id"] for t in terms.tabs] == ["t2", "t1"]  # running first
    send(app, "terminal.started", {"terminal": {**TERMINAL, "id": "x9", "project_id": "p9"}})
    assert len(terms.tabs) == 2
    terms.closeTab("t2")  # running: asks, then stops
    assert "PowerShell" in app.question["title"]
    app.answer(True)
    wait_until(lambda: client.term_stopped == ["t2"])
    terms.closeTab("t1")  # ended: removed with its log
    wait_until(lambda: [t["id"] for t in terms.tabs] == ["t2"])
    assert client.term_removed == ["t1"]


def test_terminal_output_the_window_missed_is_read_by_offset(app, monkeypatch):
    """Events lost in a break (the event queue overflowed, the link dropped) show as a gap in the offsets: the window
    reads the gap from the hub. A terminal off screen keeps its output raw and plays it when it shows (D46)."""
    from app.ui import terminals

    terms, client = app.terminals, app.client
    app.setMode("projects")
    app.projects.openProject("p1")
    wait_until(lambda: terms.tabs)
    terms.setViewSize(40, 5)
    terms.setPanelOpen(True)
    terms.openTerminal("t1")
    emu = terms._emus["t1"]
    wait_until(lambda: emu.loaded and not emu.loading)

    def screen():
        return emu.screen.plain_text()

    # "one" never came as an event: the next event starts past it, and the window asks for what it missed
    client.term_text = TAIL + "one\r\ntwo\r\n"
    send(app, "terminal.output", {"terminal_id": "t1", "offset": len(TAIL) + 5, "data": "two\r\n"})
    wait_until(lambda: not emu.loading)
    assert client.output_asked[-1] == len(TAIL) and emu.end == len(client.term_text)
    assert "one" in screen() and "two" in screen() and "one" in "".join(shown_lines(terms))

    # the hub no longer has all of the gap: the terminal is played again from what it has
    client.term_kept = 8
    client.term_text += "x" * 40 + "\r\nlast\r\n"
    send(app, "terminal.output", {"terminal_id": "t1", "offset": len(client.term_text) - 6, "data": "last\r\n"})
    wait_until(lambda: not emu.loading)
    assert "last" in screen() and "two" not in screen() and emu.end == len(client.term_text)

    # off screen: kept raw, not parsed; played when it shows
    app.setMode("chats")
    client.term_text += "hidden\r\n"
    send(app, "terminal.output", {"terminal_id": "t1", "offset": emu.end, "data": "hidden\r\n"})
    assert emu.waiting and "hidden" not in screen()
    app.setMode("projects")
    assert not emu.waiting and "hidden" in screen()

    # too much off screen: let go, and read from the hub when it shows
    monkeypatch.setattr(terminals, "WAITING_MAX", 20)
    app.setMode("chats")
    before = emu.end
    client.term_kept = 1_000_000
    for n in range(3):
        piece = f"flood {n} .....\r\n"
        send(app, "terminal.output", {"terminal_id": "t1", "offset": len(client.term_text), "data": piece})
        client.term_text += piece
    assert not emu.waiting and emu.missed
    app.setMode("projects")
    wait_until(lambda: not emu.loading)
    assert client.output_asked[-1] == before and "flood 2" in screen() and not emu.missed

    # back after a break in the link: what the terminal printed meanwhile is read at once
    client.term_text += "after the break\r\n"
    app._link = False
    app._on_connected(True)
    wait_until(lambda: "after the break" in screen())


def test_without_a_hub_nothing_stays_going_on(app):
    """A call the window cannot make (no hub connected) undoes the "searching…" / "saving…" it set up front: it
    used to stay forever, since only the call's answer cleared it."""
    projects, terms = app.projects, app.terminals
    app.setMode("projects")
    projects.openProject("p1")
    wait_until(lambda: projects.currentId == "p1" and terms.tabs and not app.bg.busy)
    client, app.client = app.client, None
    try:
        projects.scanLinks()
        assert not projects.links["scanning"]
        projects.search("print", False, False)
        projects._run_search()  # the typing pause is over
        assert not projects._searching and projects.searchSummary != "поиск…"
        projects.draftCard()
        assert projects.card.get("state") != "drafting" and "не подключён" in projects.card["error"]
        app.connections._run(lambda: None)
        assert not app.connections._busy and "не подключён" in app.connections._error
        terms.openTerminal("t1")
        assert not terms._emus["t1"].loading  # not waiting for an answer that never comes
    finally:
        app.client = client
    terms.openTerminal("t1")  # the hub is back: the next opening loads the terminal
    wait_until(lambda: terms._emus["t1"].loaded)


def shown_lines(terms, rows=None) -> list[str]:
    """The terminal's lines (all, or those `rows`) as the view reads them: a scrollback line becomes rich text when
    it is asked for."""
    from app.ui.terminals import LINE_ROLES

    role = Qt.ItemDataRole.UserRole + LINE_ROLES.index("html")
    rows = range(terms.lines.rowCount()) if rows is None else rows
    return [terms.lines.data(terms.lines.index(i, 0), role) for i in rows]


def test_a_flood_of_output_is_made_into_rich_text_only_where_it_shows(app, monkeypatch):
    """Every line that went up into the scrollback was made into rich text at once: 200 000 lines of output, most
    let go unseen, kept the window's thread busy for seconds (D46, step 13.7). A line becomes rich text when the
    view first asks for it - and a theme switch no longer loses the scrollback's colours."""
    from app.ui import term_screen

    rendered = []
    line_html = term_screen.line_html
    monkeypatch.setattr(term_screen, "line_html", lambda *args: (rendered.append(1), line_html(*args))[1])
    terms = app.terminals
    app.setMode("projects")
    app.projects.openProject("p1")
    wait_until(lambda: terms.tabs)
    terms.setViewSize(40, 5)
    terms.setPanelOpen(True)
    terms.openTerminal("t1")
    wait_until(lambda: terms._emus["t1"].loaded)
    rendered.clear()
    flood = "".join(f"\x1b[32mline {n}\x1b[0m\r\n" for n in range(5000))
    send(app, "terminal.output", {"terminal_id": "t1", "offset": len(TAIL), "data": flood})
    assert len(rendered) <= 10  # the screen's own lines, not the 5000 that scrolled up
    assert len(terms.lines.rows) == term_screen.HISTORY_LINES + 5
    (first,) = shown_lines(terms, [0])  # what the view asks for is made then
    assert "line&nbsp;1996" in first and "color:#0dbc79" in first and len(rendered) <= 11
    app.setTheme("light")
    assert "color:#00bc00" in shown_lines(terms, [0])[0]  # the light palette's green: the colours stayed
    assert "line 4999" in terms._emus["t1"].screen.plain_text()


def test_the_emulators_quick_drawing_draws_what_pyte_draws():
    """pyte made a new Char for every character drawn: 70% of the window's time in a flood of output (D46, step
    13.7). TermScreen draws ordinary text faster - and must leave the screen, the cursor, the scrollback and what is
    marked changed exactly as pyte's own drawing does, whatever comes."""
    import random

    import pyte

    from app.ui.term_screen import TermScreen

    class Reference(TermScreen):
        draw = pyte.Screen.draw

    pieces = ["abc", "строка ", "x" * 37, "日本", "é", " ", "\r\n", "\n", "\r", "\x1b[31m", "\x1b[1;42m",
              "\x1b[0m", "\x1b[4h", "\x1b[4l", "\x1b[?7l", "\x1b[?7h", "\x1b[5;3H", "\x1b[2K", "\x1b(0", "\x1b(B",
              "lqqk", "\x0e", "\x0f", "\x1b[2;4r", "\x1b[r", "\t",
              # two cells wide (24.4): at a line's last column, an odd number of them, among narrow ones; a
              # combining mark and one of no width (pyte's still)
              "日本語のテキスト", "x" * 11 + "語", "a日b本c", "\U0001f600", "表" * 13, "e\u0301", "\u200b",
              "a\u0300b"]  # fmt: skip
    rng = random.Random(13)
    for case in range(600):
        quick, reference = TermScreen(12, 4), Reference(12, 4)
        streams = pyte.Stream(quick), pyte.Stream(reference)
        for _ in range(rng.randint(1, 60)):
            piece = rng.choice(pieces)
            for stream in streams:
                stream.feed(piece)

        def state(screen):
            cells = [[screen.buffer[y][x] for x in range(screen.columns)] for y in range(screen.lines)]
            return cells, screen.cursor.x, screen.cursor.y, screen.dirty, [s.text for s in screen.scrolled]

        assert state(quick) == state(reference), case

    # characters two cells wide are the quick drawing's too (24.4: pyte took them 2-3 times slower); combining marks
    # and characters of no width are pyte's
    asked = []
    real = pyte.Screen.draw
    pyte.Screen.draw = lambda screen, data: asked.append(data) or real(screen, data)
    try:
        screen = TermScreen(20, 3)
        stream = pyte.Stream(screen)
        stream.feed("日本語 и строка\U0001f600")
        assert asked == [] and screen.buffer[0][0].data == "日" and screen.buffer[0][1].data == ""
        stream.feed("e\u0301")
        assert asked == ["e\u0301"]
    finally:
        pyte.Screen.draw = real


def test_terminal_lines_follow_output_change_by_change(app, monkeypatch):
    """Output into a full scrollback lets its oldest lines go on every event: the line model loses those and gains
    the new ones, not all its rows again - and always holds what a full layout would."""
    import random

    from app.ui import term_screen

    monkeypatch.setattr(term_screen, "HISTORY_LINES", 40)
    terms = app.terminals
    terms._open, terms._current = True, "tx"
    app.setMode("projects")
    terms._cols, terms._rows = 30, 6
    emu = terms._emus["tx"] = terms._new_emu()
    emu.loaded = True
    terms._fit(emu)
    terms._show(emu)
    inserted: list[int] = []
    insert = terms.lines.insert
    monkeypatch.setattr(terms.lines, "insert", lambda at, rows: (inserted.append(len(rows)), insert(at, rows)))
    rng = random.Random(7)
    for n in range(200):
        lines = "".join(f"\x1b[3{k % 8}mline {n}.{k}\x1b[0m\r\n" for k in range(rng.randint(0, 6)))
        emu.stream.feed(lines + ("prompt> " if n % 3 else ""))
        terms._update(emu)
        screen = emu.screen
        full = [{"key": f"h{screen.dropped + i}", "html": text} for i, text in enumerate(screen.scrolled)]
        full += [{"key": f"s{y}", "html": screen.html(y)} for y in range(screen.lines)]
        assert terms.lines.rows == full, n
    assert emu.screen.dropped > 300 and max(inserted) <= 6  # only the new lines went in, never the whole list


def test_projects_mode_and_palette(app):
    asked = []
    app.uiRequested.connect(asked.append)
    assert app.mode == "chats"
    app.setMode("projects")
    assert app.mode == "projects" and app.settings.value("ui/mode") == "projects"
    items = app.paletteItems("")
    assert {"Проекты"} <= {i["section"] for i in items if i.get("section")}
    assert any(i["id"] == "project:p1" for i in items)
    app.setMode("chats")
    app.runCommand("project:p1")
    assert app.mode == "projects"
    wait_until(lambda: app.projects.currentId == "p1")
    app.runCommand("action:add-project")
    assert asked == ["add-project"]
    app.runCommand("action:new")
    assert app.mode == "chats"
    app.runCommand("action:mode:projects")
    assert app.mode == "projects"
    app.setMode("nonsense")
    assert app.mode == "projects"


def test_the_projects_view_without_warnings(qapp):
    from PySide6.QtCore import QMetaObject, QObject, QPointF

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.setMode("projects")
        for _ in range(10):
            QApplication.processEvents()
        app.projects.openProject("p1")
        wait_until(lambda: len(app.projects.tree.rows) == 3 and app.projects.git.get("repo"))
        app.projects.toggleDir(0)
        wait_until(lambda: len(app.projects.tree.rows) == 5)
        for _ in range(10):
            QApplication.processEvents()
        tree = quick.window.findChild(QObject, "projectTree")
        assert tree.property("count") == 5
        overview = quick.window.findChild(QObject, "projectOverview")
        assert overview.property("visible") and overview.property("contentHeight") > 200
        wait_until(lambda: len(app.projects.processes) == 3)
        for _ in range(10):
            QApplication.processEvents()
        processes = quick.window.findChild(QObject, "projectProcesses")
        assert processes.property("visible") and processes.property("height") > 3 * 30
        # a question answered before its dialog finished opening still closes the dialog
        dialog = quick.window.findChild(QObject, "confirmDialog")
        app.projects.askStopProcess(10)
        QApplication.processEvents()
        app.answer(False)
        wait_until(lambda: not dialog.property("visible"))
        app.projects.openFile("src/app.py", False)
        wait_until(lambda: app.projects.file.get("path") == "src/app.py")
        for _ in range(10):
            QApplication.processEvents()
        code = quick.window.findChild(QObject, "codeView")
        text = code.findChild(QObject, "codeText")  # the file as one read-only text (24.1)
        flick = code.findChild(QObject, "codeFlick")
        assert code.property("visible") and text.property("readOnly") and text.property("lineCount") == 2
        # a long Cyrillic or tabbed line fits
        app.client.files["wide.py"] = "x = '" + "широкая строка " * 30 + "'\n\t\tif x:\n"
        app.projects.openFile("wide.py", False)
        wait_until(lambda: app.projects.file.get("path") == "wide.py")
        for _ in range(10):
            QApplication.processEvents()
        assert text.property("width") >= text.property("implicitWidth") > 2000
        # a long file: selected from its first line to its last; a line far down shown and marked; the screen
        # coloured by the viewer's highlighter, the top of the file not yet
        app.client.files["long.py"] = "".join(f"line_{i} = {i}\n" for i in range(12_000))
        app.projects.openFileAt("long.py", 9005)
        wait_until(lambda: app.projects.file.get("path") == "long.py")
        for _ in range(20):
            QApplication.processEvents()
        assert text.property("lineCount") == 12_000
        QMetaObject.invokeMethod(text, "selectAll")
        assert text.property("selectedText") == app.client.files["long.py"].rstrip("\n")
        QMetaObject.invokeMethod(text, "deselect")
        mark = code.findChild(QObject, "gotoMark")  # the viewer's (the compare sheet has one too)
        line_height = text.property("contentHeight") / 12_000
        assert mark.property("visible") and abs(mark.property("height") - line_height) < 0.5
        assert abs(mark.property("y") - text.property("topPadding") - 9004 * line_height) < 1
        assert flick.property("contentY") < mark.property("y") < flick.property("contentY") + flick.property("height")
        document = app.readers._colours["file"]._document
        wait_until(lambda: document.findBlockByNumber(9004).userState() >= 0)
        assert document.findBlockByNumber(9004).layout().formats() and document.firstBlock().userState() == -1
        # from there to a diff: its text drawn (put in in the same go as the jump to the top, it was not)
        app.projects.openFile("src/app.py", True)
        wait_until(lambda: app.projects.file.get("diffMode") and text.property("lineCount") == 5)
        for _ in range(20):
            QApplication.processEvents()
        shot, corner = quick.window.grabWindow(), flick.mapToScene(QPointF(0, 0))
        left, top = int(corner.x()), int(corner.y())
        background = shot.pixelColor(left + 600, top + 600).lightness()
        inked = [(x, y) for y in range(top, top + 90) for x in range(left, left + 100)
                 if abs(shot.pixelColor(x, y).lightness() - background) > 60]  # fmt: skip
        assert len(inked) > 100
        # far down a long file that shrinks on disk: the short text at once (while a text is replaced, its height and
        # its line count change one after the other: 100 000 line numbers for a moment held the window 7 s)
        app.projects.openFileAt("long.py", 9005)
        wait_until(lambda: flick.property("contentY") > 100_000)
        began = time.monotonic()
        app.client.files["long.py"] = "short = 1\n"
        send(app, "project.files", {"project_id": "p1", "changed": ["long.py"], "folders": [""], "more": False})
        wait_until(lambda: text.property("text") == "short = 1")
        assert time.monotonic() - began < 2 and code.findChild(QObject, "lineNumbers").property("count") < 100
        # over a megabyte: in pieces, plain - only those near the screen laid out (2026-10-28)
        app.client.files["huge.txt"] = "".join(f"line_{i} = {i}\n" for i in range(80_000))
        app.projects.openFile("huge.txt", False)
        wait_until(lambda: app.projects.file.get("path") == "huge.txt")
        for _ in range(20):
            QApplication.processEvents()
        pieces = code.findChild(QObject, "codePieces")
        assert pieces.property("visible") and pieces.property("count") == 80_000 // project_rows.CHUNK_LINES + 1
        assert not flick.property("visible") and text.property("text") == ""  # the long text let go
        app.projects.openFile("src/app.py", False)
        wait_until(lambda: app.projects.file.get("path") == "src/app.py")
        app.projects.showDiff(True)
        wait_until(lambda: app.projects.file.get("diffMode"))
        app.setTheme("light")
        app.projects.openFile("logo.png", False)
        wait_until(lambda: app.projects.file.get("path") == "logo.png")
        for _ in range(20):
            QApplication.processEvents()
        assert not code.property("visible")
        # the terminal panel under the project
        app.terminals.setPanelOpen(True)
        wait_until(lambda: app.terminals.tabs)
        app.terminals.openTerminal("t1")
        wait_until(lambda: app.terminals.lines.rows)
        for _ in range(20):
            QApplication.processEvents()
        panel = quick.window.findChild(QObject, "terminalPanel")
        assert panel.property("visible") and panel.property("height") > 100
        assert quick.window.findChild(QObject, "terminalLines").property("count") == len(app.terminals.lines.rows)
        # search: results in the sidebar, a file opened at a line with the line marked
        app.projects.search("print", False, False)
        wait_until(lambda: app.projects.searchRows)
        for _ in range(10):
            QApplication.processEvents()
        assert quick.window.findChild(QObject, "searchResults").property("count") == 3
        app.projects.openFileAt("src/app.py", 2)
        wait_until(lambda: app.projects.file.get("gotoLine") == 2)
        for _ in range(20):
            QApplication.processEvents()
        mark = code.findChild(QObject, "gotoMark")
        assert mark.property("visible") and mark.property("y") > 10  # the second line, below the first
        # definitions: symbol rows in the sidebar, the outline of the open file
        app.projects.setSymbolSearch(True)
        app.projects.search("run", False, False)
        wait_until(lambda: app.projects.searchRows and app.projects.searchRows[0]["kind"] == "symbol")
        for _ in range(10):
            QApplication.processEvents()
        assert quick.window.findChild(QObject, "searchResults").property("count") == 1
        app.projects.setSymbolSearch(False)
        assert quick.window.findChild(QObject, "outlineButton").property("visible")
        from PySide6.QtCore import QMetaObject

        outline = quick.window.findChild(QObject, "outlinePopup")
        app.projects.loadOutline()
        QMetaObject.invokeMethod(outline, "open")
        wait_until(lambda: outline.property("opened") and app.projects.outline["state"] == "ready")
        for _ in range(10):
            QApplication.processEvents()
        assert quick.window.findChild(QObject, "outlineList").property("count") == 2
        QMetaObject.invokeMethod(outline, "close")
        # the feed
        from PySide6.QtCore import Q_ARG, QMetaObject

        sheet = quick.window.findChild(QObject, "feedSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and app.feed.items)
        for _ in range(10):
            QApplication.processEvents()
        assert quick.window.findChild(QObject, "feedItems").property("height") > 4 * 30
        QMetaObject.invokeMethod(sheet, "close")
        for _ in range(20):
            QApplication.processEvents()
        # closed, it has no rows to rebuild on every event the hub stores (offscreen, frames drive its slide-out)
        for _ in range(100):
            quick.window.grabWindow()
            QApplication.processEvents()
            if not sheet.property("visible"):
                break
            time.sleep(0.02)
        assert not sheet.property("visible")
        assert len(quick.window.findChild(QObject, "feedItems").childItems()) == 1  # the Repeater alone
        project_sheet = quick.window.findChild(QObject, "projectSheet")
        QMetaObject.invokeMethod(project_sheet, "open")
        wait_until(lambda: project_sheet.property("opened"))
        assert quick.window.findChild(QObject, "projectCloud").property("value") == "local"
        # a chat whose answer used tools: the lines render, one opens
        app.setMode("chats")
        app.openChat("ct")
        wait_until(lambda: len(app.messages.rows) == 3)
        app.toggleTool(1, 0)
        for _ in range(20):
            QApplication.processEvents()
        assert quick.window.findChild(QObject, "chatProjects").property("visible")
        assert quick.window.findChild(QObject, "contextChip").property("visible")
        # a project named in the draft: the offer to attach it shows above the composer
        app.toggleChatProject("p1")
        app.mentions.typed("почему LocalChat упал?", 3)
        for _ in range(10):
            QApplication.processEvents()
        bar = quick.window.findChild(QObject, "mentionSuggestion")
        assert bar.property("visible") and bar.property("height") > 20
        app.mentions.attachSuggested()
        for _ in range(10):
            QApplication.processEvents()
        assert not bar.property("visible")
        context_sheet = quick.window.findChild(QObject, "contextSheet")
        QMetaObject.invokeMethod(context_sheet, "open")
        wait_until(lambda: context_sheet.property("opened") and app.contextBlocks)
        app.toggleContextBlock(0)
        for _ in range(20):
            QApplication.processEvents()
        QMetaObject.invokeMethod(context_sheet, "close")
        for _ in range(20):
            QApplication.processEvents()
        QMetaObject.invokeMethod(project_sheet, "close")
        for _ in range(20):
            QApplication.processEvents()
        app.setMode("projects")
        app.projects.closeFile()  # the overview shows when no file is open
        for _ in range(20):
            QApplication.processEvents()
        assert quick.window.findChild(QObject, "projectCard").property("visible")
        assert quick.window.findChild(QObject, "projectNotes").property("visible")
        app.projects.scanLinks()
        wait_until(lambda: app.projects.links["proposed"])
        for _ in range(20):
            QApplication.processEvents()
        assert quick.window.findChild(QObject, "projectLinks").property("height") > 100
        # a confirmed card the project has moved on from: the hint and the update button
        confirmed = {"version": 1, "text": "## Назначение\nДемо", "model_id": None,
                     "created_at": "2026-10-27T03:00:00Z"}  # fmt: skip
        changes = {"commits": 30, "new_folders": [], "gone_folders": [], "dependencies": [], "significant": True}
        app.client.card_state = {**app.client.card_state, "confirmed": confirmed, "versions": [confirmed],
                                 "changes": changes}  # fmt: skip
        app.projects.load_card()
        wait_until(lambda: app.projects.card["changes"])
        for _ in range(20):
            QApplication.processEvents()
        stale = quick.window.findChild(QObject, "cardStale")
        assert stale.property("visible") and stale.property("height") > 20
        card_sheet = quick.window.findChild(QObject, "cardSheet")
        QMetaObject.invokeMethod(
            card_sheet, "openWith", Q_ARG("QVariant", "## Назначение\nДемо"), Q_ARG("QVariant", True)
        )
        wait_until(lambda: card_sheet.property("opened"))
        assert quick.window.findChild(QObject, "cardEditor").property("text") == "## Назначение\nДемо"
        QMetaObject.invokeMethod(card_sheet, "close")
        for _ in range(20):
            QApplication.processEvents()
        image = quick.window.grabWindow()
        assert not image.isNull()
        assert quick.warnings == []
    finally:
        quick.controller.setMode("chats")
        quick.close()
        quick.theme.setMode("dark")


def test_search_lines_start_near_their_match():
    rows_ = project_rows.search_rows(
        {
            "files": [
                {
                    "path": "a.py",
                    "matches": [{"line": 3, "text": "    from .terminals import Manager", "ranges": [[27, 34]]}],
                }
            ]
        }
    )
    html = rows_[1]["html"]
    assert html.startswith("…") and ">Manager</span>" in html and "from" not in html


# --- stage 4: approvals and Claude Code ---


def test_approval_rows():
    from app.ui.approvals import approval_rows

    projects = {"p1": {"id": "p1", "name": "LocalChat", "path": "D:\\Code\\LocalChat"}}
    preview = {"kind": "command", "text": "git push", "note": "Push"}
    command = {**APPROVAL, "id": "ap2", "tool": "Bash", "kind": "command", "destructive": True,
               "input": {"command": "git push"}, "preview": preview}  # fmt: skip
    edit, push = approval_rows([APPROVAL, command], projects=projects, chats={"c1": "Первый"})
    assert edit["title"] == "Править hub/chat.py" and edit["who"] == "Claude Code"
    assert edit["where"] == "LocalChat · «Первый»" and edit["note"] == "hub/chat.py"
    assert [line["mark"] for line in edit["lines"]] == ["file", "file", "hunk", "", "del", "add"]
    assert edit["chatScope"] == "все Edit в чате" and edit["time"].count(":") == 1
    assert push["title"] == "Выполнить команду" and push["destructive"] and push["lines"] == [{"text": "git push",
                                                                                            "mark": ""}]  # fmt: skip
    assert push["chatScope"] == "эта команда в этом чате" and push["icon"] == "terminal"
    # the hub's own models ask with no client: the chat's model asks, with the hub's tool names said in words
    own = {**APPROVAL, "id": "ap5", "client": None, "tool": "edit_file", "input": {"project": "p1", "path": "a.txt"}}
    search = {**own, "id": "ap6", "conversation_id": "c9", "tool": "web_search", "input": {"query": "qt 6.12"}}
    mine, found = approval_rows([own, search], projects=projects, chats={}, speakers={"c1": "Coder"})
    assert (mine["who"], mine["title"]) == ("Coder", "Править a.txt")
    assert (found["who"], found["title"]) == ("Агент", "Искать в сети «qt 6.12»")  # an unknown chat's model
    back = {**own, "id": "ap8", "tool": "goal_rollback", "input": {"checkpoint": "этап 1"}}
    assert approval_rows([back], projects=projects, chats={})[0]["title"] == "Вернуть файлы к точке «этап 1»"
    assert edit["hunks"] == [] and edit["allowText"] == "Разрешить"  # one hunk: nothing to choose
    # a write of several hunks (17.3, D51): each with its tick, its lines marked; unticked - the button says so
    parted = {**APPROVAL, "id": "ap7", "preview": PARTED}
    (whole,) = approval_rows([parted], projects=projects, chats={})
    assert [(h["number"], h["ticked"]) for h in whole["hunks"]] == [(1, True), (2, True), (3, True)]
    assert whole["hunks"][1]["header"] == "@@ -17,4 +17,4 @@" and whole["allowText"] == "Разрешить"
    assert [line["mark"] for line in whole["hunks"][1]["lines"]] == ["", "del", "add", ""]
    (part,) = approval_rows([parted], projects=projects, chats={}, skipped={"ap7": {1}})
    assert (part["ticked"], part["hunkCount"]) == (2, 3) and not part["hunks"][1]["ticked"]
    assert part["allowText"] == "Разрешить отмеченное (2 из 3)"


def test_claude_code_tool_rows_and_footer():
    from app import presenter

    path = "D:/AI model/LocalChat/hub/claude_code.py"
    assert rows.tool_label("Read", {"file_path": path}) == "Читаю LocalChat/hub/claude_code.py"
    assert rows.tool_label("Edit", {"file_path": "hub/x.py"}) == "Правлю hub/x.py"
    assert rows.tool_label("Bash", {"command": "pytest  -q"}) == "Выполняю pytest -q"
    assert rows.tool_label("mcp__localchat__read_file", {"project": "p", "path": "a.py"}) == "Читаю a.py"
    assert rows.tool_label("mcp__localchat__get_ecosystem_map", {}) == "Смотрю карту проектов"
    assert rows.tool_label("Task", {"description": "найти тесты"}) == "Поручаю подагенту: найти тесты"
    built = rows.tools_of({"content": [{"type": "tool_call", "id": "t", "name": "mcp__localchat__git_log",
                                        "input": {"project": "p"}}]})  # fmt: skip
    assert built[0]["icon"] == "commit" and built[0]["project"] == "p"
    footer = presenter.answer_meta({"output_tokens": 30, "estimated": 1},
                                   stats={"subscription": True, "cost_estimate_usd": 0.0123}, cost=0.0)  # fmt: skip
    assert footer == "~30 ток. · подписка, по оценке ≈" + presenter.money(0.0123)
    assert presenter.claude_code_limit({"status": "rejected"}) == "Claude Code: лимит подписки исчерпан"
    assert "близко до " in presenter.claude_code_limit({"status": "allowed_warning", "resetsAt": 1890000000})


def test_claude_codes_subscription_in_the_status_bar_and_the_picker():
    """20.3: the window nearest its limit in the status bar (a reached one first), every window in its tooltip, and
    the same line at Claude Code's models in the picker."""
    from app import presenter

    resets = datetime.now().replace(hour=15, minute=45, second=0, microsecond=0).timestamp()
    week = {"status": "allowed", "window": "seven_day", "used": 0.4, "resets_at": None}
    five = {"status": "allowed_warning", "window": "five_hour", "used": 0.85, "resets_at": resets}
    assert presenter.subscription([]) == ("", "", False)
    line, tip, warn = presenter.subscription([five, week])
    assert line == "5 часов — 85 %, сброс в 15:45" and warn
    assert tip.splitlines()[1:] == ["5 часов — 85 %, сброс в 15:45", "неделя — 40 %"]
    reached = presenter.subscription([week, {"status": "rejected", "window": "seven_day_opus", "used": None,
                                             "resets_at": None}])  # fmt: skip
    assert reached[0] == "неделя Opus — исчерпан" and reached[2]
    assert presenter.subscription([week]) == ("неделя — 40 %", tip.splitlines()[0] + "\nнеделя — 40 %", False)
    claude = {"id": "claude-code/default", "name": "Claude Code", "locality": "cloud", "model_ref": "default",
              "capabilities": {"subscription": True}}  # fmt: skip
    (_section, item) = rows.picker_items([claude], set(), None, subscription="неделя — 40 %")
    assert item["note"] == "подписка Claude Code · работает в папке проекта чата · неделя — 40 %"


def test_claude_code_in_the_exams_table_spends_the_subscription():
    """20.5: Claude Code's runs cost no money - the exam's table says «подписка» where the others say what they cost."""
    from app.ui.proving_view import spent

    assert spent({"model_id": "claude-code/default", "cost_usd": 0.0}) == "подписка"
    assert spent({"model_id": "agent/m", "cost_usd": 0.0}) == "бесплатно"


def test_a_subagents_steps_under_its_call():
    """21.3: while Claude Code's subagent works, each step it takes is the last line of the call that started it and
    joins what the call shows opened; done, the call shows the subagent's steps, then its answer."""
    call = {"type": "tool_call", "id": "a1", "name": "Agent", "input": {"description": "найти тесты"}}
    shown = [{"id": "m1", "tools": rows.tools_of({"content": [call]})}]
    step = {"type": "call", "name": "Read", "input": {"file_path": "tests/test_x.py"}}
    (changed,) = rows.with_subagent_step(shown, "a1", step).values()
    assert changed[0]["summary"] == "→ Читаю tests/test_x.py" and changed[0]["output"] == "→ Читаю tests/test_x.py"
    assert rows.with_subagent_step(shown, "other", step) == {}  # no call of that id: nothing
    assert rows.with_subagent_step(shown, "a1", {"type": "result", "error": False}) == {}  # a quiet result: no line
    sub = [{"type": "text", "text": "Ищу тесты."}, step, {"type": "result", "name": "Read", "error": True,
                                                          "output": "нет файла"}]  # fmt: skip
    result = {"type": "tool_result", "id": "a1", "name": "Agent", "output": "Тестов нет", "error": False, "sub": sub}
    (done,) = rows.with_results(shown[0]["tools"], [result])
    assert done["summary"] == "Тестов нет"
    assert done["output"] == "Ищу тесты.\n→ Читаю tests/test_x.py\n  ошибка: нет файла\n\nТестов нет"


def test_how_long_a_request_waits_and_who_waits():
    from app.ui.approvals import age, waiting_rows

    now = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)
    assert [age(t, now) for t in ("2026-10-27T11:59:40Z", "2026-10-27T11:55:00Z", "2026-10-27T09:50:00.000Z",
                                  "2026-10-27T10:00:00Z", "2026-10-24T11:00:00Z", "?")] == [
        "только что", "5 мин", "2 ч 10 мин", "2 ч", "3 дн", ""]  # fmt: skip
    push = {**APPROVAL, "id": "ap2", "conversation_id": "run1", "client": "agent", "tool": "run_command",
            "kind": "command", "destructive": True, "created_at": "2026-10-27T11:00:00Z"}  # fmt: skip
    loose = {**APPROVAL, "id": "ap3", "conversation_id": None}
    projects = {"p1": {"id": "p1", "name": "LocalChat", "path": "D:\\Code\\LocalChat"}}
    rows_ = waiting_rows([APPROVAL, push, loose, {**APPROVAL, "id": "ap4"}], projects=projects,
                         chats={"c1": "Первый", "run1": ""}, current="run1", now=now)  # fmt: skip
    assert [(r["conversationId"], r["chat"], r["count"], r["more"], r["here"]) for r in rows_] == [
        ("c1", "Первый", 2, "ещё 1", False),
        ("run1", "Чат без названия", 1, "", True),
    ]  # no chat: not a row
    assert rows_[0]["what"] == "Claude Code: Править hub/chat.py" and not rows_[0]["destructive"]
    assert rows_[1]["what"] == "agent: Выполнить команду" and rows_[1]["destructive"] and rows_[1]["icon"] == "terminal"
    assert rows_[1]["age"] == "1 ч"


def test_the_approval_queue(app):
    approvals = app.approvals
    wait_until(lambda: approvals.count == 1)  # loaded with the rest when the window attached
    assert approvals.items[0]["title"] == "Править hub/chat.py"
    assert approvals.card == {} and approvals.cardCount == 0  # no chat open: no card
    cards = []
    approvals.hereChanged.connect(lambda: cards.append((approvals.card.get("id"), approvals.cardCount)))
    opened(app)  # chat c1 is open: its request is the card on top of it
    assert cards == [("ap1", 1)] and approvals.card["where"] == "LocalChat · «Первый»"
    request = {**APPROVAL, "id": "ap3", "tool": "Bash", "kind": "command", "input": {"command": "pytest"},
               "preview": {"kind": "command", "text": "pytest", "note": ""}}  # fmt: skip
    app.flash("")
    send(app, "approval.requested", {"approval": request})
    assert approvals.count == 2 and cards[-1] == ("ap1", 2)  # the oldest stays on top: "1 из 2"
    assert app.flashText == ""  # the open chat's card says it itself
    send(app, "approval.requested", {"approval": {**request, "id": "ap4", "conversation_id": "other"}})
    assert approvals.count == 3 and len(cards) == 2  # another chat's: only the shield, the flash and the notice
    assert "щита" in app.flashText
    assert [(w["conversationId"], w["count"], w["here"]) for w in approvals.waiting] == [
        ("c1", 2, True),
        ("other", 1, False),
    ]
    assert approvals.waiting[0]["more"] == "ещё 1" and approvals.waiting[1]["chat"] == "Чат без названия"
    send(app, "approval.decided", {"approval": {**request, "id": "ap4", "status": "expired"}})
    assert approvals.count == 2
    approvals.answer("ap1", False, "once", "сначала линтер")
    assert cards[-1] == ("ap3", 1)  # answered: the next one of this chat, at once
    wait_until(lambda: not app.bg.busy)
    assert app.client.answers == [("ap1", False, "once", "сначала линтер")] and approvals.count == 1
    approvals.answer("ap3", True, "chat", "")
    wait_until(lambda: not app.bg.busy)
    assert app.client.answers[-1] == ("ap3", True, "chat", "") and approvals.count == 0 and cards[-1] == (None, 0)
    approvals._pending = [{**APPROVAL, "id": "gone"}]
    approvals.answer("gone", True, "once", "")
    wait_until(lambda: not app.bg.busy)
    assert "Ответ не принят" in app.flashText and approvals.count == 0  # reloaded from the hub
    send(app, "claude_code.limit", {"info": {"status": "rejected"}})
    assert app.flashText == "Claude Code: лимит подписки исчерпан" and app.flashError


def test_claude_code_in_a_terminal(app):
    assert app.claudeCodeInstalled is True
    app.terminals.set_project("p1")
    app.terminals.newClaudeCode()
    wait_until(lambda: not app.bg.busy)
    assert app.client.claude_terminals == ["p1"] and app.terminals.panelOpen


def test_exporting_the_card_asks_first(app):
    projects, client = app.projects, app.client
    projects.openProject("p1")
    wait_until(lambda: projects.currentId == "p1")
    projects.loadExport()
    wait_until(lambda: len(projects.exportTargets) == 3)
    claude, agents, cline = projects.exportTargets
    assert (claude["name"], claude["note"], claude["enabled"]) == ("CLAUDE.md", "создать файл", True)
    assert agents["note"] == "добавить блок в конец файла"
    assert (cline["name"], cline["enabled"]) == (".clinerules/localchat.md", False)  # already as the card is
    projects.exportCard("cline")
    assert app.question == {}  # nothing to write, nothing asked
    projects.exportCard("agents")
    assert app.question["title"] == "Записать карточку в AGENTS.md?"
    assert "остальное в файле не изменится" in app.question["text"] and "git" in app.question["text"]
    app.answer(False)
    wait_until(lambda: not app.bg.busy)
    assert not any(e[0] == "export" for e in client.log)  # declined: nothing written (D23)
    projects.exportCard("claude")
    app.answer(True)
    wait_until(lambda: any(e[0] == "export" for e in client.log))
    wait_until(lambda: not app.bg.busy)
    assert ("export", "p1", ["claude"]) in client.log and app.flashText == "Карточка записана в CLAUDE.md"


# --- stage 5: models write files ---


def test_write_rows_rules_and_feed():
    from app.ui import feed_rows, project_rows

    (row,) = project_rows.write_rows([CHANGE])
    assert row["path"] == "src/app.py" and row["note"].startswith("правка · чат «Первый» · ") and not row["reverted"]
    created = project_rows.write_rows([{**CHANGE, "before_hash": None, "chat": None, "reverted_at": "x"}])[0]
    assert created["note"].startswith("создан · ") and created["reverted"]
    mine = project_rows.write_rows([{**CHANGE, "tool": "save", "chat": None, "conversation_id": None}])[0]
    assert mine["note"].startswith("сохранено · вы · ")  # the user's own save in the editor (D47, 14.1)
    assert project_rows.rule_text("edit_file") == "править файлы"
    assert project_rows.rule_text("Bash:pytest -q") == "команда «pytest -q»"
    assert rows.tool_label("edit_file", {"project": "p", "path": "a.py"}) == "Правлю a.py"
    assert rows.tool_label("write_file", {"project": "p", "path": "b.md"}) == "Пишу b.md"
    shown = feed_rows.describe({"type": "file.changed", "payload": {"change": CHANGE}}, projects={}, chats={})
    assert shown["title"] == "Модель изменила src/app.py" and shown["detail"] == "чат «Первый»"
    assert feed_rows.describe({"type": "file.reverted", "payload": {"change": CHANGE}}, projects={},
                              chats={})["title"] == "Откачена правка src/app.py"  # fmt: skip


def test_model_writes_in_the_project_view(app):
    projects, client = app.projects, app.client
    projects.openProject("p1")
    wait_until(lambda: projects.fileChanges and projects.rules)
    assert projects.fileChanges[0]["path"] == "src/app.py"
    assert projects.rules == [{"id": 7, "text": "править файлы"}]
    projects.revertChange(3)
    assert app.question["title"] == "Откатить правку src/app.py?"
    app.answer(True)
    wait_until(lambda: app.question.get("title", "").startswith("src/app.py изменился"))  # changed since: asked again
    app.answer(True)
    wait_until(lambda: ("revert", 3, True) in client.log)
    wait_until(lambda: projects.fileChanges[0]["reverted"])
    assert app.flashText == "Правка src/app.py откачена"
    send(app, "file.changed", {"project_id": "p1", "change": CHANGE})  # the feed and the list follow the hub
    projects.removeRule(7)
    wait_until(lambda: projects.rules == [])


def test_the_chats_rights_mode(app):
    opened(app)
    assert app.contextSettings["mode"] == "ask"
    app.setChatMode("trusted")
    assert app.question["confirm"] == "Включить"  # said in words first (0.1.17)
    app.answer(True)
    wait_until(lambda: not app.bg.busy)
    assert client_log_has(app, ("context", "c1", {"mode": "trusted"}))
    assert app.contextSettings["mode"] == "trusted"
    app.setChatMode("root")  # not a mode: ignored
    assert app.contextSettings["mode"] == "trusted"


def client_log_has(app, entry):
    return entry in app.client.log


def test_an_answer_for_the_project_in_the_queue(app):
    from app.ui.approvals import approval_rows

    projects = {"p1": {"id": "p1", "name": "LocalChat", "path": "D:/Code/LocalChat"}}
    (row,) = approval_rows([APPROVAL], projects=projects, chats={})
    assert row["projectScope"] == "всегда в «LocalChat»"
    push = {**APPROVAL, "destructive": True}
    assert approval_rows([push], projects=projects, chats={})[0]["projectScope"] == ""
    assert approval_rows([{**APPROVAL, "project_id": None}], projects=projects, chats={})[0]["projectScope"] == ""
    wait_until(lambda: app.approvals.count == 1)
    app.approvals.answer("ap1", True, "project", "")
    wait_until(lambda: not app.bg.busy)
    assert app.client.answers[-1] == ("ap1", True, "project", "")


def test_commands_in_the_window():
    from app.ui.approvals import approval_rows

    assert rows.tool_label("run_command", {"project": "p", "command": "pytest  -q"}) == "Выполняю pytest -q"
    projects = {"p1": {"id": "p1", "name": "LocalChat", "path": "D:/Code/LocalChat"}}
    preview = {"kind": "command", "text": "pip install x"}
    install = {**APPROVAL, "tool": "run_command", "kind": "command", "network": True,
               "input": {"command": "pip install x"}, "preview": preview}  # fmt: skip
    (row,) = approval_rows([install], projects=projects, chats={})
    assert row["title"] == "Выполнить команду" and row["alwaysAsk"] == "network" and row["projectScope"] == ""
    plain = approval_rows([{**install, "network": False}], projects=projects, chats={})[0]
    assert plain["alwaysAsk"] == "" and plain["projectScope"] == "всегда в «LocalChat»"
    # a command whose line does not name what it runs (D46, 13.11): its own reason, a destructive one's buttons
    hidden = {**install, "network": False, "destructive": True, "opaque": True, "input": {"command": "& $t push"}}
    row = approval_rows([hidden], projects=projects, chats={})[0]
    assert row["alwaysAsk"] == "opaque" and row["destructive"] and row["projectScope"] == ""
    # a command into the hub's own data (D46, 13.12): its own reason, allowed once, never for the chat or project
    token = {**install, "network": False, "hub_data": True, "input": {"command": "type data\\tokens\\app.token"}}
    row = approval_rows([token], projects=projects, chats={})[0]
    assert row["alwaysAsk"] == "hub" and not row["destructive"] and row["projectScope"] == ""


# --- stage 5.3: the hub's own agents ---


def test_agent_and_run_rows():
    from app.ui import agents, feed_rows

    (row,) = agents.profile_rows([AGENT], {"llama-swap/coder": "Coder"}, "a1")
    assert row["note"] == "Coder · только чтение · проектов: 1 · версия 3" and row["selected"]
    (run,) = agents.run_rows([RUN])
    assert (run["task"], run["status"], run["icon"], run["level"], run["active"]) == (
        "Проверь hub/chat.py", "ждёт подтверждения", "shield", "warn", True)  # fmt: skip
    failed = agents.run_rows([{**RUN, "status": "error", "shown_status": "error", "detail": "the step limit (2)"}])[0]
    assert failed["status"] == "ошибка: the step limit (2)" and failed["level"] == "error" and not failed["active"]
    started = feed_rows.describe({"type": "run.started", "payload": {"run": RUN, "resumed": True}}, projects={},
                                 chats={})  # fmt: skip
    assert started["title"] == "Агент «Ревьюер» взял задачу (продолжает после перезапуска)"
    finished = feed_rows.describe({"type": "run.finished", "payload": {"run": {**RUN, "status": "done"}}},
                                  projects={}, chats={})  # fmt: skip
    assert finished["title"] == "Агент «Ревьюер»: готово"
    subscription = {"id": "claude-code/default", "name": "Claude Code", "locality": "cloud", "prices": {},
                    "capabilities": {"subscription": True}, "model_ref": "default"}  # fmt: skip
    note = rows.picker_items([subscription], set(), None)[1]["note"]
    assert note.startswith("подписка Claude Code")


def test_the_agents_panel(app):
    agents, client = app.agents, app.client
    agents.load()
    wait_until(lambda: agents.profiles and agents.runs)
    assert agents.draft["name"] == "Ревьюер" and agents.draft["saved"] and agents.draft["modelName"] == "Coder"
    assert [t["selected"] for t in agents.toolChoices] == [True, False, False, False]
    assert agents.projectChoices[0] == {"id": "p1", "name": "LocalChat", "selected": True}

    agents.toggleTool("run_command")
    agents.toggleProject("p1")
    redrawn = []
    agents.draftChanged.connect(lambda: redrawn.append(1))
    agents.setField("max_steps", "500")  # out of range: kept as it was
    # (the agents' audit, #12) ... and said: the field went on showing «500» in silence while the agent kept 20 -
    # «Сохранить» saved 20. Now the words say the bounds, and the field is drawn again with the number that is kept
    assert app.flashError and app.flashText == "Шагов: целое число от 1 до 200" and redrawn == [1]
    assert agents.draft["max_steps"] == 20
    agents.setField("max_minutes", "много")
    assert app.flashText == "Минут: целое число от 1 до 1440" and agents.draft["max_minutes"] == 15
    agents.setField("budget", "дёшево")
    assert app.flashText == "Бюджет: нужно число, например 0,5" and agents.draft["budget_usd"] is None
    assert len(redrawn) == 3
    agents.setField("max_steps", "40")
    agents.setField("budget", "0,5")
    agents.save()
    wait_until(lambda: any(e[0] == "save_agent" for e in client.log))
    _, agent_id, body = next(e for e in client.log if e[0] == "save_agent")
    assert agent_id == "a1" and body["tools"] == ["read_file", "run_command"] and body["project_ids"] == []
    assert body["max_steps"] == 40 and body["budget_usd"] == 0.5
    wait_until(lambda: "версия 2" in app.flashText)

    agents.newProfile()
    # «План исправлений мелочей» A7: a new agent's empty list is the hub's basic set (no delegation, no drawing), and
    # the boxes said «all» - unticking one saved every tool but it, delegation too. Now they show the basic set
    assert agents.draft["saved"] is False and [t["selected"] for t in agents.toolChoices] == [True, True, True, False]
    agents.toggleTool("edit_file")
    assert agents.draft["tools"] == ["read_file", "run_command"]  # the basic set less the one unticked
    agents.toggleTool("read_file")
    agents.toggleTool("run_command")  # the last one: refused in words, kept
    assert agents.draft["tools"] == ["run_command"] and app.flashError
    assert app.flashText == "У агента должен остаться хоть один инструмент"
    agents.save()  # no model chosen: the hub's refusal is shown
    wait_until(lambda: "Агент не сохранён" in app.flashText)

    agents.editProfile("a1")
    # (#12) a task goes to the agent as it is saved, and the form showed the unsaved one: «Задача для «…»» with a
    # name, a model and rights the task would not have. Now the unsaved edits are said first, the task is kept
    agents.setField("mode", "trusted")
    assert agents.startRun("Проверь README") is False and "сохраните" in app.flashText and app.flashError
    assert not any(e[0] == "run" for e in client.log)
    agents.editProfile("a1")
    assert agents.startRun("Проверь README") is True
    wait_until(lambda: ("run", "a1", "Проверь README") in client.log)
    wait_until(lambda: agents.runs[0]["task"] == "Проверь README" and agents.runs[0]["status"] == "в очереди")
    agents.cancelRun("r2")
    wait_until(lambda: ("cancel_run", "r2") in client.log)
    send(app, "run.finished", {"run": {**RUN, "status": "error", "detail": "limit"}})
    assert app.flashText == "Агент «Ревьюер»: ошибка" and app.flashError
    agents.openRun("r1")
    assert app.mode == "chats"


def test_a_removed_project_leaves_the_agents_draft(app):
    """The agents' audit, #7, the window's part: the draft is a copy of the profile made when it was opened, and a
    project removed after that stayed in it with no box to untick - «Сохранить» sent it and the hub refused («unknown
    project»). Now the removal takes the project out of the draft and of the profiles read before it."""
    agents, client = app.agents, app.client
    agents.load()
    wait_until(lambda: agents.profiles)
    assert agents.draft["project_ids"] == ["p1"] and agents.draft["saved"]
    send(app, "project.removed", {"id": "p1", "name": "LocalChat"})
    assert agents.draft["project_ids"] == [] and agents.draft["saved"]  # nothing of the user's is unsaved by it
    agents.setField("name", "Ревьюер кода")
    agents.save()
    wait_until(lambda: any(e[0] == "save_agent" for e in client.log))
    assert next(e for e in client.log if e[0] == "save_agent")[2]["project_ids"] == []  # the old code: ["p1"]


def test_a_removed_project_leaves_the_agent_tasks_draft(app):
    """«План исправлений мелочей» A4, the window's part: the «Агент» form's draft - a task, or a schedule made from
    it - kept a project the user removed meanwhile, with no box to untick, and the hub refused the task or started a
    schedule that failed. Now the removal takes it out of the draft, and the form is drawn again."""
    from app.ui.autonomy import goal_body

    view = app.autonomy_view
    view.newTask()
    view.setField("goal", "Собрать сводку")
    view.toggleProject("p1")
    assert goal_body(view._draft)["project_ids"] == ["p1"]
    redrawn = []
    view.changed.connect(lambda: redrawn.append(1))
    send(app, "project.removed", {"id": "p1", "name": "LocalChat"})
    assert goal_body(view._draft)["project_ids"] == [] and redrawn  # the old code: ["p1"], not redrawn
    assert goal_body(view._draft)["goal"] == "Собрать сводку"  # the rest of the draft as it was


# --- stage 5.5: notices outside the window ---


def test_notices_when_the_window_is_behind(qapp):
    from app.ui.notify import Notifier, tray_icon

    front = {"active": False}
    notifier = Notifier(lambda: front["active"])
    assert notifier.notify("Claude Code ждёт подтверждения", "Править hub/chat.py") is True
    front["active"] = True
    assert notifier.notify("Агент «X»: готово", "") is False  # in front, the window says it itself
    assert notifier.shown == [("Claude Code ждёт подтверждения", "Править hub/chat.py")]
    assert not tray_icon().isNull()
    notifier.close()


def test_the_window_notifies_about_requests_and_runs(qapp):
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        quick.notifier._active = lambda: False  # the window behind others
        quick.notifier.quiet = lambda: False  # whatever the time the test runs at: not the quiet hours
        send(app, "approval.requested", {"approval": {**APPROVAL, "id": "ap9", "conversation_id": "other"}})
        send(app, "run.finished", {"run": {**RUN, "status": "done"}})
        assert quick.notifier.shown == [
            ("Claude Code ждёт подтверждения", "Править hub/chat.py · LocalChat"),
            ("Агент «Ревьюер»: готово", "Проверь hub/chat.py"),
        ]
        app.setMode("projects")
        quick.notifier.opened.emit()  # the notice clicked: the window comes forward with that chat and its card
        assert app.mode == "chats" and app.current == "other"
        wait_until(lambda: app.approvals.cardCount == 1 and not app.bg.busy)
        opened = []
        app.uiRequested.connect(opened.append)
        send(app, "approval.requested", {"approval": {**APPROVAL, "id": "ap10", "conversation_id": None}})
        quick.notifier.opened.emit()  # a request with no chat: the shield's list, where its card is
        assert opened == ["approvals"]
    finally:
        quick.close()
        quick.theme.setMode("dark")


# --- stage 6.1: what the hub learnt about models and money ---


def test_model_stats_and_the_forecast(app):
    (row,) = rows.stats_rows([STATS], {"llama-swap/coder": "Coder"})
    assert row["name"] == "Coder" and row["speed"] == "56 запросов · 102.1 т/с · первый токен 0.49 с · ответ 1.65 с"
    assert row["more"] == "ошибки 20% · задачи агентов 2/3" and row["warn"] is True
    calm = rows.stats_rows([{**STATS, "errors": 0, "error_rate": 0.0, "runs": 0, "cost_usd": 0.5}], {})[0]
    assert calm["more"].startswith("без ошибок · $") and not calm["warn"]
    assert rows.forecast_text(None) == ""
    app.loadStats()
    wait_until(lambda: app.statsRows)
    assert app.statsRows[0]["name"] == "Coder"
    assert app.forecastText.startswith("В этом месяце $1.00; последние 7 дней") and "≈ $1.23" in app.forecastText
    assert "Claude Code по подписке — оценка $0.40" in app.forecastText


# --- stage 6.2: advice ---


def test_the_advice_in_the_model_picker(app):
    opened(app)
    wait_until(lambda: app.client.advice_calls)
    wait_until(lambda: app.pickerItems[0].get("section") == "Рекомендуется для этого чата")
    first = app.pickerItems[1]
    assert first["id"] == "llama-swap/coder" and first["note"] == "уже в видеопамяти · 102 т/с здесь · бесплатно"
    opus = next(i for i in app.pickerItems[2:] if i["id"] == "anthropic/claude-opus-5-5")
    assert opus["enabled"] is False and opus["note"] == "недоступна: «LocalChat» — только для локальных моделей (D10)"
    app.setPriority("price")
    wait_until(lambda: app.client.advice_calls[-1][2] == "price")
    assert app.priority == "price" and app.settings.value("chat/priority") == "price"
    app.setPriority("cheapest")  # not a priority: ignored
    assert app.priority == "price"


def test_a_tasks_estimate_in_the_agents_panel(app):
    app.agents.load()
    wait_until(lambda: app.agents.estimate)
    assert app.agents.estimate == "≈ $0.0042 — по 2 прошлым задачам этого агента"


def test_choosing_openrouter_models(app):
    conns = app.connections
    wait_until(lambda: conns.state == "new")
    conns.createPassword("секрет-1", "секрет-1")
    wait_until(lambda: conns.state == "open")
    conns.openModels("openrouter_api_key")
    wait_until(lambda: len(conns.choices) == 2)
    assert conns.choosing == "openrouter_api_key" and conns.pickedCount == 0
    conns.filterModels("deepseek")
    assert [c["id"] for c in conns.choices] == ["deepseek/deepseek-v4-pro"]
    conns.toggleModel("deepseek/deepseek-v4-pro")
    assert conns.pickedCount == 1 and conns.choicesNote == "Выбрано: 1 · найдено: 1"
    conns.saveModels()
    wait_until(lambda: conns.choosing == "")
    assert app.client.chosen == ["deepseek/deepseek-v4-pro"]


def test_choice_rows():
    from app.ui.connections import SHOWN_CHOICES, choice_rows

    models = [{"id": f"vendor/model-{n}", "name": f"Model {n:03d}", "input": 1, "output": 2, "context": 128_000}
              for n in range(100)] + [{"id": "deepseek/deepseek-v4-pro", "name": "DeepSeek V4 Pro", "input": 0.66,
                                       "output": 1.98}]  # fmt: skip
    rows_, total = choice_rows(models, {"vendor/model-99"}, "")
    assert total == 101 and len(rows_) == SHOWN_CHOICES and rows_[0]["id"] == "vendor/model-99"  # picked first
    assert rows_[0]["note"] == "vendor/model-99 · $1 / $2 за 1M · контекст 128K" and rows_[0]["picked"] is True
    found, total = choice_rows(models, set(), "DEEPSEEK pro")
    assert total == 1 and found[0]["name"] == "DeepSeek V4 Pro" and found[0]["note"].endswith("$0.66 / $1.98 за 1M")


def test_dragging_the_window_by_its_bars(qapp):
    """The title bar and the sidebar's top move the window: their drag handlers reach it through their item (a
    handler's own Window.window is null in Qt 6.12)."""
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        window = quick.window
        window.resize(1280, 820)
        QApplication.processEvents()
        for x, y in ((700, 20), (60, 25)):  # the title bar; the sidebar's brand
            QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x, y))
            for step in range(1, 12):
                QTest.mouseMove(window, QPoint(x + step * 6, y + step * 2))
                QApplication.processEvents()
            QTest.mouseRelease(
                window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x + 66, y + 22)
            )
        assert [w for w in quick.warnings if "startSystemMove" in w or "Window.window" in w] == []
    finally:
        quick.close()


def test_reloading_the_open_chat_leaves_no_warnings(qapp):
    """After a reconnect the open chat is fetched again; while its rows are replaced, no message fails on a
    null row."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        wait_until(lambda: app.messages.rowCount() > 0)
        for _ in range(20):
            QApplication.processEvents()
        app.messages.reset([])  # what a reload does first
        app.openChat(app.current)
        wait_until(lambda: app.messages.rowCount() > 0)
        for _ in range(20):
            QApplication.processEvents()
        assert [w for w in quick.warnings if "Message.qml" in w] == []
    finally:
        quick.close()


def test_unloading_the_local_model_from_the_sidebar_is_asked_first(qapp):
    from PySide6.QtQuick import QQuickItem

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: app.status.get("loaded") == ["coder"])
        sidebar = quick.window.findChild(QQuickItem, "loadedModelCard")
        assert sidebar is not None and sidebar.property("visible")  # coder is in memory: the card shows
        app.askUnloadLocal()
        assert app.question["title"] == "Выгрузить coder?" and app.question["confirm"] == "Выгрузить"
        app.answer(False)
        QApplication.processEvents()
        assert getattr(app.client, "unloaded", 0) == 0  # said no: nothing happens
        app.askUnloadLocal()
        app.answer(True)
        wait_until(lambda: getattr(app.client, "unloaded", 0) == 1)
        app._show_status({**STATUS, "local": {"reachable": True, "running": []}})
        QApplication.processEvents()
        assert not sidebar.property("visible")  # nothing in memory: no card
    finally:
        quick.close()


def test_the_chat_list_keeps_its_place_when_an_answer_starts_and_ends(qapp):
    """The «Чаты» audit, step 20 (finding Ч21): the sidebar's list of chats was a plain list given to the ListView anew
    with every change - an answer starting or ending in any chat, the list read again - and each time the view went
    back to its top under a reader who had scrolled down. The chats are rows of a model now: a row changes, moves,
    comes or goes, and the view stays. The project's sessions are listed the same way."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    def said(item) -> str:
        """The first text an item shows."""
        for child in item.childItems():
            text = child.property("text")
            if isinstance(text, str) and text:
                return text
            if found := said(child):
                return found
        return ""

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, client, window = quick.controller, FakeClient(), quick.window
        now = datetime.now(UTC)

        def chat(n: int, **more) -> dict:
            at = (now - timedelta(seconds=n)).isoformat().replace("+00:00", "Z")
            return {"id": f"k{n}", "title": f"Чат {n}", "updated_at": at, "last_model_id": "llama-swap/coder", **more}

        session = chat(900, id="s1", title="Сеанс проекта", home_project="p1")
        client.chat_list = [*(chat(n) for n in range(80)), session]
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and len(app.chats) == 80)
        lists = [o for o in window.findChildren(QObject) if o.metaObject().className().startswith("QQuickListView")]
        view = next(o for o in lists if o.property("count") == 80)

        def settle() -> None:
            wait_until(lambda: not app.bg.busy)
            for _ in range(30):
                QApplication.processEvents()
                time.sleep(0.002)

        def rows_in_sight() -> list:
            top = view.property("contentY")
            made = [c for c in view.property("contentItem").childItems() if c.property("selected") is not None]
            return sorted((c for c in made if top < c.y() + c.height() and c.y() < top + view.height()),
                          key=lambda c: c.y())  # fmt: skip

        def place() -> tuple[str, float]:
            """The first chat in sight, and how far its row is from the view's top."""
            first = rows_in_sight()[0]
            return said(first), first.y() - view.property("contentY")

        settle()
        view.setProperty("contentY", 600)  # the reader looks for an old chat
        settle()
        before = place()
        assert view.property("contentY") == 600 and before[0] not in ("", "Чат 0")
        send(app, "chat.run_started", {"conversation_id": "k60", "model_id": "llama-swap/coder"})  # out of sight
        settle()
        assert place() == before  # the old code: «Чат 0», the list at its top
        seen = said(rows_in_sight()[2])
        send(app, "chat.run_started", {"conversation_id": f"k{seen.split()[1]}", "model_id": "llama-swap/coder"})
        settle()
        assert place() == before and rows_in_sight()[2].property("busy") is True  # its dot, in the same row

        # the answer ends: the list is read again, and the chat is the first of its day now - above what is in sight
        client.chat_list = [chat(-1, id="k60", title="Чат 60"), *(c for c in client.chat_list if c["id"] != "k60")]
        send(app, "chat.done", {"conversation_id": "k60", "message_id": None, "usage": {}, "stats": {}})
        settle()
        assert [c["id"] for c in app.chats][:2] == ["k60", "k0"] and place() == before
        client.chat_list = [chat(-2, id="k99", title="Новый"), *client.chat_list[:5], *client.chat_list[6:]]
        app.load_conversations()  # a chat made elsewhere comes, one is deleted: the same place
        settle()
        assert [c["id"] for c in app.chats][:2] == ["k99", "k60"] and len(app.chats) == 80 and place() == before
        assert app.chat_list.rows == app.chats and view.property("count") == 80  # the rows are the chats, in order
        whole = rows_in_sight()[1]  # (the first is half out of sight: a click would be scrolled to it)
        click(window, whole)  # and a row opens its own chat
        settle()
        assert app.chats[[c["title"] for c in app.chats].index(said(whole))]["id"] == app.current
        assert whole.property("selected") is True and place() == before

        app.projects.openProject("p1")  # the project's sessions: the same kind of list
        wait_until(lambda: not app.bg.busy and app.projects.currentId == "p1")
        app.setMode("projects")
        settle()
        row = item_saying(window.contentItem(), "Сеанс проекта")
        assert row is not None
        click(window, row)
        wait_until(lambda: not app.bg.busy and app.current == "s1")
        assert app.showProjectChat and quick.warnings == []
    finally:
        quick.close()


def test_a_chats_own_instructions_and_preset(app):
    opened(app)
    app.setChatInstructions("  Пиши тесты на pytest. ")
    app.setChatPreset("precise")
    app.setChatPreset("wild")  # not a preset: nothing sent
    wait_until(lambda: not app.bg.busy)
    sent = [entry[2] for entry in app.client.log if entry[0] == "context"]
    # the two go out in the background: in either order
    assert {"instructions": "Пиши тесты на pytest."} in sent[-2:] and {"preset": "precise"} in sent[-2:]
    assert app.contextSettings["preset"] == "precise"


def test_an_older_answer_never_undoes_a_newer_choice(app, monkeypatch):
    """The chat's settings go out in the background and their answers come back in any order: the answer to an
    earlier change, arriving last, used to replace all of them - a later choice was lost (the full run of 13.6)."""
    opened(app)
    sent = []
    monkeypatch.setattr(app, "_call", lambda fn, on_done=None, on_error=None: sent.append((fn, on_done)) or True)
    app.setChatInstructions("Пиши тесты")
    app.setChatPreset("precise")
    app.setChatPreset("creative")
    answers = [(fn(), on_done) for fn, on_done in sent]  # the hub answered each with what it saved
    for settings, on_done in reversed(answers):  # the earliest answer comes back last
        on_done(settings)
    assert app.contextSettings["preset"] == "creative" and app.contextSettings["instructions"] == "Пиши тесты"


def test_a_model_writing_russian_with_errors_does_not_write_cards():
    """25.5: the user's mark in a model's settings; the cards' writer passes such a model by - the one of the role
    «cards» excepted (the user chose it), and one is taken all the same when no other local one is."""
    from types import SimpleNamespace

    from app.ui import model_setup as ms
    from app.ui.projects import Projects

    assert ms.settings_of({**ms.BLANK, "weak_russian": True}, []) == {"weak_russian": True}
    assert ms.draft_of({"weak_russian": True})["weak_russian"] is True and ms.settings_of(dict(ms.BLANK), []) == {}
    coder = {"id": "l/coder", "name": "Coder", "locality": "local", "weak_russian": True}
    qwen = {"id": "l/qwen", "name": "Qwen", "locality": "local"}
    opus = {"id": "c/opus", "name": "Opus", "locality": "cloud"}
    assert "пишет по-русски с ошибками" in next(i["note"] for i in ms.choices([coder], "") if i["id"] == "l/coder")

    def writer(chosen, models, role=""):
        app = SimpleNamespace(role_model=lambda _r: role, models={m["id"]: m for m in models}, model_list=models,
                              modelId=chosen)  # fmt: skip
        return Projects._card_writer(SimpleNamespace(app=app))

    assert writer("l/coder", [opus, coder, qwen]) == "l/qwen"  # the chosen one writes Russian with errors
    assert writer("c/opus", [opus, coder, qwen]) == "l/qwen"
    assert writer("l/coder", [opus, coder]) == "l/coder"  # no other local one: it all the same
    assert writer("c/opus", [opus]) == "c/opus"
    assert writer("l/qwen", [coder, qwen], role="l/coder") == "l/coder"  # the role is the user's own choice


def test_roles_in_the_window(app):
    from app.ui import model_setup as ms

    assert rows.fallback_note(None) == ""
    assert rows.fallback_note({"from_name": "Opus", "reason": "503\n overloaded"}) == (
        "Ответила запасная модель: «Opus» не ответила — 503 overloaded"
    )
    app.client.model_saved[""] = [{"roles": {"chat": "llama-swap/coder", "cards": "anthropic/claude-opus-5-5",
                                             "agents": "llama-swap/coder", "fallback": "gone/model"}}]  # fmt: skip
    app.load_models()
    wait_until(lambda: not app.bg.busy and app.roles)
    assert app.role_model("fallback") == ""  # not offered now: no role here
    app.chooseModel("anthropic/claude-opus-5-5")
    app.newChat()
    assert app.modelId == "llama-swap/coder"  # the model for new chats
    assert app.projects._card_writer() == "anthropic/claude-opus-5-5"
    app.agents.newProfile()
    assert app.agents.draft["model_id"] == "llama-swap/coder"
    setup = app.model_setup
    setup.open("*")
    wait_until(lambda: not app.bg.busy and setup.general and not setup.loading)
    rows_ = {r["id"]: r for r in setup.roleRows}
    assert rows_["chat"]["modelName"] == "Coder" and rows_["fallback"]["modelName"] == "gone/model — сейчас нет"
    assert rows_["vision"]["modelName"] == "не задана" and setup.roleChoices[0]["name"] == "не задана"
    setup.setRole("fallback", "anthropic/claude-opus-5-5")
    setup.setRole("cards", "")
    setup.save()
    wait_until(lambda: not app.bg.busy and not setup.dirty)
    saved = next(c for c in reversed(app.client.model_calls) if c[0] == "save")
    assert saved[1:] == ("", {"roles": {"chat": "llama-swap/coder", "agents": "llama-swap/coder",
                                        "fallback": "anthropic/claude-opus-5-5"}})  # fmt: skip
    assert ms.settings_of({**ms.BLANK, "roles": {"chat": ""}}, [], general=True) == {}


def test_tuning_by_measurement_in_the_models_sheet(app):
    """«Модели → Запуск → Подбор по замерам» (15.2, D49): the line says what goes on - measuring, checking, waiting
    for the chats, queued - or what was found; the buttons ask the hub; a model tuned is said once."""
    from app.ui import model_setup as ms

    state = {"job": {"status": "idle", "queue": []}, "results": {}, "auto": True}
    assert "замерит на этом компьютере" in ms.tune_text(state, "big")
    measuring = {"status": "measuring", "model_id": "big", "done": 3, "total": 12}
    assert ms.tune_text({**state, "job": measuring}, "big") == "Замер настроек: 3 из 12…" + UNLOADED
    assert ms.tune_text({**state, "job": {"status": "waiting", "model_id": "big"}}, "big").startswith("Жду")
    # what holds the card, by name (after 45.5; «Стабилизация»: the game's name)
    held = {"status": "waiting", "model_id": "big", "why": "quiet",
            "card": {"kind": "program", "name": "llama-server", "gib": 15.8}}  # fmt: skip
    assert ms.tune_text({**state, "job": held}, "big") == (
        "Жду: видеокарту занимает llama-server (15,8 ГБ) — замер начнётся, когда она её отпустит.")  # fmt: skip
    game = {**held, "why": "busy", "card": {"kind": "game", "name": "Hades2"}}
    assert ms.tune_text({**state, "job": game}, "big") == (
        "Жду: на видеокарте игра Hades2 — замер начнётся, когда её закроют.")  # fmt: skip
    drawing = {**held, "why": "busy", "card": {"kind": "drawing", "name": "Telegram"}}  # no game («Стабилизация», 11)
    assert ms.tune_text({**state, "job": drawing}, "big") == (
        "Жду: Telegram сейчас нагружает видеокарту — замер начнётся, когда нагрузка спадёт.")  # fmt: skip
    assert ms.tune_text({**state, "job": {**held, "why": "given"}}, "big").startswith("Жду: видеокарта отдана вам")
    assert ms.tune_text({**state, "job": {"status": "idle", "queue": ["big"]}}, "big") == "В очереди на замер."
    better = {"status": "better", "at": "2026-11-04T20:00:00Z", "before": {"tg": 40.2, "pp": 900.0},
              "after": {"tg": 52.4, "pp": 1500.0},
              "settings": {"flash_attn": "on", "cache_type": "q8_0", "ubatch": 2048, "threads": 16}}  # fmt: skip
    assert ms.tune_text({**state, "results": {"big": better}}, "big").endswith(
        "ответ 40 → 52 ток/с, чтение подсказки 900 → 1500 ток/с (flash attention вкл, KV-кэш q8_0, ubatch 2048, "
        "16 потоков).")  # fmt: skip
    same = {"status": "same", "at": "2026-11-04T20:00:00Z", "after": {"tg": 51.0}}
    assert "и так самые быстрые — ответ 51 ток/с" in ms.tune_text({**state, "results": {"big": same}}, "big")

    app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                               "provider": "llama-swap", "prices": {}}])  # fmt: skip
    setup = app.model_setup
    setup.open("llama-swap/big")
    wait_until(lambda: not app.bg.busy and setup.launch.get("editable"))
    assert setup.tuneAuto and not setup.tuneBusy and "замерит" in setup.tuneText
    setup.tune()
    wait_until(lambda: ("tune", "big") in app.client.tune_calls and setup.tuneBusy)
    send(app, "tune.changed", {"job": {**measuring, "done": 5, "queue": []}})
    assert setup.tuneText.startswith("Замер настроек: 5 из 12")
    app.client.tune_status = {"job": {"status": "idle", "queue": []}, "results": {"big": better}, "auto": True}
    send(app, "tune.changed", {"job": {"status": "idle", "queue": []}})
    wait_until(lambda: setup.tuneTone == "ok")
    assert not setup.tuneBusy and "«big» подобрана по замерам: ответ 40 → 52 ток/с" in app._flash
    setup.setTuneAuto(False)
    wait_until(lambda: ("auto", False) in app.client.tune_calls and not setup.tuneAuto)
    setup.tuneAll()
    wait_until(lambda: ("all",) in app.client.tune_calls)
    setup.tuneCancel()  # 0.1.15 step 3а: «Остановить» is not a failure - the window says it stopped
    wait_until(lambda: ("cancel",) in app.client.tune_calls and app._flash == "Замер остановлен.")


def test_a_local_models_launch_in_the_window(app):
    from app.ui import model_setup as ms

    big = LLAMA[1]
    draft = ms.launch_draft(big)
    assert draft == {"context": "32768", "gpu_mode": "all", "gpu_n": "", "flash_attn": "on", "cache_type": "q8_0",
                     "parallel": "1", "ttl_min": "0"}  # fmt: skip
    assert ms.launch_changes(draft, big) == {}
    changed = {**draft, "context": "65536", "gpu_mode": "n", "gpu_n": "40", "ttl_min": "15", "cache_type": "q4_0"}
    assert ms.launch_changes(changed, big) == {"ttl": 900, "context": 65536, "gpu_layers": 40, "cache_type": "q4_0"}
    assert ms.launch_changes({**draft, "context": "65536", "ttl_min": "5"}, LLAMA[0]) == {"ttl": 300}  # Strata: ttl
    # the file keeps a ttl in seconds, the field shows minutes to a tenth: read back from the field, 100 s was 102 at
    # any save, 500 was 498 and 2 was «0» - none. Only a field the person changed is written
    for seconds, minutes in ((100, "1.7"), (500, "8.3"), (2, "0.03"), (1, "0.02"), (900, "15"), (0, "0")):
        kept = {**big, "ttl": seconds}
        as_shown = ms.launch_draft(kept)
        assert as_shown["ttl_min"] == minutes
        assert ms.launch_changes(as_shown, kept) == {}
        assert ms.launch_changes({**as_shown, "context": "65536"}, kept) == {"context": 65536}
        assert ms.launch_changes({**as_shown, "ttl_min": "15"}, kept) == ({"ttl": 900} if seconds != 900 else {})
    kept = {**big, "ttl": 100}
    assert ms.launch_changes({**ms.launch_draft(kept), "ttl_min": " 1,7 "}, kept) == {}  # the same number, typed
    assert ms.launch_changes({**ms.launch_draft(kept), "ttl_min": "0"}, kept) == {"ttl": 0}
    assert ms.launch_changes({**ms.launch_draft(kept), "ttl_min": ""}, kept) == {"ttl": 0}
    with pytest.raises(ValueError, match="не число"):
        ms.launch_changes({**draft, "context": "много"}, big)
    assert "помещается в видеопамять целиком" in ms.launch_estimate(draft, big, 16384)
    assert "не поместится" in ms.launch_estimate({**draft, "context": "1048576", "cache_type": "f16"}, big, 16384)
    assert ms.launch_estimate(draft, {**big, "info": None, "file_error": "нет файла"}, 16384).endswith("нет файла")
    # ВО16: a number of the command the hub did not read, a file not in UTF-8 - said beside the model's settings
    odd = {**big, "context": 0, "as_written": {"context": "32k"}, "unread": "-c 32k"}
    assert ms.launch_problem(big) == "" and "-c 32k" in ms.launch_problem(odd)
    assert ms.launch_problem(odd, "config.yaml сохранён не в UTF-8").endswith("config.yaml сохранён не в UTF-8")
    assert ms.launch_problem({"problem": "команда записана в одну строку"}) == "команда записана в одну строку"

    app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                               "provider": "llama-swap", "prices": {}}])  # fmt: skip
    setup = app.model_setup
    setup.open("llama-swap/coder")
    wait_until(lambda: not app.bg.busy and setup.launch.get("engine") == "strata")
    assert not setup.launch["editable"] and setup.launchEstimate == ""
    setup.open("anthropic/claude-opus-5-5")
    wait_until(lambda: not app.bg.busy and not setup.loading)
    assert setup.launch == {}  # a cloud model: nothing to launch
    app.client.llama_reserve = 15.5  # the user's reserve of the video memory (38.3): the hub's word, not 1 GB
    setup.open("llama-swap/big")
    wait_until(lambda: not app.bg.busy and setup.launch.get("engine") == "llama.cpp")
    assert "не поместится" in setup.launchEstimate
    app.client.llama_reserve = 1.0
    setup.open("anthropic/claude-opus-5-5")
    wait_until(lambda: not app.bg.busy and not setup.loading)
    setup.open("llama-swap/big")
    wait_until(lambda: not app.bg.busy and setup.launch.get("engine") == "llama.cpp")
    assert not setup.launchDirty and "целиком" in setup.launchEstimate
    setup.setLaunch("context", "262144")  # its KV cache alone 9 GB: what does not fit goes to RAM
    setup.setLaunch("gpu_mode", "auto")
    assert setup.launchDirty and "сам положит" in setup.launchEstimate
    setup.saveLaunch()
    wait_until(lambda: not app.bg.busy and not setup.launchBusy)
    launched = next(c for c in reversed(app.client.model_calls) if c[0] == "launch")
    assert launched == ("launch", "big", {"context": 262144, "gpu_layers": "auto"})
    assert "llama-swap перечитал" in setup.launchStatus and not setup.launchDirty
    setup.trialLaunch()
    wait_until(lambda: not app.bg.busy and not setup.launchBusy)
    assert "не запустилась — конфиг возвращён из config.yaml.bak-1" in setup.launchStatus
    gone = "копии прежних настроек (config.yaml.bak-1) уже нет — настройки модели остались как записаны"
    app.client.trial_llama_model = lambda model_id: {"ok": False, "error": "не поднялась", "not_restored": gone}
    setup.trialLaunch()  # ВО15: nothing was put back - the sheet says so, in the hub's words
    wait_until(lambda: not app.bg.busy and not setup.launchBusy)
    assert "не поднялась" in setup.launchStatus and gone in setup.launchStatus and setup.launchFailed
    over = "≈ 23.4 ГБ видеопамяти из 15.9 (KV-кэш 19.1 ГБ) — не поместится в видеопамять: меньше контекст"
    app.client.trial_llama_model = lambda model_id: {"ok": True, "text": "на связи", "tok_s": 16.2, "seconds": 18.0,
                                                     "over": over}  # fmt: skip
    setup.trialLaunch()  # it answered - from the shared memory the driver lent it (stage 28)
    wait_until(lambda: not app.bg.busy and not setup.launchBusy)
    assert "«на связи»" in setup.launchStatus and "общей памяти" in setup.launchStatus and over in setup.launchStatus
    assert setup.launchFailed


def test_a_launch_setting_written_while_the_model_answers_is_asked_first(app):
    """Portion 8, step 3 (found at step 6 of portion 6; DirectorIssues, problem 46): a launch setting written while
    the model answers makes llama-swap stop it to read its config again, and the answer breaks off midway. Now the
    sheet asks first, naming the chat: «Отмена» writes nothing; «Записать сейчас» writes; once the answer is over,
    nothing is asked. A chat on another model asks nothing either."""
    app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                               "provider": "llama-swap", "prices": {}}])  # fmt: skip
    title = next(c["title"] for c in app.conversations if c["id"] == "c1") or "чат"
    setup = app.model_setup
    setup.open("llama-swap/big")
    wait_until(lambda: not app.bg.busy and setup.launch.get("engine") == "llama.cpp")

    def launches() -> int:
        return sum(1 for c in app.client.model_calls if c[0] == "launch")

    send(app, "chat.run_started", {"conversation_id": "c1", "model_id": "llama-swap/big"})
    setup.setLaunch("context", "16384")
    before = launches()
    setup.saveLaunch()
    assert app.question["title"] == "Модель сейчас отвечает" and f"«{title}»" in app.question["text"]
    assert "оборвётся" in app.question["text"] and app.question["confirm"] == "Записать сейчас"
    app.answer(False)  # «Отмена»
    assert setup.launchStatus == "Не записано." and launches() == before and setup.launchDirty
    setup.saveLaunch()
    app.answer(True)  # «Записать сейчас»
    wait_until(lambda: not app.bg.busy and not setup.launchBusy)
    assert launches() == before + 1 and not setup.launchDirty

    send(app, "chat.done", {"conversation_id": "c1", "message_id": None})  # the answer is over
    setup.setLaunch("context", "32768")
    setup.saveLaunch()
    wait_until(lambda: not app.bg.busy and not setup.launchBusy)
    assert not app.question and launches() == before + 2
    send(app, "chat.run_started", {"conversation_id": "c1", "model_id": "llama-swap/coder"})  # another model
    setup.setLaunch("context", "16384")
    setup.saveLaunch()
    wait_until(lambda: not app.bg.busy and not setup.launchBusy)
    assert not app.question and launches() == before + 3


def test_budgets_and_settings_files_in_the_window(app, tmp_path):
    from app.ui import model_setup as ms

    draft = ms.draft_of({"context_budget": {"map": 500, "file_lines": 600}})
    assert (draft["budget_map"], draft["budget_file_lines"], draft["budget_live"]) == ("500", "600", "")
    assert ms.settings_of(draft, [])["context_budget"] == {"map": 500, "file_lines": 600}
    with pytest.raises(ValueError, match="целое"):
        ms.settings_of({**draft, "budget_map": "1.5"}, [])
    app.client.exported = {"kind": "localchat-model-settings", "models": {"llama-swap/coder": {"name": "К"}}}
    target = tmp_path / "models.json"
    app.model_setup.exportTo(target.as_uri())
    wait_until(lambda: not app.bg.busy and target.exists())
    assert json.loads(target.read_text(encoding="utf-8"))["models"] == {"llama-swap/coder": {"name": "К"}}
    assert "записаны в models.json" in app.flashText
    app.model_setup.importFrom(target.as_uri())
    wait_until(lambda: not app.bg.busy and app.client.imported)
    assert app.client.imported[-1]["models"] == {"llama-swap/coder": {"name": "К"}}
    wait_until(lambda: "Загружено: 1" in app.flashText)
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    app.model_setup.importFrom((tmp_path / "broken.json").as_uri())
    assert "Файл не прочитан" in app.flashText


def test_all_the_settings_into_a_file_and_back_after_a_look(app, tmp_path):
    """D46, 13.10: the window adds its own part to the hub's file; a file back shows what it would do, part by part,
    a part can be left out (and the rest looked at again), the password opens the parts behind it, and loading
    reloads the window."""
    transfer = app.transfer_view
    app.settings.setValue("ui/theme", "dark")
    target = tmp_path / "all.json"
    transfer.exportTo(target.as_uri())
    wait_until(lambda: not app.bg.busy and target.exists())
    saved = json.loads(target.read_text(encoding="utf-8"))
    assert saved["window"]["ui/theme"] == "dark" and "похожее на ключи вырезано: 1" in app.flashText
    assert saved["window"]["terminals/open"] == "false" and "quick/geometry" not in saved["window"]  # 25.4: the
    # layout goes, as the window has it, not where the window stood
    saved["window"] = {"ui/theme": "light", "chat/priority": "speed", "chat/model": "nope/x", "ui/sidebarWidth": 380,
                       "projects/chatsHeight": "0", "terminals/height": "450", "terminals/open": "true",
                       "quick/maximized": "maybe"}  # fmt: skip
    target.write_text(json.dumps(saved), encoding="utf-8")

    assert transfer.openFile(target.as_uri()) and transfer.fileName == "all.json"
    wait_until(lambda: not transfer.busy and transfer.parts)
    parts = {p["id"]: p for p in transfer.parts}
    assert list(parts) == ["projects", "mcp", "window"] and app.client.settings_calls[-1] == ("preview", None, "")
    assert parts["mcp"]["locked"] and transfer.needsPassword
    assert "придёт выключенным" in parts["mcp"]["items"][0]["warn"]
    window = {i["what"]: (i["actionText"], i["detail"]) for i in parts["window"]["items"]}
    assert window == {"тема": ("изменится", "светлая"), "подбор модели: что важнее": ("изменится", "скорость"),
                      "модель нового чата": ("пропущено", "такой модели нет в этом хабе"),
                      "ширина боковой панели": ("изменится", "380"),
                      "высота «Чаты проекта»": ("без изменений", "по размеру чатов"),
                      "высота панели терминалов": ("изменится", "450"),
                      "панель терминалов открыта": ("изменится", "да"),
                      "окно во весь экран": ("пропущено", "неизвестное значение «maybe»")}  # fmt: skip
    transfer.toggle("projects")
    wait_until(lambda: not transfer.busy and app.client.settings_calls[-1] == ("preview", ["mcp"], ""))
    assert {p["id"]: (p["chosen"], p["counts"]) for p in transfer.parts}["projects"] == (False, "не загружается")
    transfer.toggle("projects")
    wait_until(lambda: not transfer.busy and app.client.settings_calls[-1][1] == ["mcp", "projects"])
    app.client.set_connections_password("пароль подключений")
    transfer.unlock("не тот")
    wait_until(lambda: not transfer.busy and transfer.error)
    assert "неверный пароль" in transfer.error and transfer.needsPassword
    transfer.unlock("пароль подключений")
    wait_until(lambda: not transfer.busy and not transfer.needsPassword)
    assert app.client.settings_calls[-1] == ("preview", ["mcp", "projects"], "ticket-1")

    finished = []
    transfer.finished.connect(lambda: finished.append(True))
    transfer.apply()
    wait_until(lambda: finished and not app.bg.busy)
    assert app.client.settings_calls[-1] == ("import", ["mcp", "projects"], "ticket-1")
    assert app.settings.value("ui/theme") == "light" and app.priority == "speed"
    assert (app.sidebarWidth, app.terminals.panelHeight, app.terminals.panelOpen) == (380, 450, True)
    assert "Настройки загружены: добавлено 2, изменено 5, пропущено 2" in app.flashText
    assert ("lock", "ticket-1") in app.client.secret_calls and transfer.fileName == "" and not transfer.parts

    (tmp_path / "models.json").write_text(json.dumps({"kind": "localchat-model-settings"}), encoding="utf-8")
    assert not transfer.openFile((tmp_path / "models.json").as_uri()) and "Настройке моделей" in app.flashText


def test_the_cross_the_trays_items_and_code_completion_go_with_the_file(app, tmp_path):
    """The settings' audit (Н58, the window's part): the window's own yes/no settings - the cross hides the window in
    the tray, the tray menu's items, code completion in the editor - did not go to another computer; now they are in
    the file's window part and are loaded like the rest of it, each said «да»/«нет»."""
    transfer = app.transfer_view
    app.setCloseToTray(False)
    app.setTrayItem("gpu", False)
    app.editor.ghost.setEverywhere(False)
    target = tmp_path / "all.json"
    transfer.exportTo(target.as_uri())
    wait_until(lambda: not app.bg.busy and target.exists())
    saved = json.loads(target.read_text(encoding="utf-8"))
    assert {k: saved["window"][k] for k in ("ui/close_to_tray", "tray/gpu", "tray/model", "editor/complete")} == {
        "ui/close_to_tray": "false", "tray/gpu": "false", "tray/model": "true", "editor/complete": "false"}  # fmt: skip

    app.setCloseToTray(True)  # this computer otherwise, then the file loaded
    app.setTrayItem("gpu", True)
    app.editor.ghost.setEverywhere(True)
    saved["window"] = {"ui/close_to_tray": "false", "tray/gpu": "false", "tray/model": "true",
                       "editor/complete": "false", "tray/quiet": "maybe"}  # fmt: skip
    target.write_text(json.dumps(saved), encoding="utf-8")
    assert transfer.openFile(target.as_uri())
    wait_until(lambda: not transfer.busy and transfer.parts)
    window = next(p for p in transfer.parts if p["id"] == "window")
    assert {i["what"]: (i["actionText"], i["detail"]) for i in window["items"]} == {
        "крестик прячет окно в трей": ("изменится", "нет"),
        "в меню трея: «Видеокарта — моделям»": ("изменится", "нет"),
        "в меню трея: загруженная модель": ("без изменений", "да"),
        "в меню трея: тихие часы": ("пропущено", "неизвестное значение «maybe»"),
        "дописывание кода в редакторе": ("изменится", "нет")}  # fmt: skip
    transfer.apply()
    wait_until(lambda: not app.bg.busy and not transfer.parts)
    assert not app.closeToTray and app.trayItems["gpu"] is False and app.trayItems["model"] is True
    assert not app.editor.ghost.everywhere and app.trayItems["quiet"] is True


def test_the_transfer_sheet_says_what_the_file_carries_of_the_window(qapp):
    """«План исправлений мелочей», step О9 (N5): the file's window part grew - the cross and the tray's menu, code
    completion (Н58), the layout (25.4), what a new chat or task starts with - and «Перенос настроек» named only
    «тема окна» of it. Its line says them now."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    def said(root):
        for child in root.childItems():
            text = child.property("text")
            if isinstance(text, str) and text.startswith("Все настройки одним файлом"):
                return text
            if (found := said(child)) is not None:
                return found
        return None

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        sheet = quick.window.findChild(QObject, "settingsTransfer")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened"))
        text = said(sheet.property("contentItem"))
        assert text is not None
        for word in ("тема", "раскладка", "крестик", "трея", "дописывание кода", "для новых чатов"):
            assert word in text, word  # the old code: «тема окна» alone
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_settings_file_with_a_bom_is_read_a_huge_one_is_not_and_a_failed_write_keeps_the_old(app, tmp_path):
    """The settings' audit (Н69): a file saved by PowerShell 5.1 or the old Notepad (UTF-8 with a BOM) was refused
    in English («Unexpected UTF-8 BOM»); a file of any size was read and parsed on the window's thread; the export
    was written over the old copy on the window's thread, and a write that failed half way left it cut short. Now a
    BOM is read, a file over 20 MB is refused unread, and the export is written off the window's thread into a
    «.part» file that takes the old one's place only when whole - a file held by another program stays as it was."""
    transfer = app.transfer_view
    target = tmp_path / "bom.json"
    target.write_bytes(b"\xef\xbb\xbf" + json.dumps(app.client.export_settings()).encode())
    assert transfer.openFile(target.as_uri()) and transfer.fileName == "bom.json"
    wait_until(lambda: not app.bg.busy and transfer.parts)
    transfer.close()

    huge = tmp_path / "huge.json"
    huge.write_bytes(b" " * (21 * 1024 * 1024))
    assert not transfer.openFile(huge.as_uri()) and app.flashText == "Файл больше 20 МБ — это не файл настроек AFO"

    out = tmp_path / "out.json"
    out.write_text("старая копия", encoding="utf-8")
    transfer.exportTo(out.as_uri())
    wait_until(lambda: not app.bg.busy and app.flashText.startswith("Настройки записаны"))
    assert json.loads(out.read_text(encoding="utf-8"))["kind"] == "localchat-settings"
    assert sorted(p.name for p in tmp_path.glob("*.json*")) == ["bom.json", "huge.json", "out.json"]  # no «.part»
    if os.name == "nt":  # held open by another program (an editor): Windows refuses to replace it
        out.write_text("старая копия", encoding="utf-8")
        with open(out, "rb"):
            transfer.exportTo(out.as_uri())
            wait_until(lambda: not app.bg.busy and app.flashError)
        assert "занят другой программой" in app.flashText and out.read_text(encoding="utf-8") == "старая копия"
        assert sorted(p.name for p in tmp_path.glob("*.json*")) == ["bom.json", "huge.json", "out.json"]
    transfer.exportTo((tmp_path / "no such folder" / "x.json").as_uri())
    wait_until(lambda: not app.bg.busy and app.flashError and app.flashText.startswith("Файл не записан"))


def test_the_window_maximized_goes_to_the_file_and_back_as_it_is(qapp, tmp_path):
    """The settings' audit (Н66): «окно во весь экран» was read from app.ini (the state at the last quit) and loaded
    only into app.ini - a maximized window went to the file as «нет», and a file's «да» changed nothing, then the
    quit wrote the real state over it. Now the window's own state goes out and comes in; a window hidden in the tray
    comes maximized when it is shown."""
    from PySide6.QtGui import QWindow

    from app.ui.main import QuickApp

    maximized = QWindow.Visibility.Maximized
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        transfer = app.transfer_view
        quick.window.showMaximized()
        wait_until(lambda: quick.window.visibility() == maximized)
        target = tmp_path / "all.json"
        transfer.exportTo(target.as_uri())
        wait_until(lambda: not app.bg.busy and target.exists())
        saved = json.loads(target.read_text(encoding="utf-8"))
        assert saved["window"]["quick/maximized"] == "true"  # as the window is, not as app.ini had it

        saved["window"] = {"quick/maximized": "false"}
        target.write_text(json.dumps(saved), encoding="utf-8")
        assert transfer.openFile(target.as_uri())
        wait_until(lambda: not app.bg.busy and transfer.parts)
        window = next(p for p in transfer.parts if p["id"] == "window")
        assert [(i["what"], i["actionText"]) for i in window["items"]] == [("окно во весь экран", "изменится")]
        transfer.apply()
        wait_until(lambda: not app.bg.busy and not transfer.parts)
        wait_until(lambda: quick.window.visibility() != maximized)

        quick.quit_app = lambda: None  # (a hidden window with no tray quits AFO)
        app.set_tray(True)  # the offscreen platform has no tray: as on the desktop
        quick.window.hide()  # in the tray: it comes maximized when shown
        saved["window"] = {"quick/maximized": "true"}
        target.write_text(json.dumps(saved), encoding="utf-8")
        assert transfer.openFile(target.as_uri())
        wait_until(lambda: not app.bg.busy and transfer.parts)
        transfer.apply()
        wait_until(lambda: not app.bg.busy and not transfer.parts)
        assert not quick.window.isVisible() and quick.maximized()  # shown maximized (show_window; offscreen Qt
        # draws a shown window normal whatever its state, so that step is Windows' own)
        quick.close()  # quit from the tray: the state to come is kept, not «not maximized» of a hidden window
        assert quick.settings.value("quick/maximized") in (True, "true")
    finally:
        quick.close()


def test_a_late_answer_about_one_file_never_lands_on_the_next(app, tmp_path):
    """The settings' audit (Н64, «рядом» Р3, Р5): file A's look was slow, the sheet closed, file B opened - A's look
    came last and its lines were shown while «Загрузить выбранное» sent B; a password's ticket that came after the
    sheet closed stayed open ten minutes; an import that ended after B was opened closed B's sheet. Now each answer
    belongs to the file it was asked for: a late one is dropped (a late ticket is locked at once), and a late import
    still says what it loaded and reloads the window, but leaves the file open now alone."""
    import threading

    transfer, client = app.transfer_view, app.client
    files = {}
    for name, folder in (("A", r"C:\a"), ("B", r"C:\b")):
        files[name] = tmp_path / f"{name}.json"
        data = {"kind": "localchat-settings", "version": 1, "exported_at": name, "projects": [{"path": folder}]}
        files[name].write_text(json.dumps(data), encoding="utf-8")
    held = threading.Event()
    look, unlock, load = client.preview_settings, client.unlock_connections, client.import_settings

    def slow_look(data, parts, ticket=""):
        if data.get("exported_at") == "A":
            held.wait(5)
        return look(data, parts, ticket)

    client.preview_settings = slow_look
    assert transfer.openFile(files["A"].as_uri())
    transfer.close()  # the sheet closed while A's look is on its way
    assert transfer.openFile(files["B"].as_uri())
    wait_until(lambda: transfer.parts)
    held.set()
    wait_until(lambda: not app.bg.busy)
    projects = next(p for p in transfer.parts if p["id"] == "projects")
    assert [i["what"] for i in projects["items"]] == [r"C:\b"] and transfer.fileName == "B.json"

    held.clear()  # a ticket asked for, the sheet closed before it came: locked at once
    client.set_connections_password("пароль подключений")
    client.unlock_connections = lambda password: (held.wait(5), unlock(password))[1]
    transfer.unlock("пароль подключений")
    transfer.close()
    held.set()
    wait_until(lambda: not app.bg.busy and ("lock", "ticket-1") in client.secret_calls)

    held.clear()  # an import on its way, another file opened meanwhile: that file stays
    client.preview_settings = look
    client.import_settings = lambda data, parts, ticket="": (held.wait(5), load(data, parts, ticket))[1]
    assert transfer.openFile(files["A"].as_uri())
    wait_until(lambda: not app.bg.busy and transfer.parts)
    finished = []
    transfer.finished.connect(lambda: finished.append(True))
    transfer.apply()
    assert transfer.openFile(files["B"].as_uri())
    held.set()
    wait_until(lambda: not app.bg.busy and app.flashText.startswith("Настройки загружены"))
    assert transfer.fileName == "B.json" and transfer.parts and finished == []


def test_a_task_paused_before_the_hub_restarted_is_shown_paused(app):
    """The agents' audit, #8, the window's part: which tasks are paused the window knew from the events it had heard
    and from a task it had opened - after a restart of the hub, or of the window, a paused task in the list read
    «идёт». The hub's list says it now."""
    app.client.run_list = [{**AUTO_RUN, "paused": 1}, {**AUTO_RUN, "id": "auto2"}]
    app.autonomy_view.load()
    wait_until(lambda: len(app.autonomy_view.tasks) == 2)
    assert [(t["id"], t["status"]) for t in app.autonomy_view.tasks] == [("auto1", "paused"), ("auto2", "running")]


def test_the_agent_modes_rows():
    from app.ui import autonomy as au

    rows_ = au.task_rows([AUTO_RUN, {**AUTO_RUN, "id": "old", "status": "done", "shown_status": "done",
                                     "report": {"goal_met": True}}, RUN], "auto1", {"auto1"})  # fmt: skip
    assert [(r["id"], r["status"], r["section"], r["selected"]) for r in rows_] == [
        ("auto1", "paused", "Идут", True),
        ("old", "done", "Готовы", False),
    ]  # an ordinary run: not a task here
    assert rows_[1]["goalMet"] and rows_[0]["statusLabel"] == "пауза"
    steps = au.step_rows(AUTO_PLAN["plans"][0])
    assert (steps[0]["label"], steps[0]["icon"], steps[1]["label"]) == ("готово", "check", "идёт · попыток 1")
    # 25.1: what a step changed by the hub's diff, and what of it breaks the condition «готово»
    assert (steps[0]["files"], steps[1]["files"], steps[1]["mismatch"]) == ("изменено: README.md (+1 −0)", "", "")
    assert steps[0]["mismatch"] == "условие «не трогать: README.md» — изменён README.md"
    assert au.files_text([]) == "файлы не менялись" and au.files_text(None) == ""
    many = [{"path": f"f{i}.txt", "status": "added", "added": 2, "removed": 0} for i in range(12)]
    assert au.files_text(many).endswith("f9.txt (+2 −0) и ещё 2")
    said = au.report_rows({"summary": "ok", "goal_met": False, "files": ["a.py"], "changed": ["README.md"],
                           "unlisted": ["README.md"], "unchanged": ["a.py"], "broken": ["условие …"]})  # fmt: skip
    assert (said["changed"], said["unlisted"], said["unchanged"], said["broken"]) == (
        ["README.md"], ["README.md"], ["a.py"], ["условие …"])  # fmt: skip
    assert au.report_rows({"summary": "ok", "goal_met": True})["unlisted"] == []  # a report from before 25.1
    text = au.plan_text(AUTO_PLAN["plans"][0])
    assert text == "Прочитать — файл прочитан\nПосчитать — дважды"
    assert au.steps_from_text("1. Прочитать — файл прочитан\n\n2) Посчитать") == [
        {"title": "Прочитать", "check": "файл прочитан"},
        {"title": "Посчитать", "check": ""},
    ]
    assert au.report_rows({"summary": "ok", "goal_met": False, "not_done": ["x"]})["verdict"] == "Цель не достигнута"
    good = au.goal_body({**au.BLANK, "goal": " Сделать ", "model_id": "m", "budget_usd": "0,5"})
    assert good["goal"] == "Сделать" and good["budget_usd"] == 0.5 and good["max_steps"] == 100
    for change, said in (
        ({"goal": " "}, "Напишите цель"),
        ({"model_id": ""}, "Выберите модель"),
        ({"max_steps": "много"}, "Шагов: нужно целое"),
        ({"budget_usd": "x"}, "Бюджет"),
    ):
        with pytest.raises(ValueError, match=said):
            au.goal_body({**au.BLANK, "goal": "x", "model_id": "m", **change})


def test_the_agent_mode_in_the_window(qapp):
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.run_list = [dict(AUTO_RUN), dict(RUN)]
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.autonomy_view.tasks)
        view = app.autonomy_view
        app.setMode("agent")
        view.newTask()
        for _ in range(10):
            QApplication.processEvents()
        assert quick.window.findChild(QObject, "agentForm").property("visible")
        assert view.draft["model_id"] == app.modelId  # no executor role: the chat's model
        view.applyTemplate("tests")
        assert view.draft["done_when"].startswith("все тесты проходят")
        view.setField("goal", "Починить тесты в LocalChat")
        view.setField("autonomy", "each_step")
        view.start()
        wait_until(lambda: not app.bg.busy and view.selectedId == "auto2")
        started = client.auto_calls[0]
        assert started[0] == "start" and started[1]["goal"] == "Починить тесты в LocalChat"
        assert started[1]["autonomy"] == "each_step" and started[1]["max_minutes"] == 60

        view.select("auto1")
        wait_until(lambda: not app.bg.busy and view.task.get("planVersion") == 2)
        task = view.task
        assert (task["progress"], task["planReason"], task["question"]["question"]) == (
            "1 из 2",
            "сбивался",
            "Считать пустые?",
        )
        # a run's error in plain words above its technical text (2026-10-28: an 8K model's context ran out)
        run = next(r for r in view._runs if r["id"] == "auto1")
        run["detail"] = "llama-swap: HTTP 400: request (15961 tokens) exceeds the available context size (8192 tokens)"
        assert view.task["detailPlain"].startswith("Разговор не помещается в модель — ")
        assert "Запуск в llama-swap → Контекст" in view.task["detailPlain"]
        run["detail"] = ""
        assert view.task["detailPlain"] == ""
        assert quick.window.findChild(QObject, "agentQuestion").property("visible")
        mismatch = item_named(quick.window.findChild(QObject, "agentSteps"), "agentStepMismatch")  # 25.1: step 1's
        assert mismatch.property("visible") and "не трогать: README.md" in mismatch.property("text")
        view.answer("q1", "  нет  ")
        view.pause()
        view.editPlan("Только посчитать — дважды", "быстрее")
        wait_until(lambda: not app.bg.busy and len(client.auto_calls) == 4)
        expected = [
            ("answer", "auto1", "q1", "нет"),
            ("pause", "auto1"),
            ("plan", "auto1", [{"title": "Только посчитать", "check": "дважды"}], "быстрее"),
        ]
        assert sorted(client.auto_calls[1:], key=str) == sorted(expected, key=str)  # in the background: any order
        # its approval comes as the card over the Agent view (D38)
        send(app, "approval.requested", {"approval": {**APPROVAL, "id": "ap7", "conversation_id": "auto1",
                                                      "tool": "set_plan", "input": {"version": 2}}})  # fmt: skip
        assert app.approvals.card.get("title") == "Утвердить план (версия 2)" and app.approvals.cardCount == 1
        app.approvals.openChat("auto1")  # the shield's list: a task opens in the Agent mode
        assert app.mode == "agent" and view.selectedId == "auto1"
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_agents_screen_scrolls_to_its_bottom_under_the_approval_card(qapp):
    """Portion 8, step 6 (found going through every switch of the window, 2026-11-17): while the approval card is
    over the Agent view, its column sits below the card's room (reserveTop), but the content's height did not count
    that room - the bottom of a task's screen could not be scrolled into view. Now it is in reach, card or no card."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.run_list = [dict(AUTO_RUN), dict(RUN)]
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.autonomy_view.tasks)
        app.setMode("agent")
        app.autonomy_view.select("auto1")
        wait_until(lambda: not app.bg.busy and app.autonomy_view.task.get("planVersion") == 2)
        flick = quick.window.findChild(QObject, "agentFlick")
        column = quick.window.findChild(QObject, "agentColumn")
        banner = quick.window.findChild(QObject, "approvalBanner")

        def bottom_in_reach() -> bool:
            for _ in range(10):
                QApplication.processEvents()
            return flick.property("contentHeight") >= column.property("y") + column.property("height") + 24

        assert bottom_in_reach() and not banner.property("visible")
        send(app, "approval.requested", {"approval": {**APPROVAL, "id": "ap8", "conversation_id": "auto1",
                                                      "tool": "set_plan", "input": {"version": 2}}})  # fmt: skip
        wait_until(lambda: banner.property("opacity") == 1)
        assert column.property("y") > 24 + 40  # below the card
        assert bottom_in_reach()
        flick.setProperty("contentY", max(0.0, flick.property("contentHeight") - flick.property("height")))
        QApplication.processEvents()
        bottom = column.property("y") + column.property("height") - flick.property("contentY")
        assert bottom <= flick.property("height")  # scrolled to the end: the column's last line in sight
    finally:
        quick.close()


def test_the_agents_memory_in_the_window(qapp):
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui import memory_view
    from app.ui.main import QuickApp

    rows_ = memory_view.fact_rows(FakeClient().fact_list)
    assert rows_[0]["meta"].startswith("отчёты · агент · ") and rows_[1]["meta"].startswith("вы · ")
    assert memory_view.skill_rows(FakeClient().skill_list)[0]["steps"] == "1. Прочитать" + chr(10) + "2. Посчитать"
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        sheet = quick.window.findChild(QObject, "memorySheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and len(app.memory_view.facts) == 2)
        app.memory_view.search("почта")
        wait_until(lambda: not app.bg.busy and len(app.memory_view.facts) == 1)
        app.memory_view.setFlag(2, "personal", False)
        app.memory_view.saveFact(2, "  Почта: ivan@mail.ru ")
        app.memory_view.deleteFact(1)
        app.memory_view.addFact("Сервер — на 8000", "", False)
        app.memory_view.keepSkill("auto1", "Подсчёт строк")
        wait_until(lambda: not app.bg.busy and len(client.memory_calls) == 5)
        assert sorted(client.memory_calls, key=str) == sorted([
            ("change", 2, {"personal": False}), ("change", 2, {"text": "Почта: ivan@mail.ru"}), ("delete", 1),
            ("add", "Сервер — на 8000", False), ("skill", "auto1", "Подсчёт строк")], key=str)  # fmt: skip
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_fact_typed_stays_until_the_hub_has_kept_it(qapp):
    """«План исправлений мелочей», step О9 (N5): «Запомнить» emptied its field at once - a fact the hub refused went
    with its words - and it was on with nothing typed. Now it is off till something is typed, Enter in an empty field
    does nothing, and the field empties only once the hub has kept that fact (another one typed meanwhile stays)."""
    import threading

    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        keeps = client.add_fact
        client.add_fact = lambda text, about="", personal=False: (_ for _ in ()).throw(HubError("база занята"))
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        sheet = quick.window.findChild(QObject, "memorySheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy)
        field = quick.window.findChild(QObject, "memoryNewFact")
        button = quick.window.findChild(QObject, "memoryAdd")
        assert not button.property("enabled")  # the old code: on with nothing typed
        click(quick.window, field)
        typed(quick.window, [Qt.Key.Key_Space, Qt.Key.Key_Return])  # a space is nothing to keep
        assert not button.property("enabled") and not app.bg.busy and client.memory_calls == []

        field.setProperty("text", "Сервер — на 8000")
        assert button.property("enabled")
        click(quick.window, button)
        wait_until(lambda: not app.bg.busy and app.flashError)
        assert app.flashText == "Не запомнено: база занята"
        assert field.property("text") == "Сервер — на 8000"  # the old code: emptied, the words gone

        let_go = threading.Event()

        def slow(text, about="", personal=False):
            let_go.wait(10)
            return keeps(text, about, personal)

        client.add_fact = slow
        click(quick.window, button)
        field.setProperty("text", "Отчёты — в D:\\Отчёты")  # another fact typed while the first is on its way
        let_go.set()
        wait_until(lambda: not app.bg.busy and client.memory_calls)
        assert client.memory_calls == [("add", "Сервер — на 8000", False)]
        assert field.property("text") == "Отчёты — в D:\\Отчёты"
        click(quick.window, field)
        typed(quick.window, [Qt.Key.Key_Return])  # Enter keeps it; kept, the field empties
        wait_until(lambda: not app.bg.busy and len(client.memory_calls) == 2)
        QApplication.processEvents()
        assert client.memory_calls[1] == ("add", "Отчёты — в D:\\Отчёты", False) and field.property("text") == ""
        assert quick.warnings == []
    finally:
        quick.close()


def test_folders_and_sites_for_the_agent_in_the_window(qapp, tmp_path):
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.autonomy_view
        sheet = quick.window.findChild(QObject, "agentAccessSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and view.accessFolders)
        assert view.domainsText == "pypi.org"
        view.addFolder(tmp_path.as_uri())
        wait_until(lambda: not app.bg.busy and len(view.accessFolders) == 2)
        view.setFolderWrite(view.accessFolders[-1]["path"], True)  # the path as the hub keeps it
        wait_until(lambda: not app.bg.busy and view.accessFolders[-1]["write"])
        view.setDomains("pypi.org, api.example.com\n docs.python.org")
        view.resetDomains()
        wait_until(lambda: not app.bg.busy and len(client.access_calls) == 4)
        assert client.access_calls[0]["folders"][-1] == {"path": tmp_path.as_posix(), "write": False}
        assert {"domains": ["pypi.org", "api.example.com", "docs.python.org"]} in client.access_calls
        assert client.access_calls[-1] == {"domains": ["docs.python.org", "pypi.org"]}
        # the cloud (D46): a folder a cloud model may read, the windows of programs - both off until turned on
        assert not view.screenCloud and not view.accessFolders[-1].get("cloud")
        view.setFolderCloud(view.accessFolders[-1]["path"], True)
        wait_until(lambda: not app.bg.busy and view.accessFolders[-1].get("cloud"))
        assert view.accessFolders[-1]["write"]  # the folder's writing kept
        switch = quick.window.findChild(QObject, "accessScreenCloud")
        switch.toggle()
        QMetaObject.invokeMethod(switch, "toggled")
        wait_until(lambda: not app.bg.busy and view.screenCloud)
        assert client.access_calls[-1] == {"screen_cloud": True}
        view.newTask()
        view.setFlag("network", True)
        view.setField("goal", "Скачать курс валют")
        view.start()
        wait_until(lambda: not app.bg.busy and client.auto_calls)
        assert client.auto_calls[0][1]["network"] is True
        # the windows are the task's (22.3): a new task starts with the switch; the task may say otherwise
        app.setMode("agent")
        view.newTask()
        wait_until(lambda: not app.bg.busy and view.draft["screenCloud"] is True)
        assert quick.window.findChild(QObject, "agentScreenCloud") is not None
        view.setFlag("screen_cloud", False)
        assert view.draft["screenCloud"] is False
        view.setField("goal", "Прочитать заметки")
        view.start()
        wait_until(lambda: not app.bg.busy and len(client.auto_calls) == 2)
        assert client.auto_calls[1][1]["screen_cloud"] is False
        assert client.auto_calls[0][1]["screen_cloud"] is None  # not said: the switch, as the hub has it
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


class SlowAccess(FakeClient):
    """«Папки и сайты для агента» of a hub that may not answer a read (`down`), may hold a change until `held` is set,
    may refuse the sites, and keeps a folder's path as the real hub does - with Windows' backslashes."""

    def __init__(self, folder: str):
        super().__init__()
        self.access = {"folders": [{"path": folder, "write": False}], "domains": ["pypi.org"],
                       "default_domains": ["pypi.org"], "screen_cloud": False}  # fmt: skip
        self.down = False
        self.held = None  # a threading.Event: a change waits for it
        self.refuse = ""  # the hub's refusal of a list of sites

    def agent_access(self):
        if self.down:
            raise HubError("хаб не отвечает (ConnectError)")
        return super().agent_access()

    def set_agent_access(self, **changes):
        if self.held is not None:
            self.held.wait(5)
        if "domains" in changes and self.refuse:
            raise HubError(self.refuse)
        if "folders" in changes:
            changes = {"folders": [{**f, "path": os.path.normpath(f["path"])} for f in changes["folders"]]}
        return super().set_agent_access(**changes)


def test_the_agents_folders_change_only_once_read_and_one_at_a_time(qapp, tmp_path):
    """The settings' audit (Н5, Н40, «рядом» 7): the window sent the whole list from its own copy. Opened while the
    hub had not answered, «Добавить папку…» replaced the saved folders with one, «Сохранить сайты» with none; two
    quick changes - the second was built before the answer to the first and undid it; a folder chosen again came as
    D:/Docs against the hub's D:\\Docs - a second entry; the hub's «agent.access» was not heard. Now nothing changes
    until the hub's list is read (the sheet says so), changes go one at a time on the hub's latest answer, a folder
    already there is not sent again, «agent.access» reads the list again, «Список сайтов сохранён» comes with the
    hub's answer, not before, and the sheet says «Сохраняю…» meanwhile."""
    import threading

    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        kept = tmp_path / "kept"
        kept.mkdir()
        client = SlowAccess(str(kept))
        client.down = True
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.autonomy_view
        sheet = quick.window.findChild(QObject, "agentAccessSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy)
        view.addFolder((tmp_path / "new").as_uri())  # not read: nothing changes, and the sheet says why
        view.setDomains("")
        wait_until(lambda: not app.bg.busy)
        assert client.access_calls == [] and app.flashText != "Список сайтов сохранён"
        assert not view.accessLoaded and view.accessNote.startswith("Хаб не ответил — папки и сайты не прочитаны")
        assert quick.window.findChild(QObject, "accessNotRead").property("visible")
        assert not quick.window.findChild(QObject, "accessAddFolder").property("enabled")

        client.down = False
        send(app, "agent.access", {})  # the hub says its list changed: read again
        wait_until(lambda: view.accessLoaded and view.accessFolders)
        assert view.accessNote == "" and quick.window.findChild(QObject, "accessAddFolder").property("enabled")
        view.addFolder(kept.as_uri())  # the same folder, as the dialog gives it: not a second entry
        wait_until(lambda: not app.bg.busy)
        assert client.access_calls == [] and len(view.accessFolders) == 1

        client.held = threading.Event()  # two quick changes: the second on the hub's answer to the first
        path = view.accessFolders[0]["path"]
        view.setFolderWrite(path, True)
        view.setFolderCloud(path, True)
        assert view.accessBusy
        client.held.set()
        wait_until(lambda: not app.bg.busy and not view.accessBusy and len(client.access_calls) == 2)
        assert client.access["folders"] == [{"path": str(kept), "write": True, "cloud": True}]

        client.held = threading.Event()  # the sites: said saved when the hub has them
        view.setDomains("pypi.org, docs.python.org")
        assert app.flashText != "Список сайтов сохранён" and view.accessBusy
        client.held.set()
        wait_until(lambda: not app.bg.busy and not view.accessBusy)
        assert app.flashText == "Список сайтов сохранён" and client.access["domains"] == ["pypi.org", "docs.python.org"]
        client.held, client.refuse = None, "«пример.рф» — не адрес сайта"
        view.setDomains("пример.рф")
        wait_until(lambda: not app.bg.busy and app.flashError)
        assert app.flashText == "Не сохранено: «пример.рф» — не адрес сайта"
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_sites_typed_stay_while_the_agent_works(qapp):
    """The settings' audit (Н36, the sites): the list of sites was redrawn from the hub's copy on every start and end
    of any agent's task - what was being typed snapped back. Now only a change of the list itself redraws it, and not
    over what is being typed; «Сохранить сайты» shows the list as the hub keeps it."""
    from PySide6.QtCore import Q_ARG, QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.autonomy_view
        sheet = quick.window.findChild(QObject, "agentAccessSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and view.accessFolders)
        area = quick.window.findChild(QObject, "accessDomains")
        assert area.property("text") == "pypi.org"
        QMetaObject.invokeMethod(area, "insert", Q_ARG(int, 0), Q_ARG(str, "api.x.example\n"))
        send(app, "run.started", {"run": dict(RUN)})  # any task starts: the hub's lists are read again
        send(app, "run.finished", {"run": dict(RUN)})
        wait_until(lambda: not app.bg.busy)
        for _ in range(10):
            QApplication.processEvents()
        assert area.property("text") == "api.x.example\npypi.org"
        client.access = {**client.access, "folders": []}  # another window took a folder away: the list follows
        send(app, "agent.access", {})
        wait_until(lambda: not app.bg.busy and view.accessFolders == [])
        assert area.property("text") == "api.x.example\npypi.org"  # what is typed stays
        view.setDomains(area.property("text"))
        wait_until(lambda: not app.bg.busy and client.access["domains"] == ["api.x.example", "pypi.org"])
        assert area.property("text") == "api.x.example\npypi.org"
        assert quick.warnings == []
    finally:
        quick.close()


def test_outside_mcp_servers_in_connections(qapp):
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp
    from app.ui.mcp_view import env_lines, server_rows

    assert env_lines("TOKEN=a=b; OWNER = Анна;\n X=1 ") == "TOKEN=a=b\nOWNER = Анна\nX=1"
    # ВО51: a server that was ready and is gone or silent - the hub's new state has its word, and why stays beside it
    lost = server_rows({"servers": [{"name": "notes", "state": "unresponsive", "detail": "no answer in 20 s"}]}, set())
    assert (lost[0]["status"], lost[0]["detail"]) == ("не отвечает", "no answer in 20 s")
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        mcp = app.mcp_view
        sheet = quick.window.findChild(QObject, "connectionsSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and mcp.servers)
        assert mcp.servers[0]["status"] == "ошибка" and mcp.servers[0]["detail"] == "FileNotFoundError: nope"
        mcp.add("notes", "python server.py", "OWNER=Анна")  # locked: the hub refuses, the sheet asks the password
        wait_until(lambda: not mcp.busy and mcp.error)
        assert client.mcp_calls == []
        app.connections.createPassword("секрет-1", "секрет-1")
        wait_until(lambda: app.connections.state == "open")
        mcp.add(" notes ", " python server.py ", "OWNER=Анна; TOKEN=x")
        wait_until(lambda: not mcp.busy and len(mcp.servers) == 2)
        assert client.mcp_calls[0] == ("add", "notes", "python server.py", "OWNER=Анна\nTOKEN=x")
        notes = next(s for s in mcp.servers if s["name"] == "notes")
        assert notes["opened"] and notes["status"] == "работает · инструментов: 2" and notes["env"] == "OWNER, TOKEN"
        assert notes["tools"][0] == {"tool": "list_notes", "description": "Заметки.", "cls": "read",
                                     "clsText": "только читает", "changed": False}  # fmt: skip
        mcp.setClass("notes", "wipe_notes", "write")
        wait_until(lambda: not mcp.busy and next(s for s in mcp.servers if s["name"] == "notes")["tools"][1]["changed"])
        mcp.setClass("notes", "wipe_notes", "nonsense")  # not a class: nothing sent
        mcp.setEnabled("notes", False)
        notes = lambda: next(s for s in mcp.servers if s["name"] == "notes")  # noqa: E731
        wait_until(lambda: not mcp.busy and notes()["status"] == "выключен")
        mcp.restart("broken")
        mcp.remove("notes")
        assert app.question["title"] == "Удалить сервер MCP «notes»?"
        app.answer(True)
        wait_until(lambda: not mcp.busy and len(mcp.servers) == 1)
        assert [c[0] for c in client.mcp_calls] == ["add", "class", "set", "restart", "delete"]
        assert quick.window.findChild(QObject, "mcpSection") is not None
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_agent_at_the_desktop_frame_and_stop(qapp):
    from PySide6.QtCore import QObject

    from app.ui.computer_view import logical_rect
    from app.ui.main import QuickApp

    screens = [(0, 0, 1280, 720, 1.5), (1920, 0, 1920, 1080, 1.0)]  # a 150% laptop, a 100% monitor to its right
    assert logical_rect(300, 150, 600, 450, screens) == [200, 100, 400, 300]
    assert logical_rect(2000, 100, 800, 600, screens) == [2000, 100, 800, 600]
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.computer_view
        frame = quick.window.findChild(QObject, "agentFrame")
        bar = quick.window.findChild(QObject, "agentBar")
        assert frame is not None and bar is not None and not frame.property("visible")
        places = {42: (100, 120, 360, 420)}
        view.place = lambda hwnd: places.get(hwnd)  # where the window is now (the real one asks Windows)
        window = {"id": 42, "title": "Тестовое окно агента", "rect": [100, 120, 360, 420]}
        control = {"run_id": "r1", "window": window, "program": "Python (тест)", "action": "type"}
        app.on_event({"type": "computer.control", "payload": control})
        assert view.active and view.text == "Агент управляет компьютером · Python (тест)"
        wait_until(lambda: frame.property("visible") and bar.property("visible"))
        start = frame.property("x")
        places[42] = (400, 120, 500, 420)  # the person moves and widens the window between the agent's steps
        wait_until(lambda: frame.property("x") != start)  # the frame follows by itself, no new step needed
        assert view.frame[2] > 360 / 2  # wider too
        del places[42]  # minimized (or gone): no frame around nothing; the bar and «Стоп» stay
        wait_until(lambda: not frame.property("visible") and bar.property("visible"))
        places[42] = (100, 120, 360, 420)
        wait_until(lambda: frame.property("visible"))
        assert quick.notifier.stop_shown
        view.stop()
        wait_until(lambda: ("cancel_run", "r1") in client.log)
        assert app.flashText.startswith("Агент остановлен")
        app.on_event({"type": "computer.released", "payload": {"run_id": "r1"}})
        assert not view.active and not quick.notifier.stop_shown
        wait_until(lambda: not frame.property("visible"))
        app.on_event({"type": "computer.paused", "payload": {"run_id": "r1", "why": "person"}})
        assert app.flashText.startswith("Агент ждёт")
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_schedules_in_the_window(qapp, tmp_path):
    from datetime import datetime

    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp
    from app.ui.schedule_view import trigger_text, when_text

    assert trigger_text({"kind": "time", "every": "weekdays", "at": "09:00", "days": [1, 5]}) == "по пн, пт в 09:00"
    assert trigger_text({"kind": "telegram", "contains": ""}) == "любое сообщение боту"
    now = datetime(2026, 10, 28, 12, 0)
    assert when_text({"enabled": True, "next_at": "2026-10-29T09:00"}, now) == "завтра в 09:00"
    assert when_text({"enabled": True, "waiting_until": "2026-10-29T08:00"}, now) == "ждёт конца тихих часов (08:00)"
    assert when_text({"enabled": True, "next_at": None}, now) == "ждёт события"
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.setMode("agent")
        view, schedules = app.autonomy_view, app.schedules_view
        view.newTask()
        view.setField("goal", "Разобрать новые счета")
        assert quick.window.findChild(QObject, "schedulePanel") is not None
        schedules.setField("when", "event")
        schedules.create()
        assert schedules.error == "Выберите папку, в которой ждать новые файлы"
        schedules.setField("folder", str(tmp_path))
        schedules.setField("pattern", "*.pdf")
        schedules.setComputer(True)
        schedules.create()
        wait_until(lambda: not app.bg.busy and schedules.items)
        _kind, body = client.schedule_calls[0]
        assert body["trigger"] == {"kind": "file", "folder": str(tmp_path), "pattern": "*.pdf"}
        assert body["computer"] is True and body["goal"]["goal"] == "Разобрать новые счета"
        assert app.flashText.startswith("Запланировано: новый файл *.pdf в ")
        assert schedules.draft["when"] == "now"  # the form is back to «now»
        schedules.setField("when", "time")
        schedules.setField("every", "weekdays")
        schedules.toggleDay(1)  # Monday off
        schedules.toggleDay(6)  # Saturday on
        schedules.setField("at", "7:45")
        schedules.create()
        wait_until(lambda: not app.bg.busy and len(schedules.items) == 2)
        assert client.schedule_calls[1][1]["trigger"] == {"kind": "time", "every": "weekdays", "at": "7:45",
                                                          "days": [2, 3, 4, 5, 6]}  # fmt: skip
        row = schedules.items[0]
        assert row["trigger"].startswith("новый файл *.pdf") and row["computer"] is True
        schedules.setEnabled("s1", False)
        wait_until(lambda: not app.bg.busy and not schedules.items[0]["enabled"])
        assert schedules.items[0]["when"] == "выключено"
        schedules.runNow("s2")
        wait_until(lambda: ("run", "s2") in client.schedule_calls)
        schedules.remove("s1")
        assert app.question["title"] == "Удалить расписание «Разобрать новые счета»?"
        app.answer(True)
        wait_until(lambda: not app.bg.busy and len(schedules.items) == 1)
        schedules.setQuiet(True, "полночь", "08:00")
        wait_until(lambda: not app.bg.busy and app.flashError)
        schedules.setQuiet(False, "22:00", "07:00")
        wait_until(lambda: not app.bg.busy and schedules.quiet["enabled"] is False)
        assert schedules.quietText.startswith("Тихих часов нет")
        notifier = quick.notifier  # the quiet hours: notices wait for the morning
        notifier.quiet = lambda: True
        notifier._active = lambda: False
        assert notifier.notify("Агент спрашивает", "Какой счёт?") is False and notifier.held
        notifier.quiet = lambda: False
        notifier.flush()
        assert notifier.shown[-1] == ("Агент спрашивает", "Какой счёт?") and notifier.held == []
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_refused_quiet_hour_does_not_hold_the_rest(qapp):
    """The settings' audit (Н35, Н36 - the quiet hours): «abc» in «с» was refused and stayed in the field, and every
    later change - the other field, «вкл/выкл» - sent it again and was refused with the words about «с»; and a
    schedule's event redrew the fields over what was being typed. Now «вкл/выкл» sends the saved times, a refusal puts
    the saved time back into the field, and only a change of the quiet hours themselves redraws the fields."""
    from PySide6.QtCore import Q_ARG, QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        schedules = app.schedules_view
        sheet = quick.window.findChild(QObject, "settingsAgent")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and schedules.quiet.get("from"))
        start = quick.window.findChild(QObject, "quietFrom")
        assert start.property("text") == "23:00"

        def typed(text: str) -> None:  # as typing does: the field's binding stays
            QMetaObject.invokeMethod(start, "remove", Q_ARG(int, 0), Q_ARG(int, len(start.property("text"))))
            QMetaObject.invokeMethod(start, "insert", Q_ARG(int, 0), Q_ARG(str, text))

        typed("22:3")
        send(app, "schedule.started", {"schedule": {"title": "Счета"}})  # a schedule fires meanwhile
        wait_until(lambda: not app.bg.busy)
        for _ in range(10):
            QApplication.processEvents()
        assert start.property("text") == "22:3"  # what is being typed stays
        typed("abc")
        QMetaObject.invokeMethod(start, "editingFinished")  # the field left: refused
        wait_until(lambda: not app.bg.busy and app.flashError)
        wait_until(lambda: start.property("text") == "23:00")  # the saved time is back in the field
        typed("abc")
        switch = quick.window.findChild(QObject, "quietEnabled")
        QMetaObject.invokeMethod(switch, "picked", Q_ARG(str, "off"))  # «выкл»: the saved times go, not «abc»
        wait_until(lambda: not app.bg.busy and schedules.quiet["enabled"] is False)
        assert client.quiet == {"enabled": False, "from": "23:00", "to": "08:00"}
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_agents_mailbox_in_the_window(qapp):
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.approvals import approval_rows
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        mail = app.mail_view
        sheet = quick.window.findChild(QObject, "connectionsSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened"))
        assert quick.window.findChild(QObject, "mailSection") is not None and not mail.connected
        assert mail.knownProvider("anna@ya.ru") and not mail.knownProvider("anna@example.org")
        mail.save("anna@ya.ru", "app-pass", "", "", "", "")  # locked: refused
        wait_until(lambda: not mail.busy and mail.note)
        assert not mail.noteOk and client.mail_calls == []
        app.connections.createPassword("секрет-1", "секрет-1")
        wait_until(lambda: app.connections.state == "open")
        mail.save(" anna@ya.ru ", "app-pass", "", "", "", "")
        wait_until(lambda: not app.bg.busy and mail.connected)
        assert client.mail_calls[0] == ("set", {"address": "anna@ya.ru", "password": "app-pass"})
        assert mail.servers == "IMAP imap.yandex.ru:993 · SMTP smtp.yandex.ru:465"
        mail.check()
        wait_until(lambda: not mail.busy and mail.note.startswith("почта работает"))
        mail.remove()
        assert app.question["title"] == "Отключить почту?"
        app.answer(True)
        wait_until(lambda: not app.bg.busy and not mail.connected)
        schedules = app.schedules_view  # a new letter as the start of a task
        app.setMode("agent")
        app.autonomy_view.newTask()
        app.autonomy_view.setField("goal", "Разобрать счёт из письма")
        schedules.setField("when", "event")
        schedules.setField("event", "mail")
        schedules.setField("words", "счёт")
        schedules.create()
        wait_until(lambda: not app.bg.busy and schedules.items)
        assert client.schedule_calls[-1][1]["trigger"] == {"kind": "mail", "words": "счёт"}
        assert schedules.items[0]["trigger"] == "новое письмо со словами «счёт»"
        letter = {
            "id": "a1",
            "tool": "mail_send",
            "kind": "network",
            "network": True,
            "class": "",
            "input": {"to": ["buh@example.org"], "subject": "Re: Счёт"},
            "preview": {"kind": "text", "text": "Кому: buh@example.org", "note": "письмо от anna@ya.ru"},
        }
        row = approval_rows([letter], projects={}, chats={})[0]
        assert row["title"] == "Отправить письмо: Re: Счёт" and row["alwaysAsk"] == "send"
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_agents_api_keys_in_the_window(qapp):
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        keys = app.agent_keys
        sheet = quick.window.findChild(QObject, "connectionsSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened"))
        assert quick.window.findChild(QObject, "keysSection") is not None
        keys.save("weather", "api.weather.example", "X-Api-Key", "", "w-1")  # locked: refused
        wait_until(lambda: not app.bg.busy and keys.error)
        app.connections.createPassword("секрет-1", "секрет-1")
        wait_until(lambda: app.connections.state == "open")
        keys.save(" Weather ", "", "", "", "")
        assert keys.error.startswith("Нужны имя ключа и сайт")
        keys.save(" Weather ", " api.weather.example ", "", "Bearer ", " w-1 ")
        wait_until(lambda: not app.bg.busy and keys.items)
        assert client.key_calls == [("weather", {"host": "api.weather.example", "header": "Authorization",
                                                 "prefix": "Bearer ", "value": "w-1"})]  # fmt: skip
        assert keys.items[0]["note"] == "Authorization: Bearer …" and "w-1" not in str(keys.items)
        keys.remove("weather")
        assert app.question["title"] == "Удалить ключ «weather»?"
        app.answer(True)
        wait_until(lambda: not app.bg.busy and not keys.items)
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_saved_agent_key_is_named_as_the_hub_keeps_it(app):
    """The settings' audit («рядом» 3 by Н6): the flash said the name as typed («weather-api»), while the hub keeps
    it as «weather_api» - the name the agent must give; now it says the hub's."""
    client, conns, keys = app.client, app.connections, app.agent_keys
    client.set_agent_key = lambda name, body, ticket: FakeClient.set_agent_key(client, name.replace("-", "_"), body,
                                                                              ticket)  # fmt: skip
    wait_until(lambda: conns.state == "new")
    conns.createPassword("секрет-1", "секрет-1")
    wait_until(lambda: conns.state == "open" and not app.bg.busy)
    keys.save("Weather-API", "api.weather.example", "", "", "w-1")
    wait_until(lambda: keys.items and not app.bg.busy)
    assert app.flashText == "Ключ «weather_api» сохранён в хабе"


def test_a_coordinators_board_in_the_window(qapp):
    """16.4 (D50): the open coordinator's tasks - a bar over the composer, what waits for the user first; the board
    with each task's agent, model, status, time, cost and check; its tasks' requests show on its card."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)

    def drawn(condition) -> None:
        for _ in range(150):
            quick.window.grabWindow()
            QApplication.processEvents()
            if condition():
                return
            time.sleep(0.02)
        raise AssertionError("not drawn")

    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        view = app.tasks_view
        bar = quick.window.findChild(QObject, "tasksBar")
        assert not view.shown and not bar.property("visible")  # a chat, not a coordinator
        task = {"criteria": [], "rounds": 0, "verdict": None, "detail": None, "dependencies": [], "waiting": False,
                "cost_usd": 0.0, "steps": 1, "started_at": None, "ended_at": None, "run_id": None}  # fmt: skip
        client.boards["c1"] = [
            task | {"task_id": "a", "agent": "Писатель", "status": "done", "model_id": MODELS[0]["id"],
                    "run_id": "r1", "started_at": "2026-11-05T10:00:00Z", "ended_at": "2026-11-05T10:00:12Z",
                    "cost_usd": 0.0123, "criteria": [{"kind": "command"}], "rounds": 2, "verdict": "ACHIEVED"},
            task | {"task_id": "b", "agent": "Тестер", "status": "running", "waiting": True, "run_id": "r2"},
            task | {"task_id": "c", "agent": "Писатель", "status": "escalated", "run_id": "r3", "rounds": 3,
                    "criteria": [{"kind": "semantic"}], "verdict": "INCOMPLETE",
                    "detail": "not passed after 3 rounds: criterion 1"},
            task | {"task_id": "d", "agent": "Ревьюер", "status": "pending", "dependencies": ["a", "c"]},
        ]  # fmt: skip
        app.on_event({"type": "run.tasks", "payload": {"run_id": "c1"}})
        wait_until(lambda: not app.bg.busy and view.shown)
        assert bar.property("visible") and view.tone == "warn"
        assert view.summary == "Подзадачи: ждёт вас 1 · нужен человек 1 · ждёт очереди 1 · готово 1"
        a, b, c, d = view.rows
        assert (a["statusText"], a["tone"], a["model"], a["time"], a["cost"], a["check"]) == (
            "готово", "ok", MODELS[0]["name"], "12.0 с", "$0.01", "круг 2 из 3 · принято")  # fmt: skip
        assert (b["statusText"], b["tone"], b["check"]) == ("ждёт вас", "warn", "")
        assert (c["statusText"], c["check"], c["detail"]) == ("нужен человек", "круг 3 из 3 · не дотянула",
                                                              "not passed after 3 rounds: criterion 1")  # fmt: skip
        assert (d["statusText"], d["after"], d["time"]) == ("ждёт очереди", "после a, c", "")

        # the task that waits: its request shows here, under the coordinator, named
        asking = {**APPROVAL, "id": "apb", "conversation_id": "r2", "tool": "run_command", "kind": "command",
                  "input": {"command": "pytest -q"}, "preview": {"kind": "command", "text": "pytest -q"}}  # fmt: skip
        app.approvals.answer("ap1", True, "once", "")  # the coordinator's own, older request first
        client.pending = [asking]
        app.on_event({"type": "approval.requested", "payload": {"approval": asking}})
        wait_until(lambda: app.approvals.card.get("id") == "apb")
        assert app.approvals.card["where"].endswith("подзадача [b] «Тестер»")

        QMetaObject.invokeMethod(quick.window.findChild(QObject, "tasksSheet"), "open")
        sheet = quick.window.findChild(QObject, "tasksSheet")
        drawn(lambda: sheet.property("opened") and item_named(sheet.property("contentItem"), "taskRow_d"))
        app.openChat("c0")  # another chat: no board
        wait_until(lambda: not app.bg.busy and not view.shown)
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_composers_menus_open_at_their_chips_after_the_window_changed(qapp):
    """2026-11-05 (the user's pictures: «Глубина» and «Права модели» open far from their chips, one past the window's
    edge): a menu's place was a binding worked out when its anchor changed - opened again from the same chip after
    the window changed size, it came where the chip had been. Now each opening works it out; the menu stays in the
    window, and below its chip when there is no room above."""
    from PySide6.QtCore import QObject, QPointF

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)

    def walk(item):
        yield item
        for child in item.childItems():
            yield from walk(child)

    def pump():
        for _ in range(30):
            QApplication.processEvents()
            time.sleep(0.01)

    try:
        window = quick.window
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.newChat()
        pump()

        def chips():
            return {c.property("text"): c for c in walk(window.contentItem())
                    if c.metaObject().className().startswith("Chip") and c.isVisible()}  # fmt: skip

        def opened():
            return [o for o in window.findChildren(QObject) if "Popup" in o.metaObject().className()
                    and o.objectName() != "newProgramPopup" and o.property("opened")]  # fmt: skip

        def open_from(name):
            chip = chips()[name]
            chip.clicked.emit()
            pump()
            (menu,) = opened()
            return chip.mapToScene(QPointF(0, 0)), menu

        window.resize(2560, 900)
        pump()
        for name in [n for n in chips() if n.startswith(("Глубина", "Спрашивать"))]:
            _at, menu = open_from(name)
            menu.close()
            pump()
        window.resize(1280, 1395)  # as the user has it: the chips are elsewhere now
        pump()
        for name in [n for n in chips() if n.startswith(("Глубина", "Спрашивать"))]:
            at, menu = open_from(name)
            x, y, w, h = (menu.property(k) for k in ("x", "y", "width", "height"))
            assert abs(x - (at.x() - 4)) <= 1 and y + h <= at.y() and at.y() - (y + h) <= 10, (name, x, y, at)
            menu.close()
            pump()
        window.resize(820, 600)  # narrow and low: the wide menu stays inside, and opens below when it must
        pump()
        at, menu = open_from(next(n for n in chips() if n.startswith("Спрашивать")))
        x, y, w, h = (menu.property(k) for k in ("x", "y", "width", "height"))
        assert x >= 8 and x + w <= 820 - 8 and y >= 8 and y + h <= 600 - 8, (x, y, w, h)
        menu.close()
        pump()
        window.resize(820, 300)  # the model picker taller than the window: it scrolls inside, no edge passed
        pump()
        _at, menu = open_from(next(iter(chips())))
        x, y, w, h = (menu.property(k) for k in ("x", "y", "width", "height"))
        assert y >= 8 and y + h <= 300 - 8, (y, h)
        assert item_named(menu.property("contentItem"), "menuList") is None  # the list is the content item itself
        assert menu.property("contentItem").property("interactive") is True
        menu.close()
        assert quick.warnings == []
    finally:
        quick.close()


def test_every_popup_and_sheet_stays_inside_a_small_window(qapp):
    """2026-11-05 («находи такие баги в интерфейсе»): every popup, menu and sheet of the window, opened in a window of
    900×600, is inside it once open, and QML says nothing. Found so: the agent's «Пределы» panel went 236 px past
    the top - it is no taller than the room above its card now, and scrolls."""
    from PySide6.QtCore import QMetaObject, QObject, QPointF

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)

    def pump(n):
        for _ in range(n):
            QApplication.processEvents()
            time.sleep(0.01)

    try:
        window = quick.window
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        window.resize(900, 600)
        pump(20)
        popups = [o for o in window.findChildren(QObject)
                  if any(k in o.metaObject().className() for k in ("Popup", "Drawer", "Sheet", "Dialog"))
                  and o.metaObject().indexOfMethod("open()") >= 0]  # fmt: skip
        assert len(popups) > 50
        outside = []
        for popup in popups:
            QMetaObject.invokeMethod(popup, "open")
            deadline = time.monotonic() + 2
            while not popup.property("opened") and time.monotonic() < deadline:
                pump(2)
            pump(3)
            if popup.property("opened"):
                x, y, w, h = (popup.property(k) or 0 for k in ("x", "y", "width", "height"))
                holder = popup.property("parent")
                if holder is not None and hasattr(holder, "mapToScene"):
                    at = holder.mapToScene(QPointF(x, y))
                    x, y = at.x(), at.y()
                if x < -0.5 or y < -0.5 or x + w > 900.5 or y + h > 600.5:
                    outside.append((popup.objectName() or popup.metaObject().className(), round(x), round(y), w, h))
            QMetaObject.invokeMethod(popup, "close")
            pump(8)
        assert outside == []
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_settings_are_a_button_and_a_sheet_for_each_category(qapp):
    """2026-11-05 (the user's word: «сделай кнопку и отдельную окну для каждого категории»): «Настройки» lists the
    categories, each with how it stands now; a category opens a sheet of its own, whose arrow goes back to the list."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.started.update(llama_swap_config="D:/swap/config.yaml", llama_swap_config_found=False,
                              llama_swap_config_source="chosen", llama_swap_script_source="default")  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.autostart.get("llama_swap_config"))
        app.openUi("settings")
        menu = quick.window.findChild(QObject, "settingsSheet")
        wait_until(lambda: menu.property("opened"))
        names = ("look", "models", "connections", "agent", "startup", "hub", "transfer", "about")
        found = {name: item_named(menu.property("contentItem"), f"settings_{name}") for name in names}
        assert all(found.values()), found
        assert found["look"].property("summary") == "Русский · Как в системе"
        assert found["models"].property("summary").startswith("Подбор: Баланс")
        assert found["agent"].property("summary").endswith("тихие часы 23:00–08:00")
        startup = found["startup"]
        assert startup.property("warn") and startup.property("summary") == "llama-swap: файла нет — укажите, где он"
        from common import __version__

        assert found["about"].property("summary") == f"AFO {__version__} · обновления"
        found["about"].clicked.emit()  # a category: the list goes, its own sheet comes
        about = quick.window.findChild(QObject, "settingsAbout")
        wait_until(lambda: about.property("opened") and not menu.property("visible"))
        assert item_named(about.property("contentItem"), "releaseCheck") is not None
        back = item_named(about.property("contentItem"), "sheetBack")
        assert back.property("visible")
        back.clicked.emit()
        wait_until(lambda: menu.property("opened") and not about.property("visible"))
        assert not item_named(menu.property("contentItem"), "sheetBack").property("visible")  # the list: no arrow
        found["connections"].clicked.emit()  # this one is the connections' own sheet
        wait_until(lambda: quick.window.findChild(QObject, "connectionsSheet").property("opened"))
        QMetaObject.invokeMethod(quick.window.findChild(QObject, "connectionsSheet"), "close")
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_chats_rows_are_used_again_and_forget_their_state(qapp):
    """2026-11-05 («прокрутка иногда лагает»): the chat uses a row that leaves the view again for one that comes in -
    measured at 2560×1400, the longest frames while scrolling a 1000-message chat went from ~25 ms to ~15. A row used
    again forgets what belonged to its old message: the selection, a code block moved sideways, «Скопировано»."""
    from PySide6.QtCore import QMetaObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)

        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        def find(prefix):
            return [i for i in walk(quick.window.contentItem()) if i.metaObject().className().startswith(prefix)]

        wait_until(lambda: find("AssistantMessage") and find("CodeBlock"))
        (chat,) = find("ChatView")
        assert chat.property("reuseItems") is True
        user, answer, block = find("UserMessage")[0], find("AssistantMessage")[0], find("CodeBlock")[0]
        texts = [i for i in walk(user) if i.metaObject().className() == "QQuickTextEdit"]
        QMetaObject.invokeMethod(texts[0], "selectAll")
        prose = [i for i in walk(answer) if i.metaObject().className().startswith("Prose")]
        QMetaObject.invokeMethod(prose[0], "selectAll")
        code = next(i for i in walk(block) if i.metaObject().className() == "QQuickTextEdit")
        QMetaObject.invokeMethod(code, "selectAll")
        scroller = next(i for i in walk(block) if i.metaObject().className() == "QQuickFlickable")
        scroller.setProperty("contentX", 40.0)
        assert texts[0].property("selectedText") and prose[0].property("selectedText") and code.property("selectedText")
        QMetaObject.invokeMethod(user, "reused")
        QMetaObject.invokeMethod(answer, "reused")
        assert not texts[0].property("selectedText") and not prose[0].property("selectedText")
        assert not code.property("selectedText") and scroller.property("contentX") == 0
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_busy_window_thread_is_written_down(qapp, caplog):
    """The software scene graph draws on the window's thread, with its Python: a frame waits while that thread is
    busy. The watch writes a stall longer than its limit to the window's log - how long, and where it was."""
    from PySide6.QtCore import QTimer

    from app.ui.hitches import HitchWatch

    watch = HitchWatch(stall_ms=100, quiet_s=0)
    watch.start()
    try:
        ended = []

        def slow_thing():
            time.sleep(0.3)  # the window's thread busy: no frame, no event
            # ...till the watch's thread has looked: on GitHub's Mac, among the threads of hundreds of tests in one
            # process, it came to look only after the stall, and the next beat ended a stall nobody had seen (M1.7)
            deadline = time.monotonic() + 3
            while watch._stall is None and time.monotonic() < deadline:
                time.sleep(0.01)
            ended.append(time.monotonic())

        def told() -> list[str]:
            return [s for s in watch.told if "slow_thing" in s]

        for _ in range(5):
            QApplication.processEvents()
            time.sleep(0.02)
        with caplog.at_level("INFO", logger="app.hitches"):
            # a machine that stops the whole process now and then has stalls of its own - GitHub's Mac stood 0.6 s
            # in the test's own lines (M1.7): the watch writes them too, as it should; one just before slow_thing is
            # the same stall as its own, written where it began - then slow_thing is tried again
            for tried in range(3):
                QTimer.singleShot(0, slow_thing)
                # it ended, and a beat after it wrote its stall
                wait_until(lambda tried=tried: len(ended) > tried and watch._beat > ended[-1], timeout=10)
                if told():
                    break
        (said,) = told()
        busy = int(said.split("busy ")[1].split(" ms")[0])
        assert 250 <= busy <= 4000 and said in caplog.text  # up to 0.3 s and the watch's 3 s
        for _ in range(10):  # an idle thread: nothing more is written of it
            QApplication.processEvents()
            time.sleep(0.02)
        assert sum("slow_thing" in s for s in watch.told) == 1
    finally:
        watch.stop()


def test_claude_codes_folder_bar_in_the_window(qapp):
    """31.7: the bar is drawn over the composer when the chat's folder holds files, and the chat leaves it room."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        bar = quick.window.findChild(QObject, "chatFolderBar")
        opened(app)
        wait_until(lambda: not app.bg.busy)
        assert not bar.property("visible")
        made = {"path": "C:/f", "files": [{"path": "a.py", "size": 1}], "count": 1, "truncated": False}
        client.folders = {"c1": made}
        app.on_event(event("chat.done", message_id=2, usage={}, stats={}))
        wait_until(lambda: bar.property("visible"))
        assert quick.window.findChild(QObject, "chatFolderOpen") is not None
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_sandbox_chat_in_the_window(qapp):
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        view = app.sandbox_view
        bar = quick.window.findChild(QObject, "sandboxBar")
        assert not view.active and not bar.property("visible")
        client.sandboxed = [{"project_id": "p1", "name": "LocalChat", "files": [
            {"path": "src/app.py", "status": "changed"}, {"path": "docs.md", "status": "added"}],
            "diff": "--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +1 @@\n-print('hi')\n+print('привет')\n",
            "exists": True}]  # fmt: skip
        app.setChatMode("sandbox")
        wait_until(lambda: not app.bg.busy and view.count == 2)
        assert view.active and bar.property("visible") and view.summary.startswith("Песочница: изменено 2 файла")
        row = view.projects[0]
        assert [f["label"] for f in row["files"]] == ["src/app.py — изменён", "docs.md — новый"]
        assert all(f["ticked"] for f in row["files"]) and row["applyText"] == "Применить"
        assert [line["mark"] for line in row["lines"]] == ["file", "file", "hunk", "del", "add"]
        # 17.1 (D51): a file unticked stays in the sandbox
        view.tick(row["files"][1]["key"])
        row = view.projects[0]
        assert [f["ticked"] for f in row["files"]] == [True, False]
        assert row["applyText"] == "Применить выбранные (1 из 2)"
        view.tick(row["files"][0]["key"])
        assert view.projects[0]["ticked"] == 0  # nothing ticked: the button is off
        view.apply("p1")
        assert client.sandbox_calls == []
        view.tick(row["files"][0]["key"])
        view.apply("p1")
        wait_until(lambda: not app.bg.busy and view.count == 0)
        assert client.sandbox_calls == [("apply", "c1", "p1", ["src/app.py"])]
        assert app.flashText.startswith("Применено, но с конфликтами: README.md")
        assert app.flashText.endswith("Остальные файлы (1) ждут в песочнице.")
        client.sandboxed = [{"project_id": "p1", "name": "LocalChat", "files": [{"path": "a", "status": "added"}],
                             "diff": "", "exists": True}]  # fmt: skip
        app.on_event({"type": "sandbox.changed", "payload": {"conversation_id": "c1", "project_id": "p1"}})
        wait_until(lambda: not app.bg.busy and view.count == 1)
        assert view.projects[0]["files"][0]["ticked"]  # what was left over comes back ticked
        view.discard("p1")
        assert app.question["title"] == "Отбросить правки в «LocalChat»?"
        app.answer(True)
        wait_until(lambda: not app.bg.busy and view.count == 0)
        assert app.flashText == "Правки песочницы отброшены"
        # ВО35: «Отбросить» while the model writes waits for the turn's end - the window says so, then how it went
        client.sandboxed = [{"project_id": "p1", "name": "LocalChat", "files": [{"path": "a", "status": "added"}],
                             "diff": "", "exists": True}]  # fmt: skip
        client.discard_sandbox = lambda cid, pid: {"discarded": None, "deferred": True}
        app.on_event({"type": "sandbox.changed", "payload": {"conversation_id": "c1", "project_id": "p1"}})
        wait_until(lambda: not app.bg.busy and view.count == 1)
        view.discard("p1")
        app.answer(True)
        wait_until(lambda: not app.bg.busy and not view.busy)
        assert app.flashText == "Отбросится после хода: модель ещё пишет" and view.count == 1
        gone = {"conversation_id": "c1", "project_id": "p1"}
        app.on_event({"type": "sandbox.discard_failed", "payload": gone | {"detail": "файл занят"}})
        assert app.flashText == "После хода отбросить не вышло: файл занят" and app.flashError
        client.sandboxed = []
        app.on_event({"type": "sandbox.discarded", "payload": gone | {"after_turn": True}})
        assert app.flashText == "После хода: правки песочницы отброшены"
        wait_until(lambda: not app.bg.busy and view.count == 0)
        app.setChatMode("ask")
        wait_until(lambda: not view.active)

        # a coordinator's run (16.2, D50): its tasks left changes in sandboxes of their own
        changed = {"project_id": "p1", "name": "proj", "files": [{"path": "src/app.py", "status": "changed"}],
                   "diff": "-print('hi')\n+print('a')\n", "exists": True}  # fmt: skip
        client.task_sandboxes = [
            {"task_id": "a", "agent": "Правщик", "status": "done", "run_id": "r1", "projects": [changed]},
            {"task_id": "b", "agent": "Правщик", "status": "done", "run_id": "r2",
             "projects": [changed | {"files": [*changed["files"], {"path": "x.py", "status": "added"}]}]}]  # fmt: skip
        app.on_event({"type": "run.finished", "payload": {"run": {"id": "r2", "parent_run": "c1"}}})
        wait_until(lambda: not app.bg.busy and view.taskCount == 3)
        assert view.active and bar.property("visible") and view.count == 0  # not «Песочница» itself
        assert view.summary == "Подзадачи: изменено 3 файла в 2 песочницах — посмотрите и примените или отбросьте"
        assert [r["name"] for r in view.tasks] == ["[a] «Правщик» · proj", "[b] «Правщик» · proj"]
        assert [f["label"] for f in view.tasks[1]["files"]] == ["src/app.py — изменён", "x.py — новый"]
        assert view.taskApplyText == "Применить всё" and view.taskTicked == 3
        view.tick(view.tasks[1]["files"][1]["key"])  # b's x.py stays in its copy
        assert view.taskApplyText == "Применить выбранные (2 из 3)" and view.taskTicked == 2
        view.applyAll()
        wait_until(lambda: not app.bg.busy and view.taskCount == 0)
        ticked = {"a": {"p1": ["src/app.py"]}, "b": {"p1": ["src/app.py"]}}
        assert client.sandbox_calls[-1] == ("apply all", "c1", ticked)
        assert not view.active
        assert app.flashText == "Применено к проекту: 3 файлов Не применены (подзадача не закончилась): c"
        client.task_sandboxes = [{"task_id": "a", "agent": "Правщик", "status": "done", "run_id": "r1",
                                  "projects": [changed]}]  # fmt: skip
        app.on_event({"type": "sandbox.changed", "payload": {"conversation_id": "c1"}})
        wait_until(lambda: not app.bg.busy and view.taskCount == 1)
        assert view.taskTicked == 1
        view.applyAll()
        wait_until(lambda: not app.bg.busy and view.taskCount == 0)
        assert client.sandbox_calls[-1] == ("apply all", "c1")  # all ticked: no list - every file
        client.task_sandboxes = [{"task_id": "a", "agent": "Правщик", "status": "done", "run_id": "r1",
                                  "projects": [changed]}]  # fmt: skip
        app.on_event({"type": "sandbox.changed", "payload": {"conversation_id": "c1"}})
        wait_until(lambda: not app.bg.busy and view.taskCount == 1)
        view.discardAll()
        assert app.question["title"] == "Отбросить правки всех подзадач?"
        app.answer(True)
        wait_until(lambda: not app.bg.busy and view.taskCount == 0)
        assert client.sandbox_calls[-1] == ("discard all", "c1")
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_tasks_files_git_does_not_see_are_shown_and_go_by_their_tick(qapp):
    """The audit of internal errors, ВО116: the files git does not see in a coordinator's task copies were shown for
    the chat's own copy only - a task's row had none, «Применить всё» never named them, and an apply that left them
    behind did not say so. Now a task's row lists them, a tick sends one, and what went with the copies is said."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        view = app.sandbox_view
        changed = {"project_id": "p1", "name": "proj", "files": [{"path": "src/app.py", "status": "changed"}],
                   "hidden": [{"path": "build/report.txt", "replaces": False}], "diff": "", "exists": True}  # fmt: skip

        def listed() -> None:
            client.task_sandboxes = [{"task_id": "a", "agent": "Правщик", "status": "done", "run_id": "r1",
                                      "projects": [changed]}]  # fmt: skip
            app.on_event({"type": "sandbox.changed", "payload": {"conversation_id": "c1"}})
            wait_until(lambda: not app.bg.busy and view.taskCount == 1)

        listed()
        (row,) = view.tasks
        assert [h["label"] for h in row["hidden"]] == ["build/report.txt — скрыт от git"]  # the old code: none
        assert view.taskApplyText == "Применить всё"
        view.tick(row["hidden"][0]["key"])
        assert view.taskApplyText == "Применить выбранные (2 из 2)"
        client.tasks_answer = {"applied": [{"task_id": "a", "project": "proj", "conflicts": [],
                                            "files": ["src/app.py", "build/report.txt"]}], "kept": []}  # fmt: skip
        view.applyAll()
        wait_until(lambda: not app.bg.busy and view.taskCount == 0)
        assert client.sandbox_calls[-1] == ("apply all", "c1", {"a": {"p1": ["src/app.py", "build/report.txt"]}})

        listed()  # nothing of it ticked: it goes with the copy, and the line says so
        client.tasks_answer = {"applied": [{"task_id": "a", "project": "proj", "conflicts": [],
                                            "files": ["src/app.py"]}], "kept": [], "hidden_lost": 1}  # fmt: skip
        view.applyAll()
        wait_until(lambda: not app.bg.busy and view.taskCount == 0)
        assert client.sandbox_calls[-1] == ("apply all", "c1")
        assert "Скрытые от git файлы (1) не перенесены и удалены вместе с копией." in app.flashText, app.flashText
    finally:
        quick.close()


def test_the_search_s_filters_licences_and_pictures_in_the_window(qapp, monkeypatch):
    """41.2б (2026-11-13, the user's word: «дай решение пользователю и в фильтре показывай фильтр лицензии и в самом
    репозитории тоже»): the search's other filters under «Ещё фильтры» - how the model is built, its language, its
    licence (any / free / for work - the person decides how strict), who put the files there - and the newest first;
    each found model says what its licence lets one do, and so does the open repository. A model that draws or films:
    of a family AFO knows - its variants in the search, a picture set's own repository too (the fix after 0.1.15: not
    its card among «Рисовать»); another - its page on Hugging Face, for AFO cannot put it together itself."""
    from PySide6.QtCore import QObject

    from app.ui import controller as ui_controller
    from app.ui.main import QuickApp

    opened = []
    monkeypatch.setattr(ui_controller.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        page = "https://huggingface.co/someone/Other-Image-GGUF"
        found = [
            {"repo": "unsloth/Coder-30B-A3B-GGUF", "downloads": 10, "likes": 1, "params": 30_500_000_000,
             "license": "apache-2.0", "license_kind": "free", "moe": True, "picture": "", "drawn": False,
             "fit": {"gb": 18.7, "quant": "Q4_K_M", "verdict": "split_moe", "words": "часть в ОЗУ"}},
            {"repo": "bartowski/Llama-8B-GGUF", "downloads": 5, "likes": 1, "params": 8_000_000_000,
             "license": "llama3.1", "license_kind": "terms", "picture": "", "drawn": False, "fit": None},
            {"repo": "leejet/FLUX.2-klein-4B-GGUF", "downloads": 3, "likes": 0, "params": 0, "license": "apache-2.0",
             "license_kind": "free", "picture": "flux2-klein-4b", "family": "flux2-klein-4b", "drawn": True,
             "fit": None},  # as the hub says it: a set's own repository, of its family
            {"repo": "someone/Other-Image-GGUF", "downloads": 1, "likes": 0, "params": 0, "license": "",
             "license_kind": "", "picture": "", "drawn": True, "fit": None, "page": page},
        ]  # fmt: skip

        def search(query, **asked):
            client.install_calls.append(("search", {"q": query, **asked}))
            return {"models": found}

        client.install_search = search
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.install_view
        sheet = quick.window.findChild(QObject, "installSheet")
        app.openUi("install-models")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy)
        view.setTab("search")
        view.search("")
        wait_until(lambda: not app.bg.busy and view.found)
        assert [t["name"] for t in view.searchTasks][-2:] == ["Рисовать", "Видео"]
        assert view.searchSorts[-1] == {"id": "new", "name": "Новые"}
        assert [b["name"] for b in view.searchBuilds] == ["Любое", "Обычная", "Из «экспертов» (MoE)"]
        assert [x["name"] for x in view.searchLicences] == ["Любая", "Свободная", "Можно для работы"]
        assert [x["name"] for x in view.searchLanguages] == ["Любой", "Русский", "Английский"]
        assert [x["id"] for x in view.searchAuthors] == ["", "ggml-org", "unsloth", "bartowski", "lmstudio-community",
                                                         "mradermacher"]  # fmt: skip
        assert view.moreFilters == "Ещё фильтры"
        view.setSearchLicence("work")
        view.setSearchBuild("moe")
        view.setSearchLanguage("ru")
        view.setSearchAuthor("unsloth")
        wait_until(lambda: not app.bg.busy and client.install_calls[-1][1].get("author") == "unsloth")
        asked = client.install_calls[-1][1]
        assert (asked["license"], asked["build"], asked["language"]) == ("work", "moe", "ru")
        assert view.moreFilters == "Ещё фильтры (4)"
        rows_ = {r["repo"]: r for r in view.found}
        assert "лицензия apache-2.0 — свободная" in rows_["unsloth/Coder-30B-A3B-GGUF"]["note"]
        assert "лицензия llama3.1 — свои условия" in rows_["bartowski/Llama-8B-GGUF"]["note"]
        flux, other = rows_["leejet/FLUX.2-klein-4B-GGUF"], rows_["someone/Other-Image-GGUF"]
        assert (flux["fit"], flux["fitTone"]) == ("AFO ставит её сам — щелчок покажет её варианты", "ok")
        assert other["fit"] == "AFO пока не умеет ставить её сам — щелчок откроет страницу на Hugging Face"
        for _ in range(10):
            QApplication.processEvents()
        assert quick.window.findChild(QObject, "installMoreFilters").property("visible")
        view.openFound("someone/Other-Image-GGUF")
        assert opened == [page] and view.repoName == ""  # its page, not a repository AFO would misread
        client.install_picture_repo = lambda asked: {"repo": asked, "family": "flux2-klein-4b", "variants": []}
        view.openFound("leejet/FLUX.2-klein-4B-GGUF")
        wait_until(lambda: not app.bg.busy and view.repoName)
        assert (view.tab, view.repoName) == ("search", "leejet/FLUX.2-klein-4B-GGUF")  # its variants, in the search
        view.closeRepo()
        # the open repository says what its licence lets one do
        view.openFound("ggml-org/gemma-4-E4B-it-GGUF")
        wait_until(lambda: not app.bg.busy and view.variants)
        assert view.repo["licence"] == (
            "Лицензия gemma: для работы можно, но со своими условиями — прочитайте их на странице модели"
        )
        assert view.repo["licenceTone"] == "warn"
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_found_picture_model_installed_from_the_search(qapp):
    """47.7б: a found model of a family AFO knows (47.2) says in the search what it would take here with the family's
    encoder and VAE (47.7а); a click shows its variants judged with them, what comes with it - and «Установить»
    installs the variant beside the family's set (47.6)."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        repo = "unsloth/Z-Image-Turbo-GGUF"
        found = [{"repo": repo, "downloads": 9, "likes": 1, "params": 6_150_000_000, "license": "apache-2.0",
                  "license_kind": "free", "picture": "", "family": "z-image-turbo", "drawn": True,
                  "fit": {"gb": 6.6, "quant": "Q4_K_M", "verdict": "gpu", "words": "быстро", "card": 6_600_000_000,
                          "ram": 0, "download": 6_270_000_000, "room": 42_000_000_000, "checked": True,
                          "parts": 2_830_000_000}},  # the VAE is here already: not downloaded
                 {"repo": "someone/Z-Image-Turbo-Other-GGUF", "downloads": 1, "likes": 0, "params": 0,
                  "license": "", "license_kind": "", "picture": "", "family": "z-image-turbo", "drawn": True,
                  "fit": None}]  # fmt: skip
        details = {"repo": repo, "family": "z-image-turbo", "name": "Z-Image-Turbo", "kind": "image", "size": 1024,
                   "license": "apache-2.0", "license_kind": "free", "gated": False, "page": "https://huggingface.co/"
                   + repo, "engine": True, "recommended": "Q8_0",
                   "parts": [{"role": "llm", "repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF", "size": 2_500_000_000,
                              "have": False}, {"role": "vae", "repo": "Comfy-Org/z_image_turbo", "size": 330_000_000,
                                               "have": True}],
                   "variants": [{"quant": "Q4_K_M", "size": 3_850_000_000, "bits": 5.0, "quality": "near",
                                 "verdict": "gpu", "words": "помещается в видеопамять — быстро", "recommended": False},
                                {"quant": "Q8_0", "size": 7_220_000_000, "bits": 9.4, "quality": "same",
                                 "verdict": "gpu", "words": "помещается в видеопамять — быстро",
                                 "recommended": True}]}  # fmt: skip
        client.install_search = lambda query, **asked: {"models": found}
        client.install_picture_repo = lambda asked: details if asked == repo else {}
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.install_view
        app.openUi("install-models")
        view.setTab("search")
        view.search("z-image")
        wait_until(lambda: not app.bg.busy and view.found)
        rows_ = {r["repo"]: r for r in view.found}
        assert (rows_[repo]["fit"], rows_[repo]["fitTone"]) == (
            "AFO ставит её сам: на видеокарте ≈ 6,6 ГБ — быстро · скачается ≈ 6,3 ГБ", "ok")  # fmt: skip
        assert rows_["someone/Z-Image-Turbo-Other-GGUF"]["fit"] == "AFO ставит её сам — щелчок покажет её варианты"
        view.openFound(repo)
        wait_until(lambda: not app.bg.busy and view.variants)
        assert view.repoName == repo and "Z-Image-Turbo" in view.repo["notes"]
        assert "докачаются кодировщик и VAE — 2,5 ГБ" in view.repo["notes"]  # the VAE is here already
        assert "и программа для рисования" in view.repo["notes"]
        assert [(v["quant"], v["recommended"]) for v in view.variants] == [("Q4_K_M", False), ("Q8_0", True)]
        view.install("Q8_0")
        wait_until(lambda: not app.bg.busy and client.install_calls)
        assert client.install_calls[-1] == ("pictures", {"id": "z-image-turbo", "repo": repo, "quant": "Q8_0"})
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_found_repository_of_two_families_in_the_window(qapp):
    """48.2б: a repository holding two families' models (unsloth's LTX-2.3: dev and distilled) - each variant says its
    family, «Установить» installs it as its own family's (not the repository's first), and an install going on shows on
    its variant only, though both families have a Q4_K_M."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        repo = "unsloth/LTX-2.3-GGUF"

        def variant(family: str, name: str, quant: str, size: int) -> dict:
            return {"family": family, "name": name, "quant": quant, "size": size, "bits": 4.9, "quality": "near",
                    "verdict": "split", "words": "часть в ОЗУ — медленнее", "recommended": False,
                    "files": [{"path": f"{family}-{quant}.gguf", "role": "diffusion-model", "size": size}]}  # fmt: skip

        details = {"repo": repo, "family": "ltx-2.3-dev", "name": "LTX-2.3 dev", "kind": "video", "size": 768,
                   "families": [{"id": "ltx-2.3-dev", "name": "LTX-2.3 dev"},
                                {"id": "ltx-2.3-distilled", "name": "LTX-2.3 distilled"}],
                   "license": "ltx-2-community-license", "license_kind": "", "gated": False, "engine": False,
                   "page": "https://huggingface.co/" + repo, "recommended": "", "parts": [],
                   "variants": [variant("ltx-2.3-dev", "LTX-2.3 dev", "Q4_K_M", 14_300_000_000),
                                variant("ltx-2.3-distilled", "LTX-2.3 distilled", "Q4_K_M",
                                        14_300_000_000)]}  # fmt: skip
        client.install_search = lambda query, **asked: {"models": [
            {"repo": repo, "downloads": 9, "likes": 1, "params": 0, "license": "", "license_kind": "", "picture": "",
             "family": "ltx-2.3-dev", "drawn": True, "fit": None}]}  # fmt: skip
        client.install_picture_repo = lambda asked: details if asked == repo else {}
        client.install_jobs_list = [
            {"id": "j1", "repo": repo, "quant": "Q4_K_M", "status": "downloading", "done_bytes": 1, "total_bytes": 10,
             "model_id": "ltx-2.3-q4_k_m", "name": "LTX-2.3 Q4_K_M", "error": "", "files": [], "trial": {},
             "plan": {"engine": "sd", "set": "ltx-2.3-distilled", "found": repo, "kind": "video"}}]  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.install_view
        app.openUi("install-models")
        view.setTab("search")
        view.search("ltx")
        wait_until(lambda: not app.bg.busy and view.found)
        view.openFound(repo)
        wait_until(lambda: not app.bg.busy and view.variants)
        rows_ = view.variants
        assert [(r["quant"], r["job"].get("live", False)) for r in rows_] == [
            ("LTX-2.3 dev · Q4_K_M", False), ("LTX-2.3 distilled · Q4_K_M", True)]  # fmt: skip
        assert len({r["key"] for r in rows_}) == 2
        view.install(rows_[1]["key"])
        wait_until(lambda: not app.bg.busy and client.install_calls)
        assert client.install_calls[-1] == ("pictures", {"id": "ltx-2.3-distilled", "repo": repo, "quant": "Q4_K_M"})
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_found_video_model_in_the_window(qapp):
    """48.7д: a found video model of a family AFO knows - its page says how it films (by a picture, by two frames) and
    a variant in two halves says so; «Установить» installs it beside its family's set, as a picture model (47.7б)."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        repo = "QuantStack/Wan2.2-I2V-A14B-GGUF"
        half = {"role": "diffusion-model", "path": "LowNoise/x-LowNoise-Q4_K_M.gguf", "size": 9_700_000_000}
        details = {"repo": repo, "family": "wan2.2-i2v-a14b", "name": "Wan2.2 I2V A14B", "kind": "video",
                   "modes": ["picture", "frames"], "families": [{"id": "wan2.2-i2v-a14b", "name": "Wan2.2 I2V A14B"}],
                   "license": "apache-2.0", "license_kind": "free", "gated": False, "engine": False,
                   "page": "https://huggingface.co/" + repo, "recommended": "Q4_K_M", "parts": [],
                   "variants": [{"family": "wan2.2-i2v-a14b", "name": "Wan2.2 I2V A14B", "quant": "Q4_K_M",
                                 "size": 19_400_000_000, "bits": 4.9, "quality": "near", "verdict": "gpu",
                                 "words": "помещается в видеопамять — быстро", "recommended": True,
                                 "modes": ["picture", "frames"],
                                 "files": [half, {**half, "role": "high-noise-diffusion-model"}]}]}  # fmt: skip
        client.install_search = lambda query, **asked: {"models": [
            {"repo": repo, "downloads": 9, "likes": 1, "params": 0, "license": "", "license_kind": "", "picture": "",
             "family": "wan2.2-i2v-a14b", "drawn": True, "fit": None}]}  # fmt: skip
        client.install_picture_repo = lambda asked: details if asked == repo else {}
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.install_view
        app.openUi("install-models")
        view.setTab("search")
        view.search("wan i2v")
        wait_until(lambda: not app.bg.busy and view.found)
        view.openFound(repo)
        wait_until(lambda: not app.bg.busy and view.variants)
        assert "видео: по картинке · по двум кадрам" in view.repo["notes"]
        assert "две половины" in view.variants[0]["quality"]
        view.install(view.variants[0]["key"])
        wait_until(lambda: not app.bg.busy and client.install_calls)
        assert client.install_calls[-1] == ("pictures", {"id": "wan2.2-i2v-a14b", "repo": repo, "quant": "Q4_K_M"})
        assert quick.warnings == []
    finally:
        quick.close()


def test_installing_a_local_model_from_the_window(qapp):
    from PySide6.QtCore import QObject

    from app.ui.install_view import gb, progress_text, trial_text
    from app.ui.main import QuickApp

    assert gb(8_030_000_000) == "8,0 ГБ" and gb(14.2, of_bytes=False) == "14,2 ГБ"
    assert progress_text({"status": "downloading", "done_bytes": 2_000_000_000, "total_bytes": 8_000_000_000,
                          "speed": 20_000_000}) == "2,0 ГБ из 8,0 ГБ · 20,0 МБ/с · ещё ≈ 5 мин"  # fmt: skip
    assert trial_text({"status": "done", "trial": {"seconds": 4.6, "tok_s": 85.4, "where": "gpu", "tries": [{}, {}]}}
                      ) == "загрузилась и ответила за 4,6 с · 85 ток/с · целиком в видеопамяти · с 2-й попытки — " \
                           "настройки уменьшены"  # fmt: skip
    assert trial_text({"status": "done", "trial": {"seconds": 31.0, "size": 512, "where": "cpu"}}) == (  # 29.4в
        "загрузилась и ответила за 31,0 с · на процессоре — видеокарта здесь не нарисовала")  # fmt: skip
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.install_view
        sheet = quick.window.findChild(QObject, "installSheet")
        app.openUi("install-models")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy and view.catalog)
        assert view.systemText.startswith(
            "RTX 5080: модели можно занять ≈ 14,2 ГБ видеопамяти из 15,9 ГБ — остальное оставлено рабочему столу и "
            "другим программам · ОЗУ для модели ≈ 42,0 ГБ")  # fmt: skip
        busy = {"space": {"gpu": "RTX", "vram_total_gib": 6.0, "vram_gib": 5.0, "ram_gib": 13.0, "busy": "сейчас…"}}
        assert install_view.system_text(busy).endswith(" · сейчас…")  # other programs hold the memory (38.2)
        rows = view.catalog
        assert rows[0]["offer"] == "Q8_0 · 8,0 ГБ" and rows[0]["tone"] == "ok" and rows[0]["canInstall"]
        assert rows[1]["tone"] == "error" and "63,4 ГБ" in rows[1]["words"] and not rows[1]["canInstall"]
        view.setPurpose("code")
        assert [r["id"] for r in view.catalog] == ["gpt-oss-120b"]
        assert [p["name"] for p in view.purposes][-2:] == ["Понимать картинки", "Рисовать"]
        view.setPurpose("image")  # picture models (29.3): the hub's own list, no variants to open
        wait_until(lambda: not app.bg.busy and view.catalog)
        light, best = view.catalog
        assert (light["name"], light["installed"], light["canInstall"], light["variants"]) == ("SDXS 512", True, False,
                                                                                                 False)  # fmt: skip
        assert (best["offer"], best["tone"], best["words"], best["canInstall"]) == (
            "6,2 ГБ", "warn", "медленно — минуты на картинку", True)  # fmt: skip
        view.installRecommended(best["repo"])
        wait_until(lambda: not app.bg.busy and client.install_calls[-1][0] == "pictures")
        assert client.install_calls[-1] == ("pictures", {"id": "z-image-turbo"})
        assert view.catalog[1]["job"]["line"] == "в очереди"  # its row shows the install
        client.install_jobs_list = []
        view._jobs = []
        view.setPurpose("")
        places = view.drives  # LocalChat's own `model` folder first, and chosen (2026-10-28, the user's word)
        assert [d["id"] for d in places] == ["home", "D", "F"] and places[0]["selected"] and places[2]["slow"]
        assert places[0]["name"] == "Папка AFO (D: NVMe) · свободно 456,5 ГБ"

        assert view.status["name"] == "" and not quick.window.findChild(QObject, "statusInstall").property("visible")
        view.installRecommended("ggml-org/gemma-4-E4B-it-GGUF")
        wait_until(lambda: not app.bg.busy and view.jobs)
        assert client.install_calls[-1] == ("install", {"repo": "ggml-org/gemma-4-E4B-it-GGUF", "quant": "Q8_0"})
        assert view.tab == "catalog"  # it stays: the row itself shows the install now (2026-10-28, the user's word)
        assert view.activeCount == 1 and view.jobs[0]["statusWords"] == "в очереди"
        card = view.catalog[0]["job"]  # «Установить» gave way to «Пауза» and ✕
        assert (card["primary"], card["primaryLabel"], card["dismiss"], card["line"]) == ("pause", "Пауза", "cancel",
                                                                                           "в очереди")  # fmt: skip
        half = {"id": "j1", "done_bytes": 4_295_000_000, "total_bytes": 8_590_000_000, "speed": 21_700_000}
        app.on_event({"type": "install.progress", "payload": half})
        row = view.jobs[0]
        assert row["percent"] == 50.0 and row["progress"].startswith("4,3 ГБ из 8,6 ГБ · 21,7 МБ/с")
        assert [a["id"] for a in row["actions"]] == ["pause", "cancel"]
        assert view.catalog[0]["job"]["line"] == "50 % · 4,3 ГБ из 8,6 ГБ · 21,7 МБ/с · ещё ≈ 3 мин"
        bar = view.status  # the status bar at the bottom of the window
        assert (bar["name"], bar["text"], bar["percent"]) == ("Gemma 4 E4B Q8_0", "50 % · 21,7 МБ/с · ещё ≈ 3 мин", 0.5)
        assert bar["tip"].endswith("Нажмите — «Установки»")
        for _ in range(10):
            QApplication.processEvents()
        assert quick.window.findChild(QObject, "statusInstall").property("visible")
        view.act("j1", "pause")
        wait_until(lambda: not app.bg.busy and view.jobs[0]["status"] == "paused")
        assert [a["label"] for a in view.jobs[0]["actions"]] == ["Продолжить", "Отменить"]
        paused = view.catalog[0]["job"]
        assert (paused["primary"], paused["primaryLabel"], paused["line"]) == (
            "resume",
            "Продолжить",
            "на паузе · 50 % · 4,3 ГБ из 8,6 ГБ",
        )
        assert view.status["name"] == ""  # nothing goes on: the status bar says nothing
        sheet.close()
        view.setTab("catalog")
        view.showJobs()  # the status bar clicked: the sheet on «Установки»
        wait_until(lambda: sheet.property("opened"))
        assert view.tab == "jobs" and view.repoName == ""
        done = {**client.install_jobs_list[0], "status": "done", "done_bytes": 8_590_000_000, "percent": 100.0,
                "trial": {"seconds": 4.6, "tok_s": 480.0, "where": "gpu", "tries": [{"ok": True}]}}  # fmt: skip
        client.install_jobs_list = [done]
        app.on_event({"type": "install.changed", "payload": {"job": done}})
        wait_until(lambda: not app.bg.busy)
        assert app.flashText.startswith("Модель «Gemma 4 E4B Q8_0» установлена: загрузилась и ответила за 4,6 с")
        assert view.activeCount == 0 and view.jobs[0]["trial"].endswith("целиком в видеопамяти")
        view.act("j1", "remove")
        assert app.question["title"] == "Удалить модель «Gemma 4 E4B Q8_0»?" and "8,6 ГБ" in app.question["text"]
        app.answer(True)
        wait_until(lambda: not app.bg.busy and not view.jobs)
        assert client.install_calls[-1] == ("remove", "gemma-4-e4b-it-q8_0")

        view.setTab("search")
        view.search("tiny")
        wait_until(lambda: not app.bg.busy and view.found)
        assert client.install_calls[-1] == ("search", {"q": "tiny", "task": "", "size": "", "sort": "downloads",
                                                       "plain": False})  # fmt: skip
        assert view.found[0]["badges"] == ["снятые ограничения"] and view.found[0]["note"].startswith("↓ 1,2 млн")
        assert "27,3 млрд параметров" in view.found[0]["note"]
        # 41.1: whether it fits this computer, beside it - an estimate with no more requests
        assert (view.found[0]["fit"], view.found[0]["fitTone"]) == ("≈ 16,7 ГБ в Q4_K_M: часть в ОЗУ — медленнее",
                                                                    "warn")  # fmt: skip
        # the filters (32.6): a pick searches again with the words in the field, sent or not
        assert [t["name"] for t in view.searchTasks] == ["Все", "Разговоры", "Код", "Понимать картинки", "Рисовать",
                                                         "Видео"]  # fmt: skip
        assert [s["name"] for s in view.searchSizes][:3] == ["Любой", "Поместится в видеопамять (до 22 млрд)",
                                                             "до 4 млрд"]  # fmt: skip
        assert view.searchSort == "downloads" and len(view.searchSorts) == 5
        view.setQuery("tiny coder")
        view.setSearchTask("code")
        wait_until(lambda: not app.bg.busy and client.install_calls[-1][1]["task"] == "code")
        view.setSearchSize("fits")
        view.setSearchSort("likes")
        view.setSearchPlain(True)
        wait_until(lambda: not app.bg.busy and client.install_calls[-1][1]["plain"])
        assert client.install_calls[-1] == ("search", {"q": "tiny coder", "task": "code", "size": "fits",
                                                       "sort": "likes", "plain": True})  # fmt: skip
        assert (view.searchTask, view.searchSize, view.searchSort, view.searchPlain) == ("code", "fits", "likes", True)
        for _ in range(10):
            QApplication.processEvents()
        for name in ("installSearchTask", "installSearchSize", "installSearchSort", "installSearchPlain"):
            assert quick.window.findChild(QObject, name).property("visible"), name
        fit = item_named(quick.window.findChild(QObject, "installSearchTask").parentItem(), "installHitFit")
        assert fit.property("visible") and fit.property("text") == view.found[0]["fit"]
        assert not view.nothingFound
        view.search("nothing")
        wait_until(lambda: not app.bg.busy and not view.searching)
        assert view.found == [] and view.nothingFound
        view.search("")  # no words: the most popular, by the filters
        wait_until(lambda: not app.bg.busy and view.found)
        assert client.install_calls[-1][1]["q"] == "" and not view.nothingFound
        view.openRepo("ggml-org/gemma-4-E4B-it-GGUF")
        wait_until(lambda: not app.bg.busy and view.variants)
        assert quick.window.findChild(QObject, "installRepo").property("visible")
        assert [(v["quant"], v["size"], v["recommended"]) for v in view.variants] == [
            ("Q4_0", "4,6 ГБ", False), ("Q8_0", "8,0 ГБ", True)]  # fmt: skip
        # 41.3: how much of the model each kept, in words; the bits - in the tooltip
        assert [v["quality"] for v in view.variants] == ["качество почти как у оригинала", "как у оригинала"]
        assert view.variants[0]["bitsTip"] == "≈ 4,9 бита на вес — сколько осталось от каждого веса (в оригинале 16)"
        assert view.repo["projectorText"] == "Понимать картинки (+0,6 ГБ)" and "7,6 млрд" in view.repo["notes"]
        home = "D:\\AI model\\LocalChat\\model"  # the stand-in hub's; the repository's folders by the system's `os.sep`
        assert view.target == home + os.sep + os.path.join("ggml-org", "gemma-4-E4B-it-GGUF")
        assert quick.window.findChild(QObject, "installBrowse").property("visible")
        url, own = picked("E:/Модели", "/Users/me/Модели")
        view.setFolder(url)  # «Обзор…» gives a file:// address
        assert view.folder == own and view.target.startswith(own + os.sep + "ggml-org")
        view.setDrive("home")
        assert view.folder == "" and view.target.startswith(home)
        view.setProjector(False)
        view.setDrive("F")
        view.install("Q4_0")
        wait_until(lambda: not app.bg.busy and view.variants[0]["job"])
        assert view.variants[0]["job"]["primary"] == "pause" and view.variants[1]["job"] == {}  # only its own row
        assert client.install_calls[-1] == ("install", {"repo": "ggml-org/gemma-4-E4B-it-GGUF", "quant": "Q4_0",
                                                        "projector": False, "drive": "F"})  # fmt: skip
        view.closeRepo()
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_choosing_where_llama_swap_is(qapp):
    """10.3: «Настройки → Запуск» shows llama-swap's config and start and takes the files chosen."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.started.update(llama_swap_config="D:/swap/config.yaml", llama_swap_config_found=True,
                              llama_swap_config_source="default", llama_swap_script_source="default")  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.autostart.get("llama_swap_config"))
        app.openUi("settings")
        wait_until(lambda: quick.window.findChild(QObject, "settingsSheet").property("opened"))
        url, path = picked("E:/models/swap.yaml", "/Users/me/models/swap.yaml")
        app.chooseLlamaSwap("llama_swap_config", url)
        wait_until(lambda: not app.bg.busy and app.autostart["llama_swap_config"] == path)
        assert app.flashText == f"Конфиг llama-swap: {path}"
        app.chooseLlamaSwap("llama_swap_start", "")
        wait_until(lambda: not app.bg.busy and app.autostart.get("llama_swap_start") == "")
        app.chooseLlamaSwap("login", "x")  # only the two paths
        assert "login" not in [k for k, v in app.autostart.items() if v == "x"]
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_first_run_wizard(qapp):
    """10.2: a computer without an engine opens the wizard by itself, once; the engine's progress; the first models."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp
    from app.ui.setup_view import DISMISSED

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.setup = {"needed": True, "answering": False, "folder": "C:/Users/u/AppData/Local/LocalChat/engines",
                        "engine": {"config_found": False}, "job": {"status": "idle"},
                        "cards": [{"name": "Radeon RX 9070", "vendor": "amd", "vram_gib": 16.0},
                                  {"name": "Intel(R) Graphics", "vendor": "intel", "vram_gib": 2.0}],
                        "build": {"build": "vulkan", "card": "Radeon RX 9070",
                                  "why": "видеокарта AMD или Intel: сборка с Vulkan"},
                        "builds": {"cuda-13": "NVIDIA, CUDA 13", "vulkan": "Vulkan (AMD, Intel, NVIDIA)",
                                   "cpu": "только процессор"},
                        "memory": {"ram_total_gib": 32.0, "commit_limit_gib": 36.0},
                        "page_file": {"gib": 4.0, "advice": "Файл подкачки — 4 ГБ."},
                        "pictures": {"build": "vulkan", "video": "slow",
                                     "why": "Radeon RX 9070: картинки 1024 × 1024 за секунды; видео здесь — только "
                                            "попробовать: десятки минут на ролик"}}  # fmt: skip
        app.attach(client, start_events=False)
        sheet = quick.window.findChild(QObject, "wizardSheet")
        wait_until(lambda: not app.bg.busy and sheet.property("opened"))  # opened by itself
        view = app.setup_view
        assert view.cards == ["Radeon RX 9070 — 16 ГБ видеопамяти", "Intel(R) Graphics — 2 ГБ видеопамяти"]
        assert view.build == "vulkan" and view.memoryText == "ОЗУ 32 ГБ · файл подкачки ≈ 4 ГБ"
        assert view.engineText.startswith("Движка для локальных моделей ещё нет") and view.pageAdvice
        assert view.picturesText == ("Картинки и видео: Radeon RX 9070: картинки 1024 × 1024 за секунды; видео здесь "
                                     "— только попробовать: десятки минут на ролик")  # fmt: skip
        view.setBuild("cpu")
        view.installEngine()
        wait_until(lambda: not app.bg.busy and view.jobStatus == "downloading")
        assert client.install_calls[-1] == ("engine", "cpu")
        job = {"status": "downloading", "build": "cpu", "done": 12_000_000, "total": 48_000_000,
               "step": "llama.cpp b200 (только процессор) и llama-swap v300"}  # fmt: skip
        app.on_event({"type": "setup.progress", "payload": {"job": job}})
        assert view.jobPercent == 25.0 and view.jobText == ("Скачиваю llama.cpp b200 (только процессор) и llama-swap "
                                                            "v300 — 12 МБ из 48 МБ")  # fmt: skip
        client.setup = {**client.setup, "needed": False, "answering": True, "job": {"status": "done"}}
        app.on_event({"type": "setup.changed", "payload": {"job": {"status": "done"}}})
        wait_until(lambda: not app.bg.busy and view.models and view.models[0]["name"])
        rows = view.models
        assert [(r["title"], r["offer"], r["canInstall"], r["installed"]) for r in rows] == [
            ("Разговоры", "Q8_0 · 8,0 ГБ", True, False), ("Код", "Q8_0 · 8,1 ГБ", True, True),
            ("Понимать картинки", "", False, False), ("Рисовать", "4,9 ГБ", True, False)]  # fmt: skip
        view.installModel("image")  # a picture model (29.3): its own install, the engine with it
        wait_until(lambda: not app.bg.busy and client.install_calls[-1][0] == "pictures")
        assert client.install_calls[-1] == ("pictures", {"id": "flux2-klein-4b"})
        view.installModel("chat")
        wait_until(lambda: not app.bg.busy and client.install_calls[-1][0] == "install")
        assert client.install_calls[-1][1]["repo"] == "ggml-org/gemma-4-E4B-it-GGUF"
        wait_until(lambda: not app.bg.busy and view.updateAvailable)
        assert view.updateText.startswith("llama.cpp b11800 — есть проверенная новее: b11899")
        view.updateEngine()
        wait_until(lambda: not app.bg.busy and client.install_calls[-1] == ("update", "checked"))
        view.dismiss()
        assert app.settings.value(DISMISSED, False, bool)
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_engine_fetched_by_itself_shows_in_the_status_bar_then_offers_a_model(qapp):
    """39.3 (2026-11-12, the plan: «ход скачивания простыми словами в строке состояния, без мастера; мастер
    открывается сам, когда движок готов, — на «Первая модель»»): the window asks the hub to look at what local models
    need when it comes (39.1); while the hub fetches the engine by itself the wizard stays closed and the status bar
    says how far it is; once the engine is in, the wizard opens by itself at its first models - once, «Позже» said
    before too: that was about installing the engine by hand."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp
    from app.ui.setup_view import DISMISSED

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.settings.setValue(DISMISSED, True)
        client = FakeClient()
        fetching = {"status": "downloading", "auto": True, "build": "cuda-13", "done": 0, "total": 0, "step": ""}
        client.setup = {**client.setup, "needed": True, "answering": False, "job": fetching}
        asked = []
        app.uiRequested.connect(asked.append)
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and ("check",) in client.install_calls and app.setup_view.loaded)
        sheet = quick.window.findChild(QObject, "wizardSheet")
        for _ in range(10):
            QApplication.processEvents()
        assert not sheet.property("opened") and "setup-first-run" not in asked  # no wizard while it fetches
        job = {**fetching, "done": 340_000_000, "total": 820_000_000}
        app.on_event({"type": "setup.progress", "payload": {"job": job}})
        status = app.setup_view.status
        assert status["text"] == "Скачиваю программу для локальных моделей… 340 МБ из 820 МБ"
        assert (status["short"], round(status["percent"], 2)) == ("340 МБ из 820 МБ", 0.41)
        wait_until(lambda: quick.window.findChild(QObject, "statusEngine").property("visible"))

        client.setup = {**client.setup, "needed": False, "answering": True, "job": {"status": "done", "auto": True}}
        app.on_event({"type": "setup.changed", "payload": {"job": {"status": "done", "auto": True}}})
        wait_until(lambda: not app.bg.busy and sheet.property("opened"))  # by itself, «Позже» or not
        assert asked.count("setup-first-model") == 1 and app.setup_view.status == {}
        sheet.close()
        app.on_event({"type": "setup.changed", "payload": {"job": {"status": "done", "auto": True}}})
        for _ in range(10):
            QApplication.processEvents()
        assert asked.count("setup-first-model") == 1  # once
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_window_asks_the_hub_to_look_one_question_at_a_time(qapp):
    """ВО24: the engine in, the window asked the hub to look (`load()`) and opened the wizard, which asked again as it
    opened (WizardSheet's onAboutToShow) - two looks at the hub together, and its scanner began two installs of Strata
    into the one folder. One question at a time now: a `load()` asked for while the hub has not answered goes once it
    has (the answer on its way may be older than what that `load()` was about). The mark goes on an answer and on a
    failure: a hub that failed once does not leave the wizard never asking again."""
    import threading

    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    gate = threading.Event()
    gate.set()
    count = threading.Lock()

    class SlowHub(FakeClient):
        looks, looking, together, fail = 0, 0, 0, False

        def setup_check(self):
            with count:
                self.looks += 1
                self.looking += 1
                self.together = max(self.together, self.looking)
            try:
                gate.wait(10)
                return super().setup_check()
            finally:
                with count:
                    self.looking -= 1

        def setup_state(self):
            if self.fail:
                raise HubError("хаб не ответил")
            return super().setup_state()

    def drawn():
        for _ in range(20):
            QApplication.processEvents()
            time.sleep(0.01)

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = SlowHub()
        app.attach(client, start_events=False)
        view = app.setup_view
        wait_until(lambda: not app.bg.busy and view.loaded)
        assert client.looks == 1
        sheet = quick.window.findChild(QObject, "wizardSheet")
        gate.clear()  # the hub looks for a while: the disk, the card
        app.on_event({"type": "setup.changed", "payload": {"job": {"status": "done", "auto": True}}})
        wait_until(lambda: sheet.property("opened"))  # by itself (39.3), asking as it opens
        drawn()
        assert (client.looks, client.together) == (2, 1)  # the old code: the wizard's question beside the event's
        view.load()
        drawn()
        assert (client.looks, client.together) == (2, 1)
        gate.set()
        wait_until(lambda: not app.bg.busy and client.looks == 3)  # the one that waited, after the answer
        drawn()
        assert client.looks == 3
        view.load()  # the hub has answered: asked at once
        wait_until(lambda: not app.bg.busy and client.looks == 4)
        client.fail = True
        view.load()
        wait_until(lambda: not app.bg.busy and client.looks == 5)
        client.fail = False
        view.load()  # after a failure too
        wait_until(lambda: not app.bg.busy and client.looks == 6)
        assert client.together == 1
        drawn()
        assert quick.warnings == []
    finally:
        gate.set()
        quick.close()


def test_the_wizard_waits_while_a_list_is_open(qapp):
    """2026-10-28: the wizard opening by itself does not take the keys from an open list (a comment being typed in an
    approval card): it opens once the list closes. Asked for from Settings, it opens at once."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        listed = quick.window.findChild(QObject, "approvalsList")
        sheet = quick.window.findChild(QObject, "wizardSheet")
        app.openUi("approvals")
        wait_until(lambda: listed.property("opened"))
        listed.property("contentItem").forceActiveFocus()  # the user types in it (a comment in a card)
        app.setup_view.openRequested.emit()  # the hub said: this computer needs the wizard
        for _ in range(20):
            QApplication.processEvents()
        assert not sheet.property("visible") and listed.property("opened")
        QMetaObject.invokeMethod(listed, "close")
        wait_until(lambda: sheet.property("opened"))
        QMetaObject.invokeMethod(sheet, "close")
        wait_until(lambda: not sheet.property("visible"))
        app.openUi("approvals")
        wait_until(lambda: listed.property("opened"))
        app.openUi("setup")  # from Settings or the command palette: the user asked
        wait_until(lambda: sheet.property("opened"))
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_wizard_says_which_llama_cpp_build_runs(qapp):
    """0.1.16, step 12в: the wizard says whether the llama.cpp build running is the one AFO was checked on, older
    («Обновить движок») or newer - AFO was not checked on it and replaces nothing by itself, «Поставить проверенную»
    puts the checked one back; a click answers at once, a second one sends nothing. The checked build gone from
    GitHub - the job says what was put instead."""
    import threading

    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    gate = threading.Event()

    class SlowHub(FakeClient):
        def setup_update(self, target="checked"):
            gate.wait(5)
            return super().setup_update(target)

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = SlowHub()
        client.build_info = {**client.build_info, "current": "b12318", "latest": "b12444", "state": "newer",
                             "newer": False, "newest_newer": True}  # fmt: skip
        app.attach(client, start_events=False)
        view = app.setup_view
        sheet = quick.window.findChild(QObject, "wizardSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: not app.bg.busy and sheet.property("opened") and view.updateText)

        def named(name):
            return quick.window.findChild(QObject, name)

        words = named("wizardUpdate").property("text")
        assert "не проверялась" in words, words  # the old code: «llama.cpp b12318 — самая новая сборка»
        assert words == ("llama.cpp b12318 — новее проверенной b11899: AFO на ней не проверялась. Сама AFO её не "
                         "заменит.")  # fmt: skip
        back = named("wizardCheckedEngine")
        assert back.property("visible") and back.property("text") == "Поставить проверенную b11899"
        assert not named("wizardUpdateEngine").property("visible")
        for _ in range(3):
            QMetaObject.invokeMethod(back, "clicked")
        QApplication.processEvents()
        assert not back.property("visible") and view.jobText == "Скачиваю сборку…"  # at once, the hub still silent
        gate.set()
        wait_until(lambda: not app.bg.busy and ("update", "checked") in client.install_calls)
        for _ in range(10):
            QApplication.processEvents()
        assert client.install_calls.count(("update", "checked")) == 1  # the second and third clicks sent nothing

        client.build_info = {**client.build_info, "current": "b11899", "state": "checked", "newest_newer": True}
        done = {"status": "done", "update": True, "tag": "b12444", "checked": "b11899", "unchecked": True}
        app.on_event({"type": "setup.changed", "payload": {"job": done}})
        assert view.jobText == ("Движок обновлён. Проверенной сборки b11899 на GitHub уже нет — поставлена b12444, "
                                "AFO на ней не проверялась.")  # fmt: skip
        wait_until(lambda: not app.bg.busy and "проверенная сборка" in view.updateText)
        assert view.updateText == "llama.cpp b11899 — проверенная сборка: AFO проверена на ней."
        assert not named("wizardCheckedEngine").property("visible") and not named("wizardUpdateEngine").property(
            "visible")  # fmt: skip
        assert quick.warnings == []
    finally:
        gate.set()
        quick.close()


def test_the_newest_llama_cpp_build_is_put_only_after_a_warning(qapp):
    """0.1.16, step 12г (the user's word, 2026-11-16): the newest llama.cpp build is put only by the person - the
    newest models sometimes need it; after a question that says AFO was not checked on it and the checked one stays
    beside it."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.build_info = {**client.build_info, "current": "b11899", "latest": "b12400", "state": "checked",
                             "newer": False, "newest_newer": True}  # fmt: skip
        app.attach(client, start_events=False)
        view = app.setup_view
        sheet = quick.window.findChild(QObject, "wizardSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: not app.bg.busy and sheet.property("opened") and view.updateText)

        def named(name):
            return quick.window.findChild(QObject, name)

        put = named("wizardNewestEngine")
        assert put is not None and put.property("visible")  # the old code: no such button - the newest can't be put
        assert put.property("text") == "Поставить самую новую"
        assert named("wizardNewest").property("text") == ("Новейшим моделям иногда нужна новая сборка llama.cpp. Самая "
                                                          "новая сейчас — b12400.")  # fmt: skip
        QMetaObject.invokeMethod(put, "clicked")
        wait_until(lambda: bool(app.question))
        assert app.question["title"] == "Поставить самую новую сборку llama.cpp?"
        assert app.question["confirm"] == "Поставить b12400" and "не проверялась" in app.question["text"]
        assert app.question["text"] == (
            "Сборка b12400 новее проверенной b11899: AFO на ней не проверялась, что-то может работать иначе. Она "
            "нужна, если новая модель не запускается на проверенной. Прежняя сборка останется рядом, вернуться можно "
            "кнопкой «Поставить проверенную». Поставить b12400?")  # fmt: skip
        app.answer(False)
        for _ in range(10):
            QApplication.processEvents()
        assert not any(c[0] == "update" for c in client.install_calls)  # «Отмена»: nothing
        QMetaObject.invokeMethod(put, "clicked")
        wait_until(lambda: bool(app.question))
        app.answer(True)
        wait_until(lambda: not app.bg.busy and ("update", "newest") in client.install_calls)
        assert [c for c in client.install_calls if c[0] == "update"] == [("update", "newest")]

        client.build_info = {**client.build_info, "newest_newer": False}  # nothing newer: no line, no button
        view.load()
        wait_until(lambda: not app.bg.busy and not view.newestAvailable)
        for _ in range(5):
            QApplication.processEvents()
        assert not named("wizardNewestEngine").property("visible") and not named("wizardNewest").property("visible")
        assert quick.warnings == []
    finally:
        quick.close()


def test_checking_the_system_and_collecting_the_logs(qapp):
    """10.6: «Проверить систему» runs when its sheet opens; «Собрать журналы» makes the report."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.openUi("check-system")
        sheet = quick.window.findChild(QObject, "checkSheet")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy and app.check_view.lines)
        view = app.check_view
        assert view.summary == "Стоит взглянуть: 1" and [r["tone"] for r in view.lines] == ["ok", "warn"]
        view.collect()
        wait_until(lambda: not app.bg.busy and view.report)
        assert app.flashText == "Журналы собраны: C:/data/reports/afo-report.zip"
        assert ("report",) in client.install_calls
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_level_of_a_task_and_the_cards_words(qapp):
    """10.x: a new task starts «Авто» unless the person chose otherwise; a running one changes its level; the card for
    acting in a program says what «for the task» covers."""
    from app.ui.approvals import approval_rows
    from app.ui.autonomy import LEVEL_KEY
    from app.ui.main import QuickApp

    rows = approval_rows([{"id": "a1", "tool": "screen_act", "kind": "command", "input": {"program": "Telegram"},
                           "preview": {"kind": "text", "text": "нажать"}}], projects={}, chats={})  # fmt: skip
    assert rows[0]["chatScope"] == "«Telegram» до конца задачи"
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.autonomy_view
        app.settings.remove(LEVEL_KEY)
        view.newTask()
        assert view.draft["autonomy"] == "free"  # «Авто» at first
        view.setField("autonomy", "plan")
        view.newTask()
        assert view.draft["autonomy"] == "plan"  # the person's last choice
        app.settings.remove(LEVEL_KEY)
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_agent_input_as_a_chat(qapp):
    """2026-10-28: the Agent mode works as a chat - the goal is typed in the input, its mode / model / projects /
    «when» / limits are chips with explanations; under a running task the same input answers the agent's question or
    gives it another limit, and the mode chip changes the running task's mode."""
    from PySide6.QtCore import QObject

    from app.ui.autonomy import AUTONOMY, LEVEL_KEY
    from app.ui.main import QuickApp

    assert [name for _id, name, _hint in AUTONOMY] == ["Полный", "Авто", "Сначала план", "Каждый шаг"]
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.run_list = [dict(AUTO_RUN), dict(RUN)]
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.autonomy_view.tasks)
        view = app.autonomy_view
        app.settings.remove(LEVEL_KEY)
        app.setMode("agent")
        view.newTask()
        for _ in range(10):
            QApplication.processEvents()
        assert not view.running and view.modeName == "Авто" and view.modeHint.startswith("Работает сам")
        modes = view.modes
        assert modes[0]["section"] and [m["name"] for m in modes[1:]] == ["Полный", "Авто", "Сначала план",
                                                                           "Каждый шаг"]  # fmt: skip
        assert modes[2]["selected"] and all(m["note"] for m in modes[1:])  # each mode explained; «Авто» at first
        # «Полный» asks nothing (33.4, D56): a bolt, and what it never does said in its hint
        assert modes[1]["icon"] == "bolt" and {m["icon"] for m in modes[2:]} == {"shield"}
        assert modes[1]["note"].startswith("Ничего не спрашивает") and "удаляющее и необратимое" in modes[1]["note"]
        assert "о новой программе спросит один раз" in modes[2]["note"]
        assert quick.window.findChild(QObject, "agentMode").property("iconName") == "shield"
        view.chooseMode("full")
        for _ in range(10):
            QApplication.processEvents()
        assert view.modeName == "Полный" and quick.window.findChild(QObject, "agentMode").property("iconName") == "bolt"
        view.chooseMode("free")
        limits = view.limitFields
        assert [f["id"] for f in limits] == ["done_when", "max_steps", "max_minutes", "budget_usd", "max_replans"]
        assert all(f["hint"] for f in limits)
        assert view.limitsText == "100 шагов · 60 мин · $1" and view.projectsText == "Без проектов"
        assert view.placeholder.startswith("Что сделать агенту?")
        assert quick.window.findChild(QObject, "agentMode").property("text") == "Авто"
        assert quick.window.findChild(QObject, "agentModeHint").property("text").startswith("«Авто» — Работает сам")
        view.chooseMode("each_step")  # no task running: the next task's mode, remembered
        assert view.draft["autonomy"] == "each_step" and app.settings.value(LEVEL_KEY) == "each_step"
        view.setField("model_id", "")
        assert view.submit("Посчитать строки") is False and view.error.startswith("Выберите модель")  # stays
        view.setField("model_id", app.modelId)
        assert view.submit("   ") is False
        assert view.submit(" Посчитать строки в README ") is True
        wait_until(lambda: not app.bg.busy and client.auto_calls)
        started = client.auto_calls[0]
        assert started[0] == "start" and started[1]["goal"] == "Посчитать строки в README"
        assert started[1]["autonomy"] == "each_step"

        view.select("auto1")  # running, with a question waiting
        wait_until(lambda: not app.bg.busy and view.task.get("planVersion") == 2)
        assert view.running and view.modeName == "Сначала план"  # the task's own mode
        assert view.placeholder.startswith("Ответ на вопрос агента")
        assert view.thread == []  # the waiting question is the card under the thread
        for _ in range(10):
            QApplication.processEvents()
        assert quick.window.findChild(QObject, "agentQuestion").property("visible")
        assert quick.window.findChild(QObject, "agentStop").property("visible")
        assert not quick.window.findChild(QObject, "agentModel").property("visible")  # a new task's chips hide
        assert view.submit("нет") is True
        wait_until(lambda: not app.bg.busy and app.flashText == "Ответ передан агенту")
        assert view.submit("И не трогай другие файлы") is True
        wait_until(lambda: not app.bg.busy and view.thread)
        assert [(r["who"], r["text"]) for r in view.thread] == [("you", "И не трогай другие файлы")]
        assert app.flashText == "Агент прочтёт это перед следующим шагом"
        view.chooseMode("free")  # a running task: its mode changes on the way
        wait_until(lambda: not app.bg.busy and ("autonomy", "auto1", "free") in client.auto_calls)
        assert ("message", "auto1", "нет") in client.auto_calls
        assert app.settings.value(LEVEL_KEY) == "each_step"  # the running task's mode is not the next task's
        app.settings.remove(LEVEL_KEY)
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_refusal_switch_for_a_model_and_a_new_task(qapp):
    """2026-10-28 (the user's word): a Strata model with a refusal vector gets «Снятие отказов» in its settings, and a
    new agent task gets its own switch - starting from how the model is set; a model without one shows none."""
    from PySide6.QtCore import QObject

    from app.ui import model_setup as ms
    from app.ui.main import QuickApp

    draft = ms.draft_of({"params": {"refusal_vector": False}})
    assert draft["refusal_vector"] == "off"
    assert ms.settings_of(draft, ["refusal_vector"]) == {"params": {"refusal_vector": False}}
    assert ms.settings_of({**draft, "refusal_vector": ""}, ["refusal_vector"]) == {}  # as the model is
    assert ms.settings_of(draft, ["temperature"]) == {}  # a model without the vector: not sent
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        vectored = {"id": "llama-swap/flash", "model_ref": "flash", "name": "Flash", "locality": "local", "prices": {},
                    "accepts": ["refusal_vector", "temperature"], "refusal_vector": False}  # fmt: skip
        client.models = lambda: [*MODELS, vectored]
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and "llama-swap/flash" in app.models)
        view = app.autonomy_view
        app.setMode("agent")
        view.newTask()
        view.setField("model_id", "llama-swap/coder")
        assert not view.refusalShown  # its abliteration is in its weights, or none: nothing to switch
        view.setField("model_id", "llama-swap/flash")
        for _ in range(10):
            QApplication.processEvents()
        chip = quick.window.findChild(QObject, "agentRefusal")
        assert view.refusalShown and chip.property("visible") and chip.property("text") == "Снятие отказов: выкл"
        items = view.refusalItems
        assert items[1]["name"] == "Как в настройках модели" and items[1]["note"] == "Сейчас там: выключено."
        assert (
            items[1]["selected"] and [i["id"] for i in items[2:]] == ["on", "off"] and all(i["note"] for i in items[1:])
        )
        view.chooseRefusal("on")
        assert view.refusalName == "Снятие отказов: вкл" and view.refusalItems[2]["selected"]
        assert view.submit("Ответь одним словом") is True
        wait_until(lambda: not app.bg.busy and client.auto_calls)
        assert (
            client.auto_calls[0][1]["refusal_vector"] is True
            and client.auto_calls[0][1]["model_id"] == "llama-swap/flash"
        )
        view.newTask()
        view.setField("model_id", "llama-swap/flash")
        view.chooseRefusal("model")
        from app.ui.autonomy import goal_body

        assert goal_body({**view._draft, "goal": "x"})["refusal_vector"] is None  # as the model is set
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_refusal_switch_in_a_chat(qapp):
    """2026-10-28 (the user's word): the chat input has «Снятие отказов» for a model with Strata's vector - each chat
    its own, starting from the model's setting; a new chat takes it with its first message, an open one at once."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        vectored = {"id": "llama-swap/flash", "model_ref": "flash", "name": "Flash", "locality": "local", "prices": {},
                    "accepts": ["refusal_vector", "temperature"], "refusal_vector": False}  # fmt: skip
        client.models = lambda: [*MODELS, vectored]
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and "llama-swap/flash" in app.models)
        app.setMode("chats")
        app.newChat()
        app.chooseModel("anthropic/claude-opus-5-5")
        assert not app.chatRefusalShown
        app.chooseModel("llama-swap/flash")
        for _ in range(10):
            QApplication.processEvents()
        chip = quick.window.findChild(QObject, "chatRefusal")
        assert app.chatRefusalShown and chip.property("visible") and chip.property("text") == "Снятие отказов: выкл"
        items = app.chatRefusalItems
        assert items[0]["section"].endswith("для этого чата") and items[1]["note"] == "Сейчас там: выключено."
        app.setChatRefusal("on")  # a chat not made yet: with its first message
        assert app.chatRefusalName == "Снятие отказов: вкл" and not [e for e in client.log if e[0] == "context"]
        app.send("привет")
        wait_until(lambda: not app.bg.busy and client.sent)
        assert ("context", "c2", {"refusal_vector": "on"}) in client.log and app.current == "c2"
        app.setChatRefusal("model")  # an open chat: saved at once
        wait_until(lambda: not app.bg.busy and ("context", "c2", {"refusal_vector": ""}) in client.log)
        assert app.chatRefusalName == "Снятие отказов: выкл"
        app.newChat()  # a new chat starts from the model's setting again
        assert app.chatRefusalName == "Снятие отказов: выкл" and app.chatRefusalItems[1]["selected"]
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_drawing_a_picture_in_the_window(qapp, tmp_path):
    """29.5 (D55): «Нарисовать» - the description from the chat's input, the shape, the picture as it is drawn,
    «Стоп», the result, «Сохранить как…», «Качественнее» and «Ещё вариант»."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        studio = quick.window.findChild(QObject, "studioView")  # 48.7а: a screen of its own, the fourth mode
        assert quick.window.findChild(QObject, "drawChip") is not None  # the chip in the chat's input
        assert not studio.property("visible")
        view.open("рыжая лиса в снегу")
        app.openUi("draw")
        wait_until(lambda: app.mode == "studio" and studio.property("visible") and not app.bg.busy and view.hasModels)
        quick.window.grabWindow()
        prompt = item_named(studio, "visualPrompt")
        assert prompt.property("text") == "рыжая лиса в снегу"  # the chip's words, in the Studio's description
        assert view.prompt == "рыжая лиса в снегу" and view.choice
        assert view.modelText == "FLUX.2 [klein] 4B · 1024 × 1024"  # «Быстрее»: the hub's default
        view.setShape("wide")
        assert view.modelText.endswith("1344 × 768")
        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        assert client.visual_calls[-1] == ("draw", {"prompt": "рыжая лиса в снегу", "model": "flux2-klein-4b",
                                                    "width": 1344, "height": 768, "seed": None})  # fmt: skip
        assert view.busy and view.pictureSource == ""
        job = {**client.visual_jobs_list[0], "status": "running"}
        app.on_event({"type": "visual.changed", "payload": {"job": job}})
        preview = base64.b64encode(PICTURE).decode()
        app.on_event({"type": "visual.progress", "payload": {"id": job["id"], "step": 2, "steps": 4,
                                                             "preview": preview}})  # fmt: skip
        assert view.statusText == "рисую: шаг 2 из 4" and view.percent == 50.0
        assert view.pictureSource.startswith("image://pictures/preview/")
        view.stop()
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1][0] == "cancel")
        assert client.visual_calls[-1] == ("cancel", job["id"])
        done = {**job, "status": "done", "seconds": 4.5, "file": f"2026-11/{job['id']}.png"}
        app.on_event({"type": "visual.changed", "payload": {"job": done}})
        wait_until(lambda: not app.bg.busy and view.done)
        assert view.pictureSource == f"image://pictures/job/{job['id']}" and view.statusText == "готово за 4,5 с"
        assert [r["id"] for r in view.recent] == [job["id"]] and view.recent[0]["chosen"]
        assert view.provider.requestImage(f"job/{job['id']}", QSize(), QSize()).width() == 32
        view.saveAs(str(tmp_path / "fox"))
        wait_until(lambda: not app.bg.busy)  # (Б12) written off the window's thread
        assert (tmp_path / "fox.png").read_bytes() == PICTURE
        view.setQuality("quality")
        assert view.modelText.startswith("Z-Image-Turbo")
        view.again()  # the same description, a new seed, the quality model
        wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 3)
        assert client.visual_calls[-1][1]["model"] == "z-image-turbo" and client.visual_calls[-1][1]["seed"] == -1
        failed = {**client.visual_jobs_list[0], "status": "failed", "error": "картинка вышла пустой"}
        app.on_event({"type": "visual.changed", "payload": {"job": failed}})
        assert view.statusText == "не вышло: картинка вышла пустой" and not view.busy

        # 29.4б: a picture that came out a rung lower says how; the rung remembered here shows before it is drawn
        tries = [{"model_id": "z-image-turbo", "width": 1344, "height": 768, "rung": "asked", "ok": False},
                 {"model_id": "z-image-turbo", "width": 672, "height": 384, "rung": "smaller", "ok": None}]  # fmt: skip
        lower = {**failed, "status": "running", "width": 672, "height": 384, "tries": tries[:1]}
        app.on_event({"type": "visual.changed", "payload": {"job": lower}})
        assert view.statusText == "не вышло — пробую меньшим размером, 672 × 384"
        app.on_event({"type": "visual.progress", "payload": {"id": lower["id"], "step": 1, "steps": 8}})
        assert view.statusText == "рисую: шаг 1 из 8 — меньшим размером, 672 × 384"
        app.on_event({"type": "visual.changed", "payload": {"job": {**lower, "status": "done", "seconds": 12.0,
                                                                    "tries": tries, "file": "x.png"}}})  # fmt: skip
        wait_until(lambda: not app.bg.busy and view.done)
        assert view.statusText == "готово за 12 с — меньшим размером, 672 × 384"
        flux = {**tries[1], "model_id": "flux2-klein-4b", "rung": "lighter"}
        lighter = {**lower, "status": "done", "seconds": 12.0, "model_id": "flux2-klein-4b",
                   "tries": [tries[0], {**tries[1], "ok": False}, flux]}  # fmt: skip
        app.on_event({"type": "visual.changed", "payload": {"job": lighter}})
        assert view.statusText == "готово за 12 с — моделью FLUX.2 [klein] 4B"
        client.visual_rungs = {"z-image-turbo": {"instead": "flux2-klein-4b"}, "flux2-klein-4b": {"pixels": 512 * 512}}
        client.visual_jobs_list[0] = lighter  # the hub's own row of it: the list read anew is the canvas's truth (А2)
        view.load()
        wait_until(lambda: not app.bg.busy and view.modelText.startswith("FLUX"))
        assert view.modelText == "FLUX.2 [klein] 4B · 672 × 384 — Z-Image-Turbo здесь не выходит"
        view.again()
        wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 4)
        assert client.visual_calls[-1][1] | {"seed": 0} == {"prompt": "рыжая лиса в снегу", "model": "flux2-klein-4b",
                                                           "width": 672, "height": 384, "seed": 0}  # fmt: skip
        view.setQuality("fast")
        assert view.modelText == "FLUX.2 [klein] 4B · 672 × 384 — крупнее здесь не выходит"
        # 29.4в: the card draws nothing here - the processor does, and the sheet says so before
        client.visual_rungs = {"flux2-klein-4b": {"instead": "flux2-klein-4b-cpu", "cpu_id": "flux2-klein-4b-cpu"}}
        view.load()
        wait_until(lambda: not app.bg.busy and "процессор" in view.modelText)
        assert view.modelText == "FLUX.2 [klein] 4B · 672 × 384 — рисует процессор: видеокарта здесь не вышла"
        cpu_try = {**tries[1], "model_id": "flux2-klein-4b-cpu", "rung": "cpu"}
        on_cpu = {**client.visual_jobs_list[0], "status": "done", "seconds": 12.0, "model_id": "flux2-klein-4b-cpu",
                  "tries": [{**tries[0], "model_id": "flux2-klein-4b"}, cpu_try]}  # fmt: skip
        app.on_event({"type": "visual.changed", "payload": {"job": on_cpu}})
        assert view.statusText == "готово за 12 с — процессором"
        view.again()
        wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 5)
        assert client.visual_calls[-1][1] | {"seed": 0} == {"prompt": "рыжая лиса в снегу",
                                                           "model": "flux2-klein-4b-cpu", "width": 672, "height": 384,
                                                           "seed": 0}  # fmt: skip

        # 29.6б «По картинке»: the picture shown, a file, a chat's picture - with how much to change it
        view.setQuality("quality")
        client.visual_rungs = {}
        view.load()
        wait_until(lambda: not app.bg.busy and view.modelText.startswith("Z-Image"))
        view._job = {**client.visual_jobs_list[0], "status": "done", "id": "v1"}
        view.provider.pictures["v1"] = PICTURE
        view.fromThis()
        assert view.hasSource and view.sourceSource.startswith("image://pictures/source/")
        assert view.strength == "some" and [s["id"] for s in view.strengths] == ["little", "some", "much"]
        assert view.modelText == "Z-Image-Turbo · по картинке"
        view.setStrength("much")
        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1][0] == "draw")
        spec = client.visual_calls[-1][1]
        assert (spec["from_job"], spec["strength"], spec["model"]) == ("v1", 0.85, "z-image-turbo")
        assert "width" not in spec and "height" not in spec  # the source's shape: the hub sizes it
        client.visual_jobs_list[0]["status"] = "done"
        app.on_event({"type": "visual.changed", "payload": {"job": client.visual_jobs_list[0]}})
        (tmp_path / "мой.png").write_bytes(PICTURE)
        view.chooseSource(QUrl.fromLocalFile(str(tmp_path / "мой.png")).toString())
        wait_until(lambda: not app.bg.busy)  # (Б12) the file is made a PNG off the window's thread
        assert view.hasSource
        view.again()
        wait_until(lambda: not app.bg.busy and "from_png" in client.visual_calls[-1][1])
        sent = QImage.fromData(base64.b64decode(client.visual_calls[-1][1]["from_png"]), "PNG")  # sent as PNG
        assert sent.size() == QSize(32, 32) and sent.pixel(5, 7) == QImage.fromData(PICTURE).pixel(5, 7)
        view.chooseSource(QUrl.fromLocalFile(str(tmp_path / "нет.png")).toString())
        wait_until(lambda: not app.bg.busy and app.flashText.startswith("Не открыть картинку: "))
        assert view.hasSource  # a file that is not there: the one chosen stays, the error said
        view.fromChat("ef" * 32)
        assert view.sourceSource == "image://pictures/blob/" + "ef" * 32
        view.clearSource()
        assert not view.hasSource and view.modelText.startswith("Z-Image-Turbo · ")
        view.fromChat("ef" * 32)
        client.visual_jobs_list[0]["status"] = "done"
        app.on_event({"type": "visual.changed", "payload": {"job": client.visual_jobs_list[0]}})
        view.draw()
        wait_until(lambda: not app.bg.busy and "from_blob" in client.visual_calls[-1][1])
        assert client.visual_calls[-1][1]["from_blob"] == "ef" * 32
        client.visual_jobs_list[0]["status"] = "done"  # (the fake took no picture drawn from another before: it ended)
        app.on_event({"type": "visual.changed", "payload": {"job": client.visual_jobs_list[0]}})
        view.clearSource()

        # 29.8б: a video - «Видео» beside «Картинка» once a video model is here; it plays from the hub's file
        assert not view.hasVideo
        client.visual_videos = [{"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832,
                                 "steps": 4, "cfg": 1.0}]  # fmt: skip
        view.load()
        wait_until(lambda: not app.bg.busy and view.hasVideo)
        assert [m["id"] for m in view.modes] == ["picture", "video", "audio"]  # (portion 5) «Аудио» too
        view.setMode("video")
        view.setShape("wide")
        view.setQuality("fast")
        assert view.modelText == "Wan2.2 TI2V 5B Turbo · 832 × 480 · 2 с"
        view.setLength("3")
        view.setQuality("quality")
        assert view.modelText == "Wan2.2 TI2V 5B Turbo · 1280 × 704 · 3 с"
        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1][0] == "video")
        assert client.visual_calls[-1][1] == {"prompt": "рыжая лиса в снегу", "model": "wan", "shape": "wide",
                                              "seconds": 3.0, "hd": True, "seed": None}  # fmt: skip
        filmed = client.visual_jobs_list[0]
        app.on_event({"type": "visual.changed", "payload": {"job": {**filmed, "status": "running"}}})
        assert view.statusText == "снимаю видео…" and view.busy
        clip = app.paths.media / "2026-11" / f"{filmed['id']}.webp"
        clip.parent.mkdir(parents=True, exist_ok=True)
        frame = QImage(32, 32, QImage.Format.Format_RGB32)
        frame.fill(Qt.GlobalColor.darkCyan)
        assert frame.save(str(clip), "WEBP")  # one frame stands for the engine's animated WebP
        finished = {**filmed, "status": "done", "seconds": 21.7, "file": f"2026-11/{filmed['id']}.webp"}
        app.on_event({"type": "visual.changed", "payload": {"job": finished}})
        assert view.done and view.videoFile == QUrl.fromLocalFile(str(clip)).toString()
        assert view.pictureSource == "" and view.statusText == "готово за 22 с"
        view.saveAs(str(tmp_path / "лиса.webp"))
        wait_until(lambda: not app.bg.busy and app.flashText.startswith("Сохранено: "))  # (Б12) copied off the thread
        assert (tmp_path / "лиса.webp").read_bytes() == clip.read_bytes()
        view.saveAs(QUrl.fromLocalFile(str(tmp_path / "лиса")).toString())  # 29.8в: MP4 unless WebP is chosen
        wait_until(lambda: not app.bg.busy and (tmp_path / "лиса.mp4").exists())
        assert (tmp_path / "лиса.mp4").read_bytes() == b"MP4 of " + filmed["id"].encode()
        assert any(r["id"] == filmed["id"] and r["video"] for r in view.recent)
        view.setMode("picture")

        # 29.6а: a picture a chat's model drew - in the chat, under its call
        blob = "cd" * 32
        client.histories["cp"] = {"id": "cp", "title": "Лиса", "busy": False, "projects": [], "messages": [
            {"id": 21, "role": "user", "model_id": None, "usage": None,
             "content": [{"type": "text", "text": "нарисуй лису"}]},
            {"id": 22, "role": "assistant", "model_id": "llama-swap/coder", "usage": None, "content": [
                {"type": "tool_call", "id": "g1", "name": "generate_image", "input": {"prompt": "a red fox"}}]},
            {"id": 23, "role": "tool", "model_id": None, "usage": None, "content": [
                {"type": "tool_result", "id": "g1", "name": "generate_image", "output": "Drawn: 640×384",
                 "error": False, "blob": blob, "media_type": "image/png", "size": 100}]},
            {"id": 24, "role": "assistant", "model_id": "llama-swap/coder", "usage": None,
             "content": [{"type": "text", "text": "Готово: лиса в снегу."}]}]}  # fmt: skip
        app.openChat("cp")
        wait_until(lambda: len(app.messages.rows) == 3)
        assert app.messages.rows[1]["tools"][0]["picture"] == f"image://pictures/blob/{blob}"
        wait_until(lambda: ("picture", blob) in client.visual_calls)  # the frame asked the hub for it
        assert view.provider.requestImage(f"blob/{blob}", QSize(), QSize()).width() == 32
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


COLOURS = [(255, 0, 0), (0, 200, 0), (0, 0, 255), (255, 255, 0), (0, 255, 255), (255, 0, 255), (128, 128, 128),
           (255, 128, 0), (0, 128, 255), (128, 0, 255), (64, 192, 64), (192, 64, 64)]  # fmt: skip


BAND = (16, 16, 16)  # each frame's left quarter: no frame is of one colour


def mjpeg_mp4(colours: list[tuple[int, int, int]], side: int = 32, fps: int = 8) -> bytes:
    """An MP4 of a frame a colour, a dark band at its left (48.12: the player's file). The hub's is H.264 that ffmpeg
    makes, and the tests run no ffmpeg; this is the same container - ISO MP4, each frame's time and place in its sample
    table - with JPEG frames Qt writes, and Qt's FFmpeg reads and seeks it as it does the hub's (the stand's ffmpeg
    reads it too: 12 frames, 1.5 s)."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor

    def box(kind: bytes, *parts: bytes) -> bytes:
        body = b"".join(parts)
        return struct.pack(">I", 8 + len(body)) + kind + body

    def full(kind: bytes, flags: int, *parts: bytes) -> bytes:
        return box(kind, struct.pack(">I", flags), *parts)

    def jpeg(colour: tuple[int, int, int]) -> bytes:
        image = QImage(side, side, QImage.Format.Format_RGB32)
        image.fill(QColor(*colour))
        for x in range(side // 4):
            for y in range(side):
                image.setPixelColor(x, y, QColor(*BAND))
        array = QByteArray()
        buffer = QBuffer(array)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "JPG", 95)
        return bytes(array.data())

    frames = [jpeg(c) for c in colours]
    scale, duration = fps * 1000, len(frames) * 1000  # a frame lasts 1000 units of `scale` a second
    matrix = struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
    ftyp = box(b"ftyp", b"isom", struct.pack(">I", 512), b"isomiso2mp41")
    offsets = [len(ftyp) + 8 + sum(len(f) for f in frames[:i]) for i in range(len(frames))]
    entry = box(b"jpeg", bytes(6), struct.pack(">H", 1), bytes(16), struct.pack(">HH", side, side),
                struct.pack(">II", 0x480000, 0x480000), bytes(4), struct.pack(">H", 1), bytes(32),
                struct.pack(">hh", 24, -1))  # fmt: skip
    stbl = box(b"stbl", full(b"stsd", 0, struct.pack(">I", 1), entry),
               full(b"stts", 0, struct.pack(">III", 1, len(frames), 1000)),
               full(b"stsc", 0, struct.pack(">IIII", 1, 1, 1, 1)),
               full(b"stsz", 0, struct.pack(">II", 0, len(frames)), *(struct.pack(">I", len(f)) for f in frames)),
               full(b"stco", 0, struct.pack(">I", len(frames)), *(struct.pack(">I", o) for o in offsets)))  # fmt: skip
    minf = box(b"minf", full(b"vmhd", 1, bytes(8)), box(b"dinf", full(b"dref", 0, struct.pack(">I", 1),
                                                                      full(b"url ", 1))), stbl)  # fmt: skip
    mdia = box(b"mdia", full(b"mdhd", 0, struct.pack(">IIIIHH", 0, 0, scale, duration, 0x55C4, 0)),
               full(b"hdlr", 0, bytes(4), b"vide", bytes(12), b"VideoHandler\x00"), minf)  # fmt: skip
    tkhd = full(b"tkhd", 3, struct.pack(">IIIII", 0, 0, 1, 0, duration), bytes(16), matrix,
                struct.pack(">II", side << 16, side << 16))  # fmt: skip
    mvhd = full(b"mvhd", 0, struct.pack(">IIIIIH", 0, 0, scale, duration, 0x10000, 0x100), bytes(10), matrix,
                bytes(24), struct.pack(">I", 2))  # fmt: skip
    return ftyp + box(b"mdat", *frames) + box(b"moov", mvhd, box(b"trak", tkhd, mdia))


def drawn(player) -> QImage:
    """What the window shows of a VideoPlayer's frame now - the picture drawn there, grabbed (48.12.7: the frames its
    VideoOutput was given were right, and the window, drawn by the CPU, showed its background)."""
    from PySide6.QtCore import QRectF

    frame = player.property("frame")
    box = player.mapRectToScene(QRectF(0, 0, player.width(), player.height()))
    if frame.isEmpty():  # no frame yet: the whole of it
        return player.window().grabWindow().copy(box.toAlignedRect())
    scale = min(box.width() / frame.width(), box.height() / frame.height())
    width, height = frame.width() * scale, frame.height() * scale
    fitted = QRectF(box.x() + (box.width() - width) / 2, box.y() + (box.height() - height) / 2, width, height)
    return player.window().grabWindow().copy(fitted.toAlignedRect().adjusted(1, 1, -1, -1))


def colours_in(image: QImage) -> list[tuple[int, int, int]]:
    """The colours that cover a picture: each one at least a tenth of it (a 24×24 grid, colours to 1/8)."""
    grid = [image.pixelColor(image.width() * (2 * i + 1) // 48, image.height() * (2 * j + 1) // 48)
            for i in range(24) for j in range(24)]  # fmt: skip
    counted = Counter((c.red() // 32, c.green() // 32, c.blue() // 32) for c in grid)
    return [colour for colour, n in counted.items() if n >= len(grid) / 10]


def apart(one: QImage, other: QImage) -> float:
    """How far two pictures are: the mean difference of a channel over a 16×16 grid, 0-255."""
    points = [(i, j) for i in range(16) for j in range(16)]
    total = 0
    for i, j in points:
        a = one.pixelColor(one.width() * (2 * i + 1) // 32, one.height() * (2 * j + 1) // 32)
        b = other.pixelColor(other.width() * (2 * i + 1) // 32, other.height() * (2 * j + 1) // 32)
        total += abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue())
    return total / (3 * len(points))


def shown_colour(player, down: float = 0.5) -> int | None:
    """Which of COLOURS a VideoPlayer shows now - its frame's middle (`down` its height), as the window draws it;
    None - none of them."""
    image = drawn(player)
    pixel = image.pixelColor(image.width() // 2, int(image.height() * down))
    rgb = (pixel.red(), pixel.green(), pixel.blue())
    near = min(range(len(COLOURS)), key=lambda i: sum(abs(a - b) for a, b in zip(COLOURS[i], rgb, strict=True)))
    return near if sum(abs(a - b) for a, b in zip(COLOURS[near], rgb, strict=True)) < 60 else None


def a_middle_frame_is_drawn(player) -> None:
    """The frame in the clip's middle is drawn: not of one colour and not the first (48.12.7: the live check saw the
    clip's first scene, then the background, the time going on)."""
    from PySide6.QtCore import Q_ARG, QMetaObject

    def at(ms: int, colour: int) -> QImage:  # the picture once that frame is drawn, or when 5 s are up
        QMetaObject.invokeMethod(player, "seek", Q_ARG("QVariant", ms))
        wait_until(lambda: abs(player.property("position") - ms) < 125)
        deadline = time.monotonic() + 5
        while shown_colour(player) != colour and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.01)
        return drawn(player)

    first = at(62, 0)  # the first frame's middle
    middle = at(6 * 125 + 62, 6)  # the middle one's
    assert len(colours_in(middle)) >= 2, colours_in(middle)  # the frame and its band
    assert apart(middle, first) > 40, apart(middle, first)
    assert shown_colour(player) == 6


def animated_clip(colours: list[tuple[int, int, int]], side: int = 32) -> bytes:
    """An animated WebP of a frame a colour, a tenth of a second each - as the engine's video is, which the player
    shows until its MP4 is there."""
    from PySide6.QtGui import QColor

    from tests.test_ffmpeg import animated_webp

    frames = []
    for colour in colours:
        image = QImage(side, side, QImage.Format.Format_ARGB32)
        image.fill(QColor(*colour))
        frames.append((image, 0, 0, False))
    return animated_webp(frames, side, side)


def plays_meanwhile(player) -> float:
    """Until its MP4 is there a video's WebP plays, read forward («Стабилизация» 2026-11-27, «в чате не работает
    воспроизведение видео»: its first frame stood still - for minutes the first time, while ffmpeg was fetched); how
    far into the clip it is, 0 to 1."""
    seen = set()
    deadline = time.monotonic() + 0.6  # the WebP is at its 6th frame
    while time.monotonic() < deadline:
        QApplication.processEvents()
        seen.add(shown_colour(player, 0.85))  # below what may lie over a card's top: a notice and its shadow
        time.sleep(0.02)
    assert len(seen - {None}) >= 3, seen
    assert player.property("playing") and item_named(player, "videoStill").property("currentFrame") > 0
    return player.property("at")


def takes_on(player, at: float) -> None:
    """Its MP4 there, the clip goes on from the frame the WebP was at (`at`, or later), not from its start - it began
    twice (48.12.8) -, and its time goes forward."""
    times = []
    deadline = time.monotonic() + 0.6
    while time.monotonic() < deadline:
        QApplication.processEvents()
        times.append(player.property("position"))
        time.sleep(0.02)
    assert player.property("playing") and times[0] >= at * player.property("duration") - 150, (at, times)
    assert times[-1] > times[0] and sum(b < a for a, b in itertools.pairwise(times)) <= 1, times  # once round, at most


def test_the_studios_player_goes_to_any_frame_and_keeps_none(qapp):
    """48.12 (48.7г's player, now Qt Multimedia's): the Studio plays the video's MP4 - the hub makes it from the WebP
    as it is filmed (48.12.8), an older one's the first time it is shown (Qt's FFmpeg reads the WebP but goes to no
    frame of it); until then the WebP's first frame stands still and the player says why it does not go - the WebP
    played meanwhile, then the MP4 from its start: the clip began twice (the live check) -, then the MP4 plays from
    its start on, no frame kept (AnimatedImage kept them all: 960×960×73 - 257 MiB). Then pause, any frame to go to
    - the one drawn is the one filmed there - its time, round again after the last; the Studio hidden, the clip let
    go. A real file, real QML, no screen; what the player shows is
    looked at in the window's picture, drawn as the window draws (48.12.7: its sink had each frame right, and the
    window showed its background)."""
    import threading

    from PySide6.QtCore import Q_ARG, QMetaObject, QObject
    from PySide6.QtMultimedia import QMediaPlayer

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.visual_videos = [{"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832,
                                 "steps": 4, "cfg": 1.0, "modes": ["text"]}]  # fmt: skip
        clip = app.paths.media / "2026-11" / "v9.webp"
        made, release = [], threading.Event()

        def mp4(job_id):  # the hub, making it (on the window's pool thread)
            made.append(job_id)
            release.wait(5)
            clip.with_suffix(".mp4").write_bytes(mjpeg_mp4(COLOURS))
            return clip.with_suffix(".mp4").read_bytes()

        client.visual_mp4 = mp4
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("лиса бежит")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.hasVideo)
        clip.parent.mkdir(parents=True, exist_ok=True)
        clip.write_bytes(animated_clip(COLOURS))  # the engine's animated WebP: a frame a colour
        done = {"id": "v9", "kind": "video", "prompt": "лиса бежит", "model_id": "wan", "status": "done",
                "seconds": 9.0, "width": 32, "height": 32, "frames": 12, "fps": 8, "seed": 1, "error": "",
                "file": "2026-11/v9.webp"}  # fmt: skip
        app.on_event({"type": "visual.changed", "payload": {"job": done}})
        view.pick("v9")
        studio = quick.window.findChild(QObject, "studioView")
        quick.window.grabWindow()
        video, player = item_named(studio, "visualVideo"), item_named(studio, "visualPlayer")
        wait_until(lambda: made == ["v9"])  # shown: the hub is asked for its MP4
        frames = item_named(video, "videoStill")
        assert view.videoFile == QUrl.fromLocalFile(str(clip)).toString() and view.videoMp4 == ""
        assert frames.property("source").toString() == view.videoFile and frames.property("cache") is False
        assert not item_named(player, "visualSeek").property("enabled")
        assert item_named(player, "visualTime").property("text") == view.videoNote != ""
        # «Стабилизация» 2026-11-27: the clip plays while its MP4 is made - what waits for it is the seeking
        assert view.videoNote == "готовлю перемотку… В первый раз AFO скачает ffmpeg (~86 МБ)"
        at = plays_meanwhile(video)
        release.set()
        wait_until(lambda: view.videoMp4 != "" and video.property("seekable"))
        takes_on(video, at)
        assert video.property("duration") == 1500 and view.videoNote == ""
        assert frames.property("source").toString() == ""  # the WebP let go
        media = video.findChild(QMediaPlayer)
        assert media.source() == QUrl.fromLocalFile(str(clip.with_suffix(".mp4")))
        QMetaObject.invokeMethod(video, "toggle")  # ‖
        assert video.property("held")
        a_middle_frame_is_drawn(video)
        for k in (5, 2, 9, 0, 11):  # a frame's middle: the frame filmed there is shown
            QMetaObject.invokeMethod(video, "seek", Q_ARG("QVariant", int((k + 0.5) * 125)))
            wait_until(lambda k=k: shown_colour(video) == k)
        quick.window.grabWindow()
        assert item_named(player, "visualTime").property("text") == "0:01 / 0:01"
        assert item_named(player, "visualSeek").property("value") == video.property("position") > 1375
        QMetaObject.invokeMethod(video, "toggle")  # ▶ from the last frame: round again
        wait_until(lambda: video.property("position") < 700 and media.playbackState() == QMediaPlayer.PlayingState)
        app.setMode("chats")  # the Studio hidden: the clip let go
        wait_until(lambda: media.source().isEmpty())
        app.setMode("studio")
        wait_until(lambda: not media.source().isEmpty() and video.property("playing"))

        # «Стабилизация» from 48.12 (2026-11-27): the window in the tray or minimized - the clip went on playing and
        # decoding; now it pauses where it is, the clip kept, and goes on from there when the window is back
        source = media.source()
        quick.window.hide()  # the cross: into the tray
        wait_until(lambda: media.playbackState() == QMediaPlayer.PausedState)  # on the old code it plays on
        at = media.position()
        for _ in range(30):
            QApplication.processEvents()
            time.sleep(0.01)
        assert media.position() == at and media.source() == source and not video.property("playing")
        assert not video.property("held")  # not the person's pause: ▶ is not asked for
        quick.window.show()
        wait_until(lambda: media.playbackState() == QMediaPlayer.PlayingState and video.property("playing"))
        assert media.source() == source  # the same clip, not loaded again
        quick.window.showMinimized()
        wait_until(lambda: media.playbackState() == QMediaPlayer.PausedState)
        quick.window.showNormal()
        wait_until(lambda: media.playbackState() == QMediaPlayer.PlayingState)
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_chats_video_card_plays_on_the_same_player_and_keeps_no_frames(qapp):
    """48.12: a video a chat's model filmed - its card under the call played the chat's copy in an AnimatedImage that
    kept every frame in full (960×960×73 - 257 MiB a card, shown at 420 points) and had no controls; it is the
    Studio's player now: the chat's copy's first frame stands still until the hub has made its MP4 - as the video is
    filmed (48.12.8), an older one's when shown -, then the MP4 plays from its start, once - pause, any frame, its
    time; the chat hidden, the clip let go. The frame is looked at in the window's picture (48.12.7)."""
    import threading

    from PySide6.QtCore import Q_ARG, QMetaObject
    from PySide6.QtMultimedia import QMediaPlayer

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        blob = "ab" * 32
        copy = app.paths.blobs / blob
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(animated_clip(COLOURS))  # the engine's animated WebP the chat keeps
        made, release = [], threading.Event()

        def mp4(name):  # the hub, making it from the chat's copy
            made.append(name)
            release.wait(5)
            (app.paths.blobs / f"{name}.mp4").write_bytes(mjpeg_mp4(COLOURS))
            return b""

        client.visual_picture_mp4 = mp4
        client.histories["cv"] = {"id": "cv", "title": "Лиса", "busy": False, "projects": [], "messages": [
            {"id": 31, "role": "user", "model_id": None, "usage": None,
             "content": [{"type": "text", "text": "сними лису"}]},
            {"id": 32, "role": "assistant", "model_id": "llama-swap/coder", "usage": None, "content": [
                {"type": "tool_call", "id": "f1", "name": "generate_video", "input": {"prompt": "a fox"}}]},
            {"id": 33, "role": "tool", "model_id": None, "usage": None, "content": [
                {"type": "tool_result", "id": "f1", "name": "generate_video", "output": "Filmed: 32×32, 1.5 s",
                 "error": False, "blob": blob, "media_type": "image/webp", "size": copy.stat().st_size}]},
            {"id": 34, "role": "assistant", "model_id": "llama-swap/coder", "usage": None,
             "content": [{"type": "text", "text": "Готово."}]}]}  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.openChat("cv")
        wait_until(lambda: len(app.messages.rows) == 3 and made == [blob])  # shown: the hub is asked for its MP4
        quick.window.grabWindow()
        card = item_named(quick.window.contentItem(), "toolVideo")
        player = item_named(card, "toolVideoPlayer")
        frames = item_named(player, "videoStill")
        assert frames.property("source").toString() == QUrl.fromLocalFile(str(copy)).toString()
        assert frames.property("cache") is False  # read as it goes, not kept
        assert not item_named(card, "toolVideoSeek").property("enabled")
        assert item_named(card, "toolVideoTime").property("text") == app.visual_view.chatVideos[blob]["note"] != ""
        at = plays_meanwhile(player)
        release.set()
        wait_until(lambda: player.property("seekable"))
        takes_on(player, at)
        media = player.findChild(QMediaPlayer)
        assert media.source() == QUrl.fromLocalFile(str(app.paths.blobs / f"{blob}.mp4"))
        assert player.property("duration") == 1500 and frames.property("source").toString() == ""
        QMetaObject.invokeMethod(player, "toggle")  # ‖
        a_middle_frame_is_drawn(player)
        for k in (7, 3):
            QMetaObject.invokeMethod(player, "seek", Q_ARG("QVariant", int((k + 0.5) * 125)))
            wait_until(lambda k=k: shown_colour(player) == k)
        assert item_named(card, "toolVideoTime").property("text") == "0:00 / 0:01"
        assert card.property("height") > 100  # its frame's shape: a square under the call
        app.setMode("studio")  # the chat hidden: the clip let go
        wait_until(lambda: media.source().isEmpty())
        app.setMode("chats")
        wait_until(lambda: not media.source().isEmpty())
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_chats_video_scrolled_out_of_sight_pauses_and_goes_on_from_there(qapp):
    """«Стабилизация» 2026-11-27, «лаги при прокрутке»: the chat keeps its rows laid out 20000px around the screen,
    and a video's card there went on decoding and painting its frames on the window's thread (the window's log had
    `video_surface.py paint` among its stalls). Scrolled away - its WebP, then its MP4 - it pauses; back in sight it
    goes on from where it was, not from its start; paused by the person, it stays paused."""
    import threading

    from PySide6.QtCore import QMetaObject
    from PySide6.QtMultimedia import QMediaPlayer

    from app.ui.main import QuickApp

    def walk(item):
        yield item
        for child in item.childItems():
            yield from walk(child)

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        blob = "cd" * 32
        copy = app.paths.blobs / blob
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(animated_clip(COLOURS))
        release = threading.Event()

        def mp4(name):
            release.wait(10)
            (app.paths.blobs / f"{name}.mp4").write_bytes(mjpeg_mp4(COLOURS))
            return b""

        client.visual_picture_mp4 = mp4
        long = "\n\n".join(f"Абзац {n}: " + "слова ответа " * 30 for n in range(8))
        client.histories["cv"] = {"id": "cv", "title": "Лиса", "busy": False, "projects": [], "messages": [
            {"id": 31, "role": "user", "model_id": None, "usage": None,
             "content": [{"type": "text", "text": "сними лису"}]},
            {"id": 32, "role": "assistant", "model_id": "llama-swap/coder", "usage": None, "content": [
                {"type": "tool_call", "id": "f1", "name": "generate_video", "input": {"prompt": "a fox"}}]},
            {"id": 33, "role": "tool", "model_id": None, "usage": None, "content": [
                {"type": "tool_result", "id": "f1", "name": "generate_video", "output": "Filmed: 32×32, 1.5 s",
                 "error": False, "blob": blob, "media_type": "image/webp", "size": copy.stat().st_size}]},
            *({"id": 40 + n, "role": "assistant", "model_id": "llama-swap/coder", "usage": None,
               "content": [{"type": "text", "text": long}]} for n in range(6))]}  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        quick.window.resize(1280, 820)
        app.openChat("cv")
        wait_until(lambda: len(app.messages.rows) == 8)
        quick.window.grabWindow()
        chat = next(i for i in walk(quick.window.contentItem()) if i.metaObject().className().startswith("ChatView"))
        player = item_named(chat, "toolVideoPlayer")
        frames = item_named(player, "videoStill")

        def scroll(top):
            chat.setProperty("follow", False)
            chat.setProperty("contentY", top)
            for _ in range(10):
                QApplication.processEvents()

        def frame_stays():
            first = frames.property("currentFrame")
            deadline = time.monotonic() + 0.5
            while time.monotonic() < deadline:
                QApplication.processEvents()
                time.sleep(0.02)
            return frames.property("currentFrame") == first

        bottom = chat.property("contentHeight") - chat.property("height")
        assert bottom > 3000  # the card far above the screen, its row still laid out
        scroll(-chat.property("topMargin"))
        plays_meanwhile(player)  # in sight: the WebP plays
        scroll(bottom)
        assert item_named(chat, "toolVideoPlayer") is player and not player.property("playing") and frame_stays()
        at = frames.property("currentFrame")
        scroll(-chat.property("topMargin"))
        assert frames.property("currentFrame") >= at  # on from where it stood
        wait_until(lambda: player.property("playing") and frames.property("currentFrame") > at)

        release.set()  # its MP4 there: it plays it, then scrolled away it pauses it
        wait_until(lambda: player.property("seekable") and player.property("playing"))
        media = player.findChild(QMediaPlayer)
        scroll(bottom)
        wait_until(lambda: media.playbackState() == QMediaPlayer.PlaybackState.PausedState)
        kept = player.property("position")
        assert not player.property("playing")
        scroll(-chat.property("topMargin"))
        wait_until(lambda: media.playbackState() == QMediaPlayer.PlaybackState.PlayingState)
        assert player.property("position") >= kept - 150
        QMetaObject.invokeMethod(player, "toggle")  # paused by the person: in sight again it stays so
        scroll(bottom)
        scroll(-chat.property("topMargin"))
        assert player.property("held") and media.playbackState() == QMediaPlayer.PlaybackState.PausedState
        assert quick.warnings == []
    finally:
        quick.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_the_slider_dragged_to_the_middle_shows_the_frames_on_its_way(qapp, tmp_path):
    """48.12.8 (the live check: seeking jerked), measured on the stand's 960×960 clip as the window plays it: a seek
    alone took 15-20 ms (11 with each frame a key frame), but the slider asks for a time at each move of the mouse -
    each 4 ms at this computer's 240 Hz screens - and each one asked of the player dropped the one it was going to:
    dragged across the clip it drew 2 frames in 1.9 s, up to 1.5 s behind the slider. A clip as the hub makes it (a
    real ffmpeg, the hub's arguments), the Studio's player, the slider dragged by the mouse from the start to the
    middle, a move each 4 ms: the frames on the way are drawn - a third of them at least - none more than 0.4 s
    behind the slider, the middle one 0.3 s after the mouse stops at most (with the fix: each frame, 0.15 s at most)."""
    import subprocess
    from pathlib import Path

    from PySide6.QtCore import QMetaObject, QObject, QPoint, QPointF
    from PySide6.QtTest import QTest

    from app.ui.main import QuickApp
    from hub import ffmpeg

    program = Path(shutil.which("ffmpeg"))
    source, made = tmp_path / "source.avi", tmp_path / "made.mp4"
    subprocess.run([str(program), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=960x960:rate=24:duration=3", "-c:v", "mjpeg", "-q:v", "5", str(source)],
                   check=True, timeout=120)  # fmt: skip
    ffmpeg.to_mp4(program, source, made)
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.visual_videos = [{"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832,
                                 "steps": 4, "cfg": 1.0, "modes": ["text"]}]  # fmt: skip
        clip = app.paths.media / "2026-11" / "v9.webp"
        clip.parent.mkdir(parents=True, exist_ok=True)
        clip.write_bytes(animated_clip(COLOURS[:2]))
        shutil.copyfile(made, clip.with_suffix(".mp4"))  # the hub made it as it was filmed
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("лиса бежит")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.hasVideo)
        done = {"id": "v9", "kind": "video", "prompt": "лиса бежит", "model_id": "wan", "status": "done",
                "seconds": 9.0, "width": 960, "height": 960, "frames": 72, "fps": 24, "seed": 1, "error": "",
                "file": "2026-11/v9.webp"}  # fmt: skip
        app.on_event({"type": "visual.changed", "payload": {"job": done}})
        view.pick("v9")
        window = quick.window
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        video, player = item_named(studio, "visualVideo"), item_named(studio, "visualPlayer")
        wait_until(lambda: video.property("seekable"), 10)
        seen = []  # (when, the time of the frame the player gave, ms)
        item_named(video, "videoOutput").property("videoSink").videoFrameChanged.connect(
            lambda frame: seen.append((time.monotonic(), frame.startTime() / 1000))
        )
        QMetaObject.invokeMethod(video, "toggle")  # ‖
        wait_until(lambda: not video.property("playing"))
        slider = item_named(player, "visualSeek")

        def at(fraction: float) -> QPoint:
            point = slider.mapToScene(QPointF(10 + (slider.width() - 20) * fraction, slider.height() / 2))
            return QPoint(round(point.x()), round(point.y()))

        left = Qt.MouseButton.LeftButton
        QTest.mousePress(window, left, Qt.KeyboardModifier.NoModifier, at(0))
        deadline = time.monotonic() + 0.3
        while time.monotonic() < deadline:
            QApplication.processEvents()
        seen.clear()
        behind = []
        for i in range(1, 251):  # a second, a move each 4 ms
            QTest.mouseMove(window, at(0.5 * i / 250))
            deadline = time.monotonic() + 0.004
            while time.monotonic() < deadline:
                QApplication.processEvents()
            if seen:
                behind.append(slider.property("value") - seen[-1][1])
        stopped = time.monotonic()
        wanted = slider.property("value")
        while time.monotonic() - stopped < 1 and not (seen and abs(seen[-1][1] - wanted) <= 42):
            QApplication.processEvents()
        QTest.mouseRelease(window, left, Qt.KeyboardModifier.NoModifier, at(0.5))
        shown = {round(ms) for _when, ms in seen}
        assert len(shown) >= 12, (len(shown), sorted(shown))  # of the 36 on the way
        assert behind and max(behind) <= 400, max(behind)
        assert abs(seen[-1][1] - wanted) <= 42 and seen[-1][0] - stopped <= 0.3, (wanted, seen[-1], stopped)
        assert 1400 <= wanted <= 1600
    finally:
        quick.close()


def test_a_video_whose_mp4_cannot_be_made_plays_its_webp(qapp):
    """48.12.8: the WebP stands still only until its MP4 is there - none made (no ffmpeg fetched: no network), the
    player plays the WebP as it is read, once, without seeking, and says why."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.visual_videos = [{"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832,
                                 "steps": 4, "cfg": 1.0, "modes": ["text"]}]  # fmt: skip
        clip = app.paths.media / "2026-11" / "v9.webp"

        def mp4(job_id):
            raise HubError("ffmpeg не скачался: нет сети")

        client.visual_mp4 = mp4
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("лиса бежит")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.hasVideo)
        clip.parent.mkdir(parents=True, exist_ok=True)
        clip.write_bytes(animated_clip(COLOURS))
        done = {"id": "v9", "kind": "video", "prompt": "лиса бежит", "model_id": "wan", "status": "done",
                "seconds": 9.0, "width": 32, "height": 32, "frames": 12, "fps": 8, "seed": 1, "error": "",
                "file": "2026-11/v9.webp"}  # fmt: skip
        app.on_event({"type": "visual.changed", "payload": {"job": done}})
        view.pick("v9")
        studio = quick.window.findChild(QObject, "studioView")
        quick.window.grabWindow()
        video, player = item_named(studio, "visualVideo"), item_named(studio, "visualPlayer")
        wait_until(lambda: "без перемотки" in view.videoNote and "нет сети" in view.videoNote)
        assert view.videoMp4 == view.videoFile  # the WebP itself
        frames = item_named(video, "videoStill")
        wait_until(lambda: frames.property("currentFrame") >= 3)  # it plays
        assert video.property("playing") and not video.property("seekable")
        assert item_named(player, "visualTime").property("text") == view.videoNote
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


PLAYS = """
import os, sys
from PySide6.QtCore import QElapsedTimer, QUrl, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from app.ui.main import use_software_rendering
use_software_rendering()
said = []
qInstallMessageHandler(lambda kind, context, text: said.append(text))
app = QGuiApplication([])
engine = QQmlEngine()
component = QQmlComponent(engine)
component.setData(("import QtQuick\\nimport QtMultimedia\\nItem { MediaPlayer { source: '%s'; videoOutput: o; "
                   "Component.onCompleted: play() }\\n VideoOutput { id: o } }" % sys.argv[1]).encode(), QUrl())
root = component.create()
timer = QElapsedTimer()
timer.start()
while timer.elapsed() < 3000 and not any("HW decoder" in s for s in said):
    app.processEvents()
print(repr(os.environ["QT_FFMPEG_DECODING_HW_DEVICE_TYPES"]), said)
"""


def test_the_window_decodes_a_video_on_the_cpu(monkeypatch, tmp_path):
    """48.12: Qt's FFmpeg decodes on the graphics card (d3d11va) unless told otherwise - the card's VRAM and decoder
    are the models' and the games' (D3: the window draws on the CPU), and the window took +178 MiB with the 960×960
    clip playing, +74 decoded by the CPU. The window gives it a list of no devices, ",": an empty value Windows drops,
    and "none" Qt warned of in the stand window's log at its start («Unknown hw device type»). A player in a process
    of its own, started as the window starts, finds no device and says nothing else of it; one the person set stays."""
    import subprocess
    import sys

    from app.ui import main

    clip = tmp_path / "clip.mp4"
    clip.write_bytes(mjpeg_mp4(COLOURS[:3]))
    env = {k: v for k, v in os.environ.items() if k != main.VIDEO_DECODING_ENV}
    done = subprocess.run([sys.executable, "-c", PLAYS, QUrl.fromLocalFile(str(clip)).toString()], env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=60, check=True)  # fmt: skip
    said = done.stdout.strip().splitlines()[-1]
    assert said.startswith("',' [") and "No HW decoder found" in said and "Unknown hw device" not in said, said
    monkeypatch.setenv(main.VIDEO_DECODING_ENV, "d3d11va")
    main.use_software_rendering()
    assert os.environ[main.VIDEO_DECODING_ENV] == "d3d11va"


def test_the_studios_queue_and_gallery(qapp):
    """48.7в: while one picture is drawn another goes into the hub's queue («В очередь») without taking the canvas; the
    queue shows each job with how far it is and ✕ to cancel it; the gallery - pictures and videos, all of them or only
    one kind; a click puts one on the canvas."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.visual_videos = [{"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832,
                                 "steps": 4, "cfg": 1.0, "modes": ["text"]}]  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("рыжая лиса")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.hasModels and view.hasVideo)
        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        first = client.visual_jobs_list[0]
        assert view.busy
        view.setMode("video")
        view.draw()  # the first still drawn: the video goes into the queue («В очередь», Enter)
        wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 2)
        second = client.visual_jobs_list[0]
        assert client.visual_calls[-1][0] == "video" and view._job["id"] == first["id"]  # the canvas keeps the first
        app.on_event({"type": "visual.changed", "payload": {"job": {**first, "status": "running"}}})
        app.on_event({"type": "visual.progress", "payload": {"id": second["id"], "step": 1, "steps": 4}})
        assert [(q["id"], q["kind"], q["percent"]) for q in view.queue] == [
            (second["id"], "video", 25.0), (first["id"], "image", 0.0)]  # fmt: skip
        assert view.queue[0]["words"] == "снимаю: шаг 1 из 4" and view.queue[1]["words"] == "рисую"
        view.cancelJob(second["id"])
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1] == ("cancel", second["id"]))

        done = {**first, "status": "done", "file": f"2026-11/{first['id']}.png"}
        app.on_event({"type": "visual.changed", "payload": {"job": done}})
        wait_until(lambda: not app.bg.busy and view.recent)
        app.on_event({"type": "visual.changed", "payload": {"job": {**second, "status": "cancelled"}}})
        assert view.queue == [] and [r["id"] for r in view.recent] == [first["id"]]
        assert [f["id"] for f in view.galleryFilters] == ["all", "image", "video"]
        view.setGallery("video")
        assert view.recent == []
        view.setGallery("image")
        assert [r["id"] for r in view.recent] == [first["id"]]
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_picture_or_a_video_that_did_not_come_out_is_asked_again_by_a_click(qapp):
    """The user's word at 48.10: a Studio job the hub's restart failed («хаб перезапускался — картинка не нарисована»)
    had no button under it at all - those under the frame were only for one done. Now «Повторить» is there: the same
    description and seed, asked again; the buttons of one done are not (nothing to save or improve). A video the
    same. Real QML, mouse clicks."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text"], "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        for one in client.program_list:
            one["fresh"] = False  # the question about a new program would cover the Studio's top
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("рыжая лиса в снегу")
        app.openUi("draw")
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        wait_until(lambda: studio.property("visible") and not app.bg.busy and view.hasModels)
        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        job = client.visual_jobs_list[0]
        failed = {**job, "status": "failed", "error": "хаб перезапускался — картинка не нарисована"}
        app.on_event({"type": "visual.changed", "payload": {"job": failed}})
        assert view.statusText == "не вышло: хаб перезапускался — картинка не нарисована" and view.failed
        retry = item_named(studio, "visualRetry")
        assert retry is not None and retry.property("visible")  # on the old code: no such button
        for name in ("visualAgain", "visualSave", "visualDelete", "visualImprove"):
            assert not item_named(studio, name).property("visible"), name
        view.setPrompt("другое описание")  # typed meanwhile: the one that failed is asked again, not this
        click(window, retry)
        wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 2)
        assert client.visual_calls[-1] == ("draw", {**client.visual_calls[0][1], "seed": 7})  # its seed, as it was
        assert client.visual_calls[-1][1]["prompt"] == "рыжая лиса в снегу" and view.busy and not view.failed
        again = {**client.visual_jobs_list[0], "status": "failed", "error": "картинка вышла пустой"}
        app.on_event({"type": "visual.changed", "payload": {"job": again}})

        view.setMode("video")  # a picture that failed is not asked again as a video
        assert not view.failed and not item_named(studio, "visualRetry").property("visible")
        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1][0] == "video")
        video = {**client.visual_jobs_list[0], "status": "failed", "error": "хаб перезапускался — видео не снято"}
        app.on_event({"type": "visual.changed", "payload": {"job": video}})
        assert view.failed and item_named(studio, "visualRetry").property("visible")
        click(window, item_named(studio, "visualRetry"))
        wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 4)
        assert client.visual_calls[-1][0] == "video" and client.visual_calls[-1][1]["seed"] == 7
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_canvas_follows_the_hub_after_it_restarted(qapp):
    """The Studio's audit, А2: the hub restarted while a picture was drawn - it fails such jobs in its base with no
    event (`Visual.start`) -, and the canvas stayed «рисую…» for ever: only events changed the job on it, the list
    read anew went to «Последние» alone, and the answer of «Стоп» - the job as it is - was dropped with any error.
    «Последние» did not open, «Повторить» did not appear; only a restart of the window helped. Now the list read
    anew and the answer of «Стоп» are the canvas's truth too, what the hub refuses is said, and a job it does not
    know any more leaves the canvas. Real QML, clicks."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        for one in client.program_list:
            one["fresh"] = False  # the question about a new program would cover the Studio's top
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("рыжая лиса в снегу")
        app.openUi("draw")
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        wait_until(lambda: studio.property("visible") and not app.bg.busy and view.hasModels)
        button = item_named(studio, "visualDraw")
        lost = "хаб перезапускался — картинка не нарисована"

        def drawing():
            """«Нарисовать» clicked and the picture being drawn, as the hub's events say; the hub's row of it."""
            calls = len(client.visual_calls)
            assert button.property("text") == "Нарисовать"
            click(window, button)
            wait_until(lambda: not app.bg.busy and len(client.visual_calls) == calls + 1)
            job = {**client.visual_jobs_list[0], "status": "running", "updated_at": f"2026-12-05T10:0{calls}:01.000Z"}
            client.visual_jobs_list[0] = job
            send(app, "visual.changed", {"job": job})
            send(app, "visual.progress", {"id": job["id"], "step": 2, "steps": 4})
            assert view.busy and view.statusText == "рисую: шаг 2 из 4" and button.property("text") == "Стоп"
            return job

        def restarted(job):
            """The hub restarted: the job is failed in its base, and no event says so."""
            at = next(i for i, j in enumerate(client.visual_jobs_list) if j["id"] == job["id"])
            client.visual_jobs_list[at] = {**job, "status": "failed", "error": lost,
                                           "updated_at": job["updated_at"].replace(":01.", ":30.")}  # fmt: skip

        first = drawing()
        restarted(first)
        app.reload_all()  # the window found the hub again
        wait_until(lambda: not app.bg.busy)
        assert not view.busy and view.failed  # on the old code: «рисую» for ever
        assert view.statusText == f"не вышло: {lost}" and view.percent == 0.0 and view.queue == []
        window.grabWindow()
        assert item_named(studio, "visualRetry").property("visible") and button.property("text") == "Нарисовать"

        second = drawing()  # the hub restarted again, the window did not notice: «Стоп» is answered with the job
        restarted(second)
        click(window, button)
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1] == ("cancel", second["id"]))
        assert not view.busy and view.failed and view.statusText == f"не вышло: {lost}"

        third = drawing()  # «Стоп» the hub did not take: said

        def silent(job_id):
            raise HubError("хаб не отвечает (timed out)")

        client.visual_cancel = silent
        click(window, button)
        wait_until(lambda: not app.bg.busy and app.flashText != "")
        assert app.flashText == "Не остановить: хаб не отвечает (timed out)" and view.busy

        def unknown(job_id):
            raise HubError("нет такой картинки", status=404)

        client.visual_cancel = unknown  # deleted in the hub meanwhile: it leaves the canvas and the queue
        click(window, button)
        wait_until(lambda: not app.bg.busy and not view.busy)
        assert view.statusText == "" and third["id"] not in [q["id"] for q in view.queue]
        assert button.property("text") == "Нарисовать" and quick.warnings == []
    finally:
        quick.close()


def test_an_older_answer_does_not_undo_what_an_event_said_of_a_job(app):
    """The Studio's audit, А2: the hub's answers come to the window after its events may have said more. The answer
    to «Нарисовать» («в очереди») put over «рисую» that came first; the list of the latest read anew replaced a job
    that ended meanwhile by its older row, dropped one begun meanwhile and brought back one deleted meanwhile. Now a
    job is taken only if it is not older than what is known of it (`updated_at`), and what came while the list was
    on its way stays."""
    client, view = app.client, app.visual_view
    view.open("рыжая лиса")
    wait_until(lambda: not app.bg.busy and view.hasModels)
    draw = client.visual_draw

    def stamped(spec):
        made = draw(spec)
        made["job"]["updated_at"] = "2026-12-05T10:00:00.000Z"
        return made

    client.visual_draw = stamped
    view.draw()
    row = {"id": "v1", "prompt": "рыжая лиса", "model_id": "flux2-klein-4b", "width": 1024, "height": 1024, "seed": 7,
           "error": "", "seconds": None, "file": ""}  # fmt: skip
    running = {**row, "status": "running", "updated_at": "2026-12-05T10:00:01.000Z"}
    send(app, "visual.changed", {"job": running})  # the event outran the answer to the request
    send(app, "visual.progress", {"id": "v1", "step": 1, "steps": 4})
    wait_until(lambda: not app.bg.busy and client.visual_calls)
    assert view.statusText == "рисую: шаг 1 из 4"  # on the old code: «в очереди»
    assert [(q["id"], q["words"]) for q in view.queue] == [("v1", "рисую: шаг 1 из 4")]

    # the list is asked for (the Studio shown again); meanwhile v1 is done, v9 begins and an older one is deleted
    client.visual_jobs_list[:] = [dict(running), {**row, "id": "v0", "status": "done", "file": "2026-11/v0.png",
                                                   "updated_at": "2026-12-05T09:00:00.000Z"}]  # fmt: skip
    view.load()
    done = {**row, "status": "done", "seconds": 3.0, "file": "2026-11/v1.png", "updated_at": "2026-12-05T10:00:05.000Z"}
    send(app, "visual.changed", {"job": done})
    send(app, "visual.changed", {"job": {**row, "id": "v9", "status": "queued",
                                         "updated_at": "2026-12-05T10:00:06.000Z"}})  # fmt: skip
    send(app, "visual.deleted", {"id": "v0"})
    wait_until(lambda: not app.bg.busy)
    assert not view.busy and view.statusText == "готово за 3,0 с"
    assert [q["id"] for q in view.queue] == ["v9"]  # on the old code: v1 again «рисую», v9 gone
    assert [r["id"] for r in view.recent] == ["v1"]  # on the old code: v0 back among the latest


def test_a_new_job_does_not_show_the_previous_pictures_preview(app):
    """The Studio's audit, Б13: the preview's counter was never put back, and the big frame shows the preview while a
    job goes on - so the next job showed the previous picture's last preview until its own first one came, and a
    video, which has none, for the whole filming."""
    client, view = app.client, app.visual_view
    client.visual_videos = [{"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832,
                             "steps": 4, "cfg": 1.0, "modes": ["text"]}]  # fmt: skip
    view.open("рыжая лиса")
    wait_until(lambda: not app.bg.busy and view.hasVideo)
    view.draw()
    wait_until(lambda: not app.bg.busy and client.visual_calls)
    job = {**client.visual_jobs_list[0], "status": "running"}
    send(app, "visual.changed", {"job": job})
    preview = base64.b64encode(PICTURE).decode()
    send(app, "visual.progress", {"id": job["id"], "step": 2, "steps": 4, "preview": preview})
    assert view.pictureSource.startswith("image://pictures/preview/")
    send(app, "visual.changed", {"job": {**job, "status": "done", "seconds": 4.5, "file": "2026-11/v1.png"}})
    wait_until(lambda: not app.bg.busy and view.done)
    view.again()
    assert view.busy and view.pictureSource == ""  # on the old code: the picture before, as it was half drawn
    wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 2)
    assert view.busy and view.pictureSource == "" and view.percent == 0.0
    send(app, "visual.changed", {"job": {**client.visual_jobs_list[0], "status": "failed", "error": "нет памяти"}})
    view.setMode("video")
    view.draw()
    wait_until(lambda: not app.bg.busy and client.visual_calls[-1][0] == "video")
    assert view.busy and view.shownVideo and view.pictureSource == ""
    assert view.provider.requestImage("preview/1", QSize(), QSize()).isNull()  # nothing kept of it


def test_a_deleted_picture_is_no_longer_the_sample(app):
    """The Studio's audit, Б15: a picture chosen as the sample («По этой картинке») and then deleted - here or in
    another window - stayed the sample: its thumbnail in the left column, and «Нарисовать» refused «нет такой
    картинки»."""
    client, view = app.client, app.visual_view
    view.open("рыжая лиса")
    wait_until(lambda: not app.bg.busy and view.hasModels)
    view.draw()
    wait_until(lambda: not app.bg.busy and client.visual_calls)
    done = {**client.visual_jobs_list[0], "status": "done", "seconds": 4.5, "file": "2026-11/v1.png"}
    client.visual_jobs_list[0] = done
    send(app, "visual.changed", {"job": done})
    wait_until(lambda: not app.bg.busy and view.done)
    view.fromThis()
    assert view.hasSource and view.modelText.endswith("по картинке")
    send(app, "visual.deleted", {"id": done["id"]})
    assert not view.hasSource and view.sourceSource == ""  # on the old code: still the sample
    view.draw()
    wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 2)
    assert "from_job" not in client.visual_calls[-1][1] and client.visual_calls[-1][1]["width"] == 1024


def test_a_click_on_the_latest_while_a_job_goes_on_says_why_nothing_opens(qapp):
    """The Studio's audit, Б17: the thumbnails of «Последние» look clickable (a hand cursor), and a click on one while
    a picture is drawn or a video filmed did nothing and said nothing - the same for a film's improved video opened
    from «Режиссёр». Now the click says why. Real QML, a click."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        for one in client.program_list:
            one["fresh"] = False
        client.visual_jobs_list = [{"id": "old", "prompt": "синяя птица", "model_id": "flux2-klein-4b", "width": 1024,
                                    "height": 1024, "seed": 7, "error": "", "seconds": 4.0, "status": "done",
                                    "file": "2026-11/old.png"}]  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("рыжая лиса в снегу")
        app.openUi("draw")
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        wait_until(lambda: studio.property("visible") and not app.bg.busy and [r["id"] for r in view.recent] == ["old"])
        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        assert view.busy and app.flashText == ""
        window.grabWindow()
        thumb = item_named(studio, "visualDelete_old").parentItem()
        click(window, thumb)
        said = "Сейчас идёт работа — откроется, когда она закончится или после «Стоп»"
        assert app.flashText == said and view.busy and view.prompt == "рыжая лиса в снегу"  # the old code: ""
        app._set_flash("")
        app.film_view.openImproved("old")  # «Открыть в «Студии»» of «Режиссёр»: the same words
        assert app.flashText == said
        send(app, "visual.changed", {"job": {**client.visual_jobs_list[0], "status": "cancelled"}})
        app._set_flash("")
        window.grabWindow()
        click(window, item_named(studio, "visualDelete_old").parentItem())
        assert view.prompt == "синяя птица" and view.recent[0]["chosen"] and app.flashText == ""
        assert quick.warnings == []
    finally:
        quick.close()


def test_another_variant_is_of_the_kind_that_is_on_the_frame(qapp):
    """The Studio's audit, Б14: «Ещё вариант» made what the switch said, not what the frame shows - under a picture
    with the switch on «Видео» it filmed a video by the picture's description, under a video with «Картинка» it drew
    a picture. Now it makes another of what is on the frame, and the switch goes to that kind first - the left column
    shows what is being made. Real QML, clicks."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_videos = [{"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832,
                                 "steps": 4, "cfg": 1.0, "modes": ["text"]}]  # fmt: skip
        for one in client.program_list:
            one["fresh"] = False  # the question about a new program would cover the Studio's top
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("рыжая лиса в снегу")
        app.openUi("draw")
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        wait_until(lambda: studio.property("visible") and not app.bg.busy and view.hasVideo)
        switch, again = item_named(studio, "visualMode"), item_named(studio, "visualAgain")

        click(window, item_named(studio, "visualDraw"))
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        picture = {**client.visual_jobs_list[0], "status": "done", "seconds": 4.5, "file": "2026-11/v1.png"}
        send(app, "visual.changed", {"job": picture})
        wait_until(lambda: not app.bg.busy and view.done)
        click(window, item_saying(switch, "Видео"))  # the next one would be a video; the picture is still on the frame
        assert view.mode == "video" and lit(switch) == ["video"] and again.property("visible")
        click(window, again)
        wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 2)
        assert client.visual_calls[-1][0] == "draw"  # on the old code: "video" - a video of the picture's words
        assert client.visual_calls[-1][1]["seed"] == -1 and view.mode == "picture" and lit(switch) == ["picture"]
        send(app, "visual.changed", {"job": {**client.visual_jobs_list[0], "status": "cancelled"}})

        click(window, item_saying(switch, "Видео"))  # now a video on the frame, and the switch on «Картинка»
        click(window, item_named(studio, "visualDraw"))
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1][0] == "video")
        filmed = client.visual_jobs_list[0]
        clip = app.paths.media / "2026-11" / f"{filmed['id']}.webp"
        clip.parent.mkdir(parents=True, exist_ok=True)
        frame = QImage(32, 32, QImage.Format.Format_RGB32)
        frame.fill(Qt.GlobalColor.darkCyan)
        assert frame.save(str(clip), "WEBP")  # one frame stands for the engine's animated WebP
        send(app, "visual.changed", {"job": {**filmed, "status": "done", "seconds": 21.7,
                                             "file": f"2026-11/{filmed['id']}.webp"}})  # fmt: skip
        wait_until(lambda: not app.bg.busy and view.done and view.shownVideo)
        click(window, item_saying(switch, "Картинка"))
        assert view.mode == "picture" and again.property("visible")
        calls = len(client.visual_calls)
        click(window, again)
        wait_until(lambda: not app.bg.busy and [c for c in client.visual_calls[calls:] if c[0] != "mp4"])
        made = [c for c in client.visual_calls[calls:] if c[0] != "mp4"][-1]  # "mp4": the player's, of the video shown
        assert made[0] == "video" and made[1]["seed"] == -1  # on the old code: "draw"
        assert view.mode == "video" and lit(switch) == ["video"]
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_another_variant_is_of_the_description_on_the_frame(app):
    """«План исправлений мелочей», step О5 а: «Ещё вариант» took the kind from the frame, but the words from the field -
    a description typed for the next picture made a «variant» of a picture it never was. Now it is the frame's own."""
    client, view = app.client, app.visual_view
    view.open("рыжая лиса в снегу")
    wait_until(lambda: not app.bg.busy and view.hasModels)
    view.draw()
    wait_until(lambda: not app.bg.busy and client.visual_calls)
    picture = {**client.visual_jobs_list[0], "status": "done", "seconds": 4.5, "file": "2026-11/v1.png"}
    send(app, "visual.changed", {"job": picture})
    wait_until(lambda: not app.bg.busy and view.done)
    view.setPrompt("серый волк в лесу")  # typed for the next one; the fox still on the frame
    view.again()
    wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 2)
    assert client.visual_calls[-1][0] == "draw" and client.visual_calls[-1][1]["seed"] == -1
    assert client.visual_calls[-1][1]["prompt"] == "рыжая лиса в снегу"  # the old code: «серый волк в лесу»
    assert view.prompt == "серый волк в лесу"  # what was typed stays for the next one


def test_a_chats_picture_and_an_mp4_are_written_off_the_windows_thread(app, tmp_path, monkeypatch):
    """«План исправлений мелочей», step О5 в: «Сохранить как…» of a chat's picture and of a video's MP4 wrote the file
    on the window's thread - a slow or network disk held the window. Now each goes as the Studio's other saves do
    (`save_copy`, the Studio's audit Б12). The thread each file is written on is noted by a wrapper around the real
    `Path.write_bytes`."""
    import pathlib
    import threading

    written, real = {}, pathlib.Path.write_bytes

    def noting(path, data):
        written[path.name] = threading.current_thread() is threading.main_thread()
        return real(path, data)

    monkeypatch.setattr(pathlib.Path, "write_bytes", noting)
    view = app.visual_view
    view.saveChatPicture("ab" * 32, str(tmp_path / "лиса"))  # from the hub: not shown in the chat
    wait_until(lambda: not app.bg.busy and (tmp_path / "лиса.png").exists())
    assert (tmp_path / "лиса.png").read_bytes() == PICTURE and app.flashText.startswith("Сохранено: ")
    view._save_mp4("v1", str(tmp_path / "лиса.mp4"))
    wait_until(lambda: not app.bg.busy and (tmp_path / "лиса.mp4").exists())
    assert (tmp_path / "лиса.mp4").read_bytes() == b"MP4 of v1"
    assert written == {"лиса.png": False, "лиса.mp4": False}  # the old code: True - the window's thread


def test_draw_from_a_chat_opens_the_picture_mode_by_hand(qapp):
    """The Studio's audit, Б16: «Нарисовать» in a chat's input and «Нарисовать по ней» of a chat's picture opened the
    Studio as it was left - on «Аудио» the description was not even shown, on «Режиссёр» a film's screen stood in
    place of the canvas, on «Видео» the chat's picture became a video's first frame. Now both open «Вручную»,
    «Картинка». Real QML, clicks."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX-2.5", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text", "picture"], "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        for one in client.program_list:
            one["fresh"] = False
        blob = "ab" * 32
        client.histories["cp"] = {"id": "cp", "title": "Лиса", "busy": False, "projects": [], "messages": [
            {"id": 21, "role": "user", "model_id": None, "usage": None,
             "content": [{"type": "text", "text": "нарисуй лису"}]},
            {"id": 22, "role": "assistant", "model_id": "llama-swap/coder", "usage": None, "content": [
                {"type": "tool_call", "id": "g1", "name": "generate_image", "input": {"prompt": "a red fox"}}]},
            {"id": 23, "role": "tool", "model_id": None, "usage": None, "content": [
                {"type": "tool_result", "id": "g1", "name": "generate_image", "output": "Drawn: 32×32",
                 "error": False, "blob": blob, "media_type": "image/png", "size": 100}]},
            {"id": 24, "role": "assistant", "model_id": "llama-swap/coder", "usage": None,
             "content": [{"type": "text", "text": "Готово."}]}]}  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        window.resize(1400, 900)
        window.show()
        view, films = app.visual_view, app.film_view
        studio = window.findChild(QObject, "studioView")

        def left_on_audio_and_the_director():
            """The Studio as the person left it: «Режиссёр» on the screen, «Аудио» under «Вручную»; then a chat."""
            app.setMode("studio")
            wait_until(lambda: not app.bg.busy and films.available)
            view.setMode("audio")
            films.setKind("director")
            wait_until(lambda: not app.bg.busy)
            app.setMode("chats")
            app.openChat("cp")
            wait_until(lambda: len(app.messages.rows) == 3 and not studio.property("visible"))

        def by_hand_a_picture():
            wait_until(lambda: app.mode == "studio" and studio.property("visible") and not app.bg.busy)
            window.grabWindow()
            assert (view.mode, films.kind) == ("picture", "manual")  # on the old code: ("audio", "director")
            assert item_named(studio, "visualPrompt").property("visible")
            assert item_named(studio, "visualDraw").property("text") == "Нарисовать"
            assert not item_named(studio, "directorView").property("visible")

        left_on_audio_and_the_director()
        item_named(window.contentItem(), "composerInput").setProperty("text", "рыжая лиса в снегу")
        click(window, item_named(window.contentItem(), "drawChip"))
        by_hand_a_picture()
        assert item_named(studio, "visualPrompt").property("text") == "рыжая лиса в снегу"

        left_on_audio_and_the_director()

        def drawn(name):
            window.grabWindow()
            item = item_named(window.contentItem(), name)
            return item if item is not None and item.isVisible() and item.property("implicitWidth") > 0 else None

        wait_until(lambda: drawn("toolPicture"), timeout=10)
        click(window, drawn("toolPicture"))
        wait_until(lambda: drawn("pictureViewerDraw"), timeout=10)
        click(window, item_named(window.contentItem(), "pictureViewerDraw"))
        by_hand_a_picture()
        assert view.sourceSource == f"image://pictures/blob/{blob}" and item_named(studio, "visualSource").isVisible()
        assert item_named(studio, "visualStrength").property("visible")  # a sample of a picture, no video's first frame
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_studios_strips_keep_their_place_while_a_job_goes_on(qapp):
    """The Studio's audit, Б19: the queue's strip and «Последние» were plain lists given to their ListViews anew with
    every change of the Studio - each step of a picture being drawn - and each time both went back to their start
    under a person who had scrolled along them (and every thumbnail was read again). They are rows of a model now:
    a row changes, comes or goes, and the strip stays. Real QML, a click."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        for one in client.program_list:
            one["fresh"] = False  # the question about a new program would cover the Studio's top
        row = {"model_id": "flux2-klein-4b", "width": 1024, "height": 1024, "seed": 7, "error": "", "seconds": None,
               "file": ""}  # fmt: skip
        going = [{**row, "id": f"q{n}", "prompt": f"в очереди {n}", "status": "queued"} for n in range(8)]
        made = [{**row, "id": f"d{n}", "prompt": f"готово {n}", "status": "done", "seconds": 4.0,
                 "file": f"2026-11/d{n}.png"} for n in range(22)]  # fmt: skip
        client.visual_jobs_list = [*going, *made]
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("")
        app.openUi("draw")
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        wait_until(lambda: studio.property("visible") and not app.bg.busy and len(view.recent) == 22)
        assert len(view.queue) == 8
        latest, queue = item_named(studio, "visualRecent"), item_named(studio, "visualQueue")

        def settle() -> None:
            wait_until(lambda: not app.bg.busy)
            for _ in range(30):
                QApplication.processEvents()
                time.sleep(0.002)
            window.grabWindow()

        def cards(strip, mark: str) -> list:
            """A strip's cards in sight, left to right: (the job's id - by its ✕'s name -, how far from the left)."""
            left, out = strip.property("contentX"), []
            for card in strip.property("contentItem").childItems():
                named = next((c.objectName() for c in _items(card) if c.objectName().startswith(mark)), "")
                if named and left < card.x() + card.width() and card.x() < left + strip.width():
                    out.append((named.removeprefix(mark), card.x() - left))
            return sorted(out, key=lambda found: found[1])

        def places() -> tuple[list, list]:
            return cards(latest, "visualDelete_"), cards(queue, "visualCancel_")

        settle()
        latest.setProperty("contentX", 600)  # the person looks along both strips
        queue.setProperty("contentX", 500)
        settle()
        before = places()
        assert before[0][0][0] not in ("", "d0") and before[1][0][0] not in ("", "q0")
        seen = before[1][1][0]  # a job whose card is in sight goes on a step
        send(app, "visual.changed", {"job": {**next(j for j in going if j["id"] == seen), "status": "running"}})
        send(app, "visual.progress", {"id": seen, "step": 1, "steps": 4})
        settle()
        # on the old code: the queue at its start, q0, at once - «Последние» as soon as one of its rows changed
        assert places() == before
        assert item_saying(queue, "рисую: шаг 1 из 4") is not None  # the same card says its step
        send(app, "visual.progress", {"id": seen, "step": 2, "steps": 4})
        settle()
        assert places() == before and item_saying(queue, "рисую: шаг 2 из 4") is not None

        # a job out of sight ends: it leaves the queue and comes into «Последние» before what is in sight
        send(app, "visual.changed", {"job": {**going[0], "status": "done", "seconds": 5.0, "file": "2026-11/q0.png"}})
        wait_until(lambda: not app.bg.busy and len(view.recent) == 23)
        settle()
        assert [r["id"] for r in view.recent][:2] == ["q0", "d0"] and len(view.queue) == 7
        assert places()[0] == before[0] and [c[0] for c in places()[1]] == [c[0] for c in before[1]]
        assert latest.property("count") == 23 and queue.property("count") == 7

        picked = before[0][1][0]  # (the first may be half out of sight) a thumbnail still opens its own picture
        thumb = next(c for c in _items(latest) if c.objectName() == f"visualDelete_{picked}").parentItem()
        click(window, thumb)
        settle()
        assert [r["id"] for r in view.recent if r["chosen"]] == [picked] and places()[0] == before[0]
        assert view.pictureSource == f"image://pictures/job/{picked}" and quick.warnings == []
    finally:
        quick.close()


def test_the_window_keeps_only_the_pictures_it_shows(app):
    """The Studio's audit, Б19: every picture ever drawn while the window was open stayed in its memory - the list of
    the latest is cut to 30, the bytes kept for it were not. Now the pictures kept are those of «Последние», the
    canvas and the sample."""
    from app.ui import visual_view

    view = app.visual_view
    view.open("рыжая лиса")
    wait_until(lambda: not app.bg.busy and view.hasModels)
    row = {"prompt": "рыжая лиса", "model_id": "flux2-klein-4b", "width": 1024, "height": 1024, "seed": 7,
           "error": "", "seconds": 4.0, "status": "done"}  # fmt: skip
    for n in range(visual_view.RECENT + 5):
        send(app, "visual.changed", {"job": {**row, "id": f"p{n}", "file": f"2026-11/p{n}.png"}})
        if n == 2:  # an early one on the canvas, and the sample: kept while they are, though out of the latest
            wait_until(lambda: not app.bg.busy and "p2" in view.provider.pictures)
            view.pick("p2")
            view.fromThis()
            view.pick("p1")
    wait_until(lambda: not app.bg.busy)
    kept = view.provider.pictures
    assert len(view.recent) == visual_view.RECENT and "p34" in kept
    assert len(kept) <= visual_view.RECENT + 2, len(kept)  # on the old code: all 35
    assert {"p1", "p2"} <= set(kept) and "p0" not in kept and "p3" not in kept
    assert view.pictureSource == "image://pictures/job/p1"
    view.clearSource()
    view.pick("p34")
    assert "p1" not in kept and "p2" not in kept and len(kept) == visual_view.RECENT


def test_the_window_keeps_the_chats_pictures_shown_last(app):
    """The Studio's audit, Б19: every chat's picture ever shown stayed in the window's memory as the hub gave it
    (megabytes each). Now the last sixteen shown are kept; an older one is asked of the hub again when it is shown
    again."""
    client, provider = app.client, app.visual_view.provider
    blobs = [hashlib.sha256(str(n).encode()).hexdigest() for n in range(20)]

    def asked() -> list:
        return [c[1] for c in client.visual_calls if c[0] == "picture"]

    for blob in blobs[:-1]:
        assert not provider.requestImage(f"blob/{blob}", QSize(), QSize()).isNull()
    assert asked() == blobs[:-1]
    provider.requestImage(f"blob/{blobs[4]}", QSize(), QSize())  # shown again: no request, and it is the latest shown
    assert asked() == blobs[:-1]
    provider.requestImage(f"blob/{blobs[-1]}", QSize(), QSize())
    assert len(provider.blobs) == 16  # on the old code: all twenty
    assert blobs[4] in provider.blobs and blobs[-1] in provider.blobs and blobs[0] not in provider.blobs
    assert not provider.requestImage(f"blob/{blobs[0]}", QSize(), QSize()).isNull() and asked()[-1] == blobs[0]


def test_why_a_picture_did_not_come_out_is_said_whole(qapp):
    """The Studio's audit, Б19: why a picture or a video did not come out was said in the status line alone - one
    line, cut with «…» - so a longer reason (the engine's words, a path) could not be read anywhere. Now the empty
    canvas says it in its middle, whole, wrapped."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        for one in client.program_list:
            one["fresh"] = False
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("рыжая лиса в снегу")
        app.openUi("draw")
        window.resize(1100, 700)
        window.show()
        studio = window.findChild(QObject, "studioView")
        wait_until(lambda: studio.property("visible") and not app.bg.busy and view.hasModels)
        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        why = ("движок не запустился: sd-cli.exe вышел с кодом 3221225781 — не найдена библиотека; файл модели "
               "D:\\AI model\\LocalChat\\data\\models\\pictures\\flux2-klein-4b\\flux-2-klein-4b-Q4_K_M.gguf на месте, "
               "проверьте «Проверку системы» и поставьте движок заново — конец причины")  # fmt: skip
        send(app, "visual.changed", {"job": {**client.visual_jobs_list[0], "status": "failed", "error": why}})
        for _ in range(10):
            QApplication.processEvents()
        window.grabWindow()

        def saying(root):
            """The visible items below `root` whose text holds the reason."""
            out = []
            for child in root.childItems():
                if child.isVisible():
                    out += [child] if why in str(child.property("text") or "") else []
                    out += saying(child)
            return out

        line = item_named(studio, "visualStatus")
        assert line in saying(studio) and line.property("truncated")  # the line holds it and shows its start alone
        whole = [item for item in saying(studio) if not item.property("truncated")]
        assert whole, "the reason is cut wherever it is said"  # on the old code: the cut line alone
        assert whole[0].property("lineCount") > 1 and whole[0].width() <= item_named(studio, "visualPicture").width()
        view.setPrompt("другая лиса")  # the next one asked: the canvas says what it does again
        view.draw()
        wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 2)
        window.grabWindow()
        assert saying(studio) == [] and item_saying(studio, "Загружаю модель…") is not None
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_films_status_is_said_whole_and_the_studios_colour_follows_the_state(qapp):
    """«План исправлений мелочей», step О6: «Режиссёр»'s status line was one line, cut with «…» - a film's error (the
    hub's words, a path) could not be read anywhere; it wraps now, up to three lines, the progress and the scenes
    below it. The Studio's status line took the error's colour when its words began with «не вышло» - in English the
    retry («did not come out — trying…») was not red, in Russian it was: the colour is the job's state now
    (`statusTone`). Real QML."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    why = ("ffmpeg не склеил ролик: D:\\AI model\\LocalChat\\data\\media\\2026-11\\film-f1-s1.mp4 — нет потока видео; "
           "переснимите первую сцену или соберите ролик без неё — конец причины")  # fmt: skip
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX-2.5", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text"], "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        client.films_list = [{"id": "f1", "idea": "Лампа на столе", "seconds": 15, "shape": "wide", "photo": "",
                              "director": "", "model_id": "", "status": "ready", "error": why, "file": "",
                              "fade": 0.0, "tokens": 0, "cost_usd": 0.0,
                              "scenes": film_scenes("done", "done", "done", "done")}]  # fmt: skip
        for one in client.program_list:
            one["fresh"] = False
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        films, view = app.film_view, app.visual_view
        view.open("рыжая лиса в снегу")
        app.openUi("draw")
        window.resize(1100, 700)
        window.show()
        studio = window.findChild(QObject, "studioView")
        wait_until(lambda: studio.property("visible") and not app.bg.busy and view.hasModels)

        view.draw()  # the Studio's own line: its colour by the job's state
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        job = client.visual_jobs_list[0]
        lower = {"status": "running", "width": 768, "height": 768,  # a rung lower: «не вышло — пробую …»
                 "tries": [{"model_id": job["model_id"], "width": 1024, "height": 1024}]}  # fmt: skip
        send(app, "visual.changed", {"job": {**job, **lower}})
        assert view.statusText.startswith("не вышло — пробую") and view.statusTone == "error"
        send(app, "visual.changed", {"job": {**job, "status": "done", "seconds": 3.0, "file": ""}})
        assert view.statusTone == ""
        send(app, "visual.changed", {"job": {**job, "status": "failed", "error": "нет памяти"}})
        assert view.statusTone == "error"
        window.grabWindow()
        line, canvas = item_named(studio, "visualStatus"), item_named(studio, "visualCanvasText")
        assert line.property("color") == canvas.property("color")  # the error's colour, as the canvas says it

        click(window, item_saying(item_named(studio, "studioKind"), "Режиссёр"))
        wait_until(lambda: not app.bg.busy and films.hasFilm and films.failed)
        window.grabWindow()
        status, cards = item_named(studio, "filmStatus"), item_named(studio, "filmScenes")
        assert status.property("text") == why
        assert not status.property("truncated") and status.property("lineCount") > 1  # the old code: one cut line
        assert cards.property("y") >= status.property("y") + status.property("height")  # the scenes below it
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_studios_lists_that_did_not_come_say_why(qapp):
    """«План исправлений мелочей», step О6: «Аудио»'s pieces and parts, «Режиссёр»'s films, the Studio's latest jobs
    and «Улучшить ролик»'s parts were asked of the hub with nothing done when it refused - an empty list, not a word.
    Each view says why now, with «Повторить», and the word goes when they come. Real QML."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    class Busy(FakeClient):
        down = True

        def _refuse(self):
            if self.down:
                raise HubError("хаб занят")

        def sound(self):
            self._refuse()
            return super().sound()

        def sound_pieces(self, limit=50):
            self._refuse()
            return super().sound_pieces(limit)

        def films(self):
            self._refuse()
            return super().films()

        def visual_jobs(self, limit=30):
            self._refuse()
            return super().visual_jobs(limit)

        def enhance(self):
            self._refuse()
            return super().enhance()

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = Busy()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX-2.5", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text"], "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        for one in client.program_list:
            one["fresh"] = False
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view, audio, films, improve = app.visual_view, app.audio_view, app.film_view, app.enhance_view
        view.open("")
        app.openUi("draw")
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        wait_until(lambda: studio.property("visible") and not app.bg.busy and view.hasModels)
        audio.load()
        films.load()
        improve.load_parts()
        wait_until(lambda: not app.bg.busy)
        window.grabWindow()
        said = {"list": view.listError, "audio": audio.loadError, "films": films.loadError,
                "improve": improve.loadError}  # fmt: skip
        assert all("хаб занят" in words for words in said.values()), said  # the old code: no such words at all
        shown = item_named(studio, "visualListError")
        assert shown.isVisible() and "хаб занят" in shown.property("text")

        client.down = False  # the hub answers again: «Повторить»
        click(window, item_named(studio, "visualListRetry"))
        wait_until(lambda: not app.bg.busy and view.listError == "")
        audio.load()
        films.load()
        improve.load_parts()
        wait_until(lambda: not app.bg.busy)
        assert (audio.loadError, films.loadError, improve.loadError) == ("", "", "")
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_palettes_draw_a_picture_opens_the_studio_on_a_picture(app):
    """«План исправлений мелочей», step О6: the palette's «Нарисовать картинку…» opened the Studio as it was left - on
    «Аудио», on «Режиссёр». It opens drawing a picture by hand now, as «Нарисовать» of a chat does."""
    asked = []
    app.uiRequested.connect(asked.append)
    view = app.visual_view
    app.client.visual_videos = [{"model_id": "ltx", "name": "LTX-2.5", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text"], "clip": {"fps": 24, "step": 8}}]  # fmt: skip
    view.load()
    wait_until(lambda: not app.bg.busy and view.hasModels)
    view.setMode("audio")
    app.film_view.setKind("director")
    app.runCommand("action:draw")
    wait_until(lambda: not app.bg.busy)
    assert asked == ["draw"]
    assert (view.mode, app.film_view.kind) == ("picture", "manual")  # the old code: ("audio", "director")


def test_a_film_joined_with_no_added_sound_can_be_stopped(qapp):
    """«План исправлений мелочей», step О6 (with the Studio's С8: the hub stops such a join now): «Стоп» was offered
    only while a film's added sound was made - a join with none showed «Собрать ролик», off, until it ended. Real QML,
    a click."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX-2.5", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text"], "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        client.films_list = [{"id": "f1", "idea": "Лампа", "seconds": 15, "shape": "wide", "photo": "",
                              "director": "", "model_id": "", "status": "joining", "error": "", "file": "",
                              "fade": 0.0, "tokens": 0, "cost_usd": 0.0, "sound": False, "voice": "", "music": "",
                              "scenes": film_scenes("done", "done", "done", "done")}]  # fmt: skip
        for one in client.program_list:
            one["fresh"] = False
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        films = app.film_view
        app.visual_view.open("")
        app.openUi("draw")
        window.resize(1400, 900)
        wait_until(lambda: not app.bg.busy and films.available)
        studio = window.findChild(QObject, "studioView")
        window.grabWindow()
        click(window, item_saying(item_named(studio, "studioKind"), "Режиссёр"))
        wait_until(lambda: not app.bg.busy and films.hasFilm)
        window.grabWindow()
        join = item_named(studio, "filmJoin")
        assert films.statusText == "склеиваю ролик…" and not films.addsSound
        assert join.property("text") == "Стоп" and join.property("enabled")  # the old code: «Собрать ролик», off
        click(window, join)
        wait_until(lambda: not app.bg.busy and client.film_calls[-1:] == [("stop", "f1")])
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_scene_filmed_whose_clip_is_gone_says_to_film_it_again(app):
    """«План исправлений мелочей», step О6: a scene the hub has as filmed, whose clip is not on the disk any more (the
    cleaning took it, it was deleted by hand), said «снята» like any other - and «Собрать ролик» failed on it. Its card
    says so now, in the error's colour."""
    media = app.paths.media / "2026-11"
    media.mkdir(parents=True, exist_ok=True)
    (media / "j2.webp").write_bytes(b"RIFF")
    clips = {f"s{n}": {"job_id": f"j{n}", "clip": f"2026-11/j{n}.webp", "took": 60.0} for n in (1, 2, 3, 4)}
    app.client.films_list = [{"id": "f1", "idea": "Лампа", "seconds": 15, "shape": "wide", "photo": "",
                              "director": "", "model_id": "", "status": "ready", "error": "", "file": "", "fade": 0.0,
                              "tokens": 0, "cost_usd": 0.0,
                              "scenes": film_scenes("done", "done", "new", "new", **clips)}]  # fmt: skip
    films = app.film_view
    films.load()
    wait_until(lambda: not app.bg.busy and films.scenes)
    gone, here = films.scenes[:2]
    assert (gone["statusText"], gone["failed"]) == ("клипа нет на диске — переснимите", True)  # the old code: «снята»
    assert (here["statusText"], here["failed"]) == ("снята за 1 мин", False)


def test_save_as_says_why_nothing_was_saved(app, tmp_path):
    """«План исправлений мелочей», step О6: «Сохранить как…» of the Studio's picture, of a sound and of a joined film
    did nothing and said nothing when what it was to save was not there (its file gone from the disk since it was
    shown, a picture that never came into the window). Each says why now."""
    client, view, audio, films = app.client, app.visual_view, app.audio_view, app.film_view
    piece = {"id": "a1", "kind": "voice", "voice": "ryan", "words": "Звук.", "seconds": 1.0, "status": "done",
             "error": "", "file": "2026-11/a1.wav"}  # fmt: skip
    client.piece_list = [piece]
    silent_wav(app.paths.media / "2026-11" / "a1.wav", 1.0)
    joined = app.paths.media / "2026-11" / "film-f1-joined.mp4"
    joined.write_bytes(b"MP4")
    client.films_list = [{"id": "f1", "idea": "Лампа", "seconds": 15, "shape": "wide", "photo": "", "director": "",
                          "model_id": "", "status": "ready", "error": "", "file": "2026-11/film-f1-joined.mp4",
                          "fade": 0.0, "tokens": 0, "cost_usd": 0.0,
                          "scenes": film_scenes("done", "done", "done", "done")}]  # fmt: skip
    client.visual_jobs_list = [{"id": "v1", "prompt": "лиса", "model_id": "flux2-klein-4b", "status": "done",
                                "width": 64, "height": 64, "seed": 7, "error": "", "seconds": 2.0,
                                "file": "2026-11/v1.png"}]  # fmt: skip
    client.visual_gone = {"v1"}  # its picture is not on the hub's disk any more: it never comes into the window
    audio.load()
    films.load()
    view.load()
    wait_until(lambda: not app.bg.busy and audio.playing and films.joined)
    (app.paths.media / "2026-11" / "a1.wav").unlink()  # gone since it was shown
    joined.unlink()
    said = []
    for save in (audio.saveAs, films.saveAs):
        save(str(tmp_path / "out" / "копия"))
        wait_until(lambda: not app.bg.busy)
        said.append(app.flashText)
    view.pick("v1")
    wait_until(lambda: not app.bg.busy and view.shown_job().get("id") == "v1")
    view.saveAs(str(tmp_path / "out" / "лиса"))
    said.append(app.flashText)
    assert len(set(said)) == 3 and all(w.startswith("Не сохранить: ") for w in said), said  # the old code: no word
    assert not (tmp_path / "out").exists()  # nothing written


def sent_size(png: str) -> QSize:
    """The size of a picture as it was sent to the hub: a PNG in base64."""
    return QImage.fromData(base64.b64decode(png), "PNG").size()


def test_a_large_sample_is_made_smaller_off_the_windows_thread(app, tmp_path):
    """The Studio's audit, Б12: a picture chosen from the disk as a sample, a video's frame or a film's photo was
    read, turned into PNG and into base64 on the window's thread, whole - a phone's photo held the window, and its
    PNG, tens of megabytes, was more than the hub takes («Не нарисовать: [{'type': 'string_too_long', …}]»). Now it
    is prepared on a pool thread and sent no larger than 2048 on its longer side - the hub sizes it to the model
    anyway; a small one goes as it is."""
    from PySide6.QtGui import QTransform

    client, view, films = app.client, app.visual_view, app.film_view
    client.visual_videos = [{"model_id": "i2v", "name": "Wan2.2 I2V A14B", "tier": "video", "size": 832, "steps": 20,
                             "cfg": 3.5, "modes": ["picture", "frames"], "clip": {"fps": 16}}]  # fmt: skip
    view.open("рыжая лиса")
    wait_until(lambda: not app.bg.busy and view.hasVideo)
    photo = QImage(6000, 4000, QImage.Format.Format_RGB32)  # a phone's photo
    photo.fill(Qt.GlobalColor.darkCyan)
    assert photo.save(str(tmp_path / "photo.jpg"), "JPG")
    url = QUrl.fromLocalFile(str(tmp_path / "photo.jpg")).toString()

    view.chooseSource(url)
    assert app.bg.busy and not view.hasSource  # being prepared - on the old code: done, on the window's thread
    wait_until(lambda: not app.bg.busy and view.hasSource)
    assert view.sourceSource.startswith("image://pictures/source/")
    assert view.provider.requestImage("source/1", QSize(), QSize()).size() == QSize(2048, 1365)
    view.draw()
    wait_until(lambda: not app.bg.busy and client.visual_calls)
    assert sent_size(client.visual_calls[-1][1]["from_png"]) == QSize(2048, 1365)  # on the old code: 6000 × 4000
    send(app, "visual.changed", {"job": {**client.visual_jobs_list[0], "status": "cancelled"}})

    tall = photo.transformed(QTransform().rotate(90))  # held upright: 4000 × 6000
    assert tall.save(str(tmp_path / "tall.jpg"), "JPG")
    view.setMode("video")
    view.setVideoMode("frames")
    view.chooseLast(QUrl.fromLocalFile(str(tmp_path / "tall.jpg")).toString())  # a video's last frame: the same
    assert app.bg.busy and not view.hasLast
    wait_until(lambda: not app.bg.busy and view.hasLast)
    view.draw()
    wait_until(lambda: not app.bg.busy and client.visual_calls[-1][0] == "video")
    spec = client.visual_calls[-1][1]
    assert sent_size(spec["last_png"]) == QSize(1365, 2048) and sent_size(spec["from_png"]) == QSize(2048, 1365)

    films.setIdea("Ролик о латунной лампе")
    films.setDirector("llama-swap/coder")
    films.choosePhoto(url)  # a film's photo of the product: the same
    assert app.bg.busy and not films.hasPhoto
    wait_until(lambda: not app.bg.busy and films.hasPhoto)
    assert films.photoSource == url
    films.write()
    wait_until(lambda: not app.bg.busy and client.film_calls)
    assert sent_size(client.film_calls[0][1]["photo_png"]) == QSize(2048, 1365)

    (tmp_path / "small.png").write_bytes(PICTURE)  # a small one: as it is; one that does not open: said
    view.chooseSource(QUrl.fromLocalFile(str(tmp_path / "small.png")).toString())
    wait_until(lambda: not app.bg.busy)
    assert view.provider.requestImage("source/2", QSize(), QSize()).size() == QSize(32, 32)
    (tmp_path / "broken.png").write_bytes(b"not a picture")
    view.chooseSource(QUrl.fromLocalFile(str(tmp_path / "broken.png")).toString())
    wait_until(lambda: not app.bg.busy and app.flashText.startswith("Не открыть картинку: "))
    assert view.sourceSource == "image://pictures/source/2"  # the one chosen before stays


def test_a_text_longer_than_the_hub_takes_is_said_before_it_is_sent(app):
    """The Studio's audit, Б12: the hub takes a description of 4000 characters, «что слышно» of 600, a text to read
    of 2000 - the window had no limit, sent a longer one and showed the hub's refusal as it came («Не нарисовать:
    [{'type': 'string_too_long', 'loc': ['body', 'prompt'], …}]»). Now the window says it in words before anything
    is sent, and cuts nothing."""
    from app.ui import audio_view, visual_view
    from hub import sound_pieces
    from hub import visual as hub_visual
    from hub.api import sound as sound_api
    from hub.api import visual as api

    client, view, audio = app.client, app.visual_view, app.audio_view
    client.visual_videos = [{"model_id": "ltx", "name": "LTX-2.5", "tier": "video", "size": 768, "steps": 8,
                             "cfg": 1.0, "modes": ["text"], "sound": True}]  # fmt: skip
    client.sound_state["parts"][0]["state"] = "ready"
    view.open("")
    audio.load()
    wait_until(lambda: not app.bg.busy and view.hasVideo and audio.part.get("state") == "ready")
    view.setPrompt("лиса " * 800 + "!")  # 4001
    view.draw()
    wait_until(lambda: not app.bg.busy)
    assert client.visual_calls == []  # on the old code: sent, and the hub's list shown as it came
    assert app.flashText == "Описание длиннее 4000 знаков (сейчас 4001) — сократите его" and not view.busy
    assert len(view.prompt) == 4001  # nothing is cut
    view.setPrompt("лиса " * 800)  # 4000 with the space at its end, 3999 without: goes
    view.draw()
    wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 1)
    send(app, "visual.changed", {"job": {**client.visual_jobs_list[0], "status": "cancelled"}})

    view.setMode("video")
    view.setPrompt("лиса бежит")
    view.setSoundWords("дождь " * 100 + "!")  # 601
    view.draw()
    wait_until(lambda: not app.bg.busy)
    assert len(client.visual_calls) == 1
    assert app.flashText == "Описание звука длиннее 600 знаков (сейчас 601) — сократите его"
    view.setSound(False)  # without sound its words are not sent: nothing to refuse
    view.draw()
    wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 2)
    assert "sound_words" not in client.visual_calls[-1][1]

    audio.setWords("слово " * 333 + "абв")  # 2001
    audio.make()
    wait_until(lambda: not app.bg.busy)
    assert not [c for c in client.sound_calls if c[0] == "piece"]
    assert app.flashText == "Текст длиннее 2000 знаков (сейчас 2001) — сократите его"
    audio.setWords("слово " * 333 + "аб")
    audio.make()
    wait_until(lambda: not app.bg.busy and client.sound_calls and client.sound_calls[-1][0] == "piece")

    def longest(model, field: str) -> int:
        return next(m.max_length for m in model.model_fields[field].metadata if hasattr(m, "max_length"))

    # the window's limits are the hub's own
    assert visual_view.PROMPT == longest(api.Image, "prompt") == longest(api.Video, "prompt")
    assert visual_view.SOUND_WORDS == hub_visual.SOUND_WORDS == longest(api.Video, "sound_words")
    assert audio_view.WORDS == sound_pieces.WORDS == longest(sound_api.Piece, "words")


def test_saving_a_copy_does_not_hold_the_window(app, tmp_path):
    """The Studio's audit, Б12: «Сохранить как…» of a film, a picture, a video's WebP and a sound copied the file on
    the window's thread - a film of hundreds of megabytes to a slow disk held the window. Now the copy is made on a
    pool thread; «Сохранено: …» - or why not - is said when it ends."""
    client, view, audio, films = app.client, app.visual_view, app.audio_view, app.film_view
    media = app.paths.media / "2026-11"
    media.mkdir(parents=True, exist_ok=True)
    (media / "film-f1-abc.mp4").write_bytes(b"MP4 of the film " * 1000)
    client.visual_videos = [{"model_id": "ltx", "name": "LTX-2.5", "tier": "video", "size": 768, "steps": 8,
                             "cfg": 1.0, "modes": ["text"], "clip": {"fps": 24, "step": 8}}]  # fmt: skip
    client.new_film({"idea": "Ролик о латунной лампе", "seconds": 15})
    client.films_list[0] |= {"status": "ready", "file": "2026-11/film-f1-abc.mp4"}
    silent_wav(media / "s1.wav", 1.0)
    client.piece_list = [{"id": "s1", "kind": "voice", "words": "Привет.", "voice": "ryan", "seconds": 1.0,
                          "status": "done", "error": "", "file": "2026-11/s1.wav"}]  # fmt: skip
    client.visual_jobs_list = [{"id": "p1", "prompt": "лиса", "model_id": "flux2-klein-4b", "width": 1024,
                                "height": 1024, "seed": 7, "error": "", "seconds": 4.0, "status": "done",
                                "file": "2026-11/p1.png"}]  # fmt: skip
    view.open("")
    films.load()
    audio.load()
    wait_until(lambda: not app.bg.busy and films.joined and audio.playing and view.recent)
    view.pick("p1")

    def saved(save, name: str, same_as: bytes) -> None:
        target = tmp_path / name
        save(str(tmp_path / name.rsplit(".", 1)[0]))  # the dialog's answer, without the ending
        assert app.bg.busy  # being copied - on the old code: copied already, on the window's thread
        wait_until(lambda: not app.bg.busy)
        assert target.read_bytes() == same_as and app.flashText == f"Сохранено: {target}"

    saved(films.saveAs, "lamp.mp4", (media / "film-f1-abc.mp4").read_bytes())
    saved(view.saveAs, "fox.png", PICTURE)
    saved(audio.saveAs, "hello.wav", (media / "s1.wav").read_bytes())
    films.saveAs(str(tmp_path / "no such folder" / "lamp"))  # where it cannot be written: said
    wait_until(lambda: not app.bg.busy and app.flashText.startswith("Не сохранить: "))


def test_a_models_own_settings_are_set_in_the_studio_and_put_back(qapp):
    """«Стабилизация», portion 5 (the user's complaint 13 of 2026-11-27: no settings for picture and video models):
    «Настройки модели» in the Studio unfolds the model's steps, «сила подсказки», negative and seed - empty, what it
    was installed with shown faint; a value typed out is the model's own in the hub, one that will not do is said
    and not sent; «Нарисовать» leaves the seed to the hub (the model's own), «Ещё вариант» asks a new one; a video
    model has its own; «Как было» - as installed. Real QML, typing and clicks."""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtGui import QKeyEvent

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX", "tier": "video", "size": 768, "steps": 20,
                                 "cfg": 3.0, "modes": ["text"], "clip": {"fps": 24, "step": 8}, "own": {}}]  # fmt: skip
        for one in client.program_list:
            one["fresh"] = False  # the question about a new program would cover the Studio's top
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("рыжая лиса в снегу")
        app.openUi("draw")
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        wait_until(lambda: studio.property("visible") and not app.bg.busy and view.hasModels)
        toggle, tune = item_named(studio, "visualTuneToggle"), item_named(studio, "visualTune")
        assert toggle is not None and toggle.property("visible") and not tune.property("visible")  # old code: none
        click(window, toggle)
        assert tune.property("visible") and view.tuning["name"] == "FLUX.2 [klein] 4B"
        steps, cfg = item_named(studio, "visualSteps"), item_named(studio, "visualCfg")
        negative, seed = item_named(studio, "visualNegative"), item_named(studio, "visualSeed")
        assert (steps.property("text"), steps.property("placeholderText")) == ("", "4")
        assert (cfg.property("text"), cfg.property("placeholderText")) == ("", "1")
        assert not item_named(studio, "visualTuneReset").property("visible")

        def key(code, text="", modifiers=Qt.KeyboardModifier.NoModifier):
            for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                QApplication.sendEvent(window, QKeyEvent(kind, code, modifiers, text))

        def typed(field, text):  # a person's: a click into it, all of it chosen, typed over, Enter
            click(window, field)
            assert field.property("activeFocus")
            key(Qt.Key.Key_A, "a", Qt.KeyboardModifier.ControlModifier)
            for char in text:
                key(Qt.Key.Key_unknown, char)
            key(Qt.Key.Key_Return, "\r")
            wait_until(lambda: not app.bg.busy)

        typed(steps, "12")
        assert client.visual_calls[-1] == ("own", "flux2-klein-4b", {"steps": 12, "cfg": None, "negative": "",
                                                                      "seed": None})  # fmt: skip
        typed(cfg, "2,5")
        typed(negative, "размыто")
        typed(seed, "77")
        assert client.visual_owns["flux2-klein-4b"] == {"steps": 12, "cfg": 2.5, "negative": "размыто", "seed": 77}
        calls = len(client.visual_calls)
        typed(steps, "99")  # past 60: said, not sent
        assert len(client.visual_calls) == calls and app.flashError and "от 1 до 60" in app.flashText
        typed(seed, "-3")
        assert len(client.visual_calls) == calls and "Зерно" in app.flashText
        click(window, item_named(studio, "visualPrompt"))  # the focus away: the fields show what is kept
        wait_until(lambda: steps.property("text") == "12" and seed.property("text") == "77")
        assert toggle.property("text") == "Настройки модели: свои"

        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1][0] == "draw")
        assert client.visual_calls[-1][1]["seed"] is None  # the hub takes the model's own
        app.on_event({"type": "visual.changed", "payload": {"job": {**client.visual_jobs_list[0], "status": "done"}}})
        view.again()
        wait_until(lambda: not app.bg.busy and len(client.visual_calls) == calls + 2)
        assert client.visual_calls[-1][0] == "draw" and client.visual_calls[-1][1]["seed"] == -1  # a new one
        app.on_event({"type": "visual.changed", "payload": {"job": {**client.visual_jobs_list[0], "status": "done"}}})

        view.setMode("video")  # the video's model has its own
        wait_until(lambda: view.tuning.get("model") == "ltx")
        assert steps.property("text") == "" and steps.property("placeholderText") == "20"
        typed(steps, "8")
        assert client.visual_calls[-1] == ("own", "ltx", {"steps": 8, "cfg": None, "negative": "", "seed": None})
        view.setMode("picture")
        wait_until(lambda: steps.property("text") == "12")
        reset = item_named(studio, "visualTuneReset")
        assert reset.property("visible")
        click(window, reset)
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1] == ("own", "flux2-klein-4b", None))
        assert view.tuning["own"] is False and steps.property("text") == "" and seed.property("text") == ""
        assert not reset.property("visible") and quick.warnings == []
    finally:
        quick.close()


def test_the_studio_makes_a_voice_music_and_a_sound_and_plays_them(qapp, tmp_path):
    """«Стабилизация», portion 5 (the user's complaint 15 of 2026-11-27, «Нет в Студии "Аудио"»): the Studio's switch
    has «Аудио»; there - what to make (a voice by a text, music, a sound), the voice or the length, the part it needs
    with «Скачать» (as «Звук фильма…» fetches it), and the pieces made - each played by a click, saved as a WAV
    where the person says, stopped by ✕, deleted for good, asked first, the player letting its file go first. With
    no picture or video model at all the Studio offers «Аудио» too. Real QML, clicks."""
    import struct
    import wave

    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        for one in client.program_list:
            one["fresh"] = False  # the question about a new program would cover the Studio's top
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view, audio = app.visual_view, app.audio_view
        app.openUi("draw")
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        wait_until(lambda: studio.property("visible") and not app.bg.busy and view.hasModels)

        def named(name):
            return item_named(window.contentItem(), name)

        assert [m["id"] for m in view.modes] == ["picture", "video", "audio"]  # the old code: no «Аудио»
        click(window, item_saying(named("visualMode"), "Аудио"))
        wait_until(lambda: view.mode == "audio" and not app.bg.busy)
        assert named("audioSide").property("visible") and named("audioStage").property("visible")
        assert not named("visualPrompt").property("visible") and not named("visualDraw").property("visible")
        assert not item_named(studio, "visualPicture").property("visible")  # the picture's stage is not there
        note, make = named("audioPartNote"), named("audioMake")
        assert note.property("visible") and "«Голос диктора» — 2,6 ГБ" in note.property("text")
        assert not make.property("enabled")
        click(window, named("audioGetPart"))
        wait_until(lambda: not app.bg.busy and client.part_calls[-1] == ("sound", "voice", False))
        client.sound_state["parts"][0].update(state="ready")
        app.on_event({"type": "sound.changed", "payload": client.sound()})
        assert not note.property("visible") and not make.property("enabled")  # nothing to read yet
        named("audioWords").setProperty("text", "Привет, это проверка звука.")
        assert make.property("enabled") and make.property("text") == "Прочитать"
        click(window, named("audioVoice"))
        wait_until(lambda: named("menuItem_serena") is not None)
        click(window, named("menuItem_serena"))
        assert named("audioVoice").property("text") == "Голос: Серена — женский"
        wait_until(lambda: named("menuItem_serena") is None)  # the menu gone: the next click is the button's
        click(window, make)
        wait_until(lambda: not app.bg.busy and client.sound_calls[-1][0] == "piece")
        assert client.sound_calls[-1][1] == {"kind": "voice", "words": "Привет, это проверка звука.", "voice": "serena"}

        click(window, item_saying(named("audioKind"), "Музыка"))  # music: its own words, a length, its own part
        assert named("audioWords").property("text") == "" and named("audioLength").property("visible")
        assert "«Музыка» — 5,8 ГБ" in note.property("text") and not named("audioVoice").property("visible")
        click(window, item_saying(named("audioKind"), "Голос"))
        assert named("audioWords").property("text") == "Привет, это проверка звука."

        piece = client.piece_list[0]
        assert named(f"audioCancel_{piece['id']}").property("visible")
        wav = app.paths.media / "2026-11" / f"{piece['id']}.wav"
        wav.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(wav), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(24000)
            out.writeframes(struct.pack("<h", 0) * 24000)
        done = {**piece, "status": "done", "file": f"2026-11/{piece['id']}.wav", "seconds": 1.0}
        client.piece_list[0] = done
        app.on_event({"type": "sound.piece", "payload": {"piece": done}})
        assert audio.playing.endswith(f"{piece['id']}.wav") and named("audioPlayer").property("visible")
        assert named("audioPlaying").property("text") == "Привет, это проверка звука."
        assert audio.pieces[0]["note"] == "0:01" and audio.pieces[0]["voice"] == "Серена — женский"
        audio.saveAs(str(tmp_path / "привет"))
        wait_until(lambda: not app.bg.busy and app.flashText.startswith("Сохранено: "))  # (Б12) copied off the thread
        assert (tmp_path / "привет.wav").read_bytes() == wav.read_bytes()

        going = {**piece, "id": "s9", "words": "Долгая речь.", "status": "running"}
        client.piece_list.insert(0, dict(going))
        app.on_event({"type": "sound.piece", "payload": {"piece": going}})
        window.grabWindow()  # the list's row is put in at its next layout (step О5 б: rows change in place)
        assert audio.pieces[0]["note"] == "делаю…" and not named("audioDelete_s9").property("visible")
        click(window, named("audioCancel_s9"))
        wait_until(lambda: not app.bg.busy and client.sound_calls[-1] == ("cancel", "s9"))
        assert audio.pieces[0]["status"] == "cancelled" and named("audioDelete_s9").property("visible")

        click(window, named(f"audioDelete_{piece['id']}"))
        assert app.question["title"] == "Удалить звук?"
        app.answer(True)
        wait_until(lambda: not app.bg.busy and client.sound_calls[-1] == ("remove", piece["id"]))
        assert audio.playing == "" and piece["id"] not in [p["id"] for p in audio.pieces]

        client.visual_models = lambda: {"models": [], "default": "", "videos": []}  # no picture or video model
        view.setMode("picture")
        view.load()
        wait_until(lambda: not app.bg.busy and not view.hasModels)
        offer = named("visualAudio")
        assert offer is not None and offer.property("visible")
        click(window, offer)
        assert view.mode == "audio" and named("audioSide").property("visible") and quick.warnings == []
    finally:
        quick.close()


def silent_wav(path, seconds: float) -> None:
    """A WAV of silence, as long as asked - a piece of sound of the Studio's on the disk."""
    import wave

    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(24000)
        out.writeframes(struct.pack("<h", 0) * round(24000 * seconds))


def studio_on_audio(quick, client):
    """The window with the Studio open on «Аудио»: (the app, the window, a finder of items by their names)."""
    from PySide6.QtCore import QObject

    app, window = quick.controller, quick.window
    for one in client.program_list:
        one["fresh"] = False  # the question about a new program would cover the Studio's top
    app.attach(client, start_events=False)
    wait_until(lambda: not app.bg.busy)
    app.openUi("draw")
    window.resize(1400, 900)
    window.show()
    studio = window.findChild(QObject, "studioView")
    wait_until(lambda: studio.property("visible") and not app.bg.busy and app.visual_view.hasModels)

    def named(name):
        return item_named(window.contentItem(), name)

    click(window, item_saying(named("visualMode"), "Аудио"))
    wait_until(lambda: app.visual_view.mode == "audio" and not app.bg.busy)
    window.grabWindow()
    return app, window, named


def test_a_sound_whose_file_is_gone_is_not_offered_to_play(qapp):
    """The Studio's audit, А6 (the window's part): the hub's cleaning takes a sound's file after 90 days or over the
    limit, and its record stayed «готово» - the list offered ▶ for it, and the click did nothing and said nothing.
    Now such a piece says «файла нет на диске» in place of its length, has no ▶ (it can be deleted), is not put into
    the player, and choosing it says why. Real QML."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        client = FakeClient()
        piece = {"kind": "voice", "voice": "ryan", "seconds": 5.0, "status": "done", "error": ""}
        client.piece_list = [
            {**piece, "id": "gone", "words": "Этот звук убрала очистка.", "file": "2026-08/gone.wav"},
            {**piece, "id": "here", "words": "А этот на месте.", "file": "2026-11/here.wav"},
        ]
        silent_wav(data_paths().media / "2026-11" / "here.wav", 5.0)
        app, _window, named = studio_on_audio(quick, client)
        audio = app.audio_view
        wait_until(lambda: len(audio.pieces) == 2)
        gone, here = audio.pieces
        assert (here["done"], here["note"]) == (True, "0:05") and named("audioPlay_here").property("visible")
        assert not named("audioPlay_gone").property("visible")  # on the old code: ▶ that plays nothing
        assert (gone["done"], gone["note"]) == (False, "файла нет на диске")
        said = "Голос · Райан — мужской · файла нет на диске"
        assert named("audioDelete_gone").property("visible") and item_saying(named("audioPiece_gone"), said)
        assert audio.playing.endswith("/here.wav")  # the player holds one that is there, not the newest
        assert audio.pick("gone") is False and audio.playing.endswith("/here.wav")
        assert app.flashText == "Файла этого звука уже нет на диске — удалите запись"
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_list_of_sounds_keeps_its_place_while_words_are_typed(qapp):
    """«План исправлений мелочей», step О5 б: «Аудио»'s list of sounds was a list handed to the view whole at each
    signal of the view's; a piece made, stopped or failed took the list back to its top under the reader (a letter
    typed gave an equal list, which Qt let pass). Now its rows change in place. Real QML."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        client = FakeClient()
        piece = {"kind": "voice", "voice": "ryan", "seconds": 5.0, "status": "done", "error": ""}
        client.piece_list = [{**piece, "id": f"p{n}", "words": f"Звук номер {n}.", "file": f"2026-11/p{n}.wav"}
                             for n in range(30)]  # fmt: skip
        app, window, named = studio_on_audio(quick, client)
        audio = app.audio_view
        wait_until(lambda: len(audio.pieces) == 30)
        listing = named("audioList")
        window.grabWindow()
        assert listing.property("contentHeight") > listing.property("height") + 300
        listing.setProperty("contentY", 300.0)
        audio.setWords("Новый")  # a letter typed: the view's signal
        window.grabWindow()
        assert listing.property("contentY") == 300.0  # the old code: 0, the list's top
        send(app, "sound.piece", {"piece": {**client.piece_list[3], "status": "failed", "error": "нет"}})
        window.grabWindow()
        assert listing.property("contentY") == 300.0
        assert audio.pieces[3]["status"] == "failed" and quick.warnings == []
    finally:
        quick.close()


def test_the_audio_player_plays_only_when_asked(qapp):
    """The Studio's audit, Б19: the player of «Аудио» began to play whenever it was given a file - at every opening
    of the Studio's «Аудио» (the newest piece), and when a piece was made. Now a piece is put into the player and is
    silent there; ▶ in the list, or the player's own, plays it. Real QML, clicks."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        client = FakeClient()
        piece = {"kind": "voice", "voice": "ryan", "seconds": 8.0, "status": "done", "error": ""}
        client.piece_list = [{**piece, "id": "a1", "words": "Первый звук.", "file": "2026-11/a1.wav"}]
        for name in ("a1", "a2"):
            silent_wav(data_paths().media / "2026-11" / f"{name}.wav", 8.0)
        app, window, named = studio_on_audio(quick, client)
        audio = app.audio_view
        wait_until(lambda: audio.playing.endswith("/a1.wav") and named("audioPlayer").property("visible"))
        player = named("audioPlayer")

        def stays_silent() -> bool:
            """Half a second of the window's life, and the player has not begun."""
            until = time.monotonic() + 0.5
            while time.monotonic() < until:
                QApplication.processEvents()
                if player.property("playing"):
                    return False
                time.sleep(0.01)
            return True

        assert stays_silent()  # on the old code: it plays as soon as «Аудио» is opened
        made = {**piece, "id": "a2", "words": "Второй звук.", "file": "2026-11/a2.wav"}
        client.piece_list.insert(0, made)
        send(app, "sound.piece", {"piece": made})  # a piece just made: in the list, and nothing plays
        assert stays_silent() and audio.playing.endswith("/a1.wav")

        click(window, named("audioPlay_a2"))  # ▶ in the list: that piece, playing
        assert audio.playing.endswith("/a2.wav") and named("audioPlaying").property("text") == "Второй звук."
        wait_until(lambda: player.property("playing"), timeout=10)
        click(window, named("audioPlayPause"))  # the player's own button: a pause, then on again
        wait_until(lambda: not player.property("playing"))
        click(window, named("audioPlayPause"))
        wait_until(lambda: player.property("playing"), timeout=10)

        app.setMode("chats")  # the Studio left: the file let go; shown again: silent
        wait_until(lambda: not player.property("playing"))
        app.setMode("studio")
        wait_until(lambda: not app.bg.busy and named("audioPlayer").property("visible"))
        assert stays_silent() and quick.warnings == []
    finally:
        quick.close()


def test_a_picture_whose_file_is_gone_is_asked_for_once(app):
    """The Studio's audit, А6 (the window's part): a picture «готово» whose file the hub's cleaning took was asked of
    the hub again at every opening of the Studio - up to thirty requests answered 404 each time. Now the window
    remembers that the hub has no such file; a request that failed otherwise (the link) is made again."""
    client, view = app.client, app.visual_view
    row = {"prompt": "рыжая лиса", "model_id": "flux2-klein-4b", "width": 1024, "height": 1024, "seed": 7,
           "error": "", "seconds": 4.0, "status": "done"}  # fmt: skip
    client.visual_jobs_list = [{**row, "id": "here", "file": "2026-11/here.png"},
                               {**row, "id": "gone", "file": "2026-08/gone.png"}]  # fmt: skip
    client.visual_gone = {"gone"}
    for _ in range(3):  # the Studio opened three times
        view.load()
        wait_until(lambda: not app.bg.busy)
    assert [r["id"] for r in view.recent] == ["here"]
    assert client.visual_files_asked.count("gone") == 1  # on the old code: 3
    client.visual_jobs_list = [j for j in client.visual_jobs_list if j["id"] != "gone"]
    send(app, "visual.deleted", {"id": "gone"})  # the hub's cleaning removes the record: forgotten here too
    assert "gone" not in view._gone

    file = client.visual_file

    def no_link(job_id):
        if job_id == "late" and client.visual_files_asked.count("late") == 0:
            client.visual_files_asked.append(job_id)
            raise HubError("хаб не отвечает (timed out)")
        return file(job_id)

    client.visual_file = no_link
    client.visual_jobs_list.insert(0, {**row, "id": "late", "file": "2026-11/late.png"})
    view.load()
    wait_until(lambda: not app.bg.busy)
    assert [r["id"] for r in view.recent] == ["here"]
    view.load()
    wait_until(lambda: not app.bg.busy and [r["id"] for r in view.recent] == ["late", "here"])


def test_a_chats_picture_is_read_at_the_size_it_is_shown(qapp):
    """«Стабилизация», portion 5 (a leftover of the lags of 2026-11-27): a picture a chat's model drew was read and
    drawn at its whole size - 1600 wide here - in a frame 420 wide; now the frame asks for its own size at most, and
    the pictures' provider gives no larger than asked (its shape kept, never made larger). Real QML."""
    import math

    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize
    from PySide6.QtGui import QColor, QImage

    from app.ui.main import QuickApp
    from app.ui.visual_view import shrunk

    big = QImage(1600, 900, QImage.Format.Format_RGB32)
    big.fill(QColor(200, 80, 40))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    big.save(buffer, "PNG")
    assert shrunk(big, QSize(420, 0)).size() == QSize(420, 236)
    assert shrunk(big, QSize(400, 400)).size() == QSize(400, 225)
    assert shrunk(big, QSize(3000, 0)).size() == QSize(1600, 900) and shrunk(big, QSize()).size() == QSize(1600, 900)

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_picture = lambda blob: bytes(data.data())
        blob = "cd" * 32
        client.histories["cp"] = {"id": "cp", "title": "Лиса", "busy": False, "projects": [], "messages": [
            {"id": 21, "role": "user", "model_id": None, "usage": None,
             "content": [{"type": "text", "text": "нарисуй лису"}]},
            {"id": 22, "role": "assistant", "model_id": "llama-swap/coder", "usage": None, "content": [
                {"type": "tool_call", "id": "g1", "name": "generate_image", "input": {"prompt": "a red fox"}}]},
            {"id": 23, "role": "tool", "model_id": None, "usage": None, "content": [
                {"type": "tool_result", "id": "g1", "name": "generate_image", "output": "Drawn: 1600×900",
                 "error": False, "blob": blob, "media_type": "image/png", "size": 100}]},
            {"id": 24, "role": "assistant", "model_id": "llama-swap/coder", "usage": None,
             "content": [{"type": "text", "text": "Готово."}]}]}  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        window.resize(1200, 800)
        window.show()
        app.openChat("cp")
        wait_until(lambda: len(app.messages.rows) == 3)
        found = []

        def shown():
            window.grabWindow()
            picture = item_named(window.contentItem(), "toolPicture")
            found[:] = [picture] if picture is not None and picture.property("implicitWidth") > 0 else []  # read
            return bool(found)

        wait_until(shown, timeout=10)
        widest = math.ceil(420 * window.devicePixelRatio())
        width, height = found[0].property("implicitWidth"), found[0].property("implicitHeight")
        assert width <= widest, width  # the old code: 1600
        assert width / height == pytest.approx(1600 / 900, rel=0.01) and quick.warnings == []
    finally:
        quick.close()


def test_a_chats_picture_opens_large_in_the_chat(qapp, tmp_path):
    """The user's complaint (2026-11-29, «Стабилизация» portion 7, step 5): «в чате когда модель сделал промпт и
    снегирировал рисунок оно не открывается в чате а открывается напрямую в студии» - a click on the picture under
    generate_image's line made it the source of «Нарисовать» and showed the Studio (29.6б): it could not be looked at
    large. Now the click opens it large over the chat, the chat stays; «Сохранить как…» writes a PNG where the person
    said (the dialog's answer); Esc closes it; «Нарисовать по ней» leads to the Studio with it as the source. Real
    QML, the mouse."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor
    from PySide6.QtTest import QTest

    from app.ui.main import QuickApp

    picture = QImage(1600, 900, QImage.Format.Format_RGB32)
    picture.fill(QColor(200, 80, 40))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    picture.save(buffer, "PNG")
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_picture = lambda blob: bytes(data.data())
        blob = "ab" * 32
        client.histories["cp"] = {"id": "cp", "title": "Лиса", "busy": False, "projects": [], "messages": [
            {"id": 21, "role": "user", "model_id": None, "usage": None,
             "content": [{"type": "text", "text": "нарисуй лису"}]},
            {"id": 22, "role": "assistant", "model_id": "llama-swap/coder", "usage": None, "content": [
                {"type": "tool_call", "id": "g1", "name": "generate_image", "input": {"prompt": "a red fox"}}]},
            {"id": 23, "role": "tool", "model_id": None, "usage": None, "content": [
                {"type": "tool_result", "id": "g1", "name": "generate_image", "output": "Drawn: 1600×900",
                 "error": False, "blob": blob, "media_type": "image/png", "size": 100}]},
            {"id": 24, "role": "assistant", "model_id": "llama-swap/coder", "usage": None,
             "content": [{"type": "text", "text": "Готово."}]}]}  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        window.resize(1200, 800)
        window.show()
        app.openChat("cp")
        wait_until(lambda: len(app.messages.rows) == 3)
        chat = app.mode

        def drawn(name):
            window.grabWindow()
            item = item_named(window.contentItem(), name)
            return item if item is not None and item.isVisible() and item.property("implicitWidth") > 0 else None

        wait_until(lambda: drawn("toolPicture"), timeout=10)
        small = drawn("toolPicture")
        click(window, small)
        wait_until(lambda: drawn("pictureViewerImage"), timeout=10)
        assert app.mode == chat != "studio"  # the old code: the Studio at once
        assert drawn("pictureViewerImage").property("paintedWidth") > small.property("width") + 200  # large
        for name in ("pictureViewerDraw", "pictureViewerSave", "pictureViewerClose"):
            assert item_named(window.contentItem(), name).isVisible(), name

        target = tmp_path / "лиса"
        app.visual_view.saveChatPicture(blob, QUrl.fromLocalFile(str(target)).toString())  # the save dialog's answer
        wait_until(lambda: (tmp_path / "лиса.png").exists())
        assert QImage(str(tmp_path / "лиса.png")).width() == 1600 and app.flashText.startswith("Сохранено")

        QTest.keyClick(window, Qt.Key.Key_Escape)
        wait_until(lambda: item_named(window.contentItem(), "pictureViewerImage") is None)
        assert app.mode == chat

        click(window, small)  # again - and from it to the Studio
        wait_until(lambda: drawn("pictureViewerDraw"), timeout=10)
        click(window, item_named(window.contentItem(), "pictureViewerDraw"))
        wait_until(lambda: app.mode == "studio")
        assert app.visual_view.sourceSource == f"image://pictures/blob/{blob}"
        assert item_named(window.contentItem(), "pictureViewerImage") is None and quick.warnings == []
    finally:
        quick.close()


def test_a_parts_download_is_in_the_status_bar_and_the_parts_here_are_in_installs(qapp):
    """«Стабилизация», portion 5 (О2 and Т of the portion before): a part of «Звук фильма» or «Улучшить…»
    downloading is in the status bar at the bottom of the window as an install is - its name, how far, a click opens
    «Установки» (before: in «Установки» alone); the parts on the disk are listed there with «Удалить», asked first, as
    in their own sheets - which were never opened. Real QML, clicks."""
    from PySide6.QtCore import QObject, QPointF

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.sound_state["parts"][1].update(state="ready")  # «Музыка» is here
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        window.resize(1400, 900)
        window.show()
        status = window.findChild(QObject, "statusInstall")
        assert not status.property("visible")
        client.sound_state["parts"][0].update(state="loading", got=1408527600, speed=20_000_000)
        app.on_event({"type": "sound.changed", "payload": client.sound()})  # the hub, as the download goes
        wait_until(lambda: status.property("visible"))  # the old code: nothing at the bottom
        line = app.install_view.status
        assert line["name"] == "Голос диктора" and line["text"].startswith("скачивается: 50%")
        assert line["percent"] == 0.5 and line["short"] == "50 %"
        assert "Звук фильма" in line["tip"]
        click(window, status)
        wait_until(lambda: not app.bg.busy and app.install_view.tab == "jobs")

        def named(name):
            return item_named(window.contentItem(), name) or window.findChild(QObject, name)

        def settled(name):  # the sheet slid in: its button inside the window
            item = named(name)
            window.grabWindow()
            return item is not None and item.mapToScene(QPointF(item.width(), 0)).x() <= window.width()

        wait_until(lambda: settled("partRemove_music") and settled("partRemove_smooth"))
        assert [(p["name"], p["where"]) for p in app.install_view.partsHere] == [
            ("Плавность", "Улучшить ролик"), ("Музыка", "Звук фильма")]  # fmt: skip
        click(window, named("partRemove_music"))
        assert app.question["title"] == "Удалить «Музыка»?"
        app.answer(True)
        wait_until(lambda: not app.bg.busy and client.sound_calls[-1] == ("remove", "music"))
        wait_until(lambda: named("partHere_music") is None)
        click(window, named("partRemove_smooth"))
        assert app.question["title"] == "Удалить «Плавность»?"
        app.answer(True)
        wait_until(lambda: not app.bg.busy and client.enhance_calls[-1] == ("remove", "smooth"))

        client.sound_state["parts"][0].update(state="ready", got=0)  # the download done: nothing at the bottom
        app.on_event({"type": "sound.changed", "payload": client.sound()})
        wait_until(lambda: not status.property("visible"))
        assert quick.warnings == []
    finally:
        quick.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_picture_and_a_video_are_deleted_from_the_studio_by_clicks(qapp):
    """2026-11-25 (the user's word): «Удалить» under the picture or video shown, ✕ on a thumbnail of «Последние» - asked
    first («Отмена» deletes nothing), then the job's files are gone from the disk and it from the lists. The video
    shown is let go first: Windows keeps a file the player plays - here a real MP4 played, deleted by the hub's own
    functions. A film's scene refused: the hub's words said, the video shown again. Real QML, mouse clicks."""
    from pathlib import Path

    from PySide6.QtCore import QObject, QPoint, QPointF
    from PySide6.QtTest import QTest

    from app.ui.main import QuickApp
    from hub import ffmpeg

    program = Path(shutil.which("ffmpeg"))
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text"], "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        month = app.paths.media / "2026-11"
        month.mkdir(parents=True, exist_ok=True)
        for name in ("q1", "s1"):  # a video with its MP4 beside, as the hub leaves one
            (month / f"{name}.webp").write_bytes(animated_clip(COLOURS[:4]))
            ffmpeg.to_mp4(program, month / f"{name}.webp", month / f"{name}.mp4")
        (month / "p1.png").write_bytes(PICTURE)
        (month / "p1-source.png").write_bytes(PICTURE)  # «По картинке»: its source beside it
        (month / "film-f1-photo.png").write_bytes(PICTURE)  # another's: stays
        for one in client.program_list:
            one["fresh"] = False  # the question about a new program would cover the Studio's top
        video = {"kind": "video", "model_id": "ltx", "status": "done", "seconds": 64.0, "width": 64, "height": 64,
                 "frames": 4, "fps": 24, "seed": 1, "error": ""}  # fmt: skip
        client.visual_jobs_list = [
            {**video, "id": "q1", "prompt": "дождь на улице", "file": "2026-11/q1.webp"},
            {**video, "id": "s1", "prompt": "лампа", "file": "2026-11/s1.webp", "scene_of": "Лампа на столе"},
            {"id": "p1", "kind": "image", "prompt": "рыжая лиса", "model_id": "flux2-klein-4b", "status": "done",
             "width": 512, "height": 512, "seed": 7, "error": "", "seconds": 3.0, "file": "2026-11/p1.png",
             "source": "2026-11/p1-source.png"},
        ]  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.loaded and len(view.recent) == 3)
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        player = item_named(studio, "visualVideo")
        view.pick("q1")
        wait_until(lambda: view.videoFile.endswith("/q1.webp") and player.property("seekable"), 10)  # it plays

        click(window, item_named(studio, "visualDelete"))  # «Удалить» under the video shown
        wait_until(lambda: app.question.get("title") == "Удалить видео?")
        assert app.question["text"] == "Файл удалится с диска — вернуть его будет нельзя."
        app.answer(False)  # «Отмена»
        for _ in range(5):
            QApplication.processEvents()
        assert ("delete", "q1") not in client.visual_calls and (month / "q1.mp4").exists()
        click(window, item_named(studio, "visualDelete"))
        wait_until(lambda: app.question.get("title") == "Удалить видео?")
        app.answer(True)
        wait_until(lambda: not app.bg.busy and ("delete", "q1") in client.visual_calls, 10)
        assert not any(month.glob("q1*")), "the video's files stay"  # the player let its MP4 go
        assert [r["id"] for r in view.recent] == ["s1", "p1"] and view.videoFile == "" and not view.done

        thumb = item_named(studio, "visualDelete_p1")  # ✕ on a thumbnail: seen with the mouse over it
        assert not thumb.property("visible")
        window.grabWindow()
        middle = thumb.parentItem().mapToScene(QPointF(thumb.parentItem().width() / 2, 60))
        QTest.mouseMove(window, QPoint(int(middle.x()), int(middle.y())))
        wait_until(lambda: thumb.property("visible"))
        click(window, thumb)
        wait_until(lambda: app.question.get("title") == "Удалить картинку?")
        app.answer(True)
        wait_until(lambda: not app.bg.busy and ("delete", "p1") in client.visual_calls)
        assert not any(month.glob("p1*")) and (month / "film-f1-photo.png").exists()
        assert [r["id"] for r in view.recent] == ["s1"]

        view.pick("s1")  # a film's scene: the hub refuses, says why; shown again
        wait_until(lambda: view.videoFile.endswith("/s1.webp") and player.property("seekable"), 10)
        click(window, item_named(studio, "visualDelete"))
        wait_until(lambda: app.question.get("title") == "Удалить видео?")
        app.answer(True)
        wait_until(lambda: not app.bg.busy and "Не удалено: это сцена фильма «Лампа на столе»" in app.flashText, 10)
        assert view.videoFile.endswith("/s1.webp") and (month / "s1.mp4").exists()
        app.on_event({"type": "visual.deleted", "payload": {"id": "s1"}})  # the hub's word: deleted elsewhere
        assert view.recent == [] and view.videoFile == ""
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_studio_shows_a_videos_steps_or_its_time(qapp):
    """Stage 48's review: a video on the canvas said «снимаю видео…» and its card «снимаю», 0 %, for tens of minutes.
    Now its step, as a picture's - and a model that gives none (HunyuanVideo 1.5), the time it has taken."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.visual_videos = [{"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832,
                                 "steps": 4, "cfg": 1.0, "modes": ["text"]}]  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("рыжая лиса")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.hasModels and view.hasVideo)
        view.setMode("video")
        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        video = {**client.visual_jobs_list[0], "status": "running"}
        app.on_event({"type": "visual.changed", "payload": {"job": video}})
        app.on_event({"type": "visual.progress", "payload": {"id": video["id"], "step": 0, "steps": 0,
                                                              "seconds": 67.4, "preview": ""}})  # fmt: skip
        assert view.statusText == "снимаю: 1:07" and view.queue[0]["words"] == "снимаю: 1:07"
        app.on_event({"type": "visual.progress", "payload": {"id": video["id"], "step": 3, "steps": 20,
                                                              "seconds": 3725.0, "preview": ""}})  # fmt: skip
        assert view.statusText == "снимаю: шаг 3 из 20" and view.percent == 15.0
        assert view.queue[0]["words"] == "снимаю: шаг 3 из 20"
        app.on_event({"type": "visual.progress", "payload": {"id": video["id"], "step": 0, "steps": 0,
                                                              "seconds": 3725.0, "preview": ""}})  # fmt: skip
        assert view.statusText == "снимаю: 1:02:05"
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_studio_with_only_video_models_films(qapp):
    """48.8, found by the user on the stand: video models installed and no picture model - the Studio was empty, «Модели
    для картинок ещё нет» and its panel hidden, no video to film (`hasModels` counted the pictures alone). Now it opens
    on the video and films; a picture asked for is not to be had. «Картинка | Видео» is there all the same
    («Стабилизация» 2026-11-27, «нет переключателя картинка/видео» - it was hidden with one kind): «Картинка» says
    there is no model for it, and a click opens «Установки» on the picture models, the video kept."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.visual_videos = [{"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832,
                                 "steps": 4, "cfg": 1.0, "modes": ["text", "picture"]}]  # fmt: skip
        client.visual_models = lambda: {"models": [], "default": "", "videos": client.visual_videos}
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("рыжая лиса")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.loaded)
        studio = quick.window.findChild(QObject, "studioView")
        quick.window.grabWindow()
        assert view.hasModels and view.mode == "video"
        assert not item_named(studio, "visualInstall").property("visible")  # no «Поставить модель картинок» page
        assert item_named(studio, "visualDraw").property("visible")
        switch = item_named(studio, "visualMode")
        assert switch.property("visible") and [m["id"] for m in view.modes] == ["picture", "video", "audio"]
        assert view.modes[0]["tip"].startswith("Модели для картинок ещё нет") and view.modes[1]["tip"] == ""
        sheet = quick.window.findChild(QObject, "installSheet")
        picture = next(b for b in switch.childItems() if any(t.property("text") == "Картинка" for t in b.childItems()))
        click(quick.window, picture)
        wait_until(lambda: sheet.property("opened") and app.install_view.purpose == "image")
        assert view.mode == "video" and app.install_view.tab == "catalog"
        QMetaObject.invokeMethod(sheet, "close")
        wait_until(lambda: not sheet.property("visible"))
        view.setMode("picture")
        assert view.mode == "video"
        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        assert client.visual_calls[-1][0] == "video" and client.visual_calls[-1][1]["model"] == "wan"
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_the_studio_films_with_sound_by_a_switch_and_plays_it_with_a_volume(qapp):
    """52.5: a video model that films with sound - «Со звуком» in the Studio, on unless switched off, and «Звук»:
    what is heard, sent with the description; a model without - neither. A clip with sound is the engine's WebM:
    the window's lists and the player's still show its poster, the player plays its MP4 with the sound - a speaker
    to switch it off and a volume beside the time; a silent clip has neither. Saved as MP4 only. Real QML, clicked
    with the mouse; a real WebM with sound, its MP4 and poster made by a real ffmpeg, as the hub makes them."""
    from pathlib import Path

    from PySide6.QtCore import QObject, QPoint, QPointF
    from PySide6.QtTest import QTest

    from app.ui.main import QuickApp
    from hub import ffmpeg
    from tests.test_ffmpeg import _clip_with_sound

    program = Path(shutil.which("ffmpeg"))
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text"], "sound": True},
                                {"model_id": "wan", "name": "Wan", "tier": "video", "size": 832, "steps": 4,
                                 "cfg": 1.0, "modes": ["text"], "sound": False}]  # fmt: skip
        client.visual_models = lambda: {"models": [], "default": "", "videos": client.visual_videos}
        clip = app.paths.media / "2026-11" / "s1.webm"
        clip.parent.mkdir(parents=True, exist_ok=True)
        _clip_with_sound(program, clip, 49)
        ffmpeg.to_mp4(program, clip, clip.with_suffix(".mp4"))
        ffmpeg.poster(program, clip, clip.with_suffix(".jpg"))
        quiet = app.paths.media / "2026-11" / "q1.webp"
        quiet.write_bytes(animated_clip(COLOURS[:4]))
        ffmpeg.to_mp4(program, quiet, quiet.with_suffix(".mp4"))
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("дождь на улице")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.loaded)
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        view.setModel("ltx")
        sound, words = item_named(studio, "visualSound"), item_named(studio, "visualSoundWords")
        wait_until(lambda: sound.property("visible") and sound.property("checked") and words.property("visible"))
        words.setProperty("text", "шум дождя, проезжает машина")
        click(window, item_named(studio, "visualDraw"))
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        spec = client.visual_calls[-1][1]
        assert (spec["model"], spec["sound"], spec["sound_words"]) == ("ltx", True, "шум дождя, проезжает машина")
        app.on_event({"type": "visual.changed", "payload": {"job": {**client.visual_jobs_list[0], "status": "failed",
                                                                    "error": "x"}}})  # fmt: skip
        wait_until(lambda: not view.busy)

        click(window, sound)  # off: silent, nothing said of the sound
        wait_until(lambda: not sound.property("checked") and not words.property("visible"))
        view.draw()
        wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 2)
        spec = client.visual_calls[-1][1]
        assert spec["sound"] is False and "sound_words" not in spec
        app.on_event({"type": "visual.changed", "payload": {"job": {**client.visual_jobs_list[0], "status": "failed",
                                                                    "error": "x"}}})  # fmt: skip
        view.setModel("wan")  # a model that films no sound: no switch
        wait_until(lambda: not sound.property("visible") and not words.property("visible"))
        view.draw()
        wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 3)
        assert "sound" not in client.visual_calls[-1][1]
        app.on_event({"type": "visual.changed", "payload": {"job": {**client.visual_jobs_list[0], "status": "failed",
                                                                    "error": "x"}}})  # fmt: skip
        wait_until(lambda: not view.busy)

        base = {"kind": "video", "prompt": "дождь на улице", "model_id": "ltx", "status": "done", "seconds": 64.0,
                "width": 64, "height": 64, "frames": 49, "fps": 24, "seed": 1, "error": ""}  # fmt: skip
        for job in ({**base, "id": "q1", "file": "2026-11/q1.webp", "frames": 4},
                    {**base, "id": "s1", "file": "2026-11/s1.webm", "sound": 1}):  # fmt: skip
            app.on_event({"type": "visual.changed", "payload": {"job": job}})
        view.pick("s1")
        video, player = item_named(studio, "visualVideo"), item_named(studio, "visualPlayer")
        wait_until(lambda: video.property("seekable") and video.property("loud"), 10)
        assert view.videoFile.endswith("/s1.jpg") and view.videoMp4.endswith("/s1.mp4") and view.videoLoud
        thumbs = {r["id"]: r["source"] for r in view.recent}
        assert thumbs["s1"].endswith("/s1.jpg") and thumbs["q1"].endswith("/q1.webp")
        speaker = video.findChild(QObject, "videoSpeaker")
        mute, volume = item_named(player, "visualMute"), item_named(player, "visualVolume")
        assert mute.property("visible") and volume.property("visible")
        assert not speaker.property("muted") and abs(speaker.property("volume") - view.volume) < 0.01
        click(window, mute)
        wait_until(lambda: speaker.property("muted") and view.muted)
        window.grabWindow()  # laid out anew: the speaker's click changed the row

        def at(fraction: float) -> QPoint:
            point = volume.mapToScene(QPointF(volume.width() * fraction, volume.height() / 2))
            return QPoint(round(point.x()), round(point.y()))

        left = Qt.MouseButton.LeftButton  # dragged from its left end to the middle
        QTest.mousePress(window, left, Qt.KeyboardModifier.NoModifier, at(0.1))
        for step in range(1, 9):
            deadline = time.monotonic() + 0.02
            while time.monotonic() < deadline:
                QApplication.processEvents()
            QTest.mouseMove(window, at(0.1 + 0.05 * step))
        QTest.mouseRelease(window, left, Qt.KeyboardModifier.NoModifier, at(0.5))
        wait_until(lambda: not speaker.property("muted") and 0.3 < speaker.property("volume") < 0.7)
        assert abs(view.volume - speaker.property("volume")) < 0.01 and not view.muted

        view.pick("q1")  # a silent one: nothing to switch off
        wait_until(lambda: video.property("seekable") and not video.property("loud"), 10)
        wait_until(lambda: not mute.property("visible") and not volume.property("visible"))
        assert view.videoFile.endswith("/q1.webp") and not view.videoLoud
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_empty_studio_offers_a_model_for_pictures_and_one_for_video(qapp):
    """The fix after 0.1.15, the user's complaint: the Studio films too, and its empty page spoke of pictures alone
    («Модели для картинок ещё нет», one button). Now «Поставить модель картинок» opens «Подборка», «Рисовать»;
    «Поставить модель для видео» - the same, the checked video model's card framed and scrolled into sight; «Другие
    модели для видео» - «Поиск», «Видео», «Поместится в видеопамять». Each takes the sheet to its own tab, whatever
    tab the sheet was left on. Clicked with the mouse."""
    from PySide6.QtCore import QMetaObject, QObject, QPointF

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_models = lambda: {"models": [], "default": "", "videos": []}
        listed = client.install_pictures()
        flux = {**listed["models"][1], "id": "flux2-klein-4b", "name": "FLUX.2 klein 4B", "tier": "main"}
        wan = {**listed["models"][1], "id": "wan2.2-ti2v-5b-turbo", "name": "Wan2.2 TI2V 5B Turbo", "kind": "video",
               "tier": "video", "about": {"ru": "Видео по словам и по картинке"}}  # fmt: skip
        client.install_pictures = lambda: {**listed, "models": [*listed["models"], flux, wan]}
        for program in client.program_list:
            program["fresh"] = False  # the question about a new program would cover the screen
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        window.resize(1100, 480)  # the video model's card, the last, is below the fold
        app.setMode("studio")
        view, studio = app.install_view, window.findChild(QObject, "studioView")
        wait_until(lambda: not app.bg.busy and app.visual_view.loaded)
        sheet = window.findChild(QObject, "installSheet")
        body = sheet.property("contentItem")
        tabs, flick = item_named(body, "installTabs"), item_named(body, "sheetFlick")

        def opened_by(name):
            if sheet.property("visible"):
                QMetaObject.invokeMethod(sheet, "close")
                wait_until(lambda: not sheet.property("visible"))
            click(window, item_named(studio, name))
            wait_until(lambda: sheet.property("opened") and not app.bg.busy)

        view.setTab("jobs")  # the sheet was left on «Установки»
        opened_by("visualInstall")
        wait_until(lambda: lit(tabs) == ["catalog"])
        assert (view.tab, view.purpose, view.shownSet) == ("catalog", "image", "")
        assert lit(item_saying(body, "Рисовать").parentItem().parentItem()) == ["image"]

        view.setTab("search")
        opened_by("visualInstallVideo")
        wait_until(lambda: lit(tabs) == ["catalog"] and view.shownSet == "wan2.2-ti2v-5b-turbo")
        card = item_saying(body, "Wan2.2 TI2V 5B Turbo")
        while card.property("framed") is None:
            card = card.parentItem()

        def in_sight():
            window.grabWindow()
            top = card.mapToItem(flick, QPointF(0, 0)).y()
            return top >= 0 and top + card.height() <= flick.height()

        wait_until(in_sight)
        assert card.property("framed") and flick.property("contentY") > 0  # scrolled to it

        view.setTab("catalog")
        opened_by("visualMoreVideo")
        wait_until(lambda: lit(tabs) == ["search"])
        task, size = item_named(body, "installSearchTask"), item_named(body, "installSearchSize")
        wait_until(lambda: lit(task) == ["video"] and lit(size) == ["fits"])
        asked = client.install_calls[-1]
        assert asked[0] == "search" and (asked[1]["task"], asked[1]["size"]) == ("video", "fits")
        assert view.shownSet == ""
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_window_opened_on_the_studio_loads_it(qapp):
    """The Studio's audit, А1: the Studio asked the hub for its models and lists only when it became visible, and a
    window closed on «Студия» opens with it visible from the start - no change, no load: an empty grey screen until
    the person went to «Чаты» and back. Now what the window reads when the hub is there (`reload_all`) includes the
    Studio's models, its latest jobs, the pieces of sound and the films when «Студия» is the screen shown - at the
    start and after the hub came back."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    paths = data_paths().ensure()
    kept = QSettings(str(paths.root / "app.ini"), QSettings.Format.IniFormat)
    kept.setValue("ui/mode", "studio")  # the window was closed on «Студия»
    kept.sync()
    del kept
    quick = QuickApp(qapp, paths, connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        for one in client.program_list:
            one["fresh"] = False  # the question about a new program would cover the Studio's top
        client.piece_list = [{"id": "s1", "kind": "voice", "words": "Привет.", "voice": "ryan", "seconds": None,
                              "status": "queued", "error": "", "file": ""}]  # fmt: skip
        client.new_film({"idea": "Ролик о латунной лампе", "seconds": 15})
        app.attach(client, start_events=False)
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        assert app.mode == "studio" and studio.property("visible")
        wait_until(lambda: not app.bg.busy)
        for _ in range(10):
            QApplication.processEvents()
        view, audio, films = app.visual_view, app.audio_view, app.film_view
        assert view.loaded and view.hasModels  # on the old code: never asked
        window.grabWindow()
        assert item_named(studio, "visualPrompt").property("visible")
        assert item_named(studio, "visualDraw").property("visible")
        assert [p["id"] for p in audio.pieces] == ["s1"] and [f["id"] for f in films.filmChoices] == ["", "f1"]

        # the hub came back (it was restarted): what it has now is read again, the Studio still on the screen
        client.piece_list[0]["status"] = "failed"
        client.visual_videos = [{"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832,
                                 "steps": 4, "cfg": 1.0}]  # fmt: skip
        app.reload_all()
        wait_until(lambda: not app.bg.busy and view.hasVideo)
        assert audio.pieces[0]["status"] == "failed"
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_model_installed_from_the_empty_studio_appears_there(qapp):
    """The Studio's audit, А1: the empty Studio offers to install a model; the install's sheet is not a change of the
    Studio's `visible`, so the model just installed did not appear - «Моделей … ещё нет» stayed with the model on the
    disk. Now an install that is done (or a model removed) reads the Studio's models again while it is the screen
    shown."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        for one in client.program_list:
            one["fresh"] = False
        client.visual_models = lambda: {"models": [], "default": "", "videos": []}
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        window.resize(1400, 900)
        window.show()
        app.setMode("studio")
        view, studio = app.visual_view, window.findChild(QObject, "studioView")
        wait_until(lambda: not app.bg.busy and view.loaded)
        window.grabWindow()
        assert not view.hasModels and item_named(studio, "visualInstall").property("visible")
        del client.visual_models  # the hub has the model now
        job = {"id": "p1", "repo": "leejet/Z-Image-Turbo-GGUF", "quant": "Q4_K", "name": "Z-Image-Turbo",
               "model_id": "z-image-turbo", "status": "done", "done_bytes": 1, "total_bytes": 1, "percent": 100.0,
               "error": "", "trial": {"seconds": 2.0}, "files": []}  # fmt: skip
        send(app, "install.changed", {"job": job})
        wait_until(lambda: not app.bg.busy and view.hasModels)  # on the old code: never
        window.grabWindow()
        assert not item_named(studio, "visualInstall").property("visible")
        assert item_named(studio, "visualPrompt").property("visible")
        assert quick.warnings == []
    finally:
        quick.close()


def shown_texts(root):
    """What the visible items below `root` say - each `text` that is not empty."""
    out = []
    for child in root.childItems():
        if not child.isVisible():
            continue
        if isinstance(said := child.property("text"), str) and said:
            out.append(said)
        out += shown_texts(child)
    return out


def test_the_studio_says_it_did_not_load_and_loads_by_a_click(qapp):
    """The Studio's audit, А1: one failed `GET /v1/visual/models` (the hub busy, the link down for a moment) left the
    Studio an empty screen with no word - the error was dropped, and neither the columns nor «Моделей ещё нет» are
    shown before the first answer. Now the screen says it and offers «Повторить»."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        for one in client.program_list:
            one["fresh"] = False

        def refused():
            raise HubError("хаб не отвечает (timed out)")

        client.visual_models = refused
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        window.resize(1400, 900)
        window.show()
        app.setMode("studio")
        view, studio = app.visual_view, window.findChild(QObject, "studioView")
        wait_until(lambda: not app.bg.busy)
        for _ in range(10):
            QApplication.processEvents()
        window.grabWindow()
        assert not view.loaded
        said = shown_texts(studio)
        assert "Студия не загрузилась: хаб не отвечает (timed out)" in said, said  # on the old code: nothing at all
        del client.visual_models  # the hub answers again
        click(window, item_saying(studio, "Повторить"))
        wait_until(lambda: not app.bg.busy and view.loaded)
        window.grabWindow()
        assert item_named(studio, "visualPrompt").property("visible")
        assert not any("не загрузилась" in text for text in shown_texts(studio))
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_studio_chooses_its_model_and_films_by_two_frames(qapp, tmp_path):
    """48.7б: in the Studio the model is chosen - «Авто» as «Быстрее ↔ Качественнее» says, or one of those installed;
    a video by words, by a picture or by two frames as its model films (the hub's `modes`): the first frame as «По
    картинке» takes one, the last one beside it."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.visual_videos = [
            {"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832, "steps": 4, "cfg": 1.0,
             "modes": ["text", "picture"]},
            {"model_id": "i2v", "name": "Wan2.2 I2V A14B", "tier": "video", "size": 832, "steps": 20, "cfg": 3.5,
             "modes": ["picture", "frames"], "clip": {"fps": 16}}]  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("рыжая лиса")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.hasModels and view.hasVideo)
        (tmp_path / "first.png").write_bytes(PICTURE)
        (tmp_path / "last.png").write_bytes(PICTURE)
        view.setMode("video")
        view.chooseSource(QUrl.fromLocalFile(str(tmp_path / "first.png")).toString())
        wait_until(lambda: not app.bg.busy and view.hasSource)  # (Б12) made a PNG off the window's thread
        view.draw()  # a video by a picture: the picture goes with it
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        assert client.visual_calls[-1][0] == "video" and "from_png" in client.visual_calls[-1][1]
        client.visual_jobs_list[0]["status"] = "done"
        app.on_event({"type": "visual.changed", "payload": {"job": client.visual_jobs_list[0]}})
        view.clearSource()
        view.setMode("picture")
        assert [(c["id"], c["selected"]) for c in view.modelChoices] == [
            ("", True), ("flux2-klein-4b", False), ("z-image-turbo", False)]  # «Авто» first  # fmt: skip
        view.setModel("z-image-turbo")
        assert view.modelName == "Z-Image-Turbo" and view.modelText.startswith("Z-Image-Turbo")
        assert not view.choice  # a model chosen: «Быстрее ↔ Качественнее» has nothing to choose
        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1][0] == "draw")
        assert client.visual_calls[-1][1]["model"] == "z-image-turbo"
        client.visual_jobs_list[0]["status"] = "done"
        app.on_event({"type": "visual.changed", "payload": {"job": client.visual_jobs_list[0]}})

        view.setMode("video")
        assert view.modelName == "Авто" and [c["id"] for c in view.modelChoices] == ["", "wan", "i2v"]
        assert [m["id"] for m in view.videoModes] == ["text", "picture", "frames"]  # what one of them films
        view.setVideoMode("frames")
        assert view.modelText.startswith("Wan2.2 I2V A14B")  # «Авто»: the one that films by two frames
        view.draw()  # no first frame yet: nothing goes
        assert [c[0] for c in client.visual_calls] == ["video", "draw"]
        view.chooseSource(QUrl.fromLocalFile(str(tmp_path / "first.png")).toString())
        view.chooseLast(QUrl.fromLocalFile(str(tmp_path / "last.png")).toString())
        wait_until(lambda: not app.bg.busy)  # (Б12) both made PNGs off the window's thread
        assert view.hasSource and view.hasLast and view.lastSource.startswith("image://pictures/last/")
        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1][0] == "video")
        spec = client.visual_calls[-1][1]
        assert spec["model"] == "i2v" and "from_png" in spec and "last_png" in spec and "strength" not in spec
        assert QImage.fromData(base64.b64decode(spec["last_png"]), "PNG").size() == QSize(32, 32)

        view.setModel("wan")
        assert [m["id"] for m in view.videoModes] == ["text", "picture"] and view.videoMode == "picture"
        assert not view.hasLast or view.videoMode != "frames"  # the last frame: not with this model
        view.clearSource()
        view.setVideoMode("text")
        studio = quick.window.findChild(QObject, "studioView")
        quick.window.grabWindow()
        assert item_named(studio, "visualModel") is not None and item_named(studio, "visualVideoMode") is not None
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_an_install_going_on_shows_in_the_status_bar_from_the_start(qapp):
    """2026-10-28: the window learns of an install going on as it connects - the status bar shows it before the
    sheet is ever opened, and follows its progress."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.install_jobs_list = [{"id": "j9", "repo": "ggml-org/Qwen3-1.7B-GGUF", "quant": "Q8_0",
                                     "name": "Qwen3 1.7B Q8_0", "model_id": "qwen3-1.7b-q8_0", "status": "downloading",
                                     "done_bytes": 1_100_000_000, "total_bytes": 2_200_000_000,
                                     "percent": 50.0}]  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.install_view.status["name"])
        assert app.install_view.status["name"] == "Qwen3 1.7B Q8_0" and app.install_view.status["text"] == "50 %"
        progress = {"id": "j9", "done_bytes": 1_650_000_000, "total_bytes": 2_200_000_000, "speed": 22_000_000}
        app.on_event({"type": "install.progress", "payload": progress})
        assert app.install_view.status["text"] == "75 % · 22,0 МБ/с · ещё ≈ 25 с"
        for _ in range(10):
            QApplication.processEvents()
        assert quick.window.findChild(QObject, "statusInstall").property("visible")
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_card_given_shows_in_the_status_bar_and_continue_gives_it_back(qapp):
    """48.9д (the user's word): while «Выгрузить» has given the card to the person, the window's status line says so,
    with «Продолжить» - which gives it back; the Studio's queue says why it waits, tuning what it waits for; the
    question before «Выгрузить» says the card stays the person's."""
    from PySide6.QtCore import QObject

    from app.ui import model_setup as ms
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.status = lambda: {**STATUS, "card": {"given": True, "studio_held": True}}
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.status.get("given"))
        for _ in range(10):
            QApplication.processEvents()
        line = quick.window.findChild(QObject, "statusCard")
        assert line is not None and line.property("visible")
        assert "отдана" in quick.window.findChild(QObject, "statusCardText").property("text")
        assert quick.window.findChild(QObject, "statusContinue").property("visible")
        app.continueCard()
        wait_until(lambda: ("gpu_continue",) in client.log)
        app.on_event({"type": "system.status", "payload": {**STATUS, "card": {"given": False, "studio_held": False}}})
        for _ in range(10):
            QApplication.processEvents()
        assert not line.property("visible")
        waiting = {"status": "waiting", "model_id": "big", "why": "given"}
        assert "Продолжить" in ms.tune_text({"results": {}, "job": waiting}, "big")
        assert "тишины" in ms.tune_text({"results": {}, "job": {**waiting, "why": "quiet"}}, "big")
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_models_question_in_a_chat_and_the_chats_rights_chip(qapp):
    """2026-10-28 (the user's word): a chat's model asks with answers to pick - the card over the input has them as
    buttons, the input answers it too; the chat's rights are a chip of the input, each explained; an agent's question
    has its answers as buttons."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.chat_questions = lambda cid: {"questions": []}
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.setMode("chats")
        opened(app)
        options = [{"label": "README.md", "description": "описание проекта"}, {"label": "notes.txt"}]
        send(app, "run.question", {"run_id": "c1", "id": "q7", "question": "Какой файл?", "options": options})
        for _ in range(10):
            QApplication.processEvents()
        card = quick.window.findChild(QObject, "chatQuestion")
        assert card.property("visible") and app.chatQuestion["question"] == "Какой файл?"
        assert [o["label"] for o in app.chatQuestion["options"]] == ["README.md", "notes.txt"]  # its buttons
        assert not [c for c in client.auto_calls if c[0] == "answer"]
        app.answerChat("README.md")  # a button
        wait_until(lambda: not app.bg.busy and ("answer", "c1", "q7", "README.md") in client.auto_calls)
        assert app.chatQuestion == {} and app.flashText == "Ответ передан модели"
        send(app, "run.question", {"run_id": "c1", "id": "q8", "question": "А дальше?", "options": []})
        app.send("  своими словами  ")  # the input answers it
        wait_until(lambda: not app.bg.busy and ("answer", "c1", "q8", "своими словами") in client.auto_calls)
        send(app, "run.question", {"run_id": "other", "id": "q9", "question": "?", "options": []})
        assert app.chatQuestion == {} and app.flashText.startswith("Модель спрашивает в «")  # another chat's

        assert app.chatModeName == "Спрашивать"
        items = app.chatModeItems
        assert [i["id"] for i in items[1:]] == ["read_only", "ask", "sandbox", "trusted"] and all(
            i["note"] for i in items[1:]) and items[2]["selected"]  # fmt: skip
        assert quick.window.findChild(QObject, "chatModeChip").property("text") == "Спрашивать"
        app.setChatMode("trusted")  # an open chat: saved at once - after «Включить» (0.1.17)
        app.answer(True)
        wait_until(lambda: not app.bg.busy and ("context", "c1", {"mode": "trusted"}) in client.log)
        assert app.chatModeName == "Доверенный"
        app.newChat()
        app.setChatMode("read_only")  # a chat not made yet: with its first message
        assert app.chatModeName == "Только чтение" and not [e for e in client.log if e[0] == "context" and e[1] == "c2"]
        app.send("привет")
        wait_until(lambda: not app.bg.busy and client.sent)
        assert ("context", "c2", {"mode": "read_only"}) in client.log

        view = app.autonomy_view  # an agent's question: its answers as buttons
        client.run_list = [dict(AUTO_RUN)]
        plan = {**AUTO_PLAN, "questions": [{"id": "q1", "question": "Считать пустые?", "status": "pending",
                                            "options": [{"label": "Да"}, {"label": "Нет"}]}]}  # fmt: skip
        client.run_plan = lambda run_id: plan
        view.load()
        app.setMode("agent")
        view.select("auto1")
        wait_until(lambda: not app.bg.busy and view.task.get("question", {}).get("options"))
        for _ in range(10):
            QApplication.processEvents()
        assert [o["label"] for o in view.task["question"]["options"]] == ["Да", "Нет"]  # its buttons
        view.answer("q1", "Нет")
        wait_until(lambda: not app.bg.busy and ("answer", "auto1", "q1", "Нет") in client.auto_calls)
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_projects_sessions_stay_in_projects(qapp):
    """2026-10-28 (the user's word): «Проекты» has the project's own chats under its files - «Новый сеанс» begins one,
    it opens in place of the overview and never goes over to «Чаты»; «Чаты» lists only ordinary chats."""
    from datetime import UTC, datetime

    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        plain = client.conversations
        now = datetime.now(UTC).isoformat().replace("+00:00", "Z")

        def conversations():
            found = plain()
            return {**found, "conversations": [{"id": "s1", "title": "Сеанс проекта", "updated_at": now,
                                                "last_model_id": "llama-swap/coder", "home_project": "p1"},
                                               *found["conversations"]]}  # fmt: skip

        client.conversations = conversations
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.conversations and app.projects.items)
        app.projects.openProject("p1")
        wait_until(lambda: not app.bg.busy and app.projects.currentId == "p1")
        assert "s1" not in [c["id"] for c in app.chats]  # «Чаты»: ordinary chats only
        app.setMode("projects")
        for _ in range(10):
            QApplication.processEvents()
        assert [c["id"] for c in app.projectChats] == ["s1"] and not app.showProjectChat
        block = quick.window.findChild(QObject, "projectChats")
        assert block.property("visible") and app.projectChatsHeight == 0  # as tall as its chats need
        natural = block.property("height")
        app.setProjectChatsHeight(260)  # its line dragged up: kept in app.ini
        for _ in range(5):
            QApplication.processEvents()
        assert block.property("height") == 260 and int(app.settings.value("projects/chatsHeight")) == 260
        app.setProjectChatsHeight(10)  # too low: the list keeps its header and two rows
        for _ in range(5):
            QApplication.processEvents()
        assert block.property("height") == 76
        app.setProjectChatsHeight(0)  # a double click: back to as tall as needed
        for _ in range(5):
            QApplication.processEvents()
        assert block.property("height") == natural
        app.settings.remove("projects/chatsHeight")
        app.openProjectChat("s1")  # opens in «Проекты», in place of the overview
        wait_until(lambda: not app.bg.busy and app.currentId == "s1")
        assert app.mode == "projects" and app.showProjectChat
        # its requests show over it, as in «Чаты» (2026-10-28: a Claude Code session waited unseen)
        banner = quick.window.findChild(QObject, "approvalBanner")
        app.flash("")
        listing = {"command": "Get-ChildItem"}
        waiting = {**APPROVAL, "id": "ap-s1", "conversation_id": "s1", "tool": "PowerShell", "kind": "command",
                   "input": listing, "preview": {"kind": "command", "text": listing["command"]}}  # fmt: skip
        app.approvals.on_event("approval.requested", {"approval": waiting})
        wait_until(lambda: banner.property("opacity") == 1)
        assert app.approvals.card["id"] == "ap-s1" and "ждёт подтверждения" not in app.flashText
        app.showProjectOverview()
        wait_until(lambda: not banner.property("visible"))  # the overview: the shield says it
        app.openProjectChat("s1")
        app.approvals.on_event("approval.decided", {"approval": {**waiting, "status": "allowed"}})
        app.showProjectOverview()
        assert not app.showProjectChat and app.mode == "projects"

        app.newProjectChat()  # «Новый сеанс»
        assert app.mode == "projects" and app.showProjectChat and app.currentId == ""
        app.send("что в этом проекте?")
        wait_until(lambda: not app.bg.busy and client.sent)
        assert ("create", "p1") in client.log  # made as the project's session
        assert app.mode == "projects" and app.showProjectChat and app.currentId == "c2"  # it stayed in «Проекты»

        app.newChatAbout("p1")  # the overview's chat button: a session, still in «Проекты»
        assert app.mode == "projects" and app.showProjectChat and app.currentId == ""
        app.setMode("chats")  # «Чаты» never shows a project's session
        assert app.currentId == "" and not app.showProjectChat
        app.openChat("s1")  # a session opened from elsewhere (a card, the palette): in its project
        wait_until(lambda: not app.bg.busy and app.currentId == "s1")
        assert app.mode == "projects" and app.showProjectChat
        app.openChat("c1")  # an ordinary chat from «Проекты»: back to «Чаты»
        wait_until(lambda: not app.bg.busy and app.currentId == "c1")
        assert app.mode == "chats" and not app.showProjectChat
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_file_opens_over_the_projects_session(qapp):
    """2026-10-29 (the user's word: «почему нельзя открыть файлы внутри проекта»): with a project's session open, a
    file chosen in the tree or found by search loaded behind the session and never showed. It shows now; «Обзор
    проекта» shows the overview, the open file closed."""
    from datetime import UTC, datetime

    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        plain = client.conversations
        now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        session = {"id": "s1", "title": "Сеанс", "updated_at": now, "home_project": "p1"}
        client.conversations = lambda: {**plain(), "conversations": [session, *plain()["conversations"]]}
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.conversations and app.projects.items)
        app.projects.openProject("p1")
        app.setMode("projects")
        wait_until(lambda: not app.bg.busy and app.projects.currentId == "p1")
        app.openProjectChat("s1")
        wait_until(lambda: not app.bg.busy and app.showProjectChat)
        code = quick.window.findChild(QObject, "codeView")
        app.projects.openFile("README.md", False)  # a click in the tree
        wait_until(lambda: not app.bg.busy and app.projects.openPath == "README.md")
        assert not app.showProjectChat and app.mode == "projects" and code.property("visible")
        app.openProjectChat("s1")
        wait_until(lambda: not app.bg.busy and app.showProjectChat)
        app.projects.openFileAt("src/app.py", 2)  # a search result
        wait_until(lambda: not app.bg.busy and app.projects.openPath == "src/app.py")
        assert not app.showProjectChat and code.property("visible")
        app.showProjectOverview()  # «Обзор проекта»: the overview, not the file
        assert app.projects.openPath == "" and quick.window.findChild(QObject, "projectOverview").property("visible")
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_sidebar_is_as_wide_as_dragged(qapp):
    """2026-10-28 (the user's word): the sidebar's right edge moves; its width is kept, within limits; a double click
    gives the usual width back."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        quick.window.resize(1280, 860)
        sidebar = quick.window.findChild(QObject, "sidebar")
        assert app.sidebarWidth == 264 and sidebar.property("width") == 264
        assert quick.window.findChild(QObject, "sidebarGrip") is not None
        app.setSidebarWidth(380)
        for _ in range(5):
            QApplication.processEvents()
        assert sidebar.property("width") == 380 and int(app.settings.value("ui/sidebarWidth")) == 380
        app.setSidebarWidth(50)  # too narrow: the least it may be
        assert app.sidebarWidth == 200
        app.setSidebarWidth(5000)  # too wide: the most, and the window keeps its main area
        for _ in range(5):
            QApplication.processEvents()
        assert app.sidebarWidth == 560 and sidebar.property("width") == 560
        app.setSidebarWidth(0)  # a double click
        assert app.sidebarWidth == 264
        app.settings.remove("ui/sidebarWidth")
        assert quick.warnings == []
    finally:
        quick.close()


def test_what_the_hub_keeps_in_the_settings(qapp):
    """2026-10-28 (D30, Q4): «Настройки → Хаб» says how long and how much the hub keeps and what it takes now; the
    limits are set there, and «Очистить старое сейчас» prunes at once. («мелочи» Х17) The project's files a sandbox's
    copy went over are kept and pruned too - the line names them."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.retention)
        kept = app.retention
        assert (kept["days"], kept["maxGb"]) == ("90", "2")
        assert kept["usage"] == ("снимки файлов 12 МБ · снимки экрана 0 МБ · журналы терминалов 3,0 ГБ · "
                                 "файлы из чатов 0 МБ · картинки 0 МБ · файлы, заменённые песочницей 5 МБ")  # fmt: skip
        app.setRetention("90", "2")  # nothing changed: nothing sent
        app.setRetention("тридцать", "2")
        assert app.flashError and not [e for e in client.log if e[0] == "retention"]
        app.setRetention("30", "1,5")
        wait_until(lambda: not app.bg.busy and ("retention", 30, 1.5) in client.log)
        assert app.retention["days"] == "30" and app.retention["maxGb"] == "1,5"
        app.pruneKept()
        wait_until(lambda: not app.bg.busy and ("prune",) in client.log)
        assert app.flashText == "Удалено старых файлов: 3"
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_refused_term_of_keeping_goes_back_and_the_bounds_are_said(qapp):
    """The settings' audit, Н48 and beside it: «3» days, refused (7–3650), stayed in its field, and the size changed
    next sent it again - refused for the days; the bounds were said only by a refusal; with no hub, leaving a field
    said «дни — целое число…» of fields nobody had typed in; «inf» passed to the client's JSON (English back). Now a
    refused number goes back to the one kept, the bounds are said under the fields, the fields are off until the hub
    has said its terms, and «inf» is no number."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp
    from hub.retention import DAYS, MAX_GB

    class Bounded(FakeClient):
        def set_retention(self, days, max_gb):
            if days < DAYS[0]:
                self.log.append(("refused", days, max_gb))
                raise HubError("сколько дней хранить: целое от 7 до 3650", status=422)
            return super().set_retention(days, max_gb)

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        sheet = quick.window.findChild(QObject, "settingsHub")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened"))
        days, size = quick.window.findChild(QObject, "retentionDays"), quick.window.findChild(QObject, "retentionGb")
        assert not days.property("enabled") and not size.property("enabled")  # no hub: nothing to change
        app.setRetention("", "")
        assert not app.flashError
        client = Bounded()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.retention and days.property("text") == "90")
        bounds = quick.window.findChild(QObject, "retentionBounds").property("text")
        low, high = (f"{gb:g}".replace(".", ",") for gb in MAX_GB)
        assert bounds == f"можно: от {DAYS[0]} до {DAYS[1]} дней, от {low} до {high} ГБ"
        click(quick.window, days)
        typed(quick.window, [SELECT_ALL, Qt.Key.Key_3, Qt.Key.Key_Tab])  # on to the size's field
        wait_until(lambda: not app.bg.busy and ("refused", 3, 2.0) in client.log)
        assert app.flashError and "от 7 до 3650" in app.flashText
        assert days.property("text") == "90"  # the old code: «3»
        typed(quick.window, [SELECT_ALL, Qt.Key.Key_5, Qt.Key.Key_Return])
        wait_until(lambda: not app.bg.busy and ("retention", 90, 5.0) in client.log)  # the old code: (3, 5), refused
        app._set_flash("")
        app.setRetention("90", "inf")
        assert app.flashError and app.flashText == "Хранение: дни — целое число, размер — число гигабайт"
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_hub_and_startup_sheets_read_their_state_when_opened(qapp):
    """The settings' audit, Н49: «Сейчас: …» of «Хранение» and the state of «Запуск» were read when the window
    connected and never again - opened an hour later they showed what was then. Now each opening reads them."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    class Changing(FakeClient):
        kept_bytes = 12 * 1024**2

        def retention(self):
            found = super().retention()
            found["usage"]["snapshots"]["bytes"] = self.kept_bytes
            return found

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = Changing()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.retention and app.autostart)
        assert app.retention["usage"].startswith("снимки файлов 12 МБ")
        client.kept_bytes = 700 * 1024**2  # the hub went on keeping
        client.started["login"] = True  # changed in another window
        for name, read in (("settingsHub", lambda: app.retention["usage"].startswith("снимки файлов 700 МБ")),
                           ("settingsStartup", lambda: app.autostart["login"] is True),
                           ("settingsTray", lambda: app.autostart["login"] is True)):  # fmt: skip
            if name == "settingsTray":
                client.started["login"] = False
                read = lambda: app.autostart["login"] is False  # noqa: E731
            sheet = quick.window.findChild(QObject, name)
            QMetaObject.invokeMethod(sheet, "open")
            wait_until(lambda s=sheet, r=read: s.property("opened") and not app.bg.busy and r(), timeout=3)
            QMetaObject.invokeMethod(sheet, "close")
            wait_until(lambda s=sheet: not s.property("opened"))
        assert quick.warnings == []
    finally:
        quick.close()


def test_cleaning_the_old_now_says_it_goes_and_goes_once(app):
    """The settings' audit, Н51 (the window's part): «Очистить старое сейчас» on a big store - the hub walks every
    project's folders and git - gave up after the client's 30 s («хаб не отвечает») while the hub went on, and a
    second click sent a second cleaning. Now it waits for the hub up to 10 minutes, the button says «Чищу…» and is
    off until the answer. (The 10 minutes reaching the request: tests/test_app_client.py.)"""
    import threading

    let_go = threading.Event()
    prune = app.client.prune_kept

    def slow_prune(timeout=None):
        let_go.wait(10)
        return prune()

    app.client.prune_kept = slow_prune
    app.pruneKept()
    app.pruneKept()
    going = app.property("pruning")
    let_go.set()
    wait_until(lambda: not app.bg.busy)
    assert [e for e in app.client.log if e[0] == "prune"] == [("prune",)]  # the old code: two
    assert going is True and not app.pruning
    assert app.flashText == "Удалено старых файлов: 3"


def test_unloading_the_local_model_from_the_hub_sheet_is_asked_first(qapp):
    """The settings' audit, Н53: «Выгрузить локальную модель» in «Настройки → Хаб» unloaded at once - an answer going
    on was cut with no question, while the sidebar's button asks first. The sheet's asks the same question now."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.status.get("loaded") == ["coder"])
        sheet = quick.window.findChild(QObject, "settingsHub")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened"))
        click(quick.window, item_saying(sheet.property("contentItem"), "Выгрузить локальную модель"))
        QApplication.processEvents()
        assert app.question.get("title") == "Выгрузить coder?" and app.question["confirm"] == "Выгрузить"
        assert getattr(client, "unloaded", 0) == 0  # asked, nothing done yet
        app.answer(True)
        wait_until(lambda: getattr(client, "unloaded", 0) == 1)
        assert quick.warnings == []
    finally:
        quick.close()


def test_stopping_the_hub_from_its_sheet_stops_everything_and_says_what_goes(app):
    """The settings' audit, Н52: «Остановить хаб и выйти» stopped the hub alone - llama-swap and the loaded model
    stayed in the video memory - and its question said only that answers would be cut. It stops everything now, as
    «Выход» in the tray does, and the question says what goes with it."""
    stops = []
    app.client.shutdown = lambda everything=False: stops.append(everything)
    app.stopHub()
    asked = dict(app.question)
    app.answer(True)
    wait_until(lambda: stops and not app.bg.busy)
    assert stops == [True]
    assert asked["title"] == "Остановить хаб?" and asked["confirm"] == "Остановить"
    assert "модели выгрузятся" in asked["text"] and "llama-swap" in asked["text"] and "на паузу" in asked["text"]


def test_stopping_the_hub_asks_about_unsaved_edits_first(qapp):
    """«План исправлений мелочей», step О8 в (N4 в): «Остановить хаб и выйти» quit at once - the editor's unsaved
    edits went without a word, where the tray's «Выход» and the window's closing ask about them. Now they are asked
    about first: «Отмена» keeps the window, the edits and the hub; «Не сохранять» - the window goes, everything stops
    with it, as after «Выход»."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        stops, quits = [], []
        client.shutdown = lambda everything=False: stops.append(everything)
        quick.quit_app = lambda: quits.append(True)
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.setMode("projects")
        app.projects.openProject("p1")
        app.projects.openFile("src/app.py", False)
        wait_until(lambda: app.projects.file.get("path") == "src/app.py")
        app.editor.open("p1", "src/app.py")
        wait_until(lambda: app.editor.editing and not app.editor.busy)
        body = item_named(quick.window.contentItem(), "editorText")
        quick.window.requestActivate()
        body.forceActiveFocus()
        typed(quick.window, [Qt.Key.Key_X])
        wait_until(lambda: app.editor.dirty)

        app.stopHub()
        app.answer(True)  # «Остановить»
        assert app.question.get("other") == "Не сохранять"  # the old code: stopped at once, the edits gone
        assert app.question["text"].startswith("Окно закрывается")
        wait_until(lambda: not app.bg.busy)
        assert stops == [] and quick.window.isVisible()
        app.answer(False)  # «Отмена»: the window, its edits and the hub stay
        wait_until(lambda: not app.bg.busy)
        assert stops == [] and quits == [] and quick.window.isVisible() and app.editor.dirty and not app.quitting

        # «Сохранить», and the hub refuses the save (the file changed on the disk meanwhile): the window, its edits
        # and the hub stay - and the cross hides the window in the tray again; the old code kept `quitting`, and the
        # next close of the window stopped everything for good (found by the step О8 в)
        client.files["src/app.py"] = "changed elsewhere\n"
        app.stopHub()
        app.answer(True)
        app.answer(True)  # «Сохранить»
        wait_until(lambda: not app.bg.busy and len(client.saves) == 1 and not app.editor.busy)
        assert stops == [] and quits == [] and quick.window.isVisible() and app.editor.dirty
        assert not app.quitting

        app.stopHub()
        app.answer(True)
        app.answerOther()  # «Не сохранять»: the window goes, and everything stops with it
        wait_until(lambda: not quick.window.isVisible())
        assert stops == [True] and quits == [True]
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_memory_reserves_in_the_models_settings(qapp):
    """38.3 (2026-11-12, the user's word: «запасы для опытных меняются в Настройки → Модели»): the sheet shows what a
    model may not count on of the memory, as the hub keeps it, and changes it; «По умолчанию» brings the hub's
    defaults back. A word that is no number is refused in the window, and nothing is sent when nothing changed."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.install_view
        sheet = quick.window.findChild(QObject, "settingsModels")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: not app.bg.busy and view.reserve)
        assert (view.reserve["vram"], view.reserve["ram"], view.reserve["isDefault"]) == ("1", "3", True)
        field = quick.window.findChild(QObject, "reserveVram")
        assert field.property("text") == "1" and not quick.window.findChild(QObject, "reserveDefault").property(
            "visible")  # fmt: skip
        view.setReserve("1", "3")  # nothing changed: nothing sent
        view.setReserve("много", "3")
        assert app.flashError and not [e for e in client.log if e[0] == "reserve"]
        view.setReserve("2,5", "6")
        wait_until(lambda: not app.bg.busy and ("reserve", 2.5, 6.0) in client.log)
        assert (view.reserve["vram"], view.reserve["isDefault"]) == ("2,5", False)
        assert app.flashText == "Запас памяти сохранён" and field.property("text") == "2,5"
        assert quick.window.findChild(QObject, "reserveDefault").property("visible")
        view.resetReserve()
        wait_until(lambda: not app.bg.busy and ("reserve", 1.0, 3.0) in client.log)
        assert view.reserve["isDefault"]
        assert quick.warnings == []
    finally:
        quick.close()


def typed(window, keys) -> None:
    """Keys pressed in the window: what has the focus takes them."""
    from PySide6.QtTest import QTest

    for key in keys:
        QTest.keyClick(window, *key) if isinstance(key, tuple) else QTest.keyClick(window, key)


SELECT_ALL = (Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)


def test_a_reserve_being_typed_is_not_written_over(qapp):
    """The settings' audit, Н4: the reserve's fields were bound to `Installer.reserve`, whose signal was the install
    sheet's common one - it comes every second of a model's download and after every save, and each time it put the
    stored number over the one being typed: «10» became «30». The fields take the hub's numbers on a signal of their
    own now, and not while one is typed in."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.install_view
        sheet = quick.window.findChild(QObject, "settingsModels")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: not app.bg.busy and sheet.property("opened") and view.reserve)
        ram = quick.window.findChild(QObject, "reserveRam")
        assert ram.property("text") == "3"
        click(quick.window, ram)
        typed(quick.window, [SELECT_ALL, Qt.Key.Key_1])
        send(app, "install.progress", {"id": "d1", "done_bytes": 1, "total_bytes": 2})  # a download goes on
        QApplication.processEvents()
        typed(quick.window, [Qt.Key.Key_0])
        assert ram.property("text") == "10"  # the old code: «30»
        typed(quick.window, [Qt.Key.Key_Return])
        wait_until(lambda: not app.bg.busy and ("reserve", 1.0, 10.0) in client.log)
        assert view.reserve["ram"] == "10" and ram.property("text") == "10"
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_refused_reserve_goes_back_and_the_bounds_are_said(qapp):
    """The settings' audit, Н14: the hub refused «9» for the video memory (0–8 GB) - the error said so, but «9» stayed
    in its field, and the RAM changed next sent it again: the same refusal, about the video memory, and the RAM not
    saved. Now a refused number goes back to the one the hub keeps, and the bounds are said under the fields."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    class Bounded(FakeClient):
        def install_reserve(self, vram_gib, ram_gib):
            if vram_gib > 8:
                self.log.append(("refused", vram_gib, ram_gib))
                raise HubError("запас видеопамяти: от 0 до 8 ГБ", status=422)
            return super().install_reserve(vram_gib, ram_gib)

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = Bounded()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.install_view
        sheet = quick.window.findChild(QObject, "settingsModels")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: not app.bg.busy and sheet.property("opened") and view.reserve)
        vram, ram = quick.window.findChild(QObject, "reserveVram"), quick.window.findChild(QObject, "reserveRam")
        click(quick.window, vram)
        typed(quick.window, [SELECT_ALL, Qt.Key.Key_9, Qt.Key.Key_Tab])  # on to the RAM's field
        wait_until(lambda: not app.bg.busy and ("refused", 9.0, 3.0) in client.log)
        assert app.flashError and "от 0 до 8" in app.flashText
        assert vram.property("text") == "1"  # the old code: «9»
        typed(quick.window, [SELECT_ALL, Qt.Key.Key_4, Qt.Key.Key_Return])
        wait_until(lambda: not app.bg.busy and ("reserve", 1.0, 4.0) in client.log)  # the old code: (9, 4), refused
        assert ram.property("text") == "4" and vram.property("text") == "1"
        assert view.reserve["bounds"] == "можно: видеопамять 0–8 ГБ, ОЗУ 0–32 ГБ"
        assert quick.window.findChild(QObject, "reserveBounds").property("text") == (
            "по умолчанию: видеопамять 1 ГБ, ОЗУ 3 ГБ · можно: видеопамять 0–8 ГБ, ОЗУ 0–32 ГБ")  # fmt: skip
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_reserve_with_no_hub_and_a_word_that_is_no_number(qapp):
    """The settings' audit, Н15 and beside it: with the hub not answering the reserve's fields were empty with no word
    why, and leaving one said «Запас памяти — число гигабайт…» - of a field nobody had typed in. Now the fields are
    off with a line saying the hub has not answered, and leaving one says nothing. «inf» and «nan» passed the window's
    check and came back from the client's JSON in English: they are no number either."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, view = quick.controller, quick.controller.install_view
        sheet = quick.window.findChild(QObject, "settingsModels")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened"))
        vram = quick.window.findChild(QObject, "reserveVram")
        note = quick.window.findChild(QObject, "reserveUnknown")
        assert not vram.property("enabled") and note is not None and note.property("visible")
        assert note.property("text") == "Хаб ещё не ответил — запас памяти покажется, когда он ответит."
        view.setReserve("", "")
        assert not app.flashError
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and view.reserve)
        assert vram.property("enabled") and not note.property("visible")
        for vram_text, ram_text in (("inf", "3"), ("1", "nan"), ("1e999", "3")):
            app._set_flash("")
            view.setReserve(vram_text, ram_text)
            assert app.flashError and app.flashText == "Запас памяти — число гигабайт, например 1 или 2,5"
        wait_until(lambda: not app.bg.busy)
        assert not [e for e in client.log if e[0] == "reserve"]
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_reserve_the_hub_did_not_say_says_why_and_is_asked_again(qapp, monkeypatch):
    """«План исправлений мелочей», step О7 б (N4 б): a hub that answered but did not say what it knows of this computer,
    all the tries, left the reserve's fields off under «Хаб ещё не ответил…» for good - no word why, nothing to ask
    again with. Now the line says why, and «Повторить» asks once more."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui import install_view
    from app.ui.main import QuickApp

    monkeypatch.setattr(install_view, "RETRY_MS", 0)
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, view = quick.controller, quick.controller.install_view
        client = FakeClient()
        answer, tries = client.install_system, []

        def refusing():
            tries.append(1)
            raise HubError("база занята")

        client.install_system = refusing
        app.attach(client, start_events=False)
        sheet = quick.window.findChild(QObject, "settingsModels")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened"))
        wait_until(lambda: len(tries) >= install_view.RETRIES and not app.bg.busy)
        qapp.processEvents()
        vram = quick.window.findChild(QObject, "reserveVram")
        note = quick.window.findChild(QObject, "reserveUnknown")
        assert not vram.property("enabled") and note.property("visible")
        assert note.property("text") == "Хаб не сказал запас памяти: база занята"  # the old code: «Хаб ещё не ответил…»
        retry = item_named(quick.window.contentItem(), "reserveRetry")
        assert retry is not None and retry.isVisible()

        client.install_system = answer  # the hub answers now: «Повторить» asks again
        asked = len(tries)
        click(quick.window, retry)
        wait_until(lambda: not app.bg.busy and view.reserve)
        assert vram.property("enabled") and not note.property("visible") and not retry.isVisible()
        assert len(tries) == asked
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_install_sheet_says_why_the_hub_did_not_say_this_computer_and_asks_again(qapp, monkeypatch):
    """«План доделок», П12: the install sheet whose every try to read what the hub knows of this computer failed said
    «Смотрю, что умеет этот компьютер…» for good. Now it says why, in the error's colour, and «Повторить» asks once
    more - as the memory reserve does (step О7 б)."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui import install_view
    from app.ui.main import QuickApp

    monkeypatch.setattr(install_view, "RETRY_MS", 0)
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, view = quick.controller, quick.controller.install_view
        client = FakeClient()
        answer, tries = client.install_system, []

        def refusing():
            tries.append(1)
            raise HubError("база занята")

        client.install_system = refusing
        app.attach(client, start_events=False)
        sheet = quick.window.findChild(QObject, "installSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened"))
        wait_until(lambda: len(tries) >= install_view.RETRIES and not app.bg.busy)
        qapp.processEvents()
        body = sheet.property("contentItem")
        line = item_named(body, "installSystem")
        # the old code: «Смотрю, что умеет этот компьютер…», waiting for good
        assert line.property("text") == "Хаб не сказал, что умеет этот компьютер: база занята"
        retry = item_named(body, "installSystemRetry")
        assert retry is not None and retry.isVisible()

        client.install_system = answer  # the hub answers now: «Повторить» asks again
        asked = len(tries)
        click(quick.window, retry)
        wait_until(lambda: not app.bg.busy and view.systemText.startswith("RTX 5080"))
        qapp.processEvents()
        assert line.property("text").startswith("RTX 5080") and not retry.isVisible()
        assert len(tries) == asked
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_changed_reserve_reaches_the_wizard_the_search_and_the_open_repository(qapp, tmp_path):
    """The settings' audit, Н13: after the memory reserve was saved only the curated catalog was read again - the
    wizard went on recommending a model judged with the old reserve (its models were read once in the window's
    life), and the found models' «поместится» and the open repository's variants kept their old verdicts until
    searched or opened again. All of them are asked again now."""

    class Judging(FakeClient):  # each verdict says the reserve it was made with
        def _judged(self):
            return f"по запасу {self.reserved['vram_gib']:g} ГБ"

        def setup_models(self):
            found = super().setup_models()
            found["models"]["chat"]["recommended"] = {**found["models"]["chat"]["recommended"], "words": self._judged()}
            return found

        def install_search(self, query, **filters):
            found = super().install_search(query, **filters)
            found["models"] = [{**m, "fit": {**m["fit"], "words": self._judged()}} for m in found["models"]]
            return found

        def install_repo(self, repo):
            found = super().install_repo(repo)
            found["variants"] = [{**v, "words": self._judged()} for v in found["variants"]]
            return found

    settings = QSettings(str(tmp_path / "app.ini"), QSettings.Format.IniFormat)
    theme = Theme("dark")
    app = Controller(data_paths().ensure(), settings, theme)
    try:
        client = Judging()
        app.attach(client, start_events=False)
        wizard, view = app.setup_view, app.install_view
        view.loadReserve()
        view.search("tiny")
        view.openRepo("someone/Tiny-GGUF")
        wait_until(lambda: not app.bg.busy and wizard.models and view.found and view.variants and view.reserve)

        def said(reserve: str) -> bool:
            chat = next(r for r in wizard.models if r["id"] == "chat")
            return (chat["words"] == reserve and all(reserve in m["fit"] for m in view.found)
                    and all(v["words"] == reserve for v in view.variants))  # fmt: skip

        assert said("по запасу 1 ГБ")
        view.setReserve("4", "3")
        wait_until(lambda: not app.bg.busy and ("reserve", 4.0, 3.0) in client.log)
        wait_until(lambda: not app.bg.busy and said("по запасу 4 ГБ"))  # the old code: «1 ГБ» everywhere
        assert view.repo["repo"] == "someone/Tiny-GGUF"  # the repository stays open, read again quietly
    finally:
        app.shutdown()
        theme.setMode("dark")


def test_how_full_the_models_context_is_under_the_input(qapp):
    """40.2 (2026-11-12, the user's word): under the input, how much of the chosen model's context the chat fills -
    by its last answer, as the hub says it (`fill`). From 80 % - or where hub/fit.py starts shortening, when that is
    lower (a window of 8K) - yellow, with what happens then; past the window - red. Another model chosen: only «из»
    changes. A model whose window nobody knows: the figure alone; Claude Code keeps its own context: no line. A click
    opens the model's settings at its context: llama-swap's for a local model, the window the hub takes for a cloud
    one. The projects' chip says «О проектах» now: two «Контекст» side by side would be confusing."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        local = {"locality": "local", "prices": {}, "provider": "llama-swap"}
        models = [*MODELS, {**local, "id": "llama-swap/big", "model_ref": "big", "name": "Big",
                            "capabilities": {"context": 32768}},
                  {**local, "id": "llama-swap/small", "model_ref": "small", "name": "Small",
                   "capabilities": {"context": 8192}},
                  {**local, "id": "llama-swap/own", "model_ref": "own", "name": "Own", "capabilities": {}},
                  {"id": "claude-code/default", "name": "Claude Code", "locality": "cloud", "model_ref": "default",
                   "provider": "claude-code", "capabilities": {"subscription": True}}]  # fmt: skip
        client.models = lambda: models
        answered = {"id": 2, "role": "assistant", "model_id": "llama-swap/big", "usage": {"output_tokens": 300},
                    "content": [{"type": "text", "text": "готово"}]}  # fmt: skip
        client.histories["cf"] = {
            **HISTORY,
            "id": "cf",
            "messages": [HISTORY["messages"][0], answered],
            "fill": {"used": 12400, "window": 32768, "shortened": False, "estimated": False},
        }
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        line = quick.window.findChild(QObject, "contextFill")
        assert app.contextFill == {} and not line.property("visible")  # a new chat: nothing answered yet
        app.openChat("cf")
        wait_until(lambda: not app.bg.busy and app.modelId == "llama-swap/big")
        for _ in range(10):
            QApplication.processEvents()
        assert app.contextFill["text"] == "Контекст: 12,4 тыс. из 32 тыс." and app.contextFill["tone"] == ""
        assert line.property("visible") and line.property("text") == app.contextFill["text"]

        def done(used, **fill):
            send(app, "chat.done", {"conversation_id": "cf", "message_id": 2, "usage": {}, "cost_usd": 0,
                                    "fill": {"used": used, "window": 32768, "shortened": False, "estimated": False,
                                             **fill}})  # fmt: skip
            wait_until(lambda: not app.bg.busy)

        done(27000)  # 82 %: before fit's own threshold (87.5 % of 32K), the window warns
        assert app.contextFill["tone"] == "warn" and "сожмёт" in app.contextFill["tip"]
        app.chooseModel("llama-swap/small")  # the next request goes to a smaller model
        assert app.contextFill["text"] == "Контекст: 27 тыс. из 8 тыс." and app.contextFill["tone"] == "error"
        done(6200)  # 76 % of 8K: fit shortens from 6144 already - the warning comes before it, not after
        assert app.contextFill["tone"] == "warn"
        done(6200, shortened=True)
        assert "уже сжаты" in app.contextFill["tip"]
        app.chooseModel("llama-swap/own")
        assert app.contextFill["text"] == "Контекст: 6,2 тыс." and "укажите" in app.contextFill["tip"]
        app.chooseModel("claude-code/default")
        assert app.contextFill == {}
        # a click: the model's settings, at its context - llama-swap's launch of a local model
        sheet = quick.window.findChild(QObject, "modelsSheet")
        app.chooseModel("llama-swap/big")
        QMetaObject.invokeMethod(quick.window.findChild(QObject, "composer"), "fillRequested")
        wait_until(lambda: sheet.property("opened") and sheet.property("contextShown"))
        assert sheet.property("contextShown") == "launch_context"
        QMetaObject.invokeMethod(sheet, "close")
        wait_until(lambda: not sheet.property("visible"))
        app.chooseModel("anthropic/claude-opus-5-5")  # a cloud model: the window the hub takes for it
        QMetaObject.invokeMethod(quick.window.findChild(QObject, "composer"), "fillRequested")
        wait_until(lambda: sheet.property("opened") and sheet.property("contextShown"))
        assert sheet.property("contextShown") == "field_context"
        assert quick.warnings == []
    finally:
        quick.close()


def test_tokens_and_the_projects_chip_in_words():
    """40.2: tokens as people read them - llama.cpp names its windows by 1024s (32768 - «32 тыс.»), the providers by
    thousands (200 000 - «200 тыс.»); the projects' chip under its new name."""
    from pathlib import Path

    from app import presenter

    said = [presenter.tokens_words(n) for n in (980, 12400, 32768, 131072, 200_000, 1_048_576, 2_000_000)]
    assert said == ["980", "12,4 тыс.", "32 тыс.", "128 тыс.", "200 тыс.", "1 млн", "2 млн"]
    chip = (Path(__file__).parents[1] / "app/ui/qml/Composer.qml").read_text(encoding="utf-8")
    assert 'qsTr("О проектах ≈ %1")' in chip and 'qsTr("Контекст ≈ %1")' not in chip


def test_a_projects_folder_moved_gone_and_back_in_the_feed():
    """2026-10-28: the feed says when a project's folder was renamed (and the hub followed it), went, came back."""
    from app.ui.feed_rows import describe

    def said(kind, **payload):
        row = describe({"type": kind, "payload": {"name": "SiteTest", **payload}}, projects={}, chats={})
        return row["title"], row["detail"], row["level"]

    assert said("project.moved", **{"from": "F:/a", "to": "F:/b"}) == (
        "Папка проекта «SiteTest» переименована — путь обновлён",
        "F:/a → F:/b",
        "",
    )
    assert said("project.missing", path="F:/b") == ("Папка проекта «SiteTest» пропала", "F:/b", "warn")
    assert said("project.found", path="F:/b") == ("Папка проекта «SiteTest» снова на месте", "F:/b", "")


def test_links_the_hub_found_by_itself_in_the_feed():
    """2026-10-28: the hub looks for links again after a change; what it proposed goes into the feed."""
    from app.ui.feed_rows import describe

    found = [{"a": "front", "b": "back", "kind": "uses"}, {"a": "back", "b": "front", "kind": "shares"}]
    row = describe({"type": "links.proposed", "payload": {"added": 2, "links": found}}, projects={}, chats={})
    assert row["title"] == "Хаб нашёл возможные связи проектов: 2"
    assert row["detail"] == "front → back, использует; back → front, общее — проверьте в обзоре проекта"
    many = describe({"type": "links.proposed", "payload": {"added": 4, "links": found * 2}}, projects={}, chats={})
    assert many["detail"].startswith("front → back, использует; back → front, общее; front → back, использует… —")


def test_a_file_over_a_megabyte_in_pieces():
    """24.1: up to WHOLE_MAX_BYTES (the editor's limit) the viewer shows a file as one text - selected through the
    whole of it, coloured by the editor's highlighter; a bigger one (the hub gives up to 2 MB of it) comes in pieces of
    CHUNK_LINES, plain: one text costs ~0.4 s a megabyte to lay out (2026-10-28: only the pieces on screen are)."""
    assert project_rows.WHOLE_MAX_BYTES == editor.EDIT_LIMIT
    n = project_rows.CHUNK_LINES
    line = "x = 'строка'  # " + "-" * 40 + "\n"
    whole = line * (project_rows.WHOLE_MAX_BYTES // len(line.encode()))
    assert "text" in project_rows.code_view(whole, "a.py") and "text" in project_rows.diff_view(whole)
    text = "\n\n" + "a\r\n" * (project_rows.WHOLE_MAX_BYTES // 2)  # over the limit, Windows line ends
    view = project_rows.code_view(text, "long.py")
    first, second = view["chunks"][:2]
    assert "text" not in view and view["lexer"] == "" and view["digits"] == 6
    assert first["code"].startswith("\n\na\na") and "<" not in first["code"]  # plain; blank lines at the start kept
    assert first["numbers"].split("\n")[:3] == ["     1", "     2", "     3"]
    assert second["start"] == 2 + 2 * (n - 2)  # where the piece starts in the whole text, line ends as plain ones
    assert all(c["code"].count("\n") == n - 1 for c in view["chunks"][:-1])
    assert "chunks" in project_rows.diff_view("+" + text) and project_rows.diff_view("+" + text)["lexer"] == ""


def test_models_found_on_the_drives_are_listed_and_added(app):
    """«Установка моделей → На этом компьютере» (15.1, D49): the search on all drives with how it goes, the models
    found with whether each fits, «Добавить» - where it lies; one in llama-swap already says so."""
    view = app.install_view
    view.setTab("local")
    wait_until(lambda: not app.bg.busy)
    assert view.localModels == [] and "лежат на ваших дисках" in view.scanText and not view.scanning
    view.scanLocal()
    wait_until(lambda: view.scanning)
    send(app, "install.found", {"job": {"status": "scanning", "folders": 5000, "files": 2, "drive": "D:\\"}})
    assert view.scanText == "Ищу на дисках: D:\\ — просмотрено папок: 5000, найдено файлов: 2…"
    app.client.found = {"job": {"status": "done", "files": 2}, "at": "2026-11-04T20:00:00Z", "models": [
        {"name": "Qwen3-8B-Q4_K_M", "path": "D:\\LLM\\Qwen3-8B-Q4_K_M.gguf", "size": 4_900_000_000, "quant": "Q4_K_M",
         "projector": "", "source": "file", "verdict": "gpu", "words": "поместится в видеопамять", "in_config": ""},
        {"name": "gemma3:4b", "path": "C:\\Users\\u\\.ollama\\models\\blobs\\sha256-aa", "size": 3_300_000_000,
         "quant": "", "projector": "C:\\x\\sha256-bb", "source": "ollama", "verdict": "gpu", "words": "поместится",
         "in_config": "gemma3"}]}  # fmt: skip
    send(app, "install.found", {"job": {"status": "done", "files": 2}})
    wait_until(lambda: len(view.localModels) == 2)
    qwen, gemma = view.localModels
    assert view.scanText == "Найдено моделей: 2. Список хранится до следующего поиска." and not view.scanning
    assert (qwen["note"], qwen["words"], qwen["tone"], qwen["inConfig"]) == (
        "4,9 ГБ · Q4_K_M",
        "поместится в видеопамять",
        "ok",
        "",
    )
    assert gemma["note"] == "3,3 ГБ · понимает картинки · Ollama" and gemma["inConfig"] == "gemma3"
    view.addLocal(qwen["path"], qwen["projector"], qwen["name"])
    wait_until(lambda: ("local", qwen["path"], "", "Qwen3-8B-Q4_K_M") in app.client.install_calls)
    wait_until(lambda: "«Qwen3-8B-Q4_K_M» добавляется в llama-swap" in app._flash)  # 34.5: no trial said
    view.addLocal(gemma["path"], gemma["projector"], gemma["name"])  # 34.2: its id comes from Ollama's name
    wait_until(lambda: ("local", gemma["path"], gemma["projector"], "gemma3:4b") in app.client.install_calls)
    view.addFile("file:///D:/LLM/other.gguf")  # «Добавить файл…»: any GGUF on this computer, by its file's name
    wait_until(lambda: any(c[0] == "local" and c[1].endswith("other.gguf") and c[3] == ""
                           for c in app.client.install_calls))  # fmt: skip


def test_a_models_file_shown_in_explorer(app, tmp_path, monkeypatch):
    """34.3 (2026-11-08, the user's word: «показать этот файл в проводнике (это касается и для уже загруженных модели и
    найденных)»): Explorer opens with the file picked out - a model on the drives, one added, one downloaded; a file
    not whole yet (a download on pause: only its .part) - its folder; nothing there - words."""
    from pathlib import Path

    from app.ui import controller as ui_controller
    from app.ui.install_view import job_rows

    started, opened = [], []
    monkeypatch.setattr(ui_controller.subprocess, "Popen", lambda args, **_: started.append(args))
    monkeypatch.setattr(ui_controller.QDesktopServices, "openUrl", lambda url: opened.append(Path(url.toLocalFile())))
    model = tmp_path / "LLM" / "Mine Q8_0.gguf"
    model.parent.mkdir()
    model.write_bytes(b"GGUF")
    app.showFile(str(model))
    shown = ["open", "-R", str(model)] if sys.platform == "darwin" else ["explorer", "/select,", str(model)]  # M1.6
    assert started == [shown] and opened == []
    app.showFile(str(tmp_path / "LLM" / "half.gguf"))
    assert opened == [tmp_path / "LLM"] and len(started) == 1
    app.showFile(str(tmp_path / "gone" / "x.gguf"))
    assert app.flashError and str(tmp_path / "gone" / "x.gguf") in app.flashText and len(opened) == 1

    # «Установки»: a model downloaded or added - «Показать в проводнике» beside its other buttons
    base = {"id": "j1", "name": "Tiny", "model_id": "tiny", "repo": "test/Tiny-GGUF", "folder": str(model.parent),
            "files": [{"path": "BF16/Mine Q8_0.gguf", "role": "model"}, {"path": "mmproj.gguf", "role": "mmproj"}],
            "own_files": 1, "error": "", "trial": {}}  # fmt: skip
    engine, drawn = {"path": "sd.zip", "role": "engine"}, {"path": "Mine Q8_0.gguf", "role": "diffusion-model"}
    picture = {**base, "id": "p1", "status": "done", "files": [engine, drawn]}
    jobs = [{**base, "status": s} for s in ("done", "failed", "paused", "downloading")] + [picture]
    rows = {r["id"] + r["status"]: r for r in job_rows(jobs)}
    assert [a["id"] for a in rows["j1done"]["actions"]] == ["show", "remove"]
    assert [a["id"] for a in rows["j1failed"]["actions"]] == ["resume", "show", "forget"]
    assert [a["id"] for a in rows["j1paused"]["actions"]] == ["resume", "show", "cancel"]
    assert "show" not in [a["id"] for a in rows["j1downloading"]["actions"]]  # still coming: nothing to show yet
    assert rows["j1done"]["file"] == rows["p1done"]["file"] == str(model)  # in its folder; a picture's - not the engine
    show = SHOWN
    assert rows["j1done"]["actions"][0]["label"] == show
    # 52.4: a video model whose family has sound now, installed without it - «Добавить звук», the hub's word
    silent = job_rows([{**picture, "sound": "add"}, {**picture, "id": "p2", "sound": "on"}])
    assert [(a["id"], a["label"]) for a in silent[0]["actions"]] == [
        ("sound", "Добавить звук"), ("show", show), ("remove", "Удалить")]  # fmt: skip
    assert [a["id"] for a in silent[1]["actions"]] == ["show", "remove"]
    app.install_view._jobs = [{**base, "status": "done"}]
    app.install_view.act("j1", "show")
    assert started[-1] == shown


def test_an_install_gone_from_the_config_and_one_waiting_for_the_card_say_so():
    """34.4 (2026-11-08): «установлена», though tuning had written over the config and its block was gone - the row
    says the model is not in the config and offers to write it again or remove it. An install whose trial waits for
    the graphics card (tuning measures, a chat answers) - «ждёт пробного запуска», in the status bar too."""
    from app.ui.install_view import job_rows, status_line

    base = {"id": "j1", "name": "Gemma", "model_id": "gemma4-12b", "repo": "", "folder": "C:\\m",
            "files": [{"path": "sha256-bb", "role": "model"}], "own_files": 0, "error": "", "trial": {},
            "status": "done", "lost": True}  # fmt: skip
    lost = job_rows([base])[0]
    assert lost["statusWords"] == "нет в config.yaml" and "убрана из config.yaml" in lost["error"]
    assert [(a["id"], a["label"]) for a in lost["actions"]] == [
        ("resume", "Вернуть в llama-swap"), ("show", SHOWN), ("remove", "Удалить")]  # fmt: skip
    kept = job_rows([{**base, "lost": False}])[0]
    assert kept["statusWords"] == "установлена" and kept["error"] == ""
    waiting = {**base, "lost": False, "status": "trialwait", "own_files": 1, "total_bytes": 9, "done_bytes": 9}
    row = job_rows([waiting])[0]
    assert row["statusWords"] == "ждёт пробного запуска" and row["live"] and [a["id"] for a in row["actions"]] == [
        "show"]  # fmt: skip
    assert status_line([waiting])["text"] == "ждёт пробного запуска"
    # «Стабилизация», portion 11: waiting for a game, a program or the quiet - «Запустить сейчас» (the hub's `forcible`)
    game = {**waiting, "error": "ждёт: на видеокарте игра quest", "forcible": True}
    assert [(a["id"], a["label"], a["kind"]) for a in job_rows([game])[0]["actions"]] == [
        ("now", "Запустить сейчас", "primary"), ("show", "Показать в проводнике", "plain")]  # fmt: skip
    assert [a["id"] for a in job_rows([{**game, "status": "trial"}])[0]["actions"]] == []  # going: nothing to start


def test_the_install_sheet_opened_before_the_hub_is_up_loads_when_it_comes(app, monkeypatch):
    """35.1 (2026-11-08, the user's screenshot after an update: «почему при каждом обновлением такое сообщение»): an
    update restarts the hub, and the window is up 16 s before it. The sheet opened meanwhile asked nothing and never
    asked again - «Смотрю, что умеет этот компьютер…» stayed. It loads when the hub connects; a request that fails
    (the hub still starting) is asked again."""
    from app.ui import install_view

    view, client = app.install_view, app.client
    app.client = None  # the window is up, the hub is not
    view.load()
    assert view.systemText == "Смотрю, что умеет этот компьютер…" and not view.catalog
    app.attach(client, start_events=False)
    wait_until(lambda: not app.bg.busy and view.catalog and view.systemText.startswith("RTX 5080"))

    monkeypatch.setattr(install_view, "RETRY_MS", 10)
    view._system = {}
    answer, tries = client.install_system, []

    def starting():
        tries.append(1)
        if len(tries) < 3:
            raise HubError("the hub is starting")
        return answer()

    client.install_system = starting
    view.load()
    wait_until(lambda: view.systemText.startswith("RTX 5080"))
    assert len(tries) == 3


def test_the_install_sheet_says_what_it_remembers_until_the_hub_answers(app):
    """35.2 (D58): the window reads computer.json itself - while the hub starts after an update it already says which
    computer this is; a file not there or broken - as before."""
    view, client, file = app.install_view, app.client, app.paths.computer
    file.write_text(json.dumps({"gpu": "NVIDIA GeForce RTX 5080", "vram_total_gib": 15.9, "ram_total_gib": 63.4,
                                "at": "2026-11-08T15:00:00Z"}), encoding="utf-8")  # fmt: skip
    app.client = None
    view.load()
    assert view.systemText == "NVIDIA GeForce RTX 5080: 15,9 ГБ видеопамяти · ОЗУ 63,4 ГБ — хаб запускается…"
    app.attach(client, start_events=False)
    wait_until(lambda: not app.bg.busy and view.systemText.startswith("RTX 5080: модели можно занять"))
    view._system = {}
    file.write_text(json.dumps({"gpu": "", "vram_total_gib": 0, "ram_total_gib": 31.9}), encoding="utf-8")
    app.client = None
    view.load()
    assert view.systemText == "ОЗУ 31,9 ГБ — хаб запускается…"
    file.write_text("{not json", encoding="utf-8")
    view.load()
    assert view.systemText == "Смотрю, что умеет этот компьютер…"
    app.client = client


def test_models_added_are_tried_by_the_button(app):
    """34.5 (2026-11-08, the user's word): «Добавить» without the trial - «добавлена, не проверена», with its own
    «Пробный запуск» in «Установки»; «Пробный запуск (N)» beside «Добавить файл…» asks the hub to try them all in the
    order added, the line beside says which one goes and how many wait, «Остановить» takes back those not begun."""
    from app.ui.install_view import job_rows

    view = app.install_view
    first = {"id": "a1", "name": "A", "model_id": "a", "repo": "", "folder": "D:\\m", "own_files": 0, "error": "",
             "files": [{"path": "A.gguf", "role": "model"}], "trial": {}, "status": "added",
             "created_at": "2026-11-08T13:00:00.000Z"}  # fmt: skip
    second = {**first, "id": "a2", "name": "B", "model_id": "b", "created_at": "2026-11-08T13:01:00.000Z"}
    row = job_rows([first])[0]
    assert row["statusWords"] == "добавлена, не проверена" and not row["live"]
    assert [(a["id"], a["label"]) for a in row["actions"]] == [
        ("trial", "Пробный запуск"), ("show", SHOWN), ("remove", "Удалить")]  # fmt: skip
    app.client.install_jobs_list = [second, first]  # the hub lists newest first
    view._load_jobs()
    wait_until(lambda: not app.bg.busy and view.untried == 2)
    assert view.trialText == "" and view.activeCount == 0
    view.tryAll()
    wait_until(lambda: not app.bg.busy and app.client.install_calls[-1] == ("trial",))
    assert view.untried == 0 and view.trialText == "Пробный запуск: «A» · ещё в очереди: 1"
    assert "Пробный запуск: 2" in app.flashText
    send(app, "install.changed", {"job": {**first, "status": "trial"}})
    assert view.trialText == "Пробный запуск: «A» · ещё в очереди: 1"
    send(app, "install.changed", {"job": {**first, "status": "done", "trial": {"seconds": 2.0}}})
    assert view.trialText == "Пробный запуск: «B»"
    app.client.install_jobs_list = [{**second, "status": "trialwait"}]  # what the hub has waiting now
    view.stopTrials()
    wait_until(lambda: not app.bg.busy and app.client.install_calls[-1] == ("trial-stop",))
    assert view.trialText == "" and view.untried == 1
    view.act("a2", "trial")  # one model's own button in «Установки»
    wait_until(lambda: not app.bg.busy and app.client.install_calls[-1] == ("trial", "a2"))
    assert view.trialText == "Пробный запуск: «B»"


def test_a_long_llama_swap_id_stays_out_of_the_rows_text(qapp):
    """34.1 (2026-11-08, the user's screenshot): an Ollama model added under its blob's name («sha256-» and 64
    characters) - «в llama-swap: …» took all the width it wanted, the row's text was squeezed to the left, and the line
    «7,5 ГБ · Q4_K_M · Ollama · помещается…», which had no width of its own, ran under it. The id takes at most 40 %
    of the row, cut in the middle; the line under the name stays in its column."""
    from PySide6.QtCore import QObject, QPointF
    from PySide6.QtQuick import QQuickItem

    from app.ui.main import QuickApp

    blob = "sha256-" + "4efb729a" * 8
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.found = {"job": {"status": "done"}, "at": "2026-11-08T13:00:00Z", "models": [
            {"name": "hf.co/IlyaGusev/saiga_nemo_12b-GGUF:Q4_K_M", "path": "C:\\Users\\u\\.ollama\\models\\blobs\\"
             + blob, "size": 7_500_000_000, "quant": "Q4_K_M", "projector": "", "source": "ollama", "verdict": "gpu",
             "words": "помещается в видеопамять — быстро", "in_config": blob}]}  # fmt: skip
        added = {"id": "a1", "name": "A", "model_id": "a", "repo": "", "folder": "D:\\m", "own_files": 0, "error": "",
                 "files": [], "trial": {}, "status": "added", "created_at": "2026-11-08T13:00:00.000Z"}  # fmt: skip
        client.install_jobs_list = [added, {**added, "id": "a2", "name": "B"}]  # 34.5: two not tried yet
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.install_view
        sheet = quick.window.findChild(QObject, "installSheet")
        app.openUi("install-models")
        view.setTab("local")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy and view.localModels)
        for _ in range(10):
            QApplication.processEvents()
        name = view.localModels[0]["name"]
        listed = quick.window.findChild(QQuickItem, "installLocal")
        row, said, note, show = (item_named(listed, f"{part}_{name}")
                                 for part in ("localRow", "localInConfig", "localNote", "localShow"))  # fmt: skip

        def left(item):
            return item.mapToScene(QPointF(0, 0)).x()

        assert said.property("text") == f"в llama-swap: {blob}" and said.property("truncated")
        assert said.width() <= 0.4 * row.width() + 1 and left(said) + said.width() <= left(row) + row.width()
        shown = [t for t in note.childItems() if t.isVisible()]
        assert [t.property("text") for t in shown] == ["7,5 ГБ · Q4_K_M · Ollama",
                                                       "· помещается в видеопамять — быстро"]  # fmt: skip
        # 34.3: «Показать в проводнике» between the text and the id; nothing runs under either
        assert show.isVisible() and show.property("tip") == SHOWN
        assert left(show) + show.width() <= left(said)
        assert all(left(t) + t.width() <= left(show) - 6 for t in shown)
        # 34.5: «Пробный запуск (N)» beside «Добавить файл…» for the models added and not tried
        trial, stop = (quick.window.findChild(QQuickItem, name) for name in ("tryAdded", "stopTrials"))
        assert trial.isVisible() and trial.property("text") == "Пробный запуск (2)" and not stop.isVisible()
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_finished_install_is_not_undone_by_a_stale_list(app):
    """2026-10-28 (a flaky test found it): the jobs list loading while «установлена» arrives - the list's answer was
    read before, says «загружается», and used to overwrite the event: the status bar would keep a finished install
    going. What events say during a load goes over its answer; one forgotten meanwhile does not come back."""
    view = app.install_view
    stale = {"id": "j1", "name": "Gemma", "status": "downloading", "done_bytes": 1, "total_bytes": 2, "percent": 50.0,
             "error": "", "trial": {}, "files": []}  # fmt: skip
    app.client.install_jobs_list = [stale, {**stale, "id": "j2", "name": "Qwen"}]
    view._load_jobs()  # on its way: it answers with the list as it was
    app.on_event({"type": "install.changed", "payload": {"job": {**stale, "status": "done", "percent": 100.0}}})
    app.on_event({"type": "install.forgotten", "payload": {"id": "j2"}})
    wait_until(lambda: not app.bg.busy and not view._jobs_loading)
    assert [(j["id"], j["status"]) for j in view._jobs] == [("j1", "done")] and view.activeCount == 0


def test_the_sandbox_hunks_in_the_window(qapp):
    """17.4 (D51): in the sandbox sheet a changed file shows its hunks, each with a tick; the file's tick says all,
    a part or none - a click on a part takes all of it again, a hunk of a file that was off takes only itself; the
    apply carries the hunks ticked, a coordinator's too."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        view = app.sandbox_view
        one = [{"index": 0, "header": "@@ -0,0 +1 @@", "text": "+# Новое\n"}]
        conf_py = {"path": "conf.py", "status": "changed", "hunks": PARTED_HUNKS}
        client.sandboxed = [{"project_id": "p1", "name": "LocalChat", "exists": True, "diff": "",
                             "files": [conf_py, {"path": "new.md", "status": "added", "hunks": one}]}]  # fmt: skip
        app.setChatMode("sandbox")
        wait_until(lambda: not app.bg.busy and view.count == 2)
        row = view.projects[0]
        conf, new = row["files"]
        assert row["hunked"] and conf["choosable"] and not new["choosable"]
        assert (conf["state"], [h["ticked"] for h in conf["hunks"]]) == ("all", [True, True, True])
        view.tickHunk(conf["key"], 1)
        row = view.projects[0]
        assert row["files"][0]["state"] == "part" and row["applyText"] == "Применить отмеченное"
        sheet = quick.window.findChild(QObject, "sandboxSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened"))
        body = sheet.property("contentItem")
        wait_until(lambda: item_named(body, "sandboxHunk_conf.py_2") is not None)
        assert item_named(body, "sandboxFile_new.md") is not None and item_named(body, "sandboxHunk_new.md_0") is None
        item_named(body, "sandboxFile_conf.py").clicked.emit()  # a part: the file's tick takes all of it again
        assert view.projects[0]["files"][0]["state"] == "all"
        view.tick(conf["key"])
        assert view.projects[0]["files"][0]["state"] == "none"
        item_named(body, "sandboxHunk_conf.py_2").clicked.emit()  # a hunk of a file that was off: only itself
        conf = view.projects[0]["files"][0]
        assert conf["state"] == "part" and [h["ticked"] for h in conf["hunks"]] == [False, False, True]
        view.tick(new["key"])
        assert view.projects[0]["applyText"] == "Применить выбранные (1 из 2)"
        view.apply("p1")
        wait_until(lambda: not app.bg.busy and view.count == 0)
        assert client.sandbox_calls[-1] == ("apply", "c1", "p1", ["conf.py"], {"conf.py": [2]})
        assert view._skipped == set() and view._skipped_hunks == {}

        changed = {"project_id": "p1", "name": "proj", "files": [conf_py], "diff": "", "exists": True}
        client.task_sandboxes = [{"task_id": "a", "agent": "Правщик", "status": "done", "run_id": "r1",
                                  "projects": [changed]}]  # fmt: skip
        app.on_event({"type": "run.finished", "payload": {"run": {"id": "r1", "parent_run": "c1"}}})
        wait_until(lambda: not app.bg.busy and view.taskCount == 1)
        view.tickHunk(view.tasks[0]["files"][0]["key"], 0)
        assert view.taskApplyText == "Применить отмеченное"
        view.applyAll()
        wait_until(lambda: not app.bg.busy and view.taskCount == 0)
        assert client.sandbox_calls[-1] == ("apply all", "c1", None, {"a": {"p1": {"conf.py": [1, 2]}}})
        QMetaObject.invokeMethod(sheet, "close")
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_applying_while_the_model_writes_says_it_goes_after_the_turn():
    """19.7: «Применить» while the model writes waits for the turn's end - the window says so, and then what went."""
    from app.ui.sandbox_view import applied_text

    waits = applied_text({"applied": [], "conflicts": [], "kept": [], "deferred": True})
    assert waits == "Применится после хода: модель ещё пишет"
    went = applied_text({"applied": ["a.txt"], "conflicts": [], "kept": ["b.txt"], "after_turn": True})
    assert went == "Применено к проекту: 1 файлов Остальные файлы (1) ждут в песочнице."


def test_the_sandbox_says_what_of_its_diff_is_not_shown():
    """The audit (D46): the sheet shows the diff's first lines - and now says so; «Применить» takes every file."""
    from app.ui.approvals import PREVIEW_LINES
    from app.ui.sandbox_view import sandbox_rows

    def row(diff, chars=0):
        return sandbox_rows([{"project_id": "p", "name": "proj", "files": [{"path": "a.py", "status": "changed"}],
                              "diff": diff, "diff_chars": chars or len(diff)}])[0]  # fmt: skip

    assert row("+x\n" * 10)["more"] == "" and len(row("+x\n" * 10)["lines"]) == 10
    long = "+x\n" * (PREVIEW_LINES + 50)
    assert row(long)["more"].startswith(f"Показаны первые {PREVIEW_LINES} строк из {PREVIEW_LINES + 50} — «Применить»")
    assert "с лишним" in row(long, chars=len(long) * 3)["more"]  # the hub cut it too


def test_the_viewer_tells_the_line_ends_and_invisible_characters():
    """The audit (D46): the file's header says CRLF / LF and warns of bidi or zero-width characters."""
    from app.ui.project_rows import file_view

    plain = file_view({"path": "a.txt", "size": 4, "text": "a\r\nb\r\n", "encoding": "utf-8", "eol": "CRLF"})
    assert plain["eol"] == "CRLF" and plain["hidden"] == ""
    trojan = file_view({"path": "auth.py", "size": 40, "encoding": "utf-8", "eol": "LF",
                        "text": "ok = 1\nif role == 'user\u202e':\n    x = '\u200b'\n"})  # fmt: skip
    assert trojan["hidden"] == "⚠ невидимые символы: 2 (строки 2, 3)"
    assert file_view({"path": "b.txt", "size": 3, "text": "\ufeffok", "encoding": "utf-8"})["hidden"] == ""


def test_guessing_ahead_in_the_models_sheet(app):
    """42.6: «Модели → Запуск» says which guessing ahead the model runs with and what it gave - the draft model and
    how many of its guesses were right, ngram, or that nothing paid (and what a draft lacks to fit); the draft on its
    way; a build that cannot. «Ускорить» asks the hub at once; «Снять ускорение» takes it off the model's command."""
    from app.ui import model_setup as ms

    state = {"job": {"status": "idle", "queue": []}, "results": {}, "auto": True}
    plain = {"spec": {"type": "", "draft": ""}}
    on = {"spec": {"type": "draft-simple", "draft": "D:/AFO/models/drafts/Qwen3-0.6B-Q8_0.gguf"}}
    assert ms.spec_text(state, "big", plain, {})[0].startswith("Угадывание вперёд не настроено")
    assert ms.spec_text(state, "big", on, {}) == ("Сейчас: черновая модель Qwen3-0.6B-Q8_0.gguf.", "")

    def said(spec, launch=on, drafting=None):
        return ms.spec_text({**state, "results": {"big": {"status": "same", "spec": spec}}}, "big", launch,
                            drafting or {})  # fmt: skip

    draft = {"status": "better", "kind": "draft", "spec_type": "draft-simple", "before": 40.2, "after": 61.4,
             "accepted": 0.72, "draft": "Qwen3-0.6B-Q8_0.gguf", "short": {}}  # fmt: skip
    assert said(draft) == ("Ускорение — черновая модель Qwen3-0.6B-Q8_0.gguf: ответ 40 → 61 ток/с, угадано 72 %.",
                           "ok")  # fmt: skip
    assert "часть слоёв модели в ОЗУ" in said({**draft, "kind": "draft_fewer"})[0]
    ngram = {**draft, "kind": "ngram", "spec_type": "ngram-mod", "after": 44.0, "accepted": 0.4, "draft": ""}
    assert said(ngram, {"spec": {"type": "ngram-mod", "draft": ""}}) == (
        "Ускорение — ngram (повторы уже написанного): ответ 40 → 44 ток/с.", "ok")  # fmt: skip
    nothing = {**draft, "kind": "none", "spec_type": "none", "after": 40.2, "short": {"short_gb": 0.4,
                                                                                       "context": 16384}}  # fmt: skip
    assert said(nothing, plain) == ("Угадывание вперёд не дало выигрыша — выключено (ответ 40 ток/с). Черновой "
                                    "модели не хватило 0,4 ГБ видеопамяти; с контекстом 16 тыс. она поместится — его "
                                    "можно уменьшить выше.", "")  # fmt: skip
    assert said({"status": "unsupported"}, plain)[0].startswith("Эта сборка llama.cpp не умеет угадывать вперёд")
    newest = "нужна сборка новее: «Поставить самую новую» в мастере первого запуска"  # 12д: the hub's
    assert said({"status": "unsupported", "advice": newest}, plain) == (
        "Эта сборка llama.cpp не умеет угадывать вперёд — нужна сборка новее: «Поставить самую новую» в мастере "
        "первого запуска.", "")  # fmt: skip
    assert said({"status": "failed", "error": "не встала"}, plain) == ("Ускорение не подобрано: не встала", "error")
    assert said(draft, plain)[0].startswith("Угадывание вперёд не настроено")  # taken off by hand since: as it is
    coming = {"model_id": "big", "name": "Qwen3 0.6B", "done": 300 * 1024**2, "total": 767 * 1024**2}
    assert said({}, plain, coming)[0] == "Качаю черновую модель Qwen3 0.6B: 300 МБ из 767 МБ…"
    assert said({}, plain, {"model_id": "big", "error": "нет связи"}) == (
        "Черновая модель не скачалась: нет связи", "error")  # fmt: skip
    assert said({}, plain, {**coming, "model_id": "other"})[0].startswith("Угадывание вперёд не настроено")
    measuring = {"status": "measuring", "model_id": "big", "step": "spec", "done": 1, "total": 3}
    assert ms.tune_text({**state, "job": measuring}, "big").startswith("Замер ускорения (угадывание вперёд): 1 из 3…")

    app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                               "provider": "llama-swap", "prices": {}}])  # fmt: skip
    setup = app.model_setup
    setup.open("llama-swap/big")
    wait_until(lambda: not app.bg.busy and setup.launch.get("editable"))
    assert setup.specText.startswith("Угадывание вперёд не настроено") and not setup.specOn
    setup.speedUp()
    wait_until(lambda: ("speedup", "big") in app.client.tune_calls)
    send(app, "install.draft", {"drafting": coming})
    assert setup.specText == "Качаю черновую модель Qwen3 0.6B: 300 МБ из 767 МБ…" and setup.speedBusy
    send(app, "install.draft", {"drafting": {}})
    app.client.tune_status = {
        "job": {"status": "idle", "queue": []},
        "results": {"big": {"status": "same", "spec": draft}},
        "auto": True,
    }
    app.client.llama_spec = on["spec"]
    send(app, "llama.config", {"model_id": "big"})
    send(app, "tune.changed", {"job": {"status": "idle", "queue": []}})
    wait_until(lambda: setup.specTone == "ok" and setup.specOn)
    assert setup.specText.startswith("Ускорение — черновая модель") and not setup.speedBusy
    setup.speedOff()
    wait_until(lambda: ("launch", "big", {"spec_type": "none"}) in app.client.model_calls)


MOE_INFO = {"layers": 48, "kv_layers": 48, "kv_heads": 4, "key_length": 128, "value_length": 128,  # Qwen3-30B-A3B
            "context_trained": 40960, "size_bytes": 18_556_368_896, "experts": 128, "experts_used": 8,
            "mtp_layers": 0, "expert_bytes": [339_738_624, 391_643_136] * 24}  # fmt: skip
MOE_BIG = {"gpu_layers": "auto", "cpu_moe": False, "n_cpu_moe": 0, "moe_cache_mib": 0, "info": MOE_INFO}


def test_where_the_experts_are_in_the_models_sheet(app):
    """44.5: «Модели → Запуск» of a Mixture-of-Experts model says where its experts are - on the card, those of the
    first N layers in RAM, or all in RAM with a cache of them on the card - and they are changed by hand there, the
    memory estimate counting them; what the tuning found for them, and that it measures them now. A model without
    experts has no such row. Guessing ahead by the model's MTP layer or by a DFlash / EAGLE-3 draft - in words."""
    from app.ui import model_setup as ms

    moe = {**LLAMA[1], **MOE_BIG}
    draft = ms.launch_draft(moe)
    assert (draft["moe_mode"], draft["moe_n"], draft["moe_cache"]) == ("card", "", "")
    assert "moe_mode" not in ms.launch_draft(LLAMA[1])  # no experts: no such fields
    assert ms.launch_changes(draft, moe) == {}
    by_layers = {**draft, "gpu_mode": "all", "moe_mode": "n", "moe_n": "14"}
    assert ms.launch_changes(by_layers, moe) == {"gpu_layers": "all", "n_cpu_moe": 14}
    in_ram = {**draft, "gpu_mode": "all", "moe_mode": "ram", "moe_cache": "8000"}
    assert ms.launch_changes(in_ram, moe) == {"gpu_layers": "all", "cpu_moe": True, "moe_cache_mib": 8000}
    placed = {**moe, "gpu_layers": "all", "cpu_moe": True, "moe_cache_mib": 8000}
    assert (ms.launch_draft(placed)["moe_mode"], ms.launch_draft(placed)["moe_cache"]) == ("ram", "8000")
    back = {**ms.launch_draft(placed), "moe_mode": "card"}
    assert ms.launch_changes(back, placed) == {"cpu_moe": False, "moe_cache_mib": 0}
    with pytest.raises(ValueError, match="не число"):
        ms.launch_changes({**by_layers, "moe_n": "много"}, moe)
    assert "не поместится" in ms.launch_estimate({**draft, "gpu_mode": "all"}, moe, 16384)
    fits = ms.launch_estimate(by_layers, moe, 16384)
    assert "эксперты MoE" in fits and "помещается: эксперты MoE в ОЗУ" in fits

    state = {"job": {"status": "idle", "queue": []}, "results": {}, "auto": True}
    assert ms.moe_text(state, "big", LLAMA[1]) == ("", "")  # no experts: no line
    assert ms.moe_text(state, "big", moe) == ("Эксперты MoE: как раскладывает llama.cpp (--fit).", "")
    tuned = {**moe, "gpu_layers": "all", "n_cpu_moe": 14}
    found = {"status": "better", "kind": "layers", "before": {"tg": 102.4, "pp": 1455.0},
             "after": {"tg": 110.6, "pp": 1425.0},
             "placed": {"gpu_layers": "all", "cpu_moe": False, "n_cpu_moe": 14, "moe_cache_mib": 0}}  # fmt: skip

    def said(result, launch=tuned):
        return ms.moe_text({**state, "results": {"big": {"status": "same", "moe": result}}}, "big", launch)

    assert said(found) == ("Эксперты MoE: 14 первых слоёв в ОЗУ — ответ 102 → 111 ток/с, чтение подсказки 1455 → "
                           "1425 ток/с.", "ok")  # fmt: skip
    same = {**found, "status": "same", "kind": "now", "after": found["before"],
            "placed": {"gpu_layers": "auto", "cpu_moe": False, "n_cpu_moe": 0, "moe_cache_mib": 0}}  # fmt: skip
    assert said(same, moe) == ("Эксперты MoE: быстрее всего как сейчас — как раскладывает llama.cpp (--fit) "
                               "(ответ 102 ток/с).", "")  # fmt: skip
    assert said(found, placed) == ("Эксперты MoE: все в ОЗУ, их кэш 7,8 ГБ на видеокарте.", "")  # changed since
    assert said({"status": "failed", "error": "не встала"}) == ("Эксперты MoE не подобраны: не встала", "error")
    measuring = {"status": "measuring", "model_id": "big", "step": "moe", "done": 1, "total": 4}
    assert ms.tune_text({**state, "job": measuring}, "big").startswith(
        "Замер, какую часть модели держать в обычной памяти: 1 из 4…")  # fmt: skip

    def spec(launch_spec, result=None):
        results = {"big": {"status": "same", "spec": result}} if result else {}
        return ms.spec_text({**state, "results": results}, "big", {"spec": launch_spec}, {})

    flash = {"type": "draft-dflash", "draft": "D:/AFO/models/drafts/Qwen3.6-35B-A3B-DFlash-Q8_0.gguf"}
    assert spec(flash) == ("Сейчас: черновик DFlash Qwen3.6-35B-A3B-DFlash-Q8_0.gguf.", "")
    assert spec({"type": "draft-mtp", "draft": ""}) == ("Сейчас: слой MTP самой модели.", "")
    head = {"type": "draft-mtp", "draft": "D:/AFO/models/drafts/mtp-Qwen3.6-35B-A3B-Q8_0.gguf"}  # 44.7
    assert spec(head) == ("Сейчас: слой MTP из файла mtp-Qwen3.6-35B-A3B-Q8_0.gguf.", "")
    by_head = {"status": "better", "kind": "draft", "spec_type": "draft-mtp", "before": 40.2, "after": 61.0,
               "accepted": 0.74, "draft": "mtp-Qwen3.6-35B-A3B-Q8_0.gguf", "short": {}}  # fmt: skip
    assert spec(head, by_head) == ("Ускорение — слой MTP из файла mtp-Qwen3.6-35B-A3B-Q8_0.gguf: ответ 40 → 61 "
                                   "ток/с, угадано 74 %.", "ok")  # fmt: skip
    won = {"status": "better", "kind": "draft", "spec_type": "draft-dflash", "before": 40.2, "after": 70.4,
           "accepted": 0.81, "draft": "Qwen3.6-35B-A3B-DFlash-Q8_0.gguf", "short": {}}  # fmt: skip
    assert spec(flash, won) == ("Ускорение — черновик DFlash Qwen3.6-35B-A3B-DFlash-Q8_0.gguf: ответ 40 → 70 ток/с, "
                                "угадано 81 %.", "ok")  # fmt: skip
    roomy = {**won, "kind": "draft_experts", "before": 105.4, "after": 127.8, "accepted": 0.64}  # 44.9
    assert spec(flash, roomy) == ("Ускорение — черновик DFlash Qwen3.6-35B-A3B-DFlash-Q8_0.gguf, ещё часть экспертов "
                                  "MoE в ОЗУ: ответ 105 → 128 ток/с, угадано 64 %.", "ok")  # fmt: skip
    assert spec({"type": "draft-simple", "draft": "s.gguf"}, {**roomy, "spec_type": "draft-simple", "draft": "s.gguf"})[
        0].startswith("Ускорение — черновая модель s.gguf, ещё часть экспертов MoE в ОЗУ")  # fmt: skip
    eagle = {**won, "spec_type": "draft-eagle3", "kind": "draft_fewer", "draft": "e.gguf"}
    assert spec({"type": "draft-eagle3", "draft": "e.gguf"}, eagle)[0].startswith(
        "Ускорение — черновик EAGLE-3 e.gguf, часть слоёв модели в ОЗУ")  # fmt: skip

    app.client.llama_big = MOE_BIG
    app.client.tune_status["results"] = {"big": {"status": "same", "moe": {**found, "placed": {
        "gpu_layers": "all", "cpu_moe": False, "n_cpu_moe": 14, "moe_cache_mib": 0}}}}  # fmt: skip
    app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                               "provider": "llama-swap", "prices": {}}])  # fmt: skip
    setup = app.model_setup
    setup.open("llama-swap/big")
    wait_until(lambda: not app.bg.busy and setup.launch.get("editable"))
    assert setup.launchDraft["moe_mode"] == "card" and setup.moeText.startswith("Эксперты MoE: как раскладывает")
    setup.setLaunch("gpu_mode", "all")
    setup.setLaunch("moe_mode", "n")
    setup.setLaunch("moe_n", "14")
    assert setup.launchDirty and "эксперты MoE" in setup.launchEstimate
    setup.saveLaunch()
    wait_until(lambda: not app.bg.busy and not setup.launchBusy)
    launched = next(c for c in reversed(app.client.model_calls) if c[0] == "launch")
    assert launched == ("launch", "big", {"gpu_layers": "all", "n_cpu_moe": 14})


def test_guessing_ahead_in_the_window(qapp):
    """42.6: the models sheet's launch part has the line about guessing ahead and its two buttons - shown with the
    model's launch, «Снять ускорение» only while the command has it."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.llama_spec = {"type": "ngram-mod", "draft": ""}
        app.attach(client, start_events=False)
        app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                                   "provider": "llama-swap", "prices": {}}])  # fmt: skip
        sheet = quick.window.findChild(QObject, "modelsSheet")
        app.model_setup.open("llama-swap/big")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: not app.bg.busy and app.model_setup.launch.get("editable") and sheet.property("opened"))
        for _ in range(10):
            QApplication.processEvents()
        line = quick.window.findChild(QObject, "specText")
        assert line is not None and line.property("text") == "Сейчас: ngram."
        assert quick.window.findChild(QObject, "speedUp") is not None
        assert quick.window.findChild(QObject, "speedOff").property("visible")
        assert not quick.window.findChild(QObject, "launchExperts").property("visible")  # 44.5: no experts
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_experts_in_the_window(qapp):
    """44.5: a Mixture-of-Experts model's launch part has the row of where its experts are, and the line of what the
    tuning found for them."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.llama_big = {**MOE_BIG, "gpu_layers": "all", "cpu_moe": True, "moe_cache_mib": 8000}
        app.attach(client, start_events=False)
        app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                                   "provider": "llama-swap", "prices": {}}])  # fmt: skip
        sheet = quick.window.findChild(QObject, "modelsSheet")
        app.model_setup.open("llama-swap/big")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: not app.bg.busy and app.model_setup.launch.get("editable") and sheet.property("opened"))
        for _ in range(10):
            QApplication.processEvents()
        assert quick.window.findChild(QObject, "launchExperts").property("visible")
        line = quick.window.findChild(QObject, "moeText")
        assert line.property("visible")
        assert line.property("text") == "Эксперты MoE: все в ОЗУ, их кэш 7,8 ГБ на видеокарте."
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_preset_puts_all_of_a_model_on_the_card_only_when_it_fits(qapp):
    """0.1.15 (the user's word at 0.1.14): «Быстрее / Баланс / Качественнее» put all the layers on the graphics card
    only when the model fits it so, else as many as fit - all of a 12 GB model on a laptop's 6 GB card answered many
    times slower; the line under the presets says whether it fits, in the window drawn."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    def drawn():
        for _ in range(10):
            QApplication.processEvents()
        return quick.window.findChild(QObject, "launchVerdict")

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.llama_reserve = 10.0  # 6 GB of the card's 16 for models, as a laptop's; «big» weighs 12 GB
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)  # the hub's models read at the start: «big» is not among them
        big = [*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                         "provider": "llama-swap", "prices": {}}]  # fmt: skip
        app._set_models(big)
        sheet = quick.window.findChild(QObject, "modelsSheet")
        setup = app.model_setup
        setup.open("llama-swap/big")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: not app.bg.busy and setup.launch.get("editable") and sheet.property("opened"))
        setup.applyLaunchPreset("balanced")
        assert setup.launchDraft["gpu_mode"] == "auto"  # «сколько поместится», not «все»
        assert setup.launchPreset == "balanced"
        line = drawn()
        assert line.property("visible")
        assert line.property("text") == "Поместится не вся: часть ляжет в обычную память — в несколько раз медленнее."
        setup.setLaunch("gpu_mode", "all")  # by hand
        assert setup.launchPreset == "" and setup.launchVerdictTone == "error"
        assert drawn().property("text") == ("Не поместится: с этими настройками модель больше видеокарты. Выберите "
                                            "„сколько поместится“ или модель меньше.")  # fmt: skip

        client.llama_reserve = 1.0  # the user's card: 15 GB for models
        app._set_models(big)
        setup.open("llama-swap/big")
        wait_until(lambda: not app.bg.busy and setup.modelId == "llama-swap/big" and setup.launch.get("editable"))
        setup.applyLaunchPreset("balanced")
        assert setup.launchDraft["gpu_mode"] == "all" and setup.launchPreset == "balanced"
        assert drawn().property("text") == "Поместится в видеокарту целиком — быстро."
        setup.applyLaunchPreset("quality")  # 64K with an uncompressed cache: 4 GB more - not all of it fits
        assert setup.launchDraft["gpu_mode"] == "auto" and setup.launchPreset == "quality"
        assert drawn().property("text").startswith("Поместится не вся")
        assert quick.warnings == []
    finally:
        quick.close()


def test_writing_a_model_larger_than_the_card_asks_first(qapp):
    """0.1.15 step 2: «Записать в config.yaml» with settings the graphics card cannot hold (the line under the presets
    says «Не поместится») asks first, in the window drawn; nothing is written without «Записать всё равно» - «Отмена»
    says «Не записано.»; a model that fits is written at once, as before."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    def drawn():
        for _ in range(10):
            QApplication.processEvents()

    def written():
        return [c for c in client.model_calls if c[0] == "launch"]

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.llama_reserve = 10.0  # 6 GB of the card's 16 for models, as a laptop's; «big» weighs 12 GB
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        big = [*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                         "provider": "llama-swap", "prices": {}}]  # fmt: skip
        app._set_models(big)
        sheet = quick.window.findChild(QObject, "modelsSheet")
        dialog = quick.window.findChild(QObject, "confirmDialog")
        setup = app.model_setup
        setup.open("llama-swap/big")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: not app.bg.busy and setup.launch.get("editable") and sheet.property("opened"))
        setup.setLaunch("context", "16384")  # all the layers on the card, as in config.yaml: 12 GB on 6
        assert setup.launchDirty and setup.launchVerdictTone == "error"
        setup.saveLaunch()
        drawn()
        assert app.question == {"title": "Модель не поместится в видеокарту",
                                "text": "С этими настройками модель больше видеокарты: она будет работать в разы "
                                        "медленнее или не запустится. Надёжнее выбрать „сколько поместится“ или модель "
                                        "меньше. Записать всё равно?",
                                "confirm": "Записать всё равно", "other": ""}  # fmt: skip
        assert dialog.property("visible") and written() == []
        app.answer(False)  # «Отмена»
        wait_until(lambda: not dialog.property("visible"))
        assert setup.launchStatus == "Не записано." and not setup.launchFailed
        assert written() == [] and setup.launchDirty
        setup.saveLaunch()
        drawn()
        assert dialog.property("visible") and written() == []
        app.answer(True)  # «Записать всё равно»
        wait_until(lambda: not app.bg.busy and not setup.launchBusy)
        assert written() == [("launch", "big", {"context": 16384})]
        assert "llama-swap перечитал" in setup.launchStatus

        client.llama_reserve = 1.0  # the user's card: 15 GB for models - it fits, written at once
        app._set_models(big)
        setup.open("llama-swap/big")
        wait_until(lambda: not app.bg.busy and setup.modelId == "llama-swap/big" and setup.launch.get("editable"))
        setup.setLaunch("ttl_min", "15")
        assert setup.launchVerdictTone == "ok"
        setup.saveLaunch()
        wait_until(lambda: not app.bg.busy and not setup.launchBusy)
        assert app.question == {} and written()[-1] == ("launch", "big", {"ttl": 900})

        client.llama_big = {"ttl": 100}  # seconds in the file; the field shows «1.7» minutes - 102 s read back
        app._set_models(big)
        setup.open("llama-swap/big")
        wait_until(lambda: not app.bg.busy and setup.launchDraft.get("ttl_min") == "1.7")
        assert not setup.launchDirty  # nothing changed: nothing to write (the old code: «Записать» lit at once)
        setup.setLaunch("flash_attn", "off")
        setup.saveLaunch()
        wait_until(lambda: not app.bg.busy and not setup.launchBusy and len(written()) == 3)
        assert written()[-1] == ("launch", "big", {"flash_attn": "off"})  # the ttl stays as written: 100
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_sheets_line_that_llama_swap_does_not_answer_goes_once_it_answers(app):
    """Portion 8, step 7 (found at step 6 of portion 6; DirectorIssues 47): a write llama-swap did not confirm left
    «Записано, но не проверено: llama-swap не отвечает» in the sheet till the next click, though the status bar saw
    it answer again. Now, while the line is still that, llama-swap seen down and then up says «снова отвечает»; a
    look that came before the line does not, and nor does anything once something else was said."""
    app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                               "provider": "llama-swap", "prices": {}}])  # fmt: skip
    setup = app.model_setup
    setup.open("llama-swap/big")
    wait_until(lambda: not app.bg.busy and setup.launch.get("engine") == "llama.cpp")
    send(app, "system.status", STATUS)  # it answers: a look older than the write

    def unconfirmed(model_id, changes):
        app.client.model_calls.append(("launch", model_id, changes))
        return {"changed": True, "verified": False, "problem": "llama-swap не отвечает", "backup": "config.yaml.bak-7",
                "models": [{**m, **changes} if m["id"] == model_id else m for m in LLAMA]}  # fmt: skip

    app.client.change_llama_model = unconfirmed
    setup.setLaunch("context", "16384")
    setup.saveLaunch()
    wait_until(lambda: not app.bg.busy and not setup.launchBusy)
    assert setup.launchStatus.startswith("Записано, но не проверено: llama-swap не отвечает")
    send(app, "system.status", STATUS)  # up again, but no «down» seen since the write: as it was
    assert setup.launchStatus.startswith("Записано, но не проверено")
    send(app, "system.status", {**STATUS, "local": {"reachable": False, "running": []}})
    assert setup.launchStatus.startswith("Записано, но не проверено")
    send(app, "system.status", STATUS)  # down, then up
    assert setup.launchStatus.startswith("Записано, llama-swap снова отвечает") and "config.yaml.bak-7" in (
        setup.launchStatus)  # fmt: skip

    setup.setLaunch("context", "32768")
    setup.saveLaunch()
    wait_until(lambda: not app.bg.busy and not setup.launchBusy)
    assert setup.launchStatus.startswith("Записано, но не проверено")
    setup.trialLaunch()  # something else said meanwhile: that stays
    wait_until(lambda: not app.bg.busy and not setup.launchBusy)
    said = setup.launchStatus
    assert "не запустилась" in said
    send(app, "system.status", {**STATUS, "local": {"reachable": False, "running": []}})
    send(app, "system.status", STATUS)
    assert setup.launchStatus == said


def test_a_model_set_by_the_old_fast_is_said_so_and_takes_the_new_at_one_click(qapp):
    """Portion 8, step 7 (found at step 4 of portion 6; DirectorIssues 49): «Быстрее» is 16 thousand since portion
    6, and a model set by the old one (8 thousand, q8_0) matched none of the three presets - nothing was marked, as if
    the settings had gone astray. Now the sheet says «прежнее „Быстрее“» under the presets, and «Поставить новое»
    writes the new one at a click; other settings say nothing of it."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.llama_big = {"context": 8192}  # written by the old «Быстрее»
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                                   "provider": "llama-swap", "prices": {}}])  # fmt: skip
        sheet = quick.window.findChild(QObject, "modelsSheet")
        setup = app.model_setup
        setup.open("llama-swap/big")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: not app.bg.busy and setup.launch.get("editable") and sheet.property("opened"))
        row = item_named(sheet.property("contentItem"), "launchOldFast")
        assert setup.launchPreset == "" and setup.launchOldFast and row.property("visible")
        assert item_saying(row, "Сейчас — прежнее «Быстрее»: 8 тыс. контекста. Новое «Быстрее» — 16 тыс.") is not None
        click(quick.window, item_named(row, "launchNewFast"))
        wait_until(lambda: not app.bg.busy and not setup.launchBusy and client.model_calls)
        assert [c for c in client.model_calls if c[0] == "launch"] == [("launch", "big", {"context": 16384})]
        assert not setup.launchOldFast and setup.launchPreset == "fast"
        for _ in range(10):
            QApplication.processEvents()
        assert not row.property("visible")
        setup.setLaunch("context", "4096")  # other settings: nothing said of the old one
        assert not setup.launchOldFast
        assert quick.warnings == []
    finally:
        quick.close()


UNLOADED = "\nМодели на это время выгружены из видеопамяти, после замера вернутся сами."


def test_the_measuring_line_says_what_is_measured_and_how_long():
    """0.1.15 step 4: the line said «Меряю: 0 из ?» for minutes while llama-bench loaded the model. Now from the first
    second it says what is measured, how many measurements there are and how long this measuring has gone (the time of
    the measuring going on, the user's choice); while nothing is measured yet - the model loads first. Under it, by
    the user's word: the models are unloaded meanwhile and come back by themselves."""
    from app.ui import model_setup as ms

    now = time.time()
    job = {"status": "measuring", "model_id": "big", "step": "bench", "done": 0, "total": 6, "since": now - 185}
    for shown, said in (
        ({**job, "total": 0}, "Готовлю замер…"),
        (job, "Замер настроек: 0 из 6, идёт 3 мин. Сначала модель загружается в память — первый результат бывает "
              "через несколько минут…"),
        ({**job, "step": "spec", "done": 1, "total": 3, "since": now - 335},
         "Замер ускорения (угадывание вперёд): 1 из 3, идёт 5 мин…"),
        ({**job, "step": "moe", "done": 2, "total": 4, "since": now - 20},
         "Замер, какую часть модели держать в обычной памяти: 2 из 4, идёт меньше минуты…"),
        ({**job, "step": "moe", "total": 4}, "Замер, какую часть модели держать в обычной памяти: 0 из 4, идёт 3 мин. "
                                              "Сначала модель загружается в память — первый результат бывает через "
                                              "несколько минут…"),
        ({**job, "done": 2, "since": None}, "Замер настроек: 2 из 6…"),  # no time known: no «идёт»
    ):  # fmt: skip
        assert ms.tune_text({"job": shown, "results": {}}, "big") == said + UNLOADED
    assert ms.elapsed_words(now - 59.0, now) == "меньше минуты" and ms.elapsed_words(now - 3600, now) == "60 мин"
    assert ms.elapsed_words(None) == "" and ms.elapsed_words(now + 30, now) == "меньше минуты"  # the clock set back


def test_a_number_being_typed_stays_while_the_tuning_measures(qapp):
    """0.1.15 step 4: each measurement the tuning reported redrew the whole models sheet - a number being typed in a
    launch field (not finished yet) was taken back to the saved one. Now the hub tells the window every TICK_S, so
    the line's «идёт N мин» goes on - only the line is redrawn, in the window drawn."""
    from PySide6.QtCore import QEvent, QMetaObject, QObject
    from PySide6.QtGui import QKeyEvent

    from app.ui.main import QuickApp

    def key(item, code, text="", modifiers=Qt.KeyboardModifier.NoModifier):
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(item, QKeyEvent(kind, code, modifiers, text))

    def drawn():
        for _ in range(10):
            QApplication.processEvents()

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                                   "provider": "llama-swap", "prices": {}}])  # fmt: skip
        sheet = quick.window.findChild(QObject, "modelsSheet")
        setup = app.model_setup
        setup.open("llama-swap/big")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: not app.bg.busy and setup.launch.get("editable") and sheet.property("opened"))
        setup.tune()  # «Подобрать»: the hub measures
        wait_until(lambda: not app.bg.busy and setup.tuneBusy)
        drawn()
        field = quick.window.findChild(QObject, "launch_context")
        line = quick.window.findChild(QObject, "tuneText")
        QMetaObject.invokeMethod(field, "forceActiveFocus")
        key(field, Qt.Key.Key_A, modifiers=Qt.KeyboardModifier.ControlModifier)
        for digit in "65536":  # typed, not finished: the field's own until Enter or it loses focus
            key(field, getattr(Qt.Key, f"Key_{digit}"), digit)
        assert field.property("text") == "65536" and setup.launchDraft["context"] == "32768"
        since = time.time() - 185
        job = {"status": "measuring", "model_id": "big", "step": "bench", "total": 6, "since": since, "queue": []}
        send(app, "tune.changed", {"job": {**job, "done": 1}})  # the next measurement
        drawn()
        assert field.property("text") == "65536", "the number being typed taken back by the measuring"
        assert line.property("text") == "Замер настроек: 1 из 6, идёт 3 мин…" + UNLOADED
        send(app, "tune.changed", {"job": {**job, "done": 1, "since": since - 60}})  # the hub's tick: time goes on
        drawn()
        assert line.property("text") == "Замер настроек: 1 из 6, идёт 4 мин…" + UNLOADED
        assert field.property("text") == "65536"
        key(field, Qt.Key.Key_Return, "\r")  # finished: into the draft
        assert setup.launchDraft["context"] == "65536"
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_number_being_typed_stays_while_the_draft_downloads(qapp):
    """«Стабилизация», portion 2, step 5 (found at 0.1.15 step 4): each word of the draft model's download - «Качаю
    черновую модель …: N из M» - redrew the whole models sheet, as the tuning's measurements did before step 4: a
    number being typed in a launch field went back to the saved one. Now the draft's download redraws only its line
    and the buttons it holds back, in the window drawn."""
    from PySide6.QtCore import QEvent, QMetaObject, QObject
    from PySide6.QtGui import QKeyEvent

    from app.ui.main import QuickApp

    def key(item, code, text="", modifiers=Qt.KeyboardModifier.NoModifier):
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(item, QKeyEvent(kind, code, modifiers, text))

    def drawn():
        for _ in range(10):
            QApplication.processEvents()

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                                   "provider": "llama-swap", "prices": {}}])  # fmt: skip
        sheet = quick.window.findChild(QObject, "modelsSheet")
        setup = app.model_setup
        setup.open("llama-swap/big")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: not app.bg.busy and setup.launch.get("editable") and sheet.property("opened"))
        drawn()
        field = quick.window.findChild(QObject, "launch_context")
        line = quick.window.findChild(QObject, "specText")
        QMetaObject.invokeMethod(field, "forceActiveFocus")
        key(field, Qt.Key.Key_A, modifiers=Qt.KeyboardModifier.ControlModifier)
        for digit in "65536":  # typed, not finished: the field's own until Enter or it loses focus
            key(field, getattr(Qt.Key, f"Key_{digit}"), digit)
        assert field.property("text") == "65536" and setup.launchDraft["context"] == "32768"
        coming = {"model_id": "big", "name": "Draft-0.6B", "done": 0, "total": 300 * 1024**2}
        for done in (10, 120):  # «Ускорить»: the draft on its way
            send(app, "install.draft", {"drafting": {**coming, "done": done * 1024**2}})
            drawn()
            assert field.property("text") == "65536", "the number being typed taken back by the draft's download"
            assert line.property("text").startswith("Качаю черновую модель Draft-0.6B:"), line.property("text")
            assert setup.speedBusy
        send(app, "install.draft", {"drafting": {}})  # downloaded
        drawn()
        assert field.property("text") == "65536" and not setup.speedBusy
        key(field, Qt.Key.Key_Return, "\r")  # finished: into the draft
        assert setup.launchDraft["context"] == "65536"
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_open_models_draft_word_is_its_own(app):
    """«Стабилизация», portion 2, step 6: the hub had one `drafting` - another model's draft on its way wrote over the
    open model's «Ищу черновую модель…», and its «Ускорить» came back to life. Now the hub says each model's own
    (`draftings`) and the sheet reads its model's; an older hub's one `drafting` - as before."""
    setup = app.model_setup
    app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                               "provider": "llama-swap", "prices": {}}])  # fmt: skip
    setup.open("llama-swap/big")
    wait_until(lambda: not app.bg.busy and setup.launch.get("editable"))
    looking = {"model_id": "big", "looking": True}
    send(app, "install.draft", {"model_id": "big", "drafting": looking, "draftings": {"big": looking}})
    assert setup.specText == "Ищу черновую модель для ускорения на Hugging Face…" and setup.speedBusy
    other = {"model_id": "small", "name": "Draft-0.6B", "done": 10 * 1024**2, "total": 300 * 1024**2}
    send(app, "install.draft", {"model_id": "small", "drafting": other, "draftings": {"small": other, "big": looking}})
    assert setup.specText == "Ищу черновую модель для ускорения на Hugging Face…", "another model's draft wrote over"
    assert setup.speedBusy, "«Ускорить» back to life while its draft is looked for"
    send(app, "install.draft", {"model_id": "big", "drafting": other, "draftings": {"small": other}})  # nothing for it
    assert not setup.specText.startswith(("Ищу", "Качаю")) and not setup.speedBusy
    send(app, "install.draft", {"drafting": {"model_id": "big", "name": "D", "done": 1, "total": 2}})  # an older hub
    assert setup.specText.startswith("Качаю черновую модель D:") and setup.speedBusy


def test_speeding_up_a_model_that_does_not_fit_asks_first(app):
    """0.1.15 step 7: «Ускорить» for a model not whole on the graphics card downloaded a draft at once - hundreds of
    megabytes for a speed-up that most likely is none: the draft needs room on the card too. Now it asks first, in the
    words of the line under the presets; nothing goes to the hub without «Ускорить всё равно»."""
    big = [*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                     "provider": "llama-swap", "prices": {}}]  # fmt: skip
    setup = app.model_setup

    def opened():
        app._set_models(big)
        setup.open("llama-swap/big")
        wait_until(lambda: not app.bg.busy and setup.modelId == "llama-swap/big" and setup.launch.get("editable"))

    def asked():
        return [c for c in app.client.tune_calls if c == ("speedup", "big")]

    app.client.llama_reserve = 15.5  # one GB of the card's 16 for models: all of «big» (12 GB) on it - over
    opened()
    setup.speedUp()
    wait_until(lambda: not app.bg.busy)
    assert asked() == [], "the draft asked for at once"
    assert app.question == {"title": "Модель не помещается в видеокарту целиком",
                            "text": "Не поместится: с этими настройками модель больше видеокарты. Сначала выберите "
                                    "„сколько поместится“ или модель меньше — черновой модели для ускорения тоже "
                                    "нужно место в видеокарте. Всё равно ускорить?",
                            "confirm": "Ускорить всё равно", "other": ""}  # fmt: skip
    app.answer(False)
    wait_until(lambda: not app.bg.busy)
    assert asked() == [] and app.question == {}
    setup.speedUp()
    app.answer(True)
    wait_until(lambda: not app.bg.busy and asked())
    assert asked() == [("speedup", "big")]

    app.client.llama_reserve, app.client.llama_big = 10.0, {"gpu_layers": "auto"}  # 6 GB: part of it in RAM
    opened()
    setup.speedUp()
    assert app.question["text"] == ("Поместится не вся: часть ляжет в обычную память — в несколько раз медленнее. "
                                    "Черновой модели для ускорения тоже нужно место в видеокарте, поэтому быстрее, "
                                    "скорее всего, не станет, а скачать придётся несколько сотен мегабайт. Надёжнее "
                                    "взять модель меньше. Всё равно ускорить?")  # fmt: skip
    app.answer(False)

    app.client.llama_reserve, app.client.llama_big = 1.0, {}  # the user's card: 15 GB - it fits, at once
    opened()
    setup.speedUp()
    wait_until(lambda: not app.bg.busy and len(asked()) == 2)
    assert app.question == {}


def test_a_button_shows_it_is_pressed(qapp):
    """0.1.15 step 8а: a button pressed looked as one under the mouse - a click was not seen on the button itself
    (and the hub's answer came seconds later). Now its ground changes while it is held, in the window drawn; let go
    away from it, it is not a click."""
    from PySide6.QtCore import Q_ARG, QMetaObject, QObject, QPoint, QPointF
    from PySide6.QtTest import QTest

    from app.ui.main import QuickApp

    def drawn():
        for _ in range(10):
            QApplication.processEvents()

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                                   "provider": "llama-swap", "prices": {}}])  # fmt: skip
        sheet = quick.window.findChild(QObject, "modelsSheet")
        app.model_setup.open("llama-swap/big")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: not app.bg.busy and app.model_setup.launch.get("editable") and sheet.property("opened"))
        button = quick.window.findChild(QObject, "speedUp")
        QMetaObject.invokeMethod(sheet, "reveal", Q_ARG("QVariant", button))
        drawn()
        assert button.property("enabled") and button.property("visible")
        middle = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
        at = QPoint(round(middle.x()), round(middle.y()))
        QTest.mouseMove(quick.window, at)
        drawn()
        hovered = button.property("background").property("color")
        QTest.mousePress(quick.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
        drawn()
        assert button.property("down")
        assert button.property("background").property("color") != hovered, "pressed looks as under the mouse"
        away = button.mapToScene(QPointF(button.width() / 2, -40))
        QTest.mouseMove(quick.window, QPoint(round(away.x()), round(away.y())))
        QTest.mouseRelease(quick.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                           QPoint(round(away.x()), round(away.y())))  # fmt: skip
        drawn()
        assert not button.property("down") and ("speedup", "big") not in client.tune_calls
        assert quick.warnings == []
    finally:
        quick.close()


class SlowClient(FakeClient):
    """A hub that answers the models sheet `delay` seconds late (0.1.15 step 8б: the user's 3 s)."""

    delay = 0.0

    def _slow(self, name, *args):
        time.sleep(self.delay)
        return getattr(FakeClient, name)(self, *args)

    def model_settings(self, *args):
        return self._slow("model_settings", *args)

    def llama_models(self, *args):
        return self._slow("llama_models", *args)

    def tune_state(self, *args):
        return self._slow("tune_state", *args)

    def speedup_state(self, *args):
        return self._slow("speedup_state", *args)

    def tune(self, *args):
        return self._slow("tune", *args)

    def speed_up(self, *args):
        return self._slow("speed_up", *args)

    def install_local(self, *args):  # the install sheet (0.1.16 step 9а)
        return self._slow("install_local", *args)

    def install_trial(self, *args):
        return self._slow("install_trial", *args)

    def install_act(self, *args):
        return self._slow("install_act", *args)

    def install_scan(self, *args):
        return self._slow("install_scan", *args)

    def install_reserve(self, *args):
        return self._slow("install_reserve", *args)

    def install(self, *args):
        return self._slow("install", *args)


def test_the_models_sheet_answers_at_once_while_the_hub_is_slow(qapp):
    """0.1.15 step 8б: a button of the models sheet that asks the hub stayed as it was until the answer came - seconds
    with a slow hub -, and each click more sent its request again («Ускорить» three times - three downloads, step 6).
    Now it goes off at once with a word of what it does; a second click sends nothing; a click while the window's four
    threads are all busy says so too, its request waiting its turn; opening a model says the window reads it. The
    window stays alive meanwhile, in the window drawn."""
    from PySide6.QtCore import QMetaObject, QObject, QTimer

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    ticks = {"last": time.monotonic(), "gap": 0.0}

    def tick():
        now = time.monotonic()
        ticks["gap"], ticks["last"] = max(ticks["gap"], now - ticks["last"]), now

    timer = QTimer(interval=1)
    timer.timeout.connect(tick)

    def run(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.002)

    def at_once(condition):  # «сразу»: within 0.3 s
        end = time.monotonic() + 0.3
        while not condition() and time.monotonic() < end:
            QApplication.processEvents()
        return condition()

    def named(name):
        return quick.window.findChild(QObject, name)

    try:
        app = quick.controller
        client = SlowClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big", "locality": "local",
                                   "provider": "llama-swap", "prices": {}}])  # fmt: skip
        sheet = named("modelsSheet")
        setup = app.model_setup
        setup.open("llama-swap/big")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: not app.bg.busy and setup.launch.get("editable") and sheet.property("opened"))
        run(0.2)

        client.delay = 3.0  # A: the second click
        speed = named("speedUp")
        timer.start()
        ticks["last"], ticks["gap"] = time.monotonic(), 0.0
        for _ in range(3):
            QMetaObject.invokeMethod(speed, "clicked")
        assert at_once(lambda: not speed.property("enabled")), "the button stays on, the window says nothing"
        assert named("pendingText").property("text") == "Ускорить: спрашиваю хаб…"
        run(4.0)
        assert [c for c in client.tune_calls if c == ("speedup", "big")] == [("speedup", "big")]
        assert ticks["gap"] < 0.25, ticks
        assert named("pendingText").property("text") == "" and speed.property("enabled")

        client.delay = 0.0  # B: a long request and another button
        run(0.2)
        for _ in range(4):  # the window's four threads all busy
            app._call(lambda: time.sleep(3))
        ticks["last"], ticks["gap"] = time.monotonic(), 0.0
        tune = named("tuneModel")
        QMetaObject.invokeMethod(tune, "clicked")
        assert at_once(lambda: not tune.property("enabled"))
        assert named("pendingText").property("text") == "Подбор: спрашиваю хаб…"
        assert ("tune", "big") not in client.tune_calls  # waits its turn - and the window said so
        run(4.0)
        assert [c for c in client.tune_calls if c == ("tune", "big")] == [("tune", "big")]
        assert named("pendingText").property("text") == "" and named("tuneText").property("text").startswith("Замер")
        assert ticks["gap"] < 0.25, ticks

        client.delay = 3.0  # C: opening a model
        QMetaObject.invokeMethod(sheet, "close")
        run(0.3)
        setup.open("llama-swap/big")
        QMetaObject.invokeMethod(sheet, "open")
        loading = named("modelLoading")
        assert at_once(lambda: loading.property("visible"))
        assert loading.property("text") == "Читаю настройки модели…"
        run(4.0)
        assert not loading.property("visible") and named("launchSection").property("visible")
        assert ticks["gap"] < 0.25, ticks
        assert quick.warnings == []
    finally:
        timer.stop()
        quick.close()


def test_the_install_sheet_answers_at_once_while_the_hub_is_slow(qapp):
    """0.1.16 step 9а: the buttons of «Установка моделей» that ask the hub - «Добавить», «Пробный запуск», a row's
    «Пауза», «Установить» - stayed as they were until the answer came, seconds with a slow hub, and each click more
    sent its request again. Now one goes off at once with a word of what it does, «Установить» says
    «Устанавливается…» on itself; a second click sends nothing. The memory reserve («Настройки → Модели») says
    «Сохраняю запас памяти…»; a second number typed while the first is on its way is not lost - it goes after it, the
    same one again goes nowhere. The window stays alive meanwhile."""
    from PySide6.QtCore import QMetaObject, QObject, QTimer

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    ticks = {"last": time.monotonic(), "gap": 0.0}

    def tick():
        now = time.monotonic()
        ticks["gap"], ticks["last"] = max(ticks["gap"], now - ticks["last"]), now

    timer = QTimer(interval=1)
    timer.timeout.connect(tick)

    def run(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.002)

    def at_once(condition):  # «сразу»: within 0.3 s
        end = time.monotonic() + 0.3
        while not condition() and time.monotonic() < end:
            QApplication.processEvents()
        return condition()

    def named(name):
        return quick.window.findChild(QObject, name) or item_named(quick.window.contentItem(), name)

    def clicks(button, times):
        ticks["last"], ticks["gap"] = time.monotonic(), 0.0
        for _ in range(times):
            QMetaObject.invokeMethod(button, "clicked")

    try:
        app = quick.controller
        client = SlowClient()
        path = "D:\\models\\small.gguf"
        client.found = {"job": {"status": "done"}, "at": "2026-11-16T13:00:00Z", "models": [
            {"name": "small", "path": path, "size": 2_000_000_000, "quant": "Q4_K_M", "projector": "", "source": "",
             "verdict": "gpu", "words": "помещается в видеопамять — быстро", "in_config": ""}]}  # fmt: skip
        added = {"id": "a1", "name": "A", "model_id": "a", "repo": "", "folder": "D:\\m", "own_files": 0, "error": "",
                 "files": [], "trial": {}, "status": "added", "created_at": "2026-11-16T13:00:00.000Z"}  # fmt: skip
        going = {"id": "d1", "name": "B", "model_id": "b", "repo": "r/b", "folder": "D:\\m", "own_files": 1,
                 "error": "", "files": [], "trial": {}, "status": "downloading", "done_bytes": 1, "total_bytes": 4,
                 "percent": 25.0, "created_at": "2026-11-16T12:00:00.000Z"}  # fmt: skip
        client.install_jobs_list = [added, going]
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.install_view
        sheet = named("installSheet")
        app.openUi("install-models")
        view.setTab("local")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy and view.localModels and view.catalog)
        run(0.2)
        timer.start()
        client.delay = 3.0

        add = named("addLocal_small")  # A: «Добавить» three times
        clicks(add, 3)
        assert at_once(lambda: not add.property("enabled")), "the button stays on, the window says nothing"
        assert named("installPending").property("text") == "Добавляю модель…"
        run(4.0)
        assert [c for c in client.install_calls if c[0] == "local"] == [("local", path, "", "small")]
        assert named("installPending").property("text") == "" and add.property("enabled")
        assert ticks["gap"] < 0.25, ticks

        trial = named("tryAdded")  # B: «Пробный запуск» twice
        clicks(trial, 2)
        assert at_once(lambda: not trial.property("enabled"))
        assert named("installPending").property("text") == "Пробный запуск: спрашиваю хаб…"
        run(4.0)
        assert [c for c in client.install_calls if c[0] == "trial"] == [("trial",)]
        assert ticks["gap"] < 0.25, ticks

        view.setTab("jobs")  # C: a row's «Пауза» twice
        run(0.3)
        pause = named("installAct_pause_d1")
        clicks(pause, 2)
        assert at_once(lambda: not pause.property("enabled"))
        assert named("jobsPending").property("text") == "Выполняю…"
        run(4.0)
        assert [c for c in client.install_calls if c == ("pause", "d1")] == [("pause", "d1")]
        assert named("jobsPending").property("text") == ""
        assert ticks["gap"] < 0.25, ticks

        view.setTab("catalog")  # D: «Установить» on a card twice - the word on the button itself
        run(0.3)
        install = named("installRecommended_gemma-4-e4b")
        clicks(install, 2)
        assert at_once(lambda: not install.property("enabled"))
        assert install.property("text") == "Устанавливается…"
        run(4.0)
        assert [c[1]["repo"] for c in client.install_calls if c[0] == "install"] == ["ggml-org/gemma-4-E4B-it-GGUF"]
        assert ticks["gap"] < 0.25, ticks

        QMetaObject.invokeMethod(sheet, "close")  # E: the memory reserve in «Настройки → Модели»
        settings = named("settingsModels")
        client.delay = 0.0
        QMetaObject.invokeMethod(settings, "open")
        wait_until(lambda: not app.bg.busy and view.reserve and settings.property("opened"))
        client.delay = 3.0
        ticks["last"], ticks["gap"] = time.monotonic(), 0.0
        view.setReserve("2", "3")
        view.setReserve("2", "3")  # the same again: nowhere
        view.setReserve("2", "5")  # a second number while the first is on its way: after it
        assert at_once(lambda: named("reservePending").property("visible"))
        assert named("reservePending").property("text") == "Сохраняю запас памяти…"
        run(7.0)
        assert [e for e in client.log if e[0] == "reserve"] == [("reserve", 2.0, 3.0), ("reserve", 2.0, 5.0)]
        assert view.reserve["ram"] == "5" and not named("reservePending").property("visible")
        assert ticks["gap"] < 0.25, ticks
        assert quick.warnings == []
    finally:
        timer.stop()
        quick.close()


def test_a_long_list_of_models_does_not_hold_the_window(qapp):
    """0.1.16 step 10 (the user's word: count on 300+ models): the model picker built a row for every model even
    closed, again each time the list came - 327 models held the window 317 ms after every settings write, every
    change of what is in video memory. Now a closed menu builds no row; an open one only those in sight (and a few
    around); scrolled to the end the last model is chosen as before; opened again, the chosen one is in sight. A short
    menu is as tall as its rows, nothing to scroll."""
    from PySide6.QtCore import QMetaObject, QObject, QPointF

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)

    def walk(item):
        for child in item.childItems():
            yield child
            yield from walk(child)

    def rows_of(view):
        return [i for i in walk(view) if i.metaObject().className().startswith("QQuickLoader")]

    def pump(times=20):
        for _ in range(times):
            QApplication.processEvents()
            time.sleep(0.005)

    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        local = [{"id": f"llama-swap/m{i:02}", "model_ref": f"m{i:02}", "name": f"Local {i:02}", "locality": "local",
                  "prices": {}} for i in range(25)]  # fmt: skip
        cloud = [{"id": f"anthropic/c{i:03}", "model_ref": f"c{i:03}", "name": f"Cloud {i:03}", "locality": "cloud",
                  "prices": {"input": 1.0, "output": 2.0}} for i in range(300)]  # fmt: skip
        app._set_models([*MODELS, *local, *cloud])
        pump()
        menu = quick.window.findChild(QObject, "modelMenu")
        view = menu.property("contentItem")
        assert view.objectName() == "menuList"
        assert rows_of(view) == [], f"the closed menu holds {len(rows_of(view))} rows"
        started = time.perf_counter()
        app.modelChanged.emit()  # the list came again
        QApplication.processEvents()
        assert time.perf_counter() - started < 0.1

        QMetaObject.invokeMethod(menu, "open")
        wait_until(lambda: menu.property("opened"))
        pump()
        assert 0 < len(rows_of(view)) <= 60, len(rows_of(view))
        last = [i["id"] for i in app.pickerItems if i.get("id") and not i.get("section")][-1]
        QMetaObject.invokeMethod(view, "positionViewAtEnd")
        pump()
        row = item_named(view, "menuItem_" + last)
        assert row is not None and len(rows_of(view)) <= 60
        QMetaObject.invokeMethod(row, "clicked")
        wait_until(lambda: app.modelId == last and not menu.property("visible"))

        QMetaObject.invokeMethod(menu, "open")  # again: the chosen one in sight
        wait_until(lambda: menu.property("opened"))
        pump()
        row = item_named(view, "menuItem_" + last)
        assert row is not None
        top = row.mapToItem(view, QPointF(0, 0)).y()
        assert top >= 0 and top + row.height() <= view.height() + 1, (top, row.height(), view.height())
        menu.close()
        wait_until(lambda: not menu.property("visible"))

        app._set_models(MODELS)  # a short menu: as tall as its rows
        pump()
        QMetaObject.invokeMethod(menu, "open")
        wait_until(lambda: menu.property("opened"))
        pump()
        built = rows_of(view)
        assert len(built) == len(app.pickerItems) + 3
        assert abs(sum(r.height() for r in built) - view.height()) <= 1 and not view.property("interactive")
        menu.close()
        assert quick.warnings == []
    finally:
        quick.close()


def test_installing_a_model_that_does_not_fit_offers_a_smaller_one(app):
    """0.1.16 step 11а: «Установить» of a variant that does not lie on the graphics card whole started at once - many
    times slower than one that does. Now it asks first and offers the repository's recommended variant that fits
    («Поставить Q4_K_M»), or «Всё равно Q8_0», or nothing; one that fits - at once, as before. A model found on the
    drives that does not fit whole: «Добавить» asks too - «Найти меньшую» opens the search for models that fit,
    «Всё равно добавить» adds it."""
    installer = app.install_view
    client = app.client
    variants = [
        {"quant": "Q8_0", "size": 8_030_000_000, "bits": 8.5, "quality": "same", "verdict": "split",
         "words": "часть в ОЗУ — медленнее", "recommended": False, "files": [{}]},
        {"quant": "Q4_K_M", "size": 4_920_000_000, "bits": 4.9, "quality": "near", "verdict": "gpu",
         "words": "помещается в видеопамять — быстро", "recommended": True, "files": [{}]},
    ]  # fmt: skip
    client.install_repo = lambda repo: {"repo": repo, "params": 8_000_000_000, "gated": False, "variants": variants}
    installer.load()
    wait_until(lambda: not app.bg.busy)

    def installs():
        return [c[1]["quant"] for c in client.install_calls if c[0] == "install"]

    installer.openRepo("someone/Big-GGUF")
    wait_until(lambda: not app.bg.busy and installer.repo)
    installer.install("Q8_0")
    wait_until(lambda: not app.bg.busy)
    assert installs() == [], "the variant that does not fit whole went at once"
    assert app.question["title"] == "Модель не поместится в видеокарту целиком"
    assert "Q4_K_M" in app.question["text"] and app.question["confirm"] == "Поставить Q4_K_M"
    assert app.question["other"] == "Всё равно Q8_0"
    app.answer(True)
    wait_until(lambda: not app.bg.busy)
    assert installs() == ["Q4_K_M"]
    installer.install("Q8_0")
    app.answerOther()
    wait_until(lambda: not app.bg.busy)
    assert installs() == ["Q4_K_M", "Q8_0"]
    installer.install("Q8_0")
    app.answer(False)
    wait_until(lambda: not app.bg.busy)
    assert installs() == ["Q4_K_M", "Q8_0"]
    installer.install("Q4_K_M")  # it fits: at once
    wait_until(lambda: not app.bg.busy)
    assert installs() == ["Q4_K_M", "Q8_0", "Q4_K_M"] and not app.question

    path = "D:/models/big.gguf"  # found on the drives, part of it would go to RAM
    client.found = {"job": {"status": "done"}, "at": "2026-11-16T13:00:00Z", "models": [
        {"name": "big", "path": path, "size": 20_000_000_000, "quant": "Q8_0", "projector": "", "source": "",
         "verdict": "split", "words": "часть в ОЗУ — медленнее", "in_config": ""}]}  # fmt: skip
    installer.closeRepo()
    installer.setTab("local")
    wait_until(lambda: not app.bg.busy and installer.localModels)
    installer.addLocal(path, "", "big")
    wait_until(lambda: not app.bg.busy)
    assert not [c for c in client.install_calls if c[0] == "local"]
    assert app.question["confirm"] == "Найти меньшую" and app.question["other"] == "Всё равно добавить"
    app.answer(True)
    wait_until(lambda: not app.bg.busy)
    assert installer.tab == "search" and installer.searchSize == "fits"
    assert [c[1]["size"] for c in client.install_calls if c[0] == "search"][-1] == "fits"
    assert not [c for c in client.install_calls if c[0] == "local"]
    installer.setTab("local")
    installer.addLocal(path, "", "big")
    app.answerOther()
    wait_until(lambda: not app.bg.busy)
    assert [c for c in client.install_calls if c[0] == "local"] == [("local", path, "", "big")]

    best = {"quant": "Q4_K_M", "size": 20_000_000_000, "verdict": "split", "words": "часть в ОЗУ"}
    big = {"id": "big", "repo": "someone/Big-GGUF", "name": "Big", "purposes": ["chat"], "recommended": best}
    client.install_catalog = lambda: {"models": [big]}  # the catalog's own best does not fit whole: a smaller model
    installer._load_catalog()
    wait_until(lambda: not app.bg.busy and installer.catalog)
    installer.installRecommended("someone/Big-GGUF")
    assert installs() == ["Q4_K_M", "Q8_0", "Q4_K_M"]
    assert app.question["confirm"] == "Найти меньшую" and app.question["other"] == "Всё равно поставить"
    app.answerOther()
    wait_until(lambda: not app.bg.busy)
    assert installs() == ["Q4_K_M", "Q8_0", "Q4_K_M", "Q4_K_M"]


def test_an_installed_model_that_did_not_fit_says_so(qapp):
    """0.1.16 step 11б: a model installed or added that did not lie on the graphics card whole - by any way: «Добавить
    файл…», the drives, «всё равно» - said nothing of it in its row: it answered many times slower and nobody said
    why. Now its row says it did not fit whole and where the smaller ones are; one whole on the card, or a
    Mixture-of-Experts one with its experts in RAM (the user's choice at 0.1.15), says nothing of the kind."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        base = {"repo": "", "folder": "D:/m", "own_files": 0, "error": "", "files": [], "status": "done",
                "trial": {"seconds": 3.0}, "created_at": "2026-11-16T13:00:00.000Z"}  # fmt: skip
        client.install_jobs_list = [
            {**base, "id": "s1", "name": "Split", "model_id": "split", "plan": {"where": "split", "info": {}}},
            {**base, "id": "g1", "name": "Whole", "model_id": "whole", "plan": {"where": "gpu", "info": {}}},
            {**base, "id": "m1", "name": "MoE", "model_id": "moe", "plan": {"where": "split", "info": {"experts": 8}}},
        ]  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.install_view
        sheet = quick.window.findChild(QObject, "installSheet")
        app.openUi("install-models")
        view.setTab("jobs")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy and view.jobs)
        for _ in range(10):
            QApplication.processEvents()
        words = "Поместилась не вся: часть в обычной памяти — в несколько раз медленнее."
        said = [i.property("text") for i in _items(quick.window.contentItem())
                if i.objectName() == "jobAdvice" and i.isVisible()]  # fmt: skip
        assert len(said) == 1 and said[0].startswith(words), said
        rows = {r["id"]: r["advice"] for r in install_view.job_rows(client.install_jobs_list)}
        assert rows["s1"].startswith(words) and rows["g1"] == "" and rows["m1"] == ""
        assert quick.warnings == []
    finally:
        quick.close()


def _items(item):
    for child in item.childItems():
        yield child
        yield from _items(child)


def options_of(switch):
    """A Segmented's option buttons: {id: the button}."""
    out = {}

    def walk(item):
        for child in item.childItems():
            data = child.property("modelData")
            if child.property("chosen") is not None and isinstance(data, dict) and "id" in data:
                out[data["id"]] = child
            walk(child)

    walk(switch)
    return out


def lit(switch):
    """The options a Segmented shows chosen."""
    return [key for key, option in options_of(switch).items() if option.property("chosen")]


def test_a_switch_shows_the_programs_own_change_after_a_click(qapp):
    """The fix after 0.1.15 (the user's complaint): a click on «Поиск на Hugging Face», then the window itself took
    the sheet to «Подборка» - and «Поиск» stayed lit over it. Segmented wrote its own `value` at a click, which cut
    its owner's binding (`value: Installer.tab`): the program's later change no longer showed. Now a click only says
    `picked`; the highlight follows the owner, by the mouse and by the program alike."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        view, window = app.install_view, quick.window
        app.openUi("install-models")
        sheet = window.findChild(QObject, "installSheet")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy)
        body = sheet.property("contentItem")
        tabs = item_named(body, "installTabs")
        click(window, item_saying(body, "Поиск на Hugging Face"))
        wait_until(lambda: view.tab == "search")
        view.showJobs()  # the status bar's click: the window takes the sheet to «Установки» itself
        wait_until(lambda: lit(tabs) == ["jobs"])
        assert tabs.property("value") == "jobs"

        click(window, item_saying(body, "Подборка"))
        wait_until(lambda: lit(tabs) == ["catalog"])
        click(window, item_saying(body, "Код"))
        wait_until(lambda: view.purpose == "code")
        view.setPurpose("image")  # the Studio's «Поставить модель картинок»
        purposes = item_saying(body, "Рисовать").parentItem().parentItem()
        wait_until(lambda: lit(purposes) == ["image"])
        assert quick.warnings == []
    finally:
        quick.close()


def declared_switches():
    """How many switches (Segmented, FilterRow) each QML file declares - not the one inside an inline component that
    is itself the switch (FilterRow's own Segmented)."""
    import re
    from pathlib import Path

    out = {}
    for qml in sorted((Path(__file__).parent.parent / "app" / "ui" / "qml").glob("*.qml")):
        depth, inside = 0, None
        for line in qml.read_text(encoding="utf-8").splitlines():
            if inside is None and re.match(r"\s*component\s+\w+\s*:", line):
                inside = depth
            elif re.search(r"\b(Segmented|FilterRow)\s*\{", line) and inside is None:
                out[qml.name] = out.get(qml.name, 0) + 1
            depth += line.count("{") - line.count("}")
            if inside is not None and depth <= inside:
                inside = None
    return out


def switch_name(switch):
    """A switch's file, name and options: one declaration in the QML, whichever of its copies is on screen."""
    from PySide6.QtQml import QQmlEngine

    label = switch.objectName() or switch.parentItem().objectName()
    if not label:  # unnamed: by the words just before it - «Инструменты», «Картинки (зрение)» have the same options
        for sibling in switch.parentItem().childItems():
            if sibling == switch:
                break
            if isinstance(sibling.property("text"), str) and sibling.property("text"):
                label = sibling.property("text")
    url = QQmlEngine.contextForObject(switch).baseUrl().fileName()
    options = switch.property("options")
    options = options.toVariant() if hasattr(options, "toVariant") else options
    return url, label, tuple(o.get("id") for o in options or [])


def switches_in(root):
    found = []

    def walk(item):
        for child in item.childItems():
            if not child.isVisible():
                continue
            if child.metaObject().className().startswith("Segmented_QML"):
                found.append(child)
            walk(child)

    walk(root)
    return found


def exercise(window, root, name, seen, broken, expect):
    """Each option of a switch clicked with the mouse: it lights, and its owner's choice (`value`) is it - or what
    `expect` says that switch does instead (None from it: it did its part, the usual check goes on); while it is
    chosen, the switches it brings up are tried too; the one chosen before - last. The switch is looked for anew each
    time: a list's row may be made again by its change."""
    seen.add(name)

    def found():
        return next((s for s in switches_in(root) if switch_name(s) == name), None)

    switch = found()
    first = switch.property("value")
    keys = list(options_of(switch))
    for key in [k for k in keys if k != first] + ([first] if first in keys else []):
        switch = found()
        option = options_of(switch).get(key) if switch is not None else None
        if option is None:
            continue
        try:
            click(window, option)
        except AssertionError as exc:
            broken.append((name, key, "cannot be clicked", str(exc).splitlines()[0]))
            return
        if name[1] in expect and (as_expected := expect[name[1]](key)) is not None:
            if not as_expected:
                broken.append((name, key, "not as expected"))
            continue
        try:
            wait_until(lambda k=key: (s := found()) is not None and s.property("value") == k and lit(s) == [k],
                       timeout=3)  # fmt: skip
        except AssertionError:
            now = found()
            broken.append((name, key, now and now.property("value"), now and lit(now)))
            return
        sweep(window, root, seen, broken, expect)


def sweep(window, root, seen, broken, expect=None):
    """Every switch on screen below `root` not tried yet - and those its clicks bring up."""
    while True:
        # the lower ones first: a list's rows before the filter above it, which may hide them
        fresh = [n for n in dict.fromkeys(switch_name(s) for s in reversed(switches_in(root))) if n not in seen]
        if not fresh:
            return
        for name in fresh:
            if name not in seen:
                exercise(window, root, name, seen, broken, expect or {})


UNSHOWN_SWITCHES = {  # declared, but the window never shows them: nothing to click
    ("SchedulePanel.qml", "scheduleWhen"),  # its one SchedulePanel (AgentView) has `chooser: false`: a chip instead
}


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_every_switch_in_the_window_follows_a_click(qapp, tmp_path, monkeypatch):
    """The fix after 0.1.15, the user's word: one Segmented serves every switch of the window - the fix of one must
    not break the others. Each switch the window shows is clicked with the mouse, option by option, those its
    options bring up too: the clicked option lights, and its owner's choice is it (a form that keeps the choice
    itself - budgets, a project's cloud - sets it; the others' owners change what `value` is bound to). Every switch
    the QML declares is reached, but those the window never shows (UNSHOWN_SWITCHES)."""
    from PySide6.QtCore import QMetaObject, QObject, QUrl

    from app.ui.main import QuickApp
    from common import i18n
    from hub.model_settings import PRESETS as HUBS

    monkeypatch.setitem(PRESETS, "balanced", HUBS["balanced"])  # the hub has all three; the stand-in had two
    # another language: the window opens again in it - a new AFO started (10.5); here only noted, or every run of the
    # test leaves an AFO of its own running, out of sight, its hub on 8765 (2026-11-17)
    restarted = []
    monkeypatch.setattr(QuickApp, "restart", lambda _self: restarted.append(True))
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_videos = [
            {"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832, "steps": 4, "cfg": 1.0,
             "modes": ["text", "picture"]},
            {"model_id": "i2v", "name": "Wan2.2 I2V A14B", "tier": "video", "size": 832, "steps": 20, "cfg": 3.5,
             "modes": ["picture", "frames"], "clip": {"fps": 16}}]  # fmt: skip
        client.visual_jobs_list = [{"id": "j1", "kind": "picture", "prompt": "лиса", "model_id": "flux2-klein-4b",
                                    "status": "done", "width": 64, "height": 64, "seed": 7, "error": "",
                                    "seconds": 2.0, "file": "j1.png"}]  # fmt: skip
        client.films_list = [{"id": "f1", "idea": "Ролик о лампе", "seconds": 15, "shape": "wide", "photo": "",
                              "director": "", "model_id": "", "status": "ready", "error": "", "file": "", "fade": 0.0,
                              "tokens": 0, "cost_usd": 0.0, "music_file": "2026-11/film-f1-own-1.mp3",
                              "scenes": film_scenes("new", "new", "new", "new")}]  # «Режиссёр»: a film  # fmt: skip
        for program in client.program_list:
            program["fresh"] = False  # the question about a new program would cover the screens
        client.llama_big = {"info": {**LLAMA[1]["info"], "experts": 128, "experts_used": 8}}  # where its experts are
        info = client._model_info
        client._model_info = lambda model_id: {**info(model_id), "accepts": [*info(model_id)["accepts"],
                                                                             "refusal_vector"]}  # fmt: skip
        versions = [{"id": n, "created_at": f"2026-11-0{n}T10:00:00.000Z", "path": "src/app.py", "hash": sha(text),
                     "size": len(text), "deleted": False, "change_id": None, "tool": None, "chat": None}
                    for n, text in ((2, FILES["src/app.py"]), (1, "old\n"))]  # fmt: skip
        client.history = lambda project_id, path="": [dict(v) for v in versions] if path else []
        client.version = lambda version_id, against="previous": {"diff": "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n"}
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        window.resize(1280, 900)

        def chat_mode(key):
            """«Доверенный» is said in words first (0.1.17): «Включить», and the switch follows as the others do."""
            if key == "trusted" and (app.question or {}).get("confirm") == "Включить":
                app.answer(True)

        expect = {"language": lambda key: key == i18n.language() or wait_until(lambda: restarted) is None,
                  "chatMode": chat_mode}  # fmt: skip
        seen, broken = set(), []

        def go(root):
            wait_until(lambda: not app.bg.busy)
            sweep(window, root, seen, broken, expect)

        app.openChat("c1")
        go(window.contentItem())
        app.setMode("projects")
        app.projects.openProject("p1")
        wait_until(lambda: not app.bg.busy)
        app.projects.openFile("src/app.py", False)
        wait_until(lambda: app.projects.file.get("path") == "src/app.py")
        go(window.contentItem())
        app.history_view.show("p1", "src/app.py")  # «История файла»: the project screen's own sheet
        history = next(o for o in window.findChildren(QObject) if o.metaObject().className().startswith("HistorySheet"))
        QMetaObject.invokeMethod(history, "open")
        wait_until(lambda: history.property("opened") and app.history_view.rows)
        go(history.property("contentItem"))
        QMetaObject.invokeMethod(history, "close")
        wait_until(lambda: not history.property("visible"))
        app.setMode("agent")
        app.autonomy_view.newTask()
        go(window.contentItem())
        click(window, item_named(window.contentItem(), "agentLimits"))  # «100 шагов · 60 мин · $1»: its panel
        limits = window.findChild(QObject, "agentLimitsPanel")
        wait_until(lambda: limits.property("opened"))
        go(limits.property("contentItem"))
        QMetaObject.invokeMethod(limits, "close")
        for when in ("time", "event"):  # the panel under the agent's input, by «когда» - a chip of the input
            app.schedules_view.setField("when", when)
            go(window.contentItem())
        app.schedules_view.setField("when", "now")
        app.setMode("studio")
        wait_until(lambda: app.visual_view.hasModels and app.visual_view.hasVideo)
        (tmp_path / "first.png").write_bytes(PICTURE)
        app.visual_view.chooseSource(QUrl.fromLocalFile(str(tmp_path / "first.png")).toString())
        wait_until(lambda: not app.bg.busy and app.visual_view.hasSource)  # (Б12) made a PNG off the window's thread
        go(window.contentItem())
        app.film_view.setKind("director")  # «Режиссёр»: a scene's sheet - how it begins, its length
        wait_until(lambda: not app.bg.busy and app.film_view.scenes)
        click(window, item_named(window.contentItem(), "filmEdit_2"))
        scene = window.findChild(QObject, "sceneSheet")
        wait_until(lambda: scene.property("opened"))
        go(scene.property("contentItem"))
        QMetaObject.invokeMethod(scene, "close")
        wait_until(lambda: not scene.property("visible"))
        click(window, item_named(window.contentItem(), "filmAdded"))  # «Звук фильма…» (53.6): the film's music
        added = window.findChild(QObject, "soundSheet")
        wait_until(lambda: added.property("opened"))
        go(added.property("contentItem"))
        QMetaObject.invokeMethod(added, "close")
        wait_until(lambda: not added.property("visible"))
        app.film_view.setKind("manual")
        app.enhance_view._open({"from_job": "wide"}, "Ролик", wide=True)  # (59) a wide Studio video: «Камера» shown
        (tmp_path / "voice.wav").write_bytes(b"RIFF")  # (57.3) «Губы» «Под файл…» with a voice chosen: no dialog -
        app.enhance_view.chooseVoice(QUrl.fromLocalFile(str(tmp_path / "voice.wav")).toString())  # after the opening
        improve = window.findChild(QObject, "improveSheet")  # «Улучшить ролик» (54.6): the size, the motion - the
        QMetaObject.invokeMethod(improve, "open")  # Studio's sheet; the film's is the same declaration
        wait_until(lambda: improve.property("opened"))
        go(improve.property("contentItem"))
        QMetaObject.invokeMethod(improve, "close")
        wait_until(lambda: not improve.property("visible"))
        app.setMode("chats")

        drawers = [o for o in window.findChildren(QObject) if o.inherits("QQuickDrawer")]
        for sheet in drawers:
            kind = sheet.metaObject().className().split("_QML")[0]
            if kind == "ModelsSheet":  # llama.cpp's, of experts: its launch can be changed
                app._set_models([*MODELS, {"id": "llama-swap/big", "model_ref": "big", "name": "Big",
                                           "locality": "local", "provider": "llama-swap", "prices": {}}])  # fmt: skip
                app.model_setup.open("llama-swap/big")
            elif kind == "WizardSheet":
                client.setup = {**client.setup_state(), "needed": True, "engine": {"config_found": False},
                                "job": {"status": "idle"}, "build": {"build": "cpu", "card": "", "why": ""},
                                "builds": {"cuda-13": "NVIDIA, CUDA 13", "cpu": "только процессор"}}  # fmt: skip
                app.setup_view.load()
            QMetaObject.invokeMethod(sheet, "open")
            wait_until(lambda s=sheet: s.property("opened") and not app.bg.busy)
            body = sheet.property("contentItem")
            if kind == "BudgetsSheet":
                QMetaObject.invokeMethod(sheet, "startNew")
                hard = [i for i in texts_and_fields(body) if i.property("placeholderText") == "нет"][-1]
                hard.setProperty("text", "5")  # «После лимита» shows with a limit
            go(body)
            if kind == "ModelsSheet":  # 45.1в: a model of AFO's own Strata - its settings are switches too
                client.llama_extra = [OWN_STRATA]
                app._set_models([*MODELS, {"id": "llama-swap/flash", "model_ref": "flash", "name": "Flash",
                                           "locality": "local", "provider": "llama-swap", "prices": {}}])  # fmt: skip
                app.model_setup.open("llama-swap/flash")
                wait_until(lambda: not app.bg.busy and app.model_setup.launch.get("strata"))
                go(body)
            if kind == "InstallSheet":
                app.install_view.setTab("search")
                click(window, item_named(body, "installMoreFilters"))  # «▸ Ещё фильтры»: a link
                go(body)
                app.install_view.openRepo("test/Tiny-GGUF")
                wait_until(lambda: app.install_view.variants)
                go(body)
                app.install_view.closeRepo()
            QMetaObject.invokeMethod(sheet, "close")
            wait_until(lambda s=sheet: not s.property("visible"))

        assert broken == []
        declared = declared_switches()
        reached = {}
        for file, _, _ in seen:
            reached[file] = reached.get(file, 0) + 1
        for file, _ in UNSHOWN_SWITCHES:
            reached[file] = reached.get(file, 0) + 1
        assert reached == declared
        assert sum(declared.values()) >= 57
    finally:
        quick.close()


def texts_and_fields(root):
    """Every item below `root` that has a `placeholderText` - the fields."""
    out = []
    for child in root.childItems():
        if child.property("placeholderText") is not None:
            out.append(child)
        out += texts_and_fields(child)
    return out


def test_the_card_names_what_always_covers_and_says_the_chat_read_others_text(qapp):
    """0.1.17, the user's words of 2026-11-17: «Название кнопки должно говорить, что именно разрешается» - an edit's
    «всегда» is all edits of the project, a command's all its commands; and a chat that has read a site, a search or
    a letter says so on its cards, since an answer for the chat or the project now holds there too."""
    from PySide6.QtCore import QObject, QPointF

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)

    def settle() -> None:
        for _ in range(10):
            quick.window.grabWindow()
            QApplication.processEvents()

    try:
        app = quick.controller
        client = FakeClient()
        edit = {**APPROVAL, "tool": "edit_file", "rule": "write", "tainted": True}
        command = {**APPROVAL, "id": "ap2", "tool": "run_command", "kind": "command", "rule": "command",
                   "input": {"command": "pytest -q"}, "preview": {"kind": "command", "text": "pytest -q"}}  # fmt: skip
        client.pending = [edit, command]
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.approvals.count == 2)
        opened(app)
        card = quick.window.findChild(QObject, "chatApprovalCard")
        # the window done with its loads and the card in its place (2026-11-27: a click was lost 1 time in 3 - the
        # guess, not seen: the card still moved as the chat came in, and the click landed where its button had been)
        wait_until(lambda: not app.bg.busy and item_named(card, "approveProject") is not None)
        button = item_named(card, "approveProject")
        banner = quick.window.findChild(QObject, "approvalBanner")
        wait_until(lambda: banner.property("opacity") == 1)
        where = None
        for _ in range(50):  # the same place twice running
            settle()
            now = button.mapToScene(QPointF(0, 0)).toTuple()
            if now == where:
                break
            where = now
        said = item_named(card, "approvalReadOthers")
        assert item_named(card, "approveProject").property("text") == "Разрешить все правки файлов в «LocalChat»"
        assert said.property("visible") and said.property("text").startswith("Этот чат читал чужой текст")
        click(quick.window, item_named(card, "approveProject"))
        wait_until(lambda: not app.bg.busy and app.approvals.count == 1)
        settle()
        assert item_named(card, "approveProject").property("text") == "Разрешить все команды в «LocalChat»"
        assert not item_named(card, "approvalReadOthers").property("visible")  # this request says nothing of it
        assert quick.warnings == []
    finally:
        quick.close()


def test_what_trusted_did_not_do_is_listed_under_the_shield_with_allow(qapp):
    """0.1.17 step 7, as Claude Code's «Recently blocked»: what the rules of «Доверенный» refused unasked is listed
    under the shield - the shield shows for it with nobody waiting; «Разрешить» lets the model's next same try
    through once and the row says so; the hub's own data has no button; a new refusal comes into the list by its
    event, and one gone through says it was done by the person's word."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)

    def settle() -> None:
        for _ in range(10):
            quick.window.grabWindow()
            QApplication.processEvents()

    def refusal(rid: str, command: str, **more) -> dict:
        return {"id": rid, "created_at": "2026-11-18T01:02:03.000Z", "conversation_id": "c1", "project_id": "p1",
                "client": None, "tool": "run_command", "kind": "command", "destructive": True, "status": "denied",
                "decided_by": "rules", "input": {"command": command}, "pass": None, "never": False, **more}  # fmt: skip

    try:
        app = quick.controller
        client = FakeClient()
        client.pending = []
        client.blocked_list = [refusal("r1", "git push origin main"),
                               refusal("r0", "Get-Content app.token", never=True)]  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy and app.approvals.blockedCount == 1)
        settle()
        shield = quick.window.findChild(QObject, "approvalsButton")
        assert shield.property("visible") and app.approvals.count == 0  # nobody waits: the shield is for the refusal
        listed = quick.window.findChild(QObject, "approvalsList")
        QMetaObject.invokeMethod(listed, "open")
        wait_until(lambda: listed.property("opened") and item_named(listed.property("contentItem"), "blocked_r1"))
        settle()
        row = item_named(listed.property("contentItem"), "blocked_r1")
        never = item_named(listed.property("contentItem"), "blocked_r0")
        assert item_saying(row, "git push origin main") is not None
        assert item_named(row, "allowBlocked").property("visible")
        assert not item_named(never, "allowBlocked").property("visible")  # the hub's own data: nobody lets it
        assert "Данные самой AFO" in item_named(never, "blockedState").property("text")

        click(quick.window, item_named(row, "allowBlocked"))
        wait_until(lambda: not app.bg.busy and getattr(client, "passed", []) == ["r1"])
        settle()
        row = item_named(listed.property("contentItem"), "blocked_r1")
        assert not item_named(row, "allowBlocked").property("visible")
        assert "Разрешено на один раз" in item_named(row, "blockedState").property("text")
        assert app.flashText.startswith("Разрешено на один раз") and app.approvals.blockedCount == 0

        # the model tried again and it went: the row says by whose word; its next risky one is a new row on top
        gone = {**refusal("r1", "git push origin main"), "pass": "used"}
        app.on_event({"type": "approval.decided", "payload": {"approval": gone}})
        app.on_event({"type": "approval.decided", "payload": {"approval": refusal("r2", "git reset --hard")}})
        settle()
        rows = [r["id"] for r in app.approvals.blocked]
        assert rows == ["r2", "r1", "r0"] and app.approvals.blockedCount == 1
        row = item_named(listed.property("contentItem"), "blocked_r1")
        assert "Выполнено по вашему разрешению" in item_named(row, "blockedState").property("text")
        assert app.flashText.startswith("«Доверенный» не стал выполнять действие")
        assert quick.warnings == []
    finally:
        quick.close()


def test_turning_trusted_on_says_once_what_the_model_may_do(qapp):
    """0.1.17, the user's word of 2026-11-17: «при включении режима один раз словами: „Модель сможет менять файлы и
    запускать команды в проекте без вопросов. Команды могут затронуть и остальной компьютер“». «Отмена» leaves the
    chat's rights as they were; «Включить» saves the mode; switching to another mode asks nothing."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)

    def settle() -> None:
        for _ in range(10):
            quick.window.grabWindow()
            QApplication.processEvents()

    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        dialog = quick.window.findChild(QObject, "confirmDialog")
        saved = lambda: [e for e in client.log if e[0] == "context"]  # noqa: E731
        app.setChatMode("trusted")  # what the chip's menu and the sheet's switch call
        settle()
        assert dialog.property("visible") and saved() == [] and app.contextSettings["mode"] == "ask"
        assert app.question == {"title": "Включить «Доверенный»?",
                                "text": "Модель сможет менять файлы и запускать команды в проекте без вопросов. "
                                        "Команды могут затронуть и остальной компьютер.",
                                "confirm": "Включить", "other": ""}  # fmt: skip
        click(quick.window, item_saying(dialog.property("contentItem"), "Отмена").parentItem())
        wait_until(lambda: not dialog.property("visible"))
        assert saved() == [] and app.chatModeName == "Спрашивать"
        app.setChatMode("trusted")
        settle()
        click(quick.window, item_saying(dialog.property("contentItem"), "Включить").parentItem())
        wait_until(lambda: not app.bg.busy and saved() == [("context", "c1", {"mode": "trusted"})])
        assert app.chatModeName == "Доверенный" and not dialog.property("visible")
        app.setChatMode("trusted")  # on already: nothing to say
        app.setChatMode("ask")  # back: nothing to say either
        wait_until(lambda: not app.bg.busy and app.chatModeName == "Спрашивать")
        assert app.question == {} and quick.warnings == []
    finally:
        quick.close()


FILM_SCENES = [
    {"n": 1, "mode": "picture", "words": "Лампа на столе", "prompt": "a brass lamp on a desk", "frames": 97},
    {"n": 2, "mode": "continue", "words": "Лампа загорается", "prompt": "the lamp lights up", "frames": 121},
    {"n": 3, "mode": "frames", "words": "Камера возвращается", "prompt": "the camera pulls back", "frames": 73},
    {"n": 4, "mode": "continue", "words": "Финал", "prompt": "the lamp glows, static shot", "frames": 73},
]


def film_scenes(*statuses, **more):
    """A film's scenes as the hub gives them: each with its status; `more` - a scene's own fields by its number."""
    blank = {"seed": None, "job_id": None, "error": "", "clip": "", "took": None}
    return [{**scene, **blank, "status": status, **more.get(f"s{scene['n']}", {})}
            for scene, status in zip(FILM_SCENES, statuses, strict=True)]  # fmt: skip


def test_the_director_in_the_studio_makes_a_film_by_clicks(qapp, tmp_path):
    """50.9: with a video model the Studio has «Вручную | Режиссёр». «Режиссёр»: the product's photo, the idea, the
    length, the shape - «Собрать сценарий» begins the film in the hub and asks the director; the scenes come as cards
    (how each begins, its length, what happens); «Снять всё» films them - the status says the scene, its step and
    how long is left -, «Стоп» stops; a scene filmed shows its clip in the player; «Собрать ролик» joins them, cut
    to cut or «Плавно»; «Переснять» films one scene anew; «Изменить» opens the scene's sheet and saves what has
    changed; «Переписать сценарий» asks first when scenes are filmed. Real QML, mouse clicks, no screen."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX-2.5", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text", "picture", "frames"],
                                 "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        for program in client.program_list:
            program["fresh"] = False  # the question about a new program would cover the Studio's top
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        films = app.film_view
        app.visual_view.open("")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and films.available)
        window = quick.window
        studio = window.findChild(QObject, "studioView")
        window.grabWindow()
        director = item_named(studio, "directorView")
        assert not director.property("visible") and item_named(studio, "visualDraw").property("visible")
        click(window, item_saying(item_named(studio, "studioKind"), "Режиссёр"))
        wait_until(lambda: not app.bg.busy)
        assert films.kind == "director" and director.property("visible")
        assert not item_named(studio, "visualDraw").property("visible")  # «Вручную» is hidden

        write = item_named(director, "filmWrite")
        assert write.property("text") == "Собрать сценарий" and not write.property("enabled")  # no idea yet
        item_named(director, "filmIdea").setProperty("text", "Ролик о латунной лампе")
        click(window, item_saying(item_named(director, "filmLength"), "30 с"))
        click(window, item_saying(item_named(director, "filmShape"), "Высокая"))
        (tmp_path / "lamp.png").write_bytes(PICTURE)
        films.choosePhoto(QUrl.fromLocalFile(str(tmp_path / "lamp.png")).toString())  # the file dialog's answer
        wait_until(lambda: not app.bg.busy and films.hasPhoto)  # (Б12) made a PNG off the window's thread
        window.grabWindow()
        # «Стабилизация» 2026-11-27 («нет выбора роли»): no role «Режиссёр» - the button waits for a model, and the
        # tab itself has the choice
        assert item_named(director, "filmPhotoShown").property("visible") and not write.property("enabled")
        chip = item_named(director, "filmDirector")
        assert chip.property("text") == "модель не выбрана"
        assert item_named(director, "filmDirectorNote").property("text").startswith("Выберите модель, которая напишет")
        click(window, chip)
        menu = window.findChild(QObject, "filmDirectorMenu")
        wait_until(lambda: menu.property("opened"))
        assert [i["name"] for i in films.directorItems] == ["Как в «Ролях»: не выбрана", "Claude Opus 5.5", "Coder"]
        click(window, item_saying(menu.property("contentItem"), "Coder"))
        wait_until(lambda: not menu.property("visible"))
        assert chip.property("text") == "Coder" and write.property("enabled")
        assert item_named(director, "filmDirectorNote").property("text").startswith("Модели уходят идея и фото товара.")
        click(window, write)
        wait_until(lambda: not app.bg.busy and [c[0] for c in client.film_calls] == ["new", "write"])
        spec = client.film_calls[0][1]
        assert (spec["idea"], spec["seconds"], spec["shape"]) == ("Ролик о латунной лампе", 30, "tall")
        assert spec["director"] == "llama-swap/coder"
        assert QImage.fromData(base64.b64decode(spec["photo_png"]), "PNG").size() == QSize(32, 32)
        film_id = client.films_list[0]["id"]
        media = app.paths.media / "2026-11"
        media.mkdir(parents=True, exist_ok=True)
        (media / f"film-{film_id}-photo.png").write_bytes(PICTURE)  # the hub keeps the photo there
        assert films.statusText == "режиссёр пишет сценарий…" and write.property("text") == "Стоп"
        assert films.hasPhoto and films.photoSource.endswith(f"film-{film_id}-photo.png")
        click(window, write)  # «Стоп»: the director is let go
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("stop", film_id))

        def hub_says(**fields):
            client.films_list[0] = {**client.films_list[0], **fields}
            app.on_event({"type": "film.changed", "payload": {"film": client.films_list[0]}})
            window.grabWindow()

        hub_says(status="ready", scenes=film_scenes("new", "new", "new", "new"))
        assert [(c["n"], c["title"], c["statusText"]) for c in films.scenes] == [
            (1, "1 · по фото · 4 с", "не снята"), (2, "2 · продолжение · 5 с", "не снята"),
            (3, "3 · к фото · 3 с", "не снята"), (4, "4 · продолжение · 3 с", "не снята")]  # fmt: skip
        assert item_named(director, "filmCard_3") is not None and write.property("text") == "Переписать сценарий"
        shoot = item_named(director, "filmShootAll")
        assert shoot.property("text") == "Снять всё" and not item_named(director, "filmJoin").property("enabled")
        click(window, shoot)
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("shoot", film_id, None))

        hub_says(status="filming", scenes=film_scenes("filming", "new", "new", "new", s1={"job_id": "j1"}))
        assert films.statusText == "снимаю сцену 1 из 4" and shoot.property("text") == "Стоп"
        app.on_event({"type": "visual.progress", "payload": {"id": "j1", "step": 2, "steps": 8, "preview": ""}})
        assert films.statusText == "снимаю сцену 1 из 4: шаг 2 из 8" and films.percent == 6.2
        for job in ("j1", "j2", "j3", "j4"):
            (media / f"{job}.webp").write_bytes(animated_clip(COLOURS))
            (media / f"{job}.mp4").write_bytes(mjpeg_mp4(COLOURS))
        # scene 1 took 80 s for its 97 frames; scene 2 is half done: 60 of its frames and 146 more are left - 170 s
        hub_says(scenes=film_scenes("done", "filming", "new", "new", s2={"job_id": "j2"},
                                    s1={"job_id": "j1", "clip": "2026-11/j1.webp", "took": 80.0}))  # fmt: skip
        app.on_event({"type": "visual.progress", "payload": {"id": "j2", "step": 4, "steps": 8, "preview": ""}})
        assert films.statusText == "снимаю сцену 2 из 4: шаг 4 из 8 · ещё ≈ 3 мин"
        assert films.scenes[0]["statusText"] == "снята за 1 мин" and films.scenes[0]["thumb"].endswith("j1.webp")
        assert films.shownScene == 1 and films.playSource.endswith("j1.mp4")  # the scene just filmed plays
        click(window, shoot)  # «Стоп»
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("stop", film_id))

        done = {f"s{n}": {"job_id": f"j{n}", "clip": f"2026-11/j{n}.webp", "took": 60.0} for n in (1, 2, 3, 4)}
        hub_says(status="ready", scenes=film_scenes("done", "done", "done", "done", **done))
        assert films.statusText == "все сцены сняты — соберите ролик" and shoot.property("text") == "Продолжить"
        assert not shoot.property("enabled")  # nothing left to film
        click(window, item_named(director, "filmShow_3"))  # a card's frame: that scene's clip
        assert films.shownScene == 3 and films.playSource.endswith("j3.mp4")
        join = item_named(director, "filmJoin")
        assert join.property("enabled") and join.property("text") == "Собрать ролик"
        click(window, item_saying(item_named(director, "filmJoint"), "Плавно"))
        click(window, join)
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("join", film_id, 0.5))
        assert films.statusText == "склеиваю ролик…"
        (media / f"film-{film_id}-abc123.mp4").write_bytes(mjpeg_mp4(COLOURS))
        hub_says(status="ready", file=f"2026-11/film-{film_id}-abc123.mp4", fade=0.5)
        assert films.joined and films.shownScene == 0 and films.playSource.endswith(f"film-{film_id}-abc123.mp4")
        assert films.statusText == "ролик готов: 13,5 с" and join.property("text") == "Собрать заново"
        assert item_named(director, "filmSave").property("visible")
        films.saveAs(str(tmp_path / "lamp"))  # the save dialog's answer
        wait_until(lambda: not app.bg.busy and app.flashText.startswith("Сохранено: "))  # (Б12) copied off the thread
        assert (tmp_path / "lamp.mp4").read_bytes() == mjpeg_mp4(COLOURS)

        click(window, item_named(director, "filmShoot_2"))  # «Переснять»
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("shoot", film_id, 2))
        hub_says(status="ready")
        click(window, item_named(director, "filmEdit_3"))  # «Изменить»
        sheet = window.findChild(QObject, "sceneSheet")
        wait_until(lambda: sheet.property("opened"))
        words, prompt = window.findChild(QObject, "sceneWords"), window.findChild(QObject, "scenePrompt")
        assert (words.property("text"), prompt.property("text")) == ("Камера возвращается", "the camera pulls back")
        assert [m["id"] for m in films.sceneModes(3)] == ["picture", "continue", "frames", "text"]
        assert [m["id"] for m in films.sceneModes(1)] == ["picture", "text"]  # the first goes on from nothing
        words.setProperty("text", "Камера отъезжает к лампе")
        click(window, item_saying(window.findChild(QObject, "sceneLength"), "5 с"))
        click(window, window.findChild(QObject, "sceneSave"))
        wait_until(lambda: not app.bg.busy and client.film_calls[-1][0] == "scene")
        assert client.film_calls[-1] == ("scene", film_id, 3, {"words": "Камера отъезжает к лампе", "seconds": 5.0})
        wait_until(lambda: not sheet.property("opened"))

        click(window, write)  # scenes are filmed: asked first
        assert app.question["title"] == "Переписать сценарий?"
        app.answer(False)
        assert client.film_calls[-1][0] == "scene"
        click(window, write)
        app.answer(True)
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("write", film_id))
        assert [c[0] for c in client.film_calls][-2:] == ["scene", "write"]  # nothing of the film's own has changed
        hub_says(status="ready", error="сценарий не получился: модель не ответила за 180 с")
        assert films.failed and "не получился" in films.statusText

        click(window, item_saying(item_named(studio, "studioKind"), "Вручную"))
        assert films.kind == "manual" and item_named(studio, "visualDraw").property("visible")
        assert not director.property("visible")
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_directors_film_has_a_sound_switch_and_a_scenes_sound_is_changed_by_hand(qapp):
    """52.6: a film whose video model films with sound - «Со звуком», the film's own switch, told to the hub at the
    click; a scene's sheet shows what is heard in it and saves it changed. A film whose model films no sound has
    neither. Real QML, mouse clicks, no screen."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX-2.3", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text", "picture", "frames"], "sound": True,
                                 "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        client.films_list = [{"id": "f1", "idea": "Гроза над городом", "seconds": 15, "shape": "wide", "photo": "",
                              "director": "", "model_id": "", "status": "ready", "error": "", "file": "", "fade": 0.0,
                              "tokens": 0, "cost_usd": 0.0, "checks": True, "checking": 0, "sound": True,
                              "scenes": film_scenes("new", "new", "new", "new",
                                                    s1={"sound_words": "heavy rain"})}]  # fmt: skip
        for program in client.program_list:
            program["fresh"] = False  # the question about a new program would cover the Studio's top
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        films = app.film_view
        app.visual_view.open("")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and films.available)
        window = quick.window
        studio = window.findChild(QObject, "studioView")
        window.grabWindow()
        click(window, item_saying(item_named(studio, "studioKind"), "Режиссёр"))
        wait_until(lambda: not app.bg.busy and films.hasFilm)
        director = item_named(studio, "directorView")
        switch = item_named(director, "filmSound")
        window.grabWindow()
        assert films.canSound and films.sound and switch.property("visible") and switch.property("checked")
        click(window, switch)
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("update", "f1", {"sound": False}))
        assert not films.sound and not switch.property("checked")
        click(window, switch)
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("update", "f1", {"sound": True}))
        assert films.sound and switch.property("checked")

        click(window, item_named(director, "filmEdit_1"))  # «Изменить»
        sheet = window.findChild(QObject, "sceneSheet")
        wait_until(lambda: sheet.property("opened"))
        heard = window.findChild(QObject, "sceneSound")
        assert heard.property("visible") and heard.property("text") == "heavy rain"
        heard.setProperty("text", "distant thunder")
        click(window, window.findChild(QObject, "sceneSave"))
        wait_until(lambda: not app.bg.busy and client.film_calls[-1][0] == "scene")
        assert client.film_calls[-1] == ("scene", "f1", 1, {"sound_words": "distant thunder"})
        wait_until(lambda: not sheet.property("opened"))

        client.visual_videos[0]["sound"] = False  # a model that films no sound: neither the switch nor the field
        app.visual_view.load()
        wait_until(lambda: not app.bg.busy and not films.canSound)
        window.grabWindow()
        assert not switch.property("visible")
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_directors_film_gets_a_narrator_music_and_the_parts_of_sound_by_clicks(qapp, tmp_path):
    """53.6: «Звук фильма…» - the sheet of the film's added sound. A part of the engine of sound is fetched by a
    click - how far it is, «Стоп», and once it is here, that it is; with «Звуки сцен» a film of a silent video model
    has «Со звуком» too. The narrator's voice from the menu, the music - by its description (kept when the sheet
    closes) or the user's own file - go to the hub at once; a scene's sheet has the narrator's line and (57.4)
    «Говорит в кадре» - a click, «Сохранить»: sent, the scene's card says it; a film being joined with added sound
    says so - and that the lips are made - and has «Стоп». A film not begun keeps all of it for «Собрать
    сценарий». Real QML, mouse clicks, no screen."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.visual_videos = [{"model_id": "wan", "name": "Wan2.2", "tier": "video", "size": 832, "steps": 8,
                                 "cfg": 1.0, "modes": ["text", "picture", "frames"],
                                 "clip": {"fps": 24, "step": 8}}]  # films no sound  # fmt: skip
        client.films_list = [{"id": "f1", "idea": "Лампа на столе", "seconds": 15, "shape": "wide", "photo": "",
                              "director": "", "model_id": "", "status": "ready", "error": "", "file": "", "fade": 0.0,
                              "tokens": 0, "cost_usd": 0.0, "checks": True, "checking": 0, "sound": True,
                              "voice": "", "music": "", "music_words": "", "music_file": "",
                              "scenes": film_scenes("done", "done", "done", "done",
                                                    s1={"say": "Тёплый свет для дома"},
                                                    s2={"say": "Включите — и светло"})}]  # fmt: skip
        client.model_saved[""] = [{"roles": {"director": "llama-swap/coder"}}]  # who writes a new film's script
        for program in client.program_list:
            program["fresh"] = False  # the question about a new program would cover the Studio's top
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        films = app.film_view
        app.visual_view.open("")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and films.available)
        window = quick.window
        studio = window.findChild(QObject, "studioView")
        window.grabWindow()
        click(window, item_saying(item_named(studio, "studioKind"), "Режиссёр"))
        wait_until(lambda: not app.bg.busy and films.hasFilm and len(films.soundParts) == 4)
        director = item_named(studio, "directorView")
        window.grabWindow()

        def named(name):
            return window.findChild(QObject, name) or item_named(window.contentItem(), name)

        def hub_sound(engine=None, **parts):
            """The hub's `sound.changed`: the parts as they are now."""
            for part in client.sound_state["parts"]:
                part.update(parts.get(part["id"], {}))
            if engine is not None:
                client.sound_state["engine"]["ready"] = engine
            app.on_event({"type": "sound.changed", "payload": client.sound()})
            window.grabWindow()

        switch, summary = item_named(director, "filmSound"), item_named(director, "filmAddedText")
        assert not films.canSound and not switch.property("visible")  # a silent model, no «Звуки сцен» yet
        assert summary.property("text") == "без диктора · без музыки" and not films.addsSound

        click(window, item_named(director, "filmAdded"))  # «Звук фильма…»
        sheet = window.findChild(QObject, "soundSheet")
        wait_until(lambda: sheet.property("opened"))
        window.grabWindow()
        get = named("soundGet_voice")
        assert get.property("visible") and get.property("text") == "Скачать 2,8 ГБ"
        assert named("soundNote_voice").property("text") == "не установлено · 2,8 ГБ"
        click(window, get)
        wait_until(lambda: not app.bg.busy and client.sound_calls == [("install", "voice")])
        window.grabWindow()
        assert named("soundNote_voice").property("text") == "скачивается…"
        assert named("soundStop_voice").property("visible") and not named("soundGet_voice").property("visible")
        hub_sound(voice={"got": 1408527600})
        assert named("soundNote_voice").property("text") == "скачивается: 50% · 1,4 ГБ из 2,8 ГБ"
        hub_sound(voice={"got": 1408527600, "speed": 20_000_000})  # its speed and time left (2026-11-27)
        note = named("soundNote_voice").property("text")
        assert note == "скачивается: 50% · 1,4 ГБ из 2,8 ГБ · 20,0 МБ/с · ещё ≈ 1 мин"
        loads = [(p["name"], p["where"], p["percent"]) for p in app.install_view.partLoads]
        assert loads == [(films.soundParts[0]["name"], "Звук фильма", 50)]  # and in «Установки», its sheet closed
        click(window, named("soundStop_voice"))
        wait_until(lambda: not app.bg.busy and client.sound_calls[-1] == ("stop", "voice"))
        hub_sound(voice={"state": "missing", "got": 0, "error": "файл повреждён — скачайте ещё раз"})
        assert named("soundNote_voice").property("text") == "файл повреждён — скачайте ещё раз"
        hub_sound(engine=True, voice={"state": "ready", "error": ""}, effects={"state": "ready"})
        assert named("soundNote_voice").property("text") == "установлено · 2,8 ГБ"
        assert named("soundRemove_voice").property("visible") and not named("soundGet_voice").property("visible")
        # «Звуки сцен» is here: the film of a silent model has «Со звуком», its scenes' sound is made at the join
        assert films.canSound and switch.property("visible") and films.addsSound
        assert "без звука" in films.soundNote

        click(window, named("filmVoice"))  # the narrator
        wait_until(lambda: named("menuItem_serena") is not None)
        click(window, named("menuItem_serena"))
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("update", "f1", {"voice": "serena"}))
        assert films.voice == "serena" and named("filmVoice").property("text") == "Серена — женский"
        voices = window.findChild(QObject, "voiceMenu")
        wait_until(lambda: not voices.property("visible"))  # closed: the next press is not the one that closes it

        words = named("filmMusicWords")
        assert not words.property("visible")
        click(window, item_saying(named("filmMusic"), "По описанию"))
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("update", "f1", {"music": "made"}))
        window.grabWindow()
        assert words.property("visible")
        words.setProperty("text", "calm warm piano")
        click(window, named("soundDone"))  # «Готово»: the description is kept
        wait_until(lambda: not sheet.property("opened") and not app.bg.busy)
        assert client.film_calls[-1] == ("update", "f1", {"music_words": "calm warm piano"})
        assert summary.property("text") == "диктор: Серена — женский · музыка по описанию"

        click(window, item_named(director, "filmAdded"))  # the user's own music
        wait_until(lambda: sheet.property("opened"))
        assert words.property("text") == "calm warm piano"
        (tmp_path / "song.mp3").write_bytes(b"ID3")
        films.chooseMusic(QUrl.fromLocalFile(str(tmp_path / "song.mp3")).toString())  # the file dialog's answer
        wait_until(lambda: not app.bg.busy and client.film_calls[-1][0] == "update")
        assert client.film_calls[-1] == ("update", "f1", {"music_path": str(tmp_path / "song.mp3")})
        window.grabWindow()
        assert films.music == "file" and films.hasMusicFile and named("filmMusicFile").property("visible")
        click(window, item_saying(named("filmMusic"), "Нет"))
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("update", "f1", {"music": ""}))
        click(window, item_saying(named("filmMusic"), "Свой файл"))  # the file is kept: no dialog
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("update", "f1", {"music": "file"}))
        calls = len(client.film_calls)
        click(window, named("soundDone"))
        wait_until(lambda: not sheet.property("opened") and not app.bg.busy)
        assert len(client.film_calls) == calls  # nothing typed: nothing sent
        assert summary.property("text") == "диктор: Серена — женский · своя музыка"

        click(window, item_named(director, "filmEdit_1"))  # a scene's sheet: the narrator's line
        scene = window.findChild(QObject, "sceneSheet")
        wait_until(lambda: scene.property("opened"))
        line = window.findChild(QObject, "sceneSay")
        assert line.property("visible") and line.property("text") == "Тёплый свет для дома"
        line.setProperty("text", "Свет, который остаётся с вами")
        click(window, window.findChild(QObject, "sceneSave"))
        wait_until(lambda: not app.bg.busy and client.film_calls[-1][0] == "scene")
        assert client.film_calls[-1] == ("scene", "f1", 1, {"say": "Свет, который остаётся с вами"})
        wait_until(lambda: not scene.property("opened"))

        title = films.scenes[1]["title"]  # (57.4) «Говорит в кадре»: the line said by the person in the frame
        click(window, item_named(director, "filmEdit_2"))
        wait_until(lambda: scene.property("opened"))
        window.grabWindow()
        speaks = window.findChild(QObject, "sceneSpeaks")
        assert speaks.property("visible") and not speaks.property("checked")
        assert item_saying(scene.property("contentItem"), "Диктор: что говорит за кадром") is not None
        click(window, speaks)
        window.grabWindow()
        assert speaks.property("checked")
        assert item_saying(scene.property("contentItem"), "Реплика: что говорит человек в кадре") is not None
        click(window, window.findChild(QObject, "sceneSave"))
        wait_until(lambda: not app.bg.busy and client.film_calls[-1][0] == "scene")
        assert client.film_calls[-1] == ("scene", "f1", 2, {"speaks": True})
        wait_until(lambda: not scene.property("opened"))
        assert films.scenes[1]["title"] == f"{title} · говорит в кадре" and films.scenes[1]["speaks"]
        assert films.scenes[0]["title"].endswith("говорит в кадре") is False
        click(window, item_named(director, "filmEdit_2"))  # opened again: it says so; unchanged - nothing sent
        wait_until(lambda: scene.property("opened"))
        assert speaks.property("checked")
        calls = len(client.film_calls)
        click(window, window.findChild(QObject, "sceneSave"))
        wait_until(lambda: not scene.property("opened") and not app.bg.busy)
        assert len(client.film_calls) == calls

        join = item_named(director, "filmJoin")  # the film joined with its sound: it says so, and stops
        assert join.property("text") == "Собрать ролик" and join.property("enabled")
        click(window, join)
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("join", "f1", 0.0))
        window.grabWindow()
        assert films.statusText == "делаю звук, губы под голос и склеиваю ролик…"  # (57.4) scene 2 speaks
        assert join.property("text") == "Стоп" and join.property("enabled")
        click(window, join)
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("stop", "f1"))
        window.grabWindow()
        assert join.property("text") == "Собрать ролик"

        films.pick("")  # a film not begun: what is chosen waits for «Собрать сценарий»
        window.grabWindow()
        assert summary.property("text") == "без диктора · без музыки"
        calls = len(client.film_calls)
        click(window, item_named(director, "filmAdded"))
        wait_until(lambda: sheet.property("opened"))
        click(window, named("filmVoice"))
        wait_until(lambda: named("menuItem_ryan") is not None)
        click(window, named("menuItem_ryan"))
        wait_until(lambda: films.voice == "ryan" and not voices.property("visible"))
        films.chooseMusic(str(tmp_path / "song.mp3"))
        click(window, named("soundDone"))
        wait_until(lambda: not sheet.property("opened") and not app.bg.busy)
        assert len(client.film_calls) == calls and films.music == "file"
        assert summary.property("text") == "диктор: Райан — мужской · своя музыка"
        item_named(director, "filmIdea").setProperty("text", "Ролик о чайнике")
        click(window, item_named(director, "filmWrite"))
        wait_until(lambda: not app.bg.busy and client.film_calls[-1][0] == "write")
        new, own = client.film_calls[calls], client.film_calls[calls + 1]
        assert new[0] == "new" and (new[1]["voice"], new[1]["music"], new[1]["music_words"]) == ("ryan", "", "")
        assert own == ("update", client.films_list[0]["id"], {"music_path": str(tmp_path / "song.mp3")})
        assert films.voice == "ryan" and films.music == "file" and films.hasMusicFile
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_films_read_anew_do_not_undo_what_an_event_said(app):
    """The Studio's audit, Б19: the answer of `GET /v1/films` replaced what the window knew of the films, whatever
    had come meanwhile - «пишу сценарий…» again over a script an event had brought, a film begun meanwhile gone from
    the list, a deleted one back. Now a film is taken from the list only if it is not older than what is known of
    it (`updated_at`, as the other answers are taken), and what came while the list was on its way stays."""
    client, films = app.client, app.film_view
    lamp = client.new_film({"idea": "Ролик о латунной лампе", "seconds": 15})["film"]
    lamp |= {"status": "writing", "updated_at": "2026-12-05T10:00:00.000Z"}
    client.films_list.append({**lamp, "id": "f0", "idea": "Старый ролик", "status": "draft",
                              "updated_at": "2026-12-01T10:00:00.000Z"})  # fmt: skip
    films.load()
    wait_until(lambda: not app.bg.busy and films.hasFilm)
    assert films.state == "writing" and [c["id"] for c in films.filmChoices] == ["", "f1", "f0"]

    films.load()  # the Studio shown again; before the answer comes the hub says more
    written = {**lamp, "status": "ready", "scenes": film_scenes("new", "new", "new", "new"),
               "updated_at": "2026-12-05T10:00:05.000Z"}  # fmt: skip
    send(app, "film.changed", {"film": written})  # the script is written
    send(app, "film.changed", {"film": {**lamp, "id": "f9", "idea": "Ролик из другого окна", "status": "draft",
                                        "updated_at": "2026-12-05T10:00:06.000Z"}})  # fmt: skip
    send(app, "film.deleted", {"id": "f0"})
    wait_until(lambda: not app.bg.busy)
    assert films.state == "ready" and films.hasScenes  # on the old code: «writing» again, no scenes
    assert [c["id"] for c in films.filmChoices] == ["", "f9", "f1"]  # on the old code: f9 gone, f0 back

    client.films_list[:] = [{**written, "status": "filming", "updated_at": "2026-12-05T10:01:00.000Z"}]
    films.load()  # nothing came meanwhile: the list is the hub's truth - a later state, and f9 is not there
    wait_until(lambda: not app.bg.busy and films.state == "filming")
    assert [c["id"] for c in films.filmChoices] == ["", "f1"]
    client.films_list.clear()  # the open film deleted while the window was away: a new one on the screen
    films.load()
    wait_until(lambda: not app.bg.busy and not films.hasFilm)
    assert [c["id"] for c in films.filmChoices] == [""]


def test_a_refused_own_music_leaves_the_film_begun_and_open(qapp, tmp_path):
    """The Studio's audit, Б19: «Собрать сценарий» of a film not begun, with the person's own music chosen, begins
    the film in the hub and then gives it the file - and when the hub refused the file (not a sound, too large), the
    film stayed in the hub as a draft while the screen stayed on «Новый ролик»: every next click began one more. Now
    the film begun is opened with the reason said, and the next click is about it. Real QML, clicks."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX-2.5", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text", "picture", "frames"],
                                 "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        for program in client.program_list:
            program["fresh"] = False  # the question about a new program would cover the Studio's top
        update = client.update_film

        def refuses(film_id, fields):
            if fields.get("music_path"):  # as the hub refuses a file that is no sound
                client.film_calls.append(("update", film_id, fields))
                raise HubError("музыка — файл mp3, wav, ogg, flac или m4a", status=422)
            return update(film_id, fields)

        client.update_film = refuses
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        films = app.film_view
        app.visual_view.open("")
        app.openUi("draw")
        window.resize(1400, 900)
        window.show()
        wait_until(lambda: not app.bg.busy and films.available)
        studio = window.findChild(QObject, "studioView")
        window.grabWindow()
        click(window, item_saying(item_named(studio, "studioKind"), "Режиссёр"))
        wait_until(lambda: not app.bg.busy and films.kind == "director")
        director = item_named(studio, "directorView")
        films.setDirector("llama-swap/coder")
        item_named(director, "filmIdea").setProperty("text", "Ролик о чайнике")
        (tmp_path / "song.txt").write_bytes(b"not a sound")
        films.chooseMusic(str(tmp_path / "song.txt"))  # the file dialog's answer: kept for «Собрать сценарий»
        assert films.music == "file" and client.film_calls == []
        write = item_named(director, "filmWrite")
        click(window, write)
        wait_until(lambda: not app.bg.busy and app.flashText != "")
        assert [c[0] for c in client.film_calls] == ["new", "update"] and len(client.films_list) == 1
        assert films.hasFilm and films.filmName == "Ролик о чайнике"  # on the old code: «Новый ролик» still
        assert app.flashText == "Файл музыки не взять: музыка — файл mp3, wav, ogg, flac или m4a"
        assert films.music == "" and [c["id"] for c in films.filmChoices] == ["", "f1"]
        window.grabWindow()
        assert write.property("enabled")
        click(window, write)  # again: the same film, its script asked
        wait_until(lambda: not app.bg.busy and client.film_calls[-1][0] == "write")
        assert client.film_calls[-1] == ("write", "f1") and len(client.films_list) == 1  # the old code: a second film
        assert [c[0] for c in client.film_calls] == ["new", "update", "write"] and quick.warnings == []
    finally:
        quick.close()


def test_the_directors_look_at_the_scenes_is_switched_by_a_click_and_said_in_the_cards(qapp, tmp_path):
    """51.4: «Проверять сцены» - the film's own switch, told to the hub at the click (a film not begun keeps it for
    «Собрать сценарий»), not to be touched while the film is at work. While the director's model looks at a scene
    the status and the scene's card say so; a scene filmed anew says why; a scene that passed says so, with how many
    times it was filmed anew; one whose last take is not good says why, in the error's colour, and the status names
    such scenes. Real QML, mouse clicks, no screen."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX-2.5", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text", "picture", "frames"],
                                 "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        client.films_list = [{"id": "f1", "idea": "Ролик о лампе", "seconds": 15, "shape": "wide", "photo": "",
                              "director": "", "model_id": "", "status": "ready", "error": "", "file": "", "fade": 0.0,
                              "tokens": 0, "cost_usd": 0.0, "checks": True, "checking": 0,
                              "scenes": film_scenes("new", "new", "new", "new")}]  # fmt: skip
        client.model_saved[""] = [{"roles": {"director": "llama-swap/coder"}}]  # who writes a new film's script
        for program in client.program_list:
            program["fresh"] = False  # the question about a new program would cover the Studio's top
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        films = app.film_view
        assert films.directorName == "Coder"  # the role's: «Как в «Ролях»»
        app.visual_view.open("")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and films.available)
        window = quick.window
        studio = window.findChild(QObject, "studioView")
        window.grabWindow()
        click(window, item_saying(item_named(studio, "studioKind"), "Режиссёр"))
        wait_until(lambda: not app.bg.busy and films.hasFilm)
        director = item_named(studio, "directorView")
        switch = item_named(director, "filmChecks")
        window.grabWindow()
        assert films.checks and switch.property("checked") and switch.property("enabled")
        click(window, switch)
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("update", "f1", {"checks": False}))
        assert not films.checks and not switch.property("checked")
        click(window, switch)
        wait_until(lambda: not app.bg.busy and client.film_calls[-1] == ("update", "f1", {"checks": True}))
        assert films.checks and switch.property("checked")

        def hub_says(**fields):
            client.films_list[0] = {**client.films_list[0], **fields}
            app.on_event({"type": "film.changed", "payload": {"film": client.films_list[0]}})
            window.grabWindow()

        media = app.paths.media / "2026-11"
        media.mkdir(parents=True, exist_ok=True)
        for job in ("j1", "j2", "j3", "j4"):
            (media / f"{job}.webp").write_bytes(animated_clip(COLOURS))
            (media / f"{job}.mp4").write_bytes(mjpeg_mp4(COLOURS))
        took = {f"s{n}": {"job_id": f"j{n}", "clip": f"2026-11/j{n}.webp", "took": 80.0} for n in (1, 2, 3, 4)}
        hub_says(status="filming", checking=1, scenes=film_scenes("done", "new", "new", "new", s1=took["s1"]))
        assert films.statusText == "режиссёр смотрит сцену 1 из 4…" and not switch.property("enabled")
        assert films.scenes[0]["statusText"] == "режиссёр смотрит…"
        again = {"job_id": "j1", "tries": 1, "verdict": "reject", "reason": "Лампа стоит, ничего не движется"}
        hub_says(checking=0, scenes=film_scenes("filming", "new", "new", "new", s1=again))
        assert films.statusText == "переснимаю сцену 1 из 4"
        assert films.scenes[0]["statusText"] == "переснимается: Лампа стоит, ничего не движется"
        assert not films.scenes[0]["failed"]

        said = {"s1": {**took["s1"], "tries": 1, "verdict": "ok", "reason": ""},
                "s2": {**took["s2"], "tries": 2, "verdict": "reject", "reason": "товар другого цвета"},
                "s3": {**took["s3"], "tries": 0, "verdict": "ok", "reason": ""},
                "s4": {**took["s4"], "tries": 0, "verdict": "", "reason": ""}}  # fmt: skip
        hub_says(status="ready", scenes=film_scenes("done", "done", "done", "done", **said))
        assert [(c["statusText"], c["failed"]) for c in films.scenes] == [
            ("снята за 1 мин · проверена, пересъёмок: 1", False), ("не прошла проверку: товар другого цвета", True),
            ("снята за 1 мин · проверена", False), ("снята за 1 мин", False)]  # fmt: skip
        assert films.statusText == "все сцены сняты; проверку не прошли: 2 — посмотрите их"
        assert item_saying(item_named(director, "filmCard_2"), "не прошла проверку: товар другого цвета") is not None
        assert switch.property("enabled") and item_named(director, "filmJoin").property("enabled")

        films.pick("")  # a new film: the switch is its own, kept until «Собрать сценарий»
        window.grabWindow()
        assert films.checks and switch.property("checked")
        calls = len(client.film_calls)
        click(window, switch)
        wait_until(lambda: not films.checks)
        assert len(client.film_calls) == calls and not switch.property("checked")  # no film to tell yet
        item_named(director, "filmIdea").setProperty("text", "Ролик о чайнике")
        click(window, item_named(director, "filmWrite"))
        wait_until(lambda: not app.bg.busy and [c[0] for c in client.film_calls[calls:]] == ["new", "write"])
        assert client.film_calls[calls][1]["checks"] is False and not films.checks
        hub_says(status="draft")  # the director did not answer: the new film is at rest
        films.pick("f1")  # the film before: its own again
        window.grabWindow()
        assert films.checks and switch.property("checked")
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_scenes_card_says_what_sounds_in_it_and_the_listener_is_fetched_as_a_part_of_sound(qapp, tmp_path):
    """53.15: what the hub's listener heard in a scene's sound is a line of the scene's card - «Слышно: …»: the
    sound the video model filmed; one that is not right - in the error's colour, with why, and the hint says it
    will be made anew when the film is joined; a sound made in place of the scene's own says «звук заменён», the
    hint - what the video model had filmed. With such a line the cards are a line taller, their buttons lower; a
    film nothing was heard of has its cards as before. The listener is the fourth part in «Звук фильма…», fetched
    by a click. Real QML, mouse clicks, no screen."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX-2.3", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text", "picture", "frames"], "sound": True,
                                 "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        media = app.paths.media / "2026-11"
        media.mkdir(parents=True, exist_ok=True)
        for job in ("j1", "j2", "j3", "j4"):
            (media / f"{job}.webp").write_bytes(animated_clip(COLOURS))
            (media / f"{job}.mp4").write_bytes(mjpeg_mp4(COLOURS))
        took = {f"s{n}": {"job_id": f"j{n}", "clip": f"2026-11/j{n}.webp", "took": 80.0} for n in (1, 2, 3, 4)}
        dull = "глухо, как из старого динамика: нет верхних частот"
        heard = {"s1": {"own": {"job": "j1", "heard": "шум дождя", "bad": "", "mark": 5}},
                 "s2": {"own": {"job": "j2", "heard": "музыка", "bad": "просили шаги, а слышна музыка", "mark": 0}},
                 "s3": {"own": {"job": "j3", "heard": "дождь", "bad": dull, "mark": 4, "replaced": True},
                        "made": {"file": "film-f1-fx-0123456789.wav", "heard": "дождь по крыше", "bad": "", "mark": 5,
                                 "takes": 2}},
                 "s4": {}}  # fmt: skip
        scenes = film_scenes("done", "done", "done", "done", **{k: {**took[k], "heard": heard[k]} for k in took})
        client.films_list = [{"id": "f1", "idea": "Ночной город под дождём", "seconds": 15, "shape": "wide",
                              "photo": "", "director": "", "model_id": "", "status": "ready", "error": "", "file": "",
                              "fade": 0.0, "tokens": 0, "cost_usd": 0.0, "checks": False, "checking": 0, "sound": True,
                              "voice": "", "music": "", "music_words": "", "music_file": "",
                              "scenes": scenes}]  # fmt: skip
        for program in client.program_list:
            program["fresh"] = False  # the question about a new program would cover the Studio's top
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        films = app.film_view
        app.visual_view.open("")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and films.available)
        window = quick.window
        studio = window.findChild(QObject, "studioView")
        window.grabWindow()
        click(window, item_saying(item_named(studio, "studioKind"), "Режиссёр"))
        wait_until(lambda: not app.bg.busy and films.hasFilm and len(films.soundParts) == 4)
        director = item_named(studio, "directorView")
        window.grabWindow()

        def named(name):
            return window.findChild(QObject, name) or item_named(window.contentItem(), name)

        assert [(c["heard"], c["heardBad"]) for c in films.scenes] == [
            ("Слышно: шум дождя", False), ("Слышно: музыка — не то: просили шаги, а слышна музыка", True),
            ("Слышно: дождь по крыше · звук заменён", False), ("", False)]  # fmt: skip
        assert "При сборке ролика звук сцены будет сделан заново" in films.scenes[1]["heardHint"]
        assert f"Модель видео сняла: дождь — {dull}" in films.scenes[2]["heardHint"]
        assert films.anyHeard
        lines = [item_named(director, f"filmHeard_{n}") for n in (1, 2, 3)]
        assert [line.property("visible") for line in lines] == [True, True, True]
        assert lines[1].property("text") == "Слышно: музыка — не то: просили шаги, а слышна музыка"
        assert lines[1].property("color") != lines[0].property("color")  # the error's colour
        card, edit = item_named(director, "filmCard_2"), item_named(director, "filmEdit_2")
        assert card.property("height") == 220 and edit.parentItem().property("y") == 184
        assert lines[1].property("y") + lines[1].property("height") <= edit.parentItem().property("y")

        # the made sound came out no better: the scene keeps its own, and the hint says so
        heard["s2"]["own"]["replaced"] = False
        client.films_list[0] = {**client.films_list[0], "scenes": film_scenes(
            "done", "done", "done", "done", **{k: {**took[k], "heard": heard[k]} for k in took})}  # fmt: skip
        app.on_event({"type": "film.changed", "payload": {"film": client.films_list[0]}})
        window.grabWindow()
        assert films.scenes[1]["heard"] == "Слышно: музыка — не то: просили шаги, а слышна музыка"
        assert "оставлен звук модели видео" in films.scenes[1]["heardHint"]

        # nothing heard - no listener: the cards as before the step
        client.films_list[0] = {**client.films_list[0], "scenes": film_scenes("done", "done", "done", "done", **took)}
        app.on_event({"type": "film.changed", "payload": {"film": client.films_list[0]}})
        window.grabWindow()
        assert not films.anyHeard and [c["heard"] for c in films.scenes] == [""] * 4
        card, edit = item_named(director, "filmCard_2"), item_named(director, "filmEdit_2")
        assert card.property("height") == 204 and edit.parentItem().property("y") == 168
        assert not item_named(director, "filmHeard_1").property("visible")

        click(window, item_named(director, "filmAdded"))  # «Звук фильма…»: the listener is its fourth part
        sheet = window.findChild(QObject, "soundSheet")
        wait_until(lambda: sheet.property("opened"))
        window.grabWindow()
        get = named("soundGet_listener")
        assert get is not None and get.property("visible")
        assert named("soundPart_listener") is not None
        assert named("soundNote_listener").property("text").startswith("не установлено")
        click(window, get)
        wait_until(lambda: not app.bg.busy and client.sound_calls == [("install", "listener")])
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_video_is_improved_from_the_studio_and_a_film_by_clicks(qapp):
    """54.6: «Улучшить…» under a video of the Studio's and under a joined film - the sheet: the size, the motion, the
    parts they take (one fetched by a click - how far, then here; one that does not work here says why), «Улучшить»
    only once all of it is here. The job goes into the Studio's queue - «улучшаю: N%», ✕; done, it is a video of
    its own: its poster in the lists, its MP4 plays, saved as MP4 only, what was done to it said. A film's improved
    video is listed under the film - how far, ✕, «Открыть в «Студии»». Real QML, mouse clicks, no screen. A part's
    download says its speed and time left, in «Установки» too («Стабилизация» 2026-11-27)."""
    from pathlib import Path

    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp
    from hub import ffmpeg

    program = Path(shutil.which("ffmpeg"))
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text"], "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        client.visual_models = lambda: {"models": [], "default": "", "videos": client.visual_videos}
        month = app.paths.media / "2026-11"
        month.mkdir(parents=True, exist_ok=True)
        quiet = month / "q1.webp"
        quiet.write_bytes(animated_clip(COLOURS[:4]))
        ffmpeg.to_mp4(program, quiet, quiet.with_suffix(".mp4"))

        def improved(name):  # an MP4 with its poster beside, as the hub leaves an improved video
            shutil.copyfile(quiet.with_suffix(".mp4"), month / name)
            ffmpeg.poster(program, month / name, (month / name).with_suffix(".jpg"))

        improved("film-f1-joined.mp4")
        client.films_list = [{"id": "f1", "idea": "Лампа на столе", "seconds": 15, "shape": "wide", "photo": "",
                              "director": "", "model_id": "", "status": "ready", "error": "",
                              "file": "2026-11/film-f1-joined.mp4", "fade": 0.0, "tokens": 0, "cost_usd": 0.0,
                              "checks": False, "checking": 0, "sound": False, "voice": "", "music": "",
                              "music_words": "", "music_file": "", "improved": [],
                              "scenes": film_scenes("done", "done", "done", "done")}]  # fmt: skip
        for one in client.program_list:
            one["fresh"] = False  # the question about a new program would cover the Studio's top
        client.visual_jobs_list = [{"id": "q1", "kind": "video", "prompt": "дождь на улице", "model_id": "ltx",
                                    "status": "done", "seconds": 64.0, "width": 64, "height": 64, "frames": 4,
                                    "fps": 24, "seed": 1, "error": "", "file": "2026-11/q1.webp"}]  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view, improve, films = app.visual_view, app.enhance_view, app.film_view
        view.open("")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.loaded and view.recent)
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        view.pick("q1")
        wait_until(lambda: view.videoFile.endswith("/q1.webp"))

        def named(name):
            return window.findChild(QObject, name) or item_named(window.contentItem(), name)

        def hub_parts(**parts):
            """The hub's `enhance.changed`: the parts as they are now."""
            for part in client.enhance_state["parts"]:
                part.update(parts.get(part["id"], {}))
            app.on_event({"type": "enhance.changed", "payload": client.enhance()})
            window.grabWindow()

        click(window, item_named(studio, "visualImprove"))  # «Улучшить…» under the video shown
        sheet = window.findChild(QObject, "improveSheet")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy)
        window.grabWindow()
        go, need = named("improveGo"), named("improveNeed")
        assert named("improveTitle").property("text") == "Ролик: дождь на улице"
        assert not go.property("enabled") and need.property("text") == "Выберите, что сделать с роликом"
        assert named("improvePartNote_smooth").property("text") == "установлено · 34 МБ"
        assert named("improvePartNote_detail").property("text") == "нужна видеокарта NVIDIA от 16 ГБ, здесь — 12 ГБ"
        assert not named("improveGet_detail").property("visible")

        click(window, item_saying(named("improveSize"), "×2 с дорисовкой"))  # does not work on this card
        wait_until(lambda: improve.size == "detail")
        window.grabWindow()
        assert need.property("text").startswith("«Увеличение с дорисовкой» на этом компьютере не работает: нужна")
        assert not go.property("enabled") and "832 × 480" in named("improveNote").property("text")

        click(window, item_saying(named("improveSize"), "×2 быстро"))  # not here yet: fetched by a click
        wait_until(lambda: improve.size == "sharp")
        window.grabWindow()
        assert need.property("text") == "Сначала скачайте «Быстрое увеличение» — ниже"
        get = named("improveGet_sharp")
        assert get.property("visible") and get.property("text") == "Скачать 45 МБ"
        click(window, get)
        wait_until(lambda: not app.bg.busy and client.enhance_calls == [("install", "sharp")])
        window.grabWindow()
        assert named("improvePartNote_sharp").property("text") == "скачивается…"
        assert named("improveStop_sharp").property("visible") and not go.property("enabled")
        hub_parts(sharp={"got": 22737240, "speed": 5_000_000})  # its speed and time left (2026-11-27)
        note = named("improvePartNote_sharp").property("text")
        assert note == "скачивается: 50% · 23 МБ из 45 МБ · 5,0 МБ/с · ещё ≈ 5 с"
        assert [p["where"] for p in app.install_view.partLoads] == ["Улучшить ролик"]
        installs = window.findChild(QObject, "installSheet")  # «Установки»: the part's download in sight there too
        app.install_view.setTab("jobs")
        app.openUi("install-models")
        wait_until(lambda: installs.property("opened"))
        window.grabWindow()
        assert named("partLoadNote").property("text") == named("improvePartNote_sharp").property("text")
        QMetaObject.invokeMethod(installs, "close")
        wait_until(lambda: not installs.property("visible"))
        hub_parts(sharp={"state": "ready"})
        assert app.install_view.partLoads == []
        assert named("improvePartNote_sharp").property("text") == "установлено · 45 МБ"
        assert go.property("enabled") and not need.property("visible")

        click(window, item_saying(named("improveMotion"), "60 к/с"))
        wait_until(lambda: improve.motion == "fps60")
        window.grabWindow()
        click(window, go)  # «Улучшить»: into the Studio's queue, the sheet closed
        wait_until(lambda: not app.bg.busy and client.visual_calls and client.visual_calls[-1][0] == "improve")
        assert client.visual_calls[-1] == ("improve", {"from_job": "q1", "size": "sharp", "motion": "fps60"})
        wait_until(lambda: not sheet.property("opened"))
        job = client.visual_jobs_list[0]
        wait_until(lambda: [q["id"] for q in view.queue] == [job["id"]])
        assert view.queue[0]["words"] == "в очереди"
        app.on_event({"type": "visual.changed", "payload": {"job": {**job, "status": "running"}}})
        app.on_event({"type": "visual.progress", "payload": {"id": job["id"], "step": 25, "steps": 100,
                                                             "preview": "", "seconds": 3.0}})  # fmt: skip
        wait_until(lambda: view.queue and view.queue[0]["words"] == "улучшаю: 25%")
        assert view.queue[0]["percent"] == 25.0
        window.grabWindow()
        click(window, item_named(studio, f"visualCancel_{job['id']}"))  # ✕
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1] == ("cancel", job["id"]))

        improved(f"{job['id']}.mp4")  # done: a video of its own
        done = {**job, "status": "done", "seconds": 12.0, "frames": 180, "fps": 60, "width": 128, "height": 128,
                "file": f"2026-11/{job['id']}.mp4"}  # fmt: skip
        app.on_event({"type": "visual.changed", "payload": {"job": done}})
        wait_until(lambda: not view.queue)
        thumbs = {r["id"]: r["source"] for r in view.recent}
        assert thumbs[job["id"]].endswith(f"/{job['id']}.jpg") and thumbs["q1"].endswith("/q1.webp")
        view.pick(job["id"])
        video = item_named(studio, "visualVideo")
        wait_until(lambda: view.videoFile.endswith(f"/{job['id']}.jpg") and video.property("seekable"), 10)
        assert view.videoMp4.endswith(f"/{job['id']}.mp4") and view.videoLoud  # saved as MP4 only
        assert view.statusText == "готово за 12 с — ×2 быстро · 60 к/с"

        click(window, item_saying(item_named(studio, "studioKind"), "Режиссёр"))  # a film's joined video
        wait_until(lambda: not app.bg.busy and films.hasFilm and films.joined)
        director = item_named(studio, "directorView")
        window.grabWindow()
        click(window, item_named(director, "filmImprove"))
        film_sheet = window.findChild(QObject, "filmImproveSheet")
        wait_until(lambda: film_sheet.property("opened") and not app.bg.busy)
        window.grabWindow()
        assert named("filmImproveTitle").property("text") == "Фильм: Лампа на столе"
        assert (improve.size, improve.motion) == ("", "")  # each time anew
        assert not named("filmImproveCamera").property("visible")  # (59) a film has cuts: no «Камера»
        click(window, item_saying(named("filmImproveMotion"), "Медленнее ×2"))
        wait_until(lambda: improve.motion == "slow2")
        window.grabWindow()
        assert "без звука" in named("filmImproveNote").property("text")
        click(window, named("filmImproveGo"))
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1][0] == "improve")
        assert client.visual_calls[-1] == ("improve", {"film": "f1", "size": None, "motion": "slow2"})
        film_job = client.visual_jobs_list[0]
        wait_until(lambda: [i["id"] for i in films.improved] == [film_job["id"]])
        window.grabWindow()
        row, cancel = named(f"filmImprovedText_{film_job['id']}"), named(f"filmImprovedCancel_{film_job['id']}")
        assert row.property("text") == "Медленнее ×2 — в очереди" and cancel.property("visible")
        click(window, cancel)
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1] == ("cancel", film_job["id"]))
        improved(f"film-f1-{film_job['id']}.mp4")
        app.on_event({"type": "visual.changed", "payload": {"job": {
            **film_job, "status": "done", "seconds": 20.0, "frames": 144,
            "file": f"2026-11/film-f1-{film_job['id']}.mp4"}}})  # fmt: skip
        wait_until(lambda: films.improved[0]["done"])
        window.grabWindow()  # the rows made anew
        row, cancel = named(f"filmImprovedText_{film_job['id']}"), named(f"filmImprovedCancel_{film_job['id']}")
        assert row.property("text") == "Медленнее ×2 — готово" and not cancel.property("visible")
        click(window, named(f"filmImprovedOpen_{film_job['id']}"))  # «Открыть в «Студии»»
        wait_until(lambda: films.kind == "manual" and view.shown_job().get("id") == film_job["id"])
        assert view.videoFile.endswith(f"/film-f1-{film_job['id']}.jpg")
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_films_improved_videos_keep_their_rows_as_they_go(qapp):
    """«План исправлений мелочей», step О5 б: a film's improved videos were a list handed to the view whole at every
    step of the Studio's queue - each row made anew several times a second (a click on «Открыть в «Студии»» or ✕ could
    land on a row already gone). Now a row stays the same row while its job goes on. Real QML."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX-2.5", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text"], "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        job = {"id": "e1", "kind": "video", "prompt": "Лампа на столе", "model_id": "enhance", "status": "running",
               "width": 64, "height": 64, "frames": 0, "fps": 24, "seed": 0, "error": "", "seconds": None, "file": "",
               "enhance": {"size": None, "motion": "slow2"}, "film_id": "f1"}  # fmt: skip
        client.visual_jobs_list = [dict(job)]
        client.films_list = [{"id": "f1", "idea": "Лампа на столе", "seconds": 15, "shape": "wide", "photo": "",
                              "director": "", "model_id": "", "status": "ready", "error": "", "file": "", "fade": 0.0,
                              "tokens": 0, "cost_usd": 0.0, "improved": [dict(job)],
                              "scenes": film_scenes("done", "done", "done", "done")}]  # fmt: skip
        for program in client.program_list:
            program["fresh"] = False  # the question about a new program would cover the Studio's top
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        films = app.film_view
        app.visual_view.open("")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and films.available)
        studio = window.findChild(QObject, "studioView")
        window.resize(1400, 900)
        window.grabWindow()
        click(window, item_saying(item_named(studio, "studioKind"), "Режиссёр"))
        wait_until(lambda: not app.bg.busy and films.hasFilm and films.improved)
        window.grabWindow()
        row = item_named(studio, "filmImproved_e1")
        row.setProperty("seenBefore", True)  # a mark on this very row
        for step in (25, 50):
            app.on_event({"type": "visual.progress", "payload": {"id": "e1", "step": step, "steps": 100,
                                                                 "preview": "", "seconds": 3.0}})  # fmt: skip
            window.grabWindow()
        assert films.improved[0]["percent"] == 50.0
        assert item_named(studio, "filmImproved_e1").property("seenBefore") is True  # the old code: a new row, None
        assert item_named(studio, "filmImprovedText_e1").property("text") == "Медленнее ×2 — улучшаю: 50%"
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_films_many_improved_videos_scroll_below_the_video(qapp):
    """«План доделок», П13: a film's improved videos were a column with no scroll under «Улучшить…» - with many of them
    it grew up over the video and the scenes, its newest rows out of the window. Now it is a list of a bounded height
    below the buttons: each row is scrolled to and clicked there, the video keeps its room. Real QML."""
    from PySide6.QtCore import QObject, QPointF

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX-2.5", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text"], "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        jobs = [{"id": f"e{n:02d}", "kind": "video", "prompt": "Лампа на столе", "model_id": "enhance",
                 "status": "queued", "width": 64, "height": 64, "frames": 0, "fps": 24, "seed": 0, "error": "",
                 "seconds": None, "file": "", "enhance": {"size": None, "motion": "slow2"}, "film_id": "f1"}
                for n in range(30)]  # fmt: skip
        client.visual_jobs_list = [dict(j) for j in jobs]
        client.films_list = [{"id": "f1", "idea": "Лампа на столе", "seconds": 15, "shape": "wide", "photo": "",
                              "director": "", "model_id": "", "status": "ready", "error": "", "file": "", "fade": 0.0,
                              "tokens": 0, "cost_usd": 0.0, "improved": [dict(j) for j in jobs],
                              "scenes": film_scenes("done", "done", "done", "done")}]  # fmt: skip
        for program in client.program_list:
            program["fresh"] = False  # the question about a new program would cover the Studio's top
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        films = app.film_view
        app.visual_view.open("")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and films.available)
        studio = window.findChild(QObject, "studioView")
        window.resize(1400, 900)
        window.grabWindow()
        click(window, item_saying(item_named(studio, "studioKind"), "Режиссёр"))
        wait_until(lambda: not app.bg.busy and films.hasFilm and len(films.improved) == 30)
        window.grabWindow()
        director, scenes = item_named(studio, "directorView"), item_named(studio, "filmScenes")
        under_scenes = scenes.mapToScene(QPointF(0, scenes.height())).y()
        bottom = director.mapToScene(QPointF(0, director.height())).y()
        video = item_named(studio, "filmVideo")
        assert video.height() > 150  # the old code: the rows took its room, its height below nothing
        ids = [row["id"] for row in films.improved]
        for job_id in (ids[0], ids[-1]):  # the newest, at the top; the oldest, at the bottom
            cancel = item_named(studio, f"filmImprovedCancel_{job_id}")
            click(window, cancel)  # the old code: the newest above the window - «not on screen»
            middle = cancel.mapToScene(QPointF(cancel.width() / 2, cancel.height() / 2)).y()
            assert under_scenes < middle < bottom
            wait_until(lambda job_id=job_id: not app.bg.busy and client.visual_calls[-1] == ("cancel", job_id))
        assert quick.warnings == []
    finally:
        quick.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_only_the_object_clicked_on_a_frame_is_kept_by_clicks(qapp):
    """56.5: «Улучшить…» → «Только предмет»: «Выделение предмета» fetched by a click - what it brings and what it
    takes on the disk said; the video's first frame asked of the hub and shown, its whole picture to be clicked on;
    a click marks the point where the mouse was; the slider - another moment of the video, its frame, the point
    gone; «Улучшить» only once the object is clicked - the job asks for the moment and the point; done, the video
    says what was done to it. (58) «Формат 9:16» - the words, the speed and what each speed costs shown; «Заменить
    предмет» - the format gone, the point and the words wanted, the job asks for both and the speed chosen. (59)
    «Перерисовать всё» - no frame to click, «Глубина кадра» and the words wanted, the job asks for them. Real QML,
    mouse clicks, keys, no screen."""
    from pathlib import Path

    from PySide6.QtCore import QBuffer, QByteArray, QEvent, QIODevice, QObject, QPoint, QPointF
    from PySide6.QtGui import QColor, QImage, QKeyEvent
    from PySide6.QtTest import QTest

    from app.ui import enhance_view
    from app.ui.main import QuickApp
    from hub import ffmpeg

    program = Path(shutil.which("ffmpeg"))
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        wide = QImage(320, 180, QImage.Format.Format_RGB32)  # a wide frame in the sheet's frame: bands left and right
        wide.fill(QColor(30, 120, 200))
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        wide.save(buffer, "JPG")
        client.frame = bytes(data)
        client.visual_videos = [{"model_id": "ltx", "name": "LTX", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text"], "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        client.visual_models = lambda: {"models": [], "default": "", "videos": client.visual_videos}
        month = app.paths.media / "2026-11"
        month.mkdir(parents=True, exist_ok=True)
        quiet = month / "q1.webp"
        quiet.write_bytes(animated_clip(COLOURS[:4]))
        ffmpeg.to_mp4(program, quiet, quiet.with_suffix(".mp4"))
        client.visual_jobs_list = [{"id": "q1", "kind": "video", "prompt": "кружка на столе", "model_id": "ltx",
                                    "status": "done", "seconds": 64.0, "width": 64, "height": 64, "frames": 4,
                                    "fps": 24, "seed": 1, "error": "", "file": "2026-11/q1.webp"}]  # fmt: skip
        client.enhance_state["parts"].append(
            {"id": "select", "name": "Выделение предмета", "licence": "Apache-2.0", "state": "missing", "why": "",
             "about": "SAM 2.1: предмет на всём ролике по одному щелчку — видеокарта NVIDIA от 8 ГБ",
             "size": 3_120_000_000, "disk": 8_240_000_000, "got": 0, "total": 3_120_000_000, "error": ""})  # fmt: skip
        for one in client.program_list:
            one["fresh"] = False  # the question about a new program would cover the Studio's top
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view, improve = app.visual_view, app.enhance_view
        view.open("")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.loaded and view.recent)
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        view.pick("q1")
        wait_until(lambda: view.videoFile.endswith("/q1.webp"))

        def named(name):
            return window.findChild(QObject, name) or item_named(window.contentItem(), name)

        def hub_parts(**parts):
            for part in client.enhance_state["parts"]:
                part.update(parts.get(part["id"], {}))
            app.on_event({"type": "enhance.changed", "payload": client.enhance()})
            window.grabWindow()

        def click_on(item, across, down):
            """A click at a share of the item's width and height - the sheet scrolled to its top first."""
            sheet.property("contentItem").setProperty("contentY", 0)
            window.grabWindow()
            at = item.mapToScene(QPointF(item.width() * across, item.height() * down))
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             QPoint(round(at.x()), round(at.y())))  # fmt: skip
            for _ in range(5):
                QApplication.processEvents()
            return at

        click(window, item_named(studio, "visualImprove"))
        sheet = window.findChild(QObject, "improveSheet")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy)
        window.grabWindow()
        go, need, frame = named("improveGo"), named("improveNeed"), named("improveFrame")
        assert need.property("text") == "Выберите, что сделать с роликом"
        assert not named("improvePick").property("visible") and client.frame_calls == []

        click(window, item_saying(named("improveSubject"), "Только предмет"))
        wait_until(lambda: improve.subject == "select" and not app.bg.busy and improve.frame)
        window.grabWindow()
        assert client.frame_calls == [({"from_job": "q1"}, 0.0)]  # the video's first frame
        assert named("improvePick").property("visible") and frame.property("paintedWidth") > 0  # it is shown
        assert need.property("text") == "Сначала скачайте «Выделение предмета» — ниже"
        assert named("improvePartNote_select").property("text") == "не установлено · 3,1 ГБ, на диске ≈ 8,2 ГБ"
        assert "Останется только предмет" in named("improveNote").property("text")
        click(window, named("improveGet_select"))
        wait_until(lambda: not app.bg.busy and client.enhance_calls == [("install", "select")])
        hub_parts(select={"state": "ready", "size": 98_000_000})  # put in: what it takes on the disk, not brings
        assert named("improvePartNote_select").property("text") == "установлено · 8,2 ГБ"
        assert need.property("text") == "Щёлкните по предмету на кадре" and not go.property("enabled")

        area = named("improveFrameClick")  # the picture as painted: the bands beside it are no frame
        assert abs(area.property("width") / area.property("height") - 16 / 9) < 0.02
        assert area.property("width") < frame.property("width")
        at = click_on(area, 0.25, 0.75)
        wait_until(lambda: improve.picked)
        assert abs(improve.pointX - 0.25) < 0.01 and abs(improve.pointY - 0.75) < 0.01
        window.grabWindow()
        dot = named("improveDot")
        middle = dot.mapToScene(QPointF(dot.width() / 2, dot.height() / 2))
        assert dot.property("visible") and abs(middle.x() - at.x()) < 2 and abs(middle.y() - at.y()) < 2
        assert go.property("enabled") and not need.property("visible")

        click_on(named("improveMoment"), 0.75, 0.5)  # another moment: its frame, the point gone
        wait_until(lambda: len(client.frame_calls) == 2 and not app.bg.busy)
        share = client.frame_calls[-1][1]
        assert 0.65 < share < 0.85 and improve.moment == share and client.frame_calls[-1][0] == {"from_job": "q1"}
        window.grabWindow()
        assert not improve.picked and not named("improveDot").property("visible")
        assert need.property("text") == "Щёлкните по предмету на кадре" and not go.property("enabled")
        click_on(area, 0.5, 0.4)
        wait_until(lambda: improve.picked)
        click(window, go)
        wait_until(lambda: not app.bg.busy and client.visual_calls and client.visual_calls[-1][0] == "improve")
        spec = client.visual_calls[-1][1]
        assert spec.keys() == {"from_job", "size", "motion", "select"} and spec["from_job"] == "q1"
        assert spec["select"]["share"] == round(share, 4) and (spec["size"], spec["motion"]) == (None, None)
        assert abs(spec["select"]["x"] - 0.5) < 0.01 and abs(spec["select"]["y"] - 0.4) < 0.01
        wait_until(lambda: not sheet.property("opened"))

        job = client.visual_jobs_list[0]
        shutil.copyfile(quiet.with_suffix(".mp4"), month / f"{job['id']}.mp4")
        ffmpeg.poster(program, month / f"{job['id']}.mp4", month / f"{job['id']}.jpg")
        app.on_event({"type": "visual.changed", "payload": {"job": {
            **job, "status": "done", "seconds": 41.0, "frames": 4, "file": f"2026-11/{job['id']}.mp4"}}})  # fmt: skip
        wait_until(lambda: not view.queue)
        view.pick(job["id"])
        wait_until(lambda: view.videoFile.endswith(f"/{job['id']}.jpg"))
        assert view.statusText == "готово за 41 с — Только предмет"

        click(window, item_named(studio, "visualImprove"))  # opened again: anew, no frame of the video before
        wait_until(lambda: sheet.property("opened") and not app.bg.busy)
        assert (improve.subject, improve.frame, improve.picked) == ("", "", False)

        # (58) a format: the edges drawn - the words may be left out; the speed is the person's, what each costs said
        hub_parts(select={"state": "ready"})
        client.enhance_state["parts"].append(
            {"id": "replace", "name": "Замена и дорисовка", "licence": "Apache-2.0", "state": "missing", "why": "",
             "about": "Wan2.1 VACE: заменить предмет или фон, дорисовать края — видеокарта NVIDIA от 16 ГБ",
             "size": 11_300_000_000, "disk": 11_500_000_000, "got": 0, "total": 11_300_000_000,
             "error": ""})  # fmt: skip
        hub_parts()
        assert not named("improveWords").property("visible") and not named("improveSpeed").property("visible")
        click(window, item_saying(named("improveFormat"), "9:16"))
        wait_until(lambda: improve.format == "9:16")
        window.grabWindow()
        assert named("improveWords").property("visible") and named("improveSpeed").property("visible")
        assert need.property("text") == "Сначала скачайте «Замена и дорисовка» — ниже"
        said = named("improveSpeedNote").property("text")
        assert said.startswith("Этот ролик: быстрее — около 8 мин, тщательнее — около 9 мин.")  # 4 frames: a window
        assert "16 кадров в секунду" in said and "«Плавность»" in said
        assert named("improvePartNote_replace").property("text").startswith("не установлено")
        hub_parts(replace={"state": "ready"})
        assert go.property("enabled") and "кадра 9:16" in named("improveNote").property("text")
        click(window, item_saying(named("improveSpeed"), "Тщательнее"))
        wait_until(lambda: improve.speed == "careful")

        # an object replaced: the format gone - one drawing at a time; the point and the words wanted
        click(window, item_saying(named("improveSubject"), "Заменить предмет"))
        wait_until(lambda: improve.subject == "object" and improve.format == "" and not app.bg.busy and improve.frame)
        window.grabWindow()
        assert not named("improveFormat").property("visible")
        assert named("improveWords").property("placeholderText").startswith("На что заменить")
        click_on(area, 0.6, 0.5)
        wait_until(lambda: improve.picked)
        assert need.property("text") == "Напишите, на что заменить" and not go.property("enabled")
        click(window, named("improveWords"))
        for letter in "красная кружка":  # typed: a key with its letter, as a keyboard gives it
            for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                QApplication.sendEvent(window, QKeyEvent(kind, 0, Qt.KeyboardModifier.NoModifier, letter))
        wait_until(lambda: improve.words == "красная кружка")
        assert go.property("enabled")
        click(window, go)
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1][1].get("draw"))
        spec = client.visual_calls[-1][1]
        assert spec.keys() == {"from_job", "size", "motion", "draw"}
        draw = spec["draw"]
        assert (draw["kind"], draw["words"], draw["fast"]) == ("object", "красная кружка", False)
        assert abs(draw["x"] - 0.6) < 0.01 and abs(draw["y"] - 0.5) < 0.01 and draw["share"] == 0.0
        assert enhance_view.improvement(draw and {"draw": draw}) == "Замена предмета"
        assert enhance_view.improvement({"draw": {"kind": "edges", "canvas": "9:16"}}) == "Формат 9:16"

        # (59) the whole video drawn anew: no frame to click, «Глубина кадра» and the words wanted
        click(window, item_named(studio, "visualImprove"))
        wait_until(lambda: sheet.property("opened") and not app.bg.busy)
        client.enhance_state["parts"].append(
            {"id": "depth", "name": "Глубина кадра", "licence": "Apache-2.0", "state": "missing", "why": "",
             "about": "Depth Anything V2 Small: глубина каждого кадра — для «Перерисовать всё»",
             "size": 140_000_000, "disk": 220_000_000, "got": 0, "total": 140_000_000, "error": ""})  # fmt: skip
        hub_parts()
        asked = len(client.frame_calls)
        click(window, item_saying(named("improveSubject"), "Перерисовать всё"))
        wait_until(lambda: improve.subject == "motion" and not app.bg.busy)
        window.grabWindow()
        assert not named("improvePick").property("visible") and not named("improveMoment").property("visible")
        assert len(client.frame_calls) == asked and not improve.clicks
        assert named("improveWords").property("visible") and named("improveSpeed").property("visible")
        assert named("improveWords").property("placeholderText").startswith("Каким сделать ролик")
        assert "движение и очертания останутся" in named("improveNote").property("text")
        assert need.property("text") == "Сначала скачайте «Глубина кадра» — ниже"
        assert sorted(p["id"] for p in improve.parts if p["needed"]) == ["depth", "replace", "smooth"]
        hub_parts(depth={"state": "ready"})
        assert need.property("text") == "Напишите, каким сделать ролик" and not go.property("enabled")
        click(window, named("improveWords"))
        for letter in "изба":
            for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                QApplication.sendEvent(window, QKeyEvent(kind, 0, Qt.KeyboardModifier.NoModifier, letter))
        wait_until(lambda: improve.words == "изба")
        assert go.property("enabled")
        click(window, go)
        wait_until(lambda: not app.bg.busy and client.visual_calls[-1][1].get("draw", {}).get("kind") == "motion")
        spec = client.visual_calls[-1][1]
        assert spec["draw"] == {"kind": "motion", "words": "изба", "fast": True}
        assert enhance_view.improvement({"draw": spec["draw"]}) == "Перерисовка всего"
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_video_is_filmed_anew_by_another_cameras_move_by_clicks(qapp):
    """59.4: «Улучшить…» → «Камера» - ten moves; one thing at a time with «Предмет» (a subject chosen takes the
    camera off, a move takes the subject off); its parts - «Камера», «Замена и дорисовка» and, for a video not of 81
    frames, «Плавность»; what it does and its minutes said; the job asks for the move. A tall video - said so,
    «Улучшить» off; a film's sheet has no «Камера». Real QML, mouse clicks, no screen."""
    from pathlib import Path

    from PySide6.QtCore import QObject

    from app.ui import enhance_view
    from app.ui.main import QuickApp
    from hub import ffmpeg

    program = Path(shutil.which("ffmpeg"))
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.visual_videos = [{"model_id": "ltx", "name": "LTX", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text"], "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        client.visual_models = lambda: {"models": [], "default": "", "videos": client.visual_videos}
        month = app.paths.media / "2026-11"
        month.mkdir(parents=True, exist_ok=True)
        for name in ("wide", "tall"):
            clip = month / f"{name}.webp"
            clip.write_bytes(animated_clip(COLOURS[:4]))
            ffmpeg.to_mp4(program, clip, clip.with_suffix(".mp4"))
        client.visual_jobs_list = [{"id": job_id, "kind": "video", "prompt": "человек на кухне", "model_id": "ltx",
                                    "status": "done", "seconds": 64.0, "width": w, "height": h, "frames": 100,
                                    "fps": 24, "seed": 1, "error": "", "file": f"2026-11/{job_id}.webp"}
                                   for job_id, w, h in (("wide", 96, 64), ("tall", 64, 96))]  # fmt: skip
        client.enhance_state["parts"] += [
            {"id": part, "name": name, "licence": "Apache-2.0", "state": "ready", "why": "", "about": "",
             "size": 3_000_000_000, "disk": 3_100_000_000, "got": 0, "total": 3_000_000_000, "error": ""}
            for part, name in (("replace", "Замена и дорисовка"), ("camera", "Камера"))]  # fmt: skip
        next(p for p in client.enhance_state["parts"] if p["id"] == "smooth")["state"] = "missing"
        for one in client.program_list:
            one["fresh"] = False
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view, improve = app.visual_view, app.enhance_view
        view.open("")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.loaded and view.recent)
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")

        def named(name):
            return window.findChild(QObject, name) or item_named(window.contentItem(), name)

        view.pick("tall")
        wait_until(lambda: view.videoFile.endswith("/tall.webp"))
        click(window, item_named(studio, "visualImprove"))
        sheet = window.findChild(QObject, "improveSheet")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy)
        window.grabWindow()
        go, need = named("improveGo"), named("improveNeed")
        assert named("improveCamera").property("visible")
        click(window, item_saying(named("improveCamera"), "Наезд"))
        wait_until(lambda: improve.camera == "zoom_in")
        window.grabWindow()
        assert need.property("text") == "«Камера» — только для горизонтального ролика" and not go.property("enabled")
        sheet.close()
        wait_until(lambda: not sheet.property("opened"))

        view.pick("wide")
        wait_until(lambda: view.videoFile.endswith("/wide.webp"))
        click(window, item_named(studio, "visualImprove"))
        wait_until(lambda: sheet.property("opened") and not app.bg.busy)
        window.grabWindow()
        assert improve.camera == ""  # each time anew
        click(window, item_saying(named("improveSubject"), "Заменить фон"))
        wait_until(lambda: improve.subject == "background" and not app.bg.busy)
        click(window, item_saying(named("improveCamera"), "Облёт влево"))
        wait_until(lambda: improve.camera == "arc_left")
        window.grabWindow()
        assert improve.subject == "" and not named("improvePick").property("visible")  # one thing at a time
        assert need.property("text") == "Сначала скачайте «Плавность» — ниже"  # 100 frames: RIFE makes them back
        assert sorted(p["id"] for p in improve.parts if p["needed"]) == ["camera", "replace", "smooth"]
        assert "камера пойдёт по-новому" in named("improveNote").property("text")
        assert "Около 21 мин." in named("improveNote").property("text")
        hub_state = client.enhance()
        for part in hub_state["parts"]:
            if part["id"] == "smooth":
                part["state"] = "ready"
        app.on_event({"type": "enhance.changed", "payload": hub_state})
        window.grabWindow()
        assert go.property("enabled"), need.property("text")
        click(window, go)
        wait_until(lambda: not app.bg.busy and client.visual_calls and client.visual_calls[-1][0] == "improve")
        assert client.visual_calls[-1] == ("improve", {"from_job": "wide", "size": None, "motion": None,
                                                       "camera": {"move": "arc_left"}})  # fmt: skip
        assert enhance_view.improvement({"camera": {"move": "arc_left"}}) == "Камера: Облёт влево"
        assert enhance_view.needed("", "", camera="pan_left", frames=81) == ["camera", "replace"]
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_model_whose_licence_forbids_commercial_use_is_fetched_after_a_warning_by_clicks(qapp):
    """62 (the user's word 2026-11-21): the hub refuses a download whose licence forbids commercial use unless the
    person agreed (code «licence»); the window then asks - over the sheet it was asked from - what the licence is,
    that the model is only to try and for oneself, that the use is the person's responsibility. «Отмена» - nothing;
    «Понимаю, скачать» - the same download with the person's word. So in every place a model comes from: a picture
    model and a chat model of the install sheet (the wizard's go the same way), a part of «Улучшить ролик», a part of
    sound. A model with a free licence is not asked about."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.not_for_work = {"z-image-turbo": "flux-1-dev-non-commercial-license",
                               "ggml-org/gemma-4-E4B-it-GGUF": "cc-by-nc-4.0", "sharp": "CC-BY-NC-4.0",
                               "music": "CC-BY-NC-4.0"}  # fmt: skip
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.install_view
        sheet = window.findChild(QObject, "installSheet")
        dialog = window.findChild(QObject, "confirmDialog")
        app.openUi("install-models")
        wait_until(lambda: sheet.property("opened") and not app.bg.busy and view.catalog)

        def asked():
            wait_until(lambda: not app.bg.busy and dialog.property("opened"))
            return dict(app.question)

        def answer(text):
            click(window, item_saying(dialog.property("contentItem"), text))
            wait_until(lambda: not dialog.property("visible") and not app.bg.busy)
            for _ in range(10):
                QApplication.processEvents()

        view.setPurpose("image")
        wait_until(lambda: not app.bg.busy and view.catalog)
        view.installRecommended("pictures:z-image-turbo")
        question = asked()
        assert question["title"] == "«z-image-turbo» — не для коммерческого использования"
        assert question["text"] == (
            "Лицензия flux-1-dev-non-commercial-license запрещает коммерческое использование. Модель — только для "
            "проб и для себя. Ответственность за её использование — на вас.")  # fmt: skip
        assert question["confirm"] == "Понимаю, скачать" and sheet.property("opened")  # over the sheet
        answer("Отмена")
        assert not [c for c in client.install_calls if c[0] == "pictures"] and not app.question  # nothing started
        view.installRecommended("pictures:z-image-turbo")
        asked()
        answer("Понимаю, скачать")
        wait_until(lambda: not app.bg.busy and any(c[0] == "pictures" for c in client.install_calls))
        assert client.install_calls[-1] == ("pictures", {"id": "z-image-turbo", "licence_ok": True})

        view.setPurpose("")
        wait_until(lambda: not app.bg.busy and view.catalog)
        view.installRecommended("ggml-org/gemma-4-E4B-it-GGUF")
        assert asked()["title"] == "«gemma-4-E4B-it-GGUF Q8_0» — не для коммерческого использования"
        answer("Понимаю, скачать")
        wait_until(lambda: not app.bg.busy and client.install_calls[-1][0] == "install")
        assert client.install_calls[-1] == ("install", {"repo": "ggml-org/gemma-4-E4B-it-GGUF", "quant": "Q8_0",
                                                        "licence_ok": True})  # fmt: skip

        app.enhance_view.getPart("sharp")  # «Улучшить ролик»
        assert "CC-BY-NC-4.0" in asked()["text"]
        answer("Понимаю, скачать")
        wait_until(lambda: not app.bg.busy and client.part_calls)
        assert client.part_calls == [("enhance", "sharp", True)]
        app.film_view.getSound("music")  # «Звук фильма»
        asked()
        answer("Отмена")
        assert client.part_calls == [("enhance", "sharp", True)]
        app.film_view.getSound("voice")  # Apache-2.0: not asked
        wait_until(lambda: not app.bg.busy and len(client.part_calls) == 2)
        assert client.part_calls[-1] == ("sound", "voice", False) and not app.question
        assert quick.warnings == []
    finally:
        quick.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_the_mouth_is_made_to_say_the_videos_sound_or_a_file_chosen_by_clicks(qapp, tmp_path):
    """57.3: «Улучшить…» → «Губы»: «Под звук ролика» - «Губы под голос» wanted; its «Скачать» asks first (62: its
    weights are not for commercial use) and fetches with the person's word; what it does and about how long said;
    the job asks for the video's own sound. «Под файл…» - the voice's file chosen (the system's dialog: its answer
    given here), its name shown; the job asks for that file; what the hub says of its length - with «Улучшаю».
    «Предмет» or a slowed video - «Губы» gone; a video without sound - its own sound not offered to start. Real QML,
    mouse clicks, no screen."""
    from pathlib import Path

    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp
    from hub import ffmpeg

    program = Path(shutil.which("ffmpeg"))
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        client.not_for_work = {"lips": "MuseTalk (HDTF)"}
        client.visual_videos = [{"model_id": "ltx", "name": "LTX", "tier": "video", "size": 768, "steps": 8,
                                 "cfg": 1.0, "modes": ["text"], "clip": {"fps": 24, "step": 8}}]  # fmt: skip
        client.visual_models = lambda: {"models": [], "default": "", "videos": client.visual_videos}
        month = app.paths.media / "2026-11"
        month.mkdir(parents=True, exist_ok=True)
        clip = month / "q1.webp"
        clip.write_bytes(animated_clip(COLOURS[:4]))
        ffmpeg.to_mp4(program, clip, clip.with_suffix(".mp4"))
        said = {"id": "q1", "kind": "video", "prompt": "человек говорит", "model_id": "ltx", "status": "done",
                "seconds": 64.0, "width": 64, "height": 64, "frames": 240, "fps": 24, "seed": 1, "error": "",
                "file": "2026-11/q1.webp", "sound": 1}  # fmt: skip
        client.visual_jobs_list = [said]
        client.enhance_state["parts"].append(
            {"id": "lips", "name": "Губы под голос", "licence": "MuseTalk (HDTF)", "state": "missing", "why": "",
             "about": "MuseTalk 1.5: рот человека в кадре — под голос — видеокарта NVIDIA от 10 ГБ",
             "size": 4_900_000_000, "disk": 5_700_000_000, "got": 0, "total": 4_900_000_000, "error": ""})  # fmt: skip
        for one in client.program_list:
            one["fresh"] = False  # the question about a new program would cover the Studio's top
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view, improve = app.visual_view, app.enhance_view
        view.open("")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.loaded and view.recent)
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        view.pick("q1")
        wait_until(lambda: view.videoFile.endswith("/q1.webp"))
        dialog = window.findChild(QObject, "confirmDialog")

        def named(name):
            return window.findChild(QObject, name) or item_named(window.contentItem(), name)

        def opened():
            click(window, item_named(studio, "visualImprove"))
            sheet = window.findChild(QObject, "improveSheet")
            wait_until(lambda: sheet.property("opened") and not app.bg.busy)
            sheet.property("contentItem").setProperty("contentY", 0)
            window.grabWindow()
            return sheet

        sheet = opened()
        need, go = named("improveNeed"), named("improveGo")
        click(window, item_saying(named("improveLips"), "Под звук ролика"))
        wait_until(lambda: improve.lips == "clip")
        window.grabWindow()
        assert need.property("text") == "Сначала скачайте «Губы под голос» — ниже" and not go.property("enabled")
        note = named("improveNote").property("text")
        assert "Рот человека в кадре задвигается под голос — звук ролика." in note
        assert "Нужно одно лицо в кадре" in note and "Около 2 мин." in note  # 240 frames
        click(window, named("improveGet_lips"))
        wait_until(lambda: not app.bg.busy and dialog.property("opened"))
        assert app.question["title"] == "«Губы под голос» — не для коммерческого использования"
        assert "MuseTalk (HDTF)" in app.question["text"]
        click(window, item_saying(dialog.property("contentItem"), "Понимаю, скачать"))
        wait_until(lambda: not app.bg.busy and client.part_calls)
        assert client.part_calls == [("enhance", "lips", True)]
        for part in client.enhance_state["parts"]:
            if part["id"] == "lips":
                part.update(state="ready")
        app.on_event({"type": "enhance.changed", "payload": client.enhance()})
        window.grabWindow()
        assert need.property("text") == "" and go.property("enabled")
        click(window, go)
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        kind, spec = client.visual_calls[-1]
        assert kind == "improve" and spec["lips"] == {"voice": "clip"} and "select" not in spec and "draw" not in spec

        sheet = opened()
        voice = tmp_path / "голос диктора.wav"
        voice.write_bytes(b"RIFF voice")
        improve.chooseVoice(QUrl.fromLocalFile(str(voice)).toString())  # what the system's dialog gives back
        window.grabWindow()
        assert improve.lips == "file" and named("improveVoiceName").property("text") == "Голос: голос диктора.wav"
        assert named("improveVoiceName").property("visible") and go.property("enabled")
        assert "голос из файла; он же станет звуком ролика" in named("improveNote").property("text")
        click(window, go)
        wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 2)
        assert client.visual_calls[-1][1]["lips"] == {"voice": "file", "path": str(voice)}
        assert "голос короче ролика на 2,0 с" in app.flashText and app.flashText.startswith("Улучшаю")

        sheet = opened()
        click(window, item_saying(named("improveLips"), "Под звук ролика"))
        wait_until(lambda: improve.lips == "clip")
        click(window, item_saying(named("improveSubject"), "Только предмет"))
        wait_until(lambda: improve.subject == "select" and not app.bg.busy)
        assert improve.lips == ""  # one at a time
        click(window, item_saying(named("improveSubject"), "Весь кадр"))
        click(window, item_saying(named("improveLips"), "Под звук ролика"))
        wait_until(lambda: improve.lips == "clip")
        click(window, item_saying(named("improveMotion"), "Медленнее ×2"))
        wait_until(lambda: improve.motion == "slow2")
        assert improve.lips == ""  # a slowed video has no sound
        sheet.close()

        said["sound"] = 0  # a video without sound: its own is no voice
        sheet = opened()
        click(window, item_saying(named("improveLips"), "Под звук ролика"))
        wait_until(lambda: improve.lips == "clip")
        window.grabWindow()
        assert need.property("text") == "В ролике нет звука — выберите файл с голосом" and not go.property("enabled")
        assert quick.warnings == []
    finally:
        quick.close()


STRATA_MODELS = {"ready": True, "models": [
    {"id": "flash-next-coder-iq1_m", "name": "Qwen3.8-Flash-Next Coder IQ1_M", "purposes": ["code", "chat"],
     "purpose_words": ["Код", "Разговоры"], "ram_gib": 32.0, "download_gb": 58.4, "verdict": "fits",
     "words": "помещается: эксперты модели — в ОЗУ, видеокарта — почти вся", "installed": []},
    {"id": "flash-next-iq3_s", "name": "Qwen3.8-Flash-Next IQ3_S", "purposes": ["chat", "code"],
     "purpose_words": ["Разговоры", "Код"], "ram_gib": 62.0, "download_gb": 83.6, "verdict": "slower",
     "words": "медленнее: эксперты не помещаются в ОЗУ, Strata читает часть с диска", "installed": []}]}  # fmt: skip
OWN_STRATA = {"id": "flash", "name": "Flash", "engine": "strata", "editable": False, "ttl": 900,
              "profile": "C:/AFO/engines/strata/home/Local/Strata/launch/iq1_m-64k.json",
              "strata": {"context": 65536, "kv": "int8", "parallel": 0, "drafting": "auto"}}  # fmt: skip


def test_strata_models_in_the_catalog_and_their_settings_in_the_models_sheet(qapp):
    """45.2г: once the scanner has put AFO's own Strata in, its models are in «Подборка» beside the curated ones -
    «через Strata, ≈ N ГБ, по щелчку», one each - and «Установить» starts an install through Strata; before, none.
    45.1в: a model AFO installed through its Strata has its settings in the models sheet - Strata prepares it again
    with them; the person's own Strata model keeps only «выгрузка по времени»."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        view = app.install_view
        app.openUi("install-models")
        wait_until(lambda: not app.bg.busy and view.catalog)
        assert not any(r["repo"].startswith("strata:") for r in view.catalog)  # Strata not in yet
        client.strata_answer = STRATA_MODELS
        view._load_catalog()
        wait_until(lambda: not app.bg.busy and any(r["repo"].startswith("strata:") for r in view.catalog))
        coder, big = [r for r in view.catalog if r["repo"].startswith("strata:")]
        assert (coder["offer"], coder["tone"], coder["canInstall"], coder["variants"]) == (
            "через Strata, ≈ 58 ГБ, по щелчку", "ok", True, False)  # fmt: skip
        assert big["tone"] == "warn" and "с диска" in big["words"] and coder["purposes"] == "Код · Разговоры"
        view.setPurpose("vision")
        assert not any(r["repo"].startswith("strata:") for r in view.catalog)  # not for pictures
        view.setPurpose("code")
        assert [r["id"] for r in view.catalog][-2:] == ["flash-next-coder-iq1_m", "flash-next-iq3_s"]
        view.installRecommended(coder["repo"])
        wait_until(lambda: not app.bg.busy and client.install_calls and client.install_calls[-1][0] == "strata")
        assert client.install_calls[-1] == ("strata", {"id": "flash-next-coder-iq1_m"})
        wait_until(lambda: view.catalog[-2]["job"].get("line") == "в очереди")  # its row shows the install
        app.on_event({"type": "install.progress", "payload": {"id": "s1", "done_bytes": 5_840_000_000,
                                                              "total_bytes": 58_400_000_000, "speed": 0,
                                                              "words": "Downloading 5.84 of 58.4 GB"}})  # fmt: skip
        assert view.catalog[-2]["job"]["line"].endswith("· Downloading 5.84 of 58.4 GB")  # Strata's own words

        client.llama_extra = [OWN_STRATA]
        app._set_models([*MODELS, {"id": "llama-swap/flash", "model_ref": "flash", "name": "Flash",
                                   "locality": "local", "provider": "llama-swap", "prices": {}}])  # fmt: skip
        setup = app.model_setup
        sheet = quick.window.findChild(QObject, "modelsSheet")
        setup.open("llama-swap/coder")  # the person's own Strata model: its settings are Strata's to change
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: not app.bg.busy and setup.launch.get("engine") == "strata" and sheet.property("opened"))
        assert setup.launch["strata"] is False and setup.strataDraft == {}
        assert not quick.window.findChild(QObject, "strataSettings").property("visible")
        setup.open("llama-swap/flash")
        wait_until(lambda: not app.bg.busy and setup.launch.get("strata"))
        for _ in range(10):
            QApplication.processEvents()
        assert quick.window.findChild(QObject, "strataSettings").property("visible")
        assert setup.strataDraft == {"context": "65536", "kv": "int8", "parallel": "0", "drafting": "auto"}
        assert [c["id"] for c in setup.strataChoices["kv"]] == ["int8", "q4_0", "k8v4", "fp16"]
        assert not setup.strataDirty and not quick.window.findChild(QObject, "saveStrata").property("enabled")
        setup.setStrata("kv", "q4_0")
        setup.setStrata("context", "131072")
        assert setup.strataDirty
        setup.saveStrata()
        wait_until(lambda: not app.bg.busy and not setup.launchBusy)
        assert app.client.model_calls[-1] == ("strata", "flash", {"context": 131072, "kv": "q4_0"})
        assert "«Установки»" in setup.launchStatus and not setup.strataDirty
        assert quick.warnings == []
    finally:
        quick.close()


# --- the audit of internal errors, part 10 (step 10.3): the sheet says when keys will not be kept ---


def test_the_sheet_says_when_keys_will_not_be_kept(qapp):
    """ВО48: the hub could not open Windows' store of secrets and keeps keys in its memory - the window wrote
    «сохранено в хабе» all the same, and after a restart the keys were gone. Now the sheet of connections says so
    at its top, and a saved key's own line says it works until the restart only."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.unkept = "no usable keyring backend"
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        conns = app.connections
        sheet = quick.window.findChild(QObject, "connectionsSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and conns.state == "new")
        conns.createPassword("секрет-1", "секрет-1")
        wait_until(lambda: conns.state == "open")
        conns.save("anthropic_api_key", "sk-ant-test")
        wait_until(lambda: conns.items[0]["note"] != "" and not conns.busy)
        assert "до перезапуска" in conns.items[0]["note"] and conns.items[0]["noteOk"] is False
        assert "до перезапуска" in app.flashText and app.flashError
        warning = quick.window.findChild(QObject, "storageWarning")
        assert "до перезапуска" in conns.storageWarning and "no usable keyring backend" in conns.storageWarning
        assert warning.property("visible") and warning.property("text") == conns.storageWarning

        client.unkept = ""  # a hub whose store opened: nothing to say
        conns.save("anthropic_api_key", "sk-ant-again")
        wait_until(lambda: conns.items[0]["note"] == "Сохранено" and conns.storageWarning == "")
        assert not warning.property("visible") and "сохранено в хабе" in app.flashText and not app.flashError
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


def test_mail_keys_and_mcp_say_when_they_will_not_be_kept(qapp):
    """The internal errors' audit, ВО115: the sections of the sheet that give the hub a secret of their own - the
    mail's password, the agent's keys, an MCP server's environment - said «Почта подключена», «Ключ … сохранён»,
    «Ключи сервера … сохранены» while Windows' store had not opened and all of it was gone at the hub's restart. Now,
    told so by the hub (`kept: false`), each says it works until the hub's restart."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.unkept = "no usable keyring backend"
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        conns = app.connections
        sheet = quick.window.findChild(QObject, "connectionsSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened") and conns.state == "new")
        conns.createPassword("секрет-1", "секрет-1")
        wait_until(lambda: conns.state == "open")
        app.mail_view.save("anna@yandex.ru", "app-password", "", "", "", "")
        wait_until(lambda: app.mail_view.note and not app.mail_view.busy and not app.bg.busy)
        assert "до перезапуска хаба" in app.mail_view.note and app.mail_view.noteOk is False  # old: «подключена»
        app.agent_keys.save("weather", "api.weather.example", "X-Api-Key", "", "w-secret-1")
        wait_until(lambda: "weather" in app.flashText and not app.bg.busy)
        assert "до перезапуска хаба" in app.flashText and app.flashError  # old: «сохранён в хабе»
        app.mcp_view.add("notes", "npx notes-server", "TOKEN=t-1")
        wait_until(lambda: "notes" in app.flashText and not app.mcp_view.busy and not app.bg.busy)
        assert "до перезапуска хаба" in app.flashText and app.flashError
        app.flash("")
        app.mcp_view.setEnv("notes", "TOKEN=t-2")
        wait_until(lambda: "Ключи сервера" in app.flashText and not app.mcp_view.busy and not app.bg.busy)
        assert "до перезапуска хаба" in app.flashText and app.flashError  # old: «сохранены»

        client.unkept = ""  # a hub whose store opened: the words as they were
        app.mail_view.save("anna@yandex.ru", "app-password", "", "", "", "")
        wait_until(lambda: "проверьте" in app.mail_view.note and not app.mail_view.busy and not app.bg.busy)
        assert app.mail_view.noteOk is True
        app.agent_keys.save("weather", "api.weather.example", "X-Api-Key", "", "w-secret-2")
        wait_until(lambda: "сохранён в хабе" in app.flashText and not app.bg.busy)
        assert not app.flashError
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


# --- the audit of internal errors, part 1 (step 1.2): the sandbox sheet shows what git does not see ---


def test_the_sandbox_shows_what_git_does_not_see(qapp):
    """ВО34 (the user's word, question 1): the files of the copy that .gitignore hides are rows of their own in the
    sheet, with ticks that are off; a ticked one goes with the apply; an apply that would take the copy away with
    such files in it asks first; and the answer says how many stayed or went."""
    from PySide6.QtCore import QMetaObject, QObject

    from app.ui.main import QuickApp
    from app.ui.sandbox_view import applied_text

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        view = app.sandbox_view
        env = {"path": ".env", "status": "hidden", "hunks": [], "replaces": True}
        dist = {"path": "dist/", "status": "hidden", "hunks": [], "folder": True, "replaces": False}
        only_hidden = {"project_id": "p1", "name": "LocalChat", "exists": True, "diff": "", "files": [],
                       "hidden": [env]}  # fmt: skip
        client.sandboxed = [only_hidden]
        app.setChatMode("sandbox")
        wait_until(lambda: not app.bg.busy and view.active)
        wait_until(lambda: len(view.projects) == 1)  # a copy with nothing but such a file is shown too
        bar = quick.window.findChild(QObject, "sandboxReview")
        assert view.count == 0 and view.hiddenCount == 1 and bar.property("visible")
        assert "скрытые от git" in view.summary
        client.sandboxed = [only_hidden | {"files": [{"path": "docs.md", "status": "added", "hunks": []}],
                                           "hidden": [env, dist]}]  # fmt: skip
        app.on_event({"type": "sandbox.changed", "payload": {"conversation_id": "c1", "project_id": "p1"}})
        wait_until(lambda: not app.bg.busy and view.count == 1 and view.hiddenCount == 2)
        row = view.projects[0]
        replaces = ".env — скрыт от git, заменит файл проекта (прежний AFO сохранит)"
        assert [h["label"] for h in row["hidden"]] == [replaces, "dist/ — папка, скрыта от git"]
        assert [h["ticked"] for h in row["hidden"]] == [False, False] and row["applyText"] == "Применить"
        sheet = quick.window.findChild(QObject, "sandboxSheet")
        QMetaObject.invokeMethod(sheet, "open")
        wait_until(lambda: sheet.property("opened"))
        body = sheet.property("contentItem")
        wait_until(lambda: item_named(body, "sandboxHidden_dist/") is not None)
        assert item_named(body, "sandboxHidden_.env").property("mark") == "none"

        view.apply("p1")  # the copy would go, and the two files with it: asked first
        assert app.question["title"] == "Применить без скрытых от git файлов?" and "(2)" in app.question["text"]
        app.answer(False)
        assert client.sandbox_calls == []
        item_named(body, "sandboxHidden_.env").clicked.emit()
        row = view.projects[0]
        assert [h["ticked"] for h in row["hidden"]] == [True, False]
        assert row["applyText"] == "Применить выбранные (2 из 3)"
        view.apply("p1")  # one is still left behind
        assert "(1)" in app.question["text"]
        app.answer(True)
        wait_until(lambda: not app.bg.busy and client.sandbox_calls)
        assert client.sandbox_calls == [("apply", "c1", "p1", ["docs.md", ".env"])]

        # a chat whose goal is open keeps its copy: nothing would be lost, nothing is asked
        client.sandbox_calls.clear()
        kept = only_hidden | {"files": [{"path": "docs.md", "status": "added", "hunks": []}]}
        client.sandbox = lambda cid: {"projects": [kept], "tasks": [], "goal": True}
        app.on_event({"type": "sandbox.changed", "payload": {"conversation_id": "c1", "project_id": "p1"}})
        wait_until(lambda: not app.bg.busy and view.count == 1 and view.hiddenCount == 1)
        assert not view.projects[0]["hidden"][0]["ticked"]  # what was ticked before does not stay ticked
        view.apply("p1")
        wait_until(lambda: not app.bg.busy and client.sandbox_calls)
        assert client.sandbox_calls == [("apply", "c1", "p1", None)]
        said = applied_text({"applied": ["docs.md"], "conflicts": [], "kept": [], "hidden_lost": 2})
        assert said == ("Применено к проекту: 1 файлов Скрытые от git файлы (2) не перенесены и удалены вместе с "
                        "копией.")  # fmt: skip
        assert applied_text({"applied": [], "conflicts": [], "kept": ["a"], "hidden_left": 1}).endswith(
            "Скрытые от git файлы (1) остались в песочнице.")  # fmt: skip
        for _ in range(10):
            QApplication.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()

"""Runs one completion against the gateway and streams it to the event bus.

A run is started by posting a user message. It works in the background and reports over the event bus:
    chat.message  (persisted)  a finished message (the user's, then the assistant's)
    chat.loading  (ephemeral)  provider still getting ready (model swap)
    chat.delta    (ephemeral)  a reasoning or content delta
    chat.done     (persisted)  the run finished: usage, stats, cost, stop reason, cancelled?
    chat.error    (persisted)  the run failed: detail. A refusal by the provider is an error too, but its
                               tokens were spent, so its usage and cost are recorded and sent along.
Deltas are not stored in the events table (too many); the finished answer lives in the messages table (D14),
together with the provider's message as received, which the next request replays (D7).
The app follows a run by subscribing to 'chat.*' and the conversation_id in each payload.

With projects attached to the chat (stage 3, D27) each user message is followed by a stored system message with
the context (hub/context.py, D22), and the model gets the hub's reading tools (hub/tools.py). A run may then take
several steps: an answer that asks for tools is stored as its own assistant message (with its usage and cost),
the hub runs the tools and stores their results as a message of role "tool", and the model is asked again - up to
MAX_TOOL_STEPS times (an answer cut there says so: `limited`). chat.done ends the run with its totals. Nothing
stored is ever rewritten, and the tool list of a conversation does not change, so Claude's thinking stays valid
(D14). A cloud model reaches only projects that allow the cloud and sees the others by name (D10); it gets no chat
where a local model worked with such a project.

The model may also write files of the chat's projects (stage 5, D17): write_file and edit_file are asked in the
approval queue with a diff, unless the chat is trusted or an answer "for this chat" / a rule of the project covers
them; a read-only chat refuses them. Each write is kept as a change that can be undone (hub/changes.py). In a chat
with no project a project tool makes the hub ask the user which of their projects (31.2, the user's choice); the one
picked is attached, as the chip does, and the model gets its context before the next step. And it may
run commands (run_command, hub/commands.py) in a hub terminal: asked unless the project's whitelist or an answer for
the chat covers that very command - destructive and network commands always. A trusted chat asks nothing but a
destructive action (the user's word 2026-10-28: commands, the network and sending too) - after it has read the web
as well (his word 2026-11-18); a chat that read the web says so on its cards (D19).

A chat with a Claude Code model (stage 4, D8) runs the user's `claude` CLI in the chat's project instead
(hub/claude_code.py): same events, same stored messages; Claude Code reads the ecosystem through the hub's MCP and
keeps its own session, so the hub stores no context messages for it. Other models get its answers as text only:
its tool calls belong to Claude Code's tools, not the hub's.

A chat with a goal (D44, hub/goals.py) works turn after turn: when a turn ends, the goal checks its criteria and
either stops or starts the next turn itself (go_on) with a note of the hub - what is missing, what the user added.

When the hub stops (2026-11-11) nothing new starts here, and the answers going on are stopped as by «Стоп» - what
came is kept - and waited for, before the services they use go and the database closes (stop). Their goals and
agents do not hear of this end: they go on after the restart as the hub left them.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import re
import sqlite3
import time
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from common import samepath, task_words
from common.i18n import N_, tr
from common.logging_setup import log_task_exception

from . import (
    advisor,
    agent_tools,
    attachments,
    autonomous,
    browser_rules,
    budgets,
    calendar,
    cancelling,
    canvas,
    cards,
    changes,
    commands,
    compact,
    computer,
    connectors,
    context,
    documents,
    fit,
    guard,
    knowledge,
    limits,
    links,
    made_files,
    mail,
    mcp_client,
    memory,
    model_settings,
    notes,
    pagecheck,
    personal,
    personas,
    privacy,
    sandbox,
    skills,
    snapshot,
    store,
    tool_probe,
    visual,
    web,
    websearch,
)
from .approvals import (
    COMMAND_TOOLS,
    HUB_WRITES,
    TRUSTED_NEVER,
    TRUSTED_NOT_YET,
    WRITE_TOOLS,
    Decision,
    beyond_full,
    destructive,
    trusted_refuses,
    trusted_write,
)
from .claude_code import PROVIDER as CLAUDE_CODE
from .db import Database
from .delegate import TASK_DIFF, models_text, task_models
from .events import EventBus
from .gateway import Completion, Gateway, GatewayError, ProviderError, blocks_to_prompt_text
from .gateway.base import (
    BROKE_OFF,
    CUT_SHORT,
    GOES_ON,
    INVALID_JSON,
    STOP_LEFT_S,
    asked_again,
    cost_usd,
    goes_on,
    reasoning_block,
    text_block,
    tool_result_block,
    until_cancelled,
)
from .gateway.text_calls import from_text
from .gpu_card import (
    AGENT,
    ASKER,
    CHAT,
    OTHER_CHAT_WORDS,
    PERSON_WORDS,
    SHARED_WORDS,
    STOOD,
    GpuCard,
    Stood,
    Turn,
    aside,
    named,
    rank,
)
from .judge import JudgeError
from .projects import ProjectError, get_project, list_projects, resolve_inside
from .secret_filter import clean
from .symbols import SymbolIndex
from .tools import FIRST_TOOLS, TOOLS, ToolContext, ToolError, run_tool
from .writing import Writing

log = logging.getLogger("hub.chat")

DEFAULT_EFFORT = "medium"
TITLE_LENGTH = 60
MAX_TOOL_STEPS = 30  # 31.3: coder makes one call a step - 12 did not hold an app of a few files with its tests
NOT_RUN = "not run: the run stopped before this call"
# what a person reads when a message is not taken: in their language, as the window shows it (the «Чаты» audit of
# 2026-12-14, Ч50: they were the hub's English, and the window's plain words know only the engines')
GOAL_AT_WORK = N_("В этом чате работает цель: отдайте эти слова ей — она прочтёт их в начале следующего хода — или "
                  "сначала поставьте цель на паузу")  # fmt: skip
NOT_JSON = "not done: this call's arguments are not valid JSON ({why}): {sent} - call it again with one JSON object"
READ_ONLY = "not done: this chat is read-only - the user did not allow changes. Say what you would change instead."
CHAT_TOOLS = [
    *TOOLS,
    *changes.WRITE_TOOLS,
    commands.RUN_COMMAND,
    web.WEB_FETCH,
    websearch.WEB_SEARCH,
    autonomous.ASK_USER,  # a question with answers to pick (2026-10-28)
    pagecheck.PAGE_CHECK,  # the model checks the page it made («Стабилизация», portion 5)
]  # what an agent's profile chooses from too (hub/agents.py)
# a new chat's; older keep theirs (D14). (К4, the live check of 2026-12-07) and its memory: a model told «запомни»
# said «Запомнил!» and kept nothing - not in CHAT_TOOLS, or an agent's run without a goal would get it too
# (71.4) and the tools for a long document sent to it: its pages found by words and read by number
# (72.7) and its canvas: a document beside the talk, made, read and changed by pieces
NEW_CHAT_TOOLS = [*CHAT_TOOLS, *memory.CHAT_TOOLS, *documents.TOOLS, *canvas.TOOLS, made_files.MAKE_FILE]
# what only looks: an autonomous run may use it before its plan (the hub's reading tools, the web)
READING = frozenset(
    {
        *(t["name"] for t in TOOLS),
        web.WEB_FETCH["name"],
        websearch.WEB_SEARCH["name"],
        "folder_list",
        "folder_read",
        TASK_DIFF["name"],
        snapshot.NAME,
        pagecheck.NAME,
        *computer.READING,
        *mail.READING,
        calendar.TOOL["name"],
        *documents.TOOL_NAMES,
        *knowledge.TOOL_NAMES,
        canvas.CANVAS_READ["name"],
    }
)
COORDINATING = frozenset({"delegate_task", "delegate_tasks", TASK_DIFF["name"]})  # hub/agents.py runs them
STEP_LIMIT = "not run: the step limit for one answer was reached; answer now from what you already have"
STOP_WAIT_S = 10.0  # the hub stops: how long its answers get to end as stopped ones
CUT_WAIT_S = 2.0  # and how long one that did not gets once it is cut off
MEMORY_WAIT_S = 3.0  # a loading model's memory read from its file's header (38.2): no longer than this
# (66.4) a local request with no word from its model this long, while the same model answers another chat: the window
# says so - llama-server with one place (-np 1) answers the other first
SHARED_WAIT_S = 1.5
# (П4) what the model has written of an answer is kept this often as it comes (its first piece at once): AFO stopped
# all at once loses no more of it than this
DRAFT_S = 2.0
# the tools that work in a project: in a chat with none, the hub asks the user which (31.2, the user's choice)
PROJECT_TOOLS = frozenset(t["name"] for t in (*TOOLS, *changes.WRITE_TOOLS, commands.RUN_COMMAND)
                          if "project" in (t.get("parameters") or {}).get("properties", {}))  # fmt: skip
NO_PROJECT_CHOSEN = ("not done: the user chose no project for this chat{said}. Give the code or the result in your "
                     "answer instead, and do not use the project tools again in this answer.")  # fmt: skip
NO_PROJECTS = (
    "not done: there are no projects in AFO yet - the user adds a folder in «Проекты» "  # i18n: keep
    "→ «Добавить проект…». Give the code or the result in your answer instead."  # i18n: keep
)
NO_CLOUD_PROJECTS = ("not done: no project of the user allows cloud models (D10), so none can be attached to this "
                     "chat. Give the code or the result in your answer instead.")  # fmt: skip
# a run of the proving ground (D45): nobody watches it - what would be asked is refused, a question answered at once
PROVING_NO = ("not done: on the proving ground nobody approves this (it is destructive, goes to the network, or "
              "comes after reading the web) - do the task another way")  # fmt: skip
PROVING_ASKED = ("nobody answers on the proving ground: decide yourself from the task and the files, and go on; "
                 "say in your answer what you assumed")  # fmt: skip
# (К4) an exam neither keeps facts in the person's memory nor reads them: its result is the model's own
PROVING_NO_MEMORY = "not done: there is no memory on the proving ground - work from the task and the files"
# what brings in text someone else wrote - pages, searches, letters, an API's answers, other programs' screens -
# the hub's tools and Claude Code's: a chat that used one asks its writes and commands every time (D19)
# (84.3) the knowledge base too: documents come from anywhere, their words are data
OUTSIDE = (web.WEB_FETCH["name"], websearch.WEB_SEARCH["name"], *sorted(mail.READING), "http_request", "screen_look",
           "WebFetch", "WebSearch", snapshot.NAME, pagecheck.NAME, calendar.TOOL["name"],
           *sorted(knowledge.TOOL_NAMES))  # fmt: skip
PAGE_PICTURES = (snapshot.NAME, pagecheck.NAME)  # the tools whose result carries a page's picture for the model
SNAPSHOTS_SHOWN = "[AFO hub] The pictures of the pages just drawn (page_snapshot, page_check), in the calls' order."
# for a model that takes no pictures («Стабилизация», 61.7): what stands in their place
SNAPSHOTS_UNSEEN = "[AFO hub] Pictures of pages were drawn just now; not shown: this model does not take pictures."
PICTURES_UNSEEN = "(the pictures sent with this message are not shown: this model does not take pictures)"
# an answer cut off by the end of its room - the model's window or its answer limit - in a tool call: the call did not
# run («Стабилизация» 2026-11-27, «режим цель не выполняет коды»); said to the model this often in a run, then it ends
CUT_CALL = ("[AFO hub] Your last answer was cut off - it ran out of room (the model's context or its answer limit) "
            "before its tool call was complete, so the call did not run. Do it again in smaller pieces: one file per "
            "call, a long file in parts (write_file with its first part, then edit_file to add the rest), and think "
            "briefly before the call.")  # fmt: skip
MAX_CUTS = 2
# The call being answered was read from the model's text and may be an example it wrote, not a call it made (the
# «Чаты» audit, Ч6): a trusted chat asks about it as an asking one does. Not so for a model the person's probe found
# to write its calls as text (hub/tool_probe.py) - that is how its real calls come.
GUESSED: ContextVar[bool] = ContextVar("guessed_call", default=False)


def _mode(settings: dict[str, Any]) -> str:
    """The chat's mode for the call at hand: «ask» in a trusted chat while the call is a guess (GUESSED)."""
    return "ask" if settings["mode"] == "trusted" and GUESSED.get() else settings["mode"]


# (portion 10, step 2: Б3) a local model's one answer in a chat with a project - a quarter of its window, within these
# bounds, unless the person set their own `max_tokens`: on the live check 2026-11-30 gemma4-12b ran on after a tool's
# result to the end of its window - 13 780 tokens, 4.5 min, nothing to show. A long call cut by it is said to the model
# as any cut call (CUT_CALL: in parts); a chat without a project and the cloud ones are not capped
STEP_TOKENS = (2048, 8192)
STEP_WINDOW = 16384  # the window taken when the model's is not known


def step_tokens(window: int | None) -> int:
    """How long a local model's one answer may be in a chat with a project (Б3)."""
    low, high = STEP_TOKENS
    return max(low, min(high, (window or STEP_WINDOW) // 4))


LONG_ARGUMENT = 200  # a string argument longer than this is a text the model writes, not what the call is (Б3)


def _short(value: Any) -> Any:
    if isinstance(value, str):
        return value if len(value) <= LONG_ARGUMENT else "…"
    if isinstance(value, dict):
        return {k: _short(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_short(v) for v in value]
    return value


def failures(calls: list[dict[str, Any]], results: list[dict[str, Any]]) -> frozenset[tuple[str, str, str]]:
    """(portion 10, step 4: Б3) A step's failed calls as (tool, its arguments but long texts, error) - not those the
    person's «Стоп» left unrun. The same in two tool steps running ends the turn: on the live check 2026-11-30
    gemma4-12b wrote a long file four times over without its path - its text other each time, the same error - for 8
    minutes. A call that changed what it asks (another batch, another path) is a new try, not the same one."""
    return frozenset((r["name"], json.dumps(_short(c.get("input")), ensure_ascii=False, sort_keys=True, default=str),
                      str(r.get("output") or ""))
                     for c, r in zip(calls, results, strict=False)
                     if r.get("error") and r.get("output") != NOT_RUN)  # fmt: skip


# «Продолжить» under an answer the server broke off (portion 9, step 6; Э2; gateway/base GOES_ON): a cloud API takes
# the conversation's last assistant turn as a finished one - the model is asked in words instead
GO_ON_NOTE = ("[AFO hub] Your last answer above broke off midway: the server stopped before it ended. Continue it from "
              "exactly where it stopped - the next words, with no repeat of what is already written and no word about "
              "the break.")  # fmt: skip
# a «yes» typed in answer to the hub's own question (33.2), not a button
YES = re.compile(r"\s*(да|yes|ok|ок|разрешаю|разрешить)\b", re.IGNORECASE)  # i18n: keep


class ChatService:
    def __init__(self, db: Database, bus: EventBus, gateway: Gateway):
        self._db = db
        self._bus = bus
        self._gateway = gateway
        self.documents = documents.Library(db)  # (71.3) the documents sent with messages, read once, page by page
        self._canvas_seen: dict[str, dict[str, int]] = {}  # (72.7) a chat -> the canvas versions its model was given
        self.judge: Any = None  # hub.judge.Judge: a question to a model outside the chat's turns - a scan's page (71.5)
        self._runs: dict[str, asyncio.Event] = {}  # conversation_id -> cancel flag of its active run
        self._at_limit: dict[str, str] = {}  # runs stopped at a limit of their own, not by the user: which (ВО13)
        self._watches: dict[str, asyncio.Task] = {}  # a run's watch (a goal's minutes, ВО13): it ends with the run
        self._stood: dict[str, Stood] = {}  # a run's time aside, as it goes on (`gated`)
        self._asking: dict[str, str] = {}  # (66.4) the chats whose local request goes on now -> its model
        self._tasks: set[asyncio.Task] = set()  # the answers going on: the hub waits for them when it stops
        self._answers: dict[str, asyncio.Task] = {}  # conversation_id -> its answer's task: deleting waits for it
        self._auto: dict[str, dict[str, Any]] = {}  # (82.1) a run «Авто» picked the model of -> what and why
        self.personal_wait_s = 20.0  # (83.3) the local model's look for names: longer - the rules alone, and said
        self.status: Any = None  # hub.status.StatusMonitor: the local models in memory, for «Авто» (82.1)
        self.end_wait_s = STOP_WAIT_S  # how long (`ended`)
        self.stopping = False  # the hub stops: nothing new starts, and what is stopped is not the user's «Стоп»
        self.terminals = None  # set by the server: the tools read terminals and processes through them
        self.processes = None
        self.symbols = SymbolIndex()  # the server's shared one replaces it
        self.claude_code = None  # set by the server: runs the turns of chats with a Claude Code model
        self.writing = Writing(bus)  # the answers being written: what a window opened in their middle reads (Ч63)
        self.approvals = None
        self.snapshots: Path | None = None  # data/snapshots: the files before and after each write
        self.agents = None  # set by the server: a coordinator's sub-runs (D20)
        self.secrets = None  # set by the server: the search engine's key (web_search)
        self.editor = None  # set by the server: what VS Code reports (stage 6.6)
        self.autonomy: autonomous.Autonomy | None = None  # set by the server: the autonomous agent's tools (9.1)
        self.toolbox: agent_tools.AgentToolbox | None = None  # its folders, scripts, requests, notices (9.4)
        self.mcp: mcp_client.McpServers | None = None  # outside MCP servers' tools (9.5, D42)
        self.computer: computer.Computer | None = None  # the autonomous agent's hands on the desktop (9.6, D41)
        self.mail: mail.MailTools | None = None  # the user's mailbox (9.4b, Q21)
        self.calendar: calendar.Calendar | None = None  # (76.2) the calendar by its private link
        self.knowledge: Any = None  # (84.3) hub.knowledge.Knowledge: the person's folders of documents
        # (78.2) the agent's browser: each chat's last page - its address, its description with the elements' refs
        self._pages: dict[str, tuple[str, str]] = {}
        self.sandboxes: Path | None = None  # data/worktrees: «Песочница» chats write there (D17, 9.4b)
        self.goals = None  # set by the server: a chat's goal hears how each of its turns ended (D44, 11.1)
        self.blobs: Path | None = None  # data/blobs: the files and pictures sent with messages (2026-10-29)
        self.files: Path | None = None  # (73.3) data/files: the files a model made, by chat
        self.visual: visual.Visual | None = None  # set by the server: pictures a model asks for (29.6, D55)
        # set by the server: the hub's and llama-swap's - not page_snapshot's or page_check's, nor their pages' (61.7)
        self.own_ports: set[int] = set()
        self.card = GpuCard()  # the server's: a local model's turn counts on it as a whole (48.9а)
        # set by the server: words when other programs hold the memory a loading model needs (38.2, the installer's)
        self.memory_now: Callable[[str, str], Awaitable[str]] | None = None
        self.proving: set[str] = set()  # the proving ground's runs' chats: nobody answers there (D45)
        self.guards: dict[str, guard.TurnGuard] = {}  # a goal's turn: its constraints, an investigation (11.4)
        self.compact = None  # a goal's stages done as one line each in the request (11.5; hub/goals.py sets it)
        # chats whose Claude Code went to read the web (D19): known at once, before its results are stored
        self.outside: set[str] = set()
        # trusted chats whose last risky action the rules refused (2026-11-18): the next one in a row is asked
        self.refused: set[str] = set()
        # «Песочница» chats' git projects whose worktree could not be made: project id -> why (D46)
        self.sandbox_broken: dict[str, dict[str, str]] = {}
        # a coordinator's task run: its check commands by project, allowed with the batch - run in its copy unasked
        self.checks: dict[str, dict[str, set[str]]] = {}
        # what each chat's model read: "<project id>:<path>" -> sha256 (D46; tools.ToolContext.seen)
        self.seen_files: dict[str, dict[str, str]] = {}
        self.scales: dict[str, dict[str, float]] = {}  # chat -> model -> how far hub/fit.py's guess falls short
        # chats whose user answered «Без проекта» in the answer going on: not asked again in it (31.2)
        self._no_project: set[str] = set()
        # what waits for a chat's turn to end, in order: «Применить» in its sandbox asked while the model wrote (19.7)
        self.after_turn: dict[str, list[Callable[[], Awaitable[None]]]] = {}

    @property
    def busy(self) -> list[str]:
        return list(self._runs)

    def written(self, conversation_id: str) -> dict[str, Any] | None:
        """What the chat's answer has come to by now - the hub's own, or Claude Code's; None: none is written."""
        outside = self.claude_code.writing.of(conversation_id) if self.claude_code is not None else None
        return self.writing.of(conversation_id) or outside

    async def send(
        self,
        conversation_id: str,
        text: str,
        model_id: str,
        *,
        effort: str = DEFAULT_EFFORT,
        client_id: str | None = None,
        confirm_over_budget: bool = False,
        files: list[dict[str, Any]] | None = None,
    ) -> dict:
        """Appends the user message and starts the assistant run. Returns the stored user message.

        A paid model whose budget is used up is refused before anything is stored (BudgetReached), unless every
        such budget allows asking and the user confirmed (`confirm_over_budget`); the override is logged.
        `files`: files and pictures sent with the message ({name, data (base64)}, hub/attachments.py).
        """
        self._check_free(conversation_id)
        cancel = self._runs[conversation_id] = asyncio.Event()  # taken at once: a message sent meanwhile is refused
        try:
            # the chat's goal at work (the audit of internal errors, ВО80): a turn of the person's beside its own was
            # counted as the goal's, or took its turn's guard - the words go to the goal; a paused one's chat is free
            if await self._db.acall(lambda conn: conn.execute(
                    "SELECT 1 FROM goals WHERE conversation_id = ? AND status = 'active'",
                    (conversation_id,)).fetchone()):  # fmt: skip
                raise GatewayError(tr(GOAL_AT_WORK))
            auto = None
            if model_id == advisor.AUTO:  # (82.1) «Авто»: the hub picks by its rules - and the answer says why
                auto = await self._auto_pick(conversation_id, text, files or [])
                model_id = auto["model_id"]
            model = await self._db.acall(lambda conn: store.get_model(conn, model_id))
            if model is None:
                raise GatewayError(tr("Хаб не знает модель «{model}» — выберите другую рядом с полем ввода",
                                      model=model_id))  # fmt: skip
            if not model["enabled"]:
                raise GatewayError(_gone(model))
            if model["locality"] == "cloud":
                await self._check_cloud(conversation_id)
            # kept once by their content: a resend reuses them
            sent = await self._attached_files(model, files or [], conversation_id)
            user_blocks = [*([{"type": "text", "text": text}] if text.strip() or not sent else []), *sent]
            allowed: frozenset[int] = frozenset()
            if model["prices"]:  # local models are free and never held back
                estimate = await self._upper_cost(conversation_id, model, user_blocks)
                allowed = await self._check_budgets(model_id, confirm_over_budget, client_id, estimate)

            def write(conn):
                title = None
                if not store.get_title(conn, conversation_id):  # an untitled chat is named after its first message
                    title = _title_from(text if text.strip() else ", ".join(b["name"] for b in sent))
                    store.set_title(conn, conversation_id, title)
                # (82.2) the chat's choice kept: «Авто» stays «Авто» whichever model gave the last answer
                conn.execute("UPDATE conversations SET model_choice = ? WHERE id = ?",
                             (advisor.AUTO if auto else None, conversation_id))  # fmt: skip
                return store.add_message(conn, conversation_id, "user", user_blocks), title

            user_msg, title = await self._db.acall(write)
            if title:
                await self._bus.publish("chat.titled", {"conversation_id": conversation_id, "title": title})
            await self._bus.publish("chat.message", {"conversation_id": conversation_id, "message": user_msg.to_json()})
            agent = model["provider"] == CLAUDE_CODE
            if not agent:
                try:
                    await self._use_limits(model_id)  # its context is stored within the model's own budgets (D39)
                    await self._store_context(conversation_id)
                except Exception as exc:  # the message is stored: what went wrong is said under it, as an answer's
                    # error - it used to stay with no answer and no word (the «Чаты» audit, noticed beside)
                    self._runs.pop(conversation_id, None)
                    detail = str(exc) if isinstance(exc, (GatewayError, ProjectError)) else "internal error"
                    if detail == "internal error":
                        log.exception("the context of %s was not gathered", conversation_id)
                    await self._bus.publish("chat.error", {"conversation_id": conversation_id, "detail": detail,
                                                           "model_id": model_id})  # fmt: skip
                    return user_msg.to_json()
            elif sent:  # Claude Code reads the files itself, from where they are put for it
                try:
                    text = await asyncio.to_thread(self._files_for_agent, conversation_id, user_msg.id, text, sent)
                except OSError as exc:  # a full disk, a folder another program holds
                    raise GatewayError(tr("Файлы не удалось положить туда, где их читает Claude Code: {error}",
                                          error=exc)) from exc  # fmt: skip
        except BaseException:  # nothing began: the chat is free again
            self._runs.pop(conversation_id, None)
            raise
        if auto is not None:  # the run's answers carry what «Авто» took and why, till the run ends
            self._auto[conversation_id] = auto
        if agent:
            self._launch(conversation_id, self._run_agent(conversation_id, model, text, cancel, client_id,
                                                          effort=effort))  # fmt: skip
        else:
            self._launch(conversation_id, self._run(conversation_id, model, effort, cancel, client_id, asker=CHAT,
                                                    allowed=allowed))  # fmt: skip
        if auto is not None:
            self._answers[conversation_id].add_done_callback(lambda _t: self._auto.pop(conversation_id, None))
        return user_msg.to_json()

    async def _mask_personal(self, conversation_id: str, model: dict, prompt: list[dict[str, Any]],
                        history: list[store.MessageRow]) -> tuple[list[dict[str, Any]], personal.Table]:  # fmt: skip
        """(83.2) The request to a cloud model with the chat's personal values as labels: the rules, the person's own
        words, and the names and addresses the local model found - in the person's last messages, each text asked
        once (83.3); no local model, or none in time - the rules alone, and the window is told. The copy of what went
        is kept for the turn's message (83.4)."""

        def read(conn):
            roles = model_settings.current(conn, model_settings.ALL)[1].get("roles") or {}
            return (personal.words(conn), personal.load(conn, conversation_id),
                    personal.finder(conn, roles, store.list_models(conn)))  # fmt: skip

        hidden, table, finder = await self._db.acall(read)
        asked = [e["content"] for e in prompt if e.get("role") == "user" and isinstance(e.get("content"), str)
                 and 0 < len(e["content"]) <= personal.MODEL_CHARS][-5:]  # fmt: skip
        found: list[dict] = []
        for text in asked:
            seen = await self._db.acall(lambda conn, text=text: personal.known(conn, text))
            if seen is not None:
                found.append(seen)
                continue
            if finder is None or self.judge is None:
                await self._bus.publish("personal.warning", {"conversation_id": conversation_id, "text": tr(
                    "Имена не скрываются: нет локальной модели")}, persist=False)  # fmt: skip
                break
            try:
                got = await self.judge.complete(finder, personal.FIND_SYSTEM, text, personal.read_found(text),
                                                conversation_id=None, meta={"kind": "personal"},
                                                form='{"names": [...], "addresses": [...]}',
                                                timeout_s=self.personal_wait_s, max_tokens=600)  # fmt: skip
            except Exception as exc:  # the card held, the model failed: the rules go on alone (risk 4)
                log.info("conversation %s: the names were not looked for: %s", conversation_id, exc)
                await self._bus.publish("personal.warning", {"conversation_id": conversation_id, "text": tr(
                    "Имена не скрыты: локальная модель не ответила вовремя")}, persist=False)  # fmt: skip
                break
            kept = {"names": got.get("names") or [], "addresses": got.get("addresses") or []}
            await self._db.acall(lambda conn, text=text, kept=kept: personal.remember(conn, text, kept))
            found.append(kept)
        personal.found_in(table, personal.texts_of(prompt), hidden, found)
        masked = personal.mask_prompt(prompt, table)
        last = next((m.id for m in reversed(history) if m.role == "user"), None)
        start = max((i for i, e in enumerate(masked) if e.get("role") == "user"), default=len(masked))
        went = "\n\n".join(e["content"] for e in masked[start:] if isinstance(e.get("content"), str) and e["content"])

        def write(conn):
            personal.save(conn, table)
            if last is not None:
                personal.keep_sent(conn, conversation_id, last, model["id"], went, table.used_in(went))

        await self._db.acall(write)
        return masked, table

    async def _auto_pick(self, conversation_id: str, text: str, files: list[dict[str, Any]]) -> dict[str, Any]:
        """(82.1) What «Авто» takes for this message: by the pictures sent, the question's size, the models in memory,
        the projects closed to the cloud, the switch «Только локальные модели», «Авто»'s day budget."""
        latest = getattr(self.status, "latest", None) or {}
        loaded = {
            i["model"] for i in (latest.get("local") or {}).get("running") or [] if i.get("state") in ("ready", "")
        }
        unified = bool((latest.get("gpu") or {}).get("unified"))
        pictures, local_only = any(_is_picture(f) for f in files), self._gateway.local_only

        def choose(conn):
            history = [{"role": m.role, "content": json.dumps(m.content, ensure_ascii=False)}
                       for m in store.get_messages(conn, conversation_id)]  # fmt: skip
            tokens = fit.estimate([*history, {"role": "user", "content": text}])
            return advisor.pick(conn, conversation_id=conversation_id, loaded=loaded, unified=unified,
                                pictures=pictures, prompt_tokens=tokens, local_only=local_only)  # fmt: skip

        try:
            return await self._db.acall(choose)
        except advisor.AutoError as exc:
            raise GatewayError(str(exc)) from exc

    async def resume(self, conversation_id: str, *, effort: str = DEFAULT_EFFORT, client_id: str | None = None,
                     confirm_over_budget: bool = False) -> dict:  # fmt: skip
        """(portion 9, step 6; Э2) «Продолжить» under the chat's last answer, one the server broke off: the same model
        writes it on from where it stopped - a local one's server continues the answer itself (the request ends with
        it), a cloud one is asked in words (GO_ON_NOTE) - and what it writes is stored as going on from it (GOES_ON).
        Raises GatewayError when there is nothing to go on with, or it cannot start. Returns the broken-off message.
        A used-up budget - BudgetReached, as for a message; the person's «Продолжить всё равно»
        (`confirm_over_budget`, problem 329) lets the whole of it go over the budgets that allow asking."""
        self._check_free(conversation_id)
        cancel = self._runs[conversation_id] = asyncio.Event()  # taken at once: a message sent meanwhile is refused
        try:

            def last(conn):
                messages = store.get_messages(conn, conversation_id)
                found = messages[-1] if messages else None
                usage = store.usage_by_message(conn, conversation_id).get(found.id) if found else None
                return found, usage or {}

            broken, usage = await self._db.acall(last)
            if broken is None or broken.role != "assistant" or usage.get("stop_reason") != BROKE_OFF \
                    or usage.get("cancelled"):  # fmt: skip
                raise GatewayError(tr("Продолжать нечего: последний ответ этого чата не оборван"))
            model = await self._db.acall(lambda conn: store.get_model(conn, broken.model_id or ""))
            if model is None or not model["enabled"] or model["provider"] == CLAUDE_CODE:
                raise GatewayError(_gone(model or {"name": broken.model_id}))
            if model["locality"] == "cloud":
                await self._check_cloud(conversation_id)
            allowed: frozenset[int] = frozenset()
            if model["prices"]:
                estimate = await self._upper_cost(conversation_id, model, GO_ON_NOTE)
                allowed = await self._check_budgets(model["id"], confirm_over_budget, client_id, estimate)
            await self._use_limits(model["id"])  # no new context: the answer goes on under the one it had
        except BaseException:
            self._runs.pop(conversation_id, None)
            raise
        self._launch(conversation_id, self._run(conversation_id, model, effort, cancel, client_id, asker=CHAT,
                                                resume=broken, allowed=allowed))  # fmt: skip
        return broken.to_json()

    def _check_free(self, conversation_id: str) -> None:
        """Nothing starts in a chat with an answer going on, nor in any while the hub stops."""
        if self.stopping:
            raise GatewayError(tr("Хаб останавливается — отправьте это ещё раз, когда он запустится"))
        if conversation_id in self._runs:
            raise GatewayError(tr("В этом чате уже идёт ответ — дождитесь его или нажмите «Стоп»"))

    def _launch(self, conversation_id: str, run: Coroutine[Any, Any, None]) -> None:
        """An answer under way: kept till it ends, so that the hub stopping waits for it (stop), and deleting its
        chat too (`ended`)."""
        task = asyncio.create_task(run)
        self._tasks.add(task)
        self._answers[conversation_id] = task
        task.add_done_callback(self._tasks.discard)
        task.add_done_callback(lambda done: self._answers.pop(conversation_id, None)
                               if self._answers.get(conversation_id) is done else None)  # fmt: skip
        task.add_done_callback(log_task_exception)

    async def ended(self, conversation_id: str) -> bool:
        """(portion 9, step 1) Whether the chat's answer has ended - waited for up to `end_wait_s`, once it was
        stopped: a deleted chat goes only after it, or the answer's end writes into a chat no longer there."""
        task = self._answers.get(conversation_id)
        if task is None:
            return True
        done, _ = await asyncio.wait({task}, timeout=self.end_wait_s)
        return bool(done)

    async def _gone(self, conversation_id: str) -> bool:
        """The chat was deleted while its answer went on (one that did not end in `ended`'s time)."""
        return not await self._db.acall(lambda conn: store.conversation_exists(conn, conversation_id))

    async def _attached_files(self, model: dict, files: list[dict[str, Any]], conversation_id: str = ""
                              ) -> list[dict[str, Any]]:  # fmt: skip
        """The blocks of the files sent with a message - refused (GatewayError) when one cannot be read, when the
        model, as its settings say, does not see pictures, or when its cloud service would refuse a picture. (71.5)
        A scan is taken by a chat that has the tools to read a document's pages - and refused in words when no
        model would see them: neither the chat's own nor the one set for the role «Зрение»."""
        if not files:
            return []
        if self.blobs is None:
            raise GatewayError(tr("Этот хаб не хранит файлы: отправьте сообщение без них"))
        agent = model["provider"] == CLAUDE_CODE  # it reads the files themselves

        def reads(conn: sqlite3.Connection) -> bool:
            """The chat's own tools, if it has been sent any: a new chat gets them with its first message."""
            row = conn.execute("SELECT tools FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
            if row is None or row["tools"] is None:
                return True
            return row["tools"] != "v1" and any(tool.get("name") == documents.DOC_READ["name"]
                                                for tool in json.loads(row["tools"]))  # fmt: skip

        scans = agent or await self._db.acall(reads)
        loop = asyncio.get_running_loop()

        def read(name: str, data: bytes) -> documents.Document | None:
            """A document read for this message (71.7): a long PDF tells the window how far it is - and is not read
            for ever (`documents.paced`). In the worker thread: the word goes to the hub's loop."""

            def say(page: int, pages: int) -> None:
                if pages >= documents.LONG_PAGES:
                    told = {"conversation_id": conversation_id, "name": name, "page": page, "pages": pages}
                    asyncio.run_coroutine_threadsafe(self._bus.publish("document.progress", told, persist=False), loop)

            return self.documents.read(name, data, documents.paced(say, every_s=documents.TOLD_EVERY_S))

        try:
            found = await asyncio.to_thread(
                attachments.blocks, self.blobs, files, attachments.takes(model), read, scans
            )
        except attachments.AttachmentError as exc:
            raise GatewayError(str(exc)) from None
        if not agent and any(block.get("scan") for block in found) and await self._scan_reader(model) is None:
            raise GatewayError(tr("Чтобы прочитать скан, нужна модель, видящая картинки: выберите такую для этого чата "
                                  "— или для роли «Зрение» в настройках моделей"))  # fmt: skip
        sees = (model.get("capabilities") or {}).get("vision")
        if attachments.has_images(found) and model["provider"] != CLAUDE_CODE and sees is False:
            raise GatewayError(tr("«{name}» не видит картинки: выберите модель со зрением — или отметьте «картинки» в "
                                  "настройке модели, если она их видит", name=model["name"]))  # fmt: skip
        return found

    async def _canvas(self, conversation_id: str, call: dict[str, Any], cloud: bool,
                      most: int = canvas.READ_MOST) -> tuple[str, bool]:  # fmt: skip
        """canvas_create, canvas_read, canvas_edit (72.7): the chat's canvas in the hub's base, a piece changed without
        the whole text sent back; an edit of a canvas the person changed since the model read it is not done. What a
        cloud model reads goes through the secret filter, as a file does (D12)."""
        seen = self._canvas_seen.setdefault(conversation_id, {})
        output, error, changed = await self._db.acall(
            lambda conn: canvas.tool_answer(conn, conversation_id, call, seen, most))  # fmt: skip
        if changed is not None:
            await self._bus.publish("canvas.changed", {
                "conversation_id": conversation_id, "canvas_id": changed["id"], "version": changed["version"],
                "title": changed["title"], "kind": changed["kind"], "by": "model"}, persist=False)  # fmt: skip
        return (clean(output) if cloud else output), error

    async def _scan_reader(self, model: dict | None) -> dict | None:
        """The model that reads a scan's pages for a chat `model` leads (71.5): the chat's own if it sees pictures -
        the person sends the file to it; else the one set for the role «Зрение», a local one that sees (a cloud one
        other than the chat's own is not shown the person's pages). None - there is no such model."""
        if model is not None and model["provider"] != CLAUDE_CODE and (model.get("capabilities") or {}).get("vision"):
            return model

        def eyes(conn: sqlite3.Connection) -> dict | None:
            roles = model_settings.current(conn, model_settings.ALL)[1].get("roles") or {}
            return store.get_model(conn, roles["vision"]) if roles.get("vision") else None

        found = await self._db.acall(eyes)
        sees = found is not None and found["enabled"] and found["locality"] == "local"
        return found if sees and (found.get("capabilities") or {}).get("vision") else None

    async def _document(self, conversation_id: str, call: dict[str, Any], most: int, model: dict | None = None,
                        cancel: asyncio.Event | None = None) -> tuple[str, bool]:  # fmt: skip
        """doc_search and doc_read (71.4): the pages of a document sent to this chat, from the hub's database - no
        more than `most` characters of them in one call. (71.5) A scanned page asked for is read first - by a model
        that sees (`_scan_reader`), off the page's picture, and kept: SEEN_PER_CALL pages a call."""

        def files(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return [block for message in store.get_messages(conn, conversation_id) for block in message.content
                    if block.get("type") == "file" and block.get("blob")]  # fmt: skip

        blank = ""
        if call["name"] == documents.DOC_READ["name"]:
            asked = await self._db.acall(lambda conn: documents.scans_asked(conn, files(conn), call["input"]))
            if asked is not None:
                blank = await self._see_pages(conversation_id, *asked, model, cancel or asyncio.Event())
        return await self._db.acall(
            lambda conn: documents.answer(conn, files(conn), call["name"], call["input"], most, blank)
        )

    async def _see_pages(self, conversation_id: str, blob: str, name: str, numbers: list[int], model: dict | None,
                         cancel: asyncio.Event) -> str:  # fmt: skip
        """Reads the scanned pages `numbers` of a document (71.5) - the first SEEN_PER_CALL of them - and keeps
        their text. What to say of a page left unread: asked for too many at once - or why none could be read."""
        reader = await self._scan_reader(model)
        if reader is None or self.judge is None:
            return (
                "(a scan: no model here sees pictures - the user can choose one that does for this chat, or for the "
                "vision role in the models' settings)"
            )
        data = await asyncio.to_thread(attachments.load, self.blobs, blob) if self.blobs is not None else None
        if data is None:
            return "(a scan whose file is no longer kept: it cannot be read)"
        for number in numbers[: documents.SEEN_PER_CALL]:
            if cancel.is_set():
                break
            said = tr("Распознаю страницу {page} документа «{name}»", page=number, name=name)
            await self._bus.publish(
                "chat.loading", {"conversation_id": conversation_id, "memory": "", "text": said}, persist=False
            )
            try:
                png = await asyncio.to_thread(documents.picture, data, number)
                shown = [{"media_type": "image/png", "data": base64.b64encode(png).decode("ascii")}]
                found = await self.judge.complete(
                    reader["id"],
                    documents.SEE_SYSTEM,
                    documents.SEE_PROMPT.format(number=number, name=name),
                    documents.seen,
                    conversation_id=conversation_id,
                    form="the page's text",
                    images=shown,
                    meta={"purpose": "document", "page": number},
                    timeout_s=documents.SEE_TIMEOUT_S,
                    cancel=cancel,
                )
            except (documents.DocumentError, JudgeError) as exc:
                return f"(a scan that was not read: {exc})"
            await asyncio.to_thread(documents.keep_seen, self._db, blob, number, found["text"])
        return documents.NOT_SEEN

    def _files_for_agent(self, conversation_id: str, message_id: int, text: str, sent: list[dict[str, Any]]) -> str:
        """Claude Code's message with the files: put in a folder of the chat, their paths said (blocking)."""
        folder = self.blobs.parent / "attachments" / conversation_id / str(message_id)  # type: ignore[union-attr]
        folder.mkdir(parents=True, exist_ok=True)
        paths = []
        for block, name in zip(sent, attachments.file_names([b["name"] for b in sent]), strict=True):
            data = attachments.load(self.blobs, block["blob"]) or b""  # type: ignore[arg-type]
            target = folder / name
            target.write_bytes(data)
            paths.append(str(target))
        listed = "\n".join(f"- {p}" for p in paths)
        return (f"{text}\n\n" if text.strip() else "") + f"Files sent with this message (read them):\n{listed}"

    async def _check_budgets(self, model_id: str, confirmed: bool, client_id: str | None, estimate: float
                             ) -> frozenset[int]:  # fmt: skip
        """A used-up budget, or one with less left than the request may cost (`estimate`, stage 20.2), holds a paid
        request back: BudgetReached - unless the user confirmed and every such budget allows asking. Returns the
        budgets the user let it go over: they hold back no later step of the same answer (Ч31)."""
        over = await self._db.acall(lambda conn: budgets.too_dear(conn, model_id, estimate))
        if not over:
            return frozenset()
        can_confirm = all(b["hard_action"] == "ask" for b in over)
        if not (confirmed and can_confirm):
            raise BudgetReached(over, can_confirm)
        await self._bus.publish("budget.overridden", {"model_id": model_id, "client_id": client_id, "budgets": over})
        return frozenset(b["id"] for b in over)

    async def _upper_cost(self, conversation_id: str, model: dict, adding: list[dict[str, Any]] | str) -> float:
        """The most this chat's next request to a paid `model` may cost (stage 20.2): the conversation so far with its
        system prompt and tool definitions, and what comes with the request (`adding`: a new message's blocks, a
        hub note) - no more than the model's window, which the request is fitted to (hub/fit.py) - and the longest
        answer. A rough measure, as fit's; each later step of the run is weighed again on its own request."""
        accepts = self._gateway.accepts(model["id"])

        def gather(conn):
            return store.get_messages(conn, conversation_id), _answer_setup(conn, conversation_id, model["id"], accepts)

        history, (system, params, _version) = await self._db.acall(gather)
        window = (model.get("capabilities") or {}).get("context")
        tools = compact.for_model([*NEW_CHAT_TOOLS, *(self.mcp.definitions() if self.mcp is not None else [])], window)
        asked = await asyncio.to_thread(_request, model, history, model.get("locality") == "cloud", self.blobs)
        prompt = [{"role": "system", "content": system}, *asked]
        images = sum(1 for b in adding if isinstance(b, dict) and b.get("type") == "image")
        tokens = fit.estimate(prompt, tools) + fit.tokens(adding) + fit.IMAGE_TOKENS * images
        return budgets.upper_cost(model, min(tokens, window) if window else tokens, params)

    def cancel(self, conversation_id: str) -> bool:
        cancel = self._runs.get(conversation_id)
        if cancel is None:
            return False
        cancel.set()
        return True

    def watch(self, conversation_id: str, task: asyncio.Task) -> None:
        """A task that watches the chat's run - a goal's minutes (ВО13) - ends with the run: it is cancelled when
        the run is over, whatever ended it (the hub's stop too). No run there now - cancelled at once."""
        if (old := self._watches.pop(conversation_id, None)) is not None:
            old.cancel()
        if conversation_id not in self._runs:
            task.cancel()
            return
        self._watches[conversation_id] = task

    def gated(self, conversation_id: str) -> float:
        """How long the chat's run has waited at the card's gate so far (ВО101: a goal's watch does not count it); no
        run there - 0."""
        stood = self._stood.get(conversation_id)
        return stood.gated() if stood is not None else 0.0

    def stop_at_limit(self, conversation_id: str, why: str) -> bool:
        """The chat's run is stopped as by «Стоп», and its outcome says it was a limit of its own (`Outcome.limit`:
        `why`) - a goal's minutes or tokens ran out in the middle of its turn (ВО13). False: nothing runs there, or
        it is stopped already."""
        cancel = self._runs.get(conversation_id)
        if cancel is None or cancel.is_set():
            return False
        self._at_limit[conversation_id] = why
        cancel.set()
        return True

    async def stop(self, wait_s: float = STOP_WAIT_S) -> None:
        """The hub stops: first of all, while what the answers use still works. Nothing new starts; those going on
        are stopped as by «Стоп» and waited for - one that does not end within `wait_s` is cut off. `stopping` tells
        their ends from the user's stop: their goals and agents go on after the restart (hub/goals.py, agents.py)."""
        self.stopping = True
        for cancel in self._runs.values():
            cancel.set()
        deadline = time.monotonic() + wait_s
        while self._tasks and (left := deadline - time.monotonic()) > 0:  # one still getting ready starts stopped
            await asyncio.wait(set(self._tasks), timeout=left)
        if self._tasks:
            log.warning("%d answer(s) did not end when the hub stopped: cut off", len(self._tasks))
            for task in self._tasks:
                task.cancel()
            await asyncio.wait(set(self._tasks), timeout=CUT_WAIT_S)

    async def start(
        self,
        conversation_id: str,
        model_id: str,
        text: str | None,
        *,
        limits: Limits,
        on_end: Callable[[Outcome], Awaitable[None]],
        client_id: str | None = None,
        effort: str = DEFAULT_EFFORT,
    ) -> None:
        """An agent's run (stage 5, D16): its task - or nothing new, when a run goes on after the hub restarted - and
        then the same loop as a chat's, within the run's limits; `on_end` hears how it ended."""
        self._check_free(conversation_id)
        cancel = self._runs[conversation_id] = asyncio.Event()  # taken at once, as `send` takes it: a message sent
        # into the run's chat meanwhile passed, and both launched (the «Чаты» audit, noticed beside)
        try:
            model = await self._db.acall(lambda conn: store.get_model(conn, model_id))
            if model is None or not model["enabled"]:
                raise GatewayError(f"model {model_id!r} is not available now")
            if model["locality"] == "cloud":
                await self._check_cloud(conversation_id)
            if model["prices"]:
                estimate = await self._upper_cost(conversation_id, model, text or "")
                await self._check_budgets(model_id, False, client_id, estimate)
            if text:
                message = await self._db.acall(
                    lambda conn: store.add_message(conn, conversation_id, "user", [{"type": "text", "text": text}])
                )
                await self._bus.publish("chat.message", {"conversation_id": conversation_id,
                                                         "message": message.to_json()})  # fmt: skip
            await self._use_limits(model_id)
            await self._store_context(conversation_id)
        except BaseException:  # nothing began: the chat is free again
            if self._runs.get(conversation_id) is cancel:
                self._runs.pop(conversation_id, None)
            raise
        self._launch(
            conversation_id,
            self._run(
                conversation_id, model, effort, cancel, client_id, limits=limits, outcome=Outcome(), on_end=on_end
            ),
        )

    async def go_on(
        self,
        conversation_id: str,
        model_id: str,
        note: str,
        *,
        limits: Limits,
        effort: str = DEFAULT_EFFORT,
        client_id: str | None = None,
        mark: dict[str, Any] | None = None,
    ) -> None:
        """A turn the hub starts itself in a chat - a goal's next one (D44): its word to the model (a hub note, not
        the user's; `mark` - who works the turn and why, when the goal has two models, 11.7), then the chat's loop -
        or Claude Code's turn, within `limits.max_steps` of its own (11.7) and `limits.max_tokens` (ВО99); the goal
        hears how the turn ended, like any turn of that chat. Raises GatewayError when it cannot start (busy, the
        model gone, the cloud or a budget says no)."""
        self._check_free(conversation_id)
        cancel = self._runs[conversation_id] = asyncio.Event()  # taken at once: nothing starts in between
        try:
            model = await self._db.acall(lambda conn: store.get_model(conn, model_id))
            if model is None or not model["enabled"]:
                raise GatewayError(f"model {model_id!r} is not available now")
            agent = model["provider"] == CLAUDE_CODE
            mode = (await self._db.acall(lambda conn: store.context_settings(conn, conversation_id)))["mode"]
            if agent and mode == "sandbox":  # it would work in the project, the checks in the copy
                raise GatewayError("Claude Code works in the project itself, not in «Песочница»")  # i18n: keep
            if model["locality"] == "cloud":
                await self._check_cloud(conversation_id)
            if model["prices"]:
                estimate = await self._upper_cost(conversation_id, model, note)
                await self._check_budgets(model_id, False, client_id, estimate)
            await self._hub_note(conversation_id, note, mark)
            if not agent:
                await self._use_limits(model_id)
                await self._store_context(conversation_id)
        except BaseException:
            self._runs.pop(conversation_id, None)
            raise
        if agent:
            self._launch(conversation_id, self._run_agent(conversation_id, model, note, cancel, client_id,
                                                          max_turns=limits.max_steps, effort=effort,
                                                          max_tokens=limits.max_tokens))  # fmt: skip
        else:
            self._launch(conversation_id, self._run(conversation_id, model, effort, cancel, client_id, limits=limits))

    async def tool_projects(self, conversation_id: str) -> list:
        """The chat's projects as its tools see them: in «Песочница» a git project is its worktree (D17, 9.4b)."""
        attached, settings = await self._db.acall(
            lambda conn: (_attached(conn, conversation_id), store.context_settings(conn, conversation_id))
        )
        if settings["mode"] == "sandbox" and self.sandboxes is not None:
            broken = self.sandbox_broken.setdefault(conversation_id, {})
            return await asyncio.to_thread(_sandboxed, self.sandboxes, conversation_id, attached, broken)
        return attached

    async def _run(
        self,
        conversation_id: str,
        model: dict,
        effort: str,
        cancel: asyncio.Event,
        client_id: str | None,
        *,
        limits: Limits | None = None,
        outcome: Outcome | None = None,
        on_end: Callable[[Outcome], Awaitable[None]] | None = None,
        asker: str = AGENT,
        resume: store.MessageRow | None = None,
        allowed: frozenset[int] = frozenset(),
    ):
        """A turn - the person's message (`asker` CHAT) or a run's, a goal's (AGENT); `resume`: the broken-off answer
        it writes on (`resume()`); `allowed`: the budgets the person said it may go over. Its local requests are its
        asker's; with a local model it counts on the card from
        start to end (48.9а): between its requests - a tool running - its model stays loaded for the next, and tuning
        or a trial must not take the card meanwhile."""
        outcome = outcome or Outcome()
        began = time.monotonic()
        local = model.get("locality") != "cloud"
        stood = Stood()  # what of its time it waited for the person, or for its tasks (#9); at the card's gate (ВО101)
        STOOD.set(stood)
        self._stood[conversation_id] = stood
        try:
            with named(asker), self.card.turn(asker, local, conversation_id) as on_card:
                await self._steps(conversation_id, model, effort, cancel, client_id, limits or Limits(), outcome,
                                  resume, on_card, allowed)  # fmt: skip
            if outcome.status == "running":
                outcome.status = "done"
        except GatewayError as exc:
            outcome.status, outcome.detail = "error", str(exc)
            await self._bus.publish("chat.error", {"conversation_id": conversation_id, "detail": str(exc),
                                                   "model_id": model["id"]})  # fmt: skip
        except Exception:
            if await self._gone(conversation_id):  # deleted meanwhile: its end has nowhere to go, and nobody to tell
                log.info("chat %s was deleted mid-answer: the answer's end is not kept", conversation_id)
                outcome.status = "cancelled"
                return
            log.exception("chat run for %s crashed", conversation_id)
            outcome.status, outcome.detail = "error", "internal error"
            await self._bus.publish("chat.error", {"conversation_id": conversation_id, "detail": "internal error",
                                                   "model_id": model["id"]})  # fmt: skip
        finally:
            if (watch := self._watches.pop(conversation_id, None)) is not None:
                watch.cancel()
            if not self.stopping:  # (П4) the turn ended - its answer stored, or none: nothing of it is left kept. The
                # hub stopping leaves what a cut-off answer wrote for the next start to store as broken off
                try:
                    await self._db.acall(lambda conn: store.drop_draft(conn, conversation_id))
                except sqlite3.Error as exc:
                    log.warning("conversation %s: what its answer wrote stays kept: %s", conversation_id, exc)
            outcome.limit = self._at_limit.pop(conversation_id, "")
            outcome.seconds = time.monotonic() - began
            outcome.waited = min(stood.seconds, outcome.seconds)
            outcome.gated = min(stood.gated(), outcome.seconds)
            if self._stood.get(conversation_id) is stood:
                del self._stood[conversation_id]
            await self._after_turn(conversation_id)
            self._runs.pop(conversation_id, None)
            if on_end is not None:
                if self.approvals is not None:
                    await self.approvals.expire(conversation_id)
                if self.autonomy is not None:
                    await self.autonomy.expire_all(conversation_id)  # its questions too: nobody waits for them now
                await on_end(outcome)
            elif self.goals is not None and not self.stopping:  # a chat's turn: its goal checks it, goes on or not
                # (D44) - not when the hub stops: the goal goes on after the restart
                try:
                    await self.goals.turn_ended(conversation_id, outcome)
                except Exception:
                    log.exception("the goal of %s did not take the turn's end", conversation_id)

    async def _after_turn(self, conversation_id: str) -> None:
        """What waited for the turn to end (19.7) - the chat still busy meanwhile, so what is asked during it waits
        too and runs here as well; before the goal hears of the turn, so its next turn sees it done."""
        while jobs := self.after_turn.pop(conversation_id, None):
            for job in jobs:
                try:
                    await job()
                except Exception:
                    log.exception("what waited for the turn of %s failed", conversation_id)

    async def _run_agent(self, conversation_id: str, model: dict, text: str, cancel: asyncio.Event, client_id, *,
                         max_turns: int | None = None, effort: str | None = None,
                         max_tokens: int | None = None):  # fmt: skip
        """A turn of Claude Code in the chat's projects - those a cloud model may reach (D10) - or, with none
        attached, in a folder of the chat's own; a goal's turn within `max_turns` of its own and the tokens its goal
        has left (`max_tokens`: reached, the turn is stopped where it is, as the goal's minutes stop it - ВО99); at
        the chat's depth (`effort`, 21.2). Its end goes to the chat's goal as any turn's (11.7)."""
        outcome = Outcome()
        began = time.monotonic()
        try:
            if self.claude_code is None:
                raise GatewayError(tr("Claude Code в этом хабе не настроен"))
            if self._gateway.local_only:  # (67.0) its turns run past the gateway's gate: refused here
                raise GatewayError(privacy.refusal(model.get("name") or model["id"]))
            attached = await self._db.acall(lambda conn: _attached(conn, conversation_id))
            usable = [p for p in attached if p.cloud_ok]
            if attached and not usable:
                names = ", ".join(f"«{p.name}»" for p in attached)
                raise GatewayError(tr("{names}: проект открыт только локальным моделям, а Claude Code — облачная. "
                                      "Чтобы он работал с проектом, разрешите облако в настройках проекта",
                                      names=names))  # fmt: skip
            await self._bus.publish(
                "chat.run_started", {"conversation_id": conversation_id, "model_id": model["id"]}, persist=False
            )
            told, _params, _version = await self._db.acall(
                lambda conn: _answer_setup(conn, conversation_id, model["id"], frozenset()))  # fmt: skip
            ended = await self.claude_code.run(
                conversation_id, model, text, usable, cancel, client_id, max_turns=max_turns, effort=effort,
                max_tokens=max_tokens, at_limit=lambda: self.stop_at_limit(conversation_id, "tokens"), told=told,
            )  # fmt: skip
            outcome.totals = RunTotals()
            outcome.totals.add(ended["usage"], 0.0)  # the subscription pays (D12)
            outcome.status = "cancelled" if ended["cancelled"] else "error" if ended["error"] else "done"
            outcome.detail, outcome.limited = ended["error"], ended["limited"]
            outcome.subscription = ended.get("rejected")
        except GatewayError as exc:
            outcome.status, outcome.detail = "error", str(exc)
            await self._bus.publish("chat.error", {"conversation_id": conversation_id, "detail": str(exc),
                                                   "model_id": model["id"]})  # fmt: skip
        except Exception:
            if await self._gone(conversation_id):  # deleted meanwhile, as a chat run's (`_run`)
                log.info("chat %s was deleted mid-turn: Claude Code's end is not kept", conversation_id)
                outcome.status = "cancelled"
                return
            log.exception("claude code turn for %s crashed", conversation_id)
            outcome.status, outcome.detail = "error", "internal error"
            await self._bus.publish("chat.error", {"conversation_id": conversation_id, "detail": "internal error",
                                                   "model_id": model["id"]})  # fmt: skip
        finally:
            if (watch := self._watches.pop(conversation_id, None)) is not None:
                watch.cancel()
            outcome.limit = self._at_limit.pop(conversation_id, "")
            outcome.seconds = time.monotonic() - began
            await self._after_turn(conversation_id)
            self._runs.pop(conversation_id, None)
            if self.approvals is not None:
                await self.approvals.expire(conversation_id)  # nobody waits for its open requests now
            if self.autonomy is not None:
                await self.autonomy.expire_all(conversation_id)
            if self.goals is not None and not self.stopping:  # its goal checks the turn, as any (11.7)
                try:
                    await self.goals.turn_ended(conversation_id, outcome)
                except Exception:
                    log.exception("the goal of %s did not take the turn's end", conversation_id)

    async def _steps(self, conversation_id, model: dict, effort: str, cancel, client_id, limits: Limits, outcome,
                     going_on: store.MessageRow | None = None, on_card: Turn | None = None,
                     allowed: frozenset[int] = frozenset()):  # fmt: skip
        """`going_on`: the broken-off answer this turn writes on (Э2) - till its first answer is stored; a local
        model's server continues it from the request's end (`prefill`), unless it refused that once. `on_card`: the
        turn on the video card, which follows the model that answers (A7). `allowed`: the budgets the person let this
        answer go over («Отправить всё равно») - for all of it, not its first request alone: a model at work with
        tools was cut off after its first call, the call already run (the «Чаты» audit of 2026-12-14, Ч31)."""
        self._no_project.discard(conversation_id)  # «Без проекта» holds for one answer (31.2)
        prefill = True

        async def setup(model: dict):
            """What answering with this model takes: its provider, the projects it may see (read again: one may have
            been attached while the answer went on, 31.2), the system prompt and the answer's parameters the user
            set (D39)."""
            attached = await self._db.acall(lambda conn: _attached(conn, conversation_id))
            provider, model_ref = self._gateway.resolve(model["id"])
            await self._use_limits(model["id"])  # the tools' portions of this model (D22, D39)
            cloud = model.get("locality") == "cloud"
            if on_card is not None:  # the planner's plan made, the spare taking over: the card counts this one (A7)
                on_card.relocal(not cloud)
            visible = [p for p in attached if p.cloud_ok or not cloud]
            mode = (await self._db.acall(lambda conn: store.context_settings(conn, conversation_id)))["mode"]
            if mode == "sandbox" and self.sandboxes is not None:  # its tools see each git project's worktree
                broken = self.sandbox_broken.setdefault(conversation_id, {})
                visible = await asyncio.to_thread(_sandboxed, self.sandboxes, conversation_id, visible, broken)
            ctx = ToolContext(visible, terminals=self.terminals, processes=self.processes, symbols=self.symbols,
                              seen=self.seen_files.setdefault(conversation_id, {}))  # fmt: skip
            accepts = self._gateway.accepts(model["id"])
            model_id = model["id"]
            system, params, version = await self._db.acall(
                lambda conn: _answer_setup(conn, conversation_id, model_id, accepts)
            )
            if not cloud and visible and "max_tokens" in accepts and "max_tokens" not in params:  # Б3: a loop ends
                params["max_tokens"] = step_tokens((model.get("capabilities") or {}).get("context"))  # in a minute
            return provider, model_ref, cloud, ctx, system, params, version

        provider, model_ref, cloud, ctx, system, params, version = await setup(model)
        await self._bus.publish(
            "chat.run_started", {"conversation_id": conversation_id, "model_id": model["id"]}, persist=False
        )
        run = outcome.totals = RunTotals()
        fallback: dict | None = None  # the spare took over (once per run): from which model, and why
        tools = None
        # how far the length guess falls short for this model - kept for the chat between its turns (Ч5: each turn
        # began from 1.0 again, a request refused as too long first); requests sent shorter again
        scales = self.scales.setdefault(conversation_id, {})
        scale, squeezed = scales.get(model["id"], 1.0), 0
        cuts = 0  # its answers cut off in a tool call, said to it (CUT_CALL)
        last_failed: frozenset[tuple[str, str, str]] = frozenset()  # its last tool step's failed calls (Б3, `failures`)
        last_words = 2 if limits.autonomous and self.autonomy is not None else 0  # turns to mark a step and report
        message_id, completion = None, None  # its last step stored, its last model call: none before the first

        async def out_of_turns() -> None:  # the window says so under the answer (31.3); a goal's turn did not end well
            outcome.status, outcome.detail = "error", task_words.STEP_LIMIT.format(steps=limits.max_steps)
            outcome.limited = True
            await self._bus.publish("chat.done", {**run.done(conversation_id, message_id, completion),
                                                  "limited": True})  # fmt: skip

        own_steps = max(limits.max_steps - limits.spent_steps, 0)  # this launch's: the task's, less what it used
        for step in range(own_steps + 2 + last_words):
            if limits.autonomous and self.autonomy is not None:  # paused by the user; what it should hear first
                if self.autonomy.paused(conversation_id):  # a pause is the person's time, not the task's (#9); the
                    # card's queue goes to the next local task meanwhile (A10)
                    standing = self.agents.standing if self.agents is not None else None
                    with aside():
                        async with standing(conversation_id, cancel) if standing else contextlib.nullcontext():
                            await self.autonomy.wait_resumed(conversation_id, cancel)
                if cancel.is_set():  # stopped while paused, or between steps: the window hears the answer ended
                    await self._bus.publish("chat.done", run.done(conversation_id, message_id, completion,
                                                                  cancelled=True))  # fmt: skip
                    outcome.status = "cancelled"
                    return
                for notice in await self.autonomy.take_notices(conversation_id):  # kept in the database (A8)
                    await self._hub_note(conversation_id, notice)
            if not cloud and rank(ASKER.get()) > 1 and self.card.person_busy():  # work without the person waits
                # while their local turn goes on (portion 6): llama-swap would swap the two models at each request
                await self._bus.publish("chat.loading", {"conversation_id": conversation_id, "text": tr(PERSON_WORDS),
                                                         "memory": ""}, persist=False)  # fmt: skip
                with waiting():
                    await self.card.after_person(cancel)
                if cancel.is_set():
                    await self._bus.publish("chat.done", run.done(conversation_id, message_id, completion,
                                                                  cancelled=True))  # fmt: skip
                    outcome.status = "cancelled"
                    return
            if not cloud and on_card is not None and rank(ASKER.get()) == 1:  # (66.4) another chat of the person's
                # answers with another local model: its whole answer first - llama-swap swapped the two at each request

                async def told(other: Turn) -> None:
                    title = await self._db.acall(lambda conn: store.get_title(conn, other.conversation))
                    await self._bus.publish("chat.loading", {
                        "conversation_id": conversation_id, "memory": "",
                        "text": tr(OTHER_CHAT_WORDS, title=title or tr("Новый чат"))}, persist=False)  # fmt: skip

                with waiting():
                    await self.card.by_turns(on_card, model["id"], cancel, told)
                if cancel.is_set():
                    await self._bus.publish("chat.done", run.done(conversation_id, message_id, completion,
                                                                  cancelled=True))  # fmt: skip
                    outcome.status = "cancelled"
                    return
            history = await self._db.acall(lambda conn: store.get_messages(conn, conversation_id))
            # the tool list never changes within a conversation (D14), and every model has it from the first message:
            # the web tools are for any chat, with projects or without (D19) - the definitions it was first sent,
            # even after the hub's tools changed
            if tools is None:  # a new chat gets the outside MCP servers' tools ready now too (D42) - sized to its
                # model's window (hub/compact.py; projects may come later in a chat: their tools stay)
                pictures = [visual.GENERATE_IMAGE] if self.visual is not None and await self.visual.can_draw() else []
                if self.visual is not None and await self.visual.can_film():  # a video model too (29.8б)
                    pictures.append(visual.GENERATE_VIDEO)
                current = compact.for_model([*NEW_CHAT_TOOLS, *pictures, *await self._connected(conversation_id)],
                                            (model.get("capabilities") or {}).get("context"))  # fmt: skip
                tools = await self._db.acall(
                    lambda conn, current=current: store.conversation_tools(conn, conversation_id, current, FIRST_TOOLS)
                )
            if self.compact is not None:  # a goal: its stages done one line each (11.5), its old turns too once the
                # window fills («Стабилизация» 2026-11-27) - the conversation itself stays whole
                window = (model.get("capabilities") or {}).get("context")
                history = await self.compact(conversation_id, history, _share(model, system, tools, window, scale,
                                                                              cloud))  # fmt: skip
            in_words = going_on is not None and (cloud or not prefill)  # it writes on, asked in words (Э2)

            room = _doc_room(model, tools)  # (71.4) a document longer than this goes as its map

            def request(rows, model=model, cloud=cloud, system=system, in_words=in_words, room=room):
                made = _request(model, rows, cloud, self.blobs, room)
                if in_words and made and made[-1]["role"] == "assistant":
                    made.append({"role": "user", "content": GO_ON_NOTE})
                # in front, the same in every request: the fixed part of the prompt (cache, D15)
                return [{"role": "system", "content": system}, *made] if system else made

            prompt = await asyncio.to_thread(request, history)
            # a long run outgrows the model's window: first the context layers a later message replaced (Ч32), then the
            # oldest tool results give way in this request (hub/fit.py)
            window, replaced = (model.get("capabilities") or {}).get("context"), 0
            if fit.over(prompt, window, tools, scale):
                lean, replaced = context.without_replaced(history)
                if replaced:
                    prompt = await asyncio.to_thread(request, lean)
            prompt, shortened = fit.fit(prompt, window=window, tools=tools, scale=scale,
                                        whole=_task_at(prompt, history, room), hard=bool(squeezed))  # fmt: skip
            shortened += replaced
            if shortened:
                log.info("conversation %s: %d old messages shortened to fit %s's window", conversation_id, shortened,
                         model["id"])  # fmt: skip
            if step and model["prices"]:  # the run's first request was weighed before it started (stage 20.2)
                estimate = budgets.upper_cost(model, int(fit.estimate(prompt, tools) * scale), params)
                over = await self._db.acall(lambda conn, m=model["id"], e=estimate: budgets.too_dear(conn, m, e))
                over = [b for b in over if b["id"] not in allowed or b["hard_action"] != "ask"]
                if over:
                    log.info("conversation %s: %s", conversation_id, budgets.held_back(over, "the next request"))
                    raise GatewayError(budgets.said(over))
            table = None
            if cloud and await self._db.acall(lambda conn: personal.on_for(conn, conversation_id)):
                prompt, table = await self._mask_personal(conversation_id, model, prompt, history)  # (83.2) labels out
            try:
                draft = (model["id"], going_on.id if going_on is not None else None)  # (П4) kept as it comes
                completion = await self._consume(conversation_id, provider, model_ref, prompt, effort, cancel, tools,
                                                 params, draft=draft, table=table)  # fmt: skip
            except ProviderError as exc:  # the model failed: the spare answers instead, once (D39)
                counted = fit.overflow(exc.detail)
                if counted is not None and squeezed < 2 and not cancel.is_set():  # too long after all: shorter again
                    squeezed += 1
                    found = fit.calibrate(counted, prompt, tools) if counted else scale * 1.3
                    scale = scales[model["id"]] = max(scale * 1.15, found * 1.05)
                    log.info("conversation %s: %s refused the length (%s tokens): shorter again, x%.2f",
                             conversation_id, model["id"], counted or "?", scale)  # fmt: skip
                    continue
                if going_on is not None and prefill and not cloud and not cancel.is_set():  # its server would not go
                    prefill = False  # on from the answer's end (Э2): asked in words once more
                    log.info("conversation %s: %s did not take the broken-off answer to go on from (%s): asked in "
                             "words", conversation_id, model["id"], exc.detail)  # fmt: skip
                    continue
                spare = None if fallback or cancel.is_set() else await self._spare(conversation_id, model)
                if spare is None:
                    raise
                fallback = await self._fall_back(conversation_id, model, spare, exc.detail)
                model = spare
                provider, model_ref, cloud, ctx, system, params, version = await setup(model)
                continue
            if completion.cancelled or completion.stop_reason == BROKE_OFF:  # «Стоп», or the provider broke it off
                # (ВО79): the service's count comes with the end that never came (Ч12)
                received = len(completion.text) + len(completion.reasoning)
                completion.usage = fit.cut_usage(completion.usage or {}, model, prompt, tools, received)
            completion.settings_version = version
            completion.fallback = fallback
            completion.window = (model.get("capabilities") or {}).get("context")  # how full it is (stage 40)
            completion.shortened = shortened
            used = completion.usage or {}
            counted = int(used.get("input_tokens") or 0)  # every adapter's count has the cached tokens in it
            if counted and not used.get("estimated"):  # the model's own count corrects the guess for the next step
                scale = scales[model["id"]] = fit.calibrate(counted, prompt, tools)
            if completion.refusal:
                spare = None if fallback else await self._spare(conversation_id, model)
                cost = await self._save_refusal(conversation_id, model, completion, client_id, final=spare is None)
                if spare is not None:  # it declined: the spare may answer (its tokens are counted all the same)
                    fallback = await self._fall_back(conversation_id, model, spare, completion.refusal,
                                                     spent=(completion.usage, cost))  # fmt: skip
                    model = spare
                    provider, model_ref, cloud, ctx, system, params, version = await setup(model)
                    continue
                outcome.status, outcome.detail = "error", completion.refusal
                return
            # what this request answered is stored below, once on each way: the first goes on from the broken-off one
            on, going_on = (going_on.id if going_on is not None else None), None
            if completion.stop_reason == BROKE_OFF and not completion.cancelled:  # the server stopped it midway
                log.info("conversation %s: %s's answer stopped midway: kept as it came, «оборван», its calls not run",
                         conversation_id, model["id"])  # fmt: skip
                _drop_calls(completion)
            stopped_short = completion.stop_reason in CUT_SHORT  # a cut-off call must not run
            if stopped_short and completion.tool_calls and not completion.cancelled and cuts < MAX_CUTS:
                cuts += 1  # its call was cut: said to it, and it goes on - not a turn that did nothing («Стабилизация»)
                log.info("conversation %s: %s's tool call was cut off (%s): asked again in smaller pieces",
                         conversation_id, model["id"], completion.stop_reason)  # fmt: skip
                _drop_calls(completion)
                message_id = await self._save_step(conversation_id, model, completion, client_id, run, on)
                await self._hub_note(conversation_id, CUT_CALL)
                continue
            if not completion.tool_calls or completion.cancelled or stopped_short:
                _drop_calls(completion)
                nudge = None
                if limits.autonomous and self.autonomy is not None and not completion.cancelled:
                    nudge = await self.autonomy.nudge(conversation_id)  # it stopped before its report (D40)
                if nudge:
                    message_id = await self._save_step(conversation_id, model, completion, client_id, run, on)
                    await self._hub_note(conversation_id, nudge)
                    continue
                await self._save(conversation_id, model, completion, client_id, run, on)
                if completion.cancelled:
                    outcome.status = "cancelled"
                return
            message_id = await self._save_step(conversation_id, model, completion, client_id, run, on)
            if step >= own_steps:  # it keeps asking: answer without running, and let it finish (or stop)
                last = bool(last_words)  # an autonomous run may still mark its step and report
                await self._answer_tools(conversation_id, completion.tool_calls, ctx, cancel,
                                         refuse=autonomous.LIMIT if last else STEP_LIMIT, counted=last,
                                         let=autonomous.LAST_WORDS if last else frozenset())  # fmt: skip
                if step > own_steps + last_words:
                    await out_of_turns()
                    return
                continue
            sees = (model.get("capabilities") or {}).get("vision") is True
            answered = await self._answer_tools(conversation_id, completion.tool_calls, ctx, cancel, cloud=cloud,
                                                counted=limits.autonomous, sees=sees,
                                                as_text=await self._calls_as_text(model["id"]),
                                                doc_chars=documents.read_chars(window), model=model)  # fmt: skip
            failed = failures(completion.tool_calls, answered)  # Б3: the same call failing the same way again: stuck
            if failed and failed & last_failed and not cancel.is_set() and not limits.autonomous:
                name, _asked, said = sorted(failed & last_failed)[0]
                log.info("conversation %s: %s got the same error from %s twice in a row: the turn ends",
                         conversation_id, model["id"], name)  # fmt: skip
                raise GatewayError(tr("Модель второй раз подряд получила ту же ошибку от {tool}: «{error}». Ход "
                                      "остановлен — попробуйте другую модель или скажите ей, что изменить.",
                                      tool=name, error=said[:200]))  # fmt: skip
            last_failed = failed
            switch = self.autonomy.take_switch(conversation_id) if self.autonomy is not None else None
            if switch:  # the planner made the plan: the run's own model carries it out
                found = await self._db.acall(lambda conn, m=switch: store.get_model(conn, m))
                if found is not None and found["enabled"]:
                    if found["locality"] == "cloud":  # the planner may have read a local-only project for it (D10)
                        await self._check_cloud(conversation_id)
                    model = found
                    if self.agents is not None:  # a cloud model goes on: the card's turn is the next local run's
                        self.agents.handed_over(conversation_id, local=found["locality"] != "cloud")
                    provider, model_ref, cloud, ctx, system, params, version = await setup(model)
                    await self._bus.publish("chat.fallback", {"conversation_id": conversation_id,
                                                              "model_id": model["id"], "name": model["name"],
                                                              "from": "", "from_name": "", "reason": "",
                                                              "planned": True})  # fmt: skip
            if limits.max_tokens is not None and spent_tokens(run.usage) >= limits.max_tokens:
                self.stop_at_limit(conversation_id, "tokens")  # its tools are answered: no next step (ВО13)
            if cancel.is_set():
                await self._bus.publish("chat.done", run.done(conversation_id, message_id, completion, cancelled=True))
                outcome.status = "cancelled"
                return
            # (the agents' audit, #9) the time it waited for the person - a pause, its question, a card - or for its
            # delegated tasks is not counted: the deadline stood still at the launch, and an answer given an hour
            # later ended the task at its next step; nor its wait at the graphics card's gate («доделки» П2)
            if limits.deadline is not None and time.monotonic() - stood_now() > limits.deadline:
                raise GatewayError(TIME_LIMIT)
            if limits.budget_usd is not None and limits.spent_usd + run.cost >= limits.budget_usd:
                raise GatewayError(f"the task's budget (${limits.budget_usd:g}) was reached at "
                                   f"${limits.spent_usd + run.cost:.4f}")  # fmt: skip
        # the turns ran out on a way that goes round once more - a request sent shorter, the spare taking over, a
        # call cut off and said to the model, a nudge: the run ended with neither `chat.done` nor `chat.error`, the
        # window stayed on «ответ идёт…» and a goal heard «done» (the «Чаты» audit, Ч9)
        await out_of_turns()

    async def _hub_note(self, conversation_id: str, text: str, mark: dict[str, Any] | None = None) -> None:
        """A word from the hub to the model between its steps (D40): stored as a user turn, marked as the hub's
        (`mark`: which model works the goal's turn, and why - 11.7; the window shows it, the model does not)."""
        block = {"type": "text", "text": text, "hub": True, **({"worker": mark} if mark else {})}
        message = await self._db.acall(lambda conn: store.add_message(conn, conversation_id, "user", [block]))
        await self._bus.publish("chat.message", {"conversation_id": conversation_id, "message": message.to_json()})

    async def _use_limits(self, model_id: str) -> None:
        """The model's own context budgets and tool portions for the rest of this task (hub/limits.py)."""
        own = await self._db.acall(lambda conn: model_settings.current(conn, model_id)[1].get("context_budget"))
        limits.use(own)

    async def _spare(self, conversation_id: str, model: dict) -> dict | None:
        """The spare model (the role «fallback», D39) when it may answer here: another, offered model, not Claude
        Code (an agent of its own); a cloud one only where the chat's projects allow the cloud (D10); a paid one
        only within its budgets; in work without the person, only one of the same place, local or cloud (A7)."""

        def find(conn):
            roles = model_settings.current(conn, model_settings.ALL)[1].get("roles") or {}
            spare_id = roles.get("fallback")
            if not spare_id or spare_id == model["id"]:
                return None
            spare = store.get_model(conn, spare_id)
            if spare is None or not spare["enabled"] or spare["provider"] == CLAUDE_CODE:
                return None
            if spare["prices"] and budgets.reached(conn, spare_id):
                return None
            return spare

        spare = await self._db.acall(find)
        if spare is not None and spare["locality"] == "cloud" and self._gateway.local_only:  # (67.0) not asked: the
            return None  # model's own error is said, not the spare's refusal
        moved = spare is not None and (spare["locality"] == "cloud") != (model.get("locality") == "cloud")
        if moved and rank(ASKER.get()) > 1:  # work without the person (A7): a local run would hold the card's queue
            # for a cloud spare, a cloud one would ask a local spare past that queue - it ends with its model's error
            log.info("conversation %s: %s failed; the spare %s is %s - not taken in work without the person",
                     conversation_id, model["id"], spare["id"], spare["locality"])  # fmt: skip
            return None
        if spare is not None and spare["locality"] == "cloud":
            try:
                await self._check_cloud(conversation_id)
            except GatewayError:
                return None
        return spare

    async def _fall_back(
        self, conversation_id: str, model: dict, spare: dict, reason: str, *, spent: tuple[dict, float] | None = None
    ) -> dict:
        """Tells the window that the spare answers now - and what the declined request still cost (`spent`); the
        answer keeps it too (its usage's `fallback`)."""
        log.info("chat %s: %s failed (%s), the spare %s answers", conversation_id, model["id"], str(reason)[:200],
                 spare["id"])  # fmt: skip
        note = {"from": model["id"], "from_name": model["name"], "reason": str(reason)[:300]}
        extra = {"usage": spent[0], "cost_usd": spent[1]} if spent else {}
        await self._bus.publish("chat.fallback", {"conversation_id": conversation_id, "model_id": spare["id"],
                                                  "name": spare["name"], **note, **extra})  # fmt: skip
        return note

    async def _store_context(self, conversation_id: str) -> None:
        """Right after a user message in a chat with projects: the context the model gets with it (D22), stored as
        a system message - the layers that changed since the last one, and the live state."""
        attached, instructions = await self._db.acall(
            lambda conn: (_attached(conn, conversation_id), _instructions(conn, conversation_id))
        )
        if not attached and not instructions:
            return

        def gather(conn):
            history = store.get_messages(conn, conversation_id)
            last = next((m.created_at for m in reversed(history) if m.role == "system"), None)
            since = last or (datetime.now(UTC) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            ids = [p.id for p in attached]
            rows = conn.execute(
                f"SELECT ts, type, project_id, payload FROM events WHERE ts > ? AND project_id IN "
                f"({', '.join('?' * len(ids))}) ORDER BY id",
                [since, *ids],
            ).fetchall()
            events = [{"ts": r["ts"], "type": r["type"], "project_id": r["project_id"],
                       "payload": json.loads(r["payload"])} for r in rows]  # fmt: skip
            all_links = links.list_links(conn)
            confirmed = {pid: cards.confirmed_text(conn, pid) for pid in [*ids, *_linked_ids(set(ids), all_links)]}
            written = {p.id: notes.list_notes(conn, p.id) for p in attached}
            return (history, list_projects(conn), events, store.context_settings(conn, conversation_id), confirmed,
                    written, all_links, links.chat_map(conn, conversation_id)[0])  # fmt: skip

        history, everything, events, settings, confirmed, written, all_links, on_map = await self._db.acall(gather)
        ids = {p.id for p in attached}
        by_id = {p.id: p for p in everything}
        mapped = [by_id[pid] for pid in on_map if pid in by_id]  # the map's projects, not all of AFO's (portion 5)
        linked_ids = _linked_ids(ids, all_links)
        project_notes = {p.id: clean(notes.notes_layer(p.name, written[p.id])) for p in attached if written[p.id]}
        project_cards = {
            p.id: (confirmed[p.id], await asyncio.to_thread(cards.missing_paths, p, confirmed[p.id]))
            for p in attached
            if confirmed[p.id]
        }
        processes = (self.processes.latest or {}) if self.processes is not None else {}
        live = {}
        for p in attached:
            terminals = await self.terminals.list(p.id, 10) if self.terminals is not None else []
            news = [e for e in events if e["project_id"] == p.id]
            live[p.id] = await asyncio.to_thread(
                context.live_layer, p, processes=processes.get(p.id, []), terminals=terminals, events=news,
                now=datetime.now(UTC), editor_file=self.editor.open_in(p.id) if self.editor is not None else "",
            )  # fmt: skip
        linked, linked_cards = {}, {}
        for pid in linked_ids:
            other = by_id.get(pid)
            if other is None or not other.root.is_dir():
                continue
            relation = "; ".join(
                f"{by_id[link['a_id']].name} -> {by_id[link['b_id']].name}: {link['kind']}"
                + (f" ({link['description']})" if link["description"] else "")
                for link in all_links
                if link["status"] == "confirmed" and pid in (link["a_id"], link["b_id"])
                and (link["a_id"] in ids or link["b_id"] in ids)
            )  # fmt: skip
            linked_cards[pid] = (other, await asyncio.to_thread(context.linked_layer, other, confirmed[pid], relation))
            terminals = await self.terminals.list(pid, 10) if self.terminals is not None else []
            text = await asyncio.to_thread(
                context.live_layer, other, processes=processes.get(pid, []), terminals=terminals, events=[],
                now=datetime.now(UTC),
            )  # fmt: skip
            linked[pid] = (other, text.replace("<live_state", "<linked_project_state", 1).replace(
                "</live_state>", "</linked_project_state>"))  # fmt: skip
        known = {p.id: p for p in attached}
        if settings["pinned"] and settings["mode"] == "sandbox":  # its copy's files, as its tools see them (61.2)
            known = {p.id: p for p in await self.tool_projects(conversation_id)}
        pinned = {
            f"file:{item['project_id']}:{item['path']}": (known[item["project_id"]], item["path"])
            for item in settings["pinned"]
            if item["project_id"] in known  # a pinned file of a project no longer attached waits
        }
        files = {key: (p, await asyncio.to_thread(context.pinned_file, p, path)) for key, (p, path) in pinned.items()}
        blocks = await asyncio.to_thread(
            lambda: context.context_blocks(
                all_projects=mapped, attached=attached, previous=context.previous_digests(history), live=live,
                settings=settings, pinned=files, cards=project_cards, notes=project_notes, links=all_links,
                linked=linked, linked_cards=linked_cards,
            )
        )  # fmt: skip
        if instructions:  # an agent's role (D16): once, right after the header
            role = context.role_block(instructions)
            if context.previous_digests(history).get(role["key"]) != role["digest"]:
                blocks.insert(1, role)
        message = await self._db.acall(lambda conn: store.add_message(conn, conversation_id, "system", blocks))
        await self._bus.publish(
            "chat.context",
            {"conversation_id": conversation_id, "message_id": message.id,
             "tokens": context.tokens(context.render(blocks, cloud=False))},
            persist=False,
        )  # fmt: skip

    async def _check_cloud(self, conversation_id: str) -> None:
        """A cloud model may not get a chat where a local model already worked with a local-only project (D10):
        its answers and tool results may hold that project's code."""

        def check(conn):
            local_only = {p.id: p.name for p in list_projects(conn) if not p.cloud_ok}
            by_name = {name.casefold(): name for name in local_only.values()} | {
                pid: n for pid, n in local_only.items()
            }
            seen: set[str] = set()  # local-only projects whose context is in the chat
            found: set[str] = set()
            calls: dict[str, str] = {}  # tool call id -> the local-only project it asked about
            for message in store.get_messages(conn, conversation_id):
                if message.role == "system":
                    for block in message.content:
                        key = block.get("key", "")
                        if ":" in key and not block.get("cloud_ok", True) and key.split(":", 1)[1] in local_only:
                            seen.add(local_only[key.split(":", 1)[1]])
                elif message.role == "assistant":
                    if seen and message.model_id:  # a local model answered with that context in front of it
                        model = store.get_model(conn, message.model_id)
                        if model is None or model["locality"] != "cloud":
                            found |= seen
                    for block in message.content:
                        args = block.get("input") if block.get("type") == "tool_call" else None
                        project = args.get("project") if isinstance(args, dict) else None
                        if isinstance(project, str) and (
                            name := by_name.get(project.strip().casefold(), by_name.get(project))
                        ):
                            calls[block["id"]] = name
                elif message.role == "tool":  # a tool already read that project for some model
                    found |= {calls[b["id"]] for b in message.content if b.get("id") in calls and not b.get("error")}
            return sorted(found)

        found = await self._db.acall(check)
        if found:
            names = ", ".join(f"«{n}»" for n in found)
            raise GatewayError(tr("В этом чате уже есть данные проекта, открытого только локальным моделям: {names}. "
                                  "Облачной модели их отдать нельзя — начните новый чат или разрешите облако в "
                                  "настройках проекта", names=names))  # fmt: skip

    async def _answer_tools(
        self,
        conversation_id: str,
        calls: list[dict],
        ctx: ToolContext,
        cancel,
        *,
        refuse: str = "",
        cloud: bool = False,
        let: frozenset[str] = frozenset(),
        counted: bool = False,
        sees: bool = False,
        as_text: bool = False,
        doc_chars: int = documents.READ_CHARS,
        model: dict | None = None,
    ) -> list[dict[str, Any]]:
        """Runs the calls (or answers them with `refuse` - but those in `let` -, or as not run once the user
        stopped), stores the results as one message and gives them back. `counted`: an autonomous run's - each call
        is counted (its plan standing still, D40); `sees`: the model takes pictures (page_check draws the page
        then); `as_text`: the model is known to write its calls as text - one read from its text is no guess;
        `doc_chars`: the characters of a document's pages one doc_read call gives this model (71.4); `model`: the
        chat's - it reads a scan's pages if it sees (71.5)."""
        results = []
        had_projects = bool(ctx.projects)
        for call in calls:
            picture: dict[str, Any] = {}  # a picture the call drew (29.6): kept with the chat, shown under the call
            GUESSED.set(from_text(call["id"]) and not as_text)
            if (refuse and call["name"] not in let) or cancel.is_set():
                results.append(tool_result_block(call["id"], call["name"], refuse or NOT_RUN, True))
                continue
            if isinstance(call["input"], dict) and INVALID_JSON in call["input"]:  # not run on a guess (61.9)
                said = _not_json(call["input"][INVALID_JSON])
                results.append(tool_result_block(call["id"], call["name"], said, True))
                continue
            if call["name"] in PROJECT_TOOLS and not ctx.projects:  # a chat with no project: which one (31.2)
                said = await self._pick_project(conversation_id, call, ctx, cloud, cancel)
                if said is not None:
                    results.append(tool_result_block(call["id"], call["name"], said, True))
                    continue
                if ctx.projects:  # the one picked, whatever name the model guessed
                    args = call["input"] if isinstance(call["input"], dict) else {}
                    call = {**call, "input": {**args, "project": ctx.projects[0].name}}
            await self._bus.publish(
                "chat.tool",
                {"conversation_id": conversation_id, "name": call["name"], "input": call["input"]},
                persist=False,
            )
            own = call["name"] in autonomous.TOOL_NAMES or call["name"] in memory.TOOL_NAMES or \
                call["name"] in skills.TOOL_NAMES  # fmt: skip
            outside = self.mcp is not None and mcp_client.split_name(call["name"]) is not None
            reading = call["name"] in READING or (outside and self.mcp.tool_class(call["name"]) == "read")
            acting = not reading and not own
            try:
                if acting and self.autonomy is not None and await self.autonomy.needs_plan(conversation_id):
                    output, error = autonomous.PLAN_FIRST, True  # an autonomous run acts only after its plan (D40)
                elif call["name"] == autonomous.ASK_USER["name"] and conversation_id in self.proving:
                    output, error = PROVING_ASKED, False  # nobody answers on the proving ground (D45)
                elif (refused := await self._guarded(conversation_id, call, acting, ctx)) is not None:
                    output, error = refused, True  # a goal's turn: its constraints, an investigation (11.4)
                elif call["name"] in changes.WRITE_TOOL_NAMES:
                    output, error = await self._write_file(conversation_id, call, ctx, cancel)
                elif call["name"] == commands.RUN_COMMAND["name"]:
                    output, error = await self._run_command(conversation_id, call, ctx, cancel)
                elif call["name"] == web.WEB_FETCH["name"]:
                    output, error = await self._web_fetch(conversation_id, call, ctx, cancel)
                elif call["name"] == websearch.WEB_SEARCH["name"]:
                    output, error = await self._web_search(conversation_id, call, ctx, cancel)
                elif call["name"] in documents.TOOL_NAMES:  # the pages of a document sent to the chat (71.4)
                    output, error = await self._document(conversation_id, call, doc_chars, model, cancel)
                elif call["name"] in canvas.TOOL_NAMES:  # the chat's canvas (72.7)
                    output, error = await self._canvas(conversation_id, call, cloud, doc_chars)
                elif call["name"] in made_files.TOOL_NAMES:  # (73.3) a file the person opens: the hub writes it
                    output, error, picture = await made_files.make(self.files, self.blobs, conversation_id, call)
                elif call["name"] in (visual.GENERATE_IMAGE["name"], visual.GENERATE_VIDEO["name"]):  # 29.6, 29.8б
                    output, error, picture = await self._draw(conversation_id, call, cancel)
                elif call["name"] in agent_tools.TOOL_NAMES and self.toolbox is not None:  # beyond projects (9.4)

                    async def ask(tool, data, cover, call=call):
                        # its writes are kept in the folders the person let agents write to (allowed_path)
                        allowed, said = await self._ask_user(conversation_id, tool, data, None, cancel, cover=cover,
                                                             confined=True)  # fmt: skip
                        return None if allowed else said

                    output, error = await self.toolbox.handle(conversation_id, call, cancel, ask, cloud=cloud)
                elif call["name"] in computer.TOOL_NAMES and self.computer is not None:  # the desktop (9.6, D41)

                    async def ask(tool, shown, cover, call=call):
                        if tool == computer.ALLOW_PROGRAM:  # a program not allowed yet: the hub asks (33.2, D56)
                            return await self._allow_program(conversation_id, shown["program"], cancel)
                        if tool == "screen_act" and await self._on_its_own(conversation_id):
                            return None  # «Авто», «Полный»: in a program without a card; «Авто» still asks sending
                        allowed, said = await self._ask_user(conversation_id, tool, shown, None, cancel, cover=cover)
                        return None if allowed else said

                    output, error = await self.computer.handle(conversation_id, call, cancel, ask, cloud=cloud)
                elif call["name"] in mail.TOOL_NAMES and self.mail is not None:  # the mailbox (9.4b, Q21)

                    async def ask(tool, shown, cover, call=call):
                        allowed, said = await self._ask_user(conversation_id, tool, shown, None, cancel, cover=cover)
                        return None if allowed else said

                    # (76.3, В4) off for this chat, or closed to a cloud model unless the person opened it; a chat
                    # only reads letters - they are sent from an agent's task
                    said = await self._personal(conversation_id, "mail", cloud)
                    if not said and call["name"] not in mail.READING and not await self._is_task(conversation_id):
                        said = "not done: a chat only reads letters - a letter is sent from an agent's task"
                    output, error = (said, True) if said else await self.mail.handle(conversation_id, call, cancel,
                                                                                     ask, cloud=False)  # fmt: skip
                elif call["name"] == calendar.TOOL["name"] and self.calendar is not None:  # (76.2) read only
                    said = await self._personal(conversation_id, "calendar", cloud)
                    output, error = (said, True) if said else await self.calendar.handle(call)
                elif call["name"] in knowledge.TOOL_NAMES and self.knowledge is not None:  # (84.3) its folders, a
                    output, error = await self.knowledge.handle(call, cloud)  # cloud model only the open ones
                elif outside:  # an outside MCP server's (9.5, D42)
                    output, error = await self._mcp_tool(conversation_id, call, ctx, cancel)
                elif call["name"] in memory.CHAT_NAMES and not await self._autonomous(conversation_id):  # (К4)
                    output, error = await self._chat_memory(conversation_id, call, cancel, cloud=cloud)
                elif own and self.autonomy is not None:  # an autonomous run's plan, steps and memory (D40)
                    output, error = await self.autonomy.handle(conversation_id, call, cancel, cloud=cloud)
                elif call["name"] == snapshot.NAME:  # a page's picture, for the model that sees pictures (61.7)
                    output, error, picture = await self._page_snapshot(conversation_id, call, ctx, cloud)
                elif call["name"] == pagecheck.NAME:  # what is wrong with the page, in words; its picture - if it sees
                    output, error, picture = await self._page_check(conversation_id, call, ctx, cloud, sees)
                elif call["name"] in COORDINATING:  # a coordinator's (D20; a batch - D50; its changes - 61.1)
                    if self.agents is None:
                        output, error = "agents are not available here", True
                    else:
                        args = call["input"] if isinstance(call["input"], dict) else {}
                        give = {"delegate_task": self.agents.delegate, "delegate_tasks": self.agents.delegate_many,
                                TASK_DIFF["name"]: self.agents.task_diff}[call["name"]]  # fmt: skip
                        with aside():  # its tasks' turns do not wait for this one (portion 6)
                            output, error = await give(conversation_id, args, cancel)
                        if self.stopping and call["name"] in ("delegate_tasks", "delegate_task"):
                            # (the agents' audit, #1) the hub stops while the batch goes on: its board of this moment
                            # is not the call's answer - the call stays open, and the board the batch ends with
                            # after the restart answers it (agents `_resume_batch`, `_answer_batch_call`).
                            # (#5) So with one task: «agent «X» running» was its answer, and the coordinator gave the
                            # task again while the first sub-run finished it (agents `_resume_task`)
                            return results
                else:
                    output, error = await run_tool(call["name"], call["input"], ctx)
            except Exception as exc:  # none of the tools foresaw it: the model hears of it, the turn goes on
                log.exception("tool %s failed in %s", call["name"], conversation_id)
                output, error, picture = _not_worked(exc), True, {}
            results.append(tool_result_block(call["id"], call["name"], output, error) | picture)
            if counted and self.autonomy is not None:
                await self.autonomy.acted(conversation_id, call["name"])
        message = await self._db.acall(lambda conn: store.add_message(conn, conversation_id, "tool", results))
        await self._bus.publish("chat.message", {"conversation_id": conversation_id, "message": message.to_json()})
        if ctx.projects and not had_projects:  # the user picked a project: its context, before the next step (D22)
            await self._store_context(conversation_id)
        return results

    async def _pick_project(
        self, conversation_id: str, call: dict, ctx: ToolContext, cloud: bool, cancel
    ) -> str | None:
        """A project tool in a chat with no project (31.2; the user's choice «Спросить проект», 2026-11-08): the hub
        asks in the chat which of the user's projects - a cloud model is offered only those that allow the cloud
        (D10), the one the model named first - and attaches the one picked, as the chip does; the call then runs in
        it. None: attached (or not asked: an agent's task, whose projects its form gave, D16; nobody to answer) - the
        call goes on as before; else what the model is told."""
        task = "SELECT 1 FROM agent_runs WHERE conversation_id = ?"
        if await self._db.acall(lambda conn: conn.execute(task, (conversation_id,)).fetchone()) is not None:
            return None
        if conversation_id in self._no_project:
            return NO_PROJECT_CHOSEN.format(said="")
        everything = await self._db.acall(list_projects)
        offered = [p for p in everything if p.cloud_ok or not cloud]
        if not offered:
            return NO_CLOUD_PROJECTS if everything else NO_PROJECTS
        if self.autonomy is None or conversation_id in self.proving:
            return None
        args = call["input"] if isinstance(call["input"], dict) else {}
        named = str(args.get("project") or "").strip().casefold()
        offered.sort(key=lambda p: p.name.casefold() != named)  # stable: the rest stay in the list's order
        none = tr("Без проекта")
        doing = (tr("создать или изменить файлы") if call["name"] in changes.WRITE_TOOL_NAMES
                 else tr("выполнить команду") if call["name"] == commands.RUN_COMMAND["name"]
                 else tr("посмотреть файлы проекта"))  # fmt: skip
        question = tr("Модель хочет {doing}, а у этого чата нет проекта. В каком проекте?", doing=doing)
        options = [p.name for p in offered[: autonomous.MAX_OPTIONS - 1]] + [none]
        answer = await self.autonomy.ask_question(conversation_id, question, options, cancel)
        if answer is None:
            return NOT_RUN
        chosen = _named_project(offered, answer)
        if chosen is None:
            self._no_project.add(conversation_id)
            said = "" if answer.strip() == none else f" (they answered: {answer.strip()[:300]})"
            return NO_PROJECT_CHOSEN.format(said=said)

        def attach(conn):
            ids = [*store.conversation_projects(conn, conversation_id), chosen.id]
            return store.set_conversation_projects(conn, conversation_id, ids), store.context_settings(
                conn, conversation_id
            )["mode"]

        attached, mode = await self._db.acall(attach)
        await self._bus.publish("chat.projects", {"conversation_id": conversation_id, "projects": attached},
                                persist=False)  # fmt: skip
        visible = [chosen]
        if mode == "sandbox" and self.sandboxes is not None:  # its tools see the project's worktree (9.4b)
            broken = self.sandbox_broken.setdefault(conversation_id, {})
            visible = await asyncio.to_thread(_sandboxed, self.sandboxes, conversation_id, visible, broken)
        ctx.add(*visible)
        return None

    async def claude_guarded(self, conversation_id: str, tool_name: str, data: dict, root: Path | None) -> str | None:
        """Claude Code's edit or command in a goal's turn (11.7), asked through its permission tool: the guard of
        the hub's own tools - an investigation refuses it, and so does a constraint the hub checks. Its path is
        resolved off the loop (Х12б)."""
        turn = self.guards.get(conversation_id)
        args = data if isinstance(data, dict) else {}
        found = await asyncio.to_thread(guard.claude_call, tool_name, args, root) if turn else None
        if turn is None or found is None:
            return None
        if turn.investigating:
            return guard.INVESTIGATING
        said = guard.refusal(turn.rules, *found)
        if said:
            turn.refused.append(said)
        return said

    async def _guarded(self, conversation_id: str, call: dict, acting: bool, ctx: ToolContext) -> str | None:
        """A goal's turn (11.4, hub/guard.py): an investigation refuses writing and commands (reading the web is
        reading); a constraint the hub checks refuses a write or a command - before anything is asked. A write is
        judged by the file it would touch (`_written`), not by the way its path is spelled (ВО12)."""
        turn = self.guards.get(conversation_id)
        if turn is None:
            return None
        name = call["name"]
        if turn.investigating and acting and name not in (web.WEB_FETCH["name"], websearch.WEB_SEARCH["name"]):
            return guard.INVESTIGATING
        args = call["input"] if isinstance(call["input"], dict) else {}
        if name in changes.WRITE_TOOL_NAMES:
            path = await asyncio.to_thread(_written, ctx, args) if turn.rules else ""
            said = guard.refusal(turn.rules, "write", path)
        elif name == commands.RUN_COMMAND["name"]:
            said = guard.refusal(turn.rules, "command", str(args.get("command") or ""))
        else:
            return None
        if said:
            turn.refused.append(said)
        return said

    async def _write_file(self, conversation_id: str, call: dict, ctx: ToolContext, cancel) -> tuple[str, bool]:
        """A write the model proposes: checked, asked (unless the chat is trusted or an answer covers it), done if
        the file is still as the user saw it, and recorded so it can be undone."""
        args = call["input"] if isinstance(call["input"], dict) else {}
        settings = await self._db.acall(lambda conn: store.context_settings(conn, conversation_id))
        if settings["mode"] == "read_only":
            return READ_ONLY, True
        try:
            project = ctx.project(args.get("project"))
            planned = await asyncio.to_thread(changes.plan, call["name"], project, args)
        except (ToolError, changes.WriteError) as exc:
            return str(exc), True
        seen = ctx.seen if ctx.seen is not None else {}
        key = f"{project.id}:{planned.path}"
        if call["name"] == "write_file" and planned.before is not None and seen.get(key) != changes.digest(
                planned.before):  # fmt: skip
            return (f"not done: {planned.path} has changed since you read it, or you have not read it in this chat - "
                    "read it again first; a whole new content would lose what is there now"), True  # fmt: skip
        if settings["mode"] == "sandbox":  # into the worktree, unasked: the user reviews the diff (D17)
            done = await self._sandbox_write(conversation_id, project, planned)
            if not done[1]:
                seen[key] = changes.digest(planned.after)  # it knows its own write
            return done
        approval_id, chosen, comment = None, None, ""
        unsaved = self.approvals is not None and await self.approvals.unsaved.aholds(call["name"], args,
                                                                                    project.root)  # fmt: skip
        if _mode(settings) != "trusted" or unsaved:  # trust holds after reading the web too (the user's word
            # 2026-11-18) - not over the user's edits not saved yet in the window's editor (D47)
            decision = await self._decision(conversation_id, call["name"], args, project, cancel)
            if isinstance(decision, str):
                return decision, True
            approval_id, chosen, comment = decision.approval_id, decision.hunks, decision.comment
        whole = planned
        if chosen is not None:  # allowed in part (17.2): the file rebuilt with the hunks chosen
            planned = await asyncio.to_thread(changes.compose, planned, set(chosen))
        if self.snapshots is None:
            return "not done: the hub keeps no snapshots here, so the change could not be undone", True
        try:
            hashes = await asyncio.to_thread(changes.apply, planned, self.snapshots)
        except changes.WriteError as exc:
            return str(exc), True
        except OSError as exc:
            return f"could not write {planned.path}: {exc.strerror or exc}", True
        if chosen is None:
            seen[key] = hashes[1]  # it knows its own write - not one done in part: it reads the file first
        change = await self._db.acall(lambda conn: changes.record(conn, project.id, planned, hashes, call["name"],
                                                                   conversation_id, approval_id))  # fmt: skip
        await self._bus.publish("file.changed", {"change": change, "project_id": project.id}, project_id=project.id)
        if chosen is not None:
            return await asyncio.to_thread(changes.partly, whole, set(chosen), change["id"], comment), False
        return f"{changes.summary(planned)} (change {change['id']}; the user can undo it)", False

    async def write_part(self, conversation_id: str, project, tool: str, data: dict, decision: Decision) -> str:
        """Claude Code's Edit or Write allowed in part (17.3, D51): its own tool would put all of it, so the hub
        writes the part - worked out as the card showed it, kept as a change - and says so for Claude Code to read."""
        hub = changes.as_hub_write(tool, data, project.root)
        if hub is None or self.snapshots is None or decision.hunks is None:
            return "not done: the hub could not write a part of this"
        chosen = set(decision.hunks)
        try:
            whole = await asyncio.to_thread(changes.plan_at, project.root, *hub)
            planned = await asyncio.to_thread(changes.compose, whole, chosen)
            hashes = await asyncio.to_thread(changes.apply, planned, self.snapshots)
        except changes.WriteError as exc:
            return f"not done: {exc}"
        except OSError as exc:
            return f"not done: could not write the file: {exc.strerror or exc}"
        change = await self._db.acall(lambda conn: changes.record(conn, project.id, planned, hashes, tool,
                                                                   conversation_id, decision.approval_id))  # fmt: skip
        await self._bus.publish("file.changed", {"change": change, "project_id": project.id}, project_id=project.id)
        said = await asyncio.to_thread(changes.partly, whole, chosen, change["id"], decision.comment)
        return f"Not run as asked: the user allowed a part of it, and the hub wrote that part. {said}"

    async def _sandbox_write(self, conversation_id: str, project, planned) -> tuple[str, bool]:
        if why := self.sandbox_broken.get(conversation_id, {}).get(project.id):
            return _no_sandbox(project, why), True
        if self.sandboxes is None or not samepath.inside(project.root, self.sandboxes):
            return (f"not done: «{project.name}» is not a git repository, and the sandbox needs one - the user may "
                    "switch the chat to «Спрашивать»"), True  # fmt: skip  # i18n: keep
        if self.snapshots is None:
            return "not done: the hub keeps no snapshots here", True
        try:
            await asyncio.to_thread(changes.apply, planned, self.snapshots)
        except changes.WriteError as exc:
            return str(exc), True
        except OSError as exc:
            return f"could not write {planned.path}: {exc.strerror or exc}", True
        await self._bus.publish("sandbox.changed", {"conversation_id": conversation_id, "project_id": project.id,
                                                    "path": str(planned.path)}, project_id=project.id)  # fmt: skip
        if await asyncio.to_thread(sandbox.ignored, project.root, planned.path):  # ВО34: it is in no diff
            return (f"{changes.summary(planned)} - in the sandbox; git ignores this file (.gitignore), so it is in no "
                    "diff: it reaches the project only if the user ticks it in the list of the sandbox's changes, "
                    "and is gone with the sandbox otherwise"), False  # fmt: skip
        return (f"{changes.summary(planned)} - in the sandbox: the user sees the diff and applies it to the project "
                "or throws it away"), False  # fmt: skip

    async def _run_command(self, conversation_id: str, call: dict, ctx: ToolContext, cancel) -> tuple[str, bool]:
        """A command the model wants run: asked (the project's whitelist, the chat's answers and a trusted chat's
        ordinary commands aside), then run in a hub terminal the user sees, waited for."""
        args = call["input"] if isinstance(call["input"], dict) else {}
        settings = await self._db.acall(lambda conn: store.context_settings(conn, conversation_id))
        if settings["mode"] == "read_only":
            return READ_ONLY, True
        try:
            project = ctx.project(args.get("project"))
            command = commands.command_of(args)
        except ToolError as exc:
            return str(exc), True
        if settings["mode"] == "sandbox" and (why := self.sandbox_broken.get(conversation_id, {}).get(project.id)):
            return _no_sandbox(project, why), True  # not in the project itself: the user chose a copy (D46)
        said: str | None = ""  # asked - an answer for the chat or the project holds after reading the web too
        if settings["mode"] == "sandbox" and command in self.checks.get(conversation_id, {}).get(project.id, ()):
            said = None  # a check of its task, allowed with the batch: in its copy, unasked (61.4)
        elif _mode(settings) == "trusted":
            said = await self.trusted_verdict(conversation_id, call["name"], args, project.root, project.id)
        if said:
            return said, True
        if said is not None:
            allowed, why = await self._ask_user(conversation_id, call["name"], args, project, cancel)
            if not allowed:
                return why, True
        try:  # «Стоп» of the turn ends the command it runs (Ч26)
            return await commands.run(self.terminals, project, args, by="model", cancel=cancel), False
        except ToolError as exc:
            return str(exc), True
        except Exception as exc:  # a terminal that would not start: the model hears why, the run goes on
            log.exception("run_command failed")
            return f"the command did not start: {exc}", True

    async def _web_fetch(self, conversation_id: str, call: dict, ctx: ToolContext, cancel) -> tuple[str, bool]:
        """A page the model wants to read: asked unless the site is on the short list or the project's (D19), or
        the chat is trusted and holds no local-only project (D46)."""
        args = call["input"] if isinstance(call["input"], dict) else {}
        try:
            url = web.check_url(args.get("url"))
        except ToolError as exc:
            return str(exc), True
        if web.site(url) not in web.ALLOWED_SITES and not await self.web_trusted(conversation_id):
            project = ctx.projects[0] if ctx.projects else None  # the chat's project keeps "always" answers
            allowed, why = await self._ask_user(conversation_id, call["name"], args, project, cancel)
            if not allowed:
                return why, True
        try:
            return await web.fetch(args, cancel), False
        except ToolError as exc:
            return str(exc), True

    async def _draw(self, conversation_id: str, call: dict, cancel) -> tuple[str, bool, dict[str, Any]]:
        """generate_image (29.6): drawn on this computer - nothing to ask; the PNG kept with the chat (data/blobs:
        named by a message, kept as long as it, D30) - the model hears only words of it."""
        if self.visual is None:
            return "pictures are not available here", True, {}
        video, loud = call["name"] == visual.GENERATE_VIDEO["name"], False  # a video's WebP (29.8б)
        if video:
            output, error, data, loud = await self.visual.handle_video(conversation_id, call, cancel)
        else:
            output, error, data = await self.visual.handle(conversation_id, call, cancel)
        if data is None or self.blobs is None:
            return output, error, {}
        blob = await asyncio.to_thread(attachments.keep, self.blobs, data)
        kept = {"blob": blob, "media_type": "image/webp" if video else "image/png", "size": len(data)}
        # (63.4а) filmed with sound: the MP4 beside the chat's copy holds it - kept with the message (hub/retention.py)
        return output, error, kept | ({"sound": True} if loud else {})

    async def _page_snapshot(self, conversation_id: str, call: dict, ctx: ToolContext,
                             cloud: bool) -> tuple[str, bool, dict[str, Any]]:  # fmt: skip
        """page_snapshot (61.7): a page of this computer, or an HTML file of a task's copy or of the chat's project,
        drawn by Edge without a window (hub/snapshot.py) - nothing to ask: it only looks, and only here. The PNG is
        kept with the chat (shown under the call) and goes to the model with its next request (`_to_prompt`)."""
        args = call["input"] if isinstance(call["input"], dict) else {}
        try:
            width, height = snapshot.size(args)
            page, shown = await self._page_of(conversation_id, args, ctx, cloud)
            data = await asyncio.to_thread(snapshot.take, page, width, height, own_ports=set(self.own_ports))
        except snapshot.SnapshotError as exc:
            return str(exc), True, {}
        if self.blobs is None:
            return "pictures are not kept in this hub", True, {}
        blob = await asyncio.to_thread(attachments.keep, self.blobs, data)
        said = f"The picture of {shown}, {width}x{height} pixels: it comes to you after this result."
        return said, False, {"blob": blob, "media_type": "image/png", "size": len(data)}

    async def _page_check(self, conversation_id: str, call: dict, ctx: ToolContext, cloud: bool,
                          sees: bool) -> tuple[str, bool, dict[str, Any]]:  # fmt: skip
        """page_check («Стабилизация», portion 5): the page the model made, opened by Edge without a window at two or
        three widths (hub/pagecheck.py) - what is wrong with it in words; for a model that sees pictures, its picture
        at the first width as well, kept with the chat and sent as page_snapshot's. Nothing to ask: it only looks."""
        args = call["input"] if isinstance(call["input"], dict) else {}
        try:
            widths = pagecheck.widths_of(args)
            page, shown = await self._page_of(conversation_id, args, ctx, cloud)
            drawn = sees and self.blobs is not None
            found, data = await asyncio.to_thread(pagecheck.check, page, widths, picture=drawn,
                                                  own_ports=set(self.own_ports))  # fmt: skip
        except snapshot.SnapshotError as exc:
            return str(exc), True, {}
        said = pagecheck.report(found, shown, picture=data is not None)
        if data is None:
            return said, False, {}
        blob = await asyncio.to_thread(attachments.keep, self.blobs, data)
        return said, False, {"blob": blob, "media_type": "image/png", "size": len(data)}

    async def _page_of(self, conversation_id: str, args: dict, ctx: ToolContext,
                       cloud: bool) -> tuple[str | snapshot.FilePage, str]:  # fmt: skip
        """The page page_snapshot or page_check opens and how its answer names it: a page of this computer (`url`), an
        HTML file of a task's copy or of the chat's project (`path`) - drawn through the hub's own server of that
        folder, which gives no secret file and nothing outside it (ВО2); SnapshotError when it may not be opened."""
        if args.get("url"):
            if cloud and await self._db.acall(lambda c: any(not p.cloud_ok for p in _attached(c, conversation_id))):
                raise snapshot.SnapshotError("a page of this computer is not shown to a cloud model in a chat with "
                                             "a local-only project (D10)")  # fmt: skip
            return snapshot.page_url(args["url"], self.own_ports), str(args["url"]).strip()
        if not args.get("path"):
            raise snapshot.SnapshotError("`url` (a page of this computer) or `path` (an HTML file)")
        if args.get("task_id"):
            if self.agents is None:
                raise snapshot.SnapshotError("agents are not available here")
            task_id = str(args["task_id"]).strip()
            root, project = await self.agents.task_folder(conversation_id, task_id, str(args.get("project") or ""))
            page = await asyncio.to_thread(snapshot.page_file, root, args["path"])
            return page, f"{args['path']} of task {task_id} («{project.name}»)"
        try:
            project = ctx.project(args.get("project"))
        except ToolError as exc:
            raise snapshot.SnapshotError(str(exc)) from None
        page = await asyncio.to_thread(snapshot.page_file, Path(project.path), args["path"])
        return page, f"{args['path']} of «{project.name}»"

    async def _web_search(self, conversation_id: str, call: dict, ctx: ToolContext, cancel) -> tuple[str, bool]:
        """A search the model wants: asked every time - the query leaves this computer (D19) - unless the chat is
        trusted and holds no local-only project (D46); with the engine the user connected (their SearXNG, Tavily or
        Brave Search)."""
        args = call["input"] if isinstance(call["input"], dict) else {}
        try:
            query = websearch.query_of(args)
        except ToolError as exc:
            return str(exc), True
        if self.secrets is None:
            return "web search is not available here", True
        engine = await websearch.engine(self.secrets, self._db)
        if engine is None:
            return ("no search engine is connected: the user adds a SearXNG address, a Tavily key or a Brave Search "
                    "key in the window's Connections"), True  # fmt: skip
        project = ctx.projects[0] if ctx.projects else None
        shown = {"query": query, "engine": websearch.ENGINES[engine]}
        if not await self.web_trusted(conversation_id):
            allowed, why = await self._ask_user(conversation_id, call["name"], shown, project, cancel)
            if not allowed:
                return why, True
        try:  # the first engine connected; when it fails, the next one
            count = args.get("count") or websearch.DEFAULT_COUNT
            answered, found = await websearch.search_any(query, store=self.secrets, db=self._db, count=count)
        except (ToolError, ValueError, TypeError) as exc:
            return str(exc), True
        return websearch.as_text(query, answered, found), False

    async def _connected(self, conversation_id: str) -> list[dict[str, Any]]:
        """(76.3, 76.7) What a new chat gets of the connections: the outside servers ready now, the mailbox's reading
        tools and the calendar's when they are set up - not a connection the chat turned off."""
        off = await self._db.acall(lambda conn: connectors.chat_off(conn, conversation_id))
        found = [d for d in (self.mcp.definitions() if self.mcp is not None else [])
                 if (mcp_client.split_name(d["name"]) or ("", ""))[0] not in off]  # fmt: skip
        if self.mail is not None and "mail" not in off and await self.mail.ready():
            found += [t for t in mail.TOOLS if t["name"] in mail.READING]
        if self.calendar is not None and "calendar" not in off and self.calendar.connected():
            found.append(calendar.TOOL)
        if self.knowledge is not None and await self.knowledge.folders():  # (84.3) the knowledge base's tools
            found += knowledge.TOOLS
        return found

    async def _personal(self, conversation_id: str, connector: str, cloud: bool) -> str:
        """Why the model may not use this connection now: '' - it may."""
        return await self._db.acall(lambda conn: connectors.refusal(conn, conversation_id, connector, cloud))

    async def _is_task(self, conversation_id: str) -> bool:
        task = "SELECT 1 FROM agent_runs WHERE conversation_id = ?"
        return await self._db.acall(lambda conn: conn.execute(task, (conversation_id,)).fetchone()) is not None

    async def _mcp_tool(self, conversation_id: str, call: dict, ctx: ToolContext, cancel) -> tuple[str, bool]:
        """An outside MCP server's tool (9.5, D42), as its class says: a read runs; a write is asked (an answer for
        the chat covers it); a command is asked, the same input covered; network, send and destructive are asked
        every time. A trusted chat asks only a destructive one, after reading the web too (2026-11-18); a read-only
        chat reads only. (76.7) A server the chat turned off - not run."""
        server, tool = mcp_client.split_name(call["name"]) or ("", "")
        if said := await self._personal(conversation_id, server, False):
            return said, True
        args = call["input"] if isinstance(call["input"], dict) else {}
        if self.mcp.catalog_of(server) == "browser":  # (78.2) the agent's browser: its own rules first
            return await self._browser_step(conversation_id, call, tool, args, ctx, cancel)
        return await self._mcp_by_class(conversation_id, call, args, ctx, cancel)

    async def _mcp_by_class(self, conversation_id: str, call: dict, args: dict, ctx: ToolContext,
                            cancel) -> tuple[str, bool]:  # fmt: skip
        cls = self.mcp.tool_class(call["name"])
        if cls != "read":
            settings = await self._db.acall(lambda conn: store.context_settings(conn, conversation_id))
            if settings["mode"] == "read_only":
                return READ_ONLY, True
            project = ctx.projects[0] if ctx.projects else None
            said = ""
            if _mode(settings) == "trusted":
                root, pid = (project.root, project.id) if project else (None, None)
                said = await self.trusted_verdict(conversation_id, call["name"], args, root, pid,
                                                  wipes=cls == "destructive")  # fmt: skip
            if said:
                return said, True
            if said is not None:
                allowed, why = await self._ask_user(conversation_id, call["name"], args, project, cancel)
                if not allowed:
                    return why, True
        return await self.mcp.call(call["name"], args, cancel)

    async def _browser_step(self, conversation_id: str, call: dict, tool: str, args: dict, ctx: ToolContext,
                            cancel) -> tuple[str, bool]:  # fmt: skip
        """(78.2) A step of the agent's browser: a password, a payment, a purchase, accepting terms - never; a form
        sent - asked every time, in a trusted chat too; a site - by the site's rule (web_fetch's: the short list,
        else asked, an answer for the chat or the project covering the site; this computer and its network - never);
        the rest as the tool's class says. What the page said last is remembered: a click is judged by the words of
        the element it hits."""
        verdict, what = browser_rules.judge(tool, args, self._pages.get(conversation_id, ("", ""))[1])
        project = ctx.projects[0] if ctx.projects else None
        settings = await self._db.acall(lambda conn: store.context_settings(conn, conversation_id))
        if verdict != "ok" and settings["mode"] == "read_only":
            return READ_ONLY, True
        if verdict == "refuse":
            return what, True
        if verdict == "site":
            try:
                url = web.check_url(what)
                if web.local_by_name(web.site(url)):
                    raise web.Refused(f"{web.site(url)} is this computer or its local network: the agent's browser"
                                      " does not go there", "local")  # fmt: skip
            except ToolError as exc:
                return str(exc), True
            if web.site(url) not in web.ALLOWED_SITES and not await self.web_trusted(conversation_id):
                allowed, why = await self._ask_user(conversation_id, call["name"], {"url": url}, project, cancel)
                if not allowed:
                    return why, True
            output, error = await self.mcp.call(call["name"], args, cancel)
        elif verdict == "submit":
            site = web.site(self._pages.get(conversation_id, ("", ""))[0] or "") if self._pages.get(
                conversation_id, ("", ""))[0] else ""  # fmt: skip
            shown = {"site": site, "element": what, "text": str(args.get("text") or "")[:300]}
            allowed, why = await self._ask_user(conversation_id, browser_rules.SUBMIT_TOOL, shown, project, cancel)
            if not allowed:
                return why, True
            output, error = await self.mcp.call(call["name"], args, cancel)
        else:
            output, error = await self._mcp_by_class(conversation_id, call, args, ctx, cancel)
        if not error:
            address, described = browser_rules.page_of(output)
            last = self._pages.get(conversation_id, ("", ""))
            self._pages[conversation_id] = (address or last[0], described or last[1])
        return output, error

    async def mode_changed(self, conversation_id: str) -> int:
        """The chat's rights were switched (the user's word 2026-11-17: «смена режима действует сразу, в том числе
        на идущий ответ»): the next action reads the new mode by itself; a card open right now is let go when
        «Доверенный» would not have asked it - a write (not over unsaved edits), an ordinary command, an outside
        tool that is not destructive, the web when no project is local-only. The rest stays the person's to answer.
        How many were let go."""
        if self.approvals is None or not await self._trusted(conversation_id):
            return 0
        web_ok, let_go = None, 0
        for asked in await self.approvals.open_of(conversation_id):
            tool, data, root = asked["tool"], asked["input"], asked["root"]
            if asked.get("guessed"):  # read from the model's text: trust asks it too (Ч6; the small leftovers, Х5)
                continue
            if tool in WRITE_TOOLS:
                passes = not destructive(tool, data) and not await self.approvals.unsaved.aholds(tool, data, root)
            elif tool in COMMAND_TOOLS:
                passes = trusted_refuses(tool, data, root) is None
            elif tool in OUTSIDE[:2] or tool in ("WebFetch", "WebSearch"):
                web_ok = await self.web_trusted(conversation_id) if web_ok is None else web_ok
                passes = web_ok
            elif self.mcp is not None and mcp_client.split_name(tool) is not None:
                passes = self.mcp.tool_class(tool) in ("write", "command", "network", "send")
            else:
                passes = False  # an agent's own tools, the desktop, a letter: asked as they were
            if passes and await self.approvals.settle(asked["id"]):
                let_go += 1
        return let_go

    async def trusted_verdict(self, conversation_id: str, tool: str, args: dict, root: Path | None,
                              project_id: str | None, *, wipes: bool | None = None,
                              others: Sequence[Path] = ()) -> str | None:  # fmt: skip
        """A trusted chat's command, or an outside tool, by the rules (the user's word 2026-11-18, «как auto» -
        approvals.trusted_refuses): None - done unasked; a text - refused, what the model reads, kept in the queue
        as the rules' refusal; '' - the second risky one in a row: the user is asked. A refusal the user let
        through from the window («Недавно заблокировано») goes unasked, once. Where nobody answers - the
        proving ground, an autonomous run in «Полный» - the asking itself says no (_decision)."""
        again = conversation_id in self.refused
        if conversation_id in self.proving or await self._level(conversation_id) == autonomous.FULL:
            again = True
        said = None
        if tool in WRITE_TOOLS and tool not in HUB_WRITES:  # Claude Code's own write (ВО72): where it lands
            said = await asyncio.to_thread(trusted_write, tool, args, root, others)
        if said is None:
            said = trusted_refuses(tool, args, root, wipes=wipes, again=again)
        passes = said is not None and said != TRUSTED_NEVER and self.approvals is not None
        # «Разрешить» in «Недавно заблокировано»: the user let this very request through, once
        if passes and await self.approvals.take_pass(conversation_id, tool, args):
            said = None
        if not said:  # done, or asked: either way the row of refusals is over
            self.refused.discard(conversation_id)
            return said
        if said == TRUSTED_NOT_YET:
            self.refused.add(conversation_id)
        if self.approvals is not None:
            await self.approvals.refused(tool, args, said, conversation_id=conversation_id, project_id=project_id)
        return said

    async def _calls_as_text(self, model_id: str) -> bool:
        """The person's probe of the model found that it writes its tool calls as text (hub/tool_probe.py)."""
        found = await self._db.acall(tool_probe.results)
        return (found.get(model_id) or {}).get("result") == "text"

    async def _trusted(self, conversation_id: str) -> bool:
        settings = await self._db.acall(lambda conn: store.context_settings(conn, conversation_id))
        return _mode(settings) == "trusted"

    async def web_trusted(self, conversation_id: str) -> bool:
        """A trusted chat reads the web without asking (the user's word 2026-10-28) - unless a local-only project is
        attached: its code could leave in a page's address or a query (D10; the user's choice 2026-11-02, D46)."""
        if not await self._trusted(conversation_id):
            return False
        return all(p.cloud_ok for p in await self._db.acall(lambda conn: _attached(conn, conversation_id)))

    async def read_the_web(self, conversation_id: str) -> bool:
        """Has the model in this chat brought in what someone else wrote - a web page, a search, a letter, an API's
        answer, another program's screen, an outside MCP tool that reaches out there? That text may tell it what to
        do (D19): the cards of this chat say so. What the user answered for the chat or the project holds, and a
        trusted chat goes on unasked (his word 2026-11-18; before, every write and command was asked then)."""
        if conversation_id in self.outside:
            return True
        names = [*OUTSIDE, *(self.mcp.outside_names() if self.mcp is not None else [])]

        def read(conn) -> bool:
            found = " OR ".join("content LIKE ?" for _ in names)
            row = conn.execute(
                f"SELECT 1 FROM messages WHERE conversation_id = ? AND role = 'tool' AND ({found})",
                (conversation_id, *(f'%"name": "{n}"%' for n in names)),
            ).fetchone()
            return row is not None

        return await self._db.acall(read)

    async def _level(self, conversation_id: str) -> str:
        """An autonomous run's level of autonomy (Q22, D56); '' for anything else."""

        def level(conn) -> str:
            row = conn.execute("SELECT autonomy FROM agent_runs WHERE conversation_id = ? AND kind = 'autonomous'",
                               (conversation_id,)).fetchone()  # fmt: skip
            return (row["autonomy"] or "") if row else ""

        return await self._db.acall(level)

    async def _autonomous(self, conversation_id: str) -> bool:
        """Whether the conversation is an autonomous run's (D40): its memory is the run's own (`Autonomy.handle`)."""

        def found(conn) -> bool:
            return conn.execute("SELECT 1 FROM agent_runs WHERE conversation_id = ? AND kind = 'autonomous'",
                                (conversation_id,)).fetchone() is not None  # fmt: skip

        return await self._db.acall(found)

    async def _chat_memory(self, conversation_id: str, call: dict, cancel, *, cloud: bool) -> tuple[str, bool]:
        """(К4, the live check of 2026-12-07) A plain chat's memory - the facts kept for good, one store with the
        agents' (Q24); a chat has no notes, its history is its own. `remember`: personal data - said so, or looking
        like it - is kept only with the person's «да» on the card, as a run's; a fact a cloud model keeps, a cloud
        model may read again. `recall`: the kept facts a search finds - for a cloud model only those a cloud model may
        read, never personal ones. Each fact is seen, changed and deleted in «Память агента». A run of the proving
        ground (D45) is a chat too: an exam neither writes into the person's memory nor reads it."""
        if conversation_id in self.proving:
            return PROVING_NO_MEMORY, True
        args = call["input"] if isinstance(call["input"], dict) else {}
        persona = await self._db.acall(lambda conn: (personas.of_chat(conn, conversation_id) or {}).get("id"))
        if call["name"] == "recall":  # (90.3) a persona's chat finds its own facts; a plain one - the person's own
            query = str(args.get("query") or "")
            return await self._db.acall(lambda conn: memory.recall(conn, conversation_id, query, cloud=cloud,
                                                                   persona=persona)), False  # fmt: skip
        fact = " ".join(str(args.get("fact") or "").split())
        if not fact:
            return "say the fact (`fact`)", True
        about = str(args.get("about") or "")
        personal = bool(args.get("personal")) or memory.looks_personal(fact)
        if personal:  # asked every time (Q24); a refusal, a «Стоп» - nothing kept
            allowed, said = await self._ask_user(conversation_id, "remember", {"fact": fact, "about": about}, None,
                                                 cancel, cover=False)  # fmt: skip
            if not allowed:
                return (said or NOT_RUN).replace("not done:", "not kept:", 1), True
        try:
            kept = await self._db.acall(lambda conn: memory.add_fact(conn, fact, about=about,
                                                                     source=f"chat:{conversation_id}",
                                                                     personal=personal, cloud_ok=cloud,
                                                                     persona=persona))  # fmt: skip
        except memory.MemoryError_ as exc:
            return str(exc), True
        await self._bus.publish("memory.changed", {"fact_id": kept["id"]}, persist=False)
        return (f"Kept for good (fact {kept['id']}). The user sees it in AFO's memory "
                "(«Память агента») and may change or delete it.", False)  # fmt: skip  # i18n: keep

    async def _on_its_own(self, conversation_id: str) -> bool:
        """An autonomous run the user let go on by itself: «Авто» (autonomy "free") or «Полный» ("full")."""
        return await self._level(conversation_id) in ("free", autonomous.FULL)

    async def _allow_program(self, conversation_id: str, name: str, cancel) -> str | None:
        """A program the user has not allowed yet (33.2, D56): in «Авто» Telegram stayed refused while the user said
        «разрешаю программу» to the agent - only the settings' decision counts. The hub asks itself, once, with
        buttons; None: allowed (the caller keeps the decision there); else what the model reads."""
        if self.autonomy is None or conversation_id in self.proving:
            return f"not done: «{name}» is not among the programs the user allowed (D43), and nobody here can allow it"
        allow = tr("Разрешить «{name}»", name=name)
        question = tr("Агенту нужна программа «{name}», а её нет среди разрешённых. Разрешить агенту управлять ею? "
                      "Решение сохранится в «Программы для агента».", name=name)  # fmt: skip
        answer = await self.autonomy.ask_question(conversation_id, question, [allow, tr("Не разрешать")], cancel)
        if answer is None:
            return NOT_RUN
        if answer.strip() == allow or YES.match(answer):
            return None
        return (f"not done: the user did not allow «{name}» (they answered: {answer.strip()[:300]}) - do the task "
                "without it, or finish with an honest report")  # fmt: skip

    async def _ask_user(self, conversation_id: str, tool: str, args: dict, project, cancel, *, cover: bool = True,
                         confined: bool = False) -> tuple[bool, str | None]:  # fmt: skip
        """Asks in the approval queue and waits - or stops waiting when the user stops the run. (True, approval id)
        when allowed; (False, what the model should read) otherwise. `confined`: the hub keeps the write where the
        person let it write (ApprovalQueue.ask)."""
        decision = await self._decision(conversation_id, tool, args, project, cancel, cover=cover, confined=confined)
        if isinstance(decision, str):
            return False, decision
        return True, decision.approval_id

    async def _decision(self, conversation_id: str, tool: str, args: dict, project, cancel, *, cover: bool = True,
                        confined: bool = False) -> Decision | str:  # fmt: skip
        """_ask_user's answer as it is - a write may be allowed in part (17.2): the hunks chosen, and the user's
        word with them; or what the model should read when there is no «yes». An autonomous run in «Полный» (D56)
        asks nothing: done, and kept as allowed by the level - or refused, what it never does unasked."""
        if conversation_id in self.proving:  # nobody watches a run of the proving ground to say yes (D45)
            return PROVING_NO
        if self.approvals is None:
            return "not done: the hub has no approval queue to ask the user"
        root = project.root if project else None
        unasked = await self._level(conversation_id) == autonomous.FULL
        held = unasked and await self.approvals.unsaved.aholds(tool, args, root)
        if unasked and (never := beyond_full(tool, args, root, unsaved=held)):
            return never
        asking = asyncio.create_task(self.approvals.ask(
            tool, args, conversation_id=conversation_id, project_id=project.id if project else None, root=root,
            confined=confined, cover=cover, unasked=unasked, guessed=GUESSED.get()))  # fmt: skip
        stopping = asyncio.create_task(cancel.wait())
        await asyncio.wait({asking, stopping}, return_when=asyncio.FIRST_COMPLETED)
        stopping.cancel()
        if not asking.done():  # the user stopped the run: the request closes unanswered
            await cancelling.ended(asking, limit_s=STOP_LEFT_S)  # said again: a lost cancel holds no run (ВО89)
            return NOT_RUN
        decision = asking.result()
        if not decision.allow:
            return f"not done: the user said no - {decision.comment}"
        return decision

    async def _memory_now(self, provider: str, model_ref: str) -> str:
        """The installer's words when other programs hold the memory a loading model needs (38.2); '' when there is
        nothing to say or it cannot be told in time - only words, the answer goes on."""
        if self.memory_now is None:
            return ""
        try:
            return await asyncio.wait_for(self.memory_now(provider, model_ref), MEMORY_WAIT_S)
        except Exception:
            log.warning("the memory free for %s/%s not told", provider, model_ref, exc_info=True)
            return ""

    async def _consume(
        self, conversation_id, provider, model_ref, prompt, effort, cancel, tools=None, params=None, *,
        draft: tuple[str, int | None] | None = None, table: personal.Table | None = None,
    ) -> Completion:  # fmt: skip
        """One request's answer, as it comes. (П4) `draft` - the model's id and the broken-off answer it writes on:
        what it has written is kept as it comes (DRAFT_S), for a hub that stopped all at once to find. (83.2)
        `table` - the request went with labels: the answer gets the real values as it streams, the calls too."""
        unmask = {"reasoning": personal.Unmasker(table), "content": personal.Unmasker(table)} if table else None
        completion = Completion(params=dict(params or {}))
        model_id = f"{provider.name}/{model_ref}"
        reasoning: list[str] = []
        content: list[str] = []
        kept_at: float | None = None  # (П4) when what it had written was kept last
        # thinking time: from the request (or the end of a model swap) to the first visible word
        clock_from = time.monotonic()
        answer_at: float | None = None
        extra: dict[str, Any] = {"tools": tools} if tools else {}
        if params:  # only when set: a provider (or a test's stand-in) without them is called as before
            extra["params"] = params
        # beside the stop: a stream whose socket went silent ends at «Стоп» all the same (until_cancelled)
        ask = lambda: provider.stream_chat(model_ref, prompt, effort, cancel, **extra)  # noqa: E731
        stream = until_cancelled(asked_again(ask, cancel), cancel)
        memory: str | None = None  # other programs hold the memory the loading model needs (38.2): once a request
        local = getattr(provider, "locality", "") == "local"
        heard = asyncio.Event()  # (66.4) a word of the model's came: the window needs no other
        shared = asyncio.ensure_future(self._tell_shared(conversation_id, model_id, heard)) if local else None
        if local:
            self._asking[conversation_id] = model_id
        async with contextlib.aclosing(stream):
            try:
                async for event in stream:
                    heard.set()
                    if event.kind == "loading":
                        clock_from = time.monotonic()
                        if memory is None:
                            memory = await self._memory_now(provider.name, model_ref)
                        await self._bus.publish(
                            "chat.loading",
                            {"conversation_id": conversation_id, "text": event.text, "memory": memory},
                            persist=False,
                        )
                    elif event.kind == "reasoning":
                        piece = unmask["reasoning"].feed(event.text) if unmask else event.text
                        reasoning.append(piece)
                        if piece:
                            await self.writing.delta(conversation_id, model_id, "reasoning", piece)
                    elif event.kind == "content":
                        answer_at = answer_at or time.monotonic()
                        piece = unmask["content"].feed(event.text) if unmask else event.text
                        content.append(piece)
                        if piece:
                            await self.writing.delta(conversation_id, model_id, "content", piece)
                    elif event.kind == "end":
                        if unmask:  # a label held at the end: its value now, before the answer is whole
                            for kind, held in (("reasoning", unmask["reasoning"].flush()),
                                               ("content", unmask["content"].flush())):  # fmt: skip
                                if held:
                                    (reasoning if kind == "reasoning" else content).append(held)
                                    await self.writing.delta(conversation_id, model_id, kind, held)
                        completion.usage = event.usage or {}
                        completion.stats = dict(event.stats or {})
                        completion.stop_reason = event.stop_reason
                        completion.raw = event.raw
                        completion.refusal = event.refusal
                        completion.tool_calls = list(event.tool_calls or [])
                        if table is not None:  # (risk 5) a call with a label: the tool gets the real value
                            completion.tool_calls = [{**c, "input": table.unmask_value(c.get("input", {}))}
                                                     for c in completion.tool_calls]  # fmt: skip
                    if draft is not None and event.kind in ("reasoning", "content") and (
                            kept_at is None or time.monotonic() - kept_at >= DRAFT_S):  # fmt: skip
                        kept_at = time.monotonic()
                        await self._keep_draft(conversation_id, draft, content, reasoning)
            except ProviderError as exc:
                if not (content or reasoning) or cancel.is_set():  # before a word: the spare may answer (D39)
                    raise
                # the service's error or its silence after the answer had begun (C1, as a broken connection - Ч13):
                # what came is kept as a broken-off answer, «Продолжить» writes it on; its calls were never whole
                log.info("conversation %s: %s failed midway (%s): what came is kept", conversation_id, model_ref,
                         exc.detail)  # fmt: skip
                completion.usage, completion.stats, completion.raw, completion.tool_calls = {}, {}, None, []
                completion.stop_reason, completion.provider_error = BROKE_OFF, exc.detail
            finally:
                self.writing.over(conversation_id)
                if shared is not None:
                    shared.cancel()
                if local and self._asking.get(conversation_id) == model_id:
                    del self._asking[conversation_id]
        completion.reasoning = "".join(reasoning)
        completion.text = "".join(content)
        completion.cancelled = cancel.is_set()
        if reasoning:
            completion.stats["think_s"] = round((answer_at or time.monotonic()) - clock_from, 1)
        return completion

    async def _tell_shared(self, conversation_id: str, model_id: str, heard: asyncio.Event) -> None:
        """(66.4) A local request has heard nothing of its model for SHARED_WAIT_S while the same model answers another
        chat: the window says which - with one place (-np 1) llama-server answers that one first, and the chat seemed
        to think long."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(heard.wait(), SHARED_WAIT_S)
            return
        other = next((cid for cid, m in self._asking.items() if m == model_id and cid != conversation_id), None)
        if other is None or heard.is_set():
            return
        title = await self._db.acall(lambda conn: store.get_title(conn, other))
        if not heard.is_set():
            await self._bus.publish("chat.loading", {"conversation_id": conversation_id, "memory": "",
                                                     "text": tr(SHARED_WORDS, title=title or tr("Новый чат"))},
                                    persist=False)  # fmt: skip

    async def _keep_draft(self, conversation_id: str, draft: tuple[str, int | None], content: list[str],
                          reasoning: list[str]) -> None:  # fmt: skip
        """(П4) What the model has written of the answer so far, kept: a database that does not take it now stops
        no answer - the next piece is kept."""
        model_id, goes_on = draft
        text, thought = "".join(content), "".join(reasoning)
        try:
            await self._db.acall(lambda conn: store.keep_draft(conn, conversation_id, model_id, text, thought, goes_on))
        except sqlite3.Error as exc:
            log.warning("conversation %s: what the answer has written so far is not kept: %s", conversation_id, exc)

    async def recover(self) -> int:
        """(П4) The answers the last hub was writing when it stopped all at once - its process ended, the power went:
        what each had written, kept as it came, is the chat's answer now, broken off (`hub_stopped`: the window says
        AFO closed in the middle of it), and «Продолжить» writes it on. How many. Before anything runs: a goal or an
        agent that goes on after the restart sees it."""

        def store_them(conn) -> int:
            left = store.left_drafts(conn)
            for draft in left:
                blocks = ([reasoning_block(draft["reasoning"])] if draft["reasoning"] else []) + [
                    text_block(draft["text"])]  # fmt: skip
                if draft["goes_on"] is not None:
                    blocks = _going_on(blocks, draft["goes_on"])
                conn.execute("BEGIN IMMEDIATE")  # the answer, its count and the draft's end at once
                try:
                    message = store.add_message(conn, draft["conversation_id"], "assistant", blocks,
                                                model_id=draft["model_id"])  # fmt: skip
                    store.record_usage(conn, client_id=None, conversation_id=draft["conversation_id"],
                                       message_id=message.id, model_id=draft["model_id"], usage={}, cost_usd=0.0,
                                       meta={"stop_reason": BROKE_OFF, "hub_stopped": True})  # fmt: skip
                    store.drop_draft(conn, draft["conversation_id"])
                except BaseException:
                    conn.execute("ROLLBACK")
                    raise
                conn.execute("COMMIT")
            return len(left)

        return await self._db.acall(store_them)

    async def _save_step(self, conversation_id, model: dict, completion: Completion, client_id, run: RunTotals,
                         goes_on: int | None = None) -> int:  # fmt: skip
        """An answer that asks for tools: stored with its usage like any answer, but the run goes on."""
        message, cost, crossings = await self._db.acall(
            lambda conn: self._write(conn, conversation_id, model, completion, client_id, goes_on)
        )
        run.add(completion.usage, cost)
        await self._bus.publish("chat.message", {"conversation_id": conversation_id, "message": message.to_json()})
        await self._publish_crossings(model["id"], crossings)
        return message.id

    def _write(self, conn, conversation_id: str, model: dict, completion: Completion, client_id: str | None,
               goes_on: int | None = None):  # fmt: skip
        """`goes_on`: the broken-off answer this one writes on (Э2) - said in its first text block. (П4) The answer,
        its count and the end of what was kept of it as it came - at once: AFO stopped between them would find the
        answer twice, or none."""
        cost = cost_usd(completion.usage, model["prices"])
        conn.execute("BEGIN IMMEDIATE")
        try:
            message = store.add_message(
                conn,
                conversation_id,
                "assistant",
                completion.blocks() if goes_on is None else _going_on(completion.blocks(), goes_on),
                model_id=model["id"],
                provider_raw=completion.raw,
            )
            store.record_usage(
                conn,
                client_id=client_id,
                conversation_id=conversation_id,
                message_id=message.id,
                model_id=model["id"],
                usage=completion.usage,
                cost_usd=cost,
                estimated=bool(completion.usage.get("estimated")),
                meta={
                    "stats": completion.stats,
                    "stop_reason": completion.stop_reason,
                    "cancelled": completion.cancelled,
                    **({"params": completion.params} if completion.params else {}),
                    **({"settings_version": completion.settings_version} if completion.settings_version else {}),
                    **({"fallback": completion.fallback} if completion.fallback else {}),
                    # (82.1) «Авто» took this model: which and why - said over the answer, counted in its day budget
                    **({"auto": self._auto[conversation_id]} if conversation_id in self._auto else {}),
                    **({"shortened": completion.shortened} if completion.shortened else {}),  # how full (stage 40)
                    **({"provider_error": completion.provider_error} if completion.provider_error else {}),  # C1
                },
            )
            store.drop_draft(conn, conversation_id)
            crossings = budgets.crossed(conn, model["id"], cost)
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
        return message, cost, crossings

    async def _save(
        self,
        conversation_id: str,
        model: dict,
        completion: Completion,
        client_id: str | None,
        run: RunTotals,
        goes_on: int | None = None,
    ):
        message, cost, crossings = await self._db.acall(
            lambda conn: self._write(conn, conversation_id, model, completion, client_id, goes_on)
        )
        run.add(completion.usage, cost)
        await self._bus.publish("chat.message", {"conversation_id": conversation_id, "message": message.to_json()})
        await self._bus.publish("chat.done", run.done(conversation_id, message.id, completion))
        await self._publish_crossings(model["id"], crossings)

    async def _publish_crossings(self, model_id: str, crossings: list[tuple[str, dict]]) -> None:
        """budget.warning - a soft limit was just reached; budget.exceeded - a hard one."""
        for kind, budget in crossings:
            await self._bus.publish(f"budget.{kind}", {"model_id": model_id, "budget": budget})

    async def _save_refusal(
        self, conversation_id: str, model: dict, completion: Completion, client_id: str | None, *, final: bool = True
    ) -> float:
        """The provider declined: no assistant message joins the history, but the spent tokens are recorded. `final`:
        the run ends here (no spare to answer instead) - the window hears it as the run's error. Returns the cost."""
        cost = cost_usd(completion.usage, model["prices"])

        def write(conn):
            store.record_usage(
                conn,
                client_id=client_id,
                conversation_id=conversation_id,
                message_id=None,
                model_id=model["id"],
                usage=completion.usage,
                cost_usd=cost,
                estimated=bool(completion.usage.get("estimated")),
                meta={"stats": completion.stats, "stop_reason": completion.stop_reason},
            )
            store.drop_draft(conn, conversation_id)  # (П4) a declined answer is none: nothing of it to find later
            return budgets.crossed(conn, model["id"], cost)

        crossings = await self._db.acall(write)
        if final:
            await self._bus.publish(
                "chat.error",
                {
                    "conversation_id": conversation_id,
                    "detail": completion.refusal,
                    "refusal": True,
                    "model_id": model["id"],
                    "usage": completion.usage,
                    "cost_usd": cost,
                },
            )
        await self._publish_crossings(model["id"], crossings)
        return cost


PICTURE_ENDINGS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic", ".heif", ".avif")


def _is_picture(file: dict[str, Any]) -> bool:
    """(82.1) A picture among a message's files: by its first bytes, else by its name's ending (a file by its path)."""
    data = file.get("data")
    if isinstance(data, str) and data:
        try:
            head = base64.b64decode(data[:64] + "=" * (-len(data[:64]) % 4), validate=False)
        except ValueError:
            return False
        return attachments.picture_type(head) is not None or attachments.is_photo(head)
    return str(file.get("path") or file.get("name") or "").lower().endswith(PICTURE_ENDINGS)


def _gone(model: dict) -> str:
    return tr("Модель «{model}» сейчас недоступна: её больше нет в списке поставщика — выберите другую рядом с полем "
              "ввода", model=model["name"])  # fmt: skip


class BudgetReached(GatewayError):
    """A budget covering the model has reached its hard limit. `can_confirm`: the user may still send."""

    def __init__(self, over: list[dict], can_confirm: bool):
        super().__init__(budgets.held_back(over, "the request"))
        self.budgets = over
        self.can_confirm = can_confirm


def _title_from(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= TITLE_LENGTH else line[: TITLE_LENGTH - 1].rstrip() + "…"


@dataclass
class Limits:
    """How far a run may go: tool steps, a monotonic deadline, money (D16, D12). A chat's are the defaults."""

    max_steps: int = field(default_factory=lambda: MAX_TOOL_STEPS)  # read when made: a chat's limit
    deadline: float | None = None
    budget_usd: float | None = None
    autonomous: bool = False  # an autonomous agent's run: nudged on to its report, pausable (D40)
    max_tokens: int | None = None  # a goal's turn: the tokens its goal has left - stopped between two steps (ВО13)
    # what the task used before this launch of it - its earlier rounds, its launches before the hub restarted: the
    # limits are the whole task's (the agents' audit, #3, #10; each launch began from zero)
    spent_steps: int = 0
    spent_usd: float = 0.0


TIME_LIMIT = task_words.TIME_LIMIT  # (63.4г) said there: the window's board says it in its own language


def stood_now() -> float:
    """How long the turn running here has stood aside so far (`gpu_card.aside`, `waiting`) - and at the card's gate
    («доделки» П2: a task's time limit does not count it, as a goal's minutes do not after ВО101)."""
    stood = STOOD.get()
    return stood.seconds + stood.gated() if stood is not None else 0.0


@contextlib.contextmanager
def waiting():
    """The turn waits here for the person - its time limit does not count it (#9). Its card and its question wait
    in `gpu_card.aside`, which keeps the same clock."""
    stood, began = STOOD.get(), time.monotonic()
    try:
        yield
    finally:
        if stood is not None:
            stood.seconds += time.monotonic() - began


def spent_tokens(usage: dict[str, int]) -> int:
    """The tokens a run used as a goal counts them: the prompt without what was read from the cache, and the
    answer."""
    prompt = max(int(usage.get("input_tokens") or 0) - int(usage.get("cached_input_tokens") or 0), 0)
    return prompt + int(usage.get("output_tokens") or 0)


@dataclass
class Outcome:
    """How a run ended: done, cancelled or error (with why), and what it took."""

    status: str = "running"
    detail: str = ""
    totals: RunTotals | None = None
    seconds: float = 0.0  # how long the run took
    waited: float = 0.0  # ... and how long of that it waited for the person or for its delegated tasks (#9)
    gated: float = 0.0  # ... and at the card's gate, a video or a trial holding it (ВО101: not a goal's minutes)
    limited: bool = False  # it ended at its step limit (an error for a chat, a turn's end for a goal)
    subscription: float | None = None  # Claude Code's subscription limit was reached: when it resets (0 - unsaid)
    limit: str = ""  # stopped at a limit of its own, not by the user (`stop_at_limit`): «time» or «tokens» (ВО13)


class RunTotals:
    """What all the steps of one run used and cost, for its chat.done."""

    def __init__(self) -> None:
        self.usage: dict[str, int] = {}
        self.cost = 0.0
        self.steps = 0

    def add(self, usage: dict[str, int], cost: float) -> None:
        self.steps += 1
        self.cost = round(self.cost + cost, 6)
        for key, value in usage.items():
            if isinstance(value, int) and key != "estimated":
                self.usage[key] = self.usage.get(key, 0) + value
        if usage.get("estimated"):
            self.usage["estimated"] = 1

    def done(
        self, conversation_id: str, message_id: int | None, last: Completion | None, *, cancelled: bool = False
    ) -> dict:
        """`last`: the run's last model call - none when it was stopped before its first (a paused agent)."""
        last = last or Completion()
        return {
            "conversation_id": conversation_id,
            "message_id": message_id,
            "usage": self.usage,
            "stats": last.stats,
            "cost_usd": self.cost,
            "steps": self.steps,
            "stop_reason": last.stop_reason,
            **({"provider_error": last.provider_error} if last.provider_error else {}),  # what cut it (C1, Ч56)
            "cancelled": cancelled or last.cancelled,
            # how full the model's window is now: by the run's last request, not the sum of its steps (stage 40)
            "fill": fit.filled(last.usage, last.window, last.shortened),
        }


def _answer_setup(conn, conversation_id: str, model_id: str, accepts: frozenset[str]) -> tuple[str, dict, int]:
    """What the user set for this answer (D39): the system prompt in front of the conversation - the general one,
    the model's, the chat's own instructions (an agent's role comes after them, with its context) - and the answer's
    parameters: the model's, the chat's preset over them, cut to what the provider takes; and the model's settings
    version."""
    number, own = model_settings.current(conn, model_id)
    general = model_settings.current(conn, model_settings.ALL)[1]
    chat = store.context_settings(conn, conversation_id)
    model = store.get_model(conn, model_id) or {}
    # (90.2, 90.3) a persona's chat: who it is, how it greeted, what it remembers - personal facts not to the cloud
    persona = personas.prompt(conn, conversation_id, cloud=model.get("locality") == "cloud", first=True)
    system = "\n\n".join(t for t in (general.get("system_prompt"), own.get("system_prompt"), chat["instructions"],
                                      persona) if t)  # fmt: skip
    params = dict(own.get("params") or {})
    if chat["preset"]:
        params.update(model_settings.preset_params(chat["preset"], accepts))
    if chat["refusal_vector"]:  # the chat's own choice of Strata's refusal vector, over the model's
        params["refusal_vector"] = chat["refusal_vector"] == "on"
    task = conn.execute(
        "SELECT refusal_vector FROM agent_runs WHERE conversation_id = ?", (conversation_id,)
    ).fetchone()
    if task is not None and task["refusal_vector"] is not None:  # the task's own choice wins over the model's
        params["refusal_vector"] = bool(task["refusal_vector"])
    return system, model_settings.clean_params(params, accepts), number


def _instructions(conn, conversation_id: str) -> str:
    """An agent run's role, as its profile had it when the run began; '' for a chat."""
    row = conn.execute(
        "SELECT r.profile_name, r.instructions, r.profile_id, r.kind, r.goal, r.done_when, r.autonomy, r.read_files,"
        " r.model_id, c.tools FROM agent_runs r JOIN conversations c ON c.id = r.conversation_id"
        " WHERE r.conversation_id = ?",
        (conversation_id,),
    ).fetchone()
    if row is None:
        return ""
    text = f"You are the agent «{row['profile_name']}» of the user's hub.\n{row['instructions']}".strip()
    if row["kind"] == "autonomous":  # the goal, what "done" means, and how to work toward it (D40)
        level = {
            "each_step": "the user approves your plan and each step before it starts",
            "plan": "the user approves your plan; then you go on by yourself under the usual rights",
            "free": "you go on by yourself: acting in a program is not asked; before a write, a command, the network "
            "or sending a message the hub asks the user itself",
            autonomous.FULL: "nothing is asked - you act by yourself: writes, commands, the network, sending "
            "messages, any program of this computer the user did not deny; never ask the user for permission or to "
            "confirm. What deletes or cannot be undone, the hub's own data, passwords, payments and accepting terms "
            "are refused - say so in your report",
        }.get(row["autonomy"] or "plan", "")
        text += f"\n\n{autonomous.GUIDE}\n\nThe goal: {row['goal']}"
        # (75.3) the skills that fit its goal, by their descriptions - their instructions only by skill_read
        model = store.get_model(conn, row["model_id"]) if row["model_id"] else None
        hint = skills.role_note(conn, row["goal"], cloud=bool(model and model["locality"] == "cloud"),
                                chosen=skills.chosen_for(conn, conversation_id))  # fmt: skip
        # its folders, hosts and keys (9.4); the file its schedule's run was started by (Л4)
        text += f"\n\n{agent_tools.context_note(conn, json.loads(row['read_files'] or '[]'))}"
        text += f"\nDone means: {row['done_when']}" if row["done_when"] else ""
        text += f"\nAutonomy: {level}."
        text += f"\n\n{hint}" if hint else ""
    giving = [n for n in ("delegate_task", "delegate_tasks") if f'"{n}"' in (row["tools"] or "")]
    if giving:  # a coordinator: who it may give tasks to (D20, D50)
        others = conn.execute(
            "SELECT name, instructions FROM agent_profiles WHERE id IS NOT ? ORDER BY name", (row["profile_id"],)
        ).fetchall()
        lines = [f"- {o['name']}: {(o['instructions'].splitlines() or [''])[0][:200]}" for o in others]
        text += f"\n\nAgents you can give tasks to with {' or '.join(giving)}:\n" + ("\n".join(lines) or "- none yet")
    if "delegate_tasks" in giving:  # a task may run on another model than its agent's (61.3)
        text += f"\nModels a task of delegate_tasks may run on (`model`): {models_text(task_models(conn))}"
    return text


def _sandboxed(folder: Path, conversation_id: str, projects: list, broken: dict[str, str]) -> list:
    """The chat's projects in «Песочница» (D17): a git project as its worktree; another as it is - its writes are
    refused. A git project whose worktree could not be made stays as it is too, and `broken` says why: its writes and
    commands are refused with that, never done in the project itself (D46). Blocking: git, in a thread."""
    out = []
    for project in projects:
        try:
            out.append(sandbox.ensure(folder, conversation_id, project) if sandbox.is_git(project) else project)
            broken.pop(project.id, None)
        except sandbox.SandboxError as exc:
            log.warning("no sandbox for %s: %s", project.name, exc)
            broken[project.id] = str(exc)
            out.append(project)
    return out


def _named_project(offered: list, answer: str):
    """The project the user's answer names (31.2): a button gives its name; a typed answer may hold it among other
    words («в calc») - then the only one it holds. None: no project (or which one is unclear)."""
    text = " ".join(answer.split()).casefold()
    exact = next((p for p in offered if p.name.casefold() == text), None)
    if exact is not None:
        return exact
    found = [p for p in offered if p.name.casefold() in text]
    return found[0] if len(found) == 1 else None


def _no_sandbox(project, why: str) -> str:
    return (f"not done: the sandbox copy of «{project.name}» could not be made ({why}); nothing is written or run in "
            "the project itself - tell the user")  # fmt: skip


def _written(ctx: ToolContext, args: dict) -> str:
    """The file a write tool's call would touch, from its project's root with `/` (blocking: the disk is asked) - the
    path resolved as the write resolves it, so `src/../migrations/0.sql`, a full path or a link's are the file they
    lead to (ВО12: a goal's «не трогать: migrations/» read the path as written, and such a write went through). The
    path as written when the write will refuse it itself: no such project, a path out of the project."""
    path = str(args.get("path") or "")
    try:
        root = ctx.project(args.get("project")).root.resolve()
        names = samepath.below(resolve_inside(root, path), root)  # as the disk compares names: a Mac's case too
        return path if names is None else "/".join(names)
    except ToolError, ProjectError, ValueError, OSError:
        return path


def _attached(conn, conversation_id: str) -> list:
    found = []
    for pid in store.conversation_projects(conn, conversation_id):
        try:
            found.append(get_project(conn, pid))
        except ProjectError:
            continue
    return found


def _linked_ids(ids: set[str], all_links: list[dict[str, Any]]) -> list[str]:
    """Projects with a confirmed link to an attached one, themselves not attached (D25)."""
    return links.linked_to(ids, all_links)


def _to_prompt(history: list[store.MessageRow], *, cloud: bool = False, blobs: Path | None = None,
               room: int | None = None) -> list[dict[str, Any]]:  # fmt: skip
    """The conversation as OpenAI-shape {role, content}: visible text only, reasoning left out (D14). `room` (71.4):
    a document sent with a message that is longer than this goes as its map (`attachments.as_text`).

    An assistant turn also carries the provider's message as received, so that provider can replay its own
    blocks unchanged (Claude's thinking signatures); every other provider sends just the text. Tool calls go as
    the assistant's `tool_calls`, their results as turns of role "tool". A call left without a result (a run that
    crashed) gets one saying it did not run: providers refuse a call with no answer. A stored context message
    is rendered for the kind of model (`cloud`: local-only projects hidden).
    """
    prompt: list[dict[str, Any]] = []
    agent_calls: set[str] = set()  # Claude Code's tool calls: its own tools, not the hub's - text only for others
    for message in history:
        if (message.model_id or "").startswith(f"{CLAUDE_CODE}/"):
            agent_calls |= {b["id"] for b in message.content if b.get("type") == "tool_call"}
            text = blocks_to_prompt_text(message.content)
            if text:
                prompt.append({"role": "assistant", "content": text})
            continue
        if message.role == "tool" and agent_calls and all(b.get("id") in agent_calls for b in message.content):
            continue
        if message.role == "system":
            if any(b.get("type") == "context" for b in message.content):
                prompt.append({"role": "system", "content": context.render(message.content, cloud=cloud)})
            continue
        if message.role == "tool":
            prompt += [
                {
                    "role": "tool",
                    "tool_call_id": b["id"],
                    "name": b.get("name", ""),
                    "content": b.get("output", ""),
                    "is_error": bool(b.get("error")),
                }
                for b in message.content
                if b.get("type") == "tool_result"
            ]
            taken = [{"type": "image", "blob": b["blob"], "media_type": b.get("media_type") or "image/png"}
                     for b in message.content if b.get("type") == "tool_result" and b.get("name") in PAGE_PICTURES
                     and b.get("blob") and not b.get("error")]  # fmt: skip
            pictures = attachments.images(blobs, taken)
            if pictures:  # the pages page_snapshot or page_check drew (61.7): not every API takes a tool's picture
                prompt.append({"role": "user", "content": SNAPSHOTS_SHOWN, "images": pictures})
            continue
        if message.role not in ("user", "assistant"):
            continue
        text = blocks_to_prompt_text(message.content)
        calls = [
            {"id": b["id"], "name": b["name"], "input": b.get("input", {})}
            for b in message.content
            if b.get("type") == "tool_call"
        ]
        if message.role == "user":  # with the files sent along: their text, their pictures
            text = attachments.prompt_text(message.content, room)
        before = prompt[-1] if prompt else {}
        if goes_on(message.content) and before.get("role") == "assistant" and not before.get("tool_calls"):
            if cloud and message.provider_raw is not None:  # a service's own blocks hold what went on alone: it goes as
                # it was asked for - the broken-off answer, the hub's word, the blocks (Ч34: they took the place of the
                # whole answer, its first half gone; and what stood before them has to stay as it was, Ч35)
                prompt.append({"role": "user", "content": GO_ON_NOTE})
            else:
                before["content"] = (before.get("content") or "") + text  # the broken-off answer and what went on from
                if calls:  # it: one answer (Э2) - a server takes no two assistant turns in a row
                    before["tool_calls"] = calls
                before.pop("provider", None)  # blocks of one of its halves are not the answer
                before.pop("provider_raw", None)
                continue
        if not text and message.role != "user" and not calls:
            continue
        entry: dict[str, Any] = {"role": message.role, "content": text}
        if message.role == "user" and attachments.has_images(message.content):
            entry["images"] = attachments.images(blobs, message.content)
        if calls:
            entry["tool_calls"] = calls
        if message.provider_raw is not None and message.model_id:
            entry["provider"] = message.model_id.partition("/")[0]
            entry["provider_raw"] = message.provider_raw
        prompt.append(entry)
    return _answer_open_calls(prompt)


def _doc_room(model: dict, tools: list[dict] | None) -> int | None:
    """The characters of one document `model` takes whole in a chat with these tools (71.4): a quarter of its
    window - a longer one goes as its map, and the model reads its pages with doc_search and doc_read. None - whole,
    whatever its length: the chat has no such tools (one begun before them keeps its own list, D14), or it is Claude
    Code, which reads the files themselves. A model whose window is not known takes a document of any length whole -
    but a scan it reads with the tools all the same (71.5)."""
    has = any(tool.get("name") == documents.DOC_READ["name"] for tool in tools or ())
    if not has or model.get("provider") == CLAUDE_CODE:
        return None
    room = documents.whole_chars((model.get("capabilities") or {}).get("context"))
    return room if room is not None else documents.ANY_LENGTH


def _request(model: dict, history: list[store.MessageRow], cloud: bool, blobs: Path | None,
             room: int | None = None) -> list[dict[str, Any]]:  # fmt: skip
    """The conversation as it goes to `model`, its pictures read from the disk and encoded - which is why it is made
    in a worker thread (the «Чаты» audit, Ч19): in the hub's loop, a chat with big photographs held everyone else at
    every step of its answers. `history` is the caller's own list; a kept picture never changes (it is named by its
    hash), and one pruned meanwhile is left out. A cloud model's request holds the pictures its service takes
    (hub/attachments.py, `within`: Ч23 of the «Чаты» audit of 2026-12-14)."""
    prompt = _pictures_for(model, _own_blocks(model, _to_prompt(history, cloud=cloud, blobs=blobs, room=room)))
    return attachments.within(attachments.takes(model), prompt)


def _own_blocks(model: dict, prompt: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The prompt with the stored blocks of `model`'s own service alone: another's are never sent to it, and are not
    to be measured as if they were (hub/fit.py; the «Чаты» audit of 2026-12-14, Ч33)."""
    own, stored = model["provider"], ("provider", "provider_raw")
    return [entry if entry.get("provider", own) == own else {k: v for k, v in entry.items() if k not in stored}
            for entry in prompt]  # fmt: skip


def _task_at(prompt: list[dict[str, Any]], history: list[store.MessageRow], room: int | None = None) -> int | None:
    """Where in `prompt` the person's last own message stands - the task the model is at work on, which hub/fit.py
    does not cut while anything else can give way (the «Чаты» audit, Ч15). Not a word of the hub's between the
    model's steps: those are user turns too. None when there is none, or it is not in the prompt as it was sent
    (the hub's word of pictures left out of the request may stand after its text)."""
    own = next((m for m in reversed(history) if m.role == "user" and not any(b.get("hub") for b in m.content)), None)
    if own is None:
        return None
    text = attachments.prompt_text(own.content, room)  # as `_to_prompt` wrote it

    def its(entry: dict[str, Any]) -> bool:
        said = entry.get("content") or ""
        return entry["role"] == "user" and (said == text or said.startswith(text + "\n\n(not shown to you"))

    return next((at for at in range(len(prompt) - 1, -1, -1) if its(prompt[at])), None)


def _going_on(blocks: list[dict[str, Any]], of: int) -> list[dict[str, Any]]:
    """An answer's blocks, its first text block saying it goes on from message `of` - one made for it when the answer
    is calls alone."""
    if not any(b.get("type") == "text" for b in blocks):
        at = next((i for i, b in enumerate(blocks) if b.get("type") == "tool_call"), len(blocks))
        blocks = [*blocks[:at], {"type": "text", "text": ""}, *blocks[at:]]
    first = next(i for i, b in enumerate(blocks) if b.get("type") == "text")
    return [*blocks[:first], {**blocks[first], GOES_ON: of}, *blocks[first + 1 :]]


def _share(model: dict, system: str, tools: list[dict] | None, window: int | None, scale: float, cloud: bool
           ) -> Callable[[list[store.MessageRow]], float] | None:  # fmt: skip
    """How much of a request's room (hub/fit.py) a history would take - 1.0 is all of it - as fit guesses with this
    model's `scale`; None when the model's window is not known. Its pictures are not read for it."""
    if not window:
        return None
    room = fit.room(window) - fit.tokens(tools) * scale
    head = fit.tokens({"role": "system", "content": system}) if system else 0
    whole = _doc_room(model, tools)  # a long document counts as it goes: as its map (71.4)

    def share(rows: list[store.MessageRow]) -> float:
        prompt = _pictures_for(model, _own_blocks(model, _to_prompt(rows, cloud=cloud, room=whole)))
        return (head + fit.estimate(prompt)) * scale / room if room > 0 else 1.0

    return share


def _not_worked(exc: Exception) -> str:
    """What a call is answered when its tool failed in a way no tool foresaw (the audit of internal errors, step
    9.1): such an error used to end the whole turn «internal error» - a task of hours, for one letter or address.
    The model hears that the tool failed and that it may go another way; the stack is in the hub's log."""
    said = f"the tool did not work: {type(exc).__name__}: {exc}"[:400]
    return f"{said} - an error inside AFO, not your call's fault: go another way, or tell the user what was not done"


def _not_json(sent: Any) -> str:
    """What a call whose arguments did not parse is answered («Стабилизация», 61.9): the parser's word and the text
    as sent (its start) - not a tool's complaint about a missing field, which leaves the model guessing why."""
    text = sent if isinstance(sent, str) else str(sent)
    try:
        json.loads(text)
        why = "not one object"
    except ValueError as exc:
        why = str(exc)
    return NOT_JSON.format(why=why, sent=repr(text if len(text) <= 300 else f"{text[:300]}…"))


def _pictures_for(model: dict, prompt: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The prompt without its pictures for a model that takes none - its vision False, by its provider's word or the
    user's mark («Стабилизация», 61.7): a model chosen later in the chat, or the spare (D39) after one that saw them,
    is not sent the pictures already there (the user's, page_snapshot's) - a provider refuses the whole request for
    one; a word stands in their place. A model whose vision is not known gets them, as before."""
    if (model.get("capabilities") or {}).get("vision") is not False:
        return prompt
    out = []
    for entry in prompt:
        if entry.get("images"):
            text = entry.get("content") or ""
            entry = {k: v for k, v in entry.items() if k != "images"}
            entry["content"] = SNAPSHOTS_UNSEEN if text == SNAPSHOTS_SHOWN else "\n\n".join(
                filter(None, [text, PICTURES_UNSEEN]))  # fmt: skip
        out.append(entry)
    return out


def _drop_calls(completion: Completion) -> None:
    """An answer's tool calls that will not run - it was stopped, broke off or was cut by its length in them - are
    not kept, and neither are the provider's own blocks of that answer: they hold the same call, a later request
    would send it back with no result, and the service would refuse every later message of the chat (the «Чаты»
    audit, Ч1). An answer with no calls keeps its blocks (Claude's signed thinking)."""
    if completion.tool_calls:
        completion.tool_calls, completion.raw = [], None


def _answer_open_calls(prompt: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for index, entry in enumerate(prompt):
        out.append(entry)
        if not entry.get("tool_calls"):
            continue
        answered = set()
        for later in prompt[index + 1 :]:
            if later["role"] != "tool":
                break
            answered.add(later["tool_call_id"])
        missing = [c for c in entry["tool_calls"] if c["id"] not in answered]
        if missing and (index + 1 == len(prompt) or prompt[index + 1]["role"] != "tool"):
            out += [{"role": "tool", "tool_call_id": c["id"], "name": c["name"], "content": NOT_RUN, "is_error": True}
                    for c in missing]  # fmt: skip
    return out

"""OpenAI's models on the person's ChatGPT subscription (2026-12-14), through OpenAI's own program, Codex
(hub/codex.py): no API key, no price - the subscription's limits are what they spend.

They are the chat's models like any other cloud one: the hub's tools and the chat's rights, its context, goals, roles
and a spare's place - Codex brings the model alone. What it takes care of:
- the catalog: the models Codex itself offers this account (`model/list`), so a new one comes by itself; no Codex, or
  one not signed in to ChatGPT - no models. The sign-in is Codex's own: the hub does not see it
- a request: the hub's prompt as the thread's instructions, its history as the thread's items (the form
  hub/gateway/openai_responses.py makes), the hub's tools as Codex's «dynamic» ones. A call comes back as a question of
  Codex's; the step ends there, and the chat runs the tool as it runs any
- the thread goes on from step to step and from message to message while the conversation only grows: the question is
  answered, or the new messages added. The service then reads the beginning from its cache, which spends the limits less
  - a new thread of the same history was read anew every second time, seen live. A history that changed (shortened to
  fit, another prompt, another model), a hub restarted: a new thread, from the history
- the model's thinking between its calls comes back encrypted and goes with its turn, as OpenAI's by key (D14)
- the limits: each window's share and its reset, told to the window; a limit reached is said with the time
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from common.efforts import nearest_effort, own_efforts

from .. import codex
from ..codex import AppServer, CodexError, safe
from .base import AGAIN_S, BROKE_OFF, INVALID_JSON, Model, ProviderError, StreamEvent
from .openai_responses import _stats, to_input

log = logging.getLogger("hub.gateway.chatgpt")

NAME = "chatgpt"
LOOK_S = 600.0  # what Codex offers is asked for again after this: each look takes it some seconds
REST_S = 600.0  # nothing asked for so long: Codex is closed; a call still waiting then goes on in a new thread
SILENT_S = 1800.0  # Codex asks its service again by itself; this long without a word is nothing more
QUIET_S = 2.0  # after a call, when this Codex does not say that the model has finished
HELD_MOST = 8  # conversations whose threads are kept for their next message
WARN_AT = 80  # per cent of a window: the limit is near
WINDOWS = {300: "five_hour", 1440: "day", 10080: "seven_day", 43200: "month"}  # minutes: the window's name
# what Codex writes of an answer that goes back with it; its notes on them stay here
KEPT_ITEMS = ("reasoning", "message", "function_call")
THEIR_NOTE = "internal_chat_message_metadata_passthrough"
COUNTED = {"input_tokens": "inputTokens", "cached_input_tokens": "cachedInputTokens",
           "cache_write_tokens": "cacheWriteInputTokens", "output_tokens": "outputTokens"}  # fmt: skip
STOPPED, SILENT = object(), object()


@dataclass
class Ready:
    """What a chat's Codex is started with: found and written by the last look at it."""

    command: list[str]
    catalog: Path
    servers: list[str]
    mark: str  # changes with any of them: a Codex started before is not asked again


@dataclass
class Held:
    """A thread of Codex's that a conversation goes on in."""

    server: AppServer
    thread: str
    model: str
    prompt: str
    tools: str
    heard: asyncio.Queue
    known: list[dict[str, Any]] = field(default_factory=list)  # the conversation's items it holds
    calls: dict[str, Any] = field(default_factory=dict)  # a call the hub runs now: Codex's question about it
    turn: str = ""  # under way: it thinks, or waits for its calls
    effort: str = ""
    busy: bool = True
    used_at: float = 0.0
    raw: bool = False  # this Codex tells the model's items as they are (experimentalRawEvents)


class ChatGptProvider:
    name = NAME
    tools_always = True  # one tool list from the first message on (D14)

    def __init__(self, folder: Path, find: Callable[[], list[str] | None] = codex.find_cli, *, rest_s: float = REST_S,
                 on_limits: Callable[[list[dict[str, Any]]], Awaitable[None]] | None = None):  # fmt: skip
        self._folder = folder  # Codex's own: empty but for the list of models, nothing of the person's to read
        self._find = find
        self._rest_s = rest_s
        self.on_limits = on_limits  # the hub: the window hears of them
        self._seen: tuple[float, list[str] | None, list[Model]] | None = None  # the last look: begun, whose, what
        self._asked_at = 0.0  # the person asked to look again: no look begun before it counts
        self._looking = asyncio.Lock()  # one look at a time: the hub's start and «Проверить» may come together
        self._ready: Ready | None = None
        self._running: tuple[str, AppServer] | None = None
        self._lock = asyncio.Lock()  # one Codex is started, whoever asks first
        self._held: list[Held] = []
        self._timer: asyncio.TimerHandle | None = None
        self._tasks: set[asyncio.Task] = set()
        self._efforts: dict[str, list[str]] = {}
        self._limits: dict[str, dict[str, Any]] = {}
        self._state: dict[str, Any] = {"installed": False, "signed_in": False, "plan": "", "detail": ""}

    # --- the catalog ---

    async def list_models(self) -> list[Model]:
        async with self._looking:
            begun = time.monotonic()
            command = await asyncio.to_thread(self._find)
            if self._seen is not None:
                at, whose, models = self._seen
                if whose == command and at >= self._asked_at and begun - at < LOOK_S:
                    return models  # the whole catalog is read whenever any of it changes
            self._seen = None
            state = {"installed": command is not None, "signed_in": False, "plan": "", "detail": ""}
            models: list[Model] = []
            try:
                if command is None:
                    self._ready = None
                else:
                    models = await self._look(command, state)
                    self._seen = (begun, command, models)
            except CodexError as exc:
                self._state = {**state, "detail": str(exc)}
                raise ProviderError(f"{NAME}: Codex: {exc}") from exc
            self._state = state  # whole, not as it is found out: the window may ask meanwhile
            return models

    async def _look(self, command: list[str], state: dict[str, Any]) -> list[Model]:
        """What this Codex offers: whether it is signed in to ChatGPT (into `state`), its models, the subscription's
        limits."""
        await asyncio.to_thread(self._folder.mkdir, parents=True, exist_ok=True)
        server = AppServer([*command, "app-server", *codex.switches()], self._folder)
        try:
            await server.ready()
            account = (await server.ask("account/read", {"refreshToken": False})).get("account") or {}
            if account.get("type") != "chatgpt":  # nobody signed in, or with an API key: that one is paid by the token
                self._ready = None
                return []
            state |= {"signed_in": True, "plan": str(account.get("planType") or "")}
            offered, cursor = [], None
            while True:
                page = await server.ask("model/list", {"cursor": cursor} if cursor else {})
                offered += [m for m in page.get("data") or [] if isinstance(m, dict) and not m.get("hidden")]
                cursor = page.get("nextCursor")
                if not cursor:
                    break
            config = (await server.ask("config/read", {})).get("config") or {}
            with contextlib.suppress(CodexError):  # a plan without them, the network: the models are there all the same
                self._take_limits((await server.ask("account/rateLimits/read", {})).get("rateLimits"))
        finally:
            await server.close()
        path, known = await asyncio.to_thread(codex.write_catalog, command, self._folder)
        servers = sorted(config.get("mcp_servers") or {})
        mark = hashlib.sha256(json.dumps([command, servers, known], sort_keys=True).encode()).hexdigest()
        self._ready = Ready(command, path, servers, mark)
        models = []
        for m in offered:
            ref = str(m.get("model") or m.get("id") or "")
            if ref not in known:
                continue
            takes = [str(e.get("reasoningEffort")) for e in m.get("supportedReasoningEfforts") or []]
            self._efforts[ref] = takes
            caps: dict[str, Any] = {"subscription": True, "efforts": own_efforts(takes),
                                    "vision": "image" in (m.get("inputModalities") or ["image"])}  # fmt: skip
            if window := known[ref].get("context_window"):
                caps["context"] = int(window) * int(known[ref].get("effective_context_window_percent") or 100) // 100
            models.append(Model(id=f"{NAME}/{ref}", provider=NAME, model_ref=ref, locality="cloud", capabilities=caps,
                                name=f"ChatGPT · {model_name(str(m.get('displayName') or ref))}"))  # fmt: skip
        return models

    def look_again(self) -> None:
        """The person signed in, or installed it: the next reading of the catalog asks Codex itself."""
        self._asked_at = time.monotonic()

    def status(self) -> dict[str, Any]:
        """For the window: {installed, signed_in, plan, detail, limits}."""
        return {**self._state, "limits": self.limits()}

    def accepts(self, model_ref: str) -> frozenset[str]:
        return frozenset()  # Codex gives its models no temperature and no length of the answer

    # --- the limits ---

    def limits(self) -> list[dict[str, Any]]:
        """Each window's share used, as last told, those not reset yet (as hub/claude_code.py's)."""
        now = time.time()
        return [s for s in self._limits.values() if (s["resets_at"] or s["seen_at"] + REST_S) > now]

    def _take_limits(self, said: Any) -> None:
        if not isinstance(said, dict) or str(said.get("limitId") or "codex") != "codex":
            return  # another service's count beside the models' (a feature of the Codex app)
        found = read_limits(said)
        if found and [(s["window"], s["used"], s["status"]) for s in found.values()] != [
                (s["window"], s["used"], s["status"]) for s in self._limits.values()]:  # fmt: skip
            self._limits = found
            if self.on_limits is not None:
                self._aside(self.on_limits(self.limits()))

    def _note(self, method: str, params: dict[str, Any]) -> None:
        if method == "account/rateLimits/updated":
            self._take_limits(params.get("rateLimits"))

    # --- Codex itself ---

    async def _server(self) -> AppServer:
        async with self._lock:
            if self._ready is None:  # the models are of an earlier start of the hub, its look is not over yet
                await self.list_models()
                if self._ready is None:
                    raise ProviderError(f"{NAME}: Codex is not signed in to ChatGPT" if self._state["installed"]
                                        else f"{NAME}: Codex is not installed")  # fmt: skip
            ready = self._ready
            if self._running is not None:
                mark, server = self._running
                if server.alive and (mark == ready.mark or any(h.busy for h in self._held)):
                    self._later()
                    await server.ready()
                    return server
                self._put_down()
            args = codex.switches(ready.servers, ready.catalog)
            server = AppServer([*ready.command, "app-server", *args], self._folder, self._note)
            self._running = (ready.mark, server)
            self._later()
            try:
                await server.ready()
            except CodexError:
                self._put_down()
                raise
            return server

    def _later(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = asyncio.get_running_loop().call_later(self._rest_s, self._rest)

    def _rest(self) -> None:
        self._timer = None
        if any(h.busy for h in self._held):
            self._later()
        else:
            self._put_down()

    def _put_down(self) -> None:
        running, self._running = self._running, None
        self._held = [h for h in self._held if running is None or h.server is not running[1]]
        if running is not None:
            self._aside(running[1].close())

    def _aside(self, work: Coroutine[Any, Any, None]) -> None:
        """What nobody waits for; `stop` does."""
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def stop(self) -> None:
        """The hub stops: so does its Codex."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self._put_down()
        if self._tasks:
            await asyncio.wait(set(self._tasks))

    # --- an answer ---

    async def stream_chat(
        self,
        model_ref: str,
        messages: list[dict[str, Any]],
        effort: str,
        cancel: asyncio.Event,
        tools: list[dict[str, Any]] | None = None,
        params: dict[str, Any] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        prompt, items = to_input(messages, NAME)
        started = time.monotonic()
        answer = Answer()
        held: Held | None = None
        over = False
        stopping = asyncio.ensure_future(cancel.wait())
        try:
            server = await self._server()
            effort = nearest_effort(effort, self._efforts.get(model_ref))
            held = self._goes_on(server, model_ref, prompt, tools, items, effort)
            if held is None:
                held = await self._begin(server, model_ref, prompt, tools)
            await self._say(held, items, effort)
            while not answer.over:
                quiet = answer.calls and not held.raw
                came = await _next(held.heard, stopping, QUIET_S if quiet else SILENT_S)
                if came is STOPPED or (came is SILENT and quiet):
                    break
                if came is SILENT:
                    raise ProviderError(f"{NAME}: no answer in {SILENT_S / 60:g} min")
                if came is None:
                    raise CodexError(server.end_words())
                for event in answer.hear(held, *came):
                    yield event
                if answer.failed is not None:
                    raise self._refusal(answer.failed)
            over = not cancel.is_set()
        except CodexError as exc:
            gone = held is None or not held.server.alive  # closed between two requests: the next try starts it
            raise ProviderError(f"{NAME}: Codex: {exc}", again=AGAIN_S if gone else None) from exc
        finally:
            stopping.cancel()
            if held is not None:
                if over and answer.replayed:
                    self._keep(held, [*items, *answer.items], answer.calls)
                else:
                    self._drop(held)
            self._later_if_running()
        usage = answer.usage
        if not over and not usage["output_tokens"]:
            usage |= {"output_tokens": -(-answer.chars // 3), "estimated": 1}
        yield StreamEvent(
            "end",
            usage=usage,
            stats={**_stats(usage["output_tokens"] - answer.unseen, started, answer.first_at), "subscription": True},
            stop_reason=BROKE_OFF if answer.cut else "completed" if over else None,
            raw={"output": answer.items} if over and answer.replayed else None,  # else it goes back as its text
            tool_calls=[call for _request, call in answer.calls.values()],
        )

    def _goes_on(self, server: AppServer, model: str, prompt: str, tools: Any, items: list[dict[str, Any]],
                 effort: str) -> Held | None:  # fmt: skip
        """The thread that holds the beginning of this conversation, all of it but what is new - taken."""
        tools = json.dumps(tools or [], ensure_ascii=False)
        for held in self._held:
            size = len(held.known)
            if held.busy or held.server is not server:
                continue
            if (held.model, held.prompt, held.tools) != (model, prompt, tools):
                continue
            if len(items) <= size or items[:size] != held.known:
                continue
            if held.calls:  # it waits for its calls, and can be told nothing else meanwhile
                given = [i.get("call_id") for i in items[size:] if i.get("type") == "function_call_output"]
                if len(given) != len(items) - size or set(given) != set(held.calls) or held.effort != effort:
                    continue
            held.busy = True
            return held
        return None

    async def _begin(self, server: AppServer, model: str, prompt: str, tools: list[dict[str, Any]] | None) -> Held:
        started = await server.ask("thread/start", {
            "model": model, "cwd": str(self._folder), "sandbox": "read-only", "approvalPolicy": "never",
            "ephemeral": True, "environments": [],  # no shell and no files: the hub's tools are all it has
            "baseInstructions": prompt or "You are a helpful assistant.", "experimentalRawEvents": True,
            "dynamicTools": [{"type": "function", "name": t["name"], "description": t["description"],
                              "inputSchema": t["parameters"]} for t in tools or []],
        })  # fmt: skip
        thread = str((started.get("thread") or {}).get("id") or "")
        if not thread:
            raise CodexError("it began no thread")
        if started["thread"].get("environments") != []:  # one that does not know how to leave its shell and files
            # out: its model would read any project past the chat's rights (D10)
            server.tell("thread/unsubscribe", {"threadId": thread})
            raise CodexError("this version keeps its own tools on - update it")
        held = Held(server, thread, model, prompt, json.dumps(tools or [], ensure_ascii=False), server.listen(thread))
        self._held.append(held)
        return held

    async def _say(self, held: Held, items: list[dict[str, Any]], effort: str) -> None:
        """What is new in the conversation, to the thread: its calls' results - it goes on by itself -, or the messages
        and then a turn."""
        new = items[len(held.known):]  # fmt: skip
        if held.calls:
            for item in new:
                request, _call = held.calls[item["call_id"]]
                held.server.answer(request, {"contentItems": [{"type": "inputText", "text": item["output"]}],
                                             "success": True})  # fmt: skip
            held.calls = {}
            return
        if new:
            await held.server.ask("thread/inject_items", {"threadId": held.thread, "items": list(map(as_item, new))})
        held.effort = effort
        turn = await held.server.ask("turn/start", {"threadId": held.thread, "input": [], "effort": effort,
                                                    "summary": "auto"})  # fmt: skip
        held.turn = str((turn.get("turn") or {}).get("id") or "")

    def _keep(self, held: Held, known: list[dict[str, Any]], calls: dict[str, Any]) -> None:
        held.known, held.calls, held.used_at, held.busy = known, dict(calls), time.monotonic(), False
        if not calls:
            held.turn = ""
        resting = sorted((h for h in self._held if not h.busy), key=lambda h: h.used_at)
        for old in resting[: max(len(resting) - HELD_MOST, 0)]:
            self._drop(old)

    def _drop(self, held: Held) -> None:
        """The thread is not needed: what it does is stopped, and Codex may forget it."""
        held.server.forget(held.thread)
        self._held = [h for h in self._held if h is not held]
        if held.server.alive:
            if held.turn:
                held.server.tell("turn/interrupt", {"threadId": held.thread, "turnId": held.turn})
            held.server.tell("thread/unsubscribe", {"threadId": held.thread})

    def _later_if_running(self) -> None:
        if self._running is not None:
            self._later()

    def _refusal(self, error: dict[str, Any]) -> ProviderError:
        info = error.get("codexErrorInfo")
        kind = info if isinstance(info, str) else next(iter(info), "") if isinstance(info, dict) else ""
        said = safe(str(error.get("message") or "the answer failed"))
        if kind in ("usageLimitExceeded", "sessionBudgetExceeded"):
            resets = max((s["resets_at"] or 0 for s in self.limits() if s["status"] == "rejected"), default=0)
            until = f" until {datetime.fromtimestamp(resets):%d.%m %H:%M}" if resets else ""
            return ProviderError(f"{NAME}: the subscription's limit is reached{until}: {said}")
        if kind == "contextWindowExceeded":
            return ProviderError(f"{NAME}: the request exceeds the context window: {said}")
        if kind == "unauthorized":
            self.look_again()
            return ProviderError(f"{NAME}: Codex is not signed in to ChatGPT: {said}")
        return ProviderError(f"{NAME}: {said}", again=AGAIN_S if kind == "serverOverloaded" else None)


class Answer:
    """One step of the model's, put together from what Codex says of it."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []  # the model's own items, to go back with its turn
        self.calls: dict[str, tuple[Any, dict[str, Any]]] = {}  # call id: Codex's question, the call for the chat
        self.usage = {"input_tokens": 0, "cached_input_tokens": 0, "cache_write_tokens": 0, "output_tokens": 0}
        self.unseen = 0  # tokens of a thinking nobody was shown: they are no part of the answer's speed
        self.foreign = False  # Codex ran a tool of its own in it
        self.cut = False  # Codex stopped it, not the person
        self.failed: dict[str, Any] | None = None
        self.over = False
        self.first_at: float | None = None
        self.chars = 0
        self._part = ""  # the piece of the answer being written: another one begins a new paragraph
        self._thought = False  # its thinking came too, as a summary
        self._finished = False  # the model has said all of this step

    @property
    def replayed(self) -> bool:
        """Its items go back as they came, and the thread goes on after them."""
        return bool(self.items) and not self.foreign and not self.cut

    def _text(self, kind: str, part: str, text: str) -> list[StreamEvent]:
        if not text:
            return []
        fresh = self._part and self._part.startswith(kind) and self._part != f"{kind} {part}"
        self._part = f"{kind} {part}"
        self._thought = self._thought or kind == "reasoning"
        self.first_at = self.first_at or time.monotonic()
        self.chars += len(text)
        return [StreamEvent(kind, f"\n\n{text}" if fresh else text)]

    def hear(self, held: Held, method: str, params: dict[str, Any], request: Any) -> list[StreamEvent]:
        out: list[StreamEvent] = []
        if request is not None:
            self._asked(held, method, params, request)
        elif method == "item/agentMessage/delta":
            out = self._text("content", str(params.get("itemId")), str(params.get("delta") or ""))
        elif method in ("item/reasoning/summaryTextDelta", "item/reasoning/textDelta"):
            part = f"{params.get('itemId')} {params.get('summaryIndex', params.get('contentIndex'))}"
            out = self._text("reasoning", part, str(params.get("delta") or ""))
        elif method == "rawResponseItem/completed" and params.get("turnId") == held.turn:
            held.raw = True
            self._item(params.get("item") or {})
        elif method == "rawResponse/completed":
            held.raw = self._finished = True
            self._count(params.get("usage") or {})
        elif method == "thread/tokenUsage/updated" and not held.raw:
            self._count((params.get("tokenUsage") or {}).get("last") or {})
        elif method == "turn/completed":
            turn = params.get("turn") or {}
            held.turn, self.over = "", True
            if turn.get("status") == "failed":
                self.failed = turn.get("error") or {}
            self.cut = turn.get("status") == "interrupted"
        # the calls it made are asked one by one, the last word of the step may come before the last of them
        asked = {i["call_id"] for i in self.items if i["type"] == "function_call"}
        if self._finished and self.calls and asked <= set(self.calls):
            self.over = True
        return out

    def _asked(self, held: Held, method: str, params: dict[str, Any], request: Any) -> None:
        if method != "item/tool/call":  # a permission, a question of Codex's own: nothing of its own is on here
            log.info("codex asked %s: refused", method)
            held.server.refuse(request, "not here")
            return
        call_id, args = str(params.get("callId") or ""), params.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args or "{}")
            except ValueError:
                args = {INVALID_JSON: args}
        self.calls[call_id] = (request, {"id": call_id, "name": str(params.get("tool") or ""), "input": args or {}})

    def _item(self, item: dict[str, Any]) -> None:
        kind = item.get("type")
        if kind == "function_call_output" or (kind == "message" and item.get("role") != "assistant"):
            return  # the hub's own, said back
        if kind == "configuration_update":
            return
        if kind not in KEPT_ITEMS:
            self.foreign = True
        self.items.append({k: v for k, v in item.items() if k != THEIR_NOTE})

    def _count(self, said: dict[str, Any]) -> None:
        for ours, theirs in COUNTED.items():
            self.usage[ours] += int(said.get(theirs) or 0)
        if not self._thought:
            self.unseen += int(said.get("reasoningOutputTokens") or 0)


async def _next(heard: asyncio.Queue, stopping: asyncio.Future, wait_s: float) -> Any:
    """What the thread says next; STOPPED - the person stopped it first, SILENT - nothing in `wait_s`."""
    if stopping.done():
        return STOPPED
    if not heard.empty():
        return heard.get_nowait()
    getting = asyncio.ensure_future(heard.get())
    try:
        await asyncio.wait({getting, stopping}, timeout=wait_s, return_when=asyncio.FIRST_COMPLETED)
        if getting.done():
            return getting.result()
        return STOPPED if stopping.done() else SILENT
    finally:
        getting.cancel()


def as_item(item: dict[str, Any]) -> dict[str, Any]:
    """An item of the conversation as Codex takes it: a message says that it is one, its text in parts."""
    if "type" in item:
        return item
    content = item["content"]
    if isinstance(content, str):
        kind = "output_text" if item["role"] == "assistant" else "input_text"
        content = [{"type": kind, "text": content}]
    return {"type": "message", "role": item["role"], "content": content}


def model_name(said: str) -> str:
    """«GPT-6-Luna» as OpenAI writes it elsewhere, «GPT-6 Luna»."""
    return re.sub(r"^(GPT-[\d.]+)-", r"\1 ", said)


def read_limits(said: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The subscription's windows as Codex tells them: {window: {window, used (0-1), resets_at, status, seen_at}}."""
    out: dict[str, dict[str, Any]] = {}
    for place in ("primary", "secondary"):
        window = said.get(place)
        if not isinstance(window, dict) or window.get("usedPercent") is None:
            continue
        used, resets = float(window["usedPercent"]), window.get("resetsAt")
        name = WINDOWS.get(int(window.get("windowDurationMins") or 0), place)
        out[name] = {"window": name, "used": used / 100, "resets_at": float(resets) if resets else None,
                     "status": "rejected" if used >= 100 else "allowed_warning" if used >= WARN_AT else "allowed",
                     "seen_at": time.time()}  # fmt: skip
    return out
